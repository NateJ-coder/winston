"""Typed job: combine a unit's yearly financial statements and prepare the owner email draft.

Every decision is recorded in verification.json next to the draft so the
sources, recipient and sending mailbox can be shown before anything is sent.
This build only prepares a local draft (.eml); it never sends.
"""
from __future__ import annotations

import csv
import datetime as dt
import email
import email.policy
import hashlib
import io
import json
import re
import shutil
from email.message import EmailMessage
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from ..outlook import MAILBOX, SECOND_MAILBOX, ConnectionProblem

KIND = "azores_financials_draft"


class JobError(Exception):
    status = "failed"


class FolderUnavailable(JobError):
    status = "waiting_folder"


class NeedsInput(JobError):
    status = "needs_input"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _page_texts(path: Path) -> list[str]:
    reader = PdfReader(str(path))
    return [(p.extract_text() or "") for p in reader.pages]


UNIT_RE = re.compile(r"\bUnit\s+(\d+)\b", re.I)
YEAR_RE = re.compile(r"Financial year\s+(\d{4})", re.I)
STATUS_RE = re.compile(r"Status:\s*([A-Za-z]+)")


def inspect_pdf(path: Path, rel: str) -> dict:
    info = {"file": rel, "sha256": sha256(path)}
    try:
        pages = _page_texts(path)
    except Exception as e:  # unreadable or encrypted PDF
        info.update(readable=False, error=str(e)[:120], pages=0)
        return info
    info["readable"] = True
    info["pages"] = len(pages)
    per_page = []
    for t in pages:
        u = UNIT_RE.search(t)
        y = YEAR_RE.search(t)
        s = STATUS_RE.search(t)
        per_page.append({
            "unit": u.group(1) if u else None,
            "year": int(y.group(1)) if y else None,
            "status": s.group(1).upper() if s else None,
            "azores": "azores" in t.lower(),
            "superseded": "superseded" in t.lower(),
        })
    info["per_page"] = per_page
    first = per_page[0] if per_page else {}
    info["unit"] = first.get("unit")
    info["year"] = first.get("year")
    info["status"] = first.get("status")
    info["building_ok"] = all(p["azores"] for p in per_page) if per_page else False
    info["superseded"] = any(p["superseded"] for p in per_page)
    info["consistent"] = all(p["unit"] == info["unit"] and p["year"] == info["year"] for p in per_page)
    fn = UNIT_RE.search(Path(rel).name)
    info["filename_unit"] = fn.group(1) if fn else None
    return info


def decide(info: dict, building: str, unit: str, years: list[int]) -> tuple[bool, str]:
    if not info.get("readable"):
        return False, "Could not read PDF"
    if info["unit"] != unit:
        why = f"Pages say Unit {info['unit']}, not Unit {unit}"
        if info["filename_unit"] == unit:
            why += " (file name claims Unit %s - mislabelled decoy)" % unit
        return False, why
    if info["filename_unit"] and info["filename_unit"] != unit:
        return False, f"File name says Unit {info['filename_unit']}"
    if not info["building_ok"]:
        return False, f"Not a {building} document"
    if info["year"] not in years:
        return False, f"Year {info['year']} not requested"
    if not info["consistent"]:
        return False, "Pages mix different units or years"
    if info["status"] != "FINAL" or info["superseded"]:
        return False, f"Status {info['status']}" + (" - superseded" if info["superseded"] else "") + ", not the final version"
    return True, f"FINAL statement for {info['year']}, Unit {unit}, all {info['pages']} pages agree"


