@echo off
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe prepare_kamikaze_dataset.py --kamikaze-dir D:\drone_ai_demos\kamikaze_rgb_demos --kill-log D:\drone_ai_demos\coach_session\kill_log.jsonl --bc-out D:\drone_ai_demos\kamikaze_bc_dataset --yolo-batch-out D:\drone_ai_demos\kamikaze_rgb_yolo_batch1 --yolo-count 120 --mouse-scale 60 --min-frames 15
if %ERRORLEVEL% NEQ 0 goto :fail
D:\venvs\drone_ai\Scripts\python.exe train_bc.py --demos-dir D:\drone_ai_demos\kamikaze_bc_dataset --epochs 25 --batch-size 64 --lr 3e-4 --output D:\drone_ai_demos\models\kamikaze\kamikaze_bc_pilot
if %ERRORLEVEL% NEQ 0 goto :fail
pause
exit /b 0

:fail
echo [ERROR] Kamikaze BC pipeline failed.
pause
exit /b 1
