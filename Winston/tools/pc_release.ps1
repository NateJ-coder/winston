# Runs on Craige's PC, sent there by send_to_pc.py. Windows PowerShell 5.1.
#   look    what is there now; changes nothing
#   stage   unpack a new version beside the others; the running Winston is not touched
#   switch  quit the old one, back up his settings, start the new one; goes back by itself if it doesn't answer
#   back    the version and settings from before the last switch
# -FromApp  Winston himself started it, for an update Nate signed (winston/updates.py). It may then be running inside his own
#           scheduled task, so that task is never stopped as a whole: that would end this script in the middle.
param([ValidateSet('look', 'stage', 'switch', 'back')][string]$Do = 'look', [string]$Version = '', [string]$Sha = '', [switch]$FromApp)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
trap { Write-Output "PROBLEM: $($_.Exception.Message)"; exit 1 }
$Home1 = Join-Path $env:LOCALAPPDATA 'Winston'
$Data = Join-Path $Home1 'Companion'
$Releases = Join-Path $Home1 'Releases'
$Inbox = Join-Path $Home1 'Incoming'
$Backups = Join-Path $Home1 'Backups'
$Task = 'WinstonCompanion'

function Exe-Of($name) { Join-Path $Releases "$name\Winston\Winston.exe" }
function Current-Exe { (Get-ScheduledTask -TaskName $Task).Actions[0].Execute.Trim('"') }
function Ours { Get-Process -Name Winston -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($Releases, 'OrdinalIgnoreCase') } }

function Answers($exe, $seconds) {
    # It is up when the process named in instance.json is this exe and its page loads.
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) {
        try {
            $i = Get-Content (Join-Path $Data 'instance.json') -Raw | ConvertFrom-Json
            $p = Get-Process -Id $i.pid -ErrorAction Stop
            if ($p.Path -eq $exe -and (Invoke-WebRequest "http://127.0.0.1:$($i.port)/Desk/index.html" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200) { return $true }
        } catch { }
        Start-Sleep 1
    }
    return $false
}

function Quit-Winston {
    if (-not (Ours)) { return }
    try {
        $i = Get-Content (Join-Path $Data 'instance.json') -Raw | ConvertFrom-Json
        Invoke-WebRequest "http://127.0.0.1:$($i.port)/api/quit" -Method Post -Body '{}' -ContentType 'application/json' -Headers @{ 'X-Winston-Token' = $i.token } -UseBasicParsing -TimeoutSec 10 | Out-Null
    } catch { }
    for ($n = 0; $n -lt 30 -and (Ours); $n++) { Start-Sleep 1 }
    if (Ours) {
        # the watchdog first, or it starts another
        if ($FromApp) {
            $watch = Get-CimInstance Win32_Process -Filter "Name='Winston.exe'" | Where-Object { $_.CommandLine -like '*--watchdog*' } | ForEach-Object ProcessId
            Ours | Where-Object { $watch -contains $_.Id } | Stop-Process -Force
        } else { Stop-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue }
        Ours | Stop-Process -Force
        Start-Sleep 2
    }
    if (Ours) { throw 'The old Winston would not stop. Nothing was changed.' }
}

