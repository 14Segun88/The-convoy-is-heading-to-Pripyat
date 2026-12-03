@echo off
chcp 65001 >nul
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode recon --patrol --patrol-pattern turret --stationary-roi --roi 0.08 0.06 0.92 0.95 --target-goal 3 --practice-rounds 5 --collect-dataset D:\drone_ai_demos\thermal_zoom_dataset --size 960 540 --live-control --backend keyboard_mouse
pause
