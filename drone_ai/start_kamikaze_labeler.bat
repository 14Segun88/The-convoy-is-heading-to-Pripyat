@echo off
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe label_kamikaze_yolo.py --dir D:\drone_ai_demos\kamikaze_rgb_yolo_batch1 --classes D:\drone_ai_demos\kamikaze_rgb_yolo_batch1\classes.txt
pause
exit /b %ERRORLEVEL%
