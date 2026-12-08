"""Makes sample-days.js: a quiet day and a very busy one, all invented, ranked by the real priority rules.

    python "desk/Today UI/make_sample.py"

It uses temporary stores and only reads the rules in core/winston_core/priorities.py.
"""
import json
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parents[1] / "core"))

from winston_core.casememory import LOCAL_TZ, CaseMemory  # noqa: E402
from winston_core.priorities import brief  # noqa: E402
from winston_core.tasks import Tasks  # noqa: E402

NOW = datetime(2026, 12, 7, 8, 0, tzinfo=LOCAL_TZ)        # a Monday

# text, due in days (None: no date), asked how many days ago, asked by, waiting on
QUIET = [
    ("Send the signed lease to the new tenant", 1, 1, "Priya Naidoo", None),
    ("Choose a paint colour for the entrance hall", 16, 1, "Trustees", None),
    ("Choose new chairs for the clubhouse", 40, 1, None, None),
]
BUSY = [
    ("Reply to the attorney about the boundary wall", 1, 4, "Dana Mokoena", None),
    ("Approve the plumber's quote for unit 7", 0, 2, "Sam Botha", None),
    ("Send the owners their annual statements", 0, 6, "Alex Lin", None),
    ("Sign the insurance renewal", 0, 3, "Broker", None),
    ("Pay the security company's invoice", -2, 9, "Accounts", None),
    ("Confirm the date for the annual meeting", 2, 2, "Trustees", None),
    ("Answer unit 12 about the parking bay", 2, 5, "Unit 12", None),
    ("Check the levy increase letter before it goes out", 2, 1, "Accounts", None),
    ("Get a second quote for the gate motor", 3, 2, None, None),
    ("Send the gardener next month's schedule", 4, 1, None, None),
    ("Review the cleaning contract", 5, 3, "Trustees", None),
    ("Update the contact list for block B", 5, 2, None, None),
    ("Send photos of the damaged paving", 6, 1, "Insurer", None),
    ("Write the December newsletter", 6, 2, None, None),
    ("Arrange keys for the new tenant in unit 3", 7, 1, "Priya Naidoo", None),
    ("Book the lift inspection", 7, 4, None, None),
    ("Check the pool chemicals order", 9, 1, None, None),
    ("Plan the January site visits", 12, 2, None, None),
    ("Replace the notice board", 14, 5, "Trustees", None),
    ("Ask about solar panels for the clubhouse", 18, 2, "Unit 9", None),
    ("Compare internet providers for the office", 20, 1, None, None),
    ("Order new visitor parking signs", 21, 1, None, None),
    ("Archive last year's minutes", None, 2, None, None),
    ("Tidy the shared contacts", None, 1, None, None),
    ("Find the old building plans", None, 2, "Architect", None),
    ("Choose a supplier for LED lights", None, 1, None, None),
    ("Collect feedback on the new intercom", None, 2, None, None),
    ("Label the spare keys", None, 1, None, None),
    ("Geyser claim for unit 4", 3, 8, "Unit 4", "the insurer"),
    ("Water meter readings for November", 2, 4, None, "the meter company"),
    ("Roof repair report", 6, 7, "Trustees", "the contractor"),
    ("New gate remote for unit 15", None, 3, "Unit 15", "the supplier"),
    ("Corrected electricity account", 5, 10, None, "the council"),
]
UNSURE = [("Send Helena the old parking plan", 12), ("Call back about the fence", 20), ("Update the emergency numbers", 30)]
URGENT = ("Burst pipe at unit 7", 0, 0, "Unit 7", None)


