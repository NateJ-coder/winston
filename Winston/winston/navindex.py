"""Read-only navigation index for approved synced company folders (OneDrive / SharePoint).

Metadata only: root, relative path, name, file/folder, size, modified time and
whether the contents are on this PC, online-only or unknown. It never opens,
hashes, downloads, moves or renames a file. Online-only placeholders are listed
from directory metadata, which Windows serves without fetching the contents.

Conventions follow fileindex.py and docsearch/catalog.py: roots have a stable
name (no ``: / \\ #``) and items are identified by ``root:rel`` with ``rel`` a
POSIX path relative to that root.

A hit here is a navigation lead, never evidence. Before Winston attaches or
quotes a file it must retrieve the selected version and verify it (see
``check_lead`` and docsearch ``retrieve``).

The index lives in the worker data folder (``%LOCALAPPDATA%\\Winston\\Companion
\\indexes\\nav-index.sqlite``), never in the repository.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import stat as stat_mod
import time
from datetime import datetime, timezone
from pathlib import Path

from . import paths

SCHEMA_VERSION = 1

# Windows file attributes (winnt.h)
HIDDEN, SYSTEM, DIRECTORY = 0x2, 0x4, 0x10
REPARSE_POINT, OFFLINE = 0x400, 0x1000
RECALL_ON_OPEN, PINNED, UNPINNED, RECALL_ON_DATA_ACCESS = 0x40000, 0x80000, 0x100000, 0x400000
CLOUD_ONLY_BITS = RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN | OFFLINE

SKIP_DIRS = {"$recycle.bin", "recycle bin", "system volume information", ".git", "__pycache__"}
WORD_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
STOPWORDS = {"a", "an", "and", "the", "of", "for", "to", "in", "on", "find", "file", "files",
             "folder", "document", "documents", "where", "is", "my", "please"}
NAME_BAD = set(":/\\#")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS roots (
  name TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  path TEXT NOT NULL,
  library_url TEXT NOT NULL DEFAULT '',
  library_type TEXT NOT NULL DEFAULT '',
  duplicate_of TEXT,
  approved_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS scans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started REAL NOT NULL,
  finished REAL,
  roots TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'running'
);
CREATE TABLE IF NOT EXISTS items (
  root TEXT NOT NULL,
  rel TEXT NOT NULL,
  name TEXT NOT NULL,
  parent TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('file','folder')),
  extension TEXT NOT NULL,
  size INTEGER,
  mtime_ns INTEGER,
  availability TEXT NOT NULL CHECK (availability IN ('local','cloud_only','unknown')),
  pinned INTEGER NOT NULL DEFAULT 0,
  attributes INTEGER,
  file_key TEXT,
  drive_id TEXT,
  item_id TEXT,
  graph_verified_at REAL,
  first_seen REAL NOT NULL,
  last_seen REAL NOT NULL,
  scan_id INTEGER NOT NULL,
  PRIMARY KEY (root, rel)
);
CREATE INDEX IF NOT EXISTS items_name ON items(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS items_key ON items(root, file_key);
CREATE TABLE IF NOT EXISTS moves (
  root TEXT NOT NULL,
  old_rel TEXT NOT NULL,
  new_rel TEXT NOT NULL,
  basis TEXT NOT NULL,
  scan_id INTEGER NOT NULL,
  detected_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS moves_old ON moves(root, old_rel);
CREATE TABLE IF NOT EXISTS gaps (
  scan_id INTEGER NOT NULL,
  root TEXT NOT NULL,
  rel TEXT NOT NULL,
  kind TEXT NOT NULL,
  detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS coverage (
  scan_id INTEGER NOT NULL,
  root TEXT NOT NULL,
  folders INTEGER NOT NULL, files INTEGER NOT NULL,
  local INTEGER NOT NULL, cloud_only INTEGER NOT NULL, unknown INTEGER NOT NULL,
  folders_unreadable INTEGER NOT NULL, boundaries INTEGER NOT NULL, skipped INTEGER NOT NULL,
  complete INTEGER NOT NULL,
  finished REAL NOT NULL,
  PRIMARY KEY (scan_id, root)
);
"""


