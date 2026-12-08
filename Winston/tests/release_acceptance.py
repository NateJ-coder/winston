"""Run Winston's direct-call release candidate through an isolated Pi state path."""
from __future__ import annotations

import email
import email.policy
import hashlib
import io
import json
import os
import queue
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import openpyxl
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
os.environ["WINSTON_HOME"] = str(
    Path(tempfile.mkdtemp(prefix="winston-release-home-")) / "home"
)
os.environ["WINSTON_DRAFTS"] = str(
    Path(os.environ["WINSTON_HOME"]).parent / "drafts"
)
os.environ["WINSTON_BACKOFF_BASE"] = "0.3"
os.environ["WINSTON_BACKOFF_CAP"] = "2"
sys.path[:0] = [str(HERE), str(HERE.parent), str(PROJECT / "pi")]

from winston import docsearch, fileindex, screenbundle  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.fixtures import create_sample_folder  # noqa: E402
from winston.jobs import azores, files  # noqa: E402
from winston.transport import SshTransport, TransientError  # noqa: E402
from winston.worker import Worker  # noqa: E402
import winston.worker as worker_module  # noqa: E402


PI_HOST = os.environ.get("WINSTON_ACCEPTANCE_PI_HOST", "192.168.3.234")
PI_USER = os.environ.get("WINSTON_ACCEPTANCE_PI_USER", "winstonadmin")
SSH_HOST = os.environ.get("WINSTON_ACCEPTANCE_SSH_HOST", "winston-admin")
REMOTE = "/home/winstonadmin/winston-acceptance-20261207"
REMOTE_STATE = os.environ.get(
    "WINSTON_ACCEPTANCE_REMOTE_STATE",
    REMOTE + "/state-" + time.strftime("%Y%m%d-%H%M%S"),
)
REMOTE_TOOL = REMOTE + "/bin/winston_jobs.py"
REMOTE_GATE = REMOTE + "/bin/winston_job_gate.py"
DEVICE = "win-7f64990dd9b7"
FIXTURES = Path(os.environ["WINSTON_HOME"]).parent / "files"
RESULTS = []
GATE_PROCESSES = []
RUNS = {}
HOLD = {}
ACTIVE_WORKER = None


def check(name, condition, detail="", label="REAL"):
    RESULTS.append({"check": name, "pass": bool(condition), "detail": detail, "label": label})
    print(f"{'PASS' if condition else 'FAIL'} [{label}] {name}"
          + (f" - {detail}" if detail else ""), flush=True)


def remote_cli(*args, expected=(0,)):
    command = [
        "python3", REMOTE_TOOL, "--state-dir", REMOTE_STATE, "--json", *map(str, args)
    ]
    shell = " ".join(shlex.quote(part) for part in command)
    completed = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
         "-o", f"HostName={PI_HOST}", SSH_HOST, shell],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if completed.returncode not in expected:
        raise AssertionError(
            f"remote command failed ({completed.returncode}): {completed.stderr or completed.stdout}"
        )
    payload = completed.stdout.strip()
    return json.loads(payload) if payload else {}


class RemoteGateTransport(SshTransport):
    label = f"Isolated Pi gate over Nathan-to-Pi SSH ({PI_HOST})"

    def connect(self):
        self.close()
        command = " ".join(shlex.quote(part) for part in [
            "python3", REMOTE_GATE, "--device", DEVICE, "--state-dir", REMOTE_STATE
        ])
        self.proc = subprocess.Popen(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
             "-o", f"HostName={PI_HOST}", SSH_HOST, command],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1,
        )
        GATE_PROCESSES.append(self.proc)
        self._lines, self._stderr = queue.Queue(), []
        threading.Thread(target=self._pump, args=(self.proc.stdout, self._lines),
                         daemon=True).start()
        threading.Thread(target=self._pump_err, args=(self.proc.stderr,),
                         daemon=True).start()
        return self.request(
            {"op": "hello", "device": self.device_id, "version": "0.1.0"},
            timeout=20,
        )


