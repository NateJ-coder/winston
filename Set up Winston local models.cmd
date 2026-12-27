@echo off
rem Puts Winston's local models on the Pi. Needs the Pi switched on.
title Set up Winston's local models
cd /d "%~dp0"
set "PY=Winston\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=..\..\Winston mk1\Winston\.venv\Scripts\python.exe"
"%PY%" "Winston\tools\setup_local_brain.py" %*
echo.
pause
