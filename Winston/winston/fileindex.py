"""Derived, read-only file catalog for approved Windows roots.

The catalog stores paths and content evidence separately. It never moves source
files, reads excluded trees, or treats a path-name hit as proof of a fact.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path

from . import paths
from .docsearch.extract import SUPPORTED, Unreadable, extract

TOOL_NAME = "filepath_search"
DEFAULT_EXCLUDED = {
    "$recycle.bin", ".git", ".cache", ".idea", ".venv", "__pycache__", "appdata",
    "apps", "cache", "caches", "node_modules", "program files", "program files (x86)",
    "recycle bin", "system volume information", "temp", "tmp", "venv",
    "windows", "windows.old", "stsec email backup",
}
HARD_PRUNE = {
    "$recycle.bin", "recycle bin", "system volume information",
}
METADATA_ONLY = {
    "$recycle.bin", ".cache", ".git", ".idea", ".venv", "__pycache__", "appdata",
    "cache", "caches", "node_modules", "program files", "program files (x86)",
    "programdata", "temp", "tmp", "venv", "windows", "windows.old",
}
SENSITIVE_PATH_TERMS = {
    "id card", "identity", "passport", "medical", "tax", "salary", "payslip",
    "payroll", "bank", "password", "credential", "private", "confidential",
}
WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,}")
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "did", "do", "does", "for", "from",
    "have", "he", "how", "i", "in", "is", "it", "my", "of", "on", "or", "paid",
    "pay", "she", "that", "the", "this", "to", "was", "we", "what", "when",
    "where", "which", "who", "why", "with", "would",
    "find", "computer", "file", "files", "pc", "please", "somewhere",
}
QUERY_EXPANSIONS = {
    "id": ["identity", "identification", "passport", "card"],
    "invoice": ["bill", "statement", "account"],
    "bill": ["invoice", "statement", "account"],
    "photo": ["picture", "image", "scan"],
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id TEXT NOT NULL,
  started REAL NOT NULL,
  finished REAL,
  roots TEXT NOT NULL,
  files_seen INTEGER NOT NULL DEFAULT 0,
  files_indexed INTEGER NOT NULL DEFAULT 0,
  supported INTEGER NOT NULL DEFAULT 0,
  unreadable INTEGER NOT NULL DEFAULT 0,
  errors TEXT NOT NULL DEFAULT '[]',
  complete INTEGER
);
CREATE TABLE IF NOT EXISTS roots (
  name TEXT PRIMARY KEY,
  path TEXT NOT NULL,
  scope TEXT NOT NULL DEFAULT 'approved',
  scanned_at REAL
);
CREATE TABLE IF NOT EXISTS files (
  root TEXT NOT NULL,
  rel TEXT NOT NULL,
  name TEXT NOT NULL,
  parent TEXT NOT NULL,
  extension TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  sha256 TEXT,
  status TEXT NOT NULL,
  detail TEXT NOT NULL,
  sensitivity TEXT NOT NULL DEFAULT 'unknown',
  indexed_at REAL NOT NULL,
  PRIMARY KEY(root, rel)
);
CREATE TABLE IF NOT EXISTS units (
  root TEXT NOT NULL,
  rel TEXT NOT NULL,
  seq INTEGER NOT NULL,
  location TEXT NOT NULL,
  text TEXT NOT NULL,
  PRIMARY KEY(root, rel, seq)
);
CREATE INDEX IF NOT EXISTS units_file ON units(root, rel);
CREATE TABLE IF NOT EXISTS tool_registry (
  name TEXT PRIMARY KEY,
  code TEXT NOT NULL,
  access TEXT NOT NULL,
  updated REAL NOT NULL
);
"""


class CatalogError(ValueError):
    pass


def catalog_path() -> Path:
    return paths.sub("indexes") / "file-catalog.sqlite"


