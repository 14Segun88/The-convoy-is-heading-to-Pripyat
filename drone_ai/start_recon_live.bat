@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "DIST_ARG="
set "DIST_WEIGHTS=D:\drone_ai_demos\models\yolo\kamikaze_districts_v1\weights\best.pt"
if exist "%DIST_WEIGHTS%" set DIST_ARG=--district-weights "%DIST_WEIGHTS%"
echo ============================================================
echo Recon LIVE (-^> data\logs\recon_targets.json)
if exist "%DIST_WEIGHTS%" (
  echo District Weights: "%DIST_WEIGHTS%"
) else (
  echo District Weights: [not trained yet - bearing-only targeting]
)
echo   1 - Manual Recon aim (RGB district -^> Thermal lock -^> F12)
echo   2 - Auto Turret Patrol (--patrol --live-control)
echo ============================================================
choice /c 12 /n /m "Select mode [1-2]: "
if errorlevel 2 goto :auto_patrol
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode recon --size 960 540 --yolo-imgsz 640 --hud-topmost --hud-size 640 360 --backend keyboard_mouse %DIST_ARG%
pause
exit /b %ERRORLEVEL%

:auto_patrol
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode recon --patrol --patrol-pattern turret --target-goal 4 --size 960 540 --yolo-imgsz 640 --hud-topmost --hud-size 640 360 --live-control --backend keyboard_mouse %DIST_ARG%
pause
exit /b %ERRORLEVEL%
