"""His day: his tasks, what needs his answer, his appointments, and what Winston has done.

The Today screen (desk/index.html) draws whatever `view` returns. Everything in it is real and is kept on this PC.
Order and reasons come from the shared rules in core/winston_core/priorities.py.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import fileindex, navindex, notebook, paths, preferences, winutil

try:
    from winston_core.casememory import LOCAL_TZ
    from winston_core.priorities import rank
    from winston_core.tasks import TaskError, Tasks
except ModuleNotFoundError:        # running from the source tree; build.ps1 packs winston_core into the app
    sys.path.append(str(Path(__file__).resolve().parents[2] / "core"))
    from winston_core.casememory import LOCAL_TZ
    from winston_core.priorities import rank
    from winston_core.tasks import TaskError, Tasks

MAX_TEXT = 200


def _now() -> datetime:
    return datetime.now(LOCAL_TZ)


def _tasks():
    return closing(Tasks(paths.data_dir() / "tasks.db"))


# ------------------------------------------------------------------ understanding "remind me to phone Sam on Friday"
START = re.compile(r"^\s*(?:please\s+)?(?:(?:can|could) you\s+)?(?:remind me(?: to| about)?|add(?: a)?(?: new)? task(?: to)?|"
                   r"add|to-?\s?do|don.?t let me forget(?: to| about)?|put on my list|i (?:need|have) to)\b\s*[:,-]?\s*", re.I)
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
WHEN = re.compile(rf"[\s,]+(?:(?:by|on|due|for)\s+)?(?:(today|tonight|tomorrow)|(?:next\s+|this\s+)?({'|'.join(DAYS)})|"
                  rf"(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({'|'.join(m[:3] + '(?:' + m[3:] + ')?' for m in MONTHS)}))\s*[.!]?\s*$", re.I)


def understand(text: str, today: date) -> tuple[str, str | None]:
    """The task, and its date if he ended with one. Only plain dates are read; anything else stays in the text."""
    text = " ".join(text.split())
    found = WHEN.search(text)
    due = None
    if found and text[:found.start()].strip():
        near, weekday, number, month = found.groups()
        if near:
            due = today + timedelta(days=near.lower() == "tomorrow")
        elif weekday:
            due = today + timedelta(days=(DAYS.index(weekday.lower()) - today.weekday() - 1) % 7 + 1)
        else:
            index = next(i for i, m in enumerate(MONTHS, 1) if m.startswith(month.lower()[:3]))
            try:
                due = date(today.year, index, int(number))
                due = due if due >= today else date(today.year + 1, index, int(number))
            except ValueError:
                due = None
        if due:
            text = text[:found.start()].rstrip(" ,.")
    return text[:1].upper() + text[1:], due.isoformat() if due else None


# ------------------------------------------------------------------ what Winston asks, in plain words
QUICK = {"screen_open_file", "screen_point", "screen_observe", "screen_watch", "screen_describe_latest", "file_ocr"}   # the Pi gives these a minute
SEND_WAITS = 12 * 3600      # an email he asked for from his phone is still there to check when he's back. Same as pi/winston_jobs.py
LABELS = {
    "site": "Website", "task": "Task", "mailbox": "From", "to": "To", "cc": "Copy to", "bcc": "Hidden copy to", "subject": "Subject",
    "body": "Message", "attachments": "Attached", "ref": "File", "name": "New name", "changes": "Changes", "screen": "Screen",
    "display": "Screen", "question": "Question", "duration": "Seconds", "interval": "Seconds between looks", "foreground": "Only the window in front",
    "symptom": "Problem", "goal": "You were trying to", "app": "App", "service": "Service", "bandwidth_url": "Speed test address",
    "route": "Saved way of doing it", "from_job": "Prepared in", "folder": "Folder",
}
ASKS = {
    "browser_task": ("{task}", "I'll do this on {site} in my own window. I stop before anything is paid, approved, sent or deleted."),
    "outlook_confirmed_send": ("Send this email?", "It goes to these people exactly as it’s shown here."),
    "screen_open_file": ("Open {file}?", "It opens on your screen."),
    "file_edit_copy": ("Make a changed copy of {file}?", "Your original stays as it is."),
    "file_ocr": ("Read the scan {file}?", "I read it here on this PC."),
    "screen_observe": ("Look at your screen once?", "I take one picture of the screen to answer the question."),
    "screen_watch": ("Watch your screen for a short while?", "I stop by myself when the time is up."),
    "screen_point": ("Show you where to click?", "I look at the window in front once, then dim the screen and put a box around the right spot. I don't click anything."),
    "screen_describe_latest": ("Look at the part of the screen you chose?", "I only look at the part you selected."),
    "troubleshoot": ("Look into this problem?", "I only check things. I don't change anything."),
}


def _plain(value) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return "\n".join(_plain(v) for v in value)
    if isinstance(value, dict):
        if "find" in value and "replace" in value:
            return f"“{value['find']}” becomes “{value['replace']}”"
        if set(value) >= {"name", "value"}:
            return f"{value['name']}: {value['value']}"
        return ", ".join(f"{k.replace('_', ' ')}: {_plain(v)}" for k, v in value.items())
    text = str(value)
    return text.split("#sha256=")[0]


def _file(ref) -> str:
    return re.split(r"[/\\:]", _plain(ref))[-1] or "this file"


def approval_view(row: dict, now: float, sends: bool = False) -> dict:
    """One request. Every detail he is agreeing to is listed, including any this file has no words for."""
    tool, inputs = row["tool"], (row.get("action") or {}).get("inputs") or {}
    title, about = ASKS.get(tool, (tool.replace("_", " ").capitalize() + "?", ""))
    words = {"task": _plain(inputs.get("task", "")), "site": _plain(inputs.get("site", "the website")), "file": _file(inputs.get("ref", ""))}
    if sends and tool in ("screen_observe", "screen_watch", "screen_describe_latest", "screen_point"):
        about += " The picture is sent to Claude to work out the answer."
    rows = []
    for key, value in inputs.items():
        if value in (None, "", []) or (tool == "browser_task" and key in ("task", "site")) or (tool == "outlook_confirmed_send" and key == "from_job"):
            continue
        if key == "details" and isinstance(value, list) and all(isinstance(v, dict) and {"name", "value"} <= set(v) for v in value):
            rows += [[str(v["name"]).replace("_", " ").capitalize(), _plain(v["value"])] for v in value]
        else:
            rows.append([LABELS.get(key, key.replace("_", " ").capitalize()), _plain(value)])
    status = row["status"]
    if status == "pending" and now - row["created"] > (60 if tool in QUICK else SEND_WAITS if tool == "outlook_confirmed_send" else 600):
        status = "expired"
    return {"id": row["id"], "title": title.format(**words), "about": about.format(**words), "rows": rows, "state": status,
            "yes": "Send it" if tool == "outlook_confirmed_send" else "", "no": "Don't send it" if tool == "outlook_confirmed_send" else "",
            "at": row["created"], "exact": json.dumps(row.get("action"), indent=2, ensure_ascii=False), "request": row.get("request_id", "")}


STATES = {"completed": ("ok", "Finished"), "partial": ("attention", "Partly done"), "failed": ("attention", "Didn't work"),
          "rejected": ("attention", "Not allowed"), "cancelled": ("", "Stopped"), "waiting_folder": ("attention", "Can't find the folder"),
          "needs_input": ("attention", "Waiting for you")}


def doing(job: dict) -> str:
    """What a task is about while it runs, in the words he'd use."""
    from .worker import TASK_TITLES
    kind, p = job["kind"], job.get("params") or {}
    for key, words in (("description", "Looking for “{}”"), ("query", "Looking for “{}”")):
        if kind in ("doc_search", "filepath_search") and p.get(key):
            return words.format(str(p[key]).strip()[:80])
    if kind == "browser_task" and p.get("task"):
        return str(p["task"]).strip()
    if kind == "outlook_confirmed_send" and p.get("subject"):
        return f"Sending “{str(p['subject']).strip()[:80]}”"
    if kind in ("screen_open_file", "file_edit_copy", "file_ocr", "doc_retrieve") and p.get("ref"):
        return {"screen_open_file": "Opening {}", "file_edit_copy": "Changing a copy of {}", "file_ocr": "Reading {}",
                "doc_retrieve": "Checking {}"}[kind].format(_file(p["ref"]))
    return TASK_TITLES.get(kind, "Working on a task")