function Point-To($exe) {
    $action = New-ScheduledTaskAction -Execute $exe -Argument '--watchdog --background' -WorkingDirectory (Split-Path $exe)
    Set-ScheduledTask -TaskName $Task -Action $action | Out-Null
    # His shortcuts and the start-at-sign-in setting, when they open a version from our own folder.
    $shell = New-Object -ComObject WScript.Shell
    foreach ($link in Shortcuts) {
        $s = $shell.CreateShortcut($link)
        $s.TargetPath = $exe
        $s.WorkingDirectory = Split-Path $exe
        $s.IconLocation = "$exe,0"
        $s.Save()
    }
    $run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
    if (Starts-Itself) { Set-ItemProperty $run -Name Winston -Value "`"$exe`" --watchdog --background" }
}

function Starts-Itself {
    $value = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).Winston
    [bool]($value -and $value -like "*$Releases*")
}

function Shortcuts {
    $shell = New-Object -ComObject WScript.Shell
    $places = 'Desktop', 'Programs', 'Startup' | ForEach-Object { [Environment]::GetFolderPath($_) } | Where-Object { $_ -and (Test-Path $_) } | Select-Object -Unique
    Get-ChildItem $places -Filter '*.lnk' -Recurse -ErrorAction SilentlyContinue | ForEach-Object FullName | Select-Object -Unique |
        Where-Object { $shell.CreateShortcut($_).TargetPath -like "$Releases\*\Winston.exe" }
}

function Save-Data($to) {
    # His settings, tasks, sign-ins and notebook. The indexes and the window's cache are made again by themselves.
    robocopy $Data $to /E /XD (Join-Path $Data 'indexes') (Join-Path $Data 'window-profile') (Join-Path $Data 'window-profile-before-reset-20261208070917') /R:2 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'His settings could not be backed up. Nothing was changed.' }
    $global:LASTEXITCODE = 0
}

function Restore-From($backup) {
    $was = Get-Content (Join-Path $backup 'switch.json') -Raw | ConvertFrom-Json
    # What the newer version hadn't yet folded into its databases must not be replayed into the older ones.
    Get-ChildItem $Data -Recurse -File -Include '*-wal', '*-shm' | Where-Object { $_.FullName -notmatch '\\(indexes|window-profile[^\\]*)\\' } | Remove-Item -Force
    robocopy (Join-Path $backup 'Companion') $Data /E /R:2 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "His old settings are in $backup but could not be put back." }
    $global:LASTEXITCODE = 0
    Point-To $was.before
    Start-ScheduledTask -TaskName $Task
    Rename-Item (Join-Path $backup 'switch.json') 'switch.used.json'          # once only: later work is never rolled back by accident
    return $was.before
}

$global:LASTEXITCODE = 0
switch ($Do) {
    'look' {
        $exe = Current-Exe
        "Runs now: $exe ($(@(Ours).Count) processes)"
        "It answers: $(Answers $exe 5)"
        "Shortcuts: $((@(Shortcuts) | ForEach-Object { Split-Path $_ -Leaf }) -join ', '). Starts by its own setting: $(Starts-Itself)"
        "Versions here: $((Get-ChildItem $Releases -Directory | ForEach-Object Name) -join ', ')"
        "Someone is signed in: $([bool](Get-CimInstance Win32_ComputerSystem).UserName). Free: $([math]::Round((Get-PSDrive C).Free / 1GB)) GB"
    }
    'stage' {
        if ($Version -notmatch '^[0-9a-f]{12}$' -or $Sha -notmatch '^[0-9a-f]{64}$') { throw 'Which version?' }
        $zip = Join-Path $Inbox "$Version.zip"
        if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $Sha) { Remove-Item $zip; throw 'The copy is damaged. Nothing was changed.' }
        $target, $fresh = (Join-Path $Releases "Main-$Version"), (Join-Path $Releases "new-$Version")
        if (-not (Test-Path (Exe-Of "Main-$Version"))) {
            if (Test-Path $fresh) { Remove-Item $fresh -Recurse -Force }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [IO.Compression.ZipFile]::ExtractToDirectory($zip, $fresh)
            if (-not (Test-Path (Join-Path $fresh 'Winston\Winston.exe'))) { throw 'The package has no Winston in it.' }
            Rename-Item $fresh (Split-Path $target -Leaf)
        }
        Remove-Item $zip
        "Ready on his PC: Main-$Version. The Winston he uses now is untouched."
    }
    'switch' {
        $new, $old = (Exe-Of "Main-$Version"), (Current-Exe)
        if ($Version -notmatch '^[0-9a-f]{12}$' -or -not (Test-Path $new)) { throw "Main-$Version isn't on this PC yet." }
        if ($old -eq $new) { 'His PC already runs this version.'; return }
        if (-not (Get-CimInstance Win32_ComputerSystem).UserName) { throw 'Nobody is signed in on his PC, and Winston only runs while he is.' }
        $backup = Join-Path $Backups (Get-Date -Format 'yyyyMMdd-HHmmss')
        New-Item $backup -ItemType Directory -Force | Out-Null
        Quit-Winston
        try {
            Save-Data (Join-Path $backup 'Companion')
            @{ before = $old; after = $new } | ConvertTo-Json | Set-Content (Join-Path $backup 'switch.json') -Encoding UTF8
            Point-To $new
            Start-ScheduledTask -TaskName $Task
            if (-not (Answers $new 90)) { throw 'The new Winston did not answer.' }
            Start-Sleep 5
            if (-not (Answers $new 10)) { throw 'The new Winston stopped again.' }
        } catch {
            $why = $_.Exception.Message
            try { Quit-Winston } catch {
                Point-To $old
                throw "$why The new version would not close, so his settings were left as they are. After he signs out and in again he is on the old version. His old settings: $backup."
            }
            if (Test-Path (Join-Path $backup 'switch.json')) { Restore-From $backup | Out-Null } else { Point-To $old; Start-ScheduledTask -TaskName $Task }
            throw "$why He is back on the version he had: $(Answers $old 60)."
        }
        "His PC now runs Main-$Version. The old version and his old settings are kept ($backup)."
    }
    'back' {
        $backup = Get-ChildItem $Backups -Directory -ErrorAction SilentlyContinue | Where-Object { Test-Path (Join-Path $_.FullName 'switch.json') } | Sort-Object Name | Select-Object -Last 1
        if (-not $backup) { throw 'There is nothing to go back to.' }
        if ((Current-Exe) -ne (Get-Content (Join-Path $backup.FullName 'switch.json') -Raw | ConvertFrom-Json).after) { throw 'He is not on the version that backup belongs to.' }
        Quit-Winston
        $kept = Join-Path $Backups ("before-back-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
        Save-Data (Join-Path $kept 'Companion')
        $exe = Restore-From $backup.FullName
        if (-not (Answers $exe 60)) { throw 'The old version is set, but it does not answer.' }
        "His PC is back on $exe. What he did since then is kept in $kept."
    }
}