def ranked(rows, unsure=()):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tasks, memory = Tasks(Path(tmp) / "tasks.db"), CaseMemory(Path(tmp) / "cases.db")
        for n, (text, due, ago, who, waiting) in enumerate(rows, 1):
            asked = (NOW - timedelta(days=ago)).isoformat()
            tasks.add(f"t{n}", text, source="Invented", asked_at=asked, asked_by=who,
                      due_at=None if due is None else (NOW + timedelta(days=due)).date().isoformat())
            if waiting:
                tasks.set_status(f"t{n}", "waiting", NOW.isoformat(), "Asked", waiting_on=waiting)
        for n, (text, ago) in enumerate(unsure, 1):
            tasks.add(f"u{n}", text, source="Old email", asked_at=(NOW - timedelta(days=ago)).isoformat(), confirmed=False)
        result = brief(memory, tasks, NOW, limit=3)
        tasks.close(), memory.close()
    return result | {"sources_behind": [], "sources_missing": []}      # as if everything were connected


days = {
    "quiet": {
        "brief": ranked(QUIET),
        "events": [{"day": 0, "at": "14:00", "text": "Coffee with Maya", "where": "The Greenhouse"},
                   {"day": 1, "at": "09:30", "text": "Site visit", "where": "Block B"}],
        "mail": [{"who": "Priya Naidoo", "about": "The lease", "gist": "She's ready to move in and needs the signed copy.", "answer": True},
                 {"who": "Garden centre", "about": "Summer plants", "gist": "Their December catalogue.", "answer": False}],
        "done": ["Booked the window cleaner"],
        "suggestion": "It's a quiet day. Shall I find the lease so it's ready to send?",
    },
    "busy": {
        "brief": ranked(BUSY, UNSURE),
        "events": [{"day": 0, "at": "10:00", "text": "Site visit with the plumber", "where": "Unit 7"},
                   {"day": 0, "at": "11:30", "text": "Call with the insurer", "where": "Phone"},
                   {"day": 0, "at": "14:00", "text": "Trustees' meeting", "where": "Clubhouse"},
                   {"day": 0, "at": "16:00", "text": "Interview a new cleaner", "where": "Office"},
                   {"day": 1, "at": "09:00", "text": "Accounts review", "where": "Office"},
                   {"day": 1, "at": "13:00", "text": "Lift inspection", "where": "Block A"}],
        "mail": [{"who": w, "about": a, "gist": g, "answer": n < 5} for n, (w, a, g) in enumerate([
            ("Dana Mokoena", "Boundary wall", "The attorney needs your answer by tomorrow."),
            ("Sam Botha", "Quote for unit 7", "The plumber can start today if you approve."),
            ("Alex Lin", "Annual statements", "Asks when the owners will get them."),
            ("Unit 12", "Parking bay", "Someone keeps parking in their bay."),
            ("Broker", "Insurance renewal", "Needs your signature today."),
            ("Helena Moore", "Paving photos", "Sent three more photos."),
            ("Council", "Planned maintenance", "Water off for two hours next Tuesday."),
            ("Gate company", "Service report", "Everything passed."),
            ("Trustees", "Meeting agenda", "The final version."),
            ("Pool service", "Monthly visit", "Done on Friday."),
            ("Oliver Park", "Friday supper", "Same place, same time."),
            ("Office supplies", "Your order", "Arriving on Wednesday.")])],
        "done": ["Sent the meeting agenda", "Booked the electrician", "Answered unit 2 about the noise", "Filed the November invoices"],
        "suggestion": "Your call with the insurer is at 11:30. Shall I find the geyser claim for you?",
    },
}
days["urgent"] = ranked([URGENT])["first"][0] | {"id": "urgent"}

(HERE / "sample-days.js").write_text(
    "// Made by make_sample.py. Everything here is invented.\n"
    f"const SAMPLE_DAYS = {json.dumps(days, indent=1, ensure_ascii=False)};\n", encoding="utf-8", newline="\n")
for name in ("quiet", "busy"):
    b = days[name]["brief"]
    print(name, len(b["first"]) + len(b["more"]), "tasks")
    for i in (b["first"] + b["more"])[:10]:
        print("  ", i["level"], i["points"], i["text"], "|", "; ".join(w["reason"] for w in i["why"]))
print("urgent:", days["urgent"]["level"])
