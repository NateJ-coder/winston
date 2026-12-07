"""PROPOSAL, not wired in. Target: pi/winston_check.py (standard library only, read-only)

Winston's own health, and the answer when the PC is the problem but cannot be reached.
Service names, paths and the PC's device name come from settings, never from a request.

settings = {"services": ["…"], "data": "/var/lib/winston", "checkins": "/var/lib/winston/jobs/checkins", "device": "…"}
"""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

LIMITS = {"hot_c": 80, "free_gb": 2, "memory_free_mb": 300, "pc_quiet_s": 180}
# `vcgencmd get_throttled` bits: what is true now, and what has happened since start-up.
LOW_POWER_NOW, LOW_POWER_BEFORE = 1 << 0, 1 << 16


def _out(*args) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def measure(settings: dict) -> dict:
    power = _out("vcgencmd", "get_throttled").partition("=")[2]
    heat = Path("/sys/class/thermal/thermal_zone0/temp")
    memory = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    seen = Path(settings["checkins"]) / f"{settings['device']}.json"
    return {
        "power": int(power, 16) if power else None,
        "heat_c": round(int(heat.read_text()) / 1000) if heat.exists() else None,
        "free_gb": round(shutil.disk_usage(settings["data"]).free / 1e9, 1),
        "memory_free_mb": int(memory["MemAvailable"].split()[0]) // 1024,
        "stopped": [s for s in settings["services"] if _out("systemctl", "is-active", s) != "active"],
        "clock_set": _out("timedatectl", "show", "-p", "NTPSynchronized", "--value") == "yes",
        "pc_quiet_s": round(time.time() - seen.stat().st_mtime) if seen.exists() else None,
    }


def explain(r: dict) -> dict:
    """`who` is the person who can fix it, so he is never handed a job he cannot do."""
    out = []

    def add(code, who, say):
        out.append({"code": code, "who": who, "say": say})

    if r["power"] and r["power"] & LOW_POWER_NOW:
        add("low_power", "user", "I'm not getting enough power. Please check that my own power plug is pushed in.")
    elif r["power"] and r["power"] & LOW_POWER_BEFORE:
        add("low_power_before", "maintainer", "My power dipped earlier. I'm fine now.")
    if r["heat_c"] and r["heat_c"] >= LIMITS["hot_c"]:
        add("hot", "user", "I'm running hot. Please check that nothing is covering me.")
    if r["stopped"]:
        add("stopped", "maintainer", "Part of me has stopped working.")
    if r["free_gb"] < LIMITS["free_gb"]:
        add("full", "maintainer", "I'm running out of space.")
    if r["memory_free_mb"] < LIMITS["memory_free_mb"]:
        add("memory", "maintainer", "I'm short of memory, so I may be slow.")
    if not r["clock_set"]:
        add("clock", "maintainer", "I'm not sure of the time, so reminders may be late.")
    if r["pc_quiet_s"] is None or r["pc_quiet_s"] > LIMITS["pc_quiet_s"]:
        add("pc_away", "user", "I can't reach your PC. If it's asleep, wake it and I'll carry on.")
    say = " ".join(f["say"] + (" I've made a note for whoever looks after me." if f["who"] == "maintainer" else "")
                   for f in out[:1])
    return {"say": say or "I'm fine, and I can reach your PC.", "findings": out}
