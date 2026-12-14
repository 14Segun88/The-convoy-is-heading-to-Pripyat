@echo off
cd /d "%~dp0\drone_ai"
if not exist "D:\drone_ai_demos\p6_recon_manual_batch1\*.jpg" (
  echo [INFO] Skrinshotov v D:\drone_ai_demos\p6_recon_manual_batch1 poka net.
  echo Zapustite start_pripyat_fps_ak47.bat -> [2] Dron-razvedchik -> [F9] Priechat k domu -> [F7]/[F8] skrinshoty.
  pause
  exit /b 1
)
set "CLASSES=D:\drone_ai_demos\p6_recon_manual_batch1\classes.txt"
"D:\venvs\drone_ai\Scripts\python.exe" label_kamikaze_yolo.py --dir D:\drone_ai_demos\p6_recon_manual_batch1 --classes "%CLASSES%" --default-class 0
pause
exit /b %ERRORLEVEL%
