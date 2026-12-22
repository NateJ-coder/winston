@echo off
rem Sends Winston's Pi the version on the main branch. Waits if the Pi is still off.
title Update Winston's Pi
cd /d "%~dp0"
"Winston\.venv\Scripts\python.exe" "Winston\tools\update_pi.py" --wait %*
echo.
pause
