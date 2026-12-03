@echo off
cd /d "%~dp0"
echo Starting FPV Kamikaze Drone Control-Response Auto-Calibration...
echo In game: fly level at 60+ m altitude, hold W, hands off mouse/AD -^> press F7 for each block (pitch, roll, yaw), F8=save, F12=STOP.
D:\venvs\drone_ai\Scripts\python.exe calibrate_acro_response.py --size 480 270 --spacing 1.0
pause
exit /b %ERRORLEVEL%
