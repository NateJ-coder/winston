$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$framework = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319'
$speech = Join-Path $env:SystemRoot 'Microsoft.NET\assembly\GAC_MSIL\System.Speech\v4.0_4.0.0.0__31bf3856ad364e35\System.Speech.dll'
if (!(Test-Path -LiteralPath $speech)) { throw 'Windows System.Speech is unavailable' }
$null = New-Item -ItemType Directory -Force (Join-Path $root 'build')
& "$framework\csc.exe" /nologo /target:exe /platform:x64 "/reference:$speech" "/out:$root\build\DeskVoice.exe" "$PSScriptRoot\DeskVoice.cs"
if ($LASTEXITCODE) { throw 'Could not build the Windows desk voice helper' }
