@echo off
rem Gives Winston a new ElevenLabs key. It is tried first, and one that does not work changes nothing.
title New ElevenLabs key for Winston
chcp 65001 >nul
cd /d "%~dp0"
"Winston\.venv\Scripts\python.exe" "Winston\tools\new_voice_key.py"
echo.
pause
