"""A quick look at this PC: Wi-Fi and network, internet speed, disk, memory, battery and printers. It only looks; nothing is changed."""
from __future__ import annotations

import re
import time
import urllib.request

from .. import diagnostics
from .azores import JobError

KIND = "pc_check"
CHECKS = ("network", "speed", "disk", "memory", "battery", "printers")
SPEED = "https://speed.cloudflare.com"          # sends and takes made-up bytes; nothing of his
WORDS = {"speed": r"speed|bandwidth|fast|slow|mbps|download|upload", "network": r"wi-?fi|network|internet|router|signal|connect|online|dns",
         "disk": r"disk|space|storage|drive|full", "memory": r"memory|ram|slow|freez|hang", "battery": r"battery|charg|power|plugged", "printers": r"print|toner|paper|ink"}


def wanted(text: str) -> list:
    """Which checks a sentence is about. All of them when it doesn't say."""
    text = str(text or "").casefold()
    return [check for check in CHECKS if text == check or re.search(WORDS[check], text)] or list(CHECKS)


def network() -> dict:
    link, gateway, dns = diagnostics.wifi_link(), diagnostics.gateway_reachability(), diagnostics.dns_resolve("www.microsoft.com")
    try:
        text = diagnostics._run(["netsh", "wlan", "show", "interfaces"]).stdout
    except (OSError, diagnostics.subprocess.SubprocessError):
        text = ""
    rate = {key: float(m[1]) for key, word in (("receive_mbps", "Receive rate"), ("send_mbps", "Transmit rate")) if (m := re.search(rf"{word}[^:]*:\s*([\d.]+)", text, re.I))}
    band = re.search(r"^\s*Band\s*:\s*(.+)$", text, re.I | re.M)
    delays = [int(n) for n in re.findall(r"[=<](\d+)\s?ms\s+TTL", diagnostics._run(["ping", "-n", "5", "-w", "1200", "1.1.1.1"], timeout=12).stdout, re.I)]
    wired = not link.get("connected") and gateway.get("ok") is True
    parts = ["You're on a cable, not Wi-Fi." if wired else f"Wi-Fi {link['ssid'] or ''}: signal {link['signal']}" + (f", {band[1].strip()}" if band else "") + (f", linked at {rate['receive_mbps']:.0f} Mbps." if "receive_mbps" in rate else ".")
             if link.get("connected") else "This PC isn't connected to a network."]
    if gateway.get("ok") is False:
        parts.append("The router doesn't answer.")
    if delays:
        parts.append(f"The internet answers in {sum(delays) / len(delays):.0f} ms" + (f", with {5 - len(delays)} of 5 lost." if len(delays) < 5 else "."))
    elif link.get("connected") or wired:
        parts.append("The internet doesn't answer.")
    if dns.get("ok") is False and delays:
        parts.append("Website names can't be found, so pages won't open.")
    return {"said": " ".join(parts), "ok": bool(delays) and dns.get("ok") is not False, "wired": wired, "signal": link.get("signal"), "network": link.get("ssid"), "delay_ms": round(sum(delays) / len(delays)) if delays else None, "lost": 5 - len(delays), **rate}


def speed(seconds=6.0) -> dict:
    """What gets through, measured with made-up data for a few seconds each way."""
    def down():
        done, began = 0, time.monotonic()
        while time.monotonic() - began < seconds and done < 250_000_000:
            with urllib.request.urlopen(urllib.request.Request(f"{SPEED}/__down?bytes=25000000", headers={"User-Agent": "Mozilla/5.0 Winston"}), timeout=10) as reply:
                while time.monotonic() - began < seconds and (chunk := reply.read(262_144)):
                    done += len(chunk)
        return done * 8 / (time.monotonic() - began) / 1e6

    def up():
        done, began, piece = 0, time.monotonic(), b"0" * 1_000_000
        while time.monotonic() - began < seconds and done < 60_000_000:
            with urllib.request.urlopen(urllib.request.Request(f"{SPEED}/__up", data=piece, headers={"User-Agent": "Mozilla/5.0 Winston", "Content-Type": "application/octet-stream"}), timeout=15) as reply:
                reply.read()
            done += len(piece)
        return done * 8 / (time.monotonic() - began) / 1e6
    try:
        got = round(down(), 1)
    except OSError:
        return {"said": "I couldn't measure the internet speed.", "ok": False}
    try:
        sent = round(up(), 1)
    except OSError:
        sent = None
    return {"said": f"Internet: {got:.0f} Mbps down" + (f", {sent:.0f} up." if sent is not None else "."), "ok": got >= 5, "down_mbps": got, "up_mbps": sent}


def disk() -> dict:
    import psutil
    found = []
    for part in psutil.disk_partitions():
        if "fixed" in part.opts:
            try:
                use = psutil.disk_usage(part.mountpoint)
            except OSError:
                continue
            found.append({"drive": part.mountpoint[:2], "free_gb": round(use.free / 1e9), "size_gb": round(use.total / 1e9)})
    low = [d for d in found if d["free_gb"] < 15 or d["free_gb"] < d["size_gb"] * .07]
    return {"said": "Disk: " + ", ".join(f"{d['drive']} has {d['free_gb']} GB free of {d['size_gb']}" for d in found) + "." + (" That's getting full." if low else ""), "ok": not low, "drives": found}


def memory() -> dict:
    import psutil
    now = psutil.virtual_memory()
    big = {}
    for process in psutil.process_iter(["name", "memory_info"]):
        if process.info["memory_info"]:
            big[process.info["name"]] = big.get(process.info["name"], 0) + process.info["memory_info"].rss
    top = sorted(big, key=big.get, reverse=True)[:3]
    return {"said": f"Memory: {now.percent:.0f}% used." + (" Most by " + ", ".join(n.removesuffix(".exe") for n in top) + "." if now.percent > 75 else ""), "ok": now.percent < 90, "used_percent": now.percent, "biggest": top}


def battery() -> dict:
    import psutil
    now = psutil.sensors_battery()
    if now is None:
        return {"said": "This PC has no battery.", "ok": True}
    return {"said": f"Battery: {now.percent:.0f}%, " + ("plugged in." if now.power_plugged else "not plugged in."), "ok": now.power_plugged or now.percent > 20, "percent": now.percent, "plugged_in": bool(now.power_plugged)}


def printers() -> dict:
    from . import printing
    found = printing.printers()
    real = [p for p in found if not p["virtual"]]
    return {"said": "Printers: " + "; ".join(f"{p['name']}{' (usual one)' if p['usual'] else ''}, {p['says']}" for p in real) + "." if real else "No real printer is set up on this PC.",
            "ok": bool(real) and any(p["ready"] for p in real), "printers": real}


def run(job_id, params, ctx):
    ask = params.get("what")
    if not isinstance(ask, str) or not 0 < len(ask.strip()) <= 300:
        raise JobError("Tell me what to check.")
    results, names = {}, {"network": "Checking the network", "speed": "Measuring the internet speed", "disk": "Checking the disk", "memory": "Checking the memory", "battery": "Checking the battery", "printers": "Checking the printers"}
    for check in wanted(ask):
        ctx.step(names[check])
        try:
            results[check] = globals()[check]()
        except Exception as error:                  # one that can't be read doesn't hide the others
            results[check] = {"said": f"I couldn't check the {check}.", "ok": None, "problem": type(error).__name__}
    said = " ".join(r["said"] for r in results.values())
    return {"job_id": job_id, "kind": KIND, "job_status": "completed", "headline": said, "summary": {"action": KIND, "headline": said, "checks": results}}
