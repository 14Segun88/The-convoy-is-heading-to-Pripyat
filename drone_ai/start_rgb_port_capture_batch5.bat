@echo off
cd /d "%~dp0"
echo Port HD close-up boat/soldier kill-clip capture (batch5_boats, 1280x720 HD, 12 FPS, last 2.2s):
echo   F7  = START / RESTART sortie recording
echo   C   = SAVE boat/soldier clip (last 2.2s close-up, F8 also works)
echo   F9  = SAVE window/indoor clip (last 2.2s close-up)
echo   F10 = STOP and exit
D:\venvs\drone_ai\Scripts\python.exe capture_rgb_batch.py --out D:\drone_ai_demos\kamikaze_rgb_yolo_batch5_boats --size 1280 720 --kill-clip-mode --clip-fps 12.0 --clip-seconds 2.2 --trim-end-s 0.05 --max-clip-frames 12
pause
exit /b %ERRORLEVEL%
