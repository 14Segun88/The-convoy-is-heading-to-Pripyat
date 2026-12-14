@echo off
cd /d "%~dp0"
echo Manual UE5 Flight Input + Horizon Recorder (30 Hz):
echo   AUTO-START: just press W in game to start recording (F7 optional to split sorties)
echo   F8 or C = MARKER tag (when braking/hovering)
echo   F12     = SAVE and EXIT
D:\venvs\drone_ai\Scripts\python.exe record_manual_flight.py --out-dir data\demos\manual_flights --fps 30.0 --keyframe-interval 0.5
pause
exit /b %ERRORLEVEL%
