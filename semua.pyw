"""Monitor LAN Monitoring CCTV dengan log wajah per kamera."""
import os
os.environ["OPENCV_FFMPEG_IS_THREAD_SAFE"]="1"
os.environ["OPENCV_FFMPEG_THREADS"]="2"
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"]="rtsp_transport;tcp|threads;2"
os.environ["OPENCV_FFMPEG_LOGLEVEL"]="-8"
import ctypes
import threading
import time
import tkinter as tk
import cv2 as cv
from PIL import Image, ImageTk
from onvif_lokal import get_uri
from studio import AREAS, STUDIOS, Session
import runpy
from datetime import datetime
from pathlib import Path
from lintas import Vision, Tracker, UNKNOWN
App=runpy.run_path(str(Path(__file__).with_name("pantau.pyw")))["App"]

IPS = ["192.168.1."+str(n) for n in (18,39,52,84,121,153,154,162)]
BG="#09151e"
PANEL="#122633"
GREEN="#64ebc9"
TEXT="#edf6f8"
GREY="#a2baca"
AMBER="#ffcb83"
cv.setNumThreads(1)


class Analysis:
    def __init__(self, feeds, gallery):
        self.feeds=feeds
        self.gallery=gallery
        self.stop=threading.Event()
        self.results=[None]*len(feeds)
        self.errors=set()
        self.counts=[0]*len(feeds)
        for n in range(2):
            threading.Thread(target=self.worker,args=(n,),daemon=True).start()

    def worker(self,n):
        try:
            vision=Vision()
        except Exception:
            self.errors.update(range(n,len(self.feeds),2))
            return
        last=[-10.0]*len(self.feeds)
        while not self.stop.wait(.012):
            for i in range(n,len(self.feeds),2):
                if self.stop.is_set():
                    return
                item=self.feeds[i].frame()
                if not item or item[0]-last[i]<.145:
                    continue
                stamp,frame=item
                last[i]=stamp
                refs=self.gallery
                wall=datetime.fromtimestamp(time.time()-(time.monotonic()-stamp)).isoformat(timespec="seconds")
                try:
                    obs=vision.observations(frame,refs)
                    self.results[i]=(stamp,frame,wall,obs,refs)
                    self.counts[i]+=1
                    self.errors.discard(i)
                except Exception:
                    self.errors.add(i)


class CameraLog:
    def __init__(self,store):
        self.store=store
        self.tracks=[Tracker() for _ in IPS]
        self.recent={}
        self.changed=False

    def process(self,i,result):
        stamp,frame,wall,obs,_=result
        def record(start,name,event_id,photo=None,captured=None):
            source=f"Kamera {i+1:02} · {AREAS[i]} · {IPS[i]}"
            key=self.store.log(start,name,event_id,photo,captured,source)
            self.changed=True
            self.recent[key]=(start[11:],i+1,name)
            if len(self.recent)>4:
                self.recent.pop(next(iter(self.recent)))
            return key
        return self.tracks[i].update(obs,stamp,wall,record,frame)


class Feed:
    def __init__(self, ip, light=True):
        self.ip=ip
        self.light=light
        self.stop=threading.Event()
        self.retry=threading.Event()
        self.latest=None
        self.status="Menghubungkan…"
        self.thread=threading.Thread(target=self.read,daemon=True)
        self.thread.start()

    def read(self):
        delay=4
        while not self.stop.is_set():
            cap=None
            self.status="Menghubungkan…"
            try:
                url=get_uri(self.ip,self.light)
                if self.stop.is_set():
                    return
                cap=cv.VideoCapture(url,cv.CAP_FFMPEG,[
                    cv.CAP_PROP_OPEN_TIMEOUT_MSEC,6500,cv.CAP_PROP_READ_TIMEOUT_MSEC,5000,
                    cv.CAP_PROP_N_THREADS,2])
                prev=0
                while not self.stop.is_set() and cap.isOpened() and cap.grab():
                    now=time.monotonic()
                    if now-prev < (0.085 if self.light else 0.045):
                        continue
                    ok,img=cap.retrieve()
                    if not ok:
                        break
                    self.latest=(now,img)
                    prev=now
                    delay=4
            except Exception:
                pass
            finally:
                if cap is not None:
                    cap.release()
            self.latest=None
            self.status="Terputus · mencoba lagi"
            if not self.stop.is_set():
                self.retry.wait(delay)
                self.retry.clear()
                delay=min(45,delay*2)

    def frame(self):
        item=self.latest
        return item if item is not None and time.monotonic()-item[0]<3 else None

    def close(self):
        self.stop.set()
        self.retry.set()


