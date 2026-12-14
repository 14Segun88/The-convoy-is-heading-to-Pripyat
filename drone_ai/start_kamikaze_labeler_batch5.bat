@echo off
cd /d "%~dp0"
if not exist "D:\drone_ai_demos\kamikaze_rgb_yolo_batch5_boats\*.jpg" (
  echo [INFO] No frames found in D:\drone_ai_demos\kamikaze_rgb_yolo_batch5_boats yet.
  echo Run start_rgb_port_capture_batch5.bat first ^(F7=start, F8=save boat/soldier, F9=save indoor, F10=stop^).
  pause
  exit /b 1
)
set "CLASSES=D:\drone_ai_demos\kamikaze_rgb_yolo_batch5_boats\classes.txt"
if not exist "%CLASSES%" set "CLASSES=D:\drone_ai_demos\kamikaze_rgb_yolo_batch1\classes.txt"
D:\venvs\drone_ai\Scripts\python.exe label_kamikaze_yolo.py --dir D:\drone_ai_demos\kamikaze_rgb_yolo_batch5_boats --classes "%CLASSES%" --default-class 0 --start-index 150
pause
exit /b %ERRORLEVEL%
