@echo off
cd /d "%~dp0"
echo Starting RUINED PRIPYAT 3D + Python Drone Swarm AI (Princess FLIR + Kamikaze 6-DOF Acro)...
echo Hotkeys in Godot: 1=Kamikaze FPV, 2=Princess Thermal, 3=Overview Chase, F4=Pripyat City, F5=Pripyat Port, R=Reset
D:\venvs\drone_ai\Scripts\python.exe run_godot_swarm.py --scenarios pripyat_city pripyat_port --episodes 3 --perception vision_imu --camera kamikaze
pause
exit /b %ERRORLEVEL%