class Monitor:
    def __init__(self,root):
        self.root=root
        root.configure(bg=BG)
        root.geometry('1180x720')
        root.minsize(780,480)
        root.state('zoomed')
        root.protocol('WM_DELETE_WINDOW',self.quit)
        self.focus=None
        self.main=None
        from coaching import Coach
        self.coach=Coach()
        self.sessions={}
        self.studio_win=None
        self.full=False
        self.cols=3
        self.images={}
        self.cache={}
        top=tk.Frame(root,bg=PANEL,padx=15,pady=8)
        top.pack(fill='x')
        def text(parent,title,size,color=TEXT):
            return tk.Label(parent,text=title,bg=parent['bg'],fg=color,font=('Segoe UI',-size,'bold'))
        def btn(parent,title,cmd):
            b=tk.Button(parent,text=title,command=cmd,font=('Segoe UI',-13,'bold'),cursor='hand2',
                bg='#234353',fg=TEXT,activebackground=GREEN,activeforeground=BG,relief='flat',bd=0,padx=12,pady=7)
            b.pack(side='right',padx=4)
            return b
        text(top,'Monitoring CCTV',19,GREEN).pack(side='left',padx=(0,20))
        self.count=text(top,'',15)
        self.count.pack(side='left')
        btn(top,'F11',self.fullscreen)
        btn(top,'Log & foto',self.show_log)
        self.audio_btn=btn(top,'Studio AI',self.studio_menu)
        self.switch=btn(top,'Susun 4 × 2',self.layout)
        btn(top,'Coba lagi',self.retry)
        self.clock=text(top,'',14,GREY)
        self.clock.pack(side='right',padx=14)
        self.body=tk.Frame(root,bg=BG)
        self.body.pack(fill='both',expand=True,padx=5,pady=5)
        self.tiles=[]
        self.feeds=[Feed(ip) for ip in IPS]
        self.logwin=tk.Toplevel(root)
        self.logwin.withdraw()
        self.panel=App(self.logwin,Path(os.environ['LOCALAPPDATA'])/'LintasC6N',history=True)
        self.logwin.protocol("WM_DELETE_WINDOW",self.logwin.withdraw)
        self.store=self.panel.store
        self.logger=CameraLog(self.store)
        self.gallery=self.panel.gallery
        self.analysis=Analysis(self.feeds,self.store.gallery(True))
        self.processed=[None]*len(IPS)
        self.boxes=[[] for _ in IPS]
        self.next_refresh=0
        self.last_check=0
        self.data_version=self.store.db.execute("PRAGMA data_version").fetchone()
        self.saved_clear=self.panel.clear
        self.panel.clear=self.clear_log
        self.panel.refresh()
        for i in range(len(IPS)):
            tile=tk.Canvas(self.body,bg='#03090c',highlightthickness=0,width=1,height=1,cursor='hand2')
            tile.bind('<Double-1>',lambda e,i=i:self.zoom(i))
            self.tiles.append(tile)
            root.bind(str(i+1),lambda e,i=i:self.zoom(i))
        self.help=tk.Frame(self.body,bg=PANEL)
        center=tk.Frame(self.help,bg=PANEL)
        center.place(relx=.5,rely=.5,anchor='center')
        text(center,'Aktivitas wajah',17,GREEN).pack(pady=4)
        self.activity=text(center,'Menunggu wajah…',13,TEXT)
        self.activity.pack(pady=4)
        text(center,'1–8  Fokus    •    Esc  Kembali',12,GREY).pack()
        root.bind('<Escape>',self.back)
        root.bind('<F11>',self.fullscreen)
        self.arrange()
        self.tick()

    def clear_log(self):
        self.saved_clear()
        if not self.store.db.execute("SELECT 1 FROM events LIMIT 1").fetchone():
            self.logger=CameraLog(self.store)
            self.activity.configure(text="Menunggu wajah…")

    def studio_menu(self):
        if self.studio_win and self.studio_win.winfo_exists():
            self.studio_win.lift()
            return
        from panel_studio import panel
        panel(self,IPS)

    def show_log(self):
        if self.full:
            self.fullscreen()
        self.panel.refresh()
        self.logwin.deiconify()
        self.logwin.lift()
        self.logwin.focus_set()

    def analyze(self):
        now=time.monotonic()
        if now-self.last_check>3:
            version=self.store.db.execute("PRAGMA data_version").fetchone()
            if version!=self.data_version:
                self.data_version=version
                fresh=self.store.gallery()
                if [(k,n) for k,n,v in fresh]!=[(k,n) for k,n,v in self.gallery]:
                    self.panel.reload_faces()
                self.logger.changed=True
            self.last_check=now
        if self.gallery is not self.panel.gallery:
            self.gallery=self.panel.gallery
            self.analysis.gallery=self.store.gallery(True)
            self.logger.tracks=[Tracker() for _ in IPS]
            self.boxes=[[] for _ in IPS]
        for i,r in enumerate(self.analysis.results):
            if r is None or r is self.processed[i] or r[4] is not self.analysis.gallery:
                continue
            self.processed[i]=r
            self.boxes[i]=self.logger.process(i,r)
        if self.logger.changed and now>=self.next_refresh:
            self.next_refresh=now+1
            self.logger.changed=False
            rows=[f"{t}   K{k:02}   {n[:19]}" for t,k,n in reversed(self.logger.recent.values())]
            if rows:
                self.activity.configure(text="\n".join(rows))
            if self.logwin.winfo_viewable():
                self.panel.refresh()

    def fullscreen(self,e=None):
        self.full=not self.full
        self.root.attributes('-fullscreen',self.full)

    def back(self,e=None):
        if self.focus is not None:
            self.zoom(self.focus)
        elif self.full:
            self.fullscreen()

    def layout(self):
        if self.focus is not None:
            self.back()
        else:
            self.cols=7-self.cols
            self.arrange()

    def retry(self):
        for feed in self.feeds+([self.main] if self.main else []):
            if not feed.frame():
                feed.retry.set()

    def zoom(self,i):
        if self.main:
            self.main.close()
        self.focus=None if self.focus==i else i
        self.main=Feed(IPS[i],False) if self.focus is not None else None
        self.arrange()

    def arrange(self):
        self.cache.clear()
        for tile in self.tiles+[self.help]:
            tile.grid_forget()
        for i in range(4):
            self.body.columnconfigure(i,weight=int(i<self.cols),uniform='columns' if i<self.cols else '')
            self.body.rowconfigure(i,weight=int(i<6-self.cols),uniform='rows' if i<6-self.cols else '')
        if self.focus is not None:
            self.switch.configure(text='Semua kamera  Esc')
            self.tiles[self.focus].grid(row=0,column=0,rowspan=6-self.cols,columnspan=self.cols,sticky='nsew')
            return
        self.switch.configure(text='Susun 4 × 2' if self.cols==3 else 'Susun 3 × 3')
        for i,tile in enumerate(self.tiles+([self.help] if self.cols==3 else [])):
            tile.grid(row=i//self.cols,column=i%self.cols,sticky='nsew',padx=3,pady=3)

    def tick(self):
        try:
            self.render()
        except Exception as error:
            self.root.title("Monitoring CCTV • Kesalahan log " + type(error).__name__)
            self.count.configure(text="Periksa log",fg=AMBER)
        self.root.after(60 if self.main else 95,self.tick)

    def render(self):
        self.analyze()
        states={i:s.status() for i,s in self.sessions.items()}
        alerts=[str(i+1) for i,(_,alert) in states.items() if alert]
        self.audio_btn.configure(text="Jeda K"+",".join(alerts) if alerts else
            (f"Studio ({len(states)})" if states else "Studio AI"),fg=AMBER if alerts else TEXT)
        live=0
        active=0
        for i,feed in enumerate(self.feeds):
            item=feed.frame()
            result=self.processed[i]
            working=bool(item and result and time.monotonic()-result[0]<1.5 and i not in self.analysis.errors)
            active+=int(working)
            hd=False
            if self.focus==i:
                large=self.main.frame()
                if large:
                    hd=True
                    item=large
            live+=int(item is not None)
            if self.focus is not None and self.focus!=i:
                continue
            c=self.tiles[i]
            w,h=c.winfo_width(),c.winfo_height()
            if w<10 or h<40:
                continue
            code=(w,h,item[0] if item else feed.status,hd,result[0] if working else None,states.get(i))
            if self.cache.get(i)==code:
                continue
            self.cache[i]=code
            c.delete('all')
            if item:
                img=item[1]
                ih,iw=img.shape[:2]
                k=min(w/iw,(h-28)/ih)
                rgb=cv.cvtColor(cv.resize(img,(max(1,int(iw*k)),max(1,int(ih*k)))),cv.COLOR_BGR2RGB)
                self.images[i]=ImageTk.PhotoImage(Image.fromarray(rgb))
                c.create_image(w//2,28+(h-28)//2,image=self.images[i])
                if working and abs(item[0]-result[0])<.5:
                    rh,rw=result[1].shape[:2]
                    for (x,y,bw,bh),name in self.boxes[i]:
                        col=AMBER if name==UNKNOWN else GREEN
                        l=(w-iw*k)/2+x*iw*k/rw
                        t=28+(h-28-ih*k)/2+y*ih*k/rh
                        c.create_rectangle(l,t,l+bw*iw*k/rw,t+bh*ih*k/rh,outline=col,width=2)
                        tag=c.create_text(max(3,l),max(30,t-20),text=name,anchor='nw',
                                          fill=BG,font=('Segoe UI',-13,'bold'))
                        if c.bbox(tag)[2]>w-4:
                            c.move(tag,w-4-c.bbox(tag)[2],0)
                        a,b,d,e=c.bbox(tag)
                        bg=c.create_rectangle(a-2,b-1,d+2,e+1,fill=col,outline='')
                        c.tag_lower(bg,tag)
            else:
                c.create_text(w//2,h//2+12,text=feed.status,fill=AMBER,font=('Segoe UI',-14))
            c.create_rectangle(0,0,w,28,fill=PANEL,outline='')
            title=f'K{i+1:02}   {AREAS[i]}' + (f'   {feed.ip}' if w>345 else '')
            c.create_text(10,14,anchor='w',text=title,fill=TEXT,font=('Segoe UI',-13,'bold'))
            if i in states:
                msg,alert=states[i]
                c.create_rectangle(0,h-25,w,h,fill='#84391e' if alert else PANEL,outline='')
                c.create_text(8,h-13,anchor='w',text=msg,fill=TEXT,font=('Segoe UI',-13,'bold'))
            status=('HD • AI' if hd else 'LIVE • AI') if working else ('LIVE' if item else 'JEDA')
            c.create_text(w-10,14,anchor='e',text='●  '+status,fill=GREEN if item else AMBER,font=('Segoe UI',-12,'bold'))
        self.clock.configure(text=time.strftime('%d/%m  %H:%M:%S'))
        self.count.configure(text=f'{live} live   •   {active} AI',fg=GREEN if active==len(IPS) else AMBER)
        self.root.title(f'Monitoring CCTV  •  Studio AI  •  {live}/{len(IPS)} live  •  {active}/{len(IPS)} AI')

    def quit(self):
        for session in self.sessions.values():
            session.close()
        self.analysis.stop.set()
        self.panel.close()
        for feed in self.feeds+([self.main] if self.main else []):
            feed.close()
        self.root.destroy()


if __name__=='__main__':
    ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    monitor=Monitor(root)
    root.mainloop()


