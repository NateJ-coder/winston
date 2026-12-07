"""Context creation on invented mail, documents and source failures."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston_core.casememory import CaseMemory  # noqa: E402
from winston_core.context import (  # noqa: E402
    SearchResultError,
    create_context,
    docsearch_result,
    docsearch_searcher,
    saved_mail_result,
    saved_mail_searcher,
    settle,
    suggest_case,
)
from winston_core.jobrecords import JobRecords  # noqa: E402


RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="winston-context-"))


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail else ""), flush=True)


def refused(error, call):
    try:
        call()
    except error as exc:
        return str(exc)
    return ""


def item(number, prop="Azores", text="The owner asked for two years of statements", unit="3"):
    return {
        "evidence_id": f"e{number}",
        "source_id": f"s{number}",
        "occurred_at": f"2026-11-{number:02d}T09:00:00+02:00",
        "kind": "email",
        "title": text,
        "summary": text,
        "property_id": prop,
        "unit": unit,
        "evidence_location": "synthetic",
    }


def complete(items, through="2026-11-30"):
    return {"items": items, "covered_through": through, "complete": True}


def main_context():
    memory = CaseMemory(TMP / "main-cases.sqlite")
    records = JobRecords(TMP / "main-jobs.sqlite")
    memory.add_case("az-3", "Azores", "3", "Financial statements")
    memory.add_case("az-4", "Azores", "4", "Geyser claim")
    calls = []

    def mail(_request, _case):
        calls.append("mail")
        return complete(
            [
                item(1),
                item(2, "Azores Bay", "Wrong building"),
                item(3, None, "Property cannot be identified", None),
            ]
        )

    def broken(_request, _case):
        calls.append("broken")
        raise TimeoutError

    request = "What's happening with the Azores statements for unit 3?"
    answer = create_context("r1", request, memory, records, {"Outlook": mail, "SharePoint": broken})
    check(
        "context: leads with the latest related event and reports source, uncertainty and exclusions",
        answer["outcome"] == "partial"
        and answer["case_id"] == "az-3"
        and [entry["evidence_id"] for entry in answer["context"]["timeline"]] == ["e1"]
        and "in Outlook" in answer["say"]
        and "couldn't check SharePoint" in answer["say"]
        and "uncertain" in answer["say"]
        and "another case" in answer["say"],
        answer["say"],
    )
    check(
        "context: unknown coverage is visible without claiming a complete answer",
        "WeConnectU" in answer["unknown_coverage"] and "coverage is unknown" in answer["say"],
        answer["say"],
    )
    again = create_context("r1", request, memory, records, {"Outlook": mail, "SharePoint": broken})
    check(
        "context: a repeated final request replays without searching or importing twice",
        again == answer and calls == ["mail", "broken"] and memory.counts()["evidence"] == 3,
        str(calls),
    )
    question = create_context("r2", "Anything on Azores?", memory, records, {"Outlook": mail})
    chosen = create_context(
        "r2",
        "Anything on Azores?",
        memory,
        records,
        {"Outlook": mail},
        case_id="az-4",
    )
    check(
        "context: one short question and the explicit choice complete the same job without a case/action",
        question["outcome"] == "needs_input"
        and len(question["choices"]) == 2
        and chosen["case_id"] == "az-4"
        and chosen["job_id"] == question["job_id"]
        and memory.counts()["actions"] == 0
        and sorted(case["id"] for case in memory.cases()) == ["az-3", "az-4"],
    )
    question_again = create_context("r2", "Anything on Azores?", memory, records, {"Outlook": mail})
    check("context: a completed chosen case is the first final result", question_again == chosen)

    malformed = create_context(
        "r3",
        request,
        memory,
        records,
        {
            "Outlook": lambda _request, _case: {"items": {}, "covered_through": "yesterday", "complete": "yes"},
            "SharePoint": lambda _request, _case: complete([]),
        },
    )
    check(
        "context: malformed searcher shapes are refused and do not lose another source",
        malformed["outcome"] == "partial"
        and "Outlook" in malformed["not_checked"]
        and any(row["source"] == "SharePoint" and row["available"] for row in malformed["context"]["coverage"]),
    )

    job = records.start("r4", "context_create", request)
    memory.set_source_coverage("Outlook", True, "2026-01-01", "old checkpoint")
    records.close()
    memory.close()
    restarted_memory = CaseMemory(TMP / "main-cases.sqlite")
    restarted_records = JobRecords(TMP / "main-jobs.sqlite")
    recovered = create_context(
        "r4",
        request,
        restarted_memory,
        restarted_records,
        {"Outlook": lambda _request, _case: complete([item(4)])},
    )
    check(
        "context: a job left open by restart finishes once and survives another replay",
        recovered["job_id"] == job["id"]
        and recovered == create_context(
            "r4",
            request,
            restarted_memory,
            restarted_records,
            {"Outlook": lambda _request, _case: (_ for _ in ()).throw(AssertionError())},
        )
        and restarted_memory.counts()["evidence"] == 4,
    )
    restarted_memory.create_action(
        action_id="pending-action",
        case_id="az-3",
        request_event_id="e1",
        request_text="Prepare the two years of statements.",
    )
    restarted_memory.suggest_evidence_action_match(
        case_id="az-3",
        evidence_id="e4",
        candidate_action_id="pending-action",
        confidence="medium",
        reason="Same property and subject; user review is still required.",
    )
    counts_before_review = restarted_memory.counts()
    review = create_context(
        "r5",
        request,
        restarted_memory,
        restarted_records,
        {"Outlook": lambda _request, _case: complete([])},
    )
    check(
        "context: pending action matches are reported and never linked or closed silently",
        "possible action link" in review["say"]
        and len(review["context"]["pending_matches"]) == 1
        and restarted_memory.counts() == counts_before_review,
    )
    restarted_memory.close()
    restarted_records.close()


def adapter_tests():
    memory = CaseMemory(TMP / "adapter-cases.sqlite")
    records = JobRecords(TMP / "adapter-jobs.sqlite")
    memory.add_case("case", "Azores", "3", "Statements")
    mail = {
        "messages": [
            {
                "id": "<one@example.invalid>",
                "sent_at": "2026-11-02T09:00:00+02:00",
                "from": {"name": "Owner", "address": "owner@example.invalid"},
                "to": [],
                "cc": [],
                "subject": "Azores unit 3 statements",
                "text": "Please send them.",
                "attachments": [],
                "references": [],
                "thread": "<one@example.invalid>",
                "file": "synthetic.eml",
                "sha256": "a" * 64,
            }
        ],
        "problems": [],
        "covered_through": "2026-11-02T09:00:00+02:00",
    }
    adapted_mail = saved_mail_result(mail, properties={"Azores"})
    check(
        "context adapter: saved mail becomes dated evidence and preserves completeness",
        adapted_mail["complete"]
        and adapted_mail["items"][0]["property_id"] == "Azores"
        and adapted_mail["items"][0]["unit"] == "3"
        and "source" not in adapted_mail["items"][0],
    )
    mail_answer = create_context(
        "adapter-mail",
        "Azores unit 3 statements",
        memory,
        records,
        {"Outlook": saved_mail_searcher(lambda: mail, properties={"Azores"})},
    )
    document = TMP / "statement.pdf"
    document.write_text("synthetic", encoding="utf-8")
    doc_report = {
        "candidates": [
            {
                "ref": "work:statement.pdf#sha256=" + "b" * 64,
                "path": "Azores unit 3 statement.pdf",
                "absolute_path": str(document),
                "sha256": "b" * 64,
                "score": 90,
                "why": "Azores unit 3",
                "caveats": [],
            }
        ],
        "coverage": {"complete": False},
    }
    adapted_docs = docsearch_result(doc_report, properties={"Azores"})
    doc_answer = create_context(
        "adapter-doc",
        "Azores unit 3 statements",
        memory,
        records,
        {
            "approved PC folders": docsearch_searcher(
                lambda _description: doc_report, properties={"Azores"}
            )
        },
    )
    check(
        "context adapter: docsearch candidates keep ref/hash/date and partial coverage",
        adapted_docs["items"][0]["source_id"] == doc_report["candidates"][0]["ref"]
        and adapted_docs["items"][0]["sha256"] == "b" * 64
        and adapted_docs["covered_through"] != "None"
        and doc_answer["not_checked"] == ["part of approved PC folders"]
        and mail_answer["context"]["timeline"][0]["source"] == "Outlook",
    )
    check(
        "context adapter: malformed provider output is explicit",
        bool(refused(SearchResultError, lambda: saved_mail_result({"messages": []})))
        and bool(refused(SearchResultError, lambda: docsearch_result({"candidates": []}))),
    )
    memory.close()
    records.close()


def helper_tests():
    memory = CaseMemory(TMP / "helper-cases.sqlite")
    memory.add_case("case", "Azores", "3", "Statements")
    claims = [
        {"source": "Outlook", "value": "New owner", "as_of": "2026-12-01"},
        {"source": "WeConnectU", "value": "Old owner", "as_of": "2026-10-01"},
    ]
    settled = settle("records", claims)
    check(
        "context helpers: trusted source leads and a newer disagreement is asked about",
        settled["value"] == "Old owner" and settled["ask"],
    )
    count_before = memory.counts()
    suggestion = suggest_case(
        {"subject": "Azores unit 3", "text": "Please send statements"},
        {"Azores", "Azores Bay"},
        memory,
    )
    check(
        "context helpers: a new message only suggests a place",
        suggestion["cases"] == ["case"] and memory.counts() == count_before and len(memory.cases()) == 1,
    )
    memory.close()


if __name__ == "__main__":
    main_context()
    adapter_tests()
    helper_tests()
    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    raise SystemExit(0 if all(RESULTS) else 1)