class NavIndexError(ValueError):
    pass


# ----------------------------------------------------------------- storage
def index_path() -> Path:
    return paths.nav_index_path()


def _connect(db_path=None) -> sqlite3.Connection:
    db = sqlite3.connect(str(db_path or index_path()))
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    db.execute("INSERT OR IGNORE INTO meta VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
    db.commit()
    return db


def _iso(ns):
    if ns is None:
        return None
    return datetime.fromtimestamp(ns / 1e9, tz=timezone.utc).isoformat(timespec="seconds")


# ----------------------------------------------------------------- sync roots on this PC
def discover_sync_roots() -> list[dict]:
    """OneDrive/SharePoint libraries the sync client mounts on this PC (registry, read-only).

    ``personal`` is True for the consumer OneDrive account; such roots are refused by approve().
    """
    if os.name != "nt":
        return []
    import winreg
    out = []
    base = r"Software\SyncEngines\Providers\OneDrive"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as providers:
            i = 0
            while True:
                try:
                    key = winreg.EnumKey(providers, i)
                except OSError:
                    break
                i += 1
                with winreg.OpenKey(providers, key) as k:
                    def val(n):
                        try:
                            return str(winreg.QueryValueEx(k, n)[0])
                        except OSError:
                            return ""
                    mount, url, lib = val("MountPoint"), val("UrlNamespace"), val("LibraryType")
                if not mount:
                    continue
                out.append({"key": key, "path": mount, "library_url": url, "library_type": lib,
                            "personal": key.casefold() == "personal" or "docs.live.net" in url.casefold()})
    except OSError:
        pass
    # Several registrations can describe one library (e.g. Business1 and its mysite twin).
    seen, unique = set(), []
    for r in out:
        sig = (os.path.normcase(r["path"]), r["library_url"].casefold().rstrip("/"))
        if sig not in seen:
            seen.add(sig)
            unique.append(r)
    return unique


def _personal_mounts(discovered) -> list[str]:
    mounts = [r["path"] for r in discovered if r["personal"]]
    if os.name == "nt":
        consumer = os.environ.get("OneDriveConsumer")
        if consumer:
            mounts.append(consumer)
    return [os.path.normcase(os.path.abspath(m)) for m in mounts if m]


def _within(child: str, parent: str) -> bool:
    child, parent = os.path.normcase(os.path.abspath(child)), os.path.normcase(os.path.abspath(parent))
    return child == parent or child.startswith(parent.rstrip("\\/") + os.sep)


# ----------------------------------------------------------------- roots
def approve_root(name: str, path: str, *, label: str | None = None, library_url: str = "",
                 library_type: str = "", db_path=None, discovered=None) -> dict:
    """Register an approved root. Refuses consumer (personal) OneDrive locations."""
    name = name.strip()
    if not name or NAME_BAD & set(name):
        raise NavIndexError("Root name must be non-empty and must not contain : / \\ #")
    p = Path(path).expanduser()
    if not p.is_dir():
        raise NavIndexError(f"Folder not found: {p}")
    p = p.resolve()
    discovered = discover_sync_roots() if discovered is None else discovered
    for m in _personal_mounts(discovered):
        if _within(str(p), m):  # a personal mount nested inside a root is skipped as a boundary instead
            raise NavIndexError("Personal OneDrive folders are excluded from the navigation index.")
    if not library_url:  # inherit library identity from the sync client when the path is a mount point
        match = [r for r in discovered if os.path.normcase(os.path.abspath(r["path"])) == os.path.normcase(str(p))]
        if match:
            library_url, library_type = match[0]["library_url"], match[0]["library_type"]
    db = _connect(db_path)
    try:
        duplicate_of = None
        if library_url:
            row = db.execute("SELECT name FROM roots WHERE library_url=? AND name<>? AND duplicate_of IS NULL",
                             (library_url, name)).fetchone()
            duplicate_of = row["name"] if row else None
        db.execute(
            """INSERT INTO roots(name,label,path,library_url,library_type,duplicate_of,approved_at)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(name) DO UPDATE SET label=excluded.label, path=excluded.path,
                 library_url=excluded.library_url, library_type=excluded.library_type,
                 duplicate_of=excluded.duplicate_of""",
            (name, label or name, str(p), library_url, library_type, duplicate_of, time.time()))
        db.commit()
        return {"name": name, "label": label or name, "path": str(p), "duplicate_of": duplicate_of}
    finally:
        db.close()


def remove_root(name: str, db_path=None) -> bool:
    db = _connect(db_path)
    try:
        n = db.execute("DELETE FROM roots WHERE name=?", (name,)).rowcount
        for table in ("items", "moves"):
            db.execute(f"DELETE FROM {table} WHERE root=?", (name,))
        db.commit()
        return n == 1
    finally:
        db.close()


def list_roots(db_path=None) -> list[dict]:
    db = _connect(db_path)
    try:
        return [dict(r) for r in db.execute("SELECT * FROM roots ORDER BY name")]
    finally:
        db.close()


# ----------------------------------------------------------------- scanning
def availability(attributes: int | None) -> str:
    if attributes is None:
        return "unknown"
    return "cloud_only" if attributes & CLOUD_ONLY_BITS else "local"


def _file_key(full: str, attributes: int | None, kind: str):
    """Stable NTFS file ID (survives rename/move within a volume). Attribute-only open; never reads data.

    Skipped for RECALL_ON_OPEN placeholders, where even an open could start a download.
    """
    if attributes is None or attributes & RECALL_ON_OPEN:
        return None
    try:
        st = os.stat(full, follow_symlinks=False)
    except OSError:
        return None
    return f"{st.st_dev}:{st.st_ino}" if st.st_ino else None


def _is_link(entry) -> bool:
    try:
        return entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction())
    except OSError:
        return True


