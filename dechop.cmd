@echo off
rem Sleep de bronclip en de Seedance-render samen op dit bestand.
rem De herstelde clip (<render>_dechop.mov) en een kijkkopie komen naast de render.
setlocal
rem Waar staat je ComfyUI-portable? / Where is your ComfyUI portable folder?
rem Haal "rem" weg en vul in, of zet DECHOP_COMFY als omgevingsvariabele.
rem Remove "rem" and fill in, or set DECHOP_COMFY as an environment variable.
rem set "DECHOP_COMFY=C:\ComfyUI_windows_portable"
set "PY=%USERPROFILE%\miniconda3\python.exe"
if not exist "%PY%" set "PY=python"
if "%~2"=="" (
  echo Sleep twee bestanden op dit pictogram: de bronclip en de Seedance-render.
  echo De volgorde maakt niet uit.
  echo.
  pause
  exit /b 1
)
"%PY%" "%~dp0dechop.py" --auto --herstel --preview %*
echo.
pause
