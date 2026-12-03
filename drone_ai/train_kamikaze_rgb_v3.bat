@echo off
cd /d "%~dp0"
if exist "D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon\rgb_*.txt" (
  echo Running FPV noise augmentation on batch4_recon...
  D:\venvs\drone_ai\Scripts\python.exe -m src.detection.fpv_augment --source D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon --out D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon_fpv_aug
  if %ERRORLEVEL% NEQ 0 goto :fail
)
D:\venvs\drone_ai\Scripts\python.exe train_detector.py --merge-datasets D:\drone_ai_demos\kamikaze_rgb_yolo_batch1 D:\drone_ai_demos\kamikaze_rgb_yolo_batch2 D:\drone_ai_demos\kamikaze_rgb_yolo_batch2_fpv_aug D:\drone_ai_demos\kamikaze_rgb_yolo_batch3 D:\drone_ai_demos\kamikaze_rgb_yolo_batch3_hq D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon D:\drone_ai_demos\kamikaze_rgb_yolo_batch4_recon_fpv_aug --skip-missing-sources --classes D:\drone_ai_demos\kamikaze_rgb_yolo_batch1\classes.txt --dataset-root D:\drone_ai_demos\yolo_kamikaze_rgb_v3_dataset --epochs 80 --batch 4 --imgsz 640 --project D:\drone_ai_demos\models\yolo --name kamikaze_rgb_v3
if %ERRORLEVEL% NEQ 0 goto :fail
pause
exit /b 0

:fail
echo [ERROR] Kamikaze RGB v3 training failed.
pause
exit /b 1
