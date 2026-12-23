# Monitoring CCTV

Aplikasi Windows untuk memantau delapan kamera LAN, mengenali wajah, menyimpan log foto, dan menganalisis suara studio. Buka **Semua Kamera.cmd** untuk monitor utama.

## Instalasi

Gunakan Python 3.13 x64, FFmpeg di PATH, dan jaringan yang dapat menjangkau kamera. Jalankan dari direktori proyek:

    python -m pip install -r requirements.txt
    python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-base', local_dir='model/whisper', allow_patterns=['config.json','tokenizer.json','vocabulary.txt','model.bin'])"

Alamat kamera dan pemetaan studio ada di semua.pyw dan studio.py. Atur kunci Geraikita melalui panel Studio AI. Lihat Panduan.txt untuk penggunaan.

## Rencana web

Versi ini menggunakan Tkinter dan Windows DPAPI. Untuk deployment web, diperlukan antarmuka browser, backend dengan autentikasi, serta koneksi privat ke kamera melalui agen di LAN. Repo ini berisi versi desktop saat ini.
