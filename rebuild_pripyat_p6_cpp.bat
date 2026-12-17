@echo off
chcp 65001 >nul
setlocal
set "BUILD_BAT=D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Build\BatchFiles\Build.bat"
set "UPROJECT=D:\AirSim_UE4\Projects\DroneFactorySim\DroneFactorySim.uproject"
echo [ПРИПЯТЬ Р6 — ИНКРЕМЕНТАЛЬНАЯ СБОРКА C++] Компиляция BlocksEditor...
call "%BUILD_BAT%" BlocksEditor Win64 Development "%UPROJECT%" -WaitMutex -FromMsBuild
if errorlevel 1 (
    echo [ОШИБКА] Сборка C++ завершилась с ошибкой!
    pause
    exit /b 1
)
echo [ГОТОВО] Сборка успешна. Запустите start_pripyat_p6_dev_game.bat (параметры JSON можно менять и без рестарта по [F5]).
pause
endlocal
