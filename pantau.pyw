"""Monitoring CCTV • Pemantau wajah lokal untuk EZVIZ CS-C6N."""
import ctypes
import io
import os
import queue
import threading
import time
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageTk

from lintas import (Store, Stream, Tracker, Vision, UNKNOWN, ANGLES, cv, photo_name,
                    camera_url, find_camera, validate_name)

BG = "#f0f3f6"
INK = "#112838"
MUTED = "#536b79"
DARK = "#102432"
EDGE = "#dae2e7"
PAPER = "#ffffff"
TEAL = "#007365"
MINT = "#62efd0"
GOLD = "#ffcf74"
FONT = "Segoe UI"


def label(parent, text, size=14, color=INK, bold=False, **opts):
    return tk.Label(parent, text=text, fg=color, bg=parent["bg"], anchor="w",
                    font=(FONT, -size, "bold" if bold else "normal"), **opts)


def button(parent, text, command, bg=TEAL, fg=PAPER, **opts):
    return tk.Button(parent, text=text, command=command, font=(FONT, -14, "bold"),
                     relief="flat", overrelief="flat", bd=0, highlightthickness=0,
                     bg=bg, fg=fg, activebackground="#c5eee6", activeforeground=INK,
                     cursor="hand2", padx=14, pady=8, **opts)


def entry(parent, **opts):
    return tk.Entry(parent, font=(FONT, -15), bg=PAPER, fg=INK,
                    relief="flat", highlightbackground="#b6c5ce", highlightthickness=1,
                    highlightcolor=TEAL, **opts)


def mark(canvas, x, y, r, color):
    for a in (-1, 1):
        for b in (-1, 1):
            canvas.create_line(x+a*r*.5, y+b*r, x+a*r, y+b*r,
                               x+a*r, y+b*r*.5, fill=color, width=3)
    k = r*.52
    canvas.create_oval(x-k, y-k, x+k, y+k, outline=color, width=3)
    canvas.create_oval(x-2, y-2, x+2, y+2, fill=color, outline="")


