"""PROPOSAL, not wired in. Target: Winston/winston/pc_check.py (Windows only, no administrator rights)

"Why is my PC slow?" and "Why is the Wi-Fi slow?"

    measure() reads numbers -> explain() picks the cause -> repair() does one thing from a fixed list
    -> measure() again, so Winston reports what actually changed.

Only `repair` changes anything. explain() is plain logic, so it can be tested with invented numbers.
"""
from __future__ import annotations

import json
import subprocess
import time
import winreg

HIDDEN = subprocess.CREATE_NO_WINDOW
# Starting points. Tune them against two weeks of readings from his own PC.
LIMITS = {"cpu": 85, "memory_free_gb": 1.0, "memory_free_share": 0.10, "disk_free_gb": 15, "disk_busy": 90, "days_on": 10,
          "router_ms": 50, "internet_ms": 150, "lost": 0.2, "dns_ms": 500, "signal": 50}

PC = r"""
$os = Get-CimInstance Win32_OperatingSystem
$disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$env:SystemDrive'"
$cpu = @(); $busy = @()
1..4 | ForEach-Object {
  $cpu += (Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'").PercentProcessorTime
  $busy += 100 - (Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter "Name='_Total'").PercentIdleTime
  Start-Sleep -Milliseconds 700 }
$a = @{}; Get-Process | ForEach-Object { $a[$_.Id] = $_.CPU }
Start-Sleep 2
$cores = [Environment]::ProcessorCount
$apps = Get-Process | Group-Object ProcessName | ForEach-Object {
  $used = 0; $mem = 0; $window = $false
  foreach ($p in $_.Group) {
    if ($null -ne $p.CPU -and $null -ne $a[$p.Id]) { $used += $p.CPU - $a[$p.Id] }
    $mem += $p.WorkingSet64; if ($p.MainWindowHandle -ne 0) { $window = $true } }
  [pscustomobject]@{ name = $_.Name; cpu = [math]::Round(100 * $used / 2 / $cores); memory_gb = [math]::Round($mem / 1GB, 1); window = $window } }
@{ cpu = [math]::Round(($cpu | Measure-Object -Average).Average); disk_busy = [math]::Round(($busy | Measure-Object -Average).Average)
   memory_gb = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1); memory_free_gb = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
   disk_free_gb = [math]::Round($disk.FreeSpace / 1GB); days_on = [math]::Round(((Get-Date) - $os.LastBootUpTime).TotalDays, 1)
   restart_waiting = (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired')
   by_cpu = @($apps | Sort-Object cpu -Descending | Select-Object -First 3)
   by_memory = @($apps | Sort-Object memory_gb -Descending | Select-Object -First 3) } | ConvertTo-Json -Depth 4 -Compress
"""

# Three hops: the router, the internet, then names. Comparing them shows where the trouble is.
NETWORK = r"""
function Hop($to) {
  $r = @(Test-Connection $to -Count 5 -ErrorAction SilentlyContinue)
  @{ ms = $(if ($r.Count) { [math]::Round(($r | Measure-Object ResponseTime -Average).Average) } else { $null }); lost = (5 - $r.Count) / 5 } }
$route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
  Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
if (-not $route) { @{ connected = $false } | ConvertTo-Json -Compress; exit }
$card = Get-NetAdapter -InterfaceIndex $route.ifIndex -ErrorAction SilentlyContinue
# The first call also loads PowerShell's DNS module, so it is not timed. The middle of three ignores one slow answer.
$null = Resolve-DnsName 'example.com' -DnsOnly -ErrorAction SilentlyContinue
$dns = @('www.microsoft.com', 'www.wikipedia.org', 'www.google.com' | ForEach-Object {
  $site = $_; $t = Measure-Command { $ok = Resolve-DnsName $site -DnsOnly -ErrorAction SilentlyContinue }
  if ($ok) { $t.TotalMilliseconds } } | Sort-Object)
$signal = $null
$line = netsh wlan show interfaces 2>$null | Select-String '(\d+)%' | Select-Object -First 1
if ($line) { $signal = [int]$line.Matches[0].Groups[1].Value }
@{ connected = $true; wifi = ($card.PhysicalMediaType -match '802.11'); signal = $signal; router = (Hop $route.NextHop)
   internet = (Hop '1.1.1.1'); dns_ms = $(if ($dns.Count -ge 2) { [math]::Round($dns[1]) } else { $null }) } | ConvertTo-Json -Depth 3 -Compress
"""


def _powershell(script: str, timeout: int) -> dict:
    """Fixed scripts only. Nothing from a request is ever placed in the text."""
    run = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                         timeout=timeout, creationflags=HIDDEN)
    return json.loads(run.stdout)


