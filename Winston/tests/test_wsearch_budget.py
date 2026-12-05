"""Windows Search wait budget, cooldown and recovery (winston.docsearch.winsearch).

FAKE provider (checks 1-5): winsearch._connect is replaced by a stand-in for Search.CollatorDSO that
honours CommandTimeout like the real one (sleeps, then raises QUERY_E_TIMEDOUT), or answers quickly.
REAL provider (check 6): the machine's own Windows Search, only to show that repeated budgeted
queries leave no extra threads, handles or open connections. Indexing settings are not touched.
Synthetic documents in a temporary WINSTON_HOME.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="winston-wsearch-"))
os.environ["WINSTON_HOME"] = str(TMP / "home")
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from docsearch_fixtures import build  # noqa: E402

from winston import docsearch  # noqa: E402
from winston.docsearch import winsearch as ws  # noqa: E402

GENESIS = "Find the files that explain how we calculated the Genesis COJ bills in 2022 and 2023."
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


class FakeError(Exception):
    def __init__(self, hr):
        super().__init__(-2147352567, "Exception occurred.", (0, None, None, None, 0, hr), None)


class Fake:
    mode = "slow"          # slow: times out at CommandTimeout; healthy: answers; lag: answers after `lag` s
    lag = 0.0
    opened = closed = executes = 0


class FakeRS:
    EOF = True

    def Close(self):
        pass


class FakeConn:
    def __init__(self, timeout_s):
        self.timeout = timeout_s
        Fake.opened += 1

    def Execute(self, sql):
        Fake.executes += 1
        if Fake.mode == "slow":
            time.sleep(self.timeout)
            raise FakeError(-2147215865)            # 0x80041607 QUERY_E_TIMEDOUT
        if Fake.mode == "lag":
            if Fake.lag >= self.timeout:
                time.sleep(self.timeout)
                raise FakeError(-2147215865)
            time.sleep(Fake.lag)
        return (FakeRS(),)

    def Close(self):
        Fake.closed += 1


def search(root="work-documents"):
    t = time.monotonic()
    r = docsearch.search(GENESIS, root)
    return r, time.monotonic() - t


def main():
    files = build(TMP / "files")
    docsearch.register_root("work-documents", str(files))
    clean = TMP / "clean"
    shutil.copytree(files, clean)
    (clean / "Scans" / "Scan_0042.pdf").unlink()          # every remaining document is readable
    docsearch.register_root("clean-documents", str(clean))
    real_connect = ws._connect
    ws._connect = FakeConn
    docsearch.search(GENESIS, "work-documents")            # warm Winston's own index (not part of timings)
    docsearch.search(GENESIS, "clean-documents")
    ws.reset_provider_state()

    # 1 slow provider: one bounded wait, immediate fallback, coverage from Winston's own checks
    Fake.mode = "slow"
    n0 = Fake.executes
    r, total = search()
    w = r["windows_search"]
    c = r["coverage"]
    check("slow provider: wait capped at the 2 s budget, then Winston's index used",
          1.9 <= w["waited_ms"] / 1000 <= 2.2 and w["fallback"] and Fake.executes - n0 == 1,
          f"provider wait {w['waited_ms']} ms, total {total:.2f}s, calls {[(x['op'], x['outcome']) for x in w['calls']]}")
    check("coverage is independent of the provider: unreadable scan still reported",
          not c["complete"] and c["unreadable"] == 1 and c["deferred"] == 0 and r["outcome"] in ("match", "ambiguous"),
          c["summary"])
    check("folder state says Windows Search was not used and why",
          "not used" in r["folders"][0]["windows_search"] and "cooling down" in r["folders"][0]["windows_search"],
          r["folders"][0]["windows_search"])

    # 2 second search during cooldown: provider not touched, no wait
    n0 = Fake.executes
    r2, total2 = search("clean-documents")
    w2 = r2["windows_search"]
    check("second search during cooldown: no provider call, 0 ms wait",
          Fake.executes == n0 and w2["waited_ms"] == 0 and w2["calls"][0]["outcome"] == "skipped_cooldown",
          f"total {total2:.2f}s")
    check("all documents readable: coverage COMPLETE even though Windows Search was unavailable",
          r2["coverage"]["complete"] and r2["coverage"]["unreadable"] == 0, r2["coverage"]["summary"])

    # 3 recovery: after the cooldown one probe runs; healthy provider is used again
    ws.COOLDOWN = 1.0
    ws._down_until = time.monotonic() + 1.0
    Fake.mode = "healthy"
    n0 = Fake.executes
    r3, _ = search("clean-documents")
    check("still cooling down: skipped", Fake.executes == n0 and r3["windows_search"]["waited_ms"] == 0)
    time.sleep(1.1)
    r4, total4 = search("clean-documents")
    w4 = r4["windows_search"]
    outs = [x["outcome"] for x in w4["calls"]]
    check("after cooldown: probe succeeds and the provider is used again",
          outs[0] == "ok_probe" and w4["used"] and ws.provider_state() == "available", f"calls {outs}")
    r5, _ = search("clean-documents")
    check("next search uses the provider normally (no probe)",
          [x["outcome"] for x in r5["windows_search"]["calls"]][0] == "ok", ws.provider_state())
    # a failed probe re-arms the cooldown
    ws._down_until, ws._down_reason = time.monotonic() - 1, "earlier timeout"
    Fake.mode = "slow"
    r6, _ = search("clean-documents")
    check("failed probe re-arms the cooldown", r6["windows_search"]["calls"][0]["outcome"] == "timeout_probe"
          and ws.provider_state().startswith("cooling down"), ws.provider_state())

    # 4 budget is shared across coverage, full-text and folders in one search
    ws.reset_provider_state()
    ws.COOLDOWN = 300.0
    Fake.mode, Fake.lag = "lag", 1.4
    os.environ["WINSTON_SEARCH_LARGE_ROOT"] = "1"
    docsearch.LARGE_ROOT = 1                                # make full-text queries happen
    t = time.monotonic()
    r7 = docsearch.search(GENESIS)                          # both registered folders
    total7 = time.monotonic() - t
    w7 = r7["windows_search"]
    check("one search over two folders: total provider wait stays within the budget",
          w7["waited_ms"] <= 2100 and any(c["outcome"] == "skipped_budget" for c in w7["calls"]),
          f"provider wait {w7['waited_ms']} ms, total {total7:.2f}s, calls {[(c['op'], c['outcome'], c['ms']) for c in w7['calls']]}")
    docsearch.LARGE_ROOT = 500

    # 5 repeated searches with a slow provider: nothing accumulates
    ws.reset_provider_state()
    ws.COOLDOWN = 0.0                                       # worst case: every search waits on the provider
    Fake.mode = "slow"
    threads0, open0 = threading.active_count(), Fake.opened - Fake.closed
    for _ in range(5):
        search("clean-documents")
    check("5 slow searches: no extra threads, every fake connection closed",
          threading.active_count() == threads0 and Fake.opened - Fake.closed == open0,
          f"threads {threads0}->{threading.active_count()}, open connections {Fake.opened - Fake.closed}")

    # 6 real provider, repeated budgeted queries
    ws._connect = real_connect
    ws.reset_provider_state()
    ws.COOLDOWN = 0.0
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.GetProcessHandleCount.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    h = k32.GetCurrentProcess()

    def handle_count():
        n = wintypes.DWORD()
        assert k32.GetProcessHandleCount(h, ctypes.byref(n))
        return n.value
    handles = []
    waits = []
    for _ in range(6):
        ws.reset_provider_state()
        r, total = search("clean-documents")
        waits.append((r["windows_search"]["waited_ms"], [c["outcome"] for c in r["windows_search"]["calls"]],
                      round(total, 2)))
        handles.append(handle_count())
    check("real provider: each search waits at most the budget",
          all(w[0] <= 2200 for w in waits), f"(provider ms, calls, total s): {waits}")
    check("real provider: handle count and threads stable across repeated queries",
          min(handles) > 0 and max(handles[1:]) - min(handles[1:]) <= 4 and threading.active_count() == threads0,
          f"handles {handles}, threads {threading.active_count()}")

    passed = sum(ok for _, ok, _ in RESULTS)
    print(json.dumps({"passed": passed, "total": len(RESULTS)}))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