class App:
    def __init__(self, root, folder, history=False):
        self.root = root
        self.store = Store(folder)
        self.gallery = self.store.gallery()
        self.stream = None
        self.demo = False
        self.test_events = {}
        self.test_photos = {}
        self.thumbnails = {}
        self.page = 0
        self.viewer = None
        self.tracker = Tracker()
        self.last_prune = time.monotonic()
        self.dirty = False
        self.last_display = None
        self.status = "Siap"
        self.header_count = Counter(n for _, n, _ in self.gallery)
        root.title("Monitoring CCTV   •   Kamera IP   •   Video wajah")
        root.configure(bg=BG)
        root.geometry(f"{min(1180,root.winfo_screenwidth()-48)}x{min(735,root.winfo_screenheight()-95)}")
        root.minsize(930, 570)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = self.error

        header = tk.Frame(root, bg=DARK, padx=24, pady=15)
        header.pack(fill="x")
        logo = tk.Canvas(header, width=36, height=38, bg=DARK, highlightthickness=0)
        logo.pack(side="left")
        mark(logo, 17, 19, 14, MINT)
        label(header, "Monitoring CCTV", 20, PAPER, True).pack(side="left", padx=(9, 22))
        tk.Frame(header, bg="#3b5260", width=1, height=23).pack(side="left")
        label(header, "EZVIZ  /  ONVIF", 14, "#c6d6df", True).pack(side="left", padx=20)
        self.faces_btn = button(header, "", self.people, MINT, DARK)
        self.faces_btn.pack(side="right")
        self.count_names()
        label(header, "Pemrosesan lokal", 13, "#bbced7").pack(side="right", padx=20)

        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=20)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        top = tk.Frame(left, bg=BG)
        top.pack(fill="x", pady=(0, 12))
        label(top, "Tampilan kamera", 20, bold=True).pack(side="left")
        self.badge = label(top, "●  Siap", 14, MUTED, True)
        self.badge.pack(side="right")

        panel = tk.Frame(left, bg=PAPER, padx=16, pady=13)
        panel.pack(side="bottom", fill="x", pady=(14, 0))
        panel.columnconfigure((0, 1), weight=1)
        label(panel, "IP lokal kamera", 13, MUTED, True).grid(row=0, column=0, sticky="w")
        self.find_btn = button(panel, "Cari IP", self.discover, PAPER, TEAL)
        self.find_btn.configure(padx=1, pady=0, font=(FONT, -13, "bold"))
        self.find_btn.grid(row=0, column=0, sticky="e", padx=(0,12))
        self.searching = False
        self.ip = entry(panel, width=14)
        self.ip.grid(row=1, column=0, sticky="ew", ipady=7, padx=(0, 12), pady=6)
        self.ip.insert(0, self.store.get_ip())
        label(panel, "Sandi / kode verifikasi", 13, MUTED, True).grid(row=0, column=1, sticky="w")
        self.password = entry(panel, show="●", width=14)
        self.password.grid(row=1, column=1, sticky="ew", ipady=7, padx=(0, 12))
        self.password.bind("<Return>", lambda e: self.toggle() if not self.stream else None)
        self.start_btn = button(panel, "Hubungkan", self.toggle, width=11)
        self.start_btn.grid(row=1, column=2, sticky="ew")
        self.light = tk.BooleanVar()
        self.sub = tk.Checkbutton(panel, text="Aliran ringan", variable=self.light, bg=PAPER,
                                   activebackground=PAPER, fg=MUTED, font=(FONT, -13),
                                   cursor="hand2", bd=0, padx=0)
        self.sub.grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.help_btn = button(panel, "Bantuan koneksi", self.help, PAPER, TEAL)
        self.help_btn.configure(padx=0, pady=3)
        self.help_btn.grid(row=2, column=1, sticky="w")
        self.file_btn = button(panel, "Uji video…", self.video, PAPER, TEAL)
        self.file_btn.configure(pady=3)
        self.file_btn.grid(row=2, column=2, sticky="ew")
        self.canvas = tk.Canvas(left, bg="#10202b", bd=0, highlightthickness=0, width=1, height=1)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.redraw)

        right = tk.Frame(body, bg=PAPER, width=370)
        right.grid(row=0, column=1, sticky="ns")
        if history:
            left.grid_remove()
            right.grid(row=0,column=0,sticky="nsew")
            root.title("Monitoring CCTV  •  Log semua kamera")
            root.minsize(650,500)
            root.geometry("760x620")
        right.grid_propagate(False)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)
        self.log_title = label(right, "Log wajah", 20, bold=True)
        self.log_title.grid(row=0, column=0, sticky="w", padx=17, pady=(13, 0))
        panel_search = tk.Frame(right, bg=PAPER)
        panel_search.grid(row=1, column=0, sticky="ew", padx=13, pady=(2, 8))
        self.caption = label(panel_search, "", 13, MUTED)
        self.caption.pack(fill="x", pady=(0,5))
        self.mode = ttk.Combobox(panel_search, values=("Semua","Dikenal","Tidak dikenal","Ada foto"),
                                 state="readonly", width=13, font=(FONT,-13))
        self.mode.current(0)
        self.mode.pack(side="right", padx=(5,0), ipady=3)
        self.search_value = tk.StringVar(master=root)
        self.search = entry(panel_search, width=10, textvariable=self.search_value)
        self.search.pack(side="left", fill="x", expand=True, ipady=3)
        self.pending_search = None
        self.search_value.trace_add("write", lambda *_: self.filter_changed())
        self.search.bind("<Escape>", self.reset_filter)
        self.mode.bind("<<ComboboxSelected>>", self.filter_changed)
        area = tk.Frame(right, bg=PAPER)
        area.grid(row=2, column=0, sticky="nsew", padx=12)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", font=(FONT, -13), rowheight=47, background=PAPER,
                        fieldbackground=PAPER, foreground=INK, borderwidth=0)
        style.configure("Treeview.Heading", font=(FONT, -13, "bold"), foreground=MUTED,
                        background="#edf2f5", borderwidth=0, padding=(5, 6))
        style.map("Treeview", background=[("selected", "#d7f5ec")], foreground=[("selected", TEAL)])
        style.layout("Log.Treeview.Item", [("Treeitem.padding", {"sticky":"nswe",
                    "children":[("Treeitem.image", {"side":"left", "sticky":""})]})])
        self.log_list = ttk.Treeview(area, columns=("time", "camera", "name"), show="tree headings",
                                     style="Log.Treeview", height=1, selectmode="browse")
        self.log_list.heading("#0", text="Foto")
        self.log_list.column("#0", width=48, minwidth=48, stretch=False, anchor="center")
        self.history = history
        for key, title, width in [("time", "Waktu", 108), ("camera", "Kamera", 210 if history else 64), ("name", "Label", 102)]:
            self.log_list.heading(key, text=title, anchor="w")
            self.log_list.column(key, width=width, minwidth=60, anchor="w", stretch=True)
        self.log_list.tag_configure("unknown", foreground="#916121")
        self.log_list.tag_configure("known", foreground=TEAL)
        bar = ttk.Scrollbar(area, orient="vertical", command=self.log_list.yview)
        self.log_list.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.log_list.pack(fill="both", expand=True)
        self.log_list.bind("<Double-1>", self.detail)
        self.log_list.bind("<Return>", self.detail)
        self.log_list.bind("<ButtonRelease-1>", self.click_photo)
        self.empty = label(area, "Belum ada wajah tercatat", 14, MUTED)
        nav = tk.Frame(right, bg=PAPER)
        nav.grid(row=3, column=0, sticky="ew", padx=12, pady=(5, 2))
        self.prev = button(nav, "‹ Baru", lambda: self.turn_page(-1), PAPER, TEAL)
        self.prev.pack(side="left")
        self.next = button(nav, "Lama ›", lambda: self.turn_page(1), PAPER, TEAL)
        self.next.pack(side="right")
        for b in (self.prev, self.next):
            b.configure(padx=4, pady=2, font=(FONT,-13,"bold"))
        self.page_label = label(nav, "", 13, MUTED)
        self.page_label.pack(pady=3)
        self.zip_btn = button(right, "Ekspor log + foto (.zip)", lambda: self.export(True), "#dcf4ee", TEAL)
        self.zip_btn.grid(row=4, column=0, sticky="ew", padx=13, pady=(4, 0))
        actions = tk.Frame(right, bg=PAPER)
        actions.grid(row=5, column=0, sticky="ew", padx=12, pady=(3, 8))
        self.export_btn = button(actions, "Ekspor CSV", self.export, PAPER, TEAL)
        self.export_btn.pack(side="left")
        self.clear_btn = button(actions, "Hapus log", self.clear, PAPER, "#a54340")
        self.clear_btn.pack(side="right")
        self.refresh()
        self.timer = self.root.after(50, self.poll)

    def error(self, typ, value, tb):
        if self.stream:
            self.finish("Dihentikan")
        messagebox.showerror("Monitoring CCTV", f"Operasi gagal ({typ.__name__}). Periksa ruang penyimpanan dan izin berkas.")

    def count_names(self):
        self.header_count = Counter(n for _, n, _ in self.gallery)
        self.faces_btn.configure(text=f"Kelola wajah  ·  {len(self.header_count)}")

    def discover(self):
        answers = queue.SimpleQueue()
        self.searching = True
        self.find_btn.configure(text="Mencari…", state="disabled")
        def search():
            try:
                answers.put(find_camera())
            except OSError:
                answers.put([])
        def done():
            if answers.empty():
                self.root.after(150, done)
                return
            self.searching = False
            self.find_btn.configure(text="Cari IP", state="disabled" if self.stream else "normal")
            addresses = answers.get()
            if self.stream:
                return
            if not addresses:
                messagebox.showinfo("Belum ditemukan", "Kamera tidak merespons pencarian ONVIF. "
                    "Masukkan IP dari LAN Live View atau daftar perangkat di router. "
                    "RTSP tetap dapat berfungsi meski pencarian otomatis tidak tersedia.")
            elif len(addresses) == 1:
                ip = addresses[0]
                if messagebox.askyesno("Konfirmasi IP", f"Perangkat EZVIZ terdeteksi di {ip}. "
                    "Pastikan ini kamera Anda melalui aplikasi EZVIZ atau router. Gunakan alamat ini?"):
                    self.ip.delete(0, "end")
                    self.ip.insert(0, ip)
                    self.password.delete(0, "end")
                    self.password.focus_set()
            else:
                messagebox.showinfo("Beberapa kamera ditemukan",
                    "Cocokkan dengan informasi router lalu isi IP kamera Anda.\n\n" + "\n".join(addresses))
        threading.Thread(target=search, daemon=True).start()
        self.root.after(150, done)

    def help(self):
        if not self.password.get() and self.ip.get().strip()=="192.168.1.18":
            messagebox.showinfo("Kamera IP", "Kosongkan sandi untuk ONVIF langsung. Periksa kabel LAN dan IP jika gagal.")
            return
        messagebox.showinfo("Menghubungkan CS-C6N",
            "1. Sambungkan PC dan kamera ke jaringan lokal yang sama.\n\n"
            "2. Cari IP kamera di daftar perangkat router atau di EZVIZ → profil → Pengaturan → LAN Live View. Gunakan IP kamera, bukan IP PC atau IP publik.\n\n"
            "3. Isi kode verifikasi pada label kamera atau sandi lokal jika pernah diganti. Sandi akun EZVIZ tidak diperlukan.\n\n"
            "4. Klik Hubungkan. Pastikan RTSP tersedia dan aktif di kamera. Jika gambar tersendat, coba Aliran ringan.\n\n"
            "Label hanya muncul di jendela Monitoring CCTV. Jangan membuka port kamera ke internet.", parent=self.root)

    def people(self):
        win = tk.Toplevel(self.root)
        win.title("Kelola wajah  •  Monitoring CCTV")
        win.configure(bg=PAPER, padx=18, pady=16)
        win.transient(self.root)
        win.grab_set()
        win.resizable(False, False)
        side = tk.Frame(win, bg=BG, padx=12, pady=12)
        side.pack(side="left", fill="y", padx=(0, 20))
        label(side, "Wajah terdaftar", 17, bold=True).pack(fill="x")
        names = tk.Listbox(side, height=6, width=23, bd=0, bg=BG, fg=INK,
                           font=(FONT, -14), selectbackground=TEAL, highlightthickness=0,
                           activestyle="none", exportselection=False)
        names.pack(fill="both", expand=True, pady=8)
        main = tk.Frame(win, bg=PAPER)
        main.pack(side="right", fill="both")
        label(main, "Satu nama untuk semua sudut", 20, bold=True).pack(fill="x")
        label(main, "Masukkan nama atau pilih dari daftar. Ambil contoh orang yang sama\n"
              "dengan izinnya. Saat menoleh, usahakan kedua mata tetap terlihat.",
              14, MUTED, justify="left").pack(fill="x", pady=(4, 10))
        field = tk.Frame(main, bg=PAPER)
        field.pack(fill="x")
        label(field, "Nama", 14, bold=True).pack(side="left", padx=(0, 12))
        value = tk.StringVar()
        name = entry(field, textvariable=value)
        name.pack(side="left", fill="x", expand=True, ipady=5)
        saved = label(main, "", 13, TEAL)
        saved.pack(fill="x", pady=(5, 8))
        cards = tk.Frame(main, bg=PAPER)
        cards.pack(fill="x")
        views, thumbs, camera_buttons, reset_buttons = {}, {}, {}, {}
        model = None
        positions = self.store.angles()
        info = label(main, "", 13, MUTED)
        key = lambda: " ".join(value.get().split()).casefold()

        def summary(*_):
            matches = [i for i, n, _ in self.gallery if n.casefold() == key()]
            known = {positions.get(i) for i in matches}
            angles = ", ".join(a for a in ANGLES if a in known)
            if matches:
                saved.configure(text=f"{len(matches)} contoh tersimpan" +
                                (f"   ·   {angles}" if angles else "   ·   tanpa keterangan sudut"))
            else:
                saved.configure(text="Satu sudut sudah cukup. Tambahkan sudut lain kapan saja.")
            save_btn.configure(state="normal" if views and key() else "disabled")

        def reload_list():
            names.delete(0, "end")
            for n, count in self.header_count.items():
                names.insert("end", f" {n}   ·   {count}")

        def select_person(event=None):
            if names.curselection():
                value.set(list(self.header_count)[names.curselection()[0]])

        def reset(angle):
            views.pop(angle, None)
            preview = thumbs[angle]
            preview.delete("all")
            preview.photo = None
            mark(preview, 55, 45, 14, "#90a8b4")
            reset_buttons[angle].configure(state="disabled")
            names.configure(state="disabled" if views else "normal")
            info.configure(text=f"{len(views)} sudut siap disimpan." if views else "Pilih foto atau ambil satu wajah dari kamera.")
            summary()

        def take(angle, live):
            nonlocal model
            try:
                if live:
                    if not self.stream or self.demo or self.status != "Terhubung" or not self.stream.latest:
                        raise ValueError("Hubungkan kamera terlebih dahulu.")
                    src, stamp, _ = self.stream.latest
                    if time.monotonic() - stamp > 1.2:
                        raise ValueError("Gambar belum diperbarui. Tunggu video kembali lancar.")
                else:
                    src = filedialog.askopenfilename(parent=win, title=f"Pilih foto • {angle}",
                            filetypes=[("Foto", "*.jpg *.jpeg *.png *.webp *.bmp")])
                    if not src:
                        return
                if model is None:
                    model = Vision()
                pair, face = model.sample(src)
                preview = thumbs[angle]
                image = Image.fromarray(cv.cvtColor(face, cv.COLOR_BGR2RGB)).resize((90, 90))
                preview.photo = ImageTk.PhotoImage(image, master=win)
                preview.delete("all")
                preview.create_image(55, 45, image=preview.photo)
                views[angle] = pair
                names.configure(state="disabled")
                reset_buttons[angle].configure(state="normal")
                info.configure(text=f"{len(views)} sudut dipilih. Periksa wajah dan nama sebelum menyimpan.")
                summary()
            except ValueError as err:
                messagebox.showwarning("Coba lagi", str(err), parent=win)
            except (OSError, cv.error):
                messagebox.showwarning("Gambar gagal dibaca", "Coba foto atau posisi lain.", parent=win)

        def save():
            nonlocal positions
            try:
                n = validate_name(value.get())
                # Minta pengguna memeriksa sudut yang sangat berbeda sebelum digabung.
                refs = [v for _, old, v in self.store.gallery(True) if old.casefold() == key()]
                doubtful = False
                for pair in views.values():
                    if refs and max(float(x @ y) for x in pair for y in refs) < 0.43:
                        doubtful = True
                    refs.extend(pair)
                if doubtful:
                    messagebox.showwarning("Periksa wajah", f"Contoh terlalu berbeda untuk digabung ke {n}. Coba foto lebih jelas.", parent=win)
                    return
                n = self.store.add_views(n, views)
                self.reload_faces()
                positions = self.store.angles()
                for a in ANGLES:
                    reset(a)
                reload_list()
                value.set(n)
                info.configure(text=f"Contoh disimpan untuk {n}.", fg=TEAL)
            except ValueError as err:
                messagebox.showwarning("Periksa data", str(err), parent=win)

        def remove():
            if not names.curselection() or views:
                messagebox.showinfo("Hapus wajah", "Selesaikan contoh baru lalu pilih nama di daftar.", parent=win)
                return
            n = list(self.header_count)[names.curselection()[0]]
            if messagebox.askyesno("Hapus wajah", f"Hapus semua sudut untuk {n}? Log lama tetap tersimpan.", parent=win):
                self.store.delete_faces(n)
                self.reload_faces(removed=n)
                value.set("")
                reload_list()
                info.configure(text=f"Contoh untuk {n} telah dihapus.")

        def done():
            if not views or messagebox.askyesno("Contoh belum disimpan",
                    "Tutup dan batalkan contoh yang belum disimpan?", parent=win):
                views.clear()
                win.destroy()

        def update_video():
            live = self.stream is not None and not self.demo and self.status == "Terhubung"
            for b in camera_buttons.values():
                b.configure(state="normal" if live else "disabled")
            if live and self.last_display:
                frame = self.last_display[0]
                h, w = frame.shape[:2]
                scale = min(184/w, 108/h)
                small = cv.resize(frame, (max(1, int(w*scale)), max(1, int(h*scale))))
                mini.photo = ImageTk.PhotoImage(Image.fromarray(cv.cvtColor(small, cv.COLOR_BGR2RGB)), master=win)
                mini.itemconfigure(view, image=mini.photo)
                mini.itemconfigure(note, state="hidden")
            else:
                mini.itemconfigure(view, image="")
                mini.itemconfigure(note, state="normal")
            win.after(180, update_video)

        def video_menu():
            from video_wajah import dialog
            if views:
                messagebox.showinfo("Video", "Simpan atau batalkan contoh foto dahulu.", parent=win)
                return
            def saved_video(n):
                nonlocal positions
                self.reload_faces()
                positions = self.store.angles()
                reload_list()
                value.set(n)
                info.configure(text=f"Video disimpan sebagai ciri wajah untuk {n}.")
            dialog(win, self, " ".join(value.get().split()), saved_video, button, label)
        names.bind("<<ListboxSelect>>", select_person)
        button(side, "Daftar via video", video_menu).pack(fill="x", pady=5)
        button(side, "Hapus pilihan", remove, BG, "#a54340").pack(fill="x")
        mini = tk.Canvas(side, width=184, height=108, bg=DARK, highlightthickness=0)
        mini.pack(pady=(14, 0))
        view = mini.create_image(92, 54)
        note = mini.create_text(92, 54, text="Kamera belum aktif", font=(FONT, -13), fill=PAPER)
        for i, a in enumerate(ANGLES):
            cards.columnconfigure(i, weight=1, uniform="face")
            card = tk.Frame(cards, bg=BG, padx=6, pady=6)
            card.grid(row=0, column=i, sticky="ew", padx=3)
            label(card, a, 15, bold=True).pack(pady=(0, 4))
            thumbs[a] = tk.Canvas(card, width=110, height=90, bg="#e2eaef", highlightthickness=0)
            thumbs[a].pack()
            camera_buttons[a] = button(card, "Ambil CCTV", lambda angle=a: take(angle, True), "#d8eee9", TEAL)
            camera_buttons[a].pack(fill="x", pady=(6, 3))
            button(card, "Pilih foto…", lambda angle=a: take(angle, False), PAPER, TEAL).pack(fill="x")
            reset_buttons[a] = button(card, "Batal", lambda angle=a: reset(angle), BG, MUTED)
            reset_buttons[a].configure(pady=2, font=(FONT, -13))
            reset_buttons[a].pack(fill="x")
        info.pack(fill="x", pady=(9, 8))
        row = tk.Frame(main, bg=PAPER)
        row.pack(fill="x")
        save_btn = button(row, "Simpan satu label", save)
        save_btn.pack(side="right")
        button(row, "Selesai", done, BG, INK).pack(side="left")
        win.protocol("WM_DELETE_WINDOW", done)
        value.trace_add("write", summary)
        reload_list()
        for a in ANGLES:
            reset(a)
        update_video()
        name.focus_set()
        return win

    def reload_faces(self, removed=None):
        self.gallery = self.store.gallery()
        self.count_names()
        if self.stream:
            self.stream.gallery = self.store.gallery(include_mirrors=True)
        if removed:
            self.tracker.tracks = [t for t in self.tracker.tracks
                                   if removed not in (t.name, t.recorded) and removed not in t.votes]
            self.tracker.seen.pop(removed, None)

    def standby(self):
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        c.delete("all")
        for x in range(w//2 % 44, w, 44):
            c.create_line(x, 0, x, h, fill="#152934")
        for y in range(h//2 % 44, h, 44):
            c.create_line(0, y, w, y, fill="#152934")
        for x, a in [(20, 1), (w-20, -1)]:
            for y, b in [(20, 1), (h-20, -1)]:
                c.create_line(x+24*a, y, x, y, x, y+24*b, fill="#567583", width=2)
        mark(c, w/2, h/2-42, 24, MINT)
        title = self.status if self.status != "Siap" else "Kamera belum terhubung"
        if self.demo:
            hint = "Log uji hanya tampil sementara."
        elif self.stream:
            hint = "Menunggu gambar dari kamera."
        else:
            hint = "Isi IP lokal dan sandi kamera, atau pilih Uji video."
        c.create_text(w/2, h/2+12, text=title, font=(FONT, -21, "bold"), fill=PAPER)
        c.create_text(w/2, h/2+46, text=hint, font=(FONT, -14), fill="#b0cad5")

    def redraw(self, event=None):
        if self.last_display is None:
            self.standby()
        else:
            self.draw(*self.last_display)

    def draw(self, image, labels):
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        ih, iw = image.shape[:2]
        s = min(w/iw, h/ih)
        pw, ph = max(1, int(iw*s)), max(1, int(ih*s))
        x0, y0 = (w-pw)//2, (h-ph)//2
        rgb = cv.cvtColor(cv.resize(image, (pw, ph)), cv.COLOR_BGR2RGB)
        photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        c.delete("all")
        c.create_image(x0, y0, image=photo, anchor="nw")
        self.photo = photo
        for (x, y, bw, bh), name in labels:
            col = GOLD if name == UNKNOWN else MINT
            left, top = max(x0, x0+x*s), max(y0, y0+y*s)
            right, bottom = min(x0+pw, x0+(x+bw)*s), min(y0+ph, y0+(y+bh)*s)
            c.create_rectangle(left, top, right, bottom, outline=col, width=2)
            text = c.create_text(left+7, max(6, top-24), text=name, fill=DARK,
                                 font=(FONT, -15, "bold"), anchor="nw")
            edge = c.bbox(text)
            if edge[2] > w-7:
                c.move(text, w-7-edge[2], 0)
            a, b, d, e = c.bbox(text)
            bg = c.create_rectangle(a-6, b-3, d+6, e+3, fill=col, outline="")
            c.tag_lower(bg, text)

    def reset_filter(self, event=None):
        self.search.delete(0, "end")
        self.mode.current(0)
        self.filter_changed()

    def filter_changed(self, event=None):
        if self.pending_search:
            self.root.after_cancel(self.pending_search)
        def apply():
            self.pending_search = None
            self.page = 0
            self.refresh()
            self.log_list.yview_moveto(0)
        self.pending_search = self.root.after(250, apply)

    def turn_page(self, step):
        self.page = max(0, self.page + step)
        self.refresh()
        self.log_list.yview_moveto(0)

    def photo_bytes(self, key):
        if self.demo:
            return self.test_photos.get(key, (None, None))[1]
        return self.store.photo(key)

    def refresh(self):
        self.dirty = False
        selected = self.log_list.focus()
        scroll = self.log_list.yview()[0]
        self.log_list.delete(*self.log_list.get_children())
        self.log_title.configure(text="Log uji" if self.demo else "Log wajah")
        self.search.configure(state="disabled" if self.demo else "normal")
        self.mode.configure(state="disabled" if self.demo else "readonly")
        query, mode = self.search.get().strip(), self.mode.get()
        filtered = not self.demo and bool(query or mode != "Semua")
        self.caption.configure(text="Sementara  ·  tidak disimpan" if self.demo else
            ("Ekspor sesuai filter  ·  Esc untuk reset" if filtered else "Cari nama, tanggal (DD/MM), atau jam"))
        self.empty.configure(text="Tidak ada hasil yang cocok" if filtered else "Belum ada wajah tercatat")
        if self.demo:
            entries = [(i, *v, self.test_photos.get(i, (None,))[0])
                       for i, v in reversed(self.test_events.items())]
        else:
            entries = list(self.store.log_page(101, self.page * 100, query, mode))
            if not entries and self.page:
                self.page = 0
                entries = list(self.store.log_page(101, 0, query, mode))
        self.current_rows = [(stamp, name) for _, stamp, name, _ in entries[:100]]
        self.log_rows = {}
        thumbs = {}
        for key, stamp, name, captured in entries[:100]:
            item = ("test" if self.demo else "log") + str(key)
            self.log_rows[item] = (key, stamp, name, captured)
            date = stamp[8:10]+"/"+stamp[5:7]+"  "+stamp[11:19] if not self.demo else stamp
            options = {}
            if captured:
                thumb = self.thumbnails.get(item)
                if thumb is None:
                    data = self.photo_bytes(key)
                    if data:
                        with Image.open(io.BytesIO(data)) as img:
                            thumb = ImageTk.PhotoImage(img.resize((39, 39), Image.Resampling.LANCZOS))
                if thumb:
                    thumbs[item] = thumb
                    options["image"] = thumb
            source = "Uji" if self.demo else self.store.camera(key)
            if not self.history:
                source = source.split(" · ")[0].replace("Kamera ", "K")
            self.log_list.insert("", "end", iid=item, values=(date, source, name),
                                 tags=("unknown" if name == UNKNOWN else "known",), **options)
        self.thumbnails = thumbs
        if selected in self.log_rows:
            self.log_list.selection_set(selected)
            self.log_list.focus(selected)
        self.log_list.yview_moveto(scroll)
        if entries:
            self.empty.place_forget()
        else:
            self.empty.place(relx=.5, rely=.4, anchor="center")
        self.prev.configure(state="normal" if self.page else "disabled")
        self.next.configure(state="normal" if len(entries) > 100 else "disabled")
        self.page_label.configure(text="100 terbaru" if self.demo else f"Halaman {self.page+1}")
        self.clear_btn.configure(text="Tutup uji" if self.demo else ("Reset filter" if filtered else "Hapus log"),
                                 command=self.reset_filter if filtered else self.clear, fg=TEAL if filtered else "#a54340")
        for b in (self.export_btn, self.zip_btn):
            b.configure(state="disabled" if self.demo or not entries else "normal")

    def click_photo(self, event):
        item = self.log_list.identify_row(event.y)
        if self.log_list.identify_column(event.x) == "#0" and item in self.thumbnails:
            self.detail(event)

    def close_detail(self):
        if self.viewer is not None:
            self.viewer.destroy()
            self.viewer = None

    def detail(self, event):
        item = self.log_list.focus() if getattr(event, "keysym", None) == "Return" else self.log_list.identify_row(event.y)
        if item not in self.log_rows:
            return
        key, stamp, name, captured = self.log_rows[item]
        data = self.photo_bytes(key) if captured else None
        self.close_detail()
        win = self.viewer = tk.Toplevel(self.root)
        win.title("Detail log  •  Monitoring CCTV")
        win.transient(self.root)
        win.configure(bg=PAPER, padx=18, pady=16)
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self.close_detail)
        win.bind("<Escape>", lambda e: self.close_detail())
        win.event_key = key
        label(win, name, 20, INK, True).pack(fill="x")
        if not self.demo:
            label(win, self.store.camera(key), 14, TEAL, True).pack(fill="x")
        label(win, "Terdeteksi   " + stamp.replace("T", " "), 14, MUTED).pack(fill="x", pady=(3, 8))
        if data:
            with Image.open(io.BytesIO(data)) as im:
                size = min(480, self.root.winfo_screenheight()-260, max(300, im.width))
                win.preview = ImageTk.PhotoImage(im.resize((size, size), Image.Resampling.LANCZOS), master=win)
            tk.Label(win, image=win.preview, bg=BG, bd=0).pack()
            label(win, "Foto   " + captured.replace("T", " "), 13, MUTED).pack(fill="x", pady=(7, 8))
        else:
            label(win, "Tidak ada foto untuk log ini.", 14, MUTED).pack(fill="x", pady=12)
        actions = tk.Frame(win, bg=PAPER)
        actions.pack(fill="x")
        if data and not self.demo:
            def save():
                dest = filedialog.asksaveasfilename(parent=win, title="Simpan salinan JPG tanpa enkripsi",
                    defaultextension=".jpg", initialfile=photo_name(key, captured), filetypes=[("Foto JPG", "*.jpg")])
                if dest and self.viewer is win:
                    try:
                        Path(dest).write_bytes(data)
                    except OSError:
                        messagebox.showerror("Simpan foto", "Tidak bisa menulis foto. Pilih lokasi lain.", parent=win)
            button(actions, "Simpan JPG", save).pack(side="left")
        button(actions, "Tutup", self.close_detail, BG, INK).pack(side="right")
        return win

    def record(self, stamp, name, event_id, photo=None, captured=None):
        self.dirty = True
        if event_id and self.viewer is not None and self.viewer.event_key == event_id:
            self.close_detail()
        if self.demo:
            key = event_id or len(self.test_events)+1
            self.test_events[key] = (stamp, name)
            if photo and name == UNKNOWN:
                self.test_photos[key] = (captured, photo)
            else:
                self.test_photos.pop(key, None)
            self.test_photos.pop(len(self.test_events)-100, None)
            return key
        return self.store.log(stamp, name, event_id, photo, captured, self.ip.get().strip() or None)

    def export(self, photos=False):
        if self.demo:
            return
        filters = self.search.get().strip(), self.mode.get()
        ext = ".zip" if photos else ".csv"
        path = filedialog.asksaveasfilename(title="Simpan log dan foto tanpa enkripsi" if photos else "Simpan log tanpa enkripsi",
                defaultextension=ext, initialfile="Log-Monitoring CCTV"+ext,
                filetypes=[("ZIP" if photos else "CSV", "*"+ext)])
        if path:
            try:
                if photos:
                    self.store.export_zip(path, *filters)
                else:
                    self.store.export(path, *filters)
            except OSError:
                messagebox.showerror("Gagal mengekspor", "Periksa izin dan ruang penyimpanan di lokasi tujuan.")
                return
            messagebox.showinfo("Ekspor selesai", "Berkas tersimpan tanpa enkripsi. Jaga kerahasiaannya.")

    def clear(self):
        if self.demo:
            self.close_detail()
            self.finish("Siap")
            self.demo = False
            self.test_events.clear()
            self.test_photos.clear()
            self.last_display = None
            self.redraw()
        elif messagebox.askyesno("Hapus log", "Hapus semua log beserta foto di PC ini? Wajah terdaftar tetap tersedia."):
            self.close_detail()
            self.store.clear()
            self.tracker = Tracker()
            self.page = 0
        self.refresh()

    def state(self, text):
        self.status = text
        self.badge.configure(text="●  "+text, fg=TEAL if text in ("Terhubung", "Video uji") else MUTED)
        if text == "Terhubung":
            self.store.save_ip(self.ip.get())
        if text == "Menyambung ulang…":
            self.last_display = None
        if not self.last_display:
            self.standby()

    def toggle(self):
        if self.stream:
            self.finish("Dihentikan")
            return
        try:
            if self.ip.get().strip()=="192.168.1.18" and not self.password.get():
                from onvif_lokal import get_uri
                source = lambda: get_uri("192.168.1.18")
            else:
                source = camera_url(self.ip.get(), self.password.get(), "sub" if self.light.get() else "main")
        except ValueError as exc:
            messagebox.showwarning("Periksa koneksi", str(exc))
            return
        self.password.delete(0, "end")
        self.start(source, False)

    def video(self):
        path = filedialog.askopenfilename(title="Uji video lokal", filetypes=[("Video", "*.mp4 *.avi *.mov *.mkv")])
        if path:
            self.start(path, True)

    def controls(self, active):
        self.find_btn.configure(state="disabled" if active or self.searching else "normal")
        for el in (self.ip, self.password, self.file_btn, self.sub):
            el.configure(state="disabled" if active else "normal")
        self.start_btn.configure(text="Hentikan" if active else "Hubungkan",
                                 bg="#a54340" if active else TEAL)

    def start(self, source, demo):
        self.close_detail()
        self.page = 0
        self.thumbnails.clear()
        self.test_photos.clear()
        self.demo = demo
        self.tracker = Tracker()
        self.test_events.clear()
        self.last_display = None
        self.refresh()
        self.controls(True)
        self.messages = queue.SimpleQueue()
        self.stream = Stream(source, demo, self.store.gallery(include_mirrors=True), self.messages)
        self.state("Menyiapkan…")

    def finish(self, msg):
        if self.stream:
            self.stream.stop.set()
            self.stream = None
        self.tracker = Tracker()
        if msg != "Video selesai":
            self.last_display = None
            self.photo = None
        self.controls(False)
        self.state(msg)

    def poll(self):
        try:
            if time.monotonic() - self.last_prune > 3600:
                self.last_prune = time.monotonic()
                self.store.prune()
                self.refresh()
            while self.stream and not self.messages.empty():
                kind, value = self.messages.get()
                if kind == "end":
                    self.finish(value)
                    if value == "Gagal terhubung":
                        self.help()
                    return
                self.state(value)
            if self.stream and self.stream.result is not None:
                item = self.stream.result
                if item is not getattr(self, "processed", None):
                    self.processed = item
                    frame, now, stamp, detections, refs = item
                    if refs is not self.stream.gallery:
                        return
                    if self.demo:
                        stamp = time.strftime("%H:%M:%S", time.gmtime(now))
                    labels = self.tracker.update(detections, now, stamp, self.record, frame)
                    self.last_display = (frame, labels)
                    self.draw(frame, labels)
                    if self.dirty:
                        self.refresh()
            if not self.stream:
                self.processed = None
        finally:
            self.timer = self.root.after(40, self.poll)

    def close(self):
        self.root.after_cancel(self.timer)
        if self.pending_search:
            self.root.after_cancel(self.pending_search)
        if self.stream:
            self.stream.stop.set()
        self.store.db.close()
        self.root.destroy()


if __name__ == "__main__":
    ctypes.windll.user32.SetProcessDPIAware()
    window = tk.Tk()
    try:
        app = App(window, Path(os.environ["LOCALAPPDATA"]) / "LintasC6N")
    except Exception as exc:
        window.withdraw()
        messagebox.showerror("Monitoring CCTV", f"Gagal membuka aplikasi ({type(exc).__name__}). Periksa izin folder dan akun Windows.")
        window.destroy()
    else:
        window.mainloop()

