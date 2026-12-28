@echo off
rem Copies Winston's fault record from his dad's PC to this laptop, for Claude to read. Changes nothing on his PC.
title Get Winston's report
chcp 65001 >nul
cd /d "%~dp0"
"Winston\.venv\Scripts\python.exe" "Winston\tools\send_to_pc.py" --report
echo.
pause
