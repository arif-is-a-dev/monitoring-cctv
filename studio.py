"""Deteksi ucapan lokal. Tanpa penyimpanan audio."""
import subprocess
import threading
import time
from pathlib import Path
import numpy as np
from onvif_lokal import get_uri

AREAS = ("Lorong 1", "Studio 1", "Lorong 2", "Gudang",
         "Studio 2", "Studio 3", "Parkiran", "Studio 4")
STUDIOS = {1:"192.168.1.39", 4:"192.168.1.121", 5:"192.168.1.153", 7:"192.168.1.162"}

class Speech:
    def __init__(self):
        import onnxruntime as ort
        opt=ort.SessionOptions()
        opt.intra_op_num_threads=1
        opt.inter_op_num_threads=1
        self.net=ort.InferenceSession(str(Path(__file__).parent/"model"/"silero_vad.onnx"),
                                      sess_options=opt,providers=["CPUExecutionProvider"])
        self.state=np.zeros((2,1,128),np.float32)
        self.context=np.zeros(32,np.float32)
        self.hits=self.quiet=0

    def update(self,pcm):
        x=np.frombuffer(pcm,dtype="<i2").astype(np.float32)/32768
        data=np.concatenate((self.context,x))[None,:]
        out,self.state=self.net.run(None,{"input":data,"state":self.state,"sr":np.array(8000,np.int64)})
        self.context=x[-32:].copy()
        self.hits=self.hits+1 if out.item()>=.55 else 0
        self.quiet=0 if self.hits>=3 else self.quiet+256
        return self.quiet//8000

class Session:
    def __init__(self,index,ip,coach=None):
        if STUDIOS.get(index)!=ip:
            raise ValueError("Kamera di luar daftar studio")
        self.ip=ip
        self.coach=coach
        if coach:
            from coaching import Channel
            self.channel=Channel(coach,index)
        self.stop=threading.Event()
        self.proc=None
        self.result=("Menghubungkan audio…",False,0)
        threading.Thread(target=self.run,daemon=True).start()

    def status(self):
        text,alert,at=self.result
        if at and time.monotonic()-at>2:
            return "Audio terputus",False
        return text,alert

    def close(self):
        self.stop.set()
        if self.coach:self.channel.close()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def run(self):
        try:
            model=Speech()
            url=get_uri(self.ip,True)
            if self.stop.is_set():
                return
            self.proc=subprocess.Popen(["ffmpeg","-nostdin","-loglevel","error","-rtsp_transport","tcp",
                "-timeout","5000000","-allowed_media_types","audio","-i",url,"-map","0:a:0",
                "-vn","-ac","1","-ar","8000","-f","s16le","pipe:1"],
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            last=0
            while not self.stop.is_set():
                data=self.proc.stdout.read(512)
                if len(data)!=512:
                    break
                now=time.monotonic()
                if now-last>2:
                    model.quiet=model.hits=0
                last=now
                sec=model.update(data)
                if self.coach:self.channel.feed(data,model.hits>=3)
                threshold=self.coach.cfg["silence"] if self.coach else 15
                self.result=("Ucapan terdeteksi" if not sec else f"Tanpa ucapan {sec} dtk",sec>=threshold,now)
            self.result=("Audio terputus · mulai ulang",False,0)
        except Exception:
            self.result=("Audio gagal · cek FFmpeg / model",False,0)
        finally:
            self.close()
            if self.proc:
                self.proc.wait()
                self.proc.stdout.close()
