"""A small record on this PC that Nate can collect, so a fault is fixed from what happened and not from a guess.

It lives in the Report folder beside Winston's other data: one plain file a day, and summary.json. Nothing is sent anywhere.
Nate copies the folder across the line he already uses for updates (`Get Winston's report.cmd` on his laptop).

Each line is a time, a kind and a plain reason: a sign-in that failed, the desk unit not answering, a tap that was refused and why,
a job that failed. Never in it: what an email, an invitation, a message or a document says, subjects, addresses, what was said aloud,
passwords, keys, the signature. Anything between quotation marks, any address, long number, path or key is taken out before a line
is written, whatever wrote it. His choices from Welcome and his own notes go in only when he has ticked "Share my setup choices
with Nate" in Settings; without the tick the summary says only whether Welcome is finished.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time

from . import APP_VERSION, paths

KEEP_DAYS, MOST_A_DAY, LINE = 14, 400_000, 220
WORKER = None                      # set when the worker starts; the summary reads its state
_lock = threading.Lock()
SCRUB = (
    (re.compile(r"[“\"][^”\"\n]{0,600}[”\"]"), "[words]"),
    (re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"), "[address]"),
    (re.compile(r"(?i)\b(?:sk|xi|pk)[-_][A-Za-z0-9_-]{12,}|\b(?:HX|AC|SK|SM)[0-9a-f]{32}\b|\b[A-Za-z0-9+/_-]{40,}\b"), "[key]"),
    (re.compile(r"[A-Za-z]:\\[^\s,;]+|\\\\[^\s,;]+|(?:/[\w.-]+){3,}"), "[path]"),
    (re.compile(r"(?<![\w-])\+?\d(?:[ ()-]*\d){6,}(?![\w-])"), "[number]"),
)


def plain(text) -> str:
    """One line with nothing of his in it."""
    text = " ".join(str(text or "").split())
    for pattern, word in SCRUB:
        text = pattern.sub(word, text)
    return text[:LINE]


def folder():
    return paths.sub("Report")


def add(kind, reason=""):
    """One line in today's file. Never raises: a record that can't be written must not stop Winston."""
    try:
        now = dt.datetime.now()
        with _lock:
            here = folder()
            today = here / f"{now:%Y-%m-%d}.txt"
            if not today.exists():
                for old in here.glob("????-??-??.txt"):
                    if old.stem < f"{now - dt.timedelta(days=KEEP_DAYS):%Y-%m-%d}":
                        old.unlink(missing_ok=True)
            if not today.exists() or today.stat().st_size < MOST_A_DAY:
                with open(today, "a", encoding="utf-8") as out:
                    out.write(f"{now:%H:%M:%S} {plain(kind)[:40]}: {plain(reason)}\n")
        write_summary()
    except Exception:                  # noqa: BLE001 - see the docstring
        pass


def summary() -> dict:
    worker = WORKER
    cfg = getattr(worker, "cfg", None)
    out = {"written": time.strftime("%Y-%m-%d %H:%M:%S"), "version": APP_VERSION, "keeps_days": KEEP_DAYS}
    if cfg is None:
        return out
    state = dict(getattr(worker, "state", {}) or {})
    out["desk_unit"] = {"link": str(state.get("code") or "unknown"), "resting": bool(getattr(worker, "resting", False))}
    out["welcome_finished"] = bool(cfg.get("welcome_complete", False))
    out["switches"] = {key: bool(cfg.get(key, False)) for key in ("screen_analysis_enabled", "camera_checks_enabled", "listening_available")}
    if cfg.get("share_setup", False):           # only with his tick: his own choices and words
        chosen = dict(cfg.get("welcome_settings") or {})
        out["his_choices"] = {key: value for key, value in chosen.items() if isinstance(value, (str, int, float, bool))}
        out["taps"] = cfg.get("touch_shortcuts")
        out["idle_minutes"] = cfg.get("idle_minutes")
    return out


def write_summary():
    try:
        part = folder() / "summary.json.part"
        part.write_text(json.dumps(summary(), indent=2, ensure_ascii=False), encoding="utf-8")
        part.replace(folder() / "summary.json")
    except Exception:                  # noqa: BLE001
        pass
