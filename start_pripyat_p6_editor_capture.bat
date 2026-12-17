@echo off
cd /d "%~dp0"
if not exist "D:\venvs\drone_ai\Scripts\python.exe" (
    echo [ERROR] Python venv not found: D:\venvs\drone_ai\Scripts\python.exe
    pause
    exit /b 1
)
echo Starting Pripyat P6 UE4 Editor Free-Flight Capture...
"D:\venvs\drone_ai\Scripts\python.exe" -u "pripyat_defense\editor_freefly_capture.py" --out "D:\drone_ai_demos\pripyat_p6_indoor_nav_batch1" %*
set "RC=%ERRORLEVEL%"
if not "%~1"=="--selftest" if not "%~1"=="--help" pause
exit /b %RC%
