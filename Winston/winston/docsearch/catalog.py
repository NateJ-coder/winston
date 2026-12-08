"""Approved folders and the local text cache.

Folders are registered by stable name in the worker's config.json (same
"roots" map the Azores job uses). Extracted text is cached in SQLite keyed by
(root name, relative path) and refreshed only when size or modified time
changes, so queries do not reread every document.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

from .. import paths
from ..config import Config
from .extract import SUPPORTED, Unreadable, extract

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  root TEXT, rel TEXT, size INTEGER, mtime_ns INTEGER, sha256 TEXT, status TEXT, detail TEXT,
  indexed_at REAL, PRIMARY KEY (root, rel));
CREATE TABLE IF NOT EXISTS units (root TEXT, rel TEXT, seq INTEGER, loc TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS units_file ON units(root, rel);
"""


# ------------------------------------------------------------------- roots
def _cfg():
    return Config()


def register_root(name: str, path: str) -> dict:
    name = name.strip()
    if not name or any(c in name for c in ":/\\#"):
        raise ValueError("Folder name must be non-empty and must not contain : / \\ #")
    p = Path(path).expanduser()
    if not p.is_dir():
        raise ValueError(f"Folder not found: {p}")
    cfg = _cfg()
    cfg.set_root(name, name, str(p.resolve()))
    return {"name": name, "path": str(p.resolve())}


def remove_root(name: str):
    cfg = _cfg()
    roots = cfg.get("roots")
    if name not in roots:
        raise KeyError(name)
    del roots[name]
    cfg.set("roots", roots)


def roots() -> dict:
    return {k: v["path"] for k, v in _cfg().get("roots").items()}


def root_path(name: str) -> Path:
    r = roots()
    if name not in r:
        raise KeyError(f"No approved folder named '{name}'. Register it with: roots add {name} <path>")
    return Path(r[name])


# ------------------------------------------------------------------- cache
def db() -> sqlite3.Connection:
    c = sqlite3.connect(str(paths.data_dir() / "docsearch.db"))
    c.executescript(SCHEMA)
    return c


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def walk(root: Path, within: str | None = None, onerror=None):
    root = root.resolve()
    base = (root / within).resolve() if within else root
    if base != root and root not in base.parents:
        raise ValueError("The search subfolder must remain inside the approved root")
    out = []
    for dirpath, dirnames, filenames in os.walk(base, onerror=onerror):
        dirnames[:] = [d for d in dirnames if not d.startswith((".", "~$"))]
        for fn in filenames:
            if fn.startswith("~$"):  # Office lock files
                continue
            out.append(Path(dirpath) / fn)
    return sorted(out)


def refresh(name: str, within: str | None = None, priority: set | None = None,
            max_reads: int | None = None) -> dict:
    """Bring the cache up to date for a root.

    Every supported document in scope is either served from an up-to-date cache
    entry or read now. `priority` (e.g. Windows Search hits) only changes the
    ORDER in which uncached documents are read; it never excludes any. When
    `max_reads` stops early, the remaining documents are returned as `deferred`
    and must not be treated as checked.
    """
    root = root_path(name).resolve()
    if not root.is_dir():
        return {"root_available": False, "files": []}
    c = db()
    known = {r[0]: r for r in c.execute("SELECT rel, size, mtime_ns, sha256, status, detail FROM files WHERE root=?",
                                        (name,))}
    seen, stats = set(), {"cached": 0, "read": 0}
    scan_errors = []
    files = walk(root, within, onerror=lambda e: scan_errors.append(type(e).__name__))
    eligible, todo = [], []
    failed = []
    for p in files:
        rel = p.relative_to(root).as_posix()
        seen.add(rel)
        if p.suffix.lower() not in SUPPORTED:
            continue
        eligible.append(rel)
        try:
            st = p.stat()
        except OSError as exc:
            failed.append(rel)
            scan_errors.append(type(exc).__name__)
            continue
        k = known.get(rel)
        if k and k[1] == st.st_size and k[2] == st.st_mtime_ns:
            stats["cached"] += 1
        else:
            todo.append((p, rel, st))
    if priority:
        todo.sort(key=lambda t: str(t[0]) not in priority)  # stable: hits first, then the rest
    deferred, read_order = list(failed), []
    for p, rel, st in todo:
        if max_reads is not None and stats["read"] >= max_reads:
            deferred.append(rel)
            continue
        stats["read"] += 1
        read_order.append(rel)
        try:
            digest = sha256(p)
            units, status, detail = extract(p), "ok", ""
        except Unreadable as e:
            units, status, detail = [], e.status, e.detail
        except OSError as e:
            deferred.append(rel)
            scan_errors.append(type(e).__name__)
            continue
        c.execute("DELETE FROM units WHERE root=? AND rel=?", (name, rel))
        c.executemany("INSERT INTO units VALUES (?,?,?,?,?)",
                      [(name, rel, i, loc, text) for i, (loc, text) in enumerate(units)])
        c.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?)",
                  (name, rel, st.st_size, st.st_mtime_ns, digest, status, detail, time.time()))
    if within is None:
        for rel in set(known) - seen:  # deleted or moved away
            c.execute("DELETE FROM files WHERE root=? AND rel=?", (name, rel))
            c.execute("DELETE FROM units WHERE root=? AND rel=?", (name, rel))
    c.commit()
    unsupported = [p.relative_to(root).as_posix() for p in files if p.suffix.lower() not in SUPPORTED]
    c.close()
    return {"root_available": True, "on_disk": files, "unsupported": unsupported, "eligible": eligible,
            "deferred": deferred, "read_order": read_order, "scan_errors": scan_errors, **stats}


def load(name: str, within: str | None = None, include: set | None = None):
    """Cached files and their units for a root (optionally a subfolder).

    `include` limits the result to documents verified as current by refresh();
    deferred or deleted files are never served from stale cache entries.
    """
    c = db()
    prefix = (within.strip("/\\").replace("\\", "/") + "/") if within else ""
    files = {}
    for rel, size, mtime_ns, digest, status, detail in c.execute(
            "SELECT rel, size, mtime_ns, sha256, status, detail FROM files WHERE root=? ORDER BY rel", (name,)):
        if prefix and not rel.startswith(prefix):
            continue
        if include is not None and rel not in include:
            continue
        files[rel] = {"rel": rel, "size": size, "mtime_ns": mtime_ns, "sha256": digest, "status": status,
                      "detail": detail, "units": []}
    for rel, loc, text in c.execute("SELECT rel, loc, text FROM units WHERE root=? ORDER BY rel, seq", (name,)):
        if rel in files:
            files[rel]["units"].append((loc, text))
    c.close()
    return files


def dump_json(obj) -> str:
    return json.dumps(obj, indent=1, ensure_ascii=False)
