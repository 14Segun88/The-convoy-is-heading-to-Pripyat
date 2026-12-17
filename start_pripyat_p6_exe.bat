@echo off
setlocal
set "GAME_DIR="
if exist "C:\PripyatGameBuild\WindowsNoEditor\DroneFactorySim\Binaries\Win64\Blocks.exe" set "GAME_DIR=C:\PripyatGameBuild\WindowsNoEditor"
if not defined GAME_DIR if exist "%~dp0PripyatGameBuild\WindowsNoEditor\DroneFactorySim\Binaries\Win64\Blocks.exe" set "GAME_DIR=%~dp0PripyatGameBuild\WindowsNoEditor"
if not defined GAME_DIR if exist "D:\PripyatGameBuild\WindowsNoEditor\DroneFactorySim\Binaries\Win64\Blocks.exe" set "GAME_DIR=D:\PripyatGameBuild\WindowsNoEditor"
if not defined GAME_DIR (
    echo [ERROR] Blocks.exe not found in C:\PripyatGameBuild\WindowsNoEditor, %~dp0PripyatGameBuild\WindowsNoEditor, or D:\PripyatGameBuild\WindowsNoEditor
    echo Run restore_pripyat_from_git.bat first to download the WindowsNoEditor release!
    pause
    exit /b 1
)
set "EXE_PATH=%GAME_DIR%\DroneFactorySim\Binaries\Win64\Blocks.exe"
echo [PRIPYAT P6] Native .EXE Build Launch ^(C++ Blocks + HunterPPO + Mothership PPO + A-Life + D-30^)
echo   Cameras: [1] AK-47 Soldier ; [2/T] Mothership Recon ; [3] FPV Goggles [Q/E Cycle Drone, F6 AI/Acro]
echo   Combat:  WASD ; LMB-Fire ; RMB-Aim ; R-Reload ; G-GP25 ; M-Bot AI ; B-AutoArty ; H-Medkit ; F1-F4-Sectors ; E/F7-Roof
echo   Capture: [P]/[Pause]-Freeze Combat ^[while paused: V-FreeFly, PgUp/PgDn-Floors, F9-Buildings^] ; [F8]-Clean PNG
echo   Tools:   F5-Reload Configs ; Tab-Cursor ; Esc-Exit
start "" /D "%GAME_DIR%" "%EXE_PATH%" /Game/FlyingCPP/Maps/PripyatP6NativeMap?game=/Script/Blocks.PripyatP6GameMode -ResX=1600 -ResY=900 -WINDOWED
endlocal
