"""PROPOSAL, not wired in. Target: Winston/winston/jobs/files.py, then one new entry in worker.JOB_KINDS

Lets the Pi ask for the document tools that already exist in winston/filetools.py.
Every result goes to one folder he knows: Winston, inside Documents.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from winston import filetools, paths
from winston.jobs.azores import JobError

KIND = "file_job"
ACTIONS = {                     # tool: (function, needed, optional)
    "document_create": (filetools.create_document, {"name", "title", "paragraphs"}, {"table"}),
    "document_edit": (filetools.edit_document, {"ref", "name", "changes"}, set()),
    "workbook_create": (filetools.create_workbook, {"name", "sheets"}, set()),
    "workbook_edit": (filetools.edit_workbook, {"ref", "name", "changes"}, set()),
    "pdf_merge": (filetools.merge_pdfs, {"refs", "name"}, set()),
}


def results_folder() -> Path:
    """His real Documents folder, which OneDrive may have moved."""
    from win32com.shell import shell, shellcon
    return Path(shell.SHGetKnownFolderPath(shellcon.FOLDERID_Documents, 0, None)) / "Winston"


def free_name(folder: Path, name: str) -> str:
    """Letter.docx, then Letter (2).docx, as Windows does."""
    stem, ext = os.path.splitext(name)
    n, candidate = 1, name
    while (folder / candidate).exists():
        n += 1
        candidate = f"{stem} ({n}){ext}"
    return candidate


def run(job_id: str, params: dict, ctx, folder: Path | None = None, receipts: Path | None = None) -> dict:
    if not re.fullmatch(r"[\w-]{1,100}", job_id) or set(params) != {"action", "details"} or params["action"] not in ACTIONS:
        raise JobError("Unknown file request")
    details = params["details"]
    make, needed, optional = ACTIONS[params["action"]]
    if not isinstance(details, dict) or not needed <= set(details) <= needed | optional:
        raise JobError("Some details for that file are missing or not allowed")
    name = details["name"]
    if not isinstance(name, str) or not name or re.search(r'[\\/:*?"<>|]', name):
        raise JobError("That isn't a usable file name")
    folder, receipts = folder or results_folder(), receipts or paths.sub("file-receipts")
    receipt = receipts / f"{job_id}.json"
    if receipt.exists():                        # the Pi asked again after a lost connection
        return json.loads(receipt.read_text(encoding="utf-8")) | {"reused_existing_output": True}
    ctx.step("Make the file")
    try:
        made = make(out_dir=folder, **details | {"name": free_name(folder, name)})
    except filetools.FileToolError as e:
        raise JobError(str(e)) from None
    saved = Path(made["path"]).name
    result = {"job_id": job_id, "kind": KIND, "job_status": "completed", "headline": f"{saved} is in Documents, in the Winston folder.",
              "summary": {"name": saved, "sha256": made["sha256"], "size": made["size"], "renamed": saved != name}}
    receipts.mkdir(parents=True, exist_ok=True)
    part = receipt.with_suffix(".part")
    part.write_text(json.dumps(result), encoding="utf-8")
    os.replace(part, receipt)
    return result
