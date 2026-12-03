@echo off
cd /d "%~dp0"
echo Low-angle Recon RGB capture (batch4_recon, 1280x720 HD - thermal OFF!):
echo   F6  = SAVE cover/window frame
echo   F7  = SAVE outdoor/vehicle/soldier frame
echo   F10 = STOP and exit
D:\venvs\drone_ai\Scripts\python.exe capture_rgb_batch.py --out D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon --size 1280 720
pause
exit /b %ERRORLEVEL%
