@echo off
rem Signs a tested build and puts it in the private GitHub repository, where Winston fetches it. Started by Nate only.
rem   "Publish build to Winston.cmd" "%LOCALAPPDATA%\Winston\ReleaseRunner\build-five"
setlocal
cd /d "%~dp0"
if "%~1"=="" (echo Drop the build's folder on this file, for example ReleaseRunner\build-five. & pause & exit /b 1)
set "PY=%~dp0Winston\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=C:\Projects\Projects\Claude\Winston mk1\Winston\.venv\Scripts\python.exe"
"%PY%" "%~dp0Winston\tools\publish_build.py" "%~1"
echo.
pause
