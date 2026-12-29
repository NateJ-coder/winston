"""Windows Search (SystemIndex) via the OLE DB provider Search.CollatorDSO.

Used to (1) report whether an approved folder is covered by the Windows index,
(2) enumerate indexed files with size/date cheaply, and (3) get full-text hits
from Windows' own filters. Winston's own cache remains the fallback and the
source of page/cell locations.
"""
from __future__ import annotations

import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

EXTS = (".pdf", ".docx", ".xlsx")

# Windows Search is optional: it only orders reading in large folders and reports index state.
# Each user search may wait on it for at most BUDGET seconds in total (coverage checks, full-text
# queries and all folders together). After a timeout or error the provider is skipped for COOLDOWN
# seconds in this process; the first query after that is a probe, so a recovered index is used again.
BUDGET = float(os.environ.get("WINSTON_WSEARCH_BUDGET", "2"))
COOLDOWN = float(os.environ.get("WINSTON_WSEARCH_COOLDOWN", "300"))

_lock = threading.Lock()
_down_until = 0.0         # time.monotonic() until which the provider is skipped
_down_reason = ""
_probing = False          # one query at a time may test the provider after a cooldown
_local = threading.local()


class Budget:
    """Provider wait allowed for one user search, and what happened to each query."""

    def __init__(self, total=None):
        self.total = BUDGET if total is None else float(total)
        self.waited = 0.0
        self.calls = []

    def remaining(self):
        return self.total - self.waited

    def summary(self):
        skipped = [c["outcome"] for c in self.calls if not c["outcome"].startswith("ok")]
        return {"budget_s": self.total, "waited_ms": int(self.waited * 1000), "calls": self.calls,
                "state": provider_state(), "used": any(c["outcome"].startswith("ok") for c in self.calls),
                "fallback": bool(skipped)}


@contextmanager
def search_budget(total=None):
    """Give every Windows Search query made by this thread during one user search a shared budget."""
    b = Budget(total)
    prev = getattr(_local, "budget", None)
    _local.budget = b
    try:
        yield b
    finally:
        _local.budget = prev


def provider_state():
    with _lock:
        left = _down_until - time.monotonic()
        if left > 0:
            return f"cooling down for {int(left)}s after: {_down_reason}"
        return "probe allowed" if _down_reason else "available"


def reset_provider_state():
    global _down_until, _down_reason, _probing
    with _lock:
        _down_until, _down_reason, _probing = 0.0, "", False


def _connect(timeout_s):
    import win32com.client
    conn = win32com.client.Dispatch("ADODB.Connection")
    conn.ConnectionTimeout = timeout_s
    conn.CommandTimeout = timeout_s          # honoured by Search.CollatorDSO (QUERY_E_TIMEDOUT)
    conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
    return conn


def _scope(root: Path) -> str:
    return "file:" + str(root).replace("\\", "/")


def _q(s: str) -> str:
    return s.replace("'", "''")


def _rows(conn, sql):
    rs = conn.Execute(sql)[0]
    out = []
    try:
        while not rs.EOF:
            out.append(tuple(rs.Fields.Item(i).Value for i in range(rs.Fields.Count)))
            rs.MoveNext()
    finally:
        rs.Close()
    return out


def _describe(e):
    hr = None
    try:
        hr = e.args[2][5] if e.args[2] else e.args[0]
    except (AttributeError, IndexError, TypeError):
        pass
    if hr is not None and (hr & 0xFFFFFFFF) == 0x80041607:
        return "timeout", "Windows Search timed out (QUERY_E_TIMEDOUT)"
    return "error", f"Windows Search error: {type(e).__name__}"


