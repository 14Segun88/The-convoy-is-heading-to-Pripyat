@echo off
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe label_kamikaze_yolo.py --dir D:\drone_ai_demos\kamikaze_rgb_yolo_batch2 --classes D:\drone_ai_demos\kamikaze_rgb_yolo_batch2\classes.txt --default-class 0
pause
exit /b %ERRORLEVEL%
