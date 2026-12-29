"""One file, by what he calls it, quickly.

His PC keeps a list of every file's name and folder (fileindex). When Winston may look at the whole disk, reading that list takes
a moment, while opening and reading every document on the disk, as docsearch does for a chosen folder, takes far too long to
answer him. So on a whole disk a file is found by its name first, then by the words in it, from the list. In chosen folders
docsearch is used as before.
"""
from __future__ import annotations

from pathlib import Path

from . import fileindex

PROGRAMS = {".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".js", ".jse", ".wsf", ".msi", ".msp", ".scr", ".lnk", ".url", ".reg", ".dll", ".hta", ".jar", ".tmp", ".part", ".crdownload"}
CLEARLY = 1.3                    # the same margin the callers use: closer than this and he is asked


def whole_disk(ds) -> bool:
    places = [row.get("path", "") if isinstance(row, dict) else row for row in getattr(ds.roots(), "values", list)()]
    return any(Path(place) == Path(Path(place).anchor) for place in places if place and Path(place).anchor)


def on_disk(candidate) -> Path | None:
    base = fileindex.roots().get(candidate.get("root") or str(candidate.get("ref", "")).split(":", 1)[0])
    path = Path(base) / candidate["path"] if base else None
    try:
        return path if path and path.is_file() else None
    except OSError:
        return None


def in_order(query, candidates, limit) -> list:
    """Files still there, one of each copy, his own before Windows' and programs' own, and those called what he said first."""
    out, seen = [], set()
    for c in sorted(candidates, key=lambda c: (fileindex._sensitivity(str(c["path"])) == "system", -float(c.get("named") or 0))):
        name = Path(c["path"]).name
        if name.startswith("~$") or Path(name).suffix.lower() in PROGRAMS or (name.casefold(), c.get("size")) in seen or not on_disk(c):
            continue
        seen.add((name.casefold(), c.get("size")))
        out.append(c)
        if len(out) >= limit:
            break
    return out


def clear(candidates) -> dict | None:
    """The one he means: called what he said, with nothing else nearly as close."""
    first, second = (candidates + [None, None])[:2]
    if not first or not first.get("named"):
        return None
    return first if not second or first["named"] >= (second.get("named") or 0) * CLEARLY else None


def listed(query, root=None, limit=20) -> list:
    named = fileindex.named(query, root=root)
    rest = fileindex.search(query, root=root, limit=60).get("candidates") or []
    known = {(c["root"], c["path"]) for c in named}
    return in_order(query, named + [c for c in rest if (c["root"], c["path"]) not in known], limit)


def search(ds, query, limit=3) -> dict:
    """The same answer docsearch gives, from the list of the whole disk when that is what he may look in."""
    if not whole_disk(ds):
        return ds.search(query, None, None, limit)
    found = listed(query, limit=limit)
    if any(c.get("named") for c in found):
        found = [c for c in found if c.get("named")]
    out = []
    for c in found:
        root, rel = c["root"], c["path"]
        bound = fileindex.bind_reference(root, rel)
        out.append({"path": rel, "ref": bound["ref"], "score": float(c.get("named") or 1), "folder": root})
    return {"query": query, "outcome": "match" if out else "no_match", "candidates": out, "not_checked": []}
