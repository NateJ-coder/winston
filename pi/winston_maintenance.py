"""Maintainer feedback and digests. Reports use job metadata only."""
from collections import Counter
from datetime import datetime, time as day_time, timedelta, timezone
import json
import os
import re
import time


LOCAL = timezone(timedelta(hours=2), "SAST")
PREFIX = re.compile(r"^(?:please )?(?:just )?(?:let nate know|tell nate|(?:send|give) nate a (?:message|note)|message nate)\b(?: (?:saying|that|to say))?[\s,:-]*", re.I)
NAME = os.environ.get("WINSTON_HIS_NAME", "Craige")
# Wording sent to WhatsApp for approval (Twilio content templates, submitted 28 December 2026; approval is not known here). Winston may only write to Nate first,
# more than a day after Nate last wrote, in one of these. Each has two blanks: his name, and one line.
TEMPLATES = {"limit": "HX8f3439bb83708365bf35f612baceab15", "bug": "HX9f8271c503a6b1d6a1397bc437ca040c", "message": "HXd81b05f4e5384e73e7f6bc369b7941ea"}
ALERTS_A_DAY = 8                 # more than this in a day and the rest wait for his daily report


def template(row):
    """(the approved wording, what goes in its blanks) for a note to Nate, or None when there is none for it."""
    own = os.environ.get("WINSTON_TEMPLATE_" + str(row["event"]).upper(), "")
    body = " ".join(str(row["body"]).split())
    if re.fullmatch(r"HX[0-9a-fA-F]{32}", own):
        return own, {"1": body[:600]}
    if os.environ.get("WINSTON_NATE_TEMPLATES", "1") == "0":
        return None
    if found := re.fullmatch(r"Winston limit: .+? has reached today's limit for (.+?)\. .*", body):
        return TEMPLATES["limit"], {"1": NAME, "2": found[1][:60]}
    if found := re.fullmatch(r"Winston technical alert: (.+?)\. Reference: (.+?)\. No client content included\.", body):
        return TEMPLATES["bug"], {"1": NAME, "2": f"{found[1]} (reference {found[2]})."[:300]}
    if body.startswith("Craige asked me to let you know: "):
        return TEMPLATES["message"], {"1": NAME, "2": body.split(": ", 1)[1][:480]}
    return None


def record_limit(db, what, now):
    """Once a day for each kind of limit: Nate is told that it was reached. Nothing of what was said or asked goes with it."""
    key = f"limit/{what}/{datetime.fromtimestamp(now, LOCAL).date().isoformat()}"
    try:
        return enqueue(db, key, "maintenance_incident",
                       f"Winston limit: {NAME} has reached today's limit for {what}. He can carry on once it resets, or you can raise it.", now, now + 86400)
    except ValueError:
        db.execute("DELETE FROM maintenance_dispatch WHERE key=? AND outbox_id IS NULL", (key,))
        return "route_unavailable"
