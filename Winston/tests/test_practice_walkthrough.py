"""Isolated Winston Practice profile, coverage and one-draft dispatcher path."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston.config import Config  # noqa: E402
from winston.practice import Practice  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402
from winston import paths  # noqa: E402

RESULTS = []


def check(name, value):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}")


def main():
    home = Path(tempfile.mkdtemp(prefix="winston-practice-"))
    with patch.dict(os.environ, {
        "WINSTON_HOME": str(home),
        "WINSTON_DRAFTS": str(home / "Drafts"),
        "WINSTON_DEMO_STEP_DELAY": "0",
    }):
        sys.modules["winston.worker"].DEMO_STEP_DELAY = 0
        cfg = Config()
        worker = Worker(cfg)
        app = App(cfg, worker)
        practice = Practice(cfg, worker)
        status = practice.status()
        root = Path(status["fixture_root"])
        check("fresh practice profile is isolated and seeds synthetic Antonio",
              root.is_dir() and "Antonio Sample" in (root / "Owners register.csv").read_text()
              and paths.config_file().parent == home)
        coverage = json.loads((ROOT / "winston" / "ui" / "Practice" / "coverage.json").read_text())
        check("coverage inventory contains all 61 tools and 26 release handlers",
              coverage["baseline"] == {"total": 61, "registered": 26}
              and len([row for row in coverage["rows"] if row["catalog_status"] != "ui_or_hardware"]) == 61)
        check("unmatched and UI-only entries remain visibly inventoried",
              len(coverage["rows"]) > 52
              and any(row["name"] == "voice" and row["status"] == "proposed" for row in coverage["rows"]))
        worker.start()
        port = app.serve()
        try:
            practice.select("files-email")
            first = practice.run("files-email", "practice-once")
            second = practice.run("files-email", "practice-once")
            deadline = time.time() + 15
            job = None
            while time.time() < deadline:
                job = worker.store.get(first["result"]["job_id"])
                if job and job["status"] in ("completed", "partial", "failed", "rejected"):
                    break
                time.sleep(.15)
            drafts = list(Path(cfg.get("drafts_dir")).rglob("*.eml"))
            check("centre-piece runs through the worker dispatcher once and prepares one unsent local draft",
                  job and job["status"] == "completed" and first["result"]["job_id"] == second["result"]["job_id"]
                  and len(drafts) == 1)
            resumed = Practice(cfg, worker).status()
            check("scenario progress and attempt survive a new Practice instance",
                  resumed["current"] == 2 and resumed["attempts"]["files-email"]["job_id"] == job["id"])
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/Practice/practice.html", timeout=5
            ) as response:
                page = response.read().decode("utf-8")
            check("packaged practice route has start, resume, choose and details controls",
                  "Start walkthrough" in page and "Resume" in page and "Choose a test" in page
                  and "Show details" in page)
        finally:
            app.server.shutdown()
            worker.stop()
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
