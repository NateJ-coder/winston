"""Named, read-only diagnostics. No caller-supplied command lines."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from urllib.request import urlopen

_NAME = re.compile(r"^[A-Za-z0-9_. -]{1,100}$")


def _run(args, timeout=8):
    return subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout, creationflags=0x08000000,
    )


def wifi_link() -> dict:
    try:
        proc = _run(["netsh", "wlan", "show", "interfaces"])
        text = proc.stdout
        state = re.search(r"^\s*State\s*:\s*(.+)$", text, re.I | re.M)
        ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", text, re.I | re.M)
        signal = re.search(r"^\s*Signal\s*:\s*(.+)$", text, re.I | re.M)
        connected = bool(state and state.group(1).strip().casefold() == "connected")
        return {
            "check": "wifi_link", "available": proc.returncode == 0,
            "ok": connected, "connected": connected,
            "ssid": ssid.group(1).strip() if ssid else None,
            "signal": signal.group(1).strip() if signal else None,
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return _unavailable("wifi_link", exc)


def gateway_reachability() -> dict:
    try:
        proc = _run([
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "(Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' "
            "| Sort-Object RouteMetric | Select-Object -First 1).NextHop",
        ])
        gateway = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
        if not gateway or gateway == "0.0.0.0":
            return _unavailable("gateway", "No default gateway was found")
        ping = _run(["ping", "-n", "1", "-w", "1200", gateway], timeout=4)
        return {
            "check": "gateway", "available": True, "host": gateway,
            "ok": ping.returncode == 0, "reachable": ping.returncode == 0,
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return _unavailable("gateway", exc)


def dns_resolve(host: str) -> dict:
    if not isinstance(host, str) or not host.strip() or len(host) > 253:
        return _unavailable("dns", "No valid service host was supplied")
    try:
        addresses = sorted({item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
        return {
            "check": "dns", "available": True, "host": host,
            "ok": bool(addresses), "resolved": bool(addresses), "addresses": addresses,
        }
    except socket.gaierror as exc:
        return {
            "check": "dns", "available": True, "host": host,
            "ok": False, "resolved": False, "error": str(exc),
        }


def service_reachability(host: str, port=443) -> dict:
    if not isinstance(host, str) or not host.strip():
        return _unavailable("service_reachability", "No valid service host was supplied")
    try:
        started = time.monotonic()
        with socket.create_connection((host, int(port)), timeout=3):
            pass
        return {
            "check": "service_reachability", "available": True, "host": host,
            "port": int(port), "ok": True, "reachable": True,
            "latency_ms": round((time.monotonic() - started) * 1000),
        }
    except (OSError, ValueError) as exc:
        return {
            "check": "service_reachability", "available": True, "host": host,
            "port": port, "ok": False, "reachable": False, "error": str(exc),
        }


def process_status(name: str) -> dict:
    if not _NAME.fullmatch(name or ""):
        return _unavailable("process_status", "A valid process name is required")
    if not name.casefold().endswith(".exe"):
        name += ".exe"
    try:
        proc = _run(["tasklist.exe", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"])
        rows = [line for line in proc.stdout.splitlines() if line and "INFO:" not in line]
        return {"check": "process_status", "available": proc.returncode == 0,
                "name": name, "ok": True, "running": bool(rows), "instances": len(rows)}
    except (OSError, subprocess.SubprocessError) as exc:
        return _unavailable("process_status", exc)


def service_status(name: str) -> dict:
    if not _NAME.fullmatch(name or ""):
        return _unavailable("service_status", "A valid service name is required")
    try:
        proc = _run(["sc.exe", "query", name])
        running = "RUNNING" in proc.stdout
        return {"check": "service_status", "available": proc.returncode == 0,
                "name": name, "ok": proc.returncode == 0, "running": running,
                "state": "RUNNING" if running else "not_running",
                "access_error": "ACCESS_DENIED" in proc.stdout + proc.stderr}
    except (OSError, subprocess.SubprocessError) as exc:
        return _unavailable("service_status", exc)


def resource_pressure(drive: str | None = None) -> dict:
    drive = drive or os.environ.get("SystemDrive", "C:") + "\\"
    try:
        total, used, free = shutil.disk_usage(drive)
        return {
            "check": "resource_pressure", "available": True, "ok": True,
            "drive": drive, "disk_free_bytes": free, "disk_total_bytes": total,
            "disk_free_percent": round(free / total * 100, 1),
        }
    except OSError as exc:
        return _unavailable("resource_pressure", exc)


def recent_errors(source: str | None = None) -> dict:
    try:
        import win32evtlog
        server = "localhost"
        flags = win32evtlog.EVENTLOG_BACKWARDS_READ | win32evtlog.EVENTLOG_SEQUENTIAL_READ
        found = []
        for log_name in ("Application", "System"):
            handle = win32evtlog.OpenEventLog(server, log_name)
            try:
                for event in win32evtlog.ReadEventLog(handle, flags, 0)[:]:
                    if len(found) >= 5:
                        break
                    if event.EventType != win32evtlog.EVENTLOG_ERROR_TYPE:
                        continue
                    provider = str(event.SourceName or "")
                    if source and source.casefold() not in provider.casefold():
                        continue
                    found.append({
                        "log": log_name, "source": provider,
                        "event_id": int(event.EventID & 0xFFFF),
                        "time": str(event.TimeGenerated),
                    })
            finally:
                win32evtlog.CloseEventLog(handle)
        return {"check": "recent_errors", "available": True, "ok": True, "errors": found}
    except (ImportError, OSError) as exc:
        return _unavailable("recent_errors", exc)


def bandwidth_test(url: str, *, max_bytes=8_000_000, timeout=8.0) -> dict:
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        return _unavailable("bandwidth", "No approved bounded test URL was supplied")
    total = 0
    started = time.monotonic()
    try:
        with urlopen(url, timeout=timeout) as response:
            while total < max_bytes:
                chunk = response.read(min(256 * 1024, max_bytes - total))
                if not chunk:
                    break
                total += len(chunk)
        elapsed = max(0.001, time.monotonic() - started)
        return {
            "check": "bandwidth", "available": True, "ok": True, "ran": True,
            "bytes": total, "seconds": round(elapsed, 3),
            "mbps": round(total * 8 / elapsed / 1_000_000, 2),
        }
    except Exception as exc:
        return {
            "check": "bandwidth", "available": True, "ok": False, "ran": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _unavailable(check, reason) -> dict:
    return {
        "check": check, "available": False, "ok": None,
        "reason": str(reason),
    }