EVENTS = ("operator_feedback", "maintenance_daily", "maintenance_weekly", "maintenance_incident")
GROUPS = {
    "doc_search": "file searches", "filepath_search": "file searches",
    "file_index_status": "index checks", "doc_retrieve": "file checks",
    "file_edit_copy": "document edits", "azores_financials_draft": "drafts", "email_write": "emails written",
    "screen_observe": "screen help", "screen_watch": "screen help",
    "screen_describe_latest": "screen help", "screen_point": "screen help", "troubleshoot": "troubleshooting",
    "file_ocr": "OCR", "microsoft365_check_one": "mail checks",
    "browser_task": "website tasks", "screen_open_file": "files opened", "screen_summary_note": "notes", "preference_change": "preferences changed",
}


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS maintenance_dispatch (
        key TEXT PRIMARY KEY, outbox_id INTEGER UNIQUE, expires REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS technical_incidents (
        key TEXT PRIMARY KEY, operator TEXT NOT NULL, category TEXT NOT NULL,
        outbox_id INTEGER, last_notice TEXT NOT NULL DEFAULT 'pending')""")


def record_incident(db, key, operator, category, now):
    """Record a redacted alert and the operator follow-up in the caller's transaction."""
    db.execute("""INSERT OR IGNORE INTO technical_incidents(key,operator,category)
                  VALUES(?,?,?)""", (key, operator, category))
    incident = db.execute("SELECT * FROM technical_incidents WHERE key=?", (key,)).fetchone()
    if incident["outbox_id"]:
        row = db.execute("SELECT state FROM outbox WHERE id=?", (incident["outbox_id"],)).fetchone()
        return row["state"] if row else "route_unavailable"
    if db.execute("SELECT count(*) FROM outbox WHERE kind='maintenance' AND event='maintenance_incident' AND created>?", (now - 86400,)).fetchone()[0] >= ALERTS_A_DAY:
        return "rate_limited"                    # kept, and tried again when the day's count has room
    try:
        state = enqueue(
            db, key, "maintenance_incident",
            f"Winston technical alert: {category}. Reference: {key}. No client content included.",
            now,
        )
    except ValueError:
        db.execute("DELETE FROM maintenance_dispatch WHERE key=? AND outbox_id IS NULL", (key,))
        return "route_unavailable"
    dispatch = db.execute("SELECT outbox_id FROM maintenance_dispatch WHERE key=?", (key,)).fetchone()
    if dispatch and dispatch["outbox_id"]:
        db.execute("UPDATE technical_incidents SET outbox_id=?,last_notice=? WHERE key=?",
                   (dispatch["outbox_id"], state if state == "blocked_opt_out" else "pending", key))
    return state


def enqueue(db, key, event, body, now, expires=None):
    """Create the deduplication record and outbox entry in the same transaction."""
    if not db.execute("INSERT OR IGNORE INTO maintenance_dispatch(key,expires) VALUES(?,?)",
                      (key, expires)).rowcount:
        return "already recorded"
    contact = db.execute("SELECT * FROM contacts WHERE role='maintainer'").fetchone()
    if not contact or event not in json.loads(contact["events"]):
        raise ValueError("Maintainer event routing needs configuration")
    state = "blocked_opt_out" if contact["opted_out"] else "queued"
    oid = db.execute("""INSERT INTO outbox(recipient,role,event,body,kind,state,created,updated)
        VALUES(?,'maintainer',?,?,'maintenance',?,?,?)""",
        (contact["e164"], event, body, state, now, now)).lastrowid
    db.execute("UPDATE maintenance_dispatch SET outbox_id=? WHERE key=?", (oid, key))
    return state


def record_feedback(db, key, note, now):
    note = " ".join(note.split())
    if not 0 < len(note) <= 480:
        return "What should I tell Nate? Use up to 480 characters."
    try:
        state = enqueue(db, key, EVENTS[0], "Craige asked me to let you know: " + note, now)
    except ValueError:
        # Roll back the dedupe reservation so a later retry can succeed.
        db.execute("DELETE FROM maintenance_dispatch WHERE key=? AND outbox_id IS NULL", (key,))
        return "Nate’s feedback route needs setup. Please try again later."
    if state == "blocked_opt_out":
        return "Nate has paused WhatsApp notifications."
    return "Your note is recorded for Nate. WhatsApp delivery is pending."


NUMBER = re.compile(r"\+[1-9][0-9]{7,14}")


def use_number(db, number) -> bool:
    """Send Nate's alerts to this number. False when it isn't a number, or is his dad's own. A new number has not written
    to Winston yet, so until it does only an approved template can reach it."""
    if not isinstance(number, str) or not NUMBER.fullmatch(number):
        return False
    operator = db.execute("SELECT e164 FROM contacts WHERE role='operator'").fetchone()
    contact = db.execute("SELECT * FROM contacts WHERE role='maintainer'").fetchone()
    if not contact or (operator and operator["e164"] == number):
        return False
    events = json.loads(contact["events"])
    if "maintenance_incident" not in events:
        events.append("maintenance_incident")        # the alerts this line is for
    db.execute("UPDATE contacts SET e164=?, events=?, last_inbound=CASE WHEN e164=? THEN last_inbound ELSE 0 END WHERE role='maintainer'",
               (number, json.dumps(events), number))
    return True


def accept_number(gateway, now):
    """The number typed in Settings on his PC (the job gate left it here). Kept in this service's own folder so that it
    outlives a restart, when the contacts file from the first pairing is read again."""
    path = gateway.state_dir / "maintenance-feedback" / gateway.device / "maintainer-number.set"
    if not path.is_file():
        return
    try:
        number = json.loads(path.read_text(encoding="utf-8")).get("number")
    except (OSError, ValueError, AttributeError):
        number = None
    with gateway.store.connect() as db:
        used = use_number(db, number)
        db.commit()
    if used:
        kept = gateway.private_dir / "maintainer-number.json"
        kept.write_text(json.dumps({"number": number, "at": now}), encoding="utf-8")
        os.chmod(kept, 0o600)
    print("Nate's alert number was changed from Settings" if used else "A number from Settings was not usable", flush=True)
    path.unlink(missing_ok=True)


# All that his PC can have sent to him when he is away. It names one of these; it can't write one.
REACH_HIM = {"update": "Nate has an update for me. It waits for your yes on your PC, in Today.",
             "limit": "I've reached one of my limits for today. Nothing is lost, and I'll tell you more at your desk.",
             "waiting": "Something is waiting for you at your desk. I'll tell you when you're back."}


def accept_reach(gateway, now):
    """He is away from his desk and his PC has something for him (winston/reaching.py). The same line goes once in twelve hours at
    most. Outside WhatsApp's 24 hours nothing can go without an approved template: the log says so, and his PC tells him when he is back."""
    path = gateway.state_dir / "maintenance-feedback" / gateway.device / "reach-him.set"
    if not path.is_file():
        return
    try:
        asked = json.loads(path.read_text(encoding="utf-8"))
        text = REACH_HIM.get(asked.get("what")) if 0 <= now - float(asked.get("at") or 0) < 900 else None
    except (OSError, ValueError, AttributeError, TypeError):
        text = None
    path.unlink(missing_ok=True)
    if text is None:
        return
    with gateway.store.connect() as db:
        him = db.execute("SELECT * FROM contacts WHERE role='operator'").fetchone()
        if not him:
            return
        if db.execute("SELECT 1 FROM outbox WHERE recipient=? AND body=? AND state NOT LIKE 'blocked%' AND created>?", (him["e164"], text, now - 43200)).fetchone():
            return
        if him["opted_out"] or now - him["last_inbound"] >= 86400:
            print("Not sent to him: " + ("he has paused messages" if him["opted_out"] else "he hasn't written in 24 hours and no template fits") + ". His PC tells him when he is back.", flush=True)
            return
        gateway._queue_reply(db, him["e164"], "operator", text, "job_completed")
        db.commit()


def kept_number(gateway, db):
    """After a restart: the number from Settings again, over the one in the contacts file."""
    try:
        use_number(db, json.loads((gateway.private_dir / "maintainer-number.json").read_text(encoding="utf-8")).get("number"))
    except (OSError, ValueError, AttributeError):
        pass


def accept_desk_notes(gateway, now):
    directory = gateway.state_dir / "maintenance-feedback" / gateway.device
    for path in sorted(directory.glob("*.json"))[:30]:
        try:
            note = str(json.loads(path.read_text(encoding="utf-8"))["message"])
        except (ValueError, KeyError, TypeError):
            path.rename(path.with_suffix(".unreadable"))      # set aside, so it can't hold up the others
            print("Set aside an unreadable desk note", flush=True)
            continue
        with gateway.store.connect() as db:
            result = record_feedback(db, f"desk/{gateway.device}/{path.stem}", note, now)
        if "needs setup" in result:
            return
        path.unlink(missing_ok=True)


def compose(gateway, start, end, weekly):
    outcomes, activities, trouble = Counter(), Counter(), Counter()
    for path in (gateway.state_dir / "results").glob("*.json"):
        if not start.timestamp() <= path.stat().st_mtime < end.timestamp():
            continue
        queue = gateway.state_dir / "queue" / path.name
        if not queue.exists():
            continue
        job = json.loads(queue.read_text(encoding="utf-8"))
        if job.get("device") != gateway.device:
            continue
        group = GROUPS.get(job.get("kind"), "other tools")
        status = job.get("status")
        if status not in {"completed", "partial", "failed", "rejected", "cancelled"}:
            continue
        outcomes[status] += 1
        activities[group] += 1
        if status in {"failed", "partial"}:
            trouble[group] += 1
    title = "Week of" if weekly else "Daily report for"
    lines = [f"{title} {start:%d %b}: {sum(activities.values())} finished jobs on Craige’s worker.",
             f"{outcomes['completed']} completed, {outcomes['partial']} partial, "
             f"{outcomes['failed']} failed, {outcomes['rejected']} rejected."]
    if outcomes["cancelled"]:
        lines.append(f"Craige stopped {outcomes['cancelled']} at his desk.")
    def top(counts):
        return ", ".join(f"{name} ({count})" for name, count in counts.most_common(3))
    if activities:
        lines.append("Activity: " + top(activities) + ".")
    if trouble:
        lines.append("Check: " + top(trouble) + ".")
    with gateway.store.connect() as db:
        counts = dict(db.execute("""SELECT event,COUNT(*) FROM outbox WHERE role='maintainer'
            AND event IN ('maintenance_incident','operator_feedback') AND created>=? AND created<?
            GROUP BY event""", (start.timestamp(), end.timestamp())).fetchall())
    incidents = counts.get("maintenance_incident", 0)
    if incidents:
        lines.append(f"Technical alerts recorded: {incidents}.")
    if weekly and counts.get("operator_feedback"):
        lines.append(f"Notes from Craige: {counts['operator_feedback']}.")
    return " ".join(lines), bool(activities or counts) if weekly else bool(trouble)


def report_tick(gateway, now):
    local = datetime.fromtimestamp(now, LOCAL)
    if local.hour < 8:
        return
    end = datetime.combine(local.date(), day_time.min, LOCAL)
    weekly = local.weekday() == 0
    start = end - timedelta(days=7 if weekly else 1)
    event = EVENTS[2 if weekly else 1]
    key = f"{event}/{start.date()}"
    with gateway.store.connect() as db:
        if db.execute("SELECT 1 FROM maintenance_dispatch WHERE key=?", (key,)).fetchone():
            return
        body, useful = compose(gateway, start, end, weekly)
        if useful:
            enqueue(db, key, event, body, now, (end + timedelta(days=1)).timestamp())
        else:
            db.execute("INSERT OR IGNORE INTO maintenance_dispatch(key) VALUES(?)", (key,))


def claim_delivery(gateway, row):
    """Only a current, enrolled maintainer may receive a note or digest."""
    now = time.time()
    with gateway.store.connect() as db:
        if not db.execute("""UPDATE outbox SET state='submitting' WHERE id=?
                AND state IN ('queued','retry','blocked_service_window')""", (row["id"],)).rowcount:
            return False
        c = db.execute("SELECT * FROM contacts WHERE role='maintainer'").fetchone()
        record = db.execute("SELECT expires FROM maintenance_dispatch WHERE outbox_id=?", (row["id"],)).fetchone()
        if not c or c["e164"] != row["recipient"] or row["event"] not in json.loads(c["events"]):
            state = "blocked_contact"
        elif c["opted_out"]:
            state = "blocked_opt_out"
        elif record and record["expires"] and now >= record["expires"]:
            state = "expired"
        elif c["last_inbound"] > now - 86400:
            return True
        else:
            # The wording for Nate may not be approved by WhatsApp yet. It is tried once for each note; a note it failed for
            # waits, and goes as plain words when he next writes.
            if not row["attempts"] and (found := template(row)):
                row["content_sid"], row["content_variables"] = found
                return True
            state = "blocked_service_window"
        db.execute("UPDATE outbox SET state=?,updated=? WHERE id=?", (state, now, row["id"]))
        return False