def job_view(job: dict) -> dict:
    from .worker import TASK_TITLES
    kind, p, r = job["kind"], job.get("params") or {}, job.get("result") or {}
    title = {
        "doc_search": lambda: f"Looked for “{p['description']}”", "filepath_search": lambda: f"Looked for “{p['query']}”",
        "browser_task": lambda: p["task"], "outlook_confirmed_send": lambda: f"Email: {p['subject']}",
        "screen_point": lambda: f"Showed you: {p['question']}", "troubleshoot": lambda: p["symptom"], "screen_summary_note": lambda: f"Note: {p['title']}",
        "azores_financials_draft": lambda: f"Email draft for unit {p['unit']}, {p['building']}",
        "email_write": lambda: f"Email draft: {r['subject']}" if r.get("subject") else f"Email to {p['to']}",
    }.get(kind, lambda: TASK_TITLES.get(kind, kind.replace("_", " ").capitalize()))
    try:
        title = title()
    except KeyError:
        title = TASK_TITLES.get(kind, kind.replace("_", " ").capitalize())
    found = (r.get("summary") or {}).get("candidates") if isinstance(r.get("summary"), dict) else None
    if kind == "azores_financials_draft" and r:
        about = f"Ready to check. It's addressed to {(r.get('owner') or {}).get('name') or r.get('recipient', '')}."
    elif kind in ("screen_observe", "screen_watch", "screen_describe_latest") and isinstance(r.get("summary"), dict):
        seen = r["summary"]
        about = (seen.get("vision") or {}).get("answer") or seen.get("vision_error") or "I've read the words on it."
    elif kind in ("file_ocr", "doc_retrieve", "screen_open_file") and isinstance(r.get("summary"), dict) and r["summary"].get("path"):
        name = _file(r["summary"]["path"])
        about = {"file_ocr": f"I've read {name}.", "screen_open_file": f"{name} is open on your screen.",
                 "doc_retrieve": f"{name} is there and hasn't changed." if r["summary"].get("retrieval_status") == "ok"
                 else r["summary"].get("message") or f"{name} isn't the same as before."}[kind]
    elif kind == "microsoft365_check_one" and r:
        about = "I can see your inbox."
    elif kind == "outlook_confirmed_send" and r:
        about = ("I can't tell whether it was sent. Please check Outlook before sending it again."
                 if (r.get("summary") or {}).get("state") == "unknown" else "It's been sent.")
    elif isinstance(found, list) and kind in ("doc_search", "filepath_search"):
        about = f"Found {len(found)} possible {'file' if len(found) == 1 else 'files'}." if found else "I didn't find a match."
    else:
        about = r.get("headline") or job.get("message") or ""
    state, word = STATES.get(job["status"], ("waiting", "Waiting"))
    return {"id": job["id"], "title": title, "about": about, "state": state, "word": word, "at": job["updated"], "draft": bool(r.get("draft_file"))}


