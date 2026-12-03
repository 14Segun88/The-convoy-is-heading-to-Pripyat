@echo off
chcp 65001 >nul
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode recon --patrol --patrol-pattern turret --sector-sweep --long-range --target-goal 4 --practice-rounds 20 --collect-dataset D:\drone_ai_demos\thermal_zoom_dataset --size 960 540 --live-control --backend keyboard_mouse
pause
