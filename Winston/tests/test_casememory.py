"""Offline checkpoint for source-linked case memory and current obligations."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston.casememory import CaseMemory, CaseMemoryError, SOURCES  # noqa: E402
from winston.pdfmini import write_pdf  # noqa: E402


RESULTS = []
CASE = "case-harbourview-unit-3"
PROPERTY = "Harbourview Court"


def check(name, ok, detail=""):
    RESULTS.append({"check": name, "pass": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def show(label, answer):
    print(f"\n=== {label} ===")
    print(json.dumps(answer, indent=2, ensure_ascii=False))


def write_synthetic_files(root: Path) -> dict[str, Path]:
    files = root / "fixtures"
    files.mkdir(parents=True)
    request = files / "request-two-statements.eml"
    request.write_text(
        "From: owner@example.invalid\n"
        "Date: 9 Jan 2026\n"
        "Subject: Harbourview Court Unit 3 statements\n"
        "Please provide the 2024 and 2025 service charge statements for Unit 3.\n",
        encoding="utf-8",
    )
    wrong = files / "Unit 3 - Riverside Lodge statement.pdf"
    write_pdf(
        wrong,
        [["SYNTHETIC", "Riverside Lodge, Unit 3", "Service charge statement 2025"]],
    )
    ack = files / "acknowledgment-both-statements.eml"
    ack.write_text(
        "From: manager@example.invalid\n"
        "Date: 12 Jan 2026\n"
        "Subject: Re: Harbourview Court Unit 3 statements\n"
        "Both the 2024 and 2025 statements have been received. Thank you.\n",
        encoding="utf-8",
    )
    return {"request": request, "wrong": wrong, "ack": ack}


def establish_sources(memory: CaseMemory):
    memory.set_source_coverage(
        "Outlook", True, "2026-01-10", "synthetic archived mailbox available through 10 Jan 2026"
    )
    memory.set_source_coverage(
        "approved PC folders",
        True,
        "2026-01-10",
        "synthetic approved folder available through 10 Jan 2026",
    )
    memory.set_source_coverage("WeConnectU", False, None, "not connected in this offline checkpoint")
    memory.set_source_coverage("Teams", False, None, "not connected in this offline checkpoint")
    memory.set_source_coverage("OneDrive", False, None, "not connected in this offline checkpoint")
    memory.set_source_coverage("SharePoint", False, None, "not connected in this offline checkpoint")


def import_request(memory: CaseMemory, files: dict[str, Path], status="open"):
    memory.add_case(CASE, PROPERTY, "3", "Unit 3 service charge statement dispute")
    request = memory.add_dated_evidence(
        evidence_id="ev-outlook-request",
        source="Outlook",
        source_id="outlook:synthetic:request-001",
        occurred_at="2026-01-09T09:30:00Z",
        kind="request",
        title="Request for 2024 and 2025 statements",
        summary="Owner requested the 2024 and 2025 service charge statements for Harbourview Court, Unit 3.",
        property_id=PROPERTY,
        unit="3",
        evidence_location=str(files["request"]),
        case_id=CASE,
        metadata={"requested_items": 2},
    )
    wrong = memory.add_dated_evidence(
        evidence_id="ev-pc-other-property",
        source="approved PC folders",
        source_id="pc:synthetic:riverside-unit3-2025",
        occurred_at="2026-01-08T12:00:00Z",
        kind="document",
        title="Unit 3 statement for Riverside Lodge",
        summary="A Unit 3 statement that belongs to Riverside Lodge, not Harbourview Court.",
        property_id="Riverside Lodge",
        unit="3",
        evidence_location=str(files["wrong"]),
        case_id=CASE,
        metadata={"misleading_match": True},
    )
    action = memory.create_action(
        action_id="action-statements-2024-2025",
        case_id=CASE,
        request_event_id="ev-outlook-request",
        request_text="Provide 2024 and 2025 service charge statements.",
        responsible="manager",
        status=status,
    )
    return request, wrong, action


def acknowledgment_run(db_path: Path, files: dict[str, Path]):
    with CaseMemory(db_path) as memory:
        establish_sources(memory)
        request, wrong, action = import_request(memory, files)
        before_history = memory.what_happened(CASE)
        before_open = memory.what_still_needs_doing(CASE)
        check("acknowledgment run: request is in the timeline", len(before_history["answer"]) == 1,
              before_history["answer"][0]["event"] if before_history["answer"] else "no request")
        check("acknowledgment run: unrelated property evidence is excluded",
              wrong["relevance"] == "unrelated" and len(before_history["excluded_evidence"]) == 1,
              wrong.get("exclusion") or "")
        check("acknowledgment run: archive cutoff is explicit", before_history["archive_cutoff"] == "2026-01-10",
              before_history["archive_cutoff"] or "missing")
        check("acknowledgment run: completion remains unknown before acknowledgment",
              action["status"] == "open" and len(before_open["actions"]) == 1
              and any("completion" in text for text in before_open["unknowns"]))

        ack = memory.add_dated_evidence(
            evidence_id="ev-outlook-ack",
            source="Outlook",
            source_id="outlook:synthetic:ack-001",
            occurred_at="2026-01-12T14:05:00Z",
            kind="acknowledgment",
            title="Both statements received",
            summary="The owner confirmed that both the 2024 and 2025 statements were received.",
            property_id=PROPERTY,
            unit="3",
            evidence_location=str(files["ack"]),
            case_id=CASE,
            metadata={"received_items": 2},
        )
        memory.set_source_coverage(
            "Outlook", True, "2026-01-12", "synthetic archived mailbox available through acknowledgment"
        )
        memory.set_source_coverage(
            "approved PC folders", True, "2026-01-12", "synthetic approved folder rescanned through 12 Jan 2026"
        )
        closure = memory.close_action(
            action_id=action["id"],
            event_id=ack["evidence_id"],
            reason="Both requested statements were acknowledged as received.",
            closed_at="2026-01-12T14:05:00Z",
        )
        after_history = memory.what_happened(CASE)
        after_open = memory.what_still_needs_doing(CASE)
        check("acknowledgment run: timeline includes request and acknowledgment",
              len(after_history["answer"]) == 2
              and all(item["evidence"] for item in after_history["answer"]))
        check("acknowledgment run: acknowledgment closes the request",
              closure["status"] == "completed" and after_open["actions"] == [],
              closure.get("closure_reason", ""))
        show("ACKNOWLEDGMENT: what happened before", before_history)
        show("ACKNOWLEDGMENT: what still needed doing before", before_open)
        show("ACKNOWLEDGMENT: what happened after", after_history)
        show("ACKNOWLEDGMENT: what still needs doing after", after_open)


def correction_run(db_path: Path, files: dict[str, Path]):
    with CaseMemory(db_path) as first:
        establish_sources(first)
        import_request(first, files)
        correction = first.record_correction(
            correction_id="ev-user-phone-correction",
            case_id=CASE,
            action_id="action-statements-2024-2025",
            recorded_at="2026-01-13T11:00:00Z",
            text="The user reports that they handled the two-statement request by phone.",
        )
        check("correction run: phone report closes the pending action",
              correction["action"]["status"] == "completed")
        first_counts = first.counts()

    with CaseMemory(db_path) as restarted:
        duplicate_request = import_request(restarted, files)
        duplicate_correction = restarted.record_correction(
            correction_id="ev-user-phone-correction",
            case_id=CASE,
            action_id="action-statements-2024-2025",
            recorded_at="2026-01-13T11:00:00Z",
            text="The user reports that they handled the two-statement request by phone.",
        )
        history = restarted.what_happened(CASE)
        open_items = restarted.what_still_needs_doing(CASE)
        counts = restarted.counts()
        check("correction run: correction survives restart and old evidence is not duplicated",
              duplicate_request[0]["created"] is False
              and duplicate_request[2]["created"] is False
              and duplicate_correction["evidence"]["created"] is False
              and counts == first_counts,
              json.dumps(counts, sort_keys=True))
        check("correction run: no duplicate correction event",
              sum(item["kind"] == "correction" for item in history["answer"]) == 1)
        check("correction run: request remains closed after old request is reimported",
              open_items["actions"] == [])
        show("CORRECTION: what happened after restart and old reimport", history)
        show("CORRECTION: what still needs doing after restart and old reimport", open_items)


def stale_request_run(db_path: Path, files: dict[str, Path]):
    with CaseMemory(db_path) as first:
        establish_sources(first)
        memory_case = first.add_case(CASE, PROPERTY, "3", "Old Unit 3 statement request")
        request = first.add_dated_evidence(
            evidence_id="ev-outlook-request",
            source="Outlook",
            source_id="outlook:synthetic:request-001",
            occurred_at="2026-01-09T09:30:00Z",
            kind="request",
            title="Old request for 2024 and 2025 statements",
            summary="Owner requested the 2024 and 2025 service charge statements for Harbourview Court, Unit 3.",
            property_id=PROPERTY,
            unit="3",
            evidence_location=str(files["request"]),
            case_id=CASE,
            metadata={"requested_items": 2},
        )
        candidate = first.create_action(
            action_id="action-statements-2024-2025",
            case_id=memory_case["case_id"],
            request_event_id=request["evidence_id"],
            request_text="Provide 2024 and 2025 service charge statements.",
            responsible="manager",
            status="candidate",
        )
        stale_history = first.what_happened(CASE)
        stale_owing = first.what_still_needs_doing(CASE)
        check("stale request: history cites the old request",
              len(stale_history["answer"]) == 1
              and stale_history["answer"][0]["evidence_id"] == "ev-outlook-request")
        check("stale request: archive ends the following day and outcome is unknown",
              stale_history["archive_cutoff"] == "2026-01-10"
              and candidate["status"] == "candidate"
              and any("completion" in item for item in stale_history["unknowns"]))
        check("stale request: zero confirmed obligations and one candidate for review",
              stale_owing["actions"] == []
              and len(stale_owing["answer"]) == 0
              and len(stale_owing["candidates"]) == 1
              and len(stale_owing["candidate_review"]) == 1)
        suggested = first.suggest_evidence_action_match(
            case_id=CASE,
            evidence_id=request["evidence_id"],
            candidate_action_id=candidate["id"],
            confidence="high",
            reason="AI sees a statements request with the same property and unit.",
        )
        check("stale request: high-confidence AI match is review-only",
              suggested["auto_linked"] is False
              and suggested["status"] == "pending"
              and first.what_still_needs_doing(CASE)["candidates"][0]["status"] == "candidate")
        show("STALE REQUEST: what happened", stale_history)
        show("STALE REQUEST: what do I owe today?", stale_owing)

        confirmation = first.confirm_action_owed(
            instruction_id=None,
            case_id=CASE,
            action_id=candidate["id"],
            recorded_at="2026-01-15T09:00:00Z",
            text="The user confirms that they still owe the 2024 and 2025 statements.",
        )
        repeated = first.confirm_action_owed(
            instruction_id=None,
            case_id=CASE,
            action_id=candidate["id"],
            recorded_at="2026-01-15T09:00:00Z",
            text="The user confirms that they still owe the 2024 and 2025 statements.",
        )
        confirmed_history = first.what_happened(CASE)
        confirmed_owing = first.what_still_needs_doing(CASE)
        check("stale request: the user's confirmation opens the same action exactly once",
              confirmation["changed"] is True
              and repeated["changed"] is False
              and confirmation["action"]["id"] == candidate["id"]
              and repeated["evidence"]["evidence_id"] == confirmation["evidence"]["evidence_id"]
              and repeated["evidence"]["created"] is False
              and confirmed_owing["actions"][0]["status"] == "open"
              and confirmed_owing["candidates"] == []
              and first.counts()["actions"] == 1)
        pack = first.context_pack(CASE)
        check("context pack: provenance links and pending semantic match are navigable",
              any(link["relation"] == "created_by" for link in pack["evidence_links"])
              and any(link["relation"] == "confirms_owed" for link in pack["evidence_links"])
              and len(pack["pending_matches"]) == 1
              and len(pack["confirmed_obligations"]) == 1)
        show("USER CONFIRMS OWED: what happened", confirmed_history)
        show("USER CONFIRMS OWED: what do I owe today?", confirmed_owing)

        correction = first.record_correction(
            correction_id=None,
            case_id=CASE,
            action_id=candidate["id"],
            recorded_at="2026-01-16T11:30:00Z",
            text="The user reports that they handled the two-statement request by phone.",
        )
        closed_owing = first.what_still_needs_doing(CASE)
        counts_before_restart = first.counts()
        correction_id = correction["evidence"]["evidence_id"]
        check("stale request: phone correction closes the confirmed action",
              correction["action"]["status"] == "completed"
              and closed_owing["actions"] == []
              and closed_owing["candidates"] == [])

    with CaseMemory(db_path) as restarted:
        reimported = restarted.add_dated_evidence(
            evidence_id="ev-outlook-request",
            source="Outlook",
            source_id="outlook:synthetic:request-001",
            occurred_at="2026-01-09T09:30:00Z",
            kind="request",
            title="Old request for 2024 and 2025 statements",
            summary="Owner requested the 2024 and 2025 service charge statements for Harbourview Court, Unit 3.",
            property_id=PROPERTY,
            unit="3",
            evidence_location=str(files["request"]),
            case_id=CASE,
            metadata={"requested_items": 2},
        )
        repeated_action = restarted.create_action(
            action_id="action-statements-2024-2025",
            case_id=CASE,
            request_event_id="ev-outlook-request",
            request_text="Provide 2024 and 2025 service charge statements.",
            responsible="manager",
            status="candidate",
        )
        reopened_correction = restarted.record_correction(
            correction_id=None,
            case_id=CASE,
            action_id="action-statements-2024-2025",
            recorded_at="2026-01-16T11:30:00Z",
            text="The user reports that they handled the two-statement request by phone.",
        )
        final_history = restarted.what_happened(CASE)
        final_owing = restarted.what_still_needs_doing(CASE)
        check("stale request: restart and old reimport do not reopen or duplicate the action",
              reimported["created"] is False
              and repeated_action["created"] is False
              and repeated_action["status"] == "completed"
              and reopened_correction["action"]["changed"] is False
              and reopened_correction["evidence"]["evidence_id"] == correction_id
              and reopened_correction["evidence"]["created"] is False
              and restarted.counts() == counts_before_restart
              and final_owing["actions"] == []
              and final_owing["candidates"] == [])
        show("STALE REQUEST CLOSED: what happened after restart and reimport", final_history)
        show("STALE REQUEST CLOSED: what do I owe today?", final_owing)


def instruction_and_coverage_run(db_path: Path, files: dict[str, Path]):
    with CaseMemory(db_path) as memory:
        establish_sources(memory)
        import_request(memory, files)
        memory.add_instruction(
            instruction_id="instruction-one-reply-cc",
            recorded_at="2026-01-10T10:00:00Z",
            scope="one_off",
            case_id=CASE,
            text="Copy Alex only on this reply.",
            metadata={"applies_to": "reply:request-statements"},
        )
        memory.add_instruction(
            instruction_id="instruction-summary-first",
            recorded_at="2026-01-10T10:05:00Z",
            scope="standing",
            case_id=CASE,
            text="Put a short summary before attachments.",
        )
        preferences = memory.future_preferences(CASE)
        check("instructions: one-off instruction is not a future preference",
              all(item["id"] != "instruction-one-reply-cc" for item in preferences))
        check("instructions: standing preference is retained for future replies",
              [item["text"] for item in preferences] == ["Put a short summary before attachments."])
        memory.add_instruction(
            instruction_id="instruction-summary-first",
            recorded_at="2026-01-11T08:00:00Z",
            scope="standing",
            case_id=CASE,
            text="Put a three-bullet summary before attachments.",
        )
        updated = memory.future_preferences(CASE)
        check("instructions: standing preference can be updated without duplication",
              len(updated) == 1 and updated[0]["text"].startswith("Put a three-bullet"))
        memory.retire_standing_instruction("instruction-summary-first")
        check("instructions: standing preference can be retired",
              memory.future_preferences(CASE) == [])

        coverage = memory.coverage()
        missing = [item["source"] for item in coverage if not item["available"]]
        briefing = memory.what_still_needs_doing(CASE)
        check("coverage: all six planned sources are represented",
              [item["source"] for item in coverage] == list(SOURCES))
        check("coverage: disconnected sources retain last-known state and block a complete briefing",
              set(missing) == {"WeConnectU", "Teams", "OneDrive", "SharePoint"}
              and len(briefing["unknowns"]) == 5,
              "; ".join(missing))
        check("coverage: archive cutoff and unknown completion remain explicit",
              briefing["archive_cutoff"] == "2026-01-10"
              and any("completion" in text for text in briefing["unknowns"]))
        show("COVERAGE AND INSTRUCTIONS: current obligations", briefing)
        show("COVERAGE: planned source state", {"sources": coverage, "future_preferences": updated})


OTHER_CASE = "case-riverside-unit-3"
ACTION = "action-statements-2024-2025"


def refused(call) -> str:
    """The error message if the call was refused, otherwise an empty string."""
    try:
        call()
    except CaseMemoryError as error:
        return str(error)
    return ""


def add_message(memory, evidence_id, at="2026-01-12T10:00:00Z", *, case_id=CASE, property_id=PROPERTY,
                summary="Synthetic message.", sha256=None):
    return memory.add_dated_evidence(
        evidence_id=evidence_id, source="Outlook", source_id=f"outlook:synthetic:{evidence_id}", occurred_at=at,
        kind="message", title=evidence_id, summary=summary, property_id=property_id, unit="3",
        evidence_location=f"synthetic:{evidence_id}", sha256=sha256, case_id=case_id)


def close_with(memory, evidence_id, at="2026-01-12T10:00:00Z"):
    return memory.close_action(action_id=ACTION, event_id=evidence_id, reason="Synthetic closure.", closed_at=at)


def user_says(memory, owed: bool, at: str):
    call = memory.confirm_action_owed if owed else memory.record_correction
    id_name = "instruction_id" if owed else "correction_id"
    return call(**{id_name: None}, case_id=CASE, action_id=ACTION, recorded_at=at,
                text="Still owed." if owed else "Handled by phone.")


def closure_rules_run(root: Path, files: dict[str, Path]):
    def status(memory):
        return memory.db.execute("SELECT status FROM actions WHERE id=?", (ACTION,)).fetchone()[0]

    with CaseMemory(root / "closure.sqlite") as memory:
        establish_sources(memory)
        import_request(memory, files)
        add_message(memory, "before-request", "2025-12-01T10:00:00Z")
        add_message(memory, "no-property", property_id=None)
        errors = [refused(lambda e=e: close_with(memory, e))
                  for e in ("ev-pc-other-property", "before-request", "no-property", "ev-outlook-request")]
        check("closure: wrong-property, earlier, uncertain and request evidence cannot close an action",
              all(errors) and status(memory) == "open", " | ".join(errors))

        add_message(memory, "ack")
        close_with(memory, "ack")
        first = user_says(memory, True, "2026-01-15T09:00:00Z")
        check("closure: 'still owed' reopens a wrongly closed action",
              first["changed"] and status(memory) == "open" and first["action"]["closed_by_event_id"] is None)
        add_message(memory, "ack")
        replay = close_with(memory, "ack")
        add_message(memory, "late-found-ack", "2026-01-14T10:00:00Z")
        older = close_with(memory, "late-found-ack")
        check("closure: replayed or older evidence cannot override the user's newer statement",
              not replay["changed"] and not older["changed"] and status(memory) == "open")

        user_says(memory, False, "2026-01-16T09:00:00Z")
        check("closure: a later correction closes it again", status(memory) == "completed")
    with CaseMemory(root / "closure.sqlite") as memory:
        again = user_says(memory, True, "2026-01-15T09:00:00Z")
        check("closure: replaying 'still owed' after restart does not reopen it",
              not again["changed"] and status(memory) == "completed")
        check("closure: every status decision is kept",
              [row["status"] for row in memory.action_history(ACTION)]
              == ["completed", "completed", "open", "completed"])


def evidence_rules_run(root: Path, files: dict[str, Path]):
    with CaseMemory(root / "evidence.sqlite") as memory:
        establish_sources(memory)
        import_request(memory, files)
        memory.add_case(OTHER_CASE, "Riverside Lodge", "3", "Riverside case")

        add_message(memory, "two-properties")
        second = add_message(memory, "two-properties", case_id=OTHER_CASE, property_id="Riverside Lodge")
        check("evidence: one email can belong to two cases without being duplicated",
              second["created"] is False and second["relevance"] == "related"
              and all(any(i["evidence_id"] == "two-properties" for i in memory.what_happened(c)["answer"])
                      for c in (CASE, OTHER_CASE)))

        unsure = add_message(memory, "unsure", property_id=None)
        history = memory.what_happened(CASE)
        check("evidence: no identified property means uncertain, outside the timeline",
              unsure["relevance"] == "uncertain"
              and [i["id"] for i in history["uncertain_evidence"]] == ["unsure"]
              and all(i["evidence_id"] != "unsure" for i in history["answer"]))
        memory.decide_relevance(case_id=CASE, evidence_id="unsure", related=True, reason="User recognised it.")
        rescan = add_message(memory, "unsure", property_id="Riverside Lodge")
        check("evidence: a person's decision survives a rescan", rescan["relevance"] == "related")

        add_message(memory, "ack", summary="Both received.", sha256="hash-1")
        close_with(memory, "ack")
        reworded = add_message(memory, "ack", summary="Owner has both.", sha256="hash-1")
        quiet = memory.what_still_needs_doing(CASE)["closure_review"]
        changed = add_message(memory, "ack", summary="Only 2024 received.", sha256="hash-2")
        review = memory.what_still_needs_doing(CASE)["closure_review"]
        check("evidence: a changed source is kept as a new version and its closure is flagged",
              reworded["change"] == "summary" and quiet == [] and changed["change"] == "source"
              and [i["action_id"] for i in review] == [ACTION] and len(memory.evidence_versions("ack")) == 3)
        replay = add_message(memory, "ack", summary="Both received.", sha256="hash-1")
        check("evidence: replaying an old version does not replace the new one",
              replay["change"] == "older_version_ignored"
              and any(i["event"] == "Only 2024 received." for i in memory.what_happened(CASE)["answer"]))
        user_says(memory, False, "2026-01-20T09:00:00Z")
        check("evidence: the user's confirmation clears the flagged closure",
              memory.what_still_needs_doing(CASE)["closure_review"] == [])


def remaining_rules_run(root: Path, files: dict[str, Path]):
    with CaseMemory(root / "remaining.sqlite") as memory:
        establish_sources(memory)
        import_request(memory, files)
        memory.set_source_coverage("approved PC folders", True, "2026-12-01", "rescanned")
        memory.set_source_coverage("Outlook", False, None, "offline")
        outlook = next(i for i in memory.coverage() if i["source"] == "Outlook")
        check("coverage: an offline source keeps its last date and the cutoff does not jump forward",
              outlook["covered_through"] == "2026-01-10" and memory.archive_cutoff() == "2026-01-10")

        preference = dict(instruction_id="pref", scope="standing", text="Summary first.")
        memory.add_instruction(recorded_at="2026-01-01", **preference)
        memory.retire_standing_instruction("pref", "2026-01-05")
        replay = memory.add_instruction(recorded_at="2026-01-01", **preference)
        renewed = memory.add_instruction(recorded_at="2026-01-06", **preference)
        check("instructions: a replay stays retired, a newer instruction brings it back",
              replay["active"] is False and renewed["active"] is True)

        def suggest(evidence_id, action_id=ACTION):
            return memory.suggest_evidence_action_match(case_id=CASE, evidence_id=evidence_id,
                                                        candidate_action_id=action_id, confidence="high", reason="AI")
        check("suggestions: missing or excluded records are refused",
              refused(lambda: suggest("missing")) and refused(lambda: suggest("ev-outlook-request", "missing"))
              and refused(lambda: suggest("ev-pc-other-property")))
        add_message(memory, "yes")
        add_message(memory, "no")
        memory.resolve_action_match(suggest("yes")["id"], accept=True, reason="Reviewed")
        memory.resolve_action_match(suggest("no")["id"], accept=False, reason="Reviewed")
        pack = memory.context_pack(CASE)
        check("suggestions: accepting links without closing, and a rejected one stays rejected",
              [i["evidence_id"] for i in pack["evidence_links"] if i["relation"] == "supports"] == ["yes"]
              and suggest("no")["status"] == "rejected" and pack["pending_matches"] == []
              and len(pack["confirmed_obligations"]) == 1)

        due = memory.create_action(action_id="midnight", case_id=CASE, request_event_id="ev-outlook-request",
                                   request_text="Synthetic", due_at="2026-01-10T00:30:00+02:00")
        add_message(memory, "evening", "2026-01-12T21:00:00+02:00")
        check("dates: deadlines use the South African day and 'as of' includes that whole day",
              due["due_at"] == "2026-01-10"
              and any(i["evidence_id"] == "evening" for i in memory.what_happened(CASE, "2026-01-12")["answer"])
              and all(i["evidence_id"] != "evening" for i in memory.what_happened(CASE, "2026-01-11")["answer"]))


def main():
    root = Path(tempfile.mkdtemp(prefix="winston-case-memory-"))
    files = write_synthetic_files(root)
    print(f"temporary fixture root: {root}")
    acknowledgment_run(root / "acknowledgment.sqlite", files)
    correction_run(root / "correction.sqlite", files)
    stale_request_run(root / "stale-request.sqlite", files)
    instruction_and_coverage_run(root / "instructions.sqlite", files)
    closure_rules_run(root, files)
    evidence_rules_run(root, files)
    remaining_rules_run(root, files)
    passed = sum(item["pass"] for item in RESULTS)
    total = len(RESULTS)
    print(f"\nRESULTS: {passed}/{total} PASS")
    for item in RESULTS:
        print(f"{'PASS' if item['pass'] else 'FAIL'} {item['check']}"
              + (f" — {item['detail']}" if item["detail"] else ""))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
