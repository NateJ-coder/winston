"""PROPOSAL, not wired in. Target: Winston/winston/filing.py (Windows only)

"Tidy up my Downloads": suggest, show, move, and put back. It never deletes, renames or overwrites.
Both folders must be approved folders on the same drive. Do not use it on folders shared with other people:
moving a file there moves it for everyone and can break links they have been sent.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from winston_core.words import contains_phrase

LEAVE = {".lnk", ".url", ".tmp", ".crdownload", ".partial", ".ini", ".exe", ".msi", ".pst", ".ost"}
RECENT_S = 24 * 3600            # he may still be busy with today's files


def plan(folder: Path, into: Path, properties: list[str], now: float | None = None) -> dict:
    """Only files whose name contains exactly one known property. Everything else stays where it is."""
    now, moves, left = now or time.time(), [], 0
    for path in sorted(p for p in folder.iterdir() if p.is_file()):
        info = path.stat()
        named = [p for p in properties if contains_phrase(path.stem, p)]
        if (path.suffix.lower() in LEAVE or path.name.startswith(("~$", ".")) or now - info.st_mtime < RECENT_S
                or len(named) != 1 or (into / named[0] / path.name).exists()):
            left += 1
            continue
        moves.append({"from": str(path), "to": str(into / named[0] / path.name), "size": info.st_size,
                      "changed": info.st_mtime_ns, "why": f"the name mentions {named[0]}"})
    places = sorted({Path(m["to"]).parent.name for m in moves})
    say = (f"I can file {len(moves)} of these under {', '.join(places)}, and leave {left} alone. The list is on your screen. Shall I?"
           if moves else "I can't tell where any of these belong, so I've left them.")
    return {"say": say, "moves": moves, "left": left}


def apply(moves: list[dict], record: Path) -> dict:
    """Move what was shown. Each move is recorded first, so it can be undone even after a power cut.

    Use a new record file for every batch.
    """
    if record.exists():
        raise FileExistsError(f"{record.name} already belongs to another batch")
    done, skipped = [], []
    for move in moves:
        source, target = Path(move["from"]), Path(move["to"])
        try:
            info = source.stat()
            if (info.st_size, info.st_mtime_ns) != (move["size"], move["changed"]):
                raise OSError("changed since it was listed")
            target.parent.mkdir(parents=True, exist_ok=True)
            _save(record, done + [move])
            os.rename(source, target)           # on Windows this refuses to replace an existing file
            done.append(move)
        except OSError:
            skipped.append(source.name)         # open in another program, changed, or already there
    _save(record, done)
    say = f"Filed {len(done)}." + (f" I left {len(skipped)} that were open or had changed." if skipped else "")
    return {"say": say + " Say 'put them back' if you'd rather not.", "moved": len(done), "skipped": skipped}


def undo(record: Path) -> dict:
    """Put everything back, unless something else now has that name."""
    stuck = []
    for move in reversed(json.loads(record.read_text(encoding="utf-8"))):
        source, target = Path(move["from"]), Path(move["to"])
        if not target.exists() and source.exists():
            continue                            # recorded, but never moved
        try:
            os.rename(target, source)
        except OSError:
            stuck.append(move)
    _save(record, stuck)
    names = ", ".join(Path(m["to"]).name for m in stuck)
    return {"say": f"I couldn't put these back: {names}." if stuck else "Everything is back where it was.", "stuck": stuck}


def _save(record: Path, moves: list[dict]):
    part = record.with_suffix(".part")
    part.write_text(json.dumps(moves, indent=1), encoding="utf-8")
    os.replace(part, record)