class DiskDesktopHelper:
    """Complete visible work as an explicitly simulated disk-only handoff."""

    def __init__(self, store):
        self.store = store
        self.stop = threading.Event()
        self.rows = []
        self.thread = threading.Thread(target=self.run, daemon=True, name="release-disk-desktop")

    def run(self):
        while not self.stop.is_set():
            row = self.store.next_desktop_request()
            if not row:
                self.stop.wait(0.1)
                continue
            self.store.mark_desktop_request(row["id"], "running")
            try:
                if row["kind"] == "watch_screen":
                    bundle = screenbundle.watch_frames(
                        duration=float(row["payload"]["duration"]),
                        interval=float(row["payload"]["interval"]),
                    )
                    screenbundle.preload_watch(bundle)
                elif row["kind"] == "open_file":
                    path = Path(row["payload"]["path"])
                    if not path.is_file():
                        raise RuntimeError("Desktop target is missing")
                    if hashlib.sha256(path.read_bytes()).hexdigest() != row["payload"]["sha256"]:
                        raise RuntimeError("Desktop target changed")
                self.rows.append(row | {
                    "visibility": "disk_verified_only",
                    "signed_in_desktop_visible": False,
                })
                self.store.mark_desktop_request(row["id"], "done")
            except Exception as exc:
                self.store.mark_desktop_request(row["id"], "failed", f"{type(exc).__name__}: {exc}")


def counted_run(original):
    def run(job_id, params, ctx):
        RUNS[job_id] = RUNS.get(job_id, 0) + 1
        if job_id in HOLD:
            HOLD[job_id].wait(30)
        return original(job_id, params, ctx)
    return run


def wait_for(job_id, terminal=True, timeout=90):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = remote_cli("status", job_id)
        if (terminal and last["state"] in ("completed", "partial", "failed", "rejected")) or (
            not terminal and last["state"] in ("needs_input", "waiting_folder", "completed", "failed")
        ):
            return last
        time.sleep(0.2)
    raise AssertionError(f"Timed out waiting for {job_id}: {last}")


def call(tool, values, request_id, approved=False):
    args = [
        "call", tool, "--device", DEVICE, "--inputs-json", json.dumps(values),
        "--request-id", request_id,
    ]
    result = remote_cli(*args)
    if approved and result.get("state") == "pending":
        if ACTIVE_WORKER is None:
            raise AssertionError("Trusted local approval requires a running Winston worker")
        deadline = time.time() + 15
        while time.time() < deadline:
            row = next(
                (x for x in ACTIVE_WORKER.store.approval_requests()
                 if x["id"] == result["approval_id"]),
                None,
            )
            if row:
                ACTIVE_WORKER.store.approve_request(row["id"])
                try:
                    confirmed = ACTIVE_WORKER.approve_pending(row["id"])
                except Exception:
                    ACTIVE_WORKER.store.finish_approval_request(row["id"], "unresolved")
                    reconnect_deadline = time.time() + 45
                    while (
                        time.time() < reconnect_deadline
                        and ACTIVE_WORKER.state.get("code") != "connected"
                    ):
                        time.sleep(0.2)
                    if ACTIVE_WORKER.state.get("code") != "connected":
                        raise
                    if not ACTIVE_WORKER.store.approve_request(row["id"]):
                        # Reconciliation may already have observed the first ack.
                        current = next(
                            (x for x in ACTIVE_WORKER.store.approval_requests()
                             if x["id"] == row["id"]),
                            None,
                        )
                        if not current or current["status"] != "released":
                            raise
                        confirmed = {}
                    else:
                        confirmed = ACTIVE_WORKER.approve_pending(row["id"])
                ACTIVE_WORKER.store.finish_approval_request(row["id"], "released")
                if "job_id" not in confirmed:
                    queued = [
                        item for item in remote_cli("jobs", "--device", DEVICE)
                        if item.get("request_id") == request_id
                    ]
                    if not queued:
                        raise AssertionError(
                            f"Pi confirmed {row['id']} but returned no job for {request_id}"
                        )
                    confirmed["job_id"] = queued[-1]["job_id"]
                return confirmed
            time.sleep(0.1)
        raise AssertionError("Pending approval did not reach the Windows local UI")
    return result


