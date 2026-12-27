# Builds the double-clickable app into .\App\Winston\Winston.exe
# Works from any checkout location: every path is relative to this script.
# Python: set WINSTON_PYTHON to a python.exe, otherwise the "py -3.14" launcher or "python" on PATH is used.
param([switch]$Dev)  # -Dev also installs the test extras (requirements-dev.txt)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    if ($env:WINSTON_PYTHON) { & $env:WINSTON_PYTHON -m venv .venv }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { & py -3.14 -m venv .venv }
    else { & python -m venv .venv }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) { throw "Could not create .venv (Python 3.14 required)" }
}
$req = if ($Dev) { "requirements-dev.txt" } else { "requirements.txt" }
& $venvPy -m pip install --disable-pip-version-check -q -r (Join-Path $PSScriptRoot $req)
if ($LASTEXITCODE -ne 0) { throw "pip install -r $req failed" }
$ui = Join-Path $PSScriptRoot "winston\ui"
$welcome = Join-Path $PSScriptRoot "..\desk\Welcome UI"
$lookup = Join-Path $PSScriptRoot "..\desk\Lookup UI"
$deskAssets = Join-Path $PSScriptRoot "..\desk\assets"
$desk = Join-Path $PSScriptRoot "..\desk"
$core = Join-Path $PSScriptRoot "..\core"
$ico = Join-Path $PSScriptRoot "winston.ico"
& (Join-Path $PSScriptRoot "tools\build-desk-voice.ps1")
$voice = Join-Path $PSScriptRoot "build\DeskVoice.exe"
& $venvPy (Join-Path $PSScriptRoot "tools\generate_practice_coverage.py")
if ($LASTEXITCODE -ne 0) { throw "Capability catalog generation failed" }
& (Join-Path $PSScriptRoot ".venv\Scripts\pyinstaller.exe") --noconfirm --clean --windowed --name Winston --icon $ico `
  --add-data "$ui;winston\ui" --add-binary "$voice;winston\ui" --add-data "$welcome;winston\ui\Welcome UI" `
  --add-data "$lookup;winston\ui\Lookup UI" `
  --add-data "$desk;winston\ui\Desk" `
  --add-data "$deskAssets;winston\ui\assets" --paths $core --hidden-import pystray._win32 --collect-all playwright --collect-all pypdfium2 --collect-all pypdfium2_raw `
  --distpath (Join-Path $PSScriptRoot "App") --workpath (Join-Path $PSScriptRoot "build\work") `
  --specpath (Join-Path $PSScriptRoot "build") (Join-Path $PSScriptRoot "launch.py")
if ($LASTEXITCODE -ne 0) { throw "Build failed" }
Write-Host "Built: $PSScriptRoot\App\Winston\Winston.exe"
Write-Host "Now check it: .venv\Scripts\python.exe tools\check_build.py"
