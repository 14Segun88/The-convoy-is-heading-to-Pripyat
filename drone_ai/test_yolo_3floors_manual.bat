@echo off
cd /d "%~dp0"
set "WEIGHTS=D:\drone_ai_demos\models\yolo\thermal_soldier_3floors\weights\best.pt"
if not exist "%WEIGHTS%" goto :missing
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode recon --weights "%WEIGHTS%" --yolo-only --yolo-conf 0.25 --size 960 540
pause
exit /b %ERRORLEVEL%

:missing
echo [ERROR] Weights not found: "%WEIGHTS%"
echo Run train_thermal_3floors.bat first.
pause
exit /b 1
