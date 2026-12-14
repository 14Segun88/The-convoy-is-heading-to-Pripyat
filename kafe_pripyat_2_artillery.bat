@echo off
cd /d "%~dp0"
"D:\venvs\drone_ai\Scripts\python.exe" airsim_sim\strike_pripyat_building.py --building kafe_pripyat --mode artillery
