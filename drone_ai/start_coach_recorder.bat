@echo off
cd /d "%~dp0"
D:\venvs\drone_ai\Scripts\python.exe coach_recorder.py --size 960 540 --kamikaze-fps 4.0 --jpeg-quality 82 --min-free-gb 2.5
pause
