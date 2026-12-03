@echo off
cd /d "%~dp0"
echo Starting Godot 4 + Python Drone Swarm AI (Princess Thermal Recon + Kamikaze IMU-Acro)...
echo Hotkeys in Godot window: 1=Kamikaze FPV, 2=Princess FLIR Thermal, 3=Overview 3D
D:\venvs\drone_ai\Scripts\python.exe run_godot_swarm.py --scenarios single_boat coastal_swarm window_strike --episodes 3 --perception vision_imu --camera kamikaze
pause
exit /b %ERRORLEVEL%
