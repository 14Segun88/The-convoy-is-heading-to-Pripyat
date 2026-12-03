@echo off
cd /d "%~dp0"
echo Virtual Xbox 360 Gamepad Test (ViGEmBus)
echo You will have 5 seconds to click into the game window while in Kamikaze flight.
D:\venvs\drone_ai\Scripts\python.exe calibrate_stage1.py --test-gamepad --delay-seconds 5
pause
exit /b %ERRORLEVEL%
