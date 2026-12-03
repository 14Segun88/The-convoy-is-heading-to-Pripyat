@echo off
cd /d "%~dp0"
if not exist "D:\drone_ai_demos\kamikaze_districts_batch1\*.jpg" (
  echo [INFO] No district frames found in D:\drone_ai_demos\kamikaze_districts_batch1 yet.
  echo Run start_district_capture.bat first ^(F6/F7=save, F10=stop^).
  pause
  exit /b 1
)
set "CLASSES=D:\drone_ai_demos\kamikaze_districts_batch1\classes.txt"
echo ============================================================
echo 4-District Labeler ^(1=west_pier, 2=harbor, 3=fuel, 4=village^)
echo   1 - Open first unlabeled frame ^(finish missed frames^)
echo   2 - Open from frame #1 ^(add neighboring districts on #1-25^)
echo ============================================================
set "EXTRA_ARGS="
choice /c 12 /n /m "Select mode [1-2]: "
if errorlevel 2 set "EXTRA_ARGS=--start-index 0"
D:\venvs\drone_ai\Scripts\python.exe label_kamikaze_yolo.py --dir D:\drone_ai_demos\kamikaze_districts_batch1 --classes "%CLASSES%" --default-class 0 %EXTRA_ARGS%
pause
exit /b %ERRORLEVEL%
