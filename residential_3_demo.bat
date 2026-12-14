@echo off
cd /d "%~dp0"
"D:\venvs\drone_ai\Scripts\python.exe" airsim_sim\demo_all_pripyat_buildings.py --residential-sample
pause
