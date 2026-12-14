@echo off
cd /d "%~dp0\pripyat_defense"
echo ============================================================
echo   AVTO-DOSBOR SKRINSHOTOV P6 + OBUCHENIE YOLOv8 (STAGE 1)
echo   Podхватывает ваши ручные скриншоты из D:\drone_ai_demos\p6_recon_manual_batch1
echo   и дособирает ракурсы со всех 17 зданий Р6 + крыши/земля в UE 4.27
echo ============================================================
"D:\venvs\drone_ai\Scripts\python.exe" supplement_p6_recon_dataset.py --manual-dir D:\drone_ai_demos\p6_recon_manual_batch1 --epochs 55
pause
exit /b %ERRORLEVEL%
