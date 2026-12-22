"""Winston's notebook: what he was asked, whether it worked, what he was told, and what a normal day looks like.

Nothing here trains a model. Winston looks things up in it: files chosen before come first, and what he was told
about a website task goes along the next time. It stays on this PC (notebook.db) and can be read and wiped in Settings.

Watching which programs are used is off until he turns it on. Only the program's name and the time are kept, plus
the name of a website that was set up for Winston. Window titles, documents and addresses are never written down.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import paths

KEEP_REQUESTS, KEEP_USAGE = 180, 90          # days
OFTEN = 3                                    # asked this many times in a month counts as a habit
QUIET_KINDS = {"file_index_status", "microsoft365_check_one"}
WORKED, MISSED = {"completed", "partial"}, {"failed", "rejected"}
STOP = set("a an and any are at can could do find for from get give i in is it look me my of on open or please show "
           "that the this to up us we what where which with you your".split())

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, kind TEXT NOT NULL, asked TEXT NOT NULL, status TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '', help TEXT NOT NULL DEFAULT '', verdict TEXT NOT NULL DEFAULT '', at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lessons (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, asked TEXT NOT NULL, note TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS picks (asked TEXT NOT NULL, root TEXT NOT NULL, path TEXT NOT NULL, at REAL NOT NULL,
    PRIMARY KEY (asked, root, path));
CREATE TABLE IF NOT EXISTS usage (day TEXT NOT NULL, hour INTEGER NOT NULL, program TEXT NOT NULL, seconds REAL NOT NULL,
    PRIMARY KEY (day, hour, program));
"""


