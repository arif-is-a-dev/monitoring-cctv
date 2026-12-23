import tkinter as tk
from tkinter import ttk,messagebox
from threading import Thread
from queue import SimpleQueue
from studio import STUDIOS,AREAS,Session
from coaching import MODELS,request,store_key

DARK="#102632"
INK="#163343"
GREEN="#007767"
BG="#eff4f6"

def panel(app,ips):
    coach=app.coach
    w=app.studio_win=tk.Toplevel(app.root,bg=BG)
    w.title("Monitoring CCTV • Studio AI")
    w.transient(app.root)
    w.geometry("820x610")
    w.minsize(730,550)
    def text(parent,s,size=14,fg=INK,bold=False,**kw):
        return tk.Label(parent,text=s,bg=parent["bg"],fg=fg,anchor="w",justify="left",
                         font=("Segoe UI",-size,"bold" if bold else "normal"),**kw)
    def button(parent,title,fn):
        return tk.Button(parent,text=title,command=fn,bg=GREEN,fg="white",relief="flat",bd=0,
                         font=("Segoe UI",-14,"bold"),cursor="hand2",padx=12,pady=6)
    top=tk.Frame(w,bg=DARK,padx=18,pady=10)
    top.pack(fill="x")
    text(top,"Studio AI",21,"white",True).pack(side="left")
    badge=text(top,"",14,"#75ebcd",True)
    badge.pack(side="right")
    book=ttk.Notebook(w)
    book.pack(fill="both",expand=True,padx=14,pady=12)
    main=tk.Frame(book,bg="white",padx=16,pady=10)
    settings=tk.Frame(book,bg="white",padx=18,pady=12)
    book.add(main,text="   Pantau studio   ")
    book.add(settings,text="   Pengaturan DeepSeek   ")
    selected=tk.IntVar(w,value=1)
    rows={}
    def toggle(i):
        if i in app.sessions:
            app.sessions.pop(i).close()
        else:
            app.sessions[i]=Session(i,ips[i],coach)
        selected.set(i)
    main.columnconfigure(1,weight=1)
    text(main,"Pilih studio untuk membaca transkrip dan saran. Mulai hanya dengan sepengetahuan host.",13).grid(row=0,columnspan=3,sticky="w",pady=(0,6))
    for r,i in enumerate(STUDIOS,1):
        tk.Radiobutton(main,text=f"K{i+1:02}   {AREAS[i]}",value=i,variable=selected,bg="white",
                       font=("Segoe UI",-14,"bold"),fg=INK).grid(row=r,column=0,sticky="w")
        state=text(main,"",13)
        state.grid(row=r,column=1,sticky="w",padx=12)
        b=button(main,"Mulai",lambda i=i:toggle(i))
        b.grid(row=r,column=2,sticky="ew",pady=2)
        rows[i]=state,b
    info=text(main,"",14,GREEN,True)
    info.grid(row=5,columnspan=3,sticky="w",pady=(9,3))
    def box(row):
        b=tk.Text(main,height=4,width=60,wrap="word",bg=BG,fg=INK,relief="flat",padx=10,pady=6,font=("Segoe UI",-14))
        b.grid(row=row,columnspan=3,sticky="nsew")
        main.rowconfigure(row,weight=1)
        return b
    transcript=box(6)
    text(main,"Saran DeepSeek",14,GREEN,True).grid(row=7,columnspan=3,sticky="w",pady=(8,3))
    answer=box(8)
    text(main,"Menutup panel tidak menghentikan sesi. Klik Hentikan untuk mengakhiri analisis studio.",13).grid(row=9,columnspan=3,sticky="w",pady=6)
    def fill(widget,value):
        if widget.get("1.0","end-1c")!=value:
            widget.configure(state="normal")
            widget.delete("1.0","end")
            widget.insert("end",value)
            widget.configure(state="disabled")
            widget.see("end")
    settings.columnconfigure(1,weight=1)
    text(settings,"Geraikita   /   ai.geraikita.com/v1",17,INK,True).grid(row=0,columnspan=2,sticky="w",pady=(0,8))
    fields={}
    def field(row,title,k,widget):
        text(settings,title).grid(row=row,column=0,sticky="w",pady=5,padx=(0,16))
        widget.grid(row=row,column=1,sticky="ew",ipady=3)
        fields[k]=widget
        if k in coach.cfg:
            if k=="model":widget.set(coach.cfg[k])
            else:widget.insert(0,str(coach.cfg[k]))
    field(1,"Model", "model",ttk.Combobox(settings,values=MODELS,state="readonly"))
    field(2,"Ganti kunci API (opsional)","key",ttk.Entry(settings,show="●"))
    limits={"silence":(5,180),"repeat":(2,30),"interval":(30,900),"limit":(1,500)}
    for r,(k,title) in enumerate(zip(limits,("Jeda bicara (detik)","Pengulangan frasa / 2 menit","Interval API per studio (detik)","Batas panggilan per buka aplikasi")),3):
        low,high=limits[k]
        field(r,title,k,ttk.Spinbox(settings,from_=low,to=high))
    field(7,"Fokus saran","focus",ttk.Entry(settings))
    enabled=tk.BooleanVar(w,value=coach.enabled)
    tk.Checkbutton(settings,text="Kirim transkrip studio aktif ke Geraikita untuk saran DeepSeek",
        bg="white",fg=INK,variable=enabled,font=("Segoe UI",-14,"bold")).grid(row=8,columnspan=2,sticky="w",pady=(10,4))
    text(settings,"Whisper memproses suara di PC. Teks dan fokus saran dikirim ke penyedia bila dicentang.\n"
         "Berlaku untuk semua sesi studio yang aktif. Audio dan video tidak dikirim. Biaya sesuai token.\n"
         "Pengiriman otomatis mati saat aplikasi dibuka ulang. Batas berlaku bersama untuk empat studio.",13).grid(row=9,columnspan=2,sticky="w")
    actions=tk.Frame(settings,bg="white")
    actions.grid(row=10,columnspan=2,sticky="ew",pady=10)
    notice=text(settings,"Kunci tersimpan di akun Windows." if coach.key else "Belum ada kunci.",13,GREEN,wraplength=670)
    notice.grid(row=11,columnspan=2,sticky="w")
    results=SimpleQueue()
    def save():
        try:
            cfg={k:fields[k].get().strip() for k in coach.cfg}
            for k,(lo,hi) in limits.items():
                if not cfg[k].isdigit() or not lo<=int(cfg[k])<=hi:
                    fields[k].focus_set()
                    raise ValueError(f"Isi kolom yang dipilih dengan angka {lo} sampai {hi}.")
                cfg[k]=int(cfg[k])
            cfg["focus"]=cfg["focus"][:240]
            key=fields["key"].get().strip() or coach.key
            if enabled.get() and not key:raise ValueError("Isi kunci API terlebih dahulu.")
            if key!=coach.key:
                store_key(key)
                coach.key=key
                fields["key"].delete(0,"end")
            coach.configure(cfg,enabled.get())
            notice.configure(text="Tersimpan. "+("Pengiriman transkrip aktif." if coach.enabled else "Mode lokal aktif."))
            return True
        except (OSError,ValueError) as exc:
            notice.configure(text=str(exc))
    def forget():
        if messagebox.askyesno("Hapus kunci","Hapus kunci lokal dan hentikan pengiriman?",parent=w):
            coach.configure(coach.cfg,False)
            enabled.set(False)
            store_key("")
            coach.key=""
            fields["key"].delete(0,"end")
            notice.configure(text="Kunci lokal dihapus.")
    def test():
        if not save():return
        if not coach.key:
            notice.configure(text="Isi kunci untuk menguji koneksi.")
            return
        with coach.lock:
            if coach.sent>=coach.cfg["limit"]:
                notice.configure(text="Batas panggilan tercapai.")
                return
            coach.sent+=1
        test_btn.configure(state="disabled")
        notice.configure(text="Menguji teks fiktif…")
        key,cfg=coach.key,coach.cfg
        Thread(target=lambda:results.put(request(key,cfg,"Contoh fiktif: Ayo kak checkout. Ayo kak checkout.")),daemon=True).start()
    button(actions,"Simpan",save).pack(side="left")
    test_btn=button(actions,"Simpan & uji (berbayar)",test)
    test_btn.pack(side="left",padx=10)
    button(actions,"Hapus kunci",forget).pack(side="right")
    def tick():
        badge.configure(text=("DeepSeek aktif" if coach.enabled else "Mode lokal")+f"    ·    API {coach.sent}/{coach.cfg['limit']}")
        while not results.empty():
            notice.configure(text=results.get()[:160])
            test_btn.configure(state="normal")
        for i,(state,b) in rows.items():
            sess=app.sessions.get(i)
            msg,alert=sess.status() if sess else ("Nonaktif",False)
            transcript_text,repeated=sess.channel.summary() if sess else ("","")
            state.configure(text=msg+("   •   Repetisi" if repeated else ""),fg="#a34810" if alert or repeated else GREEN)
            b.configure(text="Hentikan" if sess else "Mulai")
            if selected.get()==i:
                info.configure(text=AREAS[i]+"   ·   "+(repeated or "Transkrip 2 menit terakhir"))
                fill(transcript,transcript_text[-1800:] or ("Menunggu ucapan…" if sess else "Sesi belum dimulai."))
                suggestion=(sess.channel.note or ("Menganalisis…" if sess.channel.busy else sess.channel.suggestion)) if sess else ""
                fill(answer,suggestion or ("Menunggu transkrip dan interval API." if coach.enabled else "Aktifkan pengiriman teks di Pengaturan DeepSeek untuk mendapatkan saran."))
        w.after(500,tick)
    tick()