def _scan_root(root_name, root_path: Path, boundaries: dict, *, max_items=None, attr_reader=None):
    """Yield ('item', dict) / ('gap', kind, rel, detail) / ('stat', key) events. Read-only."""
    stack = [("", str(root_path))]
    count = 0
    while stack:
        rel_dir, full_dir = stack.pop()
        try:
            with os.scandir(full_dir) as it:
                entries = sorted(it, key=lambda e: e.name.casefold())
        except PermissionError as exc:
            yield ("gap", "inaccessible", rel_dir or ".", f"PermissionError: {exc.strerror or exc}")
            continue
        except OSError as exc:
            yield ("gap", "inaccessible", rel_dir or ".", f"{type(exc).__name__}: {exc.strerror or exc}")
            continue
        yield ("stat", "folder_listed")
        subdirs = []
        for e in entries:
            rel = f"{rel_dir}/{e.name}" if rel_dir else e.name
            if e.name.startswith("~$") or e.name.casefold() in SKIP_DIRS:
                yield ("stat", "skipped")
                continue
            if _is_link(e):
                yield ("gap", "link_skipped", rel, "symbolic link or junction; not followed")
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError as exc:
                yield ("gap", "inaccessible", rel, f"{type(exc).__name__}: {exc.strerror or exc}")
                continue
            attrs = attr_reader(e.path) if attr_reader else getattr(st, "st_file_attributes", None)
            is_dir = stat_mod.S_ISDIR(st.st_mode) or bool(attrs and attrs & DIRECTORY)
            if not is_dir and attrs is not None and attrs & HIDDEN and attrs & SYSTEM:
                yield ("stat", "skipped")  # desktop.ini and sync-client markers
                continue
            norm = os.path.normcase(os.path.abspath(e.path))
            if is_dir and norm in boundaries:
                yield ("gap", "boundary", rel, boundaries[norm])
                continue
            if max_items is not None and count >= max_items:
                yield ("gap", "limit", rel_dir or ".", f"stopped after {max_items} items (--max-items)")
                return
            count += 1
            kind = "folder" if is_dir else "file"
            yield ("item", {
                "rel": rel, "name": e.name, "parent": rel_dir, "kind": kind,
                "extension": "" if is_dir else Path(e.name).suffix.casefold(),
                "size": None if is_dir else st.st_size, "mtime_ns": st.st_mtime_ns,
                "availability": availability(attrs), "pinned": int(bool(attrs and attrs & PINNED)),
                "attributes": attrs, "file_key": _file_key(e.path, attrs, kind),
            })
            if is_dir:
                subdirs.append((rel, e.path))
        stack.extend(reversed(subdirs))


