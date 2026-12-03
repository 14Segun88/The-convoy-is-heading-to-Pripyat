@echo off
cd /d "%~dp0"
set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v2\weights\best.pt"
if not exist "%WEIGHTS%" goto :missing_yolo
echo Starting Kamikaze Analog Gamepad Assist (ViGEmBus Xbox 360: fly to target -^> F6=LOCK, F6=cancel, F12=STOP)...
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode kamikaze --kamikaze-rgb --weights "%WEIGHTS%" --yolo-conf 0.25 --yolo-imgsz 416 --size 960 540 --hud-topmost --hud-size 640 360 --live-control --backend gamepad --engage-key f6
pause
exit /b %ERRORLEVEL%

:missing_yolo
echo [ERROR] RGB YOLO weights not found: "%WEIGHTS%"
echo Run train_kamikaze_rgb_v2.bat first.
pause
exit /b 1