def resolve_owner(register: Path, building: str, unit: str, today: dt.date) -> dict:
    rows = []
    with open(register, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["building"].strip().lower() != building.lower() or r["unit"].strip() != unit:
                continue
            start = dt.date.fromisoformat(r["owned_from"].strip())
            end = r["owned_to"].strip()
            end = dt.date.fromisoformat(end) if end else None
            rows.append({**r, "_current": start <= today and (end is None or end >= today)})
    current = [r for r in rows if r["_current"]]
    if len(current) != 1:
        raise NeedsInput(f"Owner register lists {len(current)} current owners for Unit {unit} {building} - please confirm the owner")
    c = current[0]
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", c["owner_email"].strip()):
        raise NeedsInput("Current owner has no valid email address in the register")
    return {"name": c["owner_name"].strip(), "email": c["owner_email"].strip(),
            "owned_from": c["owned_from"].strip(),
            "previous_owners_ignored": [r["owner_name"].strip() for r in rows if not r["_current"]]}


def run(job_id: str, params: dict, ctx) -> dict:
    building = params["building"]
    unit = str(params["unit"])
    years = sorted(int(y) for y in params["years"])
    out_root = Path(ctx.drafts_dir)
    final_dir = out_root / job_id

    # Idempotency: a finished output for this job ID is reused, never rebuilt.
    existing = final_dir / "verification.json"
    if existing.exists():
        data = json.loads(existing.read_text(encoding="utf-8"))
        if data.get("job_id") == job_id:
            ctx.log(f"Output for {job_id} already exists - reusing it, no new draft created")
            data["reused_existing_output"] = True
            return ready_to_send(_save_outlook_draft(data, ctx, existing), ctx, params.get("then"))

    ctx.step("Finding the folder")
    root = ctx.root_path(params["root_id"])

    ctx.step("Reading the documents")
    docs = []
    for p in sorted(root.rglob("*.pdf")):
        docs.append((p, inspect_pdf(p, str(p.relative_to(root)))))
    if not docs:
        raise NeedsInput("No PDF documents found in the selected folder")

    ctx.step("Checking the unit, the years and the versions")
    considered, chosen = [], {}
    for p, info in docs:
        ok, why = decide(info, building, unit, years)
        considered.append({"file": info["file"], "accepted": ok, "reason": why, "pages": info.get("pages"),
                           "sha256": info["sha256"]})
        if ok:
            chosen.setdefault(info["year"], []).append((p, info))
    for y in years:
        if y not in chosen:
            raise NeedsInput(f"No final {y} statement for Unit {unit} {building} was found")
        if len(chosen[y]) > 1:
            raise NeedsInput(f"More than one final {y} statement for Unit {unit} - please choose: "
                             + ", ".join(i['file'] for _, i in chosen[y]))

    ctx.step("Finding the current owner")
    reg_path = root / params.get("owner_register", "Owners register.csv")
    if not reg_path.exists():
        raise NeedsInput("Owner register not found in the selected folder")
    owner = resolve_owner(reg_path, building, unit, ctx.today())

    ctx.step("Putting the statements together in order")
    partial = out_root / f".{job_id}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    sources = []
    writer = PdfWriter()
    for y in years:
        p, info = chosen[y][0]
        if sha256(p) != info["sha256"]:
            raise JobError(f"{info['file']} changed while the job was running - start again")
        writer.append(str(p))
        sources.append({"year": y, "file": info["file"], "root_id": params["root_id"],
                        "pages": info["pages"], "sha256": info["sha256"]})
    attach_name = f"Unit {unit} {building} - Financial Statements {years[0]}-{years[-1]}.pdf"
    merged = partial / attach_name
    with open(merged, "wb") as f:
        writer.write(f)

    ctx.step("Checking every page")
    merged_pages = _page_texts(merged)
    expected = sum(s["pages"] for s in sources)
    if len(merged_pages) != expected:
        raise JobError(f"Combined PDF has {len(merged_pages)} pages, expected {expected}")
    seq = []
    for t in merged_pages:
        u, y = UNIT_RE.search(t), YEAR_RE.search(t)
        if not u or u.group(1) != unit or not y:
            raise JobError("Combined PDF contains a page that is not for the requested unit")
        seq.append(int(y.group(1)))
    if seq != sorted(seq) or sorted(set(seq)) != years:
        raise JobError(f"Combined PDF page years out of order: {seq}")
    merged_hash = sha256(merged)

    ctx.step("Writing the email draft")
    sender = pick_sender(ctx)
    msg = EmailMessage()
    msg["From"] = f'{sender["name"]} <{sender["address"]}>'
    msg["To"] = f'{owner["name"]} <{owner["email"]}>'
    which = " and ".join(str(y) for y in dict.fromkeys((years[0], years[-1])))
    msg["Subject"] = f"Unit {unit} {building} - financial statements {which}"
    msg["X-Unsent"] = "1"  # Outlook opens this as an unsent draft
    msg["X-Winston-Job"] = job_id
    first = owner["name"].split()[0]
    msg.set_content(
        f"Dear {first},\n\n"
        f"Please find attached the final financial statements for Unit {unit}, {building}, "
        f"for {which}" + (", combined into a single PDF in year order.\n\n" if len(years) > 1 else ".\n\n") +
        f"Kind regards,\n{sender['name']}\n")
    msg.add_attachment(merged.read_bytes(), maintype="application", subtype="pdf", filename=attach_name)
    draft_name = f"Unit {unit} {building} - {years[0]}-{years[-1]} financials - DRAFT.eml"
    draft = partial / draft_name
    draft.write_bytes(msg.as_bytes(policy=email.policy.SMTP))

    ctx.step("Checking the attachment")
    parsed = email.message_from_bytes(draft.read_bytes(), policy=email.policy.default)
    atts = [a for a in parsed.iter_attachments()]
    if len(atts) != 1:
        raise JobError(f"Draft has {len(atts)} attachments, expected 1")
    att_bytes = atts[0].get_content()
    att_hash = hashlib.sha256(att_bytes).hexdigest()
    if att_hash != merged_hash:
        raise JobError("Attachment in the draft does not match the verified combined PDF")
    att_reader = PdfReader(io.BytesIO(att_bytes))
    if len(att_reader.pages) != expected:
        raise JobError("Attachment page count does not match")
    att_years = [int(YEAR_RE.search(p.extract_text()).group(1)) for p in att_reader.pages]
    if parsed["To"].addresses[0].addr_spec != owner["email"]:
        raise JobError("Draft recipient does not match the resolved owner")

    result = {
        "job_id": job_id,
        "kind": KIND,
        "prepared_at": ctx.now_iso(),
        "request": {"building": building, "unit": unit, "years": years},
        "folder": {"root_id": params["root_id"], "label": ctx.root_label(params["root_id"])},
        "documents_considered": considered,
        "sources_in_order": sources,
        "owner": owner,
        "sending_mailbox": sender["address"],
        "recipient": owner["email"],
        "subject": str(parsed["Subject"]),
        "body": parsed.get_body(preferencelist=("plain",)).get_content(),
        "attachment": {"name": attach_name, "pages": len(att_reader.pages), "page_years": att_years,
                       "sha256": att_hash, "matches_combined_pdf": True},
        "approval_preview": {
            "to": [str(parsed["To"])],
            "cc": [],
            "bcc": [],
            "subject": str(parsed["Subject"]),
            "body": parsed.get_body(preferencelist=("plain",)).get_content(),
            "attachments": [{
                "name": attach_name, "sha256": att_hash, "bytes": len(att_bytes),
            }],
        },
        "draft_file": str(final_dir / draft_name),
        "combined_pdf": str(final_dir / attach_name),
        "sent": False,
        "note": "Local draft only. Nothing was sent.",
    }
    if ctx.simulated:
        result["demo"] = "LOCAL DEMO - synthetic documents and a simulated Pi job"
    (partial / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    ctx.step("Saving it")
    if final_dir.exists():  # leftover without a valid verification file
        shutil.rmtree(final_dir)
    partial.rename(final_dir)
    return ready_to_send(_save_outlook_draft(result, ctx, final_dir / "verification.json"), ctx, params.get("then"))


def pick_sender(ctx) -> dict:
    """The mailbox it goes from: the one he connected, or the invented one until he has."""
    connector = getattr(getattr(ctx, "w", None), "m365", None)
    if not ctx.simulated and connector and ctx.sender["address"] == "demo.sender@example.invalid":
        mailbox = connector.selected_draft_mailbox()
        if mailbox:
            return {"name": "Winston", "address": mailbox}
    return ctx.sender


def ready_to_send(result, ctx, then):
    """He said "draft" or he said "send". Only "send" marks it ready, and even then nothing goes before his yes on this PC."""
    from .. import preferences
    who = " and ".join(result.get("to_names") or [(result.get("owner") or {}).get("name") or result["recipient"]])
    what = f"“{result['subject']}” to {who}"
    if then != "send":
        return result | {"then": "draft", "send_ready": False,
                         "headline": f"Drafted, not sent: {what}. Say “send it” when you want it to go."}
    if ctx.simulated:
        why = "This is practice, so nothing goes out."
    elif preferences.get(ctx.w.cfg, "help_send") == "off":
        why = "Sending email is switched off in Settings."
    elif getattr(ctx.w, "m365", None) is None or result["sending_mailbox"].casefold() not in {MAILBOX, SECOND_MAILBOX}:
        why = "Your Outlook isn't connected for sending yet. You can do that in Settings."
    else:
        return result | {"then": "send", "send_ready": True, "headline": f"Ready to go: {what}. Check it on your PC and press Send it."}
    return result | {"then": "send", "send_ready": False, "headline": f"I've written {what}, but I can't send it. {why}"}


def _save_outlook_draft(result, ctx, verification):
    connector = getattr(getattr(ctx, "w", None), "m365", None)
    if not connector or ctx.simulated:
        result["outlook_draft"] = {"state": "local_only", "message": "Only the local unsent .eml was prepared."}
        return result
    try:
        draft = Path(result["draft_file"])
        message = email.message_from_bytes(draft.read_bytes(), policy=email.policy.default)
        if connector._message_preview(message) != result["approval_preview"]:
            raise ConnectionProblem("The local draft changed after verification. Rebuild and review it.")
        senders = [address.casefold() for _, address in email.utils.getaddresses(message.get_all("From", []))]
        if senders != [result["sending_mailbox"].casefold()]:
            raise ConnectionProblem("The local draft sender changed after verification.")
        outcome = connector.prepare_unsent_draft(
            job_id=result["job_id"], mailbox=result["sending_mailbox"],
            eml_path=draft, input_sha256=sha256(draft),
        )
    except (ConnectionProblem, OSError, ValueError) as error:
        outcome = {"state": "not_verified", "message": str(error)}
    result["outlook_draft"] = outcome
    temporary = verification.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2), encoding="utf-8")
    temporary.replace(verification)
    return result
