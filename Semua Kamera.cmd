@echo off
setlocal
cd /d "%~dp0"
set "PYDIR=%LOCALAPPDATA%\Programs\Python\Python313"
if exist "%PYDIR%\pythonw.exe" (
  start "" "%PYDIR%\pythonw.exe" -B "%~dp0semua.pyw"
) else (
  python -B "%~dp0semua.pyw"
  if errorlevel 1 pause
)
