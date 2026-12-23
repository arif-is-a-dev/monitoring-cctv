"""Mesin deteksi, pencocokan, dan log lokal Monitoring CCTV."""
from __future__ import annotations

import csv
import io
import ipaddress
import os
import sqlite3
import socket
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

os.environ["OPENCV_LOG_LEVEL"] = "SILENT"
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
os.environ["OPENCV_FFMPEG_LOGLEVEL"] = "-8"
import cv2 as cv
import numpy as np
import win32crypt

MODEL = Path(__file__).resolve().parent / "model"
UNKNOWN = "Tidak dikenal"
LIMIT = 0.62
ANGLES = ("Kiri", "Depan", "Kanan")
cv.setNumThreads(min(4, os.cpu_count() or 1))


def local_ip(address):
    try:
        ip = ipaddress.IPv4Address(address.strip())
        if any(ip in ipaddress.ip_network(block) for block in
               ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")):
            return str(ip)
    except ValueError:
        pass
    raise ValueError("Isi IP lokal kamera dari router atau LAN Live View. IP publik tidak digunakan.")


def camera_url(address, password, channel="main"):
    ip = local_ip(address)
    if not password:
        raise ValueError("Isi sandi lokal atau kode verifikasi kamera.")
    if channel not in ("main", "sub"):
        raise ValueError("Pilihan aliran video tidak valid.")
    return f"rtsp://admin:{quote(password, safe='')}@{ip}:554/ch1/{channel}"


def find_camera():
    """Permintaan penemuan ONVIF lokal, tanpa sandi atau percobaan login."""
    uid = str(uuid.uuid4())
    probe = f"""<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
 xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing"
 xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
 xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
 <s:Header><a:MessageID>uuid:{uid}</a:MessageID>
 <a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To>
 <a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action></s:Header>
 <s:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></s:Body>
</s:Envelope>""".encode()
    found = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        sock.settimeout(0.3)
        for _ in range(2):
            sock.sendto(probe, ("239.255.255.250", 3702))
            end = time.monotonic() + 1.35
            while time.monotonic() < end:
                try:
                    data, (ip, _) = sock.recvfrom(32768)
                    if (uid.encode() in data and b"ProbeMatch" in data and
                            (b"ezviz" in data.lower() or b"c6n" in data.lower())):
                        found.add(local_ip(ip))
                except (TimeoutError, ValueError):
                    continue
    return sorted(found)


def protect(data):
    return win32crypt.CryptProtectData(data, "Monitoring CCTV", None, None, None, 1)


def unprotect(data):
    return win32crypt.CryptUnprotectData(data, None, None, None, 1)[1]


def validate_name(value):
    name = " ".join(value.split())
    if (not name or not name[0].isalnum() or len(name) > 32 or
            name.casefold() == UNKNOWN.casefold() or not name.isprintable()):
        raise ValueError("Gunakan nama 1–32 karakter, diawali huruf atau angka. Pilih nama selain “Tidak dikenal”.")
    return name


def portrait(frame, box):
    """Potong area kepala dari bingkai asli sebelum kotak dan teks digambar."""
    x, y, w, h = map(int, box)
    height, width = frame.shape[:2]
    if w <= 0 or h <= 0 or x >= width or y >= height or x+w <= 0 or y+h <= 0:
        return None
    side = min(width, height, round(1.85 * max(w, h)))
    left = min(max(0, x + w // 2 - side // 2), width - side)
    top = min(max(0, y + h // 2 - side // 2), height - side)
    crop = frame[top:top+side, left:left+side]
    if side > 720:
        crop = cv.resize(crop, (720, 720), interpolation=cv.INTER_AREA)
    ok, data = cv.imencode(".jpg", crop, [cv.IMWRITE_JPEG_QUALITY, 92])
    return data.tobytes() if ok else None


def photo_name(event_id, stamp):
    return f"Monitoring_CCTV_{stamp.replace(':', '-').replace('T', '_')}_{event_id}.jpg"


class Store:
    """Dipakai hanya pada utas antarmuka. Nama dan ciri wajah dilindungi DPAPI."""
    def __init__(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(folder / "lintas.sqlite")
        self.db.executescript("""
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS faces(id INTEGER PRIMARY KEY, label BLOB, vector BLOB);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT, label BLOB);
            CREATE INDEX IF NOT EXISTS event_time ON events(stamp);
            CREATE TABLE IF NOT EXISTS prefs(key TEXT PRIMARY KEY, val TEXT);
        """)
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(faces)")}
        event_columns = {row[1] for row in self.db.execute("PRAGMA table_info(events)")}
        with self.db:
            if "camera" not in event_columns:
                self.db.execute("ALTER TABLE events ADD COLUMN camera TEXT")
            if "photo" not in event_columns:
                self.db.execute("ALTER TABLE events ADD COLUMN photo BLOB")
            if "captured" not in event_columns:
                self.db.execute("ALTER TABLE events ADD COLUMN captured TEXT")
            if "angle" not in columns:
                self.db.execute("ALTER TABLE faces ADD COLUMN angle TEXT")
            if "mirror" not in columns:
                self.db.execute("ALTER TABLE faces ADD COLUMN mirror BLOB")
        self.prune()

    def prune(self):
        cutoff = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
        with self.db:
            self.db.execute("DELETE FROM events WHERE stamp < ?", (cutoff,))

    def get_ip(self):
        row = self.db.execute("SELECT val FROM prefs WHERE key='ip'").fetchone()
        return row[0] if row else ""

    def save_ip(self, value):
        with self.db:
            self.db.execute("REPLACE INTO prefs VALUES('ip',?)", (local_ip(value),))

    def gallery(self, include_mirrors=False):
        refs = []
        for i, n, v, mirror in self.db.execute("SELECT id,label,vector,mirror FROM faces ORDER BY id"):
            name = unprotect(n).decode()
            refs.append((i, name, np.frombuffer(unprotect(v), dtype=np.float32)))
            if include_mirrors and mirror:
                refs.append((i, name, np.frombuffer(unprotect(mirror), dtype=np.float32)))
        return refs

    def angles(self):
        return dict(self.db.execute("SELECT id,angle FROM faces WHERE angle IS NOT NULL"))

    def add_face(self, name, vector):
        return self.add_views(name, {None: (vector, None)})

    def add_views(self, name, views):
        """Satu transaksi untuk semua sudut. Tiap contoh memiliki satu nama."""
        name = validate_name(name)
        if not views or any(a not in (*ANGLES, None) for a in views):
            raise ValueError("Tambahkan setidaknya satu contoh wajah.")
        return self._save_samples(name, list(views.items()))

    def add_video(self, name, pairs):
        name = validate_name(name)
        old = [v for _, n, v in self.gallery() if n.casefold() == name.casefold()]
        if not 3 <= len(pairs) <= 15:
            raise ValueError("Perlu 3–15 contoh berbeda. Coba menoleh perlahan.")
        refs = np.stack([v for v, _ in pairs])
        sims = refs @ refs.T
        if np.min(sims) < .38 or np.max(np.min(sims, axis=1)) < .55:
            raise ValueError("Wajah kurang konsisten. Gunakan satu orang dengan pencahayaan stabil.")
        if old and (refs @ np.stack(old).T).max(axis=1).min() < .45:
            raise ValueError("Video kurang cocok dengan contoh lama. Periksa kembali nama.")
        return self._save_samples(name, [("Video", pair) for pair in pairs])

    def _save_samples(self, name, samples):
        for _, old, vec in self.gallery(include_mirrors=True):
            if old.casefold() == name.casefold():
                name = old
            elif any(float(v @ vec) >= 0.62 for _, pair in samples for v in pair if v is not None):
                raise ValueError(f"Foto sangat mirip dengan {old}. Periksa kembali nama dan foto.")
        with self.db:
            for angle, (vector, mirror) in samples:
                self.db.execute("INSERT INTO faces(label,vector,angle,mirror) VALUES(?,?,?,?)",
                    (protect(name.encode()), protect(vector.astype(np.float32).tobytes()), angle,
                     protect(mirror.astype(np.float32).tobytes()) if mirror is not None else None))
        return name

    def delete_faces(self, name):
        with self.db:
            self.db.executemany("DELETE FROM faces WHERE id=?",
                                [(i,) for i, n, _ in self.gallery() if n == name])

    def log(self, stamp, name, event_id=None, photo=None, captured=None, camera=None):
        # Foto hanya untuk kejadian tak dikenal. Hapus bersama koreksi label.
        blob = protect(photo) if name == UNKNOWN and photo else None
        captured = (captured or stamp) if blob else None
        with self.db:
            label = protect(name.encode())
            if event_id is not None:
                self.db.execute("UPDATE events SET label=?,photo=?,captured=? WHERE id=?",
                                (label, blob, captured, event_id))
                return event_id
            return self.db.execute("INSERT INTO events(stamp,label,photo,captured,camera) VALUES (?,?,?,?,?)",
                                   (stamp, label, blob, captured, camera)).lastrowid

    def camera(self, key):
        row = self.db.execute("SELECT camera FROM events WHERE id=?", (key,)).fetchone()
        return (row[0] if row else None) or "—"

    def log_page(self, limit=100, offset=0, query="", mode="Semua"):
        terms = query.casefold().split()
        sql = "SELECT id,stamp,label,captured,camera FROM events"
        if mode == "Ada foto":
            sql += " WHERE captured IS NOT NULL"
        rows = self.db.execute(sql + " ORDER BY id DESC")
        for key, stamp, label, captured, camera in rows:
            name = unprotect(label).decode()
            if mode == "Tidak dikenal" and name != UNKNOWN:
                continue
            if mode == "Dikenal" and name == UNKNOWN:
                continue
            if terms:
                searchable = f"{name.casefold()} {stamp[:10]} {stamp[11:]} {stamp[8:10]}/{stamp[5:7]}/{stamp[:4]}"
                searchable += " " + (camera or "").casefold() + " " + (camera or "").casefold().replace("kamera ", "k")
                if not all(term in searchable for term in terms):
                    continue
            if offset:
                offset -= 1
                continue
            yield key, stamp, name, captured
            limit -= 1
            if limit == 0:
                break

    def photo(self, event_id):
        row = self.db.execute("SELECT photo FROM events WHERE id=?", (event_id,)).fetchone()
        return unprotect(row[0]) if row and row[0] else None

    def events(self, limit=100):
        rows = self.db.execute("SELECT stamp,label FROM events ORDER BY id DESC LIMIT ?", (limit,))
        for stamp, label in rows:
            yield stamp, unprotect(label).decode()

    def export(self, path, query="", mode="Semua"):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            out = csv.writer(f)
            out.writerow(["Tanggal", "Waktu lokal PC", "Nama", "Kamera / IP"])
            for key, stamp, name, _ in self.log_page(-1, 0, query, mode):
                camera = self.camera(key)
                out.writerow([*stamp.split("T"), name, camera])

    def export_zip(self, path, query="", mode="Semua"):
        # Ekspor atas permintaan pengguna. Kunci unik membedakan waktu yang sama.
        table = io.StringIO(newline="")
        out = csv.writer(table)
        out.writerow(["Tanggal", "Waktu lokal PC", "Nama", "ID", "Waktu foto", "Kamera / IP", "Berkas foto"])
        with zipfile.ZipFile(path, "w") as archive:
            for key, stamp, name, captured in self.log_page(-1, 0, query, mode):
                filename = ""
                if captured:
                    data = self.photo(key)
                    if data:
                        filename = "Foto/" + photo_name(key, captured)
                        archive.writestr(filename, data)
                out.writerow([*stamp.split("T"), name, key, (captured or "").replace("T", " "), self.camera(key), filename])
            archive.writestr("Log-Monitoring CCTV.csv", table.getvalue().encode("utf-8-sig"))

    def clear(self):
        with self.db:
            self.db.execute("DELETE FROM events")


def match(vector, gallery):
    # Satu suara per foto, termasuk bila pantulannya ikut disimpan.
    groups = {}
    for key, name, ref in gallery:
        samples = groups.setdefault(name, {})
        score = float(vector @ ref)
        if key in samples:
            samples[key][1] = max(samples[key][1], score)
        else:
            samples[key] = [ref, score]
    scores = {}
    for name, samples in groups.items():
        distinct = []
        for ref, score in sorted(samples.values(), key=lambda p: -p[1]):
            if all(float(ref @ old) < .97 for old, _ in distinct):
                distinct.append((ref, score))
        scores[name] = [score for _, score in distinct]
    top = sorted(scores.items(), key=lambda pair: -pair[1][0])
    if not top or top[0][1][0] < LIMIT:
        return None
    best = top[0][1]
    if len(best) == 1 and best[0] < .68:
        return None
    if len(best) > 1 and best[1] < .50:
        return None
    if len(best) >= 4 and best[2] < .48:
        return None
    if len(top) > 1 and best[0] - top[1][1][0] < 0.12:
        return None
    return top[0][0]


class Vision:
    def __init__(self):
        self.detector = cv.FaceDetectorYN.create(
            str(MODEL / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.80, 0.3, 500)
        self.encoder = cv.FaceRecognizerSF.create(
            str(MODEL / "face_recognition_sface_2021dec.onnx"), "")

    def detect(self, image, size=960):
        h, w = image.shape[:2]
        ratio = min(1, size / max(h, w))
        small = cv.resize(image, None, fx=ratio, fy=ratio) if ratio < 1 else image
        self.detector.setInputSize(small.shape[:2][::-1])
        faces = self.detector.detect(small)[1]
        if faces is None:
            return []
        faces[:, :14] /= ratio
        return faces

    def feature(self, image, face):
        aligned = self.encoder.alignCrop(image, face)
        return self.encode(aligned)

    def encode(self, aligned):
        v = self.encoder.feature(aligned).flatten().copy()
        return v / max(np.linalg.norm(v), 1e-8)

    def enroll(self, path):
        return self.sample(path)[0][0]

    def sample(self, source):
        image = source if isinstance(source, np.ndarray) else cv.imdecode(
            np.fromfile(source, dtype=np.uint8), cv.IMREAD_COLOR)
        if image is None:
            raise ValueError("Foto tidak dapat dibaca. Coba JPG atau PNG.")
        faces = self.detect(image, 1280)
        if len(faces) != 1:
            raise ValueError("Pastikan hanya satu wajah terlihat jelas. Saat menoleh, usahakan kedua mata masih terlihat.")
        if min(faces[0][2:4]) < 75:
            raise ValueError("Wajah terlalu kecil. Ambil contoh dari jarak lebih dekat.")
        aligned = self.encoder.alignCrop(image, faces[0])
        # Citra pantulan membantu sudut berlawanan tanpa menambah identitas.
        return (self.encode(aligned), self.encode(cv.flip(aligned, 1))), aligned

    def observations(self, image, gallery):
        detections = []
        for face in self.detect(image):
            box = tuple(int(n) for n in face[:4])
            if min(box[2:]) < 30:
                continue
            vector = self.feature(image, face) if min(box[2:]) >= 55 else None
            name = match(vector, gallery) if vector is not None and min(box[2:]) >= 75 and face[-1] >= .85 else None
            detections.append((box, vector, name))
        return detections


@dataclass
class Track:
    box: tuple
    vector: object
    start: float
    last: float
    stamp: str
    hits: int = 0
    votes: list = field(default_factory=list)
    name: str | None = None
    recorded: str | None = None
    event_id: int | None = None
    matched_at: float = -100


class Tracker:
    """Satu kejadian per lintasan. Vektor pengunjung hanya hidup di RAM."""
    def __init__(self):
        self.tracks = []
        self.seen = {}

    @staticmethod
    def cost(t, box, vector, name, now):
        known = t.name or (t.recorded if t.recorded != UNKNOWN else None)
        if name and known and name != known:
            return 99
        x, y, w, h = box
        a, b, c, d = t.box
        dist = np.hypot(x + w/2 - a - c/2, y + h/2 - b - d/2) / max(h, d, 1)
        sim = None if vector is None or t.vector is None else float(vector @ t.vector)
        gap = now - t.last
        if known and (sim is None or sim < .34):
            return 99
        if sim is not None and sim < .23:
            return 99
        if (gap > 0.85 or dist > 1.35) and (sim is None or sim < 0.38):
            return 99
        return min(dist, 2.5) + gap * 0.15 - (sim or 0) * 1.5

    def update(self, detections, now, stamp, log, frame=None):
        # Saat nama diperebutkan, jangan memilih identitas berdasarkan posisi.
        counts = {}
        for _, _, name in detections:
            if name:
                counts[name] = counts.get(name, 0) + 1
        detections = [(box, vec, n if counts.get(n) == 1 else None)
                      for box, vec, n in detections]
        self.tracks = [t for t in self.tracks if now - t.last < 2.5]
        pairs = sorted((self.cost(t, *det, now), i, j) for i, t in enumerate(self.tracks)
                       for j, det in enumerate(detections))
        assigned, used = {}, set()
        for cost, i, j in pairs:
            if cost < 90 and j not in assigned and i not in used:
                assigned[j] = self.tracks[i]
                used.add(i)
        labels = []
        for j, (box, vec, candidate) in enumerate(detections):
            t = assigned.get(j)
            if t is None:
                t = Track(box, vec, now, now, stamp)
                self.tracks.append(t)
            if (now - t.last > .55 or vec is None or t.vector is None or
                    float(vec @ t.vector) < .34):
                t.votes.clear()
            t.box, t.last = box, now
            t.hits += 1
            if vec is not None:
                t.vector = vec
            t.votes = (t.votes + [candidate])[-3:]
            t.name = candidate if candidate and t.votes == [candidate]*3 else None
            if t.name:
                if t.recorded != t.name:
                    if t.event_id is not None or now - self.seen.get(t.name, -100) >= 10:
                        t.event_id = log(t.stamp, t.name, t.event_id)
                    t.recorded = t.name
                self.seen[t.name] = now
            elif t.recorded is None and t.hits >= 3 and now - t.start >= 0.45:
                if frame is None:
                    t.event_id = log(t.stamp, UNKNOWN, None)
                else:
                    t.event_id = log(t.stamp, UNKNOWN, None, portrait(frame, box), stamp)
                t.recorded = UNKNOWN
            labels.append((box, t.name or UNKNOWN))
        return labels


def open_stream(url):
    return cv.VideoCapture(url, cv.CAP_FFMPEG, [
        cv.CAP_PROP_OPEN_TIMEOUT_MSEC, 6500, cv.CAP_PROP_READ_TIMEOUT_MSEC, 5000])


class Stream:
    """Baca di utas terpisah agar kamera tidak menumpuk bingkai lama."""
    def __init__(self, source, demo, gallery, messages):
        self.stop = threading.Event()
        self.latest = None
        self.result = None
        self.messages = messages
        self.gallery = gallery
        self.demo = demo
        self.reader = threading.Thread(target=self.read, args=(source,), daemon=True)
        self.worker = threading.Thread(target=self.process, daemon=True)
        self.worker.start()
        self.reader.start()

    def read(self, source):
        try:
            while not self.stop.is_set():
                self.messages.put(("status", "Membuka video…" if self.demo else "Menghubungkan…"))
                cap = None
                got_frame = False
                try:
                    cap = open_stream(source() if callable(source) else source)
                    fps = cap.get(cv.CAP_PROP_FPS)
                    fps = fps if 1 <= fps <= 120 else 25
                    idx = 0
                    origin = time.monotonic()
                    while cap.isOpened() and not self.stop.is_set():
                        ok, frame = cap.read()
                        if not ok:
                            break
                        if not got_frame:
                            got_frame = True
                            self.messages.put(("status", "Video uji" if self.demo else "Terhubung"))
                        if self.demo and self.stop.wait(max(0, origin + idx / fps - time.monotonic())):
                            return
                        now = time.monotonic()
                        self.latest = (frame, idx / fps if self.demo else now,
                                       datetime.now().isoformat(timespec="seconds"))
                        idx += 1
                except cv.error:
                    pass
                finally:
                    if cap is not None:
                        cap.release()
                if self.stop.is_set():
                    return
                if self.demo:
                    self.stop.wait(0.3)
                    self.messages.put(("end", "Video selesai" if got_frame else "Video gagal dibuka"))
                    return
                if not got_frame:
                    self.messages.put(("end", "Gagal terhubung"))
                    return
                self.messages.put(("status", "Menyambung ulang…"))
                self.stop.wait(2)
        except Exception:
            self.messages.put(("end", "Sumber video bermasalah"))

    def process(self):
        try:
            model = Vision()
            previous = None
            while not self.stop.wait(0.01):
                item = self.latest
                if item is None or item is previous:
                    continue
                previous = item
                image, now, stamp = item
                refs = self.gallery
                obs = model.observations(image, refs)
                self.result = image, now, stamp, obs, refs
        except Exception:
            self.messages.put(("end", "Model wajah gagal dijalankan"))