def _connect(path=None):
    db = sqlite3.connect(str(path or catalog_path()))
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    try:
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS file_terms USING fts5(root, rel, name, path_terms, content)"
        )
    except sqlite3.OperationalError as exc:
        raise CatalogError(f"SQLite FTS5 is required for the file catalog: {exc}")
    root_columns = {row["name"] for row in db.execute("PRAGMA table_info(roots)")}
    if "scope" not in root_columns:
        db.execute("ALTER TABLE roots ADD COLUMN scope TEXT NOT NULL DEFAULT 'approved'")
    file_columns = {row["name"] for row in db.execute("PRAGMA table_info(files)")}
    if "sensitivity" not in file_columns:
        db.execute("ALTER TABLE files ADD COLUMN sensitivity TEXT NOT NULL DEFAULT 'unknown'")
    scan_columns = {row["name"] for row in db.execute("PRAGMA table_info(scans)")}
    if "complete" not in scan_columns:
        db.execute("ALTER TABLE scans ADD COLUMN complete INTEGER")
    db.commit()
    return db


def register_roots(roots: dict[str, str], path=None, *, scope="approved") -> list[dict]:
    db = _connect(path)
    saved = []
    try:
        for name, raw_path in roots.items():
            p = Path(raw_path).expanduser().resolve()
            if not p.is_dir():
                raise CatalogError(f"Approved root does not exist: {p}")
            if any(c in name for c in ":/\\#"):
                raise CatalogError(f"Invalid root name: {name}")
            db.execute(
                """INSERT INTO roots(name,path,scope) VALUES(?,?,?)
                   ON CONFLICT(name) DO UPDATE SET path=excluded.path,scope=excluded.scope""",
                (name, str(p), scope),
            )
            saved.append({"name": name, "path": str(p)})
        db.commit()
        return saved
    finally:
        db.close()


def roots(path=None) -> dict[str, str]:
    db = _connect(path)
    try:
        return {row["name"]: row["path"] for row in db.execute("SELECT name,path FROM roots ORDER BY name")}
    finally:
        db.close()


def fixed_drive_roots() -> dict[str, str]:
    if os.name != "nt":
        return {"local-root": str(Path.home())}
    import ctypes
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    out = {}
    for index, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
        if not bitmask & (1 << index):
            continue
        drive = f"{letter}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(drive) != 3:
            continue
        out[f"local-disk-{letter.lower()}"] = drive
    return out


def remove_root(name: str, path=None) -> bool:
    db = _connect(path)
    try:
        cursor = db.execute("DELETE FROM roots WHERE name=?", (name,))
        if cursor.rowcount:
            db.execute("DELETE FROM file_terms WHERE root=?", (name,))
            db.execute("DELETE FROM units WHERE root=?", (name,))
            db.execute("DELETE FROM files WHERE root=?", (name,))
        db.commit()
        return cursor.rowcount == 1
    finally:
        db.close()


def file_record(root: str, rel: str, path=None) -> dict | None:
    db = _connect(path)
    try:
        row = db.execute("SELECT * FROM files WHERE root=? AND rel=?", (root, rel)).fetchone()
        return dict(row) if row else None
    finally:
        db.close()


def bind_reference(root: str, rel: str, path=None) -> dict:
    db = _connect(path)
    try:
        row = db.execute("SELECT path FROM roots WHERE name=?", (root,)).fetchone()
        if not row:
            raise CatalogError(f"No approved root named {root!r}")
        base = Path(row["path"]).resolve()
        target = (base / Path(rel)).resolve()
        if target != base and base not in target.parents:
            raise CatalogError("Reference points outside its approved root")
        if not target.is_file():
            raise CatalogError("Referenced file is no longer available")
        sha = _sha256(target)
        try:                                    # only a note for the list: a scan that is writing must not stop him getting his file
            db.execute("PRAGMA busy_timeout=500")
            db.execute(
                "UPDATE files SET sha256=? WHERE root=? AND rel=?",
                (sha, root, rel),
            )
            db.commit()
        except sqlite3.OperationalError:
            db.rollback()
        return {
            "ref": f"{root}:{rel}#sha256={sha}",
            "sha256": sha,
            "path": rel,
            "absolute_path": str(target),
            "size": target.stat().st_size,
        }
    finally:
        db.close()


