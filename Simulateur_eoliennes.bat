@echo off
cd /d "%~dp0"
call outils\_env.bat || exit /b 1
title Simulateur d'eoliennes 360 (laisser cette fenetre ouverte)
echo Ouverture du simulateur dans le navigateur...
echo Laissez cette fenetre ouverte pendant l'utilisation. Fermez-la pour quitter.
"%BLENDER%" -b --factory-startup --python outils\interface.py
pause