def _query(op, sql):
    """Run one SystemIndex query inside the current budget. None means 'use Winston's own index'."""
    global _down_until, _down_reason, _probing
    b = getattr(_local, "budget", None) or Budget()
    with _lock:
        now = time.monotonic()
        if now < _down_until:
            b.calls.append({"op": op, "outcome": "skipped_cooldown", "ms": 0})
            return None
        if _probing:
            b.calls.append({"op": op, "outcome": "skipped_probe_running", "ms": 0})
            return None
        timeout_s = int(b.remaining())         # whole seconds (ADO); never rounds up past the budget
        if timeout_s < 1:
            b.calls.append({"op": op, "outcome": "skipped_budget", "ms": 0})
            return None
        probe = bool(_down_reason)
        _probing = probe
    t0 = time.monotonic()
    conn = None
    outcome, reason, rows = "ok", "", None
    import pythoncom
    pythoncom.CoInitialize()
    try:
        conn = _connect(timeout_s)
        rows = _rows(conn, sql)
    except Exception as e:
        outcome, reason = _describe(e)
    finally:
        if conn is not None:
            try:
                conn.Close()
            except Exception:
                pass
        conn = None
        pythoncom.CoUninitialize()
        spent = time.monotonic() - t0
        b.waited += spent
        with _lock:
            _probing = False if probe else _probing
            if outcome == "ok":
                _down_until, _down_reason = 0.0, ""
            else:
                _down_until, _down_reason = time.monotonic() + COOLDOWN, reason
        b.calls.append({"op": op, "outcome": outcome + ("_probe" if probe else ""), "ms": int(spent * 1000),
                        "timeout_s": timeout_s})
    return rows


def indexed_files(root: Path):
    """Paths Windows Search has indexed under root (supported types). None if unavailable or skipped."""
    ext = " OR ".join(f"System.FileExtension = '{e}'" for e in EXTS)
    rows = _query("coverage", f"SELECT System.ItemPathDisplay FROM SystemIndex "
                              f"WHERE SCOPE='{_q(_scope(root))}' AND ({ext})")
    return None if rows is None else {str(Path(r[0])) for r in rows}


def name_hits(place: Path, starts: list[str], limit: int = 200):
    """Files under `place` whose own name has a word starting with each of `starts`, newest first. None when Windows can't say.
    On his PC this took a tenth of a second over 400,000 files (29 December)."""
    starts = [s for s in starts if re.fullmatch(r"[^\W_]+", s)]
    if not starts:
        return None
    words = " AND ".join(f'"{s}*"' for s in starts)
    rows = _query("name_hits", f"SELECT TOP {int(limit)} System.ItemPathDisplay FROM SystemIndex WHERE SCOPE='{_q(_scope(place))}' "
                               f"AND CONTAINS(System.FileName,'{_q(words)}') ORDER BY System.DateModified DESC")
    return None if rows is None else [r[0] for r in rows if r[0]]


def fulltext_hits(root: Path, terms: list[str], limit: int | None = None):
    """Files under root whose indexed content/properties contain any of the terms. None if unavailable."""
    terms = [t for t in terms if t.isalnum() and len(t) > 2][:8]
    if not terms:
        return set()
    if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100):
        raise ValueError("Windows Search limit must be between 1 and 100")
    cond = " OR ".join(f"\"{_q(t)}\"" for t in terms)
    top = f"TOP {limit} " if limit is not None else ""
    rows = _query("fulltext", f"SELECT {top}System.ItemPathDisplay FROM SystemIndex "
                              f"WHERE SCOPE='{_q(_scope(root))}' AND CONTAINS(*, '{cond}')")
    return None if rows is None else {str(Path(r[0])) for r in rows}


def coverage(root: Path, on_disk: list[Path]):
    """Describe how much of root Windows Search covers right now."""
    t0 = time.time()
    idx = indexed_files(root)
    ms = int((time.time() - t0) * 1000)
    disk = {str(p) for p in on_disk}
    if idx is None:
        return {"available": False, "indexed": 0, "on_disk": len(disk), "query_ms": ms,
                "state": "Windows Search not used (" + provider_state() + ") — using Winston's own index"}
    hit = len(idx & disk)
    if hit == 0:
        state = "not indexed — using Winston's own cache"
    elif hit < len(disk):
        state = f"partly indexed ({hit}/{len(disk)}) — Winston's cache covers the rest"
    else:
        state = "indexed by Windows Search"
    return {"available": True, "state": state, "indexed": hit, "on_disk": len(disk), "query_ms": ms}
