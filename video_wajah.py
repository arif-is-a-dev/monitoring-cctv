"""Pendaftaran lokal video Monitoring CCTV."""
import time
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageTk
import numpy as np
from lintas import Vision, cv, validate_name, open_stream


def choose(samples):
    if len(samples) < 3:
        raise ValueError("Kurang dari 3 gambar layak. Dekatkan wajah dan gunakan cahaya yang cukup.")
    samples = sorted(samples, key=lambda s: -s[0])
    vectors = np.stack([s[1][0] for s in samples])
    sims = vectors @ vectors.T
    anchor = int(np.argmax((sims >= .55).sum(axis=1)))
    if np.mean(sims[anchor] >= .55) < .7:
        raise ValueError("Identitas kurang konsisten. Ulangi dengan satu orang sepanjang video.")
    keep = [anchor]
    for i in range(len(samples)):
        if sims[anchor,i] < .55:
            continue
        scores = sims[i, keep]
        if scores.max() >= .97 or scores.min() < .38:
            continue
        keep.append(i)
        if len(keep) == 15:
            break
    if len(keep) < 3:
        raise ValueError("Gambar terlalu serupa. Mulai dari depan dan menoleh perlahan ke kedua sisi.")
    return [samples[i] for i in keep]


def frames(source, stop, seconds=20):
    cap = None
    try:
        if isinstance(source, str):
            cap = open_stream(source)
            if not cap.isOpened():
                raise ValueError("Berkas video tidak dapat dibuka.")
            fps = cap.get(cv.CAP_PROP_FPS)
            fps = fps if 1 <= fps <= 150 else 25
            total = min(int(seconds*fps), int(cap.get(cv.CAP_PROP_FRAME_COUNT)) or int(seconds*fps))
            for i in range(total):
                if stop.is_set() or not cap.grab():
                    break
                if i % max(1, round(fps/5)) == 0:
                    ok, frame = cap.retrieve()
                    if ok:
                        yield frame, i/fps, (i+1)/total
            return
        if source is None:
            cap = cv.VideoCapture(0, cv.CAP_DSHOW)
            if not cap.isOpened():
                raise ValueError("Webcam tidak tersedia. Cek izin kamera atau tutup aplikasi lain.")
        start = time.monotonic()
        last = -1.
        while not stop.is_set():
            if cap is not None:
                ok, frame = cap.read()
                if not ok:
                    raise ValueError("Webcam tidak mengirim gambar.")
                ts = time.monotonic()
            else:
                if source.stop.is_set():
                    raise ValueError("CCTV terputus.")
                if stop.wait(.025) or source.latest is None:
                    continue
                frame, ts, _ = source.latest
            now = time.monotonic()
            if now-start >= seconds:
                break
            if ts < start or ts-last < .19 or now-ts > 1.0:
                continue
            last = ts
            yield frame, ts-start, (now-start)/seconds
    finally:
        if cap is not None:
            cap.release()


def collect(source, stop, progress):
    model = Vision()
    samples = []
    for frame, sec, fraction in frames(source, stop, 30 if isinstance(source,str) else 20):
        try:
            pair, face = model.sample(frame)
            gray = cv.cvtColor(face, cv.COLOR_BGR2GRAY)
            sharp = cv.Laplacian(gray, cv.CV_64F).var()
            if sharp >= 35 and 35 <= gray.mean() <= 225:
                samples.append((sharp, pair, face))
        except ValueError:
            pass
        progress(fraction, len(samples), cv.resize(frame, (240, max(1, round(240*frame.shape[0]/frame.shape[1])))))
    if not stop.is_set():
        return choose(samples)


