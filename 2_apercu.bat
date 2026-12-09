@echo off
cd /d "%~dp0"
call outils\_env.bat || exit /b 1
set /p T=A quel instant de la video (en secondes) voulez-vous l'apercu ? 
%BL% outils\scene_blender.py -- config.json apercu %T%
echo.
echo L'image est dans le dossier "travail" (apercu_....jpg).
pause