def _boundaries(root_row, all_roots, discovered) -> dict:
    """Mount points nested inside this root that belong to another library or root: do not descend."""
    here = root_row["path"]
    out = {}
    for r in all_roots:
        if r["name"] != root_row["name"] and _within(r["path"], here) and os.path.normcase(r["path"]) != os.path.normcase(here):
            out[os.path.normcase(os.path.abspath(r["path"]))] = f"indexed separately as root '{r['name']}'"
    for d in discovered:
        norm = os.path.normcase(os.path.abspath(d["path"]))
        if norm not in out and _within(d["path"], here) and norm != os.path.normcase(here):
            what = "personal OneDrive (excluded)" if d["personal"] else "separate synced library, not approved"
            out[norm] = what
    return out


def refresh(*, roots: list[str] | None = None, db_path=None, max_items=None, discovered=None,
            attr_reader=None, progress=None) -> dict:
    """Re-list approved roots. Detects renames/moves and keeps Graph IDs with the moved item (unverified)."""
    discovered = discover_sync_roots() if discovered is None else discovered
    db = _connect(db_path)
    try:
        all_roots = [dict(r) for r in db.execute("SELECT * FROM roots ORDER BY name")]
        targets = [r for r in all_roots if roots is None or r["name"] in roots]
        if not targets:
            return {"scan_id": None, "roots": [], "errors": ["No approved roots are registered."]}
        now = time.time()
        scan_id = db.execute("INSERT INTO scans(started,roots) VALUES(?,?)",
                             (now, json.dumps([r["name"] for r in targets]))).lastrowid
        db.commit()
        summary = []
        for root in targets:
            summary.append(_refresh_root(db, scan_id, root, all_roots, discovered,
                                         max_items=max_items, attr_reader=attr_reader, progress=progress))
        db.execute("UPDATE scans SET finished=?, status='done' WHERE id=?", (time.time(), scan_id))
        db.commit()
        return {"scan_id": scan_id, "roots": summary}
    finally:
        db.close()


