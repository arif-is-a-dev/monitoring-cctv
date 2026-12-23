@echo off
setlocal
cd /d "%~dp0"
set "PYDIR=%LOCALAPPDATA%\Programs\Python\Python313"
if not exist "%PYDIR%\pythonw.exe" goto fallback
"%PYDIR%\python.exe" -B -c "import cv2,numpy,PIL.ImageTk,win32crypt,tkinter,lintas" >nul 2>&1
if errorlevel 1 goto fallback
start "" "%PYDIR%\pythonw.exe" -B "%~dp0pantau.pyw"
exit /b
:fallback
python -B "%~dp0pantau.pyw"
if not errorlevel 1 exit /b
echo.
echo Aplikasi gagal dibuka. Lihat bagian Instalasi di Panduan.txt.
pause