# ------------------------------------------------------------------ appointments
class Appointments:
    """Today's and tomorrow's appointments from the connected Outlook calendar. Read in the background, never while he waits."""
    EVERY, RETRY = 300, 60

    def __init__(self, outlook):
        self.outlook, self.lock = outlook, threading.Lock()
        self.events, self.state, self.next, self.busy, self.day = [], "off", 0.0, False, None

    def view(self) -> dict:
        try:
            mailbox = self.outlook.calendar_account()
        except AttributeError:
            mailbox = None
        with self.lock:
            if not mailbox:
                self.events, self.state, self.next = [], "off", 0.0
            else:
                today = _now().date()
                if self.day != today:          # yesterday's list must never show as today's
                    self.events, self.next, self.day = [], 0.0, today
                if self.state == "off":
                    self.state = "loading"
                if not self.busy and time.time() >= self.next:
                    self.busy = True
                    threading.Thread(target=self._read, args=(mailbox, today), name="winston-calendar", daemon=True).start()
            return {"state": self.state, "events": list(self.events)}

    def _read(self, mailbox, today):
        start = datetime.combine(today, datetime.min.time(), LOCAL_TZ)
        try:
            events, state = [event_view(e, today) for e in self.outlook.appointments(mailbox, start, start + timedelta(days=2))], "ready"
        except Exception:
            events, state = None, "problem"
        with self.lock:
            if self.day == today:
                self.events = self.events if events is None else [e for e in events if e]
                self.state = state
                self.next = time.time() + (self.EVERY if state == "ready" else self.RETRY)
            self.busy = False


