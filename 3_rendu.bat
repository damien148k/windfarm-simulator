@echo off
cd /d "%~dp0"
call outils\_env.bat || exit /b 1
echo Calcul de toutes les images. Cela peut durer plusieurs heures.
echo Vous pouvez fermer cette fenetre pour interrompre : en relancant, le calcul reprend ou il s'etait arrete.
%BL% outils\scene_blender.py -- config.json rendu
echo.
pause
