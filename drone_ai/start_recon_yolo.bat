@echo off
chcp 65001 >nul
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode recon --patrol --patrol-pattern turret --weights D:\drone_ai_demos\models\yolo\thermal_soldier_v1\weights\best.pt --sector-sweep --long-range --target-goal 4 --size 960 540 --live-control --backend keyboard_mouse
pause
