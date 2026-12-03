@echo off
cd /d "%~dp0"
set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v4\weights\best.pt"
if not exist "%WEIGHTS%" set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v3\weights\best.pt"
if not exist "%WEIGHTS%" set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v2\weights\best.pt"
if not exist "%WEIGHTS%" goto :missing_yolo
echo ============================================================
echo Kamikaze RGB YOLO + Auto W-PWM Assist (640x360, ALT=LOCK, F12=STOP)
echo Weights: "%WEIGHTS%"
echo ============================================================
echo   1 - Port targets: soldier / vehicle / window (ignore boats, tag=port_targets)
echo   2 - Indoor / Window precision: tight lock + slow W=0.72 (ignore boats, tag=port_window)
echo   3 - Open baseline + boats: all classes (tag=port_boats)
echo.
set "EXTRA_ARGS=--ignore-boats --experiment-tag port_targets"
choice /c 123 /n /m "Select mode [1-3]: "
if errorlevel 3 (
  set "EXTRA_ARGS=--experiment-tag port_boats"
) else if errorlevel 2 (
  set "EXTRA_ARGS=--ignore-boats --zone indoor --experiment-tag port_window"
)
echo Launching Kamikaze Assist %EXTRA_ARGS%
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode kamikaze --kamikaze-rgb --weights "%WEIGHTS%" --yolo-conf 0.32 --yolo-imgsz 640 --yolo-max-hz 4.5 --size 640 360 --hud-topmost --hud-size 640 360 --live-control --backend keyboard_mouse --mouse-sens 54 --engage-key alt --w-pwm-auto --w-pwm-base 0.85 --w-pwm-indoor-base 0.72 --w-pwm-period 0.20 --max-engage-seconds 15.0 %EXTRA_ARGS%
pause
exit /b %ERRORLEVEL%

:missing_yolo
echo [ERROR] RGB YOLO weights not found: "%WEIGHTS%"
echo Run train_kamikaze_rgb_v4.bat or train_kamikaze_rgb_v3.bat first.
pause
exit /b 1
