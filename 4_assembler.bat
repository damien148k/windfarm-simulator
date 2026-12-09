@echo off
cd /d "%~dp0"
call outils\_env.bat || exit /b 1
%BL% outils\assembler.py -- config.json
echo.
pause
