"""One file, by what he calls it, quickly.

First he looks: the names of the files in Craige's own folders, there and then (live). It takes seconds and sees a file saved a minute ago.
The rest is for what that doesn't find: his PC also keeps a list of every file's name and folder (fileindex). When Winston may look at the whole disk, reading that list takes
a moment, while opening and reading every document on the disk, as docsearch does for a chosen folder, takes far too long to
answer him. So on a whole disk a file is found by its name first, then by the words in it, from the list. In chosen folders
docsearch is used as before.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from . import fileindex
from .docsearch import winsearch

PROGRAMS = {".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".js", ".jse", ".wsf", ".msi", ".msp", ".scr", ".lnk", ".url", ".reg", ".dll", ".hta", ".jar", ".tmp", ".part", ".crdownload"}
CLEARLY = 1.3                    # the same margin the callers use: closer than this and he is asked


LIVE_SECONDS = 5                 # the most he spends looking; Documents and Downloads take about 2 (37,000 files, 29 December)
NOT_HIS = {"appdata", "$recycle.bin", "node_modules", "__pycache__", ".git", ".venv", "venv", ".cache"}


def words_of(name) -> list:
    """"AzoresBudget_2027" as azores, budget, 2027."""
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(name))
    return [w for w in re.findall(r"[^\W_]+", name.casefold()) if w not in fileindex.STOPWORDS]


def own_folders(home=None) -> list:
    home = Path(home or Path.home())
    try:
        clouds = [p for p in home.iterdir() if p.name.casefold().startswith("onedrive") and p.is_dir()]
    except OSError:
        clouds = []
    return [p for p in (home / "Desktop", home / "Documents", home / "Downloads", *clouds, home / "Pictures") if p.is_dir()]


def _here(name, base, path, terms, starts):
    """This file as an answer, or None when its name isn't what he said."""
    said = words_of(path.stem)
    ending = path.suffix.casefold().lstrip(".")
    if not all(any(w.startswith(s) for w in said) or s == ending for s in starts):
        return None
    try:
        about, rel = path.stat(), path.relative_to(base).as_posix()
    except (OSError, ValueError):
        return None
    if any(part.casefold() in NOT_HIS for part in Path(rel).parts[:-1]):
        return None
    return {"root": name, "path": rel, "ref": f"{name}:{rel}", "extension": path.suffix.casefold(), "size": about.st_size, "sha256": None,
            "status": "metadata", "mtime_ns": about.st_mtime_ns, "named": round(100 * min(1, len(terms) / max(1, len(said))), 1), "score": 0,
            "evidence": "The file's own name matches.", "evidence_units": [], "detail": "Found by looking just now.",
            "sensitivity": fileindex._sensitivity(rel)}


def live(query, root=None, limit=200, seconds=LIVE_SECONDS) -> list:
    """Files whose name has every word he said, as they are now. Windows is asked first; it knows every file in his folders at once.
    Then his own folders are looked through, for what Windows hasn't noticed yet. The company's OneDrive folders hold hundreds of
    thousands of files, so those are only looked through when Windows can't say."""
    terms = [t for word in fileindex._query_terms(query) for t in re.findall(r"[^\W_]+", word)]
    if not terms:
        return []
    starts = [t[:-1] if len(t) > 3 and t.endswith("s") else t for t in terms]
    end, out = time.monotonic() + seconds, {}

    def add(name, base, path):
        found = _here(name, base, path, terms, starts)
        if found:
            out.setdefault((name, found["path"]), found)
    for name, place in fileindex.roots().items():
        base = Path(place)
        if root and name != root:
            continue
        disk = base == Path(base.anchor)
        tops = [p for p in own_folders() if base in p.parents] if disk else [base]
        if not tops:
            continue
        with winsearch.search_budget():
            hits = winsearch.name_hits(Path.home() if disk else base, starts, limit)
        for hit in hits or ():
            add(name, base, Path(hit))
        for top in tops:
            if hits is not None and top.name.casefold().startswith("onedrive -"):
                continue
            for folder, inside, files in os.walk(top):
                if time.monotonic() > end:
                    break
                inside[:] = [d for d in inside if d.casefold() not in NOT_HIS]
                for file in files:
                    add_it = file.casefold()
                    if all(s in add_it for s in starts):        # cheap first; most names stop here
                        add(name, base, Path(folder) / file)
    return sorted(out.values(), key=lambda c: (-c["named"], -c["mtime_ns"]))[:limit]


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
    now = live(query, root=root)
    here = {(c["root"], c["path"]) for c in now}
    named = now + [c for c in fileindex.named(query, root=root) if (c["root"], c["path"]) not in here]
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
