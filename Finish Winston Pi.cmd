@echo off
rem Sends the Pi the latest Winston, then puts the local models on it. Nathan types the passphrase and the Pi's password here.
title Finish Winston's Pi
cd /d "%~dp0"
set "PY=Winston\.venv\Scripts\python.exe"
echo STEP 1 of 2: the latest Winston
echo.
"%PY%" "Winston\tools\update_pi.py" --wait
if not "%errorlevel%"=="0" goto stopped
echo.
echo STEP 2 of 2: the local models (the Pi downloads about 1.4 GB, so this takes a while)
echo.
"%PY%" "Winston\tools\setup_local_brain.py"
if not "%errorlevel%"=="0" goto stopped
echo.
echo All done.
goto end
:stopped
echo.
echo It stopped there. Nothing after that step was changed. Tell Claude what the last lines say.
:end
echo.
pause
