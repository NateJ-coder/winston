"""Screenworker file actions and copy-only output safety."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import docsearch  # noqa: E402
from winston.desktop import DesktopHelper, UnsupportedDesktopAction  # noqa: E402
from winston.jobs import azores, files  # noqa: E402


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail else ""), flush=True)


class Context:
    def __init__(self):
        self.steps, self.desktop = [], []

    def step(self, name):
        self.steps.append(name)

    def desktop_request(self, request_id, kind, payload, timeout=35):
        self.desktop.append((request_id, kind, payload))
        return {"status": "done"}


class App:
    def __init__(self):
        self.opened = 0
        self.tray = type("Tray", (), {"notify": lambda *args: None})()
        self.worker = type("Worker", (), {"event": lambda *args: None, "store": None})()
        self.cfg = type("Cfg", (), {"get": lambda self, key, default=None:
                                      True if key == "screen_analysis_enabled" else default})()

    def show_window(self):
        self.opened += 1


def main():
    temp = Path(tempfile.mkdtemp(prefix="winston-screenworker-"))
    source = temp / "documents"
    source.mkdir()
    target = source / "verified.txt"
    target.write_text("verified", encoding="utf-8")
    docsearch.register_root("screen-test", str(source))
    sha = docsearch.catalog.sha256(target)
    ref = docsearch.make_ref("screen-test", target.name, sha)

    ctx = Context()
    opened = files.run_open("open-job", {"ref": ref}, ctx)
    check("open job verifies and queues exactly one indexed reference",
          opened["summary"]["sha256"] == sha and len(ctx.desktop) == 1
          and ctx.desktop[0][1] == "open_file"
          and ctx.desktop[0][2]["path"] == str(target))

    target.write_text("changed", encoding="utf-8")
    try:
        files.run_open("stale-job", {"ref": ref}, Context())
        stale_refused = False
    except azores.JobError as exc:
        stale_refused = "changed since" in str(exc)
    check("stale reference is refused before desktop access", stale_refused)
    current_ref = docsearch.make_ref("screen-test", target.name, docsearch.catalog.sha256(target))

    notes = temp / "notes"
    notes.mkdir()
    with patch.object(files, "_notes_dir", return_value=notes):
        summary_ctx = Context()
        note = files.run_summary_note("note-job", {
            "title": "Genesis review", "body": "A source-backed summary.", "sources": [current_ref],
        }, summary_ctx)
        note_path = Path(note["summary"]["path"])
        before = note_path.read_bytes()
        try:
            files.run_summary_note("note-job-2", {
                "title": "Genesis review", "body": "Do not overwrite.", "sources": [],
            }, Context())
            refused = False
        except azores.JobError:
            refused = True
        check("summary note is created once and never overwritten",
              refused and note_path.read_bytes() == before and len(summary_ctx.desktop) == 1
              and summary_ctx.desktop[0][2]["application"] == "notepad")
        again_ctx = Context()
        again = files.run_summary_note("note-job", {
            "title": "Genesis review", "body": "A source-backed summary.", "sources": [current_ref],
        }, again_ctx)
        check("the same note job run again after a restart reopens its own note instead of refusing",
              again["headline"].startswith("Note from before the restart") and note_path.read_bytes() == before
              and len(again_ctx.desktop) == 1)
        try:
            files.run_summary_note("stale-source-note", {
                "title": "Stale source", "body": "Must not be written.", "sources": [ref],
            }, Context())
            source_refused = False
        except azores.JobError:
            source_refused = not (notes / "Stale source.txt").exists()
        check("summary notes refuse stale source references without writing", source_refused)

    desktop = DesktopHelper(App())
    target_hash = docsearch.catalog.sha256(target)
    with patch.object(os, "startfile") as start:
        desktop._execute({"kind": "open_file", "payload": {"path": str(target), "sha256": target_hash}})
        start.assert_called_once_with(str(target))
    check("desktop helper opens only the verified local path supplied by the worker", start.call_count == 1)

    with patch("subprocess.Popen") as popen:
        desktop._execute({"kind": "open_file", "payload": {
            "path": str(note_path), "application": "notepad",
            "sha256": note["summary"]["sha256"],
        }})
        popen.assert_called_once_with(["notepad.exe", str(note_path)])
    check("summary notes use the registered Notepad action", popen.call_count == 1)

    with patch.object(os, "startfile") as start:
        try:
            desktop._execute({"kind": "open_file", "payload": {
                "path": str(target), "sha256": "0" * 64,
            }})
            change_refused = False
        except RuntimeError as exc:
            change_refused = "changed after verification" in str(exc)
    check("desktop launch refuses a path changed after worker verification",
          change_refused and start.call_count == 0)

    observe_ctx = Context()
    observe_ctx.w = type("Worker", (), {"cfg": type(
        "Cfg", (), {"get": lambda self, key, default=None: True if key == "screen_analysis_enabled" else default}
    )()})()
    with patch.object(files.screenvision, "inspect_screen", return_value={
        "sha256": "a" * 64, "width": 1920, "height": 1080,
        "text": "Abstract shape: red circle over blue square.",
        "ocr": {"available": True, "engine": "tesseract", "chars": 43},
    }) as capture:
        observed = files.run_observe("screen-job", {
            "question": "Describe the abstract test object", "display": 2,
        }, observe_ctx)
    check("explicit screen observation is a one-capture typed job",
          capture.call_count == 1 and observed["summary"]["display"] == 2
          and "no image was retained" in observed["headline"])

    disabled_ctx = Context()
    disabled_ctx.w = type("Worker", (), {"cfg": type(
        "Cfg", (), {"get": lambda self, key, default=None: False}
    )()})()
    try:
        files.run_observe("screen-disabled", {"question": "Look"}, disabled_ctx)
        disabled_refused = False
    except azores.JobError:
        disabled_refused = True
    check("screen capture stays disabled by default", disabled_refused)

    bundle = {
        "kind": "screen_selection", "expires": 4102444800,
        "whole_screen": {"path": "whole.png", "sha256": "a" * 64},
        "selection": {"path": "selection.png", "sha256": "b" * 64},
        "preload": {"items": [{"view": "whole_screen", "text": "Window context"},
                              {"view": "selection", "text": "Selected detail"}]},
        "frames": [],
    }
    describe_ctx = Context()
    describe_ctx.w = observe_ctx.w
    with patch.object(files.screenbundle, "latest", return_value=bundle), \
         patch.object(files.screenvision, "vision_analyse_bundle", return_value={
             "answer": "The selected area is a detail of the larger window.",
             "confidence": 0.91,
         }):
        describe_ctx.w.cfg.get = lambda key, default=None: (
            "http://127.0.0.1:8765/analyse" if key == "vision_provider_url"
            else True if key == "screen_analysis_enabled" else default
        )
        described = files.run_describe_latest(
            "describe-job", {"question": "Explain the selected detail."}, describe_ctx
        )
    check("selection description tool pairs whole-screen and selected-area evidence",
          described["summary"]["vision"]["confidence"] == 0.91
          and len(described["summary"]["ocr"]) == 2
          and described["summary"]["selection"]["sha256"] == "b" * 64)

    review, status, explained = [], [], []
    with patch.object(files.screenbundle, "select_rectangle", create=True) as select, \
         patch.object(files.screenbundle, "create_selection_bundle", return_value=bundle) as make, \
         patch.object(files.screenbundle, "preload_selection", return_value=bundle) as preload, \
         patch.object(files.screenoverlay, "selecting",
                      return_value=lambda: status.append(make.call_count) or True), \
         patch.object(files.screenoverlay, "present_selection", side_effect=review.append), \
         patch.object(DesktopHelper, "_explain", side_effect=explained.append):
        select.return_value = {"bounds": [10, 20, 300, 220]}
        desktop._execute({"kind": "select_screen", "payload": {}})
    check("completed crosshair selection shows a two-image review asynchronously",
          make.call_count == 1 and preload.call_count == 1 and review == [bundle] and explained == [bundle])
    check("selecting status comes down before the screen is captured", status == [0])

    with patch.object(files.screenbundle, "select_rectangle",
                      return_value={"bounds": [10, 20, 300, 220]}), \
         patch.object(files.screenbundle, "create_selection_bundle") as make, \
         patch.object(files.screenoverlay, "selecting", return_value=lambda: False), \
         patch.object(files.screenoverlay, "observation") as told, \
         patch.object(files.screenoverlay, "present_selection") as present:
        refused = ""
        try:
            desktop._execute({"kind": "select_screen", "payload": {}})
        except UnsupportedDesktopAction as exc:
            refused = str(exc)
    check("an unconfirmed dismissal captures nothing and tells the user",
          "Nothing was captured" in refused and not make.called and not present.called
          and told.call_args.kwargs["phase"] == "not_captured")

    eyes, stopped = [], []
    with patch.object(files.screenoverlay, "watching", side_effect=lambda duration: (
        eyes.append(duration) or (lambda: stopped.append(True))
    )), patch.object(files.screenoverlay, "observation") as observation, \
         patch.object(files.screenbundle, "watch_frames", return_value={
        "frames": [{"path": "frame.png"}]
    }) as watch, patch.object(files.screenbundle, "preload_watch") as watch_preload:
        desktop._execute({"kind": "watch_screen", "payload": {
            "duration": 6, "interval": 1,
        }})
    check("watch eyes cover the capture lifecycle and stop afterwards",
          eyes == [6] and watch.call_count == 1 and watch_preload.call_count == 1
          and stopped == [True] and observation.call_count == 1)

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
