@echo off
cd /d "%~dp0"
set "WEIGHTS=D:\drone_ai_demos\models\yolo\thermal_soldier_4floors\weights\best.pt"
if not exist "%WEIGHTS%" goto :missing
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode recon --patrol --patrol-pattern turret --weights "%WEIGHTS%" --yolo-conf 0.25 --sector-sweep --long-range --target-goal 4 --size 960 540 --live-control --backend keyboard_mouse
pause
exit /b %ERRORLEVEL%

:missing
echo [ERROR] Weights not found: "%WEIGHTS%"
echo Run train_thermal_4floors.bat first.
pause
exit /b 1
