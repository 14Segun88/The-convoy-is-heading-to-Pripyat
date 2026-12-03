@echo off
cd /d "%~dp0"
echo Rebuilding Blender 5.2 3D assets (.glb + .blend) into godot_sim\assets\models\...
"D:\Blender\blender.exe" --background --python "%~dp0..\godot_sim\blender_assets\generate_assets.py"
pause
exit /b %ERRORLEVEL%
