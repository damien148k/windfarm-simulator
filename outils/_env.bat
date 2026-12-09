@echo off
chcp 65001 >nul
rem Cherche Blender et ffmpeg sur ce PC
set "BLENDER="
for /f "delims=" %%i in ('where blender 2^>nul') do if not defined BLENDER set "BLENDER=%%i"
if not defined BLENDER (
  for /f "delims=" %%d in ('dir /b /ad /o-n "%ProgramFiles%\Blender Foundation" 2^>nul') do (
    if not defined BLENDER if exist "%ProgramFiles%\Blender Foundation\%%d\blender.exe" set "BLENDER=%ProgramFiles%\Blender Foundation\%%d\blender.exe"
  )
)
if not defined BLENDER (
  echo.
  echo ERREUR : Blender est introuvable. Installez-le depuis https://www.blender.org/download/
  echo puis relancez ce fichier.
  pause
  exit /b 1
)
if not defined FFMPEG (
  for /f "delims=" %%i in ('where ffmpeg 2^>nul') do if not defined FFMPEG set "FFMPEG=%%i"
)
if not defined FFMPEG if exist "%~dp0ffmpeg.exe" set "FFMPEG=%~dp0ffmpeg.exe"
if not defined FFMPEG (
  echo.
  echo ATTENTION : ffmpeg est introuvable. Installez-le avec la commande :
  echo     winget install Gyan.FFmpeg
  echo ou copiez ffmpeg.exe dans le dossier "outils". Fermez puis rouvrez cette fenetre ensuite.
  echo.
)
set "BL="%BLENDER%" -b --factory-startup --python-exit-code 1 --python"
exit /b 0
