@echo off
rem Tests Winston's parts on the Pi while he runs. Keeps a record Claude can read. Changes nothing on the Pi.
title Test Winston's Pi
chcp 65001 >nul
cd /d "%~dp0"
"Winston\.venv\Scripts\python.exe" "Winston\tools\test_pi.py"
echo.
pause