def event_view(event: dict, today: date) -> dict | None:
    if event.get("isCancelled"):
        return None
    whole, stamp = bool(event.get("isAllDay")), event["start"]["dateTime"][:19]
    at = datetime.fromisoformat(stamp)
    if not whole:                              # Microsoft sends UTC unless asked otherwise
        at = at.replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ)
    days = max((at.date() - today).days, 0)    # one that began earlier is still on today
    if days > 1:
        return None
    return {"day": days, "at": "" if whole or at.date() < today else at.strftime("%H:%M"), "text": event.get("subject") or "Appointment",
            "where": (event.get("location") or {}).get("displayName") or ""}


# ------------------------------------------------------------------ the whole day
LINK = {
    "connected": (True, ""), "starting": (True, ""), "connecting": (True, ""),
    "reconnecting": (False, "I can't reach my desk unit just now. I keep trying. Your list still works."),
    "auth_failed": (False, "My desk unit won't let this PC in. Nate can fix that in Settings."),
    "identity_changed": (False, "My desk unit doesn't look the same as before, so I've stopped to be safe. Please tell Nate."),
    "not_setup": (False, "My desk unit isn't connected yet. Your list still works."),
}


def view(app) -> dict:
    app.day_seen = time.time()
    cfg, worker, now = app.cfg.snapshot(), app.worker, _now()
    today, midnight = now.date(), datetime.combine(now.date(), datetime.min.time(), LOCAL_TZ)
    later = {k: v for k, v in (cfg.get("day_later") or {}).items() if v > today.isoformat()}
    with _tasks() as tasks:
        ranked = rank(tasks.current(), today)
        done = [r["text"] for r in tasks.db.execute(
            "SELECT text FROM tasks WHERE status='done' AND status_at>=? ORDER BY status_at",
            (midnight.astimezone(timezone.utc).isoformat(timespec="seconds"),))]
    status, demo = worker.status(), cfg["mode"] == "demo"
    approvals = [approval_view(a, time.time(), bool(cfg.get("screen_ai_enabled"))) for a in worker.store.approval_requests(30)]
    jobs = [job_view(j) for j in worker.store.list(40, source=cfg["mode"])
            if j["kind"] not in ("file_index_status", "microsoft365_check_one") and j["id"] != (status.get("current") or {}).get("id")]
    said = notebook.notes()
    for job in jobs:
        note = said.get(job["id"], {})
        job.update(verdict=note.get("verdict", ""), help=note.get("help", ""), ask=job["word"] in ("Finished", "Partly done") and not demo)
    current = status.get("current")
    if current:
        from .worker import TASK_TITLES
        running = worker.store.get(current["id"])
        current = {"title": doing(running) if running else TASK_TITLES.get(current["kind"], "Working"), "step": current.get("step") or ""}
    from .server import _troubleshooting_view
    ok, says = (True, "") if demo else LINK.get(status["code"], (True, ""))
    if status.get("paused"):
        ok, says = False, "I'm paused, so I won't start anything new."
    settings = cfg.get("welcome_settings") or {}
    return {
        "now": now.strftime("%H:%M"), "name": str(settings.get("name") or "").strip(), "practice": demo,
        "morning": preferences.get(app.cfg, "morning"), "evening": preferences.get(app.cfg, "evening"), "text_size": preferences.get(app.cfg, "page_text"),
        "brief": {"date": today.isoformat(), "first": [t | {"kind": "task"} for t in ranked if t["status"] != "to_confirm"], "more": [],
                  "to_confirm": [t for t in ranked if t["status"] == "to_confirm"], "sources_behind": [], "sources_missing": []},
        "later": list(later), "done": done, "calendar": app.appointments.view(),
        "approvals": [a for a in approvals if a["state"] in ("pending", "confirming")],
        "unsure": [a for a in approvals if a["state"] in ("unresolved", "unresolved_decline")],
        "missed": [a for a in approvals if a["state"] == "expired" and a["at"] >= midnight.timestamp()],
        "questions": [q for q in _troubleshooting_view(worker.store) if q["waiting"]],
        "working": current, "jobs": jobs, "midnight": midnight.timestamp(),
        "link": {"ok": ok, "says": says, "paused": bool(status.get("paused")), "code": status["code"]},
        "folders": bool(cfg["roots"] or fileindex.roots()),
    }


# ------------------------------------------------------------------ finding and opening his files
OPENS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".ppt", ".pptx", ".txt", ".rtf", ".odt", ".ods", ".msg", ".eml",
         ".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".bmp", ".webp"}


