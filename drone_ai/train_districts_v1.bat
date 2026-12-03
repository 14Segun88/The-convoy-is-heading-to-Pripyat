@echo off
cd /d "%~dp0"
if not exist "D:\drone_ai_demos\kamikaze_districts_batch1\*.txt" (
  echo [ERROR] No district .txt labels found in D:\drone_ai_demos\kamikaze_districts_batch1.
  echo Run start_district_labeler.bat first!
  pause
  exit /b 1
)
echo Generating analog-FPV copies of district batch...
D:\venvs\drone_ai\Scripts\python.exe -m src.detection.fpv_augment --source D:\drone_ai_demos\kamikaze_districts_batch1 --out D:\drone_ai_demos\kamikaze_districts_batch1_fpv_aug
if %ERRORLEVEL% NEQ 0 goto :fail
D:\venvs\drone_ai\Scripts\python.exe train_detector.py --merge-datasets D:\drone_ai_demos\kamikaze_districts_batch1 D:\drone_ai_demos\kamikaze_districts_batch1_fpv_aug --skip-missing-sources --classes D:\drone_ai_demos\kamikaze_districts_batch1\classes.txt --dataset-root D:\drone_ai_demos\yolo_kamikaze_districts_v1_dataset --epochs 60 --batch 4 --imgsz 640 --project D:\drone_ai_demos\models\yolo --name kamikaze_districts_v1
if %ERRORLEVEL% NEQ 0 goto :fail
pause
exit /b 0

:fail
echo [ERROR] District YOLO training failed.
pause
exit /b 1
