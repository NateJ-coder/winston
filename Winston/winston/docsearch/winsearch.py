"""Windows Search (SystemIndex) via the OLE DB provider Search.CollatorDSO.

Used to (1) report whether an approved folder is covered by the Windows index,
(2) enumerate indexed files with size/date cheaply, and (3) get full-text hits
from Windows' own filters. Winston's own cache remains the fallback and the
source of page/cell locations.
"""
from __future__ import annotations

import time
from pathlib import Path

EXTS = (".pdf", ".docx", ".xlsx")


def _connect():
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    conn = win32com.client.Dispatch("ADODB.Connection")
    conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
    return conn


def _scope(root: Path) -> str:
    return "file:" + str(root).replace("\\", "/")


def _q(s: str) -> str:
    return s.replace("'", "''")


def _rows(conn, sql):
    rs = conn.Execute(sql)[0]
    out = []
    while not rs.EOF:
        out.append(tuple(rs.Fields.Item(i).Value for i in range(rs.Fields.Count)))
        rs.MoveNext()
    rs.Close()
    return out


def indexed_files(root: Path):
    """Paths Windows Search has indexed under root (supported types). None if unavailable."""
    try:
        conn = _connect()
        ext = " OR ".join(f"System.FileExtension = '{e}'" for e in EXTS)
        rows = _rows(conn, f"SELECT System.ItemPathDisplay FROM SystemIndex "
                           f"WHERE SCOPE='{_q(_scope(root))}' AND ({ext})")
        conn.Close()
        return {str(Path(r[0])) for r in rows}
    except Exception:
        return None


def fulltext_hits(root: Path, terms: list[str]):
    """Files under root whose indexed content/properties contain any of the terms."""
    terms = [t for t in terms if t.isalnum() and len(t) > 2][:8]
    if not terms:
        return set()
    try:
        conn = _connect()
        cond = " OR ".join(f"\"{_q(t)}\"" for t in terms)
        rows = _rows(conn, f"SELECT System.ItemPathDisplay FROM SystemIndex "
                           f"WHERE SCOPE='{_q(_scope(root))}' AND CONTAINS(*, '{cond}')")
        conn.Close()
        return {str(Path(r[0])) for r in rows}
    except Exception:
        return None


def coverage(root: Path, on_disk: list[Path]):
    """Describe how much of root Windows Search covers right now."""
    t0 = time.time()
    idx = indexed_files(root)
    ms = int((time.time() - t0) * 1000)
    disk = {str(p) for p in on_disk}
    if idx is None:
        return {"available": False, "state": "Windows Search unavailable", "indexed": 0, "on_disk": len(disk)}
    hit = len(idx & disk)
    if hit == 0:
        state = "not indexed — using Winston's own cache"
    elif hit < len(disk):
        state = f"partly indexed ({hit}/{len(disk)}) — Winston's cache covers the rest"
    else:
        state = "indexed by Windows Search"
    return {"available": True, "state": state, "indexed": hit, "on_disk": len(disk), "query_ms": ms}
