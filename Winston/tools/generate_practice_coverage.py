"""Generate the 52-row practice coverage inventory from the authoritative catalog."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "core" / "winston_core" / "toollibrary.py"
OUT = ROOT / "Winston" / "winston" / "ui" / "Practice" / "coverage.json"
spec = importlib.util.spec_from_file_location("winston_toollibrary", CORE)
library = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = library
spec.loader.exec_module(library)

sys.path.insert(0, str(ROOT / "pi"))
from winston_jobs import RELEASE_TOOLS

LIVE = set(RELEASE_TOOLS)
ALIASES = {
    "screen_select": ["screen_observe", "screen_describe_latest"],
    "lookup": ["Lookup UI"],
    "azores_financials_draft": ["file search + PDF merge + draft"],
}
HARDWARE = [
    {"name": "Windows microphone routing", "group": "Hardware", "status": "live_ui",
     "entry_point": "Setup/Welcome microphone meter", "target": "Windows", "prerequisite": "Signed-in desktop",
     "expected": "Stable endpoint, meter, stop and follow/pin recovery"},
    {"name": "Pi speaker/TTS", "group": "Hardware", "status": "blocked",
     "entry_point": "Voice preview / briefing", "target": "Pi", "prerequisite": "Provider voice catalogue and speaker",
     "expected": "Bounded preview plays through configured output"},
    {"name": "Fixed touch gestures", "group": "Hardware", "status": "live_ui",
     "entry_point": "Physical pad / practice tutorial", "target": "Pi -> Windows", "prerequisite": "Active sensor and enrolled worker",
     "expected": "One/two/three/hold resolve once and practice runs no action"},
    {"name": "USB face verification", "group": "Hardware", "status": "available",
     "entry_point": "Welcome face or touch wake", "target": "Pi", "prerequisite": "Opt-in consent and profile",
     "expected": "Structured result and released camera"},
    {"name": "Voiceprint enrollment", "group": "Hardware", "status": "unimplemented",
     "entry_point": "Welcome voice recognition", "target": "Windows/Pi", "prerequisite": "Local verification backend",
     "expected": "Private enrollment result"},
    {"name": "Meeting recording", "group": "Hardware", "status": "blocked",
     "entry_point": "Hold -> confirmation", "target": "Windows/Pi", "prerequisite": "Callable transcription backend",
     "expected": "No capture before separate affirmative answer"},
]

rows = []
for tool in library.TOOLS:
    registered = tool.name in LIVE
    rows.append({
        "name": tool.name,
        "group": tool.group,
        "catalog_status": tool.status,
        "status": "registered" if registered else tool.status,
        "entry_point": "Pi typed call / local practice demo" if registered else "not enabled",
        "target": tool.runs_on,
        "prerequisite": f"{tool.approval} approval" if tool.approval != "none" else "typed inputs",
        "test_case": tool.say,
        "expected": tool.does,
        "actual": (
            "Present in worker JOB_KINDS and release dispatcher."
            if registered else f"Present in catalog as {tool.status}; returns unavailable through release call."
        ),
        "remaining": (
            "Physical/signed-in acceptance where applicable"
            if registered else "Implement or keep explicitly unavailable"
        ),
        "aliases": ALIASES.get(tool.name, []),
        "approval": tool.approval,
        "required_inputs": [key for key, value in tool.inputs.items() if value.required],
        "code": tool.code,
    })
for item in HARDWARE:
    rows.append({
        **item, "catalog_status": "ui_or_hardware", "test_case": item["entry_point"],
        "actual": "Evidence is recorded in the release checkpoint; see remaining check.",
        "remaining": "Physical, provider or signed-in check", "aliases": [], "approval": "explicit",
        "code": "",
    })

data = {
    "baseline": {"total": len(library.TOOLS), "registered": len(LIVE)},
    "rows": rows,
    "aliases": ALIASES,
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(data, indent=2), encoding="utf-8")
print(f"Wrote {OUT}: {len(rows)} rows ({len(library.TOOLS)} tools + {len(HARDWARE)} UI/hardware)")
