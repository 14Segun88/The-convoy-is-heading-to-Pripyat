@echo off
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe capture_rgb_batch.py --out D:\drone_ai_demos\kamikaze_rgb_yolo_batch2
pause
exit /b %ERRORLEVEL%
