@echo off
cd /d "%~dp0"
set "POLICY=D:\drone_ai_demos\models\kamikaze\kamikaze_bc_pilot.zip"
if not exist "%POLICY%" goto :missing
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode kamikaze --kamikaze-rgb --policy "%POLICY%" --size 960 540 --hud-topmost --hud-size 640 360
pause
exit /b %ERRORLEVEL%

:missing
echo [ERROR] Policy not found: "%POLICY%"
echo Run train_kamikaze_bc.bat first.
pause
exit /b 1
