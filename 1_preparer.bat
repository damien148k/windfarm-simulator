@echo off
cd /d "%~dp0"
call outils\_env.bat || exit /b 1
%BL% outils\preparer.py -- config.json
echo.
pause