def dialog(parent, app, name, saved, button, label):
    win = tk.Toplevel(parent)
    win.title("Monitoring CCTV  •  Video wajah")
    win.configure(bg="white", padx=18, pady=14)
    win.transient(parent)
    win.grab_set()
    win.resizable(False,False)
    label(win, "Pendaftaran video", 20, bold=True).pack(fill="x")
    label(win, "Satu orang dengan izin. Lihat ke depan, lalu menoleh perlahan.\n"
          "Kamera 20 detik  ·  Berkas 30 detik pertama  ·  Maksimal 15 contoh",
          14, justify="left").pack(fill="x",pady=(5,9))
    sources = tk.Frame(win,bg="white")
    sources.pack(fill="x")
    bar=ttk.Progressbar(win,maximum=100)
    bar.pack(fill="x",pady=10)
    canvas=tk.Canvas(win,width=480,height=220,bg="#102432",highlightthickness=0)
    canvas.pack()
    status=label(win,"",14,justify="left",wraplength=475)
    status.configure(height=3)
    status.pack(fill="x")
    actions=tk.Frame(win,bg="white")
    actions.pack(fill="x")
    stop=threading.Event()
    messages=queue.Queue()
    selected=[]
    images=[]
    busy=False
    buttons=[]
    def close():
        stop.set()
        win.destroy()
        parent.grab_set()
    def commit():
        try:
            canonical=app.store.add_video(name,[s[1] for s in selected])
        except ValueError as exc:
            messagebox.showwarning("Periksa contoh",str(exc),parent=win)
            return
        saved(canonical)
        close()
    def paint(frame,x,y,size):
        pic=Image.fromarray(cv.cvtColor(frame,cv.COLOR_BGR2RGB))
        pic.thumbnail(size)
        images.append(ImageTk.PhotoImage(pic,master=win))
        canvas.create_image(x,y,image=images[-1])
    def worker(src):
        def progress(*args):
            messages.put(("progress",args))
        try:
            data = collect(src,stop,progress)
            messages.put(("end",data))
        except ValueError as exc:
            messages.put(("end",str(exc)))
        except Exception:
            messages.put(("end","Gagal membaca video. Coba video lokal MP4 atau periksa kamera."))
    def start(kind):
        nonlocal busy
        if busy:
            return
        try:
            validate_name(name)
        except ValueError as exc:
            status.configure(text="Tutup jendela ini dan isi nama di Kelola wajah terlebih dahulu.")
            return
        if kind=="Video HP":
            src=filedialog.askopenfilename(parent=win,filetypes=[("Video","*.mp4 *.mov *.avi *.mkv")])
            if not src:
                return
        elif kind=="CCTV":
            src=app.stream
            if not src or app.demo or app.status!="Terhubung":
                status.configure(text="Hubungkan CCTV dahulu.")
                return
        else:
            src=None
        selected.clear()
        save.configure(state="disabled")
        busy=True
        for b in buttons:
            b.configure(state="disabled")
        status.configure(text="Memproses…")
        canvas.delete("all")
        images.clear()
        bar["value"]=0
        threading.Thread(target=worker,args=(src,),daemon=True).start()
        def poll():
            nonlocal busy
            while not messages.empty():
                tag,data=messages.get()
                if tag=="progress":
                    pct,n,frame=data
                    bar["value"]=100*pct
                    if frame is not None:
                        canvas.delete("all")
                        images.clear()
                        paint(frame,240,110,(470,218))
                    status.configure(text=f"{pct:.0%}   ·   {n} gambar layak")
                else:
                    busy=False
                    for b in buttons:
                        b.configure(state="normal")
                    bar["value"]=100
                    canvas.delete("all")
                    images.clear()
                    if isinstance(data,str):
                        status.configure(text=data)
                    elif data:
                        selected.extend(data)
                        for i,(_,_,face) in enumerate(data):
                            paint(face,48+96*(i%5),37+73*(i//5),(70,70))
                        status.configure(text=f"{len(data)} contoh untuk {name}. Pastikan semuanya orang yang sama sebelum menyimpan.")
                        save.configure(state="normal")
                    return
            win.after(80,poll)
        poll()
    for kind in ("CCTV","Webcam","Video HP"):
        b=button(sources,kind,lambda k=kind:start(k))
        b.pack(side="left",expand=True,fill="x",padx=2)
        buttons.append(b)
    save=button(actions,"Simpan satu label",commit,state="disabled")
    save.pack(side="right")
    button(actions,"Tutup",close,"#edf2f5","#102432").pack(side="left")
    win.protocol("WM_DELETE_WINDOW",close)
    status.configure(text=f"Nama: {name or 'belum diisi'}   ·   Pilih sumber video.")
    return win

