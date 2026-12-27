@echo off
rem Sends the Pi the latest Winston, then the local models, then talking at the desk. Nathan types the passphrase and the Pi's password here.
title Finish Winston's Pi
cd /d "%~dp0"
set "PY=Winston\.venv\Scripts\python.exe"
if /i "%~1"=="talk" goto latest
echo STEP 1 of 3: the latest Winston
echo.
"%PY%" "Winston\tools\update_pi.py" --wait
if not "%errorlevel%"=="0" goto stopped
echo.
echo STEP 2 of 3: the local models (the Pi downloads about 1.4 GB, so this takes a while)
echo.
"%PY%" "Winston\tools\setup_local_brain.py"
if not "%errorlevel%"=="0" goto stopped
goto talk
:latest
echo The latest Winston first, without the local models
echo.
"%PY%" "Winston\tools\update_pi.py" --wait
if not "%errorlevel%"=="0" goto stopped
:talk
echo.
echo LAST STEP: talking at the desk
echo.
"%PY%" "Winston\tools\setup_talk.py"
if not "%errorlevel%"=="0" goto stopped
echo.
echo All done. Say "Winston" to him.
goto end
:stopped
echo.
echo It stopped there. Nothing after that step was changed. Tell Claude what the last lines say.
:end
echo.
pause