class _Quiet:
    def step(self, text):
        pass


def find_files(query) -> dict:
    from .jobs import files
    if not isinstance(query, str) or not query.strip() or len(query) > 200:
        return {"error": "Type a few words from the file's name or what's in it."}
    result = files.run_search("today", {"query": query.strip(), "limit": 20}, _Quiet())["report"]
    seen, out = set(), []
    for item in result["candidates"]:
        key = (item["root"], item["path"])
        if key in seen:
            continue
        seen.add(key)
        parts = re.split(r"[/\\]", item["path"])
        out.append({"root": item["root"], "path": item["path"], "company": item.get("source") == "company_navigation",
                    "name": parts[-1], "where": " › ".join(parts[:-1][-3:]) or item.get("root_label") or item["root"], "chosen": bool(item.get("chosen_before")),
                    "opens": Path(parts[-1]).suffix.casefold() in OPENS})
    return {"files": out}


def file_path(body: dict) -> Path:
    """Only a file inside a folder Winston may already search."""
    root, rel = str(body.get("root", "")), str(body.get("path", ""))
    if body.get("company"):
        target = navindex.resolve_path(root, rel)
    else:
        base = fileindex.roots().get(root)
        if not base:
            raise ValueError("I'm not allowed to search that folder any more.")
        base = Path(base).resolve()
        target = (base / rel).resolve()
        if base not in target.parents:
            raise ValueError("That file is outside the folders I may search.")
    if not target.is_file():
        raise ValueError("That file has been moved or deleted since I last looked.")
    return target


# ------------------------------------------------------------------ actions from the page
def action(app, name: str, body: dict):
    today = _now().date()
    try:
        if name == "day":
            return view(app)
        if name == "day-find":
            found = find_files(body.get("query"))
            if "files" in found and app.cfg.get("mode") != "demo":
                notebook.record_find(body["query"].strip(), len(found["files"]))
            return found
        if name == "day-open":
            target = file_path(body)
            if body.get("folder") or target.suffix.casefold() not in OPENS:
                winutil.reveal_in_explorer(target)
            else:
                os.startfile(str(target))
                for query in [body.get("query"), body.get("instead_of")]:      # next time, this one comes first
                    if isinstance(query, str) and query.strip():
                        notebook.picked(query.strip(), str(body.get("root", "")), str(body.get("path", "")))
            return {"ok": True}
        if name in ("day-add", "day-say"):
            text = body.get("text")
            if not isinstance(text, str) or not text.strip():
                return {"error": "Type what you want to remember."}
            if len(text) > MAX_TEXT:
                return {"error": f"That's a bit long. Keep it under {MAX_TEXT} letters."}
            start = START.match(text)
            if name == "day-say" and not start:
                return {"handled": False}
            text, due = understand(text[start.end():] if start else text, today)
            if not text:
                return {"error": "What should I put on your list?"}
            due = body.get("due") or due
            with _tasks() as tasks:
                task = tasks.add("task-" + uuid.uuid4().hex[:12], text, source="typed", due_at=due)
            app.worker.event("A task was added to the list")
            return {"handled": True, "task": task}
        task_id = str(body.get("id", ""))
        with _tasks() as tasks:
            task = tasks.get(task_id)
            if name in ("day-later", "day-now"):
                later = {k: v for k, v in (app.cfg.get("day_later") or {}).items() if v > today.isoformat() and k != task_id}
                if name == "day-later":
                    later[task_id] = (today + timedelta(days=1)).isoformat()
                app.cfg.set("day_later", later)
                return {"ok": True}
            if name == "day-due":
                return {"task": tasks.set_due(task_id, body.get("due") or None)}
            status = {"day-done": "done", "day-undo": "open", "day-remove": "cancelled", "day-wait": "waiting"}[name]
            who = " ".join(str(body.get("who") or "").split())[:60] or None
            # The store keeps the newest decision, to the second, so an Undo in the same second is dated just after it.
            at = max(_now(), datetime.fromisoformat(task["status_at"]) + timedelta(seconds=1))
            return {"task": tasks.set_status(task_id, status, at.isoformat(timespec="seconds"), "on the Today screen", waiting_on=who)}
    except (TaskError, ValueError, OSError, navindex.NavIndexError) as exc:
        return {"error": str(exc)}
    except KeyError:
        return {"error": "unknown action"}