def _excluded(parts, excluded):
    return any(part.casefold() in excluded or part.startswith("~$") for part in parts)


def _walk(root: Path, excluded, *, walk_all=False, onerror=None):
    for dirpath, dirs, files in os.walk(root, onerror=onerror):
        blocked = HARD_PRUNE if walk_all else set(excluded)
        dirs[:] = sorted(d for d in dirs
                         if not _excluded((d,), blocked) and not (Path(dirpath) / d).is_symlink())
        rel_dir = Path(dirpath).relative_to(root)
        for name in sorted(files):
            if name.startswith("~$") or name.casefold() == "thumbs.db":
                continue
            p = Path(dirpath) / name
            if p.is_symlink():
                continue
            yield p, (rel_dir / name).as_posix()


def _his_first(root: Path, excluded, whole_pc, onerror):
    """On a whole disk his own folders come first, so they are never behind hours of Windows' and programs' files."""
    if whole_pc:
        from .finder import own_folders
        for folder in own_folders():
            if root in folder.parents:
                for path, rel in _walk(folder, excluded, onerror=onerror):
                    yield path, (folder.relative_to(root) / rel).as_posix()
    yield from _walk(root, excluded, walk_all=whole_pc, onerror=onerror)


def _sha256(path: Path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_text(value) -> str:
    return str(value).encode("utf-8", "replace").decode("utf-8")


def _sensitivity(rel: str) -> str:
    words = Path(rel).name.casefold().replace("_", " ")
    parent = Path(rel).parent.as_posix().casefold().replace("_", " ")
    if any(term in words or term in parent for term in SENSITIVE_PATH_TERMS):
        return "sensitive"
    if any(part.casefold() in METADATA_ONLY for part in Path(rel).parts):
        return "system"
    return "ordinary"


def _content_allowed(rel: str, *, whole_pc: bool) -> bool:
    if not whole_pc:
        return True
    return not any(part.casefold() in METADATA_ONLY for part in Path(rel).parts)


def refresh(device_id: str, *, db_path=None, max_files=None, extract_content=True, excluded=None,
            progress=None) -> dict:
    excluded = {x.casefold() for x in (excluded or DEFAULT_EXCLUDED)}
    db = _connect(db_path)
    db.execute("PRAGMA synchronous=NORMAL")     # each file is saved as it is read, so a restart loses nothing and nobody waits for the lock
    started = time.time()
    root_rows = list(db.execute("SELECT name,path,scope FROM roots ORDER BY name"))
    if not root_rows:
        db.close()
        return {
            "device_id": device_id, "files_seen": 0, "files_indexed": 0, "supported": 0,
            "unreadable": 0, "complete": False, "errors": ["No approved roots are registered."],
        }
    scan_id = db.execute(
        "INSERT INTO scans(device_id,started,roots) VALUES(?,?,?)",
        (device_id, started, json.dumps([row["name"] for row in root_rows])),
    ).lastrowid
    db.commit()
    stats = {"files_seen": 0, "files_indexed": 0, "supported": 0, "unreadable": 0}
    errors = []
    try:
        for row in root_rows:
            root_name, root = row["name"], Path(row["path"])
            whole_pc = row["scope"] == "whole_pc"
            previous_errors = len(errors)
            if not root.is_dir():
                errors.append(f"{root_name}: root unavailable")
                continue
            seen = set()
            for file_path, raw_rel in _his_first(
                root, excluded, whole_pc,
                lambda exc: errors.append(f"{root_name}: directory access {type(exc).__name__}"),
            ):
                rel = _safe_text(raw_rel)
                if rel in seen:
                    continue
                if max_files is not None and stats["files_seen"] >= max_files:
                    break
                stats["files_seen"] += 1
                seen.add(rel)
                if progress and (stats["files_seen"] == 1 or stats["files_seen"] % 100 == 0):
                    progress({"files_seen": stats["files_seen"], "root": root_name, "rel": rel})
                if stats["files_seen"] % 1000 == 0:
                    db.commit()
                try:
                    st = file_path.stat()
                    old = db.execute(
                        "SELECT size,mtime_ns,status FROM files WHERE root=? AND rel=?", (root_name, rel)
                    ).fetchone()
                    if old and old["size"] == st.st_size and old["mtime_ns"] == st.st_mtime_ns:
                        stats["files_indexed"] += 1
                        continue
                    ext = file_path.suffix.casefold()
                    content_allowed = _content_allowed(rel, whole_pc=whole_pc)
                    digest = _sha256(file_path) if ext in SUPPORTED and content_allowed else None
                    status, detail, units = "metadata", "content type is not extracted by Winston", []
                    if ext in SUPPORTED:
                        stats["supported"] += 1
                        if extract_content and content_allowed:
                            try:
                                units, status, detail = extract(file_path), "ok", ""
                            except Unreadable as exc:
                                units, status, detail = [], exc.status, exc.detail
                                stats["unreadable"] += 1
                    display_changed = rel != raw_rel
                    sensitivity = _sensitivity(rel)
                    if display_changed:
                        detail += "; path contains invalid Unicode and is shown with replacement characters"
                    db.execute(
                        """INSERT OR REPLACE INTO files
                           (root,rel,name,parent,extension,size,mtime_ns,sha256,status,detail,sensitivity,indexed_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            root_name, rel, _safe_text(file_path.name), _safe_text(Path(rel).parent.as_posix()),
                            ext, st.st_size, st.st_mtime_ns, digest, status, detail, sensitivity, time.time(),
                        ),
                    )
                    db.execute("DELETE FROM units WHERE root=? AND rel=?", (root_name, rel))
                    db.execute("DELETE FROM file_terms WHERE root=? AND rel=?", (root_name, rel))
                    db.executemany(
                        "INSERT INTO units VALUES(?,?,?,?,?)",
                        [(root_name, rel, seq, _safe_text(loc), _safe_text(text))
                         for seq, (loc, text) in enumerate(units)],
                    )
                    path_terms = " ".join(WORD_RE.findall(_safe_text(f"{file_path.stem} {rel}")))
                    content = "\n".join(_safe_text(text) for _, text in units)
                    db.execute(
                        "INSERT INTO file_terms(root,rel,name,path_terms,content) VALUES(?,?,?,?,?)",
                        (root_name, rel, _safe_text(file_path.name), path_terms, content),
                    )
                    db.commit()
                    stats["files_indexed"] += 1
                except (OSError, PermissionError, UnicodeError) as exc:
                    errors.append(_safe_text(f"{root_name}:{rel}: {type(exc).__name__}"))
            root_complete = len(errors) == previous_errors and (max_files is None or stats["files_seen"] < max_files)
            stale = [
                row["rel"]
                for row in db.execute("SELECT rel FROM files WHERE root=?", (root_name,))
                if root_complete and row["rel"] not in seen
            ]
            for rel in stale:
                db.execute("DELETE FROM files WHERE root=? AND rel=?", (root_name, rel))
                db.execute("DELETE FROM units WHERE root=? AND rel=?", (root_name, rel))
                db.execute("DELETE FROM file_terms WHERE root=? AND rel=?", (root_name, rel))
            if root_complete:
                db.execute("UPDATE roots SET scanned_at=? WHERE name=?", (time.time(), root_name))
        complete = not errors and (max_files is None or stats["files_seen"] < max_files)
        db.execute(
            """UPDATE scans SET finished=?,files_seen=?,files_indexed=?,supported=?,unreadable=?,errors=?,complete=?
               WHERE id=?""",
            (
                time.time(), stats["files_seen"], stats["files_indexed"], stats["supported"],
                stats["unreadable"], json.dumps(errors), int(complete), scan_id,
            ),
        )
        db.execute(
            """INSERT OR REPLACE INTO tool_registry(name,code,access,updated)
               VALUES(?,?,?,?)""",
            (TOOL_NAME, "winston.jobs.files:run_search", "read", time.time()),
        )
        db.commit()
        return {
            "device_id": device_id,
            "scan_id": scan_id,
            **stats,
            "complete": complete,
            "errors": errors[:100],
        }
    finally:
        db.close()


def _fts_query(query: str):
    unique = _query_terms(query)
    if not unique:
        return "", ""
    strict = " AND ".join(json.dumps(word) for word in unique)
    expanded = list(unique)
    for word in unique:
        expanded.extend(term for term in QUERY_EXPANSIONS.get(word, []) if term not in expanded)
    fallback = " OR ".join(json.dumps(word) for word in expanded)
    return strict, fallback


def _query_terms(query: str) -> list[str]:
    words = [word for word in WORD_RE.findall(query.casefold()) if word not in STOPWORDS and len(word) > 1]
    return list(dict.fromkeys(words))[:24]


def _evidence_units(db, root, rel, terms):
    rows = list(db.execute(
        "SELECT seq,location,text FROM units WHERE root=? AND rel=? ORDER BY seq", (root, rel)
    ))
    ranked = []
    for row in rows:
        lower = row["text"].casefold()
        matched = [term for term in terms if term in lower]
        if matched:
            score = len(matched) + 2 * sum(bool(YEAR_RE.fullmatch(term)) for term in matched)
            ranked.append((score, row["seq"], {
                "location": row["location"],
                "text": row["text"][:900],
                "matched_terms": matched,
            }))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in ranked[:8]]


def named(query: str, *, root=None, limit=200, db_path=None) -> list[dict]:
    """Files whose own name has every word he said, the closest name first and then the newest. `named` is how much of the name he said, up to 100."""
    terms = [t for word in _query_terms(query) for t in re.findall(r"[^\W_]+", word)]
    if not terms:
        return []
    db = _connect(db_path)
    try:
        sql = """SELECT f.root,f.rel,f.name,f.extension,f.size,f.mtime_ns,f.sha256,f.status,f.detail,f.sensitivity
                 FROM file_terms JOIN files f ON f.root=file_terms.root AND f.rel=file_terms.rel WHERE file_terms MATCH ?"""
        args = [" AND ".join("name : " + json.dumps(term[:-1] if len(term) > 3 and term.endswith("s") else term) + "*" for term in terms)]
        if root:
            sql, args = sql + " AND f.root=?", [*args, root]
        rows = db.execute(sql + " ORDER BY length(f.name), f.mtime_ns DESC LIMIT ?", [*args, limit]).fetchall()
    finally:
        db.close()
    out = []
    for row in rows:
        words = [w for w in re.findall(r"[^\W_]+", Path(row["name"]).stem.casefold()) if w not in STOPWORDS]
        out.append({"root": row["root"], "path": row["rel"], "ref": f"{row['root']}:{row['rel']}" + (f"#sha256={row['sha256']}" if row["sha256"] else ""),
                    "extension": row["extension"], "size": row["size"], "sha256": row["sha256"], "status": row["status"], "mtime_ns": row["mtime_ns"],
                    "named": round(100 * min(1, len(terms) / max(1, len(words))), 1), "score": 0, "evidence": "The file's own name matches.", "evidence_units": [],
                    "detail": row["detail"], "sensitivity": row["sensitivity"]})
    return sorted(out, key=lambda c: (-c["named"], -c["mtime_ns"]))


def search(query: str, *, path=None, root=None, limit=20, db_path=None) -> dict:
    db = _connect(db_path)
    try:
        strict, fallback = _fts_query(query)
        match = strict or fallback
        rows = []
        if match:
            sql = """
                SELECT f.root,f.rel,f.name,f.extension,f.size,f.mtime_ns,f.sha256,f.status,f.detail,f.sensitivity,
                       bm25(file_terms) score,
                       snippet(file_terms,4,'[',']',' … ',20) evidence
                FROM file_terms
                JOIN files f ON f.root=file_terms.root AND f.rel=file_terms.rel
                WHERE file_terms MATCH ?
            """
            args = [match]
            if root:
                sql += " AND f.root=?"
                args.append(root)
            sql += " ORDER BY score, f.mtime_ns DESC LIMIT ?"
            args.append(max(1, min(limit, 100)))
            rows = list(db.execute(sql, args))
            if not rows and fallback and fallback != match:
                fallback_args = [fallback, *args[1:]]
                rows = list(db.execute(sql, fallback_args))
        candidates = []
        query_terms = _query_terms(query)
        for word in list(query_terms):
            query_terms.extend(term for term in QUERY_EXPANSIONS.get(word, []) if term not in query_terms)
        for row in rows:
            refs = []
            if row["sha256"]:
                refs.append(f"{row['root']}:{row['rel']}#sha256={row['sha256']}")
            evidence_units = _evidence_units(db, row["root"], row["rel"], query_terms)
            candidates.append({
                "root": row["root"],
                "path": row["rel"],
                "ref": refs[0] if refs else f"{row['root']}:{row['rel']}",
                "extension": row["extension"],
                "size": row["size"],
                "sha256": row["sha256"],
                "status": row["status"],
                "score": round(-float(row["score"]), 3),
                "evidence": row["evidence"] if row["evidence"] else "Path name match only; content not established.",
                "evidence_units": evidence_units,
                "detail": row["detail"],
                "sensitivity": row["sensitivity"],
            })
        totals = dict(
            db.execute(
                """SELECT
                     COUNT(*) total,
                     SUM(status='ok') content_read,
                     SUM(status='metadata') metadata_only,
                     SUM(status='image_only') image_only,
                     SUM(status='unreadable') unreadable
                   FROM files"""
            ).fetchone()
        )
        scan = db.execute("SELECT complete,roots FROM scans ORDER BY id DESC LIMIT 1").fetchone()
        scanned_roots = set(json.loads(scan["roots"])) if scan else set()
        registered_roots = {row["name"] for row in db.execute("SELECT name FROM roots")}
        scope_covered = root in scanned_roots if root else registered_roots == scanned_roots
        scan_complete = bool(scan and scan["complete"] == 1 and scope_covered)
        return {
            "query": query,
            "outcome": "match" if candidates else "no_match",
            "message": (
                f"{len(candidates)} file candidate(s) found."
                if candidates else
                "No indexed path or extracted text matched the request."
            ),
            "candidates": candidates,
            "coverage": {
                **totals,
                "scan_complete": scan_complete,
                "complete": scan_complete and totals["metadata_only"] == 0 and totals["image_only"] == 0
                    and totals["unreadable"] == 0,
                "caveat": (
                    "Path and content candidates are evidence. A file name or year hit does not prove a business fact; "
                    "the LLM or user must verify the cited excerpts and report missing coverage."
                ),
            },
        }
    finally:
        db.close()


def export_catalog(destination: Path, db_path=None) -> dict:
    source = Path(db_path or catalog_path())
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(source))
    try:
        with sqlite3.connect(str(destination)) as out:
            db.backup(out)
        with sqlite3.connect(str(destination)) as out:
            integrity = out.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        db.close()
    if integrity != "ok":
        destination.unlink(missing_ok=True)
        raise CatalogError(f"Exported catalog failed integrity_check: {integrity}")
    return {
        "source": str(source),
        "destination": str(destination),
        "size": destination.stat().st_size,
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "integrity": integrity,
    }
