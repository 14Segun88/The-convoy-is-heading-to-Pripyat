@echo off
setlocal
set "GAME_DIR=C:\PripyatGameBuild\WindowsNoEditor"
set "EXE_PATH=%GAME_DIR%\DroneFactorySim\Binaries\Win64\Blocks.exe"
set "OUT_DIR=D:\drone_ai_demos\pripyat_p6_indoor_nav_batch1"
if not exist "%EXE_PATH%" (
    echo [ERROR] Blocks.exe not found: "%EXE_PATH%"
    pause
    exit /b 1
)
echo [PRIPYAT P6] Dataset Capture Mode in Packaged Game. Output: %OUT_DIR%
echo   [F8]        = Clean Screenshot + 3D Pose .meta.json
echo   [V]         = Toggle Walk / Free-Fly FPV
echo   [PgUp/PgDn] = Floor Up / Down
echo   [F9]        = Next Building Archetype
echo   [M]         = Toggle Combat Pause
start "" /D "%GAME_DIR%" "%EXE_PATH%" /Game/FlyingCPP/Maps/PripyatP6NativeMap?game=/Script/Blocks.PripyatP6GameMode -P6DatasetCapture -DatasetOut="%OUT_DIR%" -ResX=1600 -ResY=900 -WINDOWED
endlocal
