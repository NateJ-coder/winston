"""file_edit_copy accepts the same references as Open and OCR, and says what a badly shaped change is missing."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-editcopy-")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from docx import Document  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from winston import docsearch  # noqa: E402
from winston.jobs import files  # noqa: E402
from winston.jobs.azores import JobError  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail else ""), flush=True)


class Context:
    def __init__(self):
        self.steps, self.desktop = [], []

    def step(self, name):
        self.steps.append(name)

    def desktop_request(self, request_id, kind, payload, timeout=35):
        self.desktop.append((request_id, kind, payload))
        return {"status": "done"}


def failure(call):
    try:
        call()
    except JobError as exc:
        return str(exc)
    return ""


def main():
    temp = Path(tempfile.mkdtemp(prefix="winston-editcopy-files-"))
    source, notes = temp / "documents", temp / "notes"
    source.mkdir()
    notes.mkdir()
    letter = Document()
    letter.add_paragraph("Meeting on the 14th of March.")
    letter.save(source / "letter.docx")
    book = Workbook()
    book.active.title = "Levies"
    book.active["B2"] = 1200
    book.save(source / "levies.xlsx")
    docsearch.register_root("edit-test", str(source))

    def catalog_bind(root, rel, path=None):
        """What fileindex.bind_reference returns for a filepath_search lead."""
        if not (source / rel).is_file():
            raise files.fileindex.CatalogError("Referenced file is no longer available")
        return {"ref": docsearch.make_ref(root, rel, docsearch.catalog.sha256(source / rel))}

    with patch.object(files, "_notes_dir", return_value=notes), \
            patch.object(files.fileindex, "bind_reference", side_effect=catalog_bind):
        ctx = Context()
        made = files.run_edit_copy("edit-word", {"ref": "edit-test:letter.docx", "name": "letter copy.docx",
                                                 "changes": [{"find": "14th", "replace": "15th"}]}, ctx)
        text = "\n".join(p.text for p in Document(made["summary"]["path"]).paragraphs)
        check("a filepath_search reference (no version) is bound and edited",
              "15th of March" in text and made["summary"]["source_ref"].startswith("edit-test:letter.docx#sha256="))
        check("the edited copy is opened and the original is untouched",
              ctx.desktop and ctx.desktop[-1][1] == "open_file"
              and "14th of March" in Document(source / "letter.docx").paragraphs[0].text)

        versioned = docsearch.make_ref("edit-test", "levies.xlsx", docsearch.catalog.sha256(source / "levies.xlsx"))
        made = files.run_edit_copy("edit-cells", {"ref": versioned, "name": "levies copy.xlsx",
                                                  "changes": [{"sheet": "Levies", "cell": "B2", "expect": 1200,
                                                               "value": 1350}]}, Context())
        check("a doc_search reference still works", load_workbook(made["summary"]["path"])["Levies"]["B2"].value == 1350)
        first_bytes = Path(made["summary"]["path"]).read_bytes()
        again = files.run_edit_copy("edit-cells", {"ref": versioned, "name": "levies copy.xlsx",
                                                   "changes": [{"sheet": "Levies", "cell": "B2", "expect": 1200,
                                                                "value": 1350}]}, Context())
        check("the same copy job run again after a restart reuses its own copy",
              "reused" in again["headline"] and Path(again["summary"]["path"]).read_bytes() == first_bytes)
        other = failure(lambda: files.run_edit_copy("edit-cells-other", {
            "ref": versioned, "name": "levies copy.xlsx",
            "changes": [{"sheet": "Levies", "cell": "B2", "expect": 1200, "value": 1}]}, Context()))
        check("another job with the same name is still refused", "already exists" in other, other)

        wrong_key = failure(lambda: files.run_edit_copy("edit-bad-key", {
            "ref": versioned, "name": "levies copy 2.xlsx",
            "changes": [{"sheet": "Levies", "cell": "B2", "expected": 1200, "value": 1}]}, Context()))
        check("a change with the wrong field name says which field is missing",
              "'expect'" in wrong_key and "sheet, cell, expect and value" in wrong_key, wrong_key)
        pairs = failure(lambda: files.run_edit_copy("edit-bad-shape", {
            "ref": "edit-test:letter.docx", "name": "letter copy 2.docx", "changes": [["14th", "15th"]]}, Context()))
        check("find/replace pairs sent as lists are explained", "find and replace" in pairs, pairs)
        gone = failure(lambda: files.run_edit_copy("edit-missing", {
            "ref": "edit-test:missing.docx", "name": "x.docx", "changes": [{"find": "a", "replace": "b"}]}, Context()))
        check("a reference to a missing file is refused before editing", bool(gone), gone)

    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
