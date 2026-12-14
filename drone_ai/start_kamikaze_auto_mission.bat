@echo off
cd /d "%~dp0"
set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v5\weights\best.pt"
if not exist "%WEIGHTS%" set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v4\weights\best.pt"
if not exist "%WEIGHTS%" set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v3\weights\best.pt"
if not exist "%WEIGHTS%" set "WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_rgb_v2\weights\best.pt"
if not exist "%WEIGHTS%" goto :missing_yolo
set "DIST_ARG="
set "DIST_WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_districts_v1\weights\best.pt"
if exist "%DIST_WEIGHTS%" set DIST_ARG=--district-weights "%DIST_WEIGHTS%"
echo ============================================================
echo Kamikaze AUTONOMOUS MISSION (4-District Cascade -^> Detail YOLO -^> Strike)
echo Detail Weights  : "%WEIGHTS%"
if exist "%DIST_WEIGHTS%" (
  echo District Weights: "%DIST_WEIGHTS%"
) else (
  echo District Weights: [not trained yet - using bearing + detail YOLO]
)
echo Press ALT right after launch/respawn to fly ^& strike automatically (F12=STOP)
echo ============================================================
echo   1 - From Recon plan (data\logs\recon_targets.json)
echo   2 - District 1: West Pier
echo   3 - District 2: Center Harbor
echo   4 - District 3: Fuel Tanks
echo   5 - District 4: East Village
echo.
set "EXTRA_ARGS=--mission-plan data\logs\recon_targets.json --experiment-tag auto_recon"
choice /c 12345 /n /m "Select mission [1-5]: "
if errorlevel 5 (
  set "EXTRA_ARGS=--target-district district_4_village --experiment-tag auto_d4"
) else if errorlevel 4 (
  set "EXTRA_ARGS=--target-district district_3_fuel --experiment-tag auto_d3"
) else if errorlevel 3 (
  set "EXTRA_ARGS=--target-district district_2_harbor --experiment-tag auto_d2"
) else if errorlevel 2 (
  set "EXTRA_ARGS=--target-district district_1_west_pier --experiment-tag auto_d1"
)
echo Launching Kamikaze Auto Mission %EXTRA_ARGS%
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode kamikaze --kamikaze-rgb --auto-mission %DIST_ARG% --weights "%WEIGHTS%" --yolo-conf 0.26 --auto-lock-conf 0.28 --yolo-imgsz 640 --yolo-max-hz 8.0 --size 640 360 --hud-topmost --hud-size 640 360 --live-control --backend keyboard_mouse --mouse-sens 54 --engage-key alt --w-pwm-auto --w-pwm-base 0.85 --w-pwm-indoor-base 0.72 --w-pwm-period 0.20 --max-engage-seconds 35.0 %EXTRA_ARGS%
pause
exit /b %ERRORLEVEL%

:missing_yolo
echo [ERROR] RGB YOLO weights not found: "%WEIGHTS%"
echo Run train_kamikaze_rgb_v4.bat or train_kamikaze_rgb_v3.bat first.
pause
exit /b 1
