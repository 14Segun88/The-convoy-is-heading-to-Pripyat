@echo off
cd /d "%~dp0"
set "POLICY=D:\drone_ai_demos\models\kamikaze\kamikaze_bc_pilot.zip"
set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v2\weights\best.pt"
if not exist "%POLICY%" goto :missing_policy
if not exist "%WEIGHTS%" goto :missing_yolo
echo Starting Kamikaze Hybrid LIVE (loading YOLO + BC models, ~10-15s, F12=STOP)...
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode kamikaze --kamikaze-rgb --policy "%POLICY%" --weights "%WEIGHTS%" --yolo-conf 0.25 --size 960 540 --hud-size 640 360 --live-control --backend keyboard_mouse --mouse-sens 45 --bc-fps 4
pause
exit /b %ERRORLEVEL%

:missing_policy
echo [ERROR] Policy not found: "%POLICY%"
echo Run train_kamikaze_bc.bat first.
pause
exit /b 1

:missing_yolo
echo [ERROR] RGB YOLO weights not found: "%WEIGHTS%"
echo Run train_kamikaze_rgb_v2.bat first.
pause
exit /b 1
