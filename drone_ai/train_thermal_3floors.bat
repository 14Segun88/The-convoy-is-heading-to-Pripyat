@echo off
chcp 65001 >nul
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe train_detector.py --merge-datasets D:\drone_ai_demos\thermal_zoom_dataset D:\drone_ai_demos\thermal_floor2_mid D:\drone_ai_demos\thermal_floor3_far --skip-missing-sources --classes D:\drone_ai_demos\thermal_zoom_dataset\classes.txt --dataset-root D:\drone_ai_demos\yolo_multifloor_dataset --project D:\drone_ai_demos\models\yolo --name thermal_soldier_3floors --epochs 60 --batch 4 --imgsz 640
pause
