@echo off
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe train_detector.py --labeled-dir D:\drone_ai_demos\kamikaze_rgb_yolo_batch1 --dataset-root D:\drone_ai_demos\yolo_kamikaze_rgb_dataset --classes D:\drone_ai_demos\kamikaze_rgb_yolo_batch1\classes.txt --epochs 80 --batch 4 --imgsz 640 --project D:\drone_ai_demos\models\yolo --name kamikaze_rgb_v1
pause
exit /b %ERRORLEVEL%
