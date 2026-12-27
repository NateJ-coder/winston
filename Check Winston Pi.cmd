@echo off
rem Looks at why Winston does or does not answer. Changes nothing on the Pi.
title Check Winston's Pi
chcp 65001 >nul
cd /d "%~dp0"
"Winston\.venv\Scripts\python.exe" "Winston\tools\check_talk.py"
echo.
pause
