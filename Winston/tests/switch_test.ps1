# The real pc_release.ps1, started from inside Winston as an update does it (-FromApp), on this PC but in a temporary folder, with a
# stand-in for Winston.exe and a scheduled task of its own. It never touches a real Winston, his task, his shortcuts or his settings.
$ErrorActionPreference = 'Stop'
$base = Join-Path $env:TEMP ('winston-switch-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
$local, $task, $bad = (Join-Path $base 'Local'), 'WinstonCompanionTest', 0
$old, $new = ('a' * 12), ('b' * 12)
function Say($ok, $what) { if ($ok) { "ok   $what" } else { "FAIL $what"; $script:bad++ } }
function Mine { @(Get-Process Winston -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$base\*" }) }
function Runs { $i = Get-Content "$local\Winston\Companion\instance.json" -Raw | ConvertFrom-Json; $p = Get-Process -Id $i.pid -ErrorAction SilentlyContinue; if ($p) { $p.Path } }
function Go($words, $seconds) {
    Remove-Item "$local\done.txt" -ErrorAction SilentlyContinue
    Set-Content "$local\Winston\Companion\go" $words -NoNewline
    for ($n = 0; $n -lt $seconds -and -not (Test-Path "$local\done.txt"); $n++) { Start-Sleep 1 }
    if (Test-Path "$local\done.txt") { (Get-Content "$local\done.txt" -Raw).Trim() } else { 'it never finished' }
}
try {
    foreach ($d in 'Companion', 'Incoming', 'Releases', 'Backups') { New-Item "$local\Winston\$d" -ItemType Directory -Force | Out-Null }
    $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $csc /nologo /target:winexe "/out:$base\Winston.exe" (Join-Path $PSScriptRoot 'switch_stand_in.cs') | Out-Null
    foreach ($v in $old, $new) { New-Item "$local\Winston\Releases\Main-$v\Winston" -ItemType Directory -Force | Out-Null; Copy-Item "$base\Winston.exe" "$local\Winston\Releases\Main-$v\Winston\" }
    $oldExe, $newExe = "$local\Winston\Releases\Main-$old\Winston\Winston.exe", "$local\Winston\Releases\Main-$new\Winston\Winston.exe"
    # The same script, with the test's task, a shorter wait for a version that never answers, and its last word kept.
    $script = (Get-Content (Join-Path $PSScriptRoot '..\tools\pc_release.ps1') -Raw).Replace("'WinstonCompanion'", "'$task'").Replace('Answers $new 90', 'Answers $new 12')
    $script = $script.Replace('trap { Write-Output "PROBLEM: $($_.Exception.Message)"; exit 1 }', "trap { Set-Content '$local\done.txt' `"PROBLEM: `$(`$_.Exception.Message)`"; exit 1 }") + "`r`nSet-Content '$local\done.txt' 'finished'`r`n"
    if ($script -notlike "*$task*" -or $script -like "*'WinstonCompanion'*") { throw 'the test would have used the real task' }
    Set-Content "$local\Winston\Incoming\pc_release.ps1" $script -Encoding UTF8
    Set-Content "$local\Winston\Companion\config.json" 'his settings'
    Set-Content "$local\Winston\Companion\some-key.dpapi" 'his key'
    Register-ScheduledTask -TaskName $task -Action (New-ScheduledTaskAction -Execute $oldExe -Argument '--watchdog --background') -Force | Out-Null
    Start-ScheduledTask -TaskName $task
    Start-Sleep 4
    Say ((Runs) -eq $oldExe) 'the old one runs, started by its task'

    $said = Go "-Do switch -Version $new -FromApp" 60
    Say ($said -eq 'finished' -and (Runs) -eq $newExe) "a good update: the script outlives the Winston that started it ($said)"
    Say (@(Mine | Where-Object Path -eq $oldExe).Count -eq 0) 'nothing of the old one is left running'
    Say ((Get-Content "$local\Winston\Companion\some-key.dpapi") -eq 'his key') 'his settings and keys are where they were'

    $said = Go '-Do back -FromApp' 60
    Say ($said -eq 'finished' -and (Runs) -eq $oldExe) "going back ($said)"

    Set-Content (Join-Path (Split-Path $newExe) 'broken') 'x'
    $said = Go "-Do switch -Version $new -FromApp" 90
    Say ($said -like '*back on the version he had: True*' -and (Runs) -eq $oldExe) "a version that doesn't start: the old one is back by itself ($said)"
    Remove-Item (Join-Path (Split-Path $newExe) 'broken')

    Set-Content (Join-Path (Split-Path $oldExe) 'stubborn') 'x'
    $said = Go "-Do switch -Version $new -FromApp" 90
    Say ($said -eq 'finished' -and (Runs) -eq $newExe) "an old one that won't close when asked is ended, and the script goes on ($said)"
    Say ((Get-Content "$local\Winston\Companion\config.json") -eq 'his settings') 'and his settings are still there'
} catch { Say $false "the test itself stumbled: $($_.Exception.Message) $($_.ScriptStackTrace)" }
finally {
    Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
    Mine | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep 1
    Mine | Stop-Process -Force -ErrorAction SilentlyContinue
    Remove-Item $base -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { "SWITCH TEST: $bad FAILED"; exit 1 } else { 'SWITCH TEST: all passed' }
