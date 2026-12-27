@echo off
rem Sends the Pi the latest Winston, the local models and talking at the desk. Nathan types the passphrase and the Pi's password here.
title Finish Winston's Pi
cd /d "%~dp0"
"Winston\.venv\Scripts\python.exe" "Winston\tools\finish_pi.py" %*
echo.
pause
