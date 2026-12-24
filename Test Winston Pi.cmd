@echo off
rem Tries the Pi's microphones, touch sensor and camera, and shows each step here. Waits if the Pi is still off.
rem To repeat one part: "Test Winston Pi.cmd" touch   (or mics, or camera)
title Test Winston's Pi
cd /d "%~dp0"
"Winston\.venv\Scripts\python.exe" "Winston\tools\test_pi.py" --wait %*
echo.
pause
