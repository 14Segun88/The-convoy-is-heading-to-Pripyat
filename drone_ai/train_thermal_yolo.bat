@echo off
chcp 65001 >nul
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe train_detector.py --labeled-dir D:\drone_ai_demos\thermal_zoom_dataset\images --labels-dir D:\drone_ai_demos\thermal_zoom_dataset\labels --classes D:\drone_ai_demos\thermal_zoom_dataset\classes.txt --dataset-root D:\drone_ai_demos\yolo_thermal_dataset --project D:\drone_ai_demos\models\yolo --name thermal_soldier_v1 --epochs 50 --batch 4 --imgsz 640
pause
