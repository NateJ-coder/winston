"""Persistent, isolated guide over Winston's normal local demo dispatcher."""
from __future__ import annotations

import csv
import json
import os
import tempfile
import time
from pathlib import Path

from .fixtures import create_sample_folder


SCENARIOS = [
    {
        "id": "welcome-preferences", "title": "A. Welcome and preferences",
        "say": "Complete Welcome in this fresh practice profile.",
        "expect": "Choices survive Finish and relaunch; the real Craige profile remains untouched.",
        "next": "Open Welcome, make one choice in each available step, skip physical-only parts, then Finish.",
        "entry": "welcome",
    },
    {
        "id": "microsoft-signin", "title": "B. Microsoft sign-in",
        "say": "Use Microsoft 365 to connect the matching primary mailbox.",
        "expect": "Real sign-in is private; fixtures cover wrong identity, cancellation, empty inbox and recovery.",
        "next": "Choose Basic Outlook indexing. Live sign-in stays pending until the person is present.",
        "entry": "microsoft365",
    },
    {
        "id": "files-email", "title": "C. Files to unsent email",
        "say": "Find the Azores financials and draft an email to Antonio with the report attached.",
        "expect": "Winston asks for a year. Only 2022 selects the final synthetic PDF and creates one local .eml.",
        "next": "Choose “Only 2022”, then run the deterministic direct-tool test.",
        "entry": "worker",
        "kind": "azores_financials_draft",
        "params": {
            "building": "Azores", "unit": "3", "years": [2022],
            "root_id": "practice", "owner_register": "Owners register.csv",
        },
    },
    {
        "id": "documents-context", "title": "D. Documents and context",
        "say": "Search the approved practice folder for the 2022 Azores final statement.",
        "expect": "A typed filepath search reports the final document, decoy exclusions and coverage.",
        "next": "Run the deterministic search, then open details for implementation and evidence.",
        "entry": "worker",
        "kind": "filepath_search",
        "params": {"query": "Azores 2022 Unit 3 final", "folder": "practice", "limit": 10},
    },
    {
        "id": "touch-screen", "title": "E. Touch, screen and troubleshooting",
        "say": "Try the four fixed gestures, then select only the synthetic figure.",
        "expect": "Practice consumes gestures; real triple tap is one screen selection and hold only asks for meeting confirmation.",
        "next": "Use the fixed-control tutorial. Physical capture and taps remain for the person at the desk.",
        "entry": "ui",
    },
    {
        "id": "desk-everything", "title": "F. Everything else",
        "say": "Open Today, Tasks, a briefing, Lookup and Activity.",
        "expect": "Navigation, Done/Later/Undo and cited return work; unavailable audio/provider paths stay explicit.",
        "next": "Choose a screen from this scenario and mark what you physically observed.",
        "entry": "ui",
    },
]


class Practice:
    def __init__(self, cfg, worker):
        self.cfg = cfg
        self.worker = worker
        from . import paths
        self.root = paths.data_dir() / "practice"
        self.state_file = self.root / "state.json"
        self.root.mkdir(parents=True, exist_ok=True)

    def _state(self):
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": 1, "current": 0, "observations": {}, "attempts": {}, "updated": 0}

    def _save(self, state):
        state["updated"] = time.time()
        fd, name = tempfile.mkstemp(prefix=".practice-", suffix=".part", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(state, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.state_file)
        finally:
            try:
                os.unlink(name)
            except FileNotFoundError:
                pass

    def ensure_fixtures(self):
        root = self.cfg.get("roots").get("practice")
        if root and Path(root["path"]).is_dir():
            return Path(root["path"])
        folder = create_sample_folder(self.root)
        register = folder / "Owners register.csv"
        rows = list(csv.DictReader(register.open(newline="", encoding="utf-8")))
        for row in rows:
            if row["unit"] == "3" and not row["owned_to"]:
                row["owner_name"] = "Antonio Sample (synthetic)"
                row["owner_email"] = "antonio.sample@example.invalid"
        with register.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        self.cfg.set_root("practice", "Winston Practice - Azores", str(folder))
        self.worker.event("Winston Practice synthetic Azores folder is ready")
        return folder

    def status(self):
        state = self._state()
        root = self.ensure_fixtures()
        return {
            "scenarios": SCENARIOS,
            "current": int(state.get("current", 0)),
            "observations": state.get("observations", {}),
            "attempts": state.get("attempts", {}),
            "updated": state.get("updated", 0),
            "fixture_root": str(root),
            "profile": str(self.root),
            "mode": self.cfg.get("mode"),
            "natural_language": {
                "available": False,
                "message": "No validated live conversation router. The deterministic dispatcher path is available.",
            },
        }

    def select(self, scenario_id):
        state = self._state()
        ids = [item["id"] for item in SCENARIOS]
        if scenario_id not in ids:
            raise ValueError("Unknown practice scenario")
        state["current"] = ids.index(scenario_id)
        self._save(state)
        return self.status()

    def observe(self, scenario_id, observation="", outcome=""):
        if scenario_id not in {item["id"] for item in SCENARIOS}:
            raise ValueError("Unknown practice scenario")
        state = self._state()
        state["observations"][scenario_id] = {
            "observation": str(observation or "")[:2000],
            "outcome": str(outcome or "")[:80],
            "at": time.time(),
        }
        self._save(state)
        return self.status()

    def run(self, scenario_id, request_id=""):
        self.ensure_fixtures()
        scenario = next((item for item in SCENARIOS if item["id"] == scenario_id), None)
        if not scenario:
            raise ValueError("Unknown practice scenario")
        if not scenario.get("kind"):
            return self.status() | {
                "result": {"state": "physical_or_ui", "message": "This scenario is exercised through the normal packaged UI."}
            }
        if self.cfg.get("mode") != "demo":
            raise ValueError("Practice tool runs require the isolated demo mode; live workers are not exposed here")
        request = str(request_id or f"practice-{scenario_id}-{time.time_ns()}")
        job_id, new = self.worker.sim.submit(request, scenario["kind"], dict(scenario["params"]))
        self.worker.wake.set()
        state = self._state()
        state["attempts"][scenario_id] = {
            "request_id": request, "job_id": job_id, "new": new, "path": "direct_dispatcher",
            "at": time.time(),
        }
        self._save(state)
        return self.status() | {
            "result": {"state": "queued", "job_id": job_id, "new": new, "path": "direct_dispatcher"}
        }