@contextmanager
def _open():
    db = sqlite3.connect(str(paths.data_dir() / "notebook.db"), timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.executescript(SCHEMA)
        with db:
            yield db
    finally:
        db.close()


# ------------------------------------------------------------------ comparing requests
def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", str(text).casefold()) if w not in STOP}


def alike(a: str, b: str, least: float) -> bool:
    """The same request in other words. Numbers must match exactly: unit 3 is not unit 4, and 2021 is not 2022."""
    a, b = _words(a), _words(b)
    if not a or not b or {w for w in a if w[0].isdigit()} != {w for w in b if w[0].isdigit()}:
        return False
    return len(a & b) / len(a | b) >= least


# ------------------------------------------------------------------ what he asked for
def asked(job: dict) -> str:
    p = job.get("params") or {}
    for key in ("task", "query", "description", "symptom", "question", "title"):
        if isinstance(p.get(key), str) and p[key].strip():
            return " ".join(p[key].split())[:300]
    from .worker import TASK_TITLES
    return TASK_TITLES.get(job["kind"], job["kind"].replace("_", " "))


def record(job: dict):
    """Write down a finished job. Practice jobs are not his work, so they stay out."""
    if not job or job.get("source") == "demo" or job["kind"] in QUIET_KINDS:
        return
    why = "" if job["status"] in WORKED else str(job.get("message") or "")[:500]
    with _open() as db:
        db.execute("INSERT INTO requests(id,kind,asked,status,why,at) VALUES(?,?,?,?,?,?) "
                   "ON CONFLICT(id) DO UPDATE SET status=excluded.status, why=excluded.why, at=excluded.at",
                   (job["id"], job["kind"], asked(job), job["status"], why, time.time()))
        db.execute("DELETE FROM requests WHERE at<?", (time.time() - KEEP_REQUESTS * 86400,))


def record_find(query: str, found: int):
    """A search he typed in Winston's window."""
    with _open() as db:
        db.execute("INSERT INTO requests(id,kind,asked,status,why,at) VALUES(?,?,?,?,?,?)",
                   (f"find-{time.time_ns()}", "filepath_search", query[:300], "completed" if found else "failed",
                    "" if found else "I didn't find a file for that.", time.time()))


def note_help(job_id: str, text: str):
    with _open() as db:
        db.execute("UPDATE requests SET help=? WHERE id=?", (text[:800], job_id))


def notes() -> dict:
    """Verdict and advice for each request, for the list of Winston's work."""
    with _open() as db:
        return {r["id"]: {"verdict": r["verdict"], "help": r["help"]}
                for r in db.execute("SELECT id,verdict,help FROM requests WHERE verdict!='' OR help!=''")}


# ------------------------------------------------------------------ what he told Winston
def verdict(job_id: str, right: bool, text: str = "") -> dict:
    text = " ".join(str(text or "").split())[:500]
    with _open() as db:
        row = db.execute("SELECT * FROM requests WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise ValueError("I don't have that one in my notebook.")
        db.execute("UPDATE requests SET verdict=? WHERE id=?", ("right" if right else "wrong", job_id))
        if text and not right:
            db.execute("INSERT INTO lessons(kind,asked,note,at) VALUES(?,?,?,?)", (row["kind"], row["asked"], text, time.time()))
        return {"kind": row["kind"], "asked": row["asked"]}


def correct_latest(text: str, within: float = 3600) -> dict | None:
    """"No, I meant the other Azores", typed after something Winston just did."""
    with _open() as db:
        row = db.execute("SELECT id FROM requests WHERE at>? ORDER BY at DESC LIMIT 1", (time.time() - within,)).fetchone()
    return verdict(row["id"], False, text) if row else None


def told(kind: str, request: str, limit: int = 5) -> list[str]:
    """What he said about requests like this one, newest first."""
    with _open() as db:
        rows = db.execute("SELECT asked,note FROM lessons WHERE kind=? ORDER BY at DESC, id DESC LIMIT 200", (kind,)).fetchall()
    return [r["note"] for r in rows if alike(r["asked"], request, 0.4)][:limit]


def picked(query: str, root: str, path: str):
    if not _words(query):
        return
    with _open() as db:
        db.execute("INSERT INTO picks(asked,root,path,at) VALUES(?,?,?,?) ON CONFLICT(asked,root,path) DO UPDATE SET at=excluded.at",
                   (query[:300], root, path, time.time()))


def picked_after_search(root: str, path: str, within: float = 600):
    """A file opened by voice or WhatsApp shortly after a search is the one he meant by it."""
    with _open() as db:
        row = db.execute("SELECT asked FROM requests WHERE kind IN ('filepath_search','doc_search') AND at>? ORDER BY at DESC LIMIT 1",
                         (time.time() - within,)).fetchone()
    if row:
        picked(row["asked"], root, path)


def chosen_first(query: str, candidates: list) -> list:
    """Put the file he opened for this request before at the top. Only files that were found again."""
    with _open() as db:
        rows = db.execute("SELECT asked,root,path FROM picks ORDER BY at DESC LIMIT 500").fetchall()
    order = {}
    for r in rows:
        if alike(r["asked"], query, 0.6):
            order.setdefault((r["root"], r["path"]), len(order))
    if not order:
        return candidates
    known = [c for c in candidates if (c["root"], c["path"]) in order]
    known.sort(key=lambda c: order[(c["root"], c["path"])])
    return [{**c, "chosen_before": True} for c in known] + [c for c in candidates if (c["root"], c["path"]) not in order]


# ------------------------------------------------------------------ his day
PROGRAMS = {"outlook": "Outlook", "olk": "Outlook", "excel": "Excel", "winword": "Word", "powerpnt": "PowerPoint", "onenote": "OneNote",
            "ms-teams": "Teams", "teams": "Teams", "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "explorer": "File Explorer",
            "acrobat": "Adobe Acrobat", "acrord32": "Adobe Acrobat", "whatsapp": "WhatsApp", "whatsapp.root": "WhatsApp", "notepad": "Notepad"}
BROWSERS = {"chrome", "msedge", "firefox"}
SYSTEM = {"lockapp", "logonui", "searchhost", "startmenuexperiencehost", "shellexperiencehost", "applicationframehost",
          "textinputhost", "python", "pythonw", "winston"}


def program_name(exe: str, title: str, sites) -> str:
    """The name that is kept. The title is only checked for the name of a website that was set up, then dropped."""
    exe = re.sub(r"\.exe$", "", str(exe).casefold())
    if not exe or exe in SYSTEM or title == "Winston":
        return ""
    if exe in BROWSERS:
        for label in sites:
            if label and label.casefold() in title.casefold():
                return label
    return PROGRAMS.get(exe) or exe[:1].upper() + exe[1:40]


def add_usage(program: str, seconds: float, at: datetime | None = None):
    at = at or datetime.now()
    with _open() as db:
        db.execute("INSERT INTO usage(day,hour,program,seconds) VALUES(?,?,?,?) "
                   "ON CONFLICT(day,hour,program) DO UPDATE SET seconds=seconds+excluded.seconds",
                   (at.date().isoformat(), at.hour, program, seconds))
        db.execute("DELETE FROM usage WHERE day<?", ((at.date() - timedelta(days=KEEP_USAGE)).isoformat(),))


def _front():
    """(program file, window title, seconds since he last touched the mouse or keyboard)"""
    import win32api
    import win32gui
    import win32process
    idle = ((win32api.GetTickCount() - win32api.GetLastInputInfo()) & 0xFFFFFFFF) / 1000
    window = win32gui.GetForegroundWindow()
    if not window:
        return "", "", idle
    handle = None
    try:
        handle = win32api.OpenProcess(0x1000, False, win32process.GetWindowThreadProcessId(window)[1])   # limited information
        exe = _image(handle)
    except Exception:            # a program running as administrator does not say
        exe = ""
    finally:
        if handle:
            handle.Close()
    return exe.replace("/", "\\").rsplit("\\", 1)[-1], win32gui.GetWindowText(window), idle


def _image(handle) -> str:
    import ctypes
    size, name = ctypes.c_ulong(1024), ctypes.create_unicode_buffer(1024)
    done = ctypes.windll.kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(int(handle)), 0, name, ctypes.byref(size))
    return name.value if done else ""


class DayWatcher:
    """Notes which program is in front, every few seconds, only while he has allowed it and is at the PC."""
    EVERY, SAVE, AWAY = 5.0, 60.0, 180.0

    def __init__(self, cfg, front=_front):
        self.cfg, self.front = cfg, front
        self._stop, self._held, self._saved = threading.Event(), {}, time.time()
        self._thread = threading.Thread(target=self._run, name="winston-notebook", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def look(self):
        if not self.cfg.get("learn_day_enabled", False) or self.cfg.get("paused", False):
            self._held.clear()                 # nothing seen before he switched it off is written afterwards
            return
        exe, title, idle = self.front()
        if idle < self.AWAY:
            from .browser import SITES
            sites = [row.get("label", "") for row in {**SITES, **(self.cfg.get("browser_sites") or {})}.values()]
            if name := program_name(exe, title, sites):
                self._held[name] = self._held.get(name, 0) + self.EVERY
        if time.time() - self._saved >= self.SAVE:
            self.save()

    def save(self):
        held, self._held, self._saved = self._held, {}, time.time()
        for name, seconds in held.items():
            add_usage(name, seconds)

    def _run(self):
        while not self._stop.wait(self.EVERY):
            try:
                self.look()
            except Exception:                  # the desktop is locked or changing; try again next time
                continue


def _length(minutes: float) -> str:
    if minutes < 55:
        return f"{max(5, round(minutes / 5) * 5)} minutes"
    half = round(minutes / 30) / 2
    return "an hour" if half == 1 else f"{half:g} hours"


def usual_day(today=None, days: int = 14) -> list[dict]:
    """The programs of an ordinary day: used on at least three of the last fourteen days, for five minutes or more."""
    since = ((today or datetime.now().date()) - timedelta(days=days)).isoformat()
    with _open() as db:
        rows = db.execute("SELECT day,hour,program,seconds FROM usage WHERE day>=?", (since,)).fetchall()
    programs = {}
    for r in rows:
        p = programs.setdefault(r["program"], {"days": {}, "hours": {}})
        p["days"][r["day"]] = p["days"].get(r["day"], 0) + r["seconds"]
        p["hours"][r["hour"]] = p["hours"].get(r["hour"], 0) + r["seconds"]
    out = []
    for name, p in programs.items():
        minutes = sum(p["days"].values()) / len(p["days"]) / 60
        if len(p["days"]) < OFTEN or minutes < 5:
            continue
        # The two hours next to each other in which it is used most.
        start = max(range(23), key=lambda n: (p["hours"].get(n, 0) + p["hours"].get(n + 1, 0), p["hours"].get(n, 0)))
        out.append({"name": name, "minutes": round(minutes), "days": len(p["days"]),
                    "text": f"About {_length(minutes)} on the days you use it, mostly between {start:02d}:00 and {start + 2:02d}:00."})
    return sorted(out, key=lambda p: -p["minutes"] * p["days"])[:12]


def often(days: int = 30) -> list[dict]:
    with _open() as db:
        rows = db.execute("SELECT kind,asked FROM requests WHERE at>? ORDER BY at DESC", (time.time() - days * 86400,)).fetchall()
    groups = []
    for r in rows:
        group = next((g for g in groups if g["kind"] == r["kind"] and alike(g["asked"], r["asked"], 0.6)), None)
        if group:
            group["times"] += 1
        else:
            groups.append({"kind": r["kind"], "asked": r["asked"], "times": 1})
    return sorted((g for g in groups if g["times"] >= OFTEN), key=lambda g: -g["times"])[:12]


# ------------------------------------------------------------------ the notebook in Settings
def view(app) -> dict:
    from .jobs import web
    with _open() as db:
        lessons = [dict(r) for r in db.execute("SELECT id,asked,note,at FROM lessons ORDER BY at DESC, id DESC LIMIT 100")]
        week = [dict(r) for r in db.execute("SELECT * FROM requests WHERE at>? ORDER BY at DESC", (time.time() - 7 * 86400,))]
        seen = db.execute("SELECT COUNT(DISTINCT day) FROM usage").fetchone()[0]
        files = db.execute("SELECT COUNT(*) FROM picks").fetchone()[0]
    wrong = [r for r in week if r["verdict"] == "wrong" or (r["status"] in MISSED and r["verdict"] != "right")]
    return {"learning": bool(app.cfg.get("learn_day_enabled", False)), "days_seen": seen, "programs": usual_day(), "often": often(),
            "lessons": lessons, "files": files,
            "week": {"asked": len(week), "worked": sum(r["status"] in WORKED and r["verdict"] != "wrong" for r in week), "missed": len(wrong)},
            "misses": [{"asked": r["asked"], "why": r["why"] or "He said this wasn't right.", "help": r["help"], "at": r["at"]} for r in wrong[:20]],
            "suggestions": [{"name": r["name"], "site": r["site"], "steps": [web.in_words(s) for s in r["steps"]]} for r in web.routes(suggested=True)]}


def action(app, name: str, body: dict):
    from .browser import BrowserProblem
    from .jobs import web
    try:
        if name == "notebook":
            return view(app)
        if name == "notebook-learn":
            on = body.get("enabled") is True
            app.cfg.set("learn_day_enabled", on)
            app.worker.event("Learning which programs are used each day: " + ("on" if on else "off"))
            return {"ok": True}
        if name == "notebook-verdict":
            about = verdict(str(body.get("job_id", "")), body.get("right") is True, body.get("text", ""))
            return {"ok": True, **about}
        if name == "notebook-correct":
            about = correct_latest(str(body.get("text", "")))
            return {"handled": bool(about), **(about or {})}
        if name == "notebook-forget":
            with _open() as db:
                db.execute("PRAGMA secure_delete=ON")
                if body.get("all") is True:
                    for table in ("requests", "lessons", "picks", "usage"):
                        db.execute(f"DELETE FROM {table}")
                else:
                    db.execute("DELETE FROM lessons WHERE id=?", (int(body.get("id")),))
            app.worker.event("The notebook was wiped" if body.get("all") is True else "A note was removed from the notebook")
            return {"ok": True}
        if name in ("notebook-route-keep", "notebook-route-drop"):
            web.settle_suggestion(str(body.get("name", "")), keep=name.endswith("keep"))
            return {"ok": True}
    except (BrowserProblem, ValueError, TypeError) as exc:
        return {"error": str(exc)}
    return {"error": "unknown action"}