def measure(about: str = "all") -> dict:
    reading = {"at": time.time()}
    for part, script in (("pc", PC), ("wifi", NETWORK)):
        if about in (part, "all"):
            try:
                reading[part] = _powershell(script, 60)
            except (subprocess.TimeoutExpired, json.JSONDecodeError) as e:
                reading[part] = {"error": type(e).__name__}
    return reading


# ------------------------------------------------------------------ what it means
def explain(reading: dict) -> dict:
    """Findings, most likely cause first. Each has plain words and, if there is one, a repair to offer."""
    findings = _network(reading["wifi"]) if "wifi" in reading else []
    findings += _pc(reading["pc"]) if "pc" in reading else []
    if findings:
        first = findings[0]
        say = first["say"] + (" " + first["offer"] if first.get("offer") else "")
    else:
        say = "I checked, and nothing looks wrong right now. If it happens again, ask me while it's slow."
    return {"say": say, "findings": findings}


def _finding(code, say, repair=None, offer=None, **extra):
    return {"code": code, "say": say, "repair": repair, "offer": offer, **extra}


def _pc(pc: dict) -> list[dict]:
    if "error" in pc:
        return [_finding("not_measured", "Your PC was too busy to finish the check.")]
    out, low = [], LIMITS
    if pc["disk_free_gb"] < low["disk_free_gb"]:
        out.append(_finding("disk_full", f"Your PC is almost full: {pc['disk_free_gb']} GB left.", "open_storage",
                            "Shall I open the page that shows what's using the space?"))
    short = pc["memory_free_gb"] < max(low["memory_free_gb"], pc["memory_gb"] * low["memory_free_share"])
    if short or pc["cpu"] > low["cpu"]:
        app = (pc["by_memory"] if short else pc["by_cpu"])[0]
        what = "using most of the memory" if short else "keeping the PC busy"
        # Offer to close only something with a window, so it can ask him to save first.
        can_close = app["window"] and app["name"].lower() not in KEEP_OPEN
        out.append(_finding("busy_app", f"{_name(app['name'])} is {what}.", "close_app" if can_close else None,
                            f"Shall I ask {_name(app['name'])} to close? You'll be able to save first." if can_close else None,
                            target=app["name"]))
    elif pc["disk_busy"] > low["disk_busy"]:
        out.append(_finding("disk_busy", "The disk is working flat out, often because of updates or file syncing. "
                                         "It usually settles in a few minutes."))
    if pc["restart_waiting"] or pc["days_on"] > low["days_on"]:
        why = "Windows is waiting to finish an update" if pc["restart_waiting"] else f"Your PC has been on for {pc['days_on']:.0f} days"
        out.append(_finding("restart", f"{why}. A restart should help.", "restart_pc", "Tell me when it suits you."))
    return out


def _network(net: dict) -> list[dict]:
    if "error" in net:
        return [_finding("not_measured", "I couldn't finish checking the connection.")]
    if not net["connected"]:
        return [_finding("offline", "Your PC isn't connected to a network.")]
    low = LIMITS

    def bad(hop, limit):
        return hop["ms"] is None or hop["ms"] > limit or hop["lost"] >= low["lost"]

    weak = net["signal"] is not None and net["signal"] < low["signal"]
    internet_bad, router_bad = bad(net["internet"], low["internet_ms"]), bad(net["router"], low["router_ms"])
    # Some routers ignore pings. If the internet is fine, a silent router is not a fault.
    if router_bad and (internet_bad or net["router"]["ms"] is not None):
        if not net["wifi"]:
            return [_finding("cable", "The trouble is between your PC and the router. Check the network cable at both ends.")]
        if weak:
            return [_finding("weak_wifi", "The Wi-Fi signal is weak where your PC is. Moving closer to the router, or using a cable, will help.")]
        return [_finding("wifi", "The Wi-Fi between your PC and the router is struggling.", "reconnect_wifi",
                         "Shall I reconnect it? You'll be offline for about ten seconds.")]
    if internet_bad:
        return [_finding("provider", "Your Wi-Fi is fine. The internet line itself is slow, so it's one for your provider.")]
    if net["dns_ms"] is None or net["dns_ms"] > low["dns_ms"]:
        return [_finding("dns", "The connection is fine, but looking up website names is slow.", "flush_dns",
                         "I can refresh that. You won't notice anything.")]
    return []


NAMES = {"chrome": "Chrome", "msedge": "Edge", "excel": "Excel", "winword": "Word", "outlook": "Outlook", "olk": "Outlook",
         "ms-teams": "Teams", "onedrive": "OneDrive", "msmpeng": "Windows' virus scan"}


def _name(process: str) -> str:
    return NAMES.get(process.lower(), process)


# ------------------------------------------------------------------ repairs
# Closing a browser can end sign-ins, so it is never offered. Nor is anything Windows needs.
KEEP_OPEN = {"chrome", "msedge", "firefox", "brave", "explorer", "winston", "ms-teams", "outlook", "olk", "dwm", "system"}

