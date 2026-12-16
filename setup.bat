@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Cai dat AstroCut ===

rem Tim Python that. "python" co the la ban gia cua Microsoft Store, nen thu "py" truoc.
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY (
  python --version >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [!] Chua co Python. Dang cai bang winget...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  echo Cai xong Python, hay dong cua so nay va chay lai setup.bat
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Tao moi truong ao .venv ...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [!] Khong tao duoc .venv
    pause
    exit /b 1
  )
)
echo Cai thu vien...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt

where ffmpeg >nul 2>nul
if errorlevel 1 (
  if not exist "ffmpeg\bin\ffmpeg.exe" (
    if not exist "%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*" (
      echo [!] Chua co FFmpeg. Dang cai bang winget...
      winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
      echo Neu vua cai FFmpeg, hay dong va mo lai VS Code de nhan PATH moi.
    )
  )
)
echo.
echo === Xong! Nhan F5 trong VS Code hoac chay run.bat de mo AstroCut ===
pause
