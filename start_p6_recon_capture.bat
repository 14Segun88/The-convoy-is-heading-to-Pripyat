@echo off
cd /d "%~dp0\pripyat_defense"
echo ============================================================
echo   P6 RECON DRONE — RUCNAYA SJEMKA SKRINSHOTOV (STADIJA 1)
echo   F7  = Sochranit 1 skrinshot (bez HUD)
echo   F8  = Vkl/Vykl avto-seriju pri oblete doma (raz v 0.8 sek)
echo   F10 = Ostanovit
echo   Papka: D:\drone_ai_demos\p6_recon_manual_batch1
echo ============================================================
"D:\venvs\drone_ai\Scripts\python.exe" p6_recon_capture.py --out D:\drone_ai_demos\p6_recon_manual_batch1
pause
exit /b %ERRORLEVEL%
