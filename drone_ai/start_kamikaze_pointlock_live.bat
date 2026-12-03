@echo off
cd /d "%~dp0"
echo Starting Kamikaze FAST Point-and-Lock Assist (ZERO YOLO GPU lag, Auto W-PWM + calibrated 18px ticks: put crosshair ON target -^> ALT=LOCK, ALT=cancel, F12=STOP)...
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode kamikaze --kamikaze-rgb --size 640 360 --hud-topmost --hud-size 640 360 --live-control --backend keyboard_mouse --mouse-sens 54 --engage-key alt --w-pwm-auto --w-pwm-base 0.85 --w-pwm-indoor-base 0.72 --w-pwm-period 0.20 --max-engage-seconds 15.0
pause
exit /b %ERRORLEVEL%
