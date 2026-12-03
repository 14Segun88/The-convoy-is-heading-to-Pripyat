@echo off
cd /d "%~dp0"
set "POLICY=D:\drone_ai_demos\models\kamikaze\kamikaze_bc_pilot.zip"
if not exist "%POLICY%" goto :missing
echo Starting Kamikaze BC Pilot LIVE (F12=STOP)...
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode kamikaze --kamikaze-rgb --policy "%POLICY%" --size 960 540 --hud-size 640 360 --live-control --backend keyboard_mouse --mouse-sens 45 --bc-fps 4
pause
exit /b %ERRORLEVEL%

:missing
echo [ERROR] Policy not found: "%POLICY%"
echo Run train_kamikaze_bc.bat first.
pause
exit /b 1
