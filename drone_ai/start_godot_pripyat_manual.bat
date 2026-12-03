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
echo Launching RUINED PRIPYAT 3D in Godot 4 (1=Kamikaze FPV, 2=Princess FLIR, 3=Overview, F4=City, F5=Port, R=Reset)...
"%GODOT_EXE%" --path "%~dp0..\godot_sim" -- --scenario=pripyat_city
exit /b %ERRORLEVEL%
