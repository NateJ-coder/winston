"""Which of his Outlook calendars are read, and putting them together: his own, and the ones other people share with him.

He decides. His own calendar is read once he ticked "See your appointments". Other people's need a tick of their own, "Shared
calendars", which asks Microsoft for reading only; each calendar then has a switch in Settings. Nothing is ever written in one.

The names of calendars and people come from Outlook. They are only ever said or shown, never acted on.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from types import SimpleNamespace

from .mailtext import clean

MOST = 12                         # calendars read for one question
OWN_WORDS = {"main", "own", "outlook", "microsoft", "work", "default", "personal"}
FILLER = {"my", "the", "a", "calendar", "calendars", "calender", "shared", "calender's", "in", "on", "s", "please", "and"}


def listed(connector) -> list[dict]:
    """Every calendar he could be told about, his own first. `on` says whether it is read, `shared` whose it isn't.
    The list itself is only fetched when there can be more than his own to read. When that fails, one row marked `unlisted` says so."""
    rows = []
    for mailbox in connector.calendar_accounts():
        rows += _of(connector, mailbox, full=False)
    return rows


def everything(connector) -> list[dict]:
    """The same with every calendar in his Outlook, for Settings and for one he asks for by name."""
    rows = []
    for mailbox in connector.calendar_accounts():
        rows += _of(connector, mailbox, full=True)
    return rows


def _of(connector, mailbox, full):
    from .outlook import FRIENDLY, ConnectionProblem
    chosen, may = connector.calendar_choice(mailbox), connector.may_read_shared(mailbox)
    own = {"key": "main", "mailbox": mailbox, "name": FRIENDLY.get(mailbox, mailbox), "owner": "", "address": mailbox, "id": "", "main": True,
           "shared": False, "added": False, "on": chosen["on"].get("main", True)}
    rows = [own]
    if full or may or any(chosen["on"].values()):
        try:
            found = connector.list_calendars(mailbox)
        except ConnectionProblem as problem:
            found = []
            rows.append(own | {"key": "", "name": "", "address": "", "main": False, "on": True, "unlisted": problem})
        first = next((row for row in found if row.get("isDefaultCalendar")), {})
        mine = {mailbox.casefold(), _owner(first)[1]}
        for row in found:
            if row is first or not row.get("id"):
                continue
            name, address = _owner(row)
            shared = bool(address) and address not in mine
            rows.append({"key": str(row["id"]), "mailbox": mailbox, "name": clean(row.get("name"), 60), "owner": name, "address": address, "id": str(row["id"]),
                         "main": False, "shared": shared, "added": False,
                         # He ticked "Shared calendars" to have them read, so those start on. Birthdays and holidays start off.
                         "on": (may or not shared) and chosen["on"].get(str(row["id"]), shared)})
    for extra in chosen["added"]:
        rows.append({"key": "owner:" + extra["address"], "mailbox": mailbox, "name": "", "owner": clean(extra.get("name"), 60) or extra["address"],
                     "address": extra["address"], "id": "", "main": False, "shared": True, "added": True,
                     "on": may and chosen["on"].get("owner:" + extra["address"], True)})
    return rows


def _owner(row):
    owner = row.get("owner") or {}
    return clean(owner.get("name"), 60), str(owner.get("address") or "").strip().casefold()


def called(row) -> str:
    """How he hears it: "your Section Alts calendar", "Zerilda Hattingh’s calendar", "the Maintenance calendar"."""
    if row.get("unlisted"):
        return "your other calendars"
    if row["main"]:
        return f"your {row['name']} calendar"
    name = row["name"]
    if row["shared"] and (not name or name.casefold() in ("calendar", "kalender")):
        return f"{row['owner'] or row['address']}’s calendar"
    return f"the {name}" if re.search(r"\b(?:calendar|kalender)\b", name, re.I) else f"the {name} calendar"


def _words(text):
    return [w for w in re.findall(r"[^\W_]+", re.sub(r"[’']s\b", "", str(text or "").casefold())) if w not in FILLER]


def find(rows, said) -> list[dict]:
    """The calendars his words name. More than one when they fit more than one; none when they fit none."""
    words, rows = _words(said), [row for row in rows if not row.get("unlisted")]
    if not words or set(words) <= OWN_WORDS:
        return [row for row in rows if row["main"]][:1]

    def names(row):
        return _words(f"{row['name']} {row['owner']} {row['address'].split('@')[0]} {row['address'].split('@')[-1] if row['main'] else ''}")
    exact = [row for row in rows if _words(row["name"]) == words and not row["main"]]
    if exact:
        return exact
    found = [row for row in rows if set(words) <= set(names(row))]
    if found:
        return found
    joined = "".join(words)                      # "sectional ts", "zerelda": heard, not typed
    near = [(max([SequenceMatcher(None, joined, "".join(_words(part))).ratio() for part in (row["name"], row["owner"], (row["owner"] or " ").split(" ")[0])
                  if part.strip()] or [0]), row) for row in rows]
    best = max((score for score, _ in near), default=0)
    return [row for score, row in near if score == best] if best >= 0.8 else []


def gather(connector, rows, start, end):
    """The appointments of these calendars in order of time, each with the calendar it is in (nothing for his own).
    `events` is None when none could be read; `failed` lists the calendars that couldn't be."""
    from .outlook import ConnectionProblem

    def read(row):
        if row.get("unlisted"):
            return row["unlisted"]
        try:
            return connector.agenda(row["mailbox"], start, end, row["id"], row["address"] if row["added"] else "", row["shared"])
        except ConnectionProblem as problem:
            return problem
    rows = sorted(rows, key=lambda row: (not row["main"], row["shared"]))
    late, rows = rows[MOST:], rows[:MOST]
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(read, rows))
    events, failed, seen, problem = [], list(late), set(), None
    for row, answer in zip(rows, answers):
        if isinstance(answer, Exception):
            failed.append(row)
            problem = problem or answer
            continue
        for event in answer:
            uid = event.get("iCalUId")
            mark = (uid, str((event.get("start") or {}).get("dateTime"))[:19])
            if event.get("isCancelled") or (uid and mark in seen):          # the same meeting in two calendars is one meeting; his own copy counts
                continue
            seen.add(mark)
            if row["shared"] and (not event.get("subject") or str(event.get("sensitivity") or "normal").casefold() != "normal"):
                event = {key: event.get(key) for key in ("start", "end", "isAllDay")} | {"subject": "busy"}       # not his, and private: only that it is taken
            events.append(event | {"calendar": "" if row["main"] else called(row), "own": not row["shared"]})
    events.sort(key=lambda event: str(event["start"]["dateTime"])[:19])
    nothing_read = rows and all(isinstance(answer, Exception) for answer in answers)
    return SimpleNamespace(events=None if nothing_read else events, failed=failed, problem=problem)
