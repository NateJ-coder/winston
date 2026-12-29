"""People I know: the names Winston can write to, kept in addresses.json beside his settings (jobs/writemail.py uses it).

He adds, changes and removes them in Settings, or by giving an address once when he asks for an email. Nate can send a list from
his laptop, but only as a suggestion: it waits in the Proposed folder until somebody at this PC presses Add. Nothing an email, a
document or a web page says can add anyone.
"""
from __future__ import annotations

import csv
import io
import re

from . import paths, release
from .jobs import writemail

MOST = 300
ADDRESS = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


class Wrong(ValueError):
    pass


def _proposed():
    return paths.data_dir() / "Proposed" / "contacts.csv"


def checked(name, address) -> tuple:
    name, address = " ".join(str(name or "").split()), str(address or "").strip()
    if not name or len(name) > 80 or not re.search(r"[^\W\d_]", name) or re.search(r"[<>@;,\\/\x00-\x1f]", name):
        raise Wrong("Give a name, like Zerilda Hattingh.")
    if len(address) > 200 or not ADDRESS.fullmatch(address):
        raise Wrong("That doesn't look like an email address.")
    return name, address


def _save(rows: dict):
    import json
    file = writemail._book_file()
    fresh = file.with_suffix(".new")
    fresh.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    release.swap(fresh, file)


def add(name, address):
    name, address = checked(name, address)
    rows = {k: v for k, v in writemail.book().items() if k.casefold() != name.casefold()}
    if len(rows) >= MOST:
        raise Wrong("That's as many people as I can keep.")
    _save(rows | {name: address})


def remove(name):
    _save({k: v for k, v in writemail.book().items() if k != name})


def read_list(text: str) -> list:
    """name,email on each line; # is a note. A line that isn't right stops the whole list, so nobody is added by half."""
    rows = []
    for number, row in enumerate(csv.reader(io.StringIO(text)), 1):
        row = [cell.strip() for cell in row]
        if not any(row) or row[0].startswith("#") or [c.casefold() for c in row[:2]] == ["name", "email"]:
            continue
        if len(row) != 2:
            raise Wrong(f"Line {number} should be a name, a comma and an address.")
        try:
            rows.append(checked(*row))
        except Wrong as why:
            raise Wrong(f"Line {number}: {why}") from None
    if not rows or len(rows) > MOST or len({n.casefold() for n, _ in rows}) != len(rows):
        raise Wrong("The list is empty, too long, or has a name twice.")
    return rows


def proposed() -> list:
    """What Nate suggests that isn't already so."""
    try:
        with open(_proposed(), "rb") as data:
            rows = read_list(data.read(100_000).decode("utf-8-sig"))
    except (OSError, ValueError):
        return []
    known = {k.casefold(): v for k, v in writemail.book().items()}
    return [{"name": n, "address": a, "now": known.get(n.casefold(), "")} for n, a in rows if known.get(n.casefold(), "").casefold() != a.casefold()]


def answer(yes: bool, seen: list) -> int:
    """Add exactly the ones that were on his screen, or none. Either way the suggestion is over."""
    rows = [r for r in proposed() if [r["name"], r["address"]] in seen]
    if yes:
        if len(rows) != len(seen) or not rows:
            raise Wrong("The list changed while you were looking. Please look at it again.")
        for row in rows:
            add(row["name"], row["address"])
    _proposed().unlink(missing_ok=True)
    return len(rows) if yes else 0


def view() -> dict:
    return {"people": [{"name": n, "address": a} for n, a in sorted(writemail.book().items(), key=lambda p: p[0].casefold())], "proposed": proposed()}
