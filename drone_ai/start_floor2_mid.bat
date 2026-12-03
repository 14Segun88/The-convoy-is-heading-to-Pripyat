@echo off
chcp 65001 >nul
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode recon --patrol --patrol-pattern level_360 --long-range --practice-rounds 2 --circle-px 2400 --pan-step-px 42 --pan-rate 0.14 --settle-seconds 0.35 --start-deg 90 --floor-tag f2_mid --collect-dataset D:\drone_ai_demos\thermal_floor2_mid --size 960 540 --live-control --backend keyboard_mouse
pause
