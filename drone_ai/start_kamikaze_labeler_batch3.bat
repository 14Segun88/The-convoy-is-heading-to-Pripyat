@echo off
cd /d "%~dp0"
if not exist "D:\drone_ai_demos\kamikaze_rgb_yolo_batch3_hq\*.jpg" (
  echo [INFO] No HD frames found in D:\drone_ai_demos\kamikaze_rgb_yolo_batch3_hq yet.
  echo Run start_rgb_port_capture_batch3.bat first ^(F7=start, F8/F9=save kill, F10=stop^).
  pause
  exit /b 1
)
set "CLASSES=D:\drone_ai_demos\kamikaze_rgb_yolo_batch3_hq\classes.txt"
if not exist "%CLASSES%" set "CLASSES=D:\drone_ai_demos\kamikaze_rgb_yolo_batch1\classes.txt"
D:\venvs\drone_ai\Scripts\python.exe label_kamikaze_yolo.py --dir D:\drone_ai_demos\kamikaze_rgb_yolo_batch3_hq --classes "%CLASSES%" --default-class 0
pause
exit /b %ERRORLEVEL%