def _refresh_root(db, scan_id, root, all_roots, discovered, *, max_items, attr_reader, progress):
    name, now = root["name"], time.time()
    base = {"root": name, "label": root["label"]}

    def finish(stats, complete):
        db.execute("INSERT OR REPLACE INTO coverage VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (scan_id, name, stats["folders"], stats["files"], stats["local"], stats["cloud_only"],
                    stats["unknown"], stats["folders_unreadable"], stats["boundaries"], stats["skipped"],
                    int(complete), time.time()))
        db.commit()
        return {**base, **stats, "complete": complete}

    zero = dict.fromkeys(("folders", "files", "local", "cloud_only", "unknown", "folders_unreadable",
                          "boundaries", "skipped", "renamed"), 0)
    if root["duplicate_of"]:
        db.execute("INSERT INTO gaps VALUES(?,?,?,?,?)", (scan_id, name, ".", "duplicate_library",
                   f"same library as root '{root['duplicate_of']}'; listed there"))
        return finish(zero, True)
    if not Path(root["path"]).is_dir():
        db.execute("INSERT INTO gaps VALUES(?,?,?,?,?)", (scan_id, name, ".", "root_unavailable",
                   "folder not present on this PC"))
        return finish(zero, False)

    old = {r["rel"]: dict(r) for r in db.execute("SELECT * FROM items WHERE root=?", (name,))}
    seen, stats, complete = {}, dict(zero), True
    for ev in _scan_root(name, Path(root["path"]), _boundaries(root, all_roots, discovered),
                         max_items=max_items, attr_reader=attr_reader):
        if ev[0] == "stat":
            if ev[1] == "skipped":
                stats["skipped"] += 1
            continue
        if ev[0] == "gap":
            _, kind, rel, detail = ev
            db.execute("INSERT INTO gaps VALUES(?,?,?,?,?)", (scan_id, name, rel, kind, detail))
            if kind == "inaccessible":
                stats["folders_unreadable"] += 1
                complete = False
            elif kind == "boundary":
                stats["boundaries"] += 1
            elif kind == "limit":
                complete = False
            continue
        item = ev[1]
        seen[item["rel"]] = item
        stats["folders" if item["kind"] == "folder" else "files"] += 1
        if item["kind"] == "file":
            stats[item["availability"]] += 1
        if progress and len(seen) % 2000 == 0:
            progress({"root": name, "items": len(seen)})

    # Renames and moves: same NTFS file ID, else a unique name+size+mtime twin, else same folder+size+mtime.
    vanished = {rel: o for rel, o in old.items() if rel not in seen}
    by_key = {o["file_key"]: o for o in vanished.values() if o["file_key"]}
    carried = {}
    for rel, item in seen.items():
        if rel in old or not vanished:
            continue
        prior, basis = None, None
        if item["file_key"] and item["file_key"] in by_key:
            prior, basis = by_key[item["file_key"]], "file_id"
        elif item["kind"] == "file":
            twins = [o for o in vanished.values() if o["kind"] == "file" and o["name"] == item["name"]
                     and o["size"] == item["size"] and o["mtime_ns"] == item["mtime_ns"]]
            if len(twins) == 1:
                prior, basis = twins[0], "name_size_mtime"
            else:
                twins = [o for o in vanished.values() if o["kind"] == "file" and o["parent"] == item["parent"]
                         and o["size"] == item["size"] and o["mtime_ns"] == item["mtime_ns"]]
                if len(twins) == 1:
                    prior, basis = twins[0], "same_folder_size_mtime"
        if prior and prior["rel"] in vanished:
            carried[rel] = prior
            vanished.pop(prior["rel"])
            db.execute("INSERT INTO moves VALUES(?,?,?,?,?,?)", (name, prior["rel"], rel, basis, scan_id, now))
            if item["kind"] == "file":
                stats["renamed"] += 1

    rows = []
    for rel, item in seen.items():
        prev = old.get(rel) or carried.get(rel)
        if rel in old:  # same path; a different file ID means the file was replaced by another object
            same_object = not (item["file_key"] and prev["file_key"] and item["file_key"] != prev["file_key"])
        else:
            same_object = rel in carried
        drive_id = prev["drive_id"] if same_object else None
        item_id = prev["item_id"] if same_object else None
        # A Graph match stays verified only if the item is unchanged in place.
        unchanged = rel in old and same_object and prev["size"] == item["size"] and prev["mtime_ns"] == item["mtime_ns"]
        verified = prev["graph_verified_at"] if (unchanged and drive_id) else None
        rows.append((name, rel, item["name"], item["parent"], item["kind"], item["extension"], item["size"],
                     item["mtime_ns"], item["availability"], item["pinned"], item["attributes"], item["file_key"],
                     drive_id, item_id, verified, prev["first_seen"] if same_object else now, now, scan_id))
    db.executemany("INSERT OR REPLACE INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    # Moved items were found at their new path, so their old rows always go. Other vanished
    # entries are dropped only when the listing was complete.
    gone = [p["rel"] for p in carried.values()] + (list(vanished) if complete else [])
    db.executemany("DELETE FROM items WHERE root=? AND rel=?", [(name, rel) for rel in gone])
    db.commit()
    return finish(stats, complete)


# ----------------------------------------------------------------- Graph identity
def record_graph_ids(root: str, rel: str, drive_id: str, item_id: str, db_path=None) -> dict:
    """Attach a Microsoft Graph driveId/itemId once the caller has verified the match.

    Call only after Graph returned this item for this path and its size/modified time agree.
    """
    if not drive_id or not item_id:
        raise NavIndexError("Both drive_id and item_id are required")
    db = _connect(db_path)
    try:
        n = db.execute("UPDATE items SET drive_id=?, item_id=?, graph_verified_at=? WHERE root=? AND rel=?",
                       (drive_id, item_id, time.time(), root, rel)).rowcount
        db.commit()
        if not n:
            raise NavIndexError(f"No indexed item {root}:{rel}")
        return lookup(root, rel, db_path=db_path)
    finally:
        db.close()


# ----------------------------------------------------------------- queries
def _public(row, label=None, same_name=None) -> dict:
    r = dict(row)
    out = {
        "ref": f"{r['root']}:{r['rel']}", "root": r["root"], "root_label": label or r["root"],
        "rel": r["rel"], "name": r["name"], "parent": r["parent"], "kind": r["kind"],
        "extension": r["extension"], "size": r["size"], "modified": _iso(r["mtime_ns"]),
        "mtime_ns": r["mtime_ns"], "availability": r["availability"], "pinned": bool(r["pinned"]),
        "drive_id": r["drive_id"], "item_id": r["item_id"],
        "graph_verified": r["graph_verified_at"] is not None,
        "last_seen": _iso(int(r["last_seen"] * 1e9)),
    }
    if same_name is not None:
        out["same_name_elsewhere"] = same_name
    return out


def _terms(query: str) -> list[str]:
    words = [w for w in WORD_RE.findall(query.casefold()) if w not in STOPWORDS]
    return list(dict.fromkeys(words))[:12]


def find(query: str, *, root: str | None = None, kind: str | None = None, limit: int = 25,
         db_path=None) -> dict:
    """Name/path search. Every result is a lead: retrieve and verify before using or attaching it."""
    terms = _terms(query)
    db = _connect(db_path)
    try:
        labels = {r["name"]: r["label"] for r in db.execute("SELECT name,label FROM roots")}
        if not terms:
            return {"query": query, "leads": [], "message": "No searchable words in the request."}
        sql = "SELECT * FROM items WHERE 1=1"
        args = []
        for t in terms:
            sql += " AND lower(rel) LIKE ? ESCAPE '\\'"
            args.append("%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if root:
            sql += " AND root=?"
            args.append(root)
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        rows = list(db.execute(sql + " LIMIT 2000", args))
        q = query.casefold().strip()

        def score(r):
            name = r["name"].casefold()
            s = sum(3 for t in terms if t in name) + (10 if name == q or Path(name).stem == q else 0)
            return (-s, r["kind"] != "file", r["rel"].count("/"), -(r["mtime_ns"] or 0))
        rows.sort(key=score)
        rows = rows[:max(1, min(limit, 200))]
        leads = []
        for r in rows:
            twins = [f"{t['root']}:{t['rel']}" for t in db.execute(
                "SELECT root,rel FROM items WHERE name=? COLLATE NOCASE AND kind=? AND NOT (root=? AND rel=?)",
                (r["name"], r["kind"], r["root"], r["rel"]))]
            leads.append({**_public(r, labels.get(r["root"]), twins), "match_basis": "name_or_path",
                          "verification_required": True})
        return {
            "query": query, "terms": terms, "leads": leads,
            "message": f"{len(leads)} lead(s)." if leads else "No indexed name or path matched.",
            "caveat": ("Filename and path matches are navigation leads only. Retrieve the selected item and "
                       "verify its version before quoting or attaching it."),
            "coverage": coverage(db_path=db_path, _db=db)["summary"],
        }
    finally:
        db.close()


def lookup(root: str, rel: str, db_path=None) -> dict | None:
    db = _connect(db_path)
    try:
        row = db.execute("SELECT * FROM items WHERE root=? AND rel=?", (root, rel)).fetchone()
        if row:
            label = db.execute("SELECT label FROM roots WHERE name=?", (root,)).fetchone()
            return _public(row, label["label"] if label else None)
        moved = db.execute("SELECT new_rel, basis FROM moves WHERE root=? AND old_rel=? ORDER BY detected_at DESC",
                           (root, rel)).fetchone()
        if moved:
            return {"ref": f"{root}:{rel}", "moved_to": f"{root}:{moved['new_rel']}", "basis": moved["basis"]}
        return None
    finally:
        db.close()


def resolve_path(root: str, rel: str, db_path=None) -> Path:
    db = _connect(db_path)
    try:
        row = db.execute("SELECT path FROM roots WHERE name=?", (root,)).fetchone()
    finally:
        db.close()
    if not row:
        raise NavIndexError(f"No approved root named {root!r}")
    base = Path(row["path"]).resolve()
    target = (base / Path(rel)).resolve()
    if target != base and base not in target.parents:
        raise NavIndexError("Reference points outside its approved root")
    return target


def check_lead(ref: str, db_path=None) -> dict:
    """Cheap pre-retrieval check: is the lead still where the index says, unchanged? Never opens the file."""
    root, _, rel = ref.partition(":")
    rec = lookup(root, rel, db_path=db_path)
    if rec is None:
        return {"ref": ref, "status": "not_indexed"}
    if "moved_to" in rec:
        return {"ref": ref, "status": "moved", "moved_to": rec["moved_to"], "basis": rec["basis"]}
    target = resolve_path(root, rel, db_path=db_path)
    try:  # read the entry from its folder listing: no handle on the file itself, so no download
        with os.scandir(target.parent) as it:
            entry = next((e for e in it if e.name == target.name), None)
        st = entry.stat(follow_symlinks=False) if entry else None
    except OSError as exc:
        return {"ref": ref, "status": "inaccessible", "detail": type(exc).__name__, "record": rec}
    if st is None:
        return {"ref": ref, "status": "missing", "record": rec}
    attrs = getattr(st, "st_file_attributes", None)
    changed = rec["kind"] == "file" and (st.st_size != rec["size"] or st.st_mtime_ns != rec["mtime_ns"])
    return {
        "ref": ref, "status": "changed_since_index" if changed else "as_indexed",
        "availability_now": availability(attrs), "record": rec,
        "next_step": "retrieve and verify the content of this version before quoting or attaching it",
    }


def coverage(db_path=None, _db=None) -> dict:
    db = _db or _connect(db_path)
    try:
        per_root = []
        for r in db.execute("SELECT * FROM roots ORDER BY name"):
            cov = db.execute("SELECT * FROM coverage WHERE root=? ORDER BY scan_id DESC LIMIT 1",
                             (r["name"],)).fetchone()
            gaps = []
            if cov:
                gaps = [dict(g) for g in db.execute(
                    "SELECT rel,kind,detail FROM gaps WHERE scan_id=? AND root=? ORDER BY kind,rel",
                    (cov["scan_id"], r["name"]))]
            per_root.append({
                "root": r["name"], "label": r["label"], "duplicate_of": r["duplicate_of"],
                "scanned": _iso(int(cov["finished"] * 1e9)) if cov else None,
                **({k: cov[k] for k in ("folders", "files", "local", "cloud_only", "unknown",
                                         "folders_unreadable", "boundaries", "skipped")} if cov else {}),
                "complete": bool(cov["complete"]) if cov else False,
                "gaps": gaps,
            })
        never = [p["root"] for p in per_root if not p["scanned"]]
        incomplete = [p["root"] for p in per_root if p["scanned"] and not p["complete"]]
        summary = {
            "roots": len(per_root), "never_scanned": never, "incomplete": incomplete,
            "files": sum(p.get("files", 0) for p in per_root),
            "folders": sum(p.get("folders", 0) for p in per_root),
            "cloud_only": sum(p.get("cloud_only", 0) for p in per_root),
            "content_indexed": False,
            "note": "Metadata only: names, sizes, dates and availability. No file contents were read.",
        }
        return {"summary": summary, "roots": per_root}
    finally:
        if _db is None:
            db.close()


def export_jsonl(destination, db_path=None) -> dict:
    """Write one JSON object per item (same shape as find() leads) for tools that prefer flat files."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    db = _connect(db_path)
    n = 0
    try:
        labels = {r["name"]: r["label"] for r in db.execute("SELECT name,label FROM roots")}
        with destination.open("w", encoding="utf-8") as out:
            for row in db.execute("SELECT * FROM items ORDER BY root, rel"):
                out.write(json.dumps(_public(row, labels.get(row["root"])), ensure_ascii=False) + "\n")
                n += 1
    finally:
        db.close()
    return {"destination": str(destination), "items": n}


# ----------------------------------------------------------------- command line
USAGE = """Winston navigation index (metadata only, read-only)

  python -m winston.navindex discover                          synced libraries on this PC
  python -m winston.navindex approve NAME PATH [--label TEXT]  add or repoint an approved root
  python -m winston.navindex remove NAME
  python -m winston.navindex roots
  python -m winston.navindex refresh [--root NAME ...] [--max-items N]
  python -m winston.navindex find "QUERY" [--root NAME] [--kind file|folder] [--limit N]
  python -m winston.navindex lookup REF                        REF is root:relative/path
  python -m winston.navindex check REF
  python -m winston.navindex coverage
  python -m winston.navindex export-jsonl DEST

Every command prints JSON. Add --db PATH to use another index file (tests).
"""


def main(argv=None) -> int:
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="python -m winston.navindex", description=USAGE,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("discover")
    a = sub.add_parser("approve")
    a.add_argument("name")
    a.add_argument("path")
    a.add_argument("--label")
    sub.add_parser("remove").add_argument("name")
    sub.add_parser("roots")
    r = sub.add_parser("refresh")
    r.add_argument("--root", action="append")
    r.add_argument("--max-items", type=int)
    f = sub.add_parser("find")
    f.add_argument("query")
    f.add_argument("--root")
    f.add_argument("--kind", choices=["file", "folder"])
    f.add_argument("--limit", type=int, default=25)
    sub.add_parser("lookup").add_argument("ref")
    sub.add_parser("check").add_argument("ref")
    sub.add_parser("coverage")
    sub.add_parser("export-jsonl").add_argument("dest")
    args = ap.parse_args(argv)
    db = args.db
    try:
        if args.cmd == "discover":
            out = discover_sync_roots()
        elif args.cmd == "approve":
            out = approve_root(args.name, args.path, label=args.label, db_path=db)
        elif args.cmd == "remove":
            out = {"removed": remove_root(args.name, db_path=db)}
        elif args.cmd == "roots":
            out = list_roots(db_path=db)
        elif args.cmd == "refresh":
            out = refresh(roots=args.root, db_path=db, max_items=args.max_items,
                          progress=lambda p: print(f"... {p['root']}: {p['items']} items", file=sys.stderr))
        elif args.cmd == "find":
            out = find(args.query, root=args.root, kind=args.kind, limit=args.limit, db_path=db)
        elif args.cmd == "lookup":
            root, _, rel = args.ref.partition(":")
            out = lookup(root, rel, db_path=db)
        elif args.cmd == "check":
            out = check_lead(args.ref, db_path=db)
        elif args.cmd == "coverage":
            out = coverage(db_path=db)
        else:
            out = export_jsonl(args.dest, db_path=db)
    except NavIndexError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
