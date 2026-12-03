@echo off
cd /d "%~dp0"
if not exist "D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon\*.jpg" (
  echo [INFO] No frames found in D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon yet.
  echo Run start_recon_lowangle_capture_batch4.bat first ^(F6=cover, F7=outdoor, F10=stop^).
  pause
  exit /b 1
)
set "CLASSES=D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon\classes.txt"
if not exist "%CLASSES%" set "CLASSES=D:\drone_ai_demos\kamikaze_rgb_yolo_batch1\classes.txt"
D:\venvs\drone_ai\Scripts\python.exe label_kamikaze_yolo.py --dir D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon --classes "%CLASSES%" --default-class 0
pause
exit /b %ERRORLEVEL%
