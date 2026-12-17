@echo off
chcp 65001 >nul
setlocal
set "UE4_EDITOR=D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Binaries\Win64\UE4Editor.exe"
set "UPROJECT=D:\AirSim_UE4\Projects\DroneFactorySim\DroneFactorySim.uproject"
if not exist "%UE4_EDITOR%" (
    echo [ОШИБКА] Не найден "%UE4_EDITOR%".
    pause
    exit /b 1
)
echo [ПРИПЯТЬ Р6 - БЫСТРЫЙ ТЕСТ -game] Без UI редактора и без перепаковки .pak (БПЛА-Матка PPO + FPV + A-Life)!
echo Управление: [1] АК-47 ; [2/T] Матка ([F] FLIR, [Q] Д-30, [K] FPV) ; [3] Очки FPV ([F6] Acro) ; [M] Бот PPO ; [F5] Релоад JSON
start "" "%UE4_EDITOR%" "%UPROJECT%" /Game/FlyingCPP/Maps/PripyatP6NativeMap?game=/Script/Blocks.PripyatP6GameMode -game -ResX=1600 -ResY=900 -WINDOWED -NoVerifyGC
endlocal