def make_fixtures():
    root = create_sample_folder(FIXTURES.parent / "sample-parent")
    root.rename(FIXTURES)
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Bills"
    for row in (
        ["Property", "Year", "Status"],
        ["Azores Unit 3", 2022, "FINAL"],
        ["Amount", 12345, "Synthetic"],
    ):
        sheet.append(row)
    workbook.save(FIXTURES / "Azores Unit 3 review.xlsx")
    image = Image.new("RGB", (700, 220), "white")
    draw = ImageDraw.Draw(image)
    draw.text((25, 35), "WINSTON SYNTHETIC INVOICE", fill="black")
    draw.text((25, 90), "Azores Unit 3 - Year 2022 - Final", fill="black")
    image.save(FIXTURES / "Synthetic invoice.png")
    (FIXTURES / "unreadable.txt").write_text("approved synthetic note", encoding="utf-8")
    return root


def ref(path):
    return docsearch.make_ref("work-documents", path.name, hashlib.sha256(path.read_bytes()).hexdigest())


def main():
    make_fixtures()
    notes = Path(os.environ["WINSTON_HOME"]).parent / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    files._notes_dir = lambda: notes
    remote_cli("device-add", DEVICE, "--root", "work-documents",
               "--label", "Nathan-laptop-acceptance-worker")
    catalog = remote_cli("discover", "--device", DEVICE)
    check("Pi discovery names Nathan's laptop and the 14 controlled tools",
          catalog["target_device"] == DEVICE and len(catalog["tools"]) == 14,
          catalog["catalog_version"])
    unavailable = remote_cli("call", "outlook_draft", "--device", DEVICE,
                             "--inputs-json", json.dumps({"reply_to": "m1", "body": "x"}),
                             "--request-id", "unavailable-outlook")
    check("a proposed tool is explicit unavailable and queues no job",
          unavailable["state"] == "unavailable" and not unavailable["ok"])

    docsearch.register_root("work-documents", str(FIXTURES))
    fileindex.register_roots({"work-documents": str(FIXTURES)})
    scan = fileindex.refresh(DEVICE)
    check("Nathan's isolated file catalog is complete on approved synthetic data",
          scan["complete"] and not scan["errors"], str(scan["files_indexed"]))

    cfg = Config()
    cfg.set("device_id", DEVICE)
    cfg.set("mode", "pi")
    cfg.update_pi(host=PI_HOST, port=22, user=PI_USER, enrolled=True)
    cfg.set("screen_analysis_enabled", True)
    cfg.set("drafts_dir", str(Path(os.environ["WINSTON_DRAFTS"])))
    cfg.set_root("work-documents", "Nathan acceptance fixtures", str(FIXTURES))
    worker_module.SshTransport = RemoteGateTransport
    for kind, runner in list(worker_module.JOB_KINDS.items()):
        worker_module.JOB_KINDS[kind] = counted_run(runner)
    helper = None
    global ACTIVE_WORKER
    worker = Worker(cfg)
    ACTIVE_WORKER = worker
    worker.start()
    helper = DiskDesktopHelper(worker.store)
    helper.thread.start()

    try:
        # A representative normal call and ambiguity/failure for each implemented kind.
        search = call("doc_search", {
            "description": "Find final 2022 financial statements for Unit 3 at Azores",
            "folder": "work-documents",
        }, "whole-search-1")
        search_result = wait_for(search["job_id"])
        candidates = search_result["result"]["candidates"]
        correct = next(c for c in candidates if "Financial Statements 2022 - FINAL.pdf" in c["path"])
        full_search = worker.store.get(search["job_id"])["result"]["report"]
        decoy = next(c for c in full_search["excluded"] if "from agent" in c["path"])
        check("search finds the correct property/year despite a decoy",
              correct and "unit 5" in decoy["reason"].casefold(),
              "; ".join(c["path"] for c in candidates))

        retrieve = call("doc_retrieve", {
            "from_job": search["job_id"],
            "pick": candidates.index(correct) + 1,
        }, "whole-retrieve-1")
        retrieved = wait_for(retrieve["job_id"])
        check("the selected source version is hash-verified",
              retrieved["result"]["retrieval_status"] == "ok"
              and retrieved["result"]["sha256"] == correct["ref"].split("sha256=")[1])

        changed_source = FIXTURES / correct["path"]
        changed_source.write_bytes(changed_source.read_bytes() + b"\n% acceptance change\n")
        changed = call("doc_retrieve", {
            "from_job": search["job_id"],
            "pick": candidates.index(correct) + 1,
        }, "whole-retrieve-changed-1")
        changed_result = wait_for(changed["job_id"])
        check("a source changed after selection is reported, not silently used",
              changed_result["result"]["retrieval_status"] == "changed_since_search")
        changed_source.write_bytes(changed_source.read_bytes().removesuffix(
            b"\n% acceptance change\n"))

        review = FIXTURES / "Azores Unit 3 review.xlsx"
        review_ref = ref(review)
        opened = call("screen_open_file", {"ref": review_ref}, "open-review-1", approved=True)
        opened_result = wait_for(opened["job_id"])
        check("open-file verifies a reference through the Pi and records disk-only visibility",
              opened_result["state"] == "completed"
              and not helper.rows[-1]["signed_in_desktop_visible"])

        edited = call("file_edit_copy", {
            "ref": review_ref, "name": "Azores Unit 3 review edited.xlsx",
            "changes": [{"sheet": "Bills", "cell": "B2", "expect": 2022, "value": 2023}],
        }, "edit-review-1", approved=True)
        edited_result = wait_for(edited["job_id"])
        output_path = Path(edited_result["result"]["path"])
        reopened = openpyxl.load_workbook(output_path)
        check("an approved edit creates, reopens and inspects a new copy",
              reopened["Bills"]["B2"].value == 2023
              and edited_result["result"]["sha256"] == hashlib.sha256(output_path.read_bytes()).hexdigest())
        edit_replay = call("file_edit_copy", {
            "ref": review_ref, "name": "Azores Unit 3 review edited.xlsx",
            "changes": [{"sheet": "Bills", "cell": "B2", "expect": 2022, "value": 2023}],
        }, "edit-review-1", approved=True)
        check("replaying the same action returns one job and one resulting copy",
              edit_replay["job_id"] == edited["job_id"] and edit_replay["existing"],
              "no second output created")

        note = call("screen_summary_note", {
            "title": "Azores acceptance note",
            "body": "Synthetic Unit 3, 2022 source selected after ruling out the decoy.",
            "sources": [review_ref],
        }, "note-1")
        note_result = wait_for(note["job_id"])
        note_path = Path(note_result["result"]["path"])
        check("summary note is sourced and persisted",
              note_path.is_file() and review_ref in note_path.read_text(encoding="utf-8"))

        path_search = call("filepath_search", {
            "query": "Azores Unit 3 2022", "folder": "work-documents", "limit": 10,
        }, "path-search-1")
        path_result = wait_for(path_search["job_id"])
        check("indexed path/content search returns located evidence",
              bool(path_result["result"]["candidates"]))
        index_status = call("file_index_status", {}, "index-status-1")
        index_result = wait_for(index_status["job_id"])
        check("index status reports device catalog scope and coverage",
              index_result["result"]["files"]["total"] >= scan["files_indexed"])

        ocr = call("file_ocr", {"ref": ref(FIXTURES / "Synthetic invoice.png")},
                   "ocr-1", approved=True)
        ocr_result = wait_for(ocr["job_id"])
        check("local OCR reads the synthetic invoice without an AI model",
              "Azores Unit" in ocr_result["result"]["text"]
              and "2022" in ocr_result["result"]["text"])

        observed = call("screen_observe", {
            "question": "Read the synthetic acceptance screen", "display": 0,
        }, "screen-observe-1", approved=True)
        observed_result = wait_for(observed["job_id"])
        check("screen observation is one bounded local capture",
              observed_result["result"]["action"] == "screen_observe"
              and observed_result["result"]["sha256"])

        watched = call("screen_watch", {
            "question": "Describe the bounded acceptance interaction",
            "duration": 1, "interval": 0.5,
        }, "screen-watch-1", approved=True)
        watched_result = wait_for(watched["job_id"])
        check("bounded watch produces a private prebuilt bundle",
              watched_result["result"]["frames"])
        described = call("screen_describe_latest", {
            "question": "Describe the most recent evidence",
        }, "screen-describe-1", approved=True)
        described_result = wait_for(described["job_id"])
        check("selection/result description consumes the latest local bundle",
              described_result["result"]["kind"] == "screen_watch")

        trouble = call("troubleshoot", {
            "symptom": "Synthetic app has an error",
            "app": "AcceptanceFixture", "goal": "Complete the synthetic task",
        }, "troubleshoot-1", approved=True)
        trouble_waiting = wait_for(trouble["job_id"], terminal=False)
        check("troubleshooting is interactive and exposes actionable next input",
              trouble_waiting["state"] == "needs_input"
              and trouble_waiting["progress"]["text"])
        remote_cli("respond", trouble["job_id"], "--cancel",
                   "--reply-id", "troubleshoot-cancel-1")
        trouble_cancelled = wait_for(trouble["job_id"])
        check("interactive cancellation resumes and finishes the same job",
              trouble_cancelled["job_id"] == trouble["job_id"]
              and trouble_cancelled["request_id"] == "troubleshoot-1")

        # Full property-year-to-private-draft job.
        whole = call("azores_financials_draft", {
            "building": "Azores", "unit": "3", "years": [2021, 2022],
            "root_id": "work-documents", "owner_register": "Owners register.csv",
        }, "whole-draft-1")
        whole_result = wait_for(whole["job_id"])
        output = whole_result["result"]
        local_output = worker.store.get(whole["job_id"])["result"]
        draft = Path(output["draft_file"])
        combined = Path(local_output["combined_pdf"])
        message = email.message_from_bytes(draft.read_bytes(), policy=email.policy.default)
        attachment = next(message.iter_attachments()).get_content()
        check("whole job prepares one private owner draft with exact attachment bytes",
              output["recipient"] == "jane.sample@example.com"
              and local_output["sent"] is False
              and output["attachment"]["sha256"] == hashlib.sha256(attachment).hexdigest()
              == hashlib.sha256(combined.read_bytes()).hexdigest())
        check("draft verification records both selected years in order",
              output["attachment"]["page_years"] == [2021, 2021, 2022, 2022, 2022]
              and len(local_output["documents_considered"]) >= 5)

        # Inject a change after inspection but before the merge's version check.
        source = FIXTURES / "Financials" / "Unit 3 Azores - Financial Statements 2021 - FINAL.pdf"
        original_inspect = azores.inspect_pdf
        changed_once = {"done": False}

        def inspect_then_change(path, relative):
            info = original_inspect(path, relative)
            if path == source and not changed_once["done"]:
                path.write_bytes(path.read_bytes() + b"\n% mid-job version race\n")
                changed_once["done"] = True
            return info

        azores.inspect_pdf = inspect_then_change
        raced = call("azores_financials_draft", {
            "building": "Azores", "unit": "3", "years": [2021, 2022],
            "root_id": "work-documents", "owner_register": "Owners register.csv",
        }, "whole-draft-race-1")
        raced_result = wait_for(raced["job_id"])
        azores.inspect_pdf = original_inspect
        source.write_bytes(source.read_bytes().removesuffix(b"\n% mid-job version race\n"))
        check("a source change halfway through aborts and does not produce a replacement draft",
              changed_once["done"] and raced_result["state"] == "failed"
              and "changed while the job was running" in raced_result["message"],
              raced_result["message"])

        # A bounded disconnect/reconnect while completed work is held locally.
        hold_request = call("doc_search", {
            "description": "Acceptance disconnect search",
            "folder": "work-documents", "limit": 1,
        }, "disconnect-search-1")
        HOLD[hold_request["job_id"]] = threading.Event()
        deadline = time.time() + 30
        while hold_request["job_id"] not in RUNS and time.time() < deadline:
            time.sleep(0.1)
        GATE_PROCESSES[-1].kill()
        HOLD[hold_request["job_id"]].set()
        reconnect_result = wait_for(hold_request["job_id"])
        check("disconnect/reconnect delivers completed work once and reruns no result",
              RUNS[hold_request["job_id"]] == 1
              and reconnect_result["duplicate_reports"] == 0)

        # Submission-time validation supplies one meaningful failure for otherwise valid handlers.
        failures = [
            ("doc_retrieve", {"from_job": "missing-job", "pick": 1}),
            ("filepath_search", {"query": "", "folder": "work-documents"}),
            ("file_index_status", {"unexpected": True}),
            ("screen_open_file", {"ref": ""}),
            ("file_edit_copy", {"ref": review_ref, "name": "../unsafe.xlsx", "changes": []}),
            ("screen_summary_note", {"title": "", "body": "x"}),
            ("file_ocr", {"ref": ""}),
            ("screen_observe", {"question": "", "display": 0}),
            ("screen_watch", {"question": "x", "duration": 31}),
            ("screen_describe_latest", {"question": 7}),
            ("troubleshoot", {"symptom": ""}),
            ("azores_financials_draft", {
                "building": "Azores", "unit": "3", "years": [], "root_id": "work-documents",
            }),
        ]
        refused = 0
        for number, (tool, inputs) in enumerate(failures, 1):
            try:
                rejected = call(tool, inputs, f"invalid-{number}", approved=True)
            except (AssertionError, ValueError):
                refused += 1
                continue
            if wait_for(rejected["job_id"])["state"] in ("failed", "rejected"):
                refused += 1
        check("every release family has an actionable typed-input failure path",
              refused == len(failures), f"{refused}/{len(failures)} refused")

        # Queue work while stopped, then prove a new worker session catches it up.
        worker.stop()
        after_stop = call("doc_search", {
            "description": "Acceptance worker restart search",
            "folder": "work-documents", "limit": 1,
        }, "restart-search-1")
        worker = Worker(cfg)
        ACTIVE_WORKER = worker
        worker.start()
        after_restart = wait_for(after_stop["job_id"])
        replayed = call("doc_search", {
            "description": "Acceptance worker restart search",
            "folder": "work-documents", "limit": 1,
        }, "restart-search-1")
        check("sandbox worker restart catches queued work and replay adds no second action",
              after_restart["state"] in ("completed", "partial")
              and replayed["existing"] and replayed["job_id"] == after_stop["job_id"]
              and RUNS.get(after_stop["job_id"]) == 1)
    finally:
        if helper:
            helper.stop.set()
        worker.stop()

    passed = sum(item["pass"] for item in RESULTS)
    evidence = {
        "candidate": {
            "base_revision": "d3ba542fabbfb899d98c6e5c213af845d08b71e3",
            "catalog_version": catalog["catalog_version"],
            "target_device": DEVICE,
            "device_label": "Nathan-laptop-acceptance-worker",
        },
        "route": {
            "operator": f"{PI_USER}@{PI_HOST} -> python3 {REMOTE_TOOL}",
            "gate": f"{PI_USER}@{PI_HOST} -> python3 {REMOTE_GATE}",
            "state": REMOTE_STATE,
            "transport": "Nathan laptop Windows worker to isolated Pi gate over SSH/LAN",
            "desktop_visibility": "Synthetic open/edit/note actions verified on disk only; not claimed visible",
        },
        "checks": RESULTS,
        "passed": passed,
        "total": len(RESULTS),
        "runs": RUNS,
        "desktop_actions": helper.rows if helper else [],
    }
    out = PROJECT / "Winston" / "TEST-RESULTS-release-acceptance.json"
    out.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps({"passed": passed, "total": len(RESULTS), "evidence": str(out)}))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
