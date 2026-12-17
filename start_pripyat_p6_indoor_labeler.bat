@echo off
cd /d "%~dp0drone_ai"
set "DATA_DIR=D:\drone_ai_demos\pripyat_p6_indoor_nav_batch1"
set "CLASSES=%DATA_DIR%\classes.txt"
if not exist "%DATA_DIR%\*.png" if not exist "%DATA_DIR%\*.jpg" (
    echo [INFO] No screenshots found in %DATA_DIR% yet.
    echo Run start_pripyat_p6_editor_capture.bat first and press [F8] to capture frames.
    pause
    exit /b 1
)
if not exist "%CLASSES%" (
    > "%CLASSES%" echo highrise_9
    >> "%CLASSES%" echo wide_building
    >> "%CLASSES%" echo key_building
    >> "%CLASSES%" echo window
    >> "%CLASSES%" echo room
    >> "%CLASSES%" echo staircase
    >> "%CLASSES%" echo entrance
)
echo Starting Pripyat P6 YOLO Labeler [1=highrise_9, 2=wide, 3=key, 4=window, 5=room, 6=staircase, 7=entrance]...
"D:\venvs\drone_ai\Scripts\python.exe" label_kamikaze_yolo.py --dir "%DATA_DIR%" --classes "%CLASSES%" --default-class 3 %*
set "RC=%ERRORLEVEL%"
if not "%~1"=="--help" pause
exit /b %RC%
