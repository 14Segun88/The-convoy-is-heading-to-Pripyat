@echo off
cd /d "%~dp0"
set "GODOT_EXE="
for /f "delims=" %%F in ('dir /b /o-n "D:\Godot\Godot_v4*_win64.exe" 2^>nul') do (
    echo %%F | findstr /i "_console" >nul || (
        set "GODOT_EXE=D:\Godot\%%F"
        goto :found
    )
)
echo [ERROR] Godot 4 executable not found in D:\Godot\
pause
exit /b 1

:found
echo Launching Godot 4 FPV Drone Swarm Arena (1=Kamikaze FPV, 2=Princess Thermal, 3=Overview, F1-F3=Scenario, R=Reset)...
"%GODOT_EXE%" --path "%~dp0..\godot_sim"
exit /b %ERRORLEVEL%
