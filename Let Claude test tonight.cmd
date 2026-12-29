@echo off
rem Lets Claude LOOK at the Pi and at his dad's PC and run the tests that change nothing, for a few hours.
rem You type your passphrase once. Closing this window ends it. Nothing is installed anywhere.
title Let Claude test tonight
chcp 65001 >nul
cd /d "%~dp0"
"Winston\.venv\Scripts\python.exe" "Winston\tools\watch.py"
echo.
pause