# Left out on purpose: clearing cookies (signs him out everywhere), ending programs by force (loses work),
# drivers, registry cleaners, virus protection, router settings and deleting files.
REPAIRS = ("flush_dns", "reconnect_wifi", "close_app", "open_storage", "restart_pc")


def in_a_call() -> bool:
    """True while any app is using the microphone. Windows records a stop time of 0 until it finishes."""
    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

    def active(path):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                try:
                    if winreg.QueryValueEx(key, "LastUsedTimeStop")[0] == 0:
                        return True
                except FileNotFoundError:
                    pass
                children = [winreg.EnumKey(key, n) for n in range(winreg.QueryInfoKey(key)[0])]
        except OSError:
            return False
        return any(active(f"{path}\\{child}") for child in children)

    return active(base)


def repair(name: str, target: str | None, offered: list[dict]) -> dict:
    """Run one repair that explain() offered and the user agreed to. `offered` is that check's findings."""
    match = next((f for f in offered if f["repair"] == name and f.get("target") == target), None)
    if name not in REPAIRS or not match:
        return {"outcome": "refused", "say": "I need to check again before I change anything."}
    if name in ("reconnect_wifi", "restart_pc", "close_app") and in_a_call():
        return {"outcome": "waiting", "say": "You look to be on a call. Tell me when you're done and I'll do it."}
    return globals()[f"_{name}"](target)


def _done(ok, say, problem):
    return {"outcome": "done" if ok else "failed", "say": say if ok else problem}


def _run(*args) -> bool:
    return subprocess.run(args, capture_output=True, timeout=30, creationflags=HIDDEN).returncode == 0


def _flush_dns(_):
    return _done(_run("ipconfig", "/flushdns"), "Done.", "Windows wouldn't let me refresh it.")


def _reconnect_wifi(_):
    """Needs no administrator rights. Only for a saved network that connects by itself."""
    script = ("$p = Get-NetConnectionProfile | Where-Object { (Get-NetAdapter -InterfaceIndex $_.InterfaceIndex)."
              "PhysicalMediaType -match '802.11' } | Select-Object -First 1; @{ card = $p.InterfaceAlias } | ConvertTo-Json -Compress")
    card = _powershell(script, 30)["card"]
    saved = _wifi_profile(card) if card else None
    if not saved:
        return _done(False, "", "I couldn't tell which Wi-Fi to reconnect to, so I left it alone.")
    _run("netsh", "wlan", "disconnect", f"interface={card}")
    time.sleep(2)
    for _try in range(3):
        if _run("netsh", "wlan", "connect", f"name={saved}", f"interface={card}"):
            time.sleep(6)
            if _powershell(NETWORK, 60).get("connected"):
                return _done(True, "You're back online.", "")
    return _done(False, "", f"The Wi-Fi hasn't come back. Click the Wi-Fi symbol by the clock and choose {saved}.")


def _wifi_profile(card: str) -> str | None:
    """The saved profile in use. Windows 11 may refuse this until location access is on for desktop apps."""
    out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, creationflags=HIDDEN).stdout
    block = out.partition(card)[2]
    for line in block.splitlines():
        label, _, value = line.partition(":")
        if label.strip() == "Profile":              # English Windows. Use the WLAN API if his is not
            return value.strip() or None
    return None


def _close_app(target):
    """The same as clicking X. The app can ask him to save, and it can say no."""
    if target.lower() in KEEP_OPEN:
        return _done(False, "", "I leave that one for you to close.")
    subprocess.run(["taskkill", "/IM", f"{target}.exe"], capture_output=True, creationflags=HIDDEN)   # never /F
    time.sleep(5)
    left = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {target}.exe", "/NH"], capture_output=True, text=True,
                          creationflags=HIDDEN).stdout
    return _done(target.lower() not in left.lower(), f"{_name(target)} is closed.", f"{_name(target)} is still open. It may be asking you to save.")


def _open_storage(_):
    subprocess.Popen(["explorer.exe", "ms-settings:storagesense"])
    return _done(True, "It's on your screen. I haven't deleted anything.", "")


def _restart_pc(_):
    """/t 0 on purpose: any longer delay also forces apps shut, which loses unsaved work."""
    return _done(_run("shutdown", "/r", "/t", "0"), "Restarting. I'll be here when it's back.", "Windows wouldn't restart.")


def compare(before: dict, after: dict) -> str:
    """Say what really changed after a repair."""
    old, new = ({f["code"] for f in explain(r)["findings"]} for r in (before, after))
    if not new:
        return "That fixed it."
    return "That's better, but there's more: " + explain(after)["say"] if old - new else "That didn't help. " + explain(after)["say"]
