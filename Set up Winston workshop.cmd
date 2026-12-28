@echo off
rem Gives Winston his sandbox on the Pi. It tries to break out of it, and takes it off again if anything gets out.
rem To take it off yourself: "Set up Winston workshop.cmd" --remove
title Set up Winston's sandbox
cd /d "%~dp0"
set "PY=Winston\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=..\..\Winston mk1\Winston\.venv\Scripts\python.exe"
"%PY%" "Winston\tools\setup_workshop.py" %*
echo.
pause
