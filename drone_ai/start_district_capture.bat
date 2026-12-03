@echo off
cd /d "%~dp0"
echo ============================================================
echo 4-District RGB Screenshot Capture (Recon & Kamikaze, thermal OFF!)
echo   Classes: 1=west_pier, 2=harbor, 3=fuel, 4=village
echo   F6 / F7 = SAVE color RGB frame (capture both Recon & Kamikaze!)
echo   F10     = STOP and exit
echo ============================================================
D:\venvs\drone_ai\Scripts\python.exe capture_rgb_batch.py --out D:\drone_ai_demos\kamikaze_districts_batch1 --size 1280 720 --classes-preset districts
pause
exit /b %ERRORLEVEL%
