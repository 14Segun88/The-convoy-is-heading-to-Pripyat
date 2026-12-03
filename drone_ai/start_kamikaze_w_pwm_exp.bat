@echo off
cd /d "%~dp0"
echo ============================================================
echo Kamikaze W-Throttle PWM Experiment (15s max safety limit)
echo Put crosshair ON ship horizon target -> F6=START/STOP, F12=ABORT
echo ============================================================
echo   1 - W constant (default control, tag=w_const)
echo   2 - W 50%% PWM (period 0.20s, tag=w_50)
echo   3 - W 65%% PWM (period 0.20s, tag=w_65)
echo   4 - W 85%% PWM (period 0.20s, tag=w_85)
echo   5 - W AUTO closed-loop PWM (base 85%%, 60-100%%, tag=w_auto)
echo.
set "EXP_ARGS="
choice /c 12345 /n /m "Select group [1-5]: "
if errorlevel 5 goto grp5
if errorlevel 4 goto grp4
if errorlevel 3 goto grp3
if errorlevel 2 goto grp2

:grp1
set "EXP_TAG=w_const"
goto launch

:grp2
set "EXP_TAG=w_50"
set "EXP_ARGS=--w-pwm-duty 0.50 --w-pwm-period 0.20"
goto launch

:grp3
set "EXP_TAG=w_65"
set "EXP_ARGS=--w-pwm-duty 0.65 --w-pwm-period 0.20"
goto launch

:grp4
set "EXP_TAG=w_85"
set "EXP_ARGS=--w-pwm-duty 0.85 --w-pwm-period 0.20"
goto launch

:grp5
set "EXP_TAG=w_auto"
set "EXP_ARGS=--w-pwm-auto --w-pwm-base 0.85 --w-pwm-period 0.20"

:launch
echo Launching group: %EXP_TAG% %EXP_ARGS% --max-engage-seconds 15.0
D:\venvs\drone_ai\Scripts\python.exe run_recon_kamikaze.py --mode kamikaze --kamikaze-rgb --size 640 360 --hud-topmost --hud-size 640 360 --live-control --backend keyboard_mouse --mouse-sens 54 --engage-key f6 --max-engage-seconds 15.0 --experiment-tag %EXP_TAG% %EXP_ARGS%
pause
exit /b %ERRORLEVEL%
