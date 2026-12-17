@echo off
chcp 65001 >nul
setlocal
set "MODE=game"
if /I "%~1"=="full" set "MODE=full"
echo [PRIPYAT P6 RESTORE] Mode: %MODE% ^(usage: restore_pripyat_from_git.bat [game^|full]^)
python "%~dp0restore_pripyat_from_git.py" --mode %MODE%
if errorlevel 1 (
    echo [ERROR] Restore failed!
    pause
    exit /b 1
)
echo [OK] Готово! Для запуска игры запустите start_pripyat_p6_exe.bat
pause
endlocal
