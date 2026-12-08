#!/usr/bin/env python3
"""Original voice casting with explicit budget and interruption safeguards."""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import shutil
import urllib.request
from pathlib import Path

import winston_voices as voices


API = "https://api.elevenlabs.io/v1"


def post_json(path, key, payload):
    request = urllib.request.Request(
        API + path, method="POST",
        data=json.dumps(payload).encode("utf-8"),
        headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.load(response)


def account(key):
    user = voices.request_json(API + "/user", key)
    if not isinstance(user, dict):
        raise ValueError("Provider account response is invalid")
    user_id, workspace_id = user.get("user_id"), user.get("workspace_id")
    if not isinstance(user_id, str) or not user_id or not isinstance(workspace_id, str) or not workspace_id:
        raise ValueError("Provider account identity is unavailable")
    subscription = user.get("subscription")
    if not isinstance(subscription, dict):
        raise ValueError("Provider subscription is unavailable")
    fields = ("character_count", "character_limit", "voice_slots_used", "voice_limit",
              "voice_add_edit_counter", "max_voice_add_edits")
    if any(type(subscription.get(name)) is not int or subscription[name] < 0 for name in fields):
        raise ValueError("Provider credit, slot or voice-add/edit limits are unavailable")
    if subscription.get("status") not in ("active", "trialing", "free"):
        raise ValueError("Provider subscription is not confirmed active")
    if (type(subscription.get("max_credit_limit_extension")) is not int
            or subscription["max_credit_limit_extension"] != 0):
        raise ValueError("Disable provider overage before casting; its limit was not confirmed as zero")
    return {
        "identity": hashlib.sha256((user_id + "\0" + workspace_id).encode("utf-8")).hexdigest(),
        "remaining": max(0, subscription["character_limit"] - subscription["character_count"]),
        "slots": max(0, subscription["voice_limit"] - subscription["voice_slots_used"]),
        "edits": max(0, subscription["max_voice_add_edits"] - subscription["voice_add_edit_counter"]),
    }


def write_json(path, value):
    temporary = path.with_suffix(".json.part")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def checked_preview(root, entry):
    clip = root / "clips" / (entry["slot"].casefold().replace(" ", "-") + ".mp3")
    if not clip.is_file():
        raise ValueError("Saved preview is missing; reconcile this casting before continuing")
    metadata = voices.inspect_clip(clip)
    if any(metadata[name] != entry.get(name) for name in ("sha256", "decoded_sha256", "duration_seconds")):
        raise ValueError("Saved preview has changed; reconcile this casting before continuing")
    return clip


def local_catalog(root):
    """Validate cached original voices without contacting the provider."""
    root = Path(root)
    path = root / "original-catalog.json"
    if not path.is_file():
        return {"voices": [], "pending": [], "playable": 0, "requested": len(voices.SLOTS)}
    catalog = json.loads(path.read_text(encoding="utf-8"))
    entries = catalog.get("voices")
    if not isinstance(entries, dict):
        raise ValueError("Original voice catalogue is invalid")
    ready, pending = [], []
    provider_ids, preview_ids, hashes, decoded_hashes = set(), set(), set(), set()
    for slot, entry in entries.items():
        if slot not in voices.SLOTS or not isinstance(entry, dict) or entry.get("slot") != slot:
            raise ValueError("Original voice catalogue contains an invalid slot")
        state = entry.get("state")
        if state != "complete":
            if state not in ("preview_ready", "requesting_design", "requesting_save", "rejected"):
                raise ValueError("Original voice catalogue contains an invalid state")
            pending.append({"slot": slot, "state": state})
            continue
        voice_id, preview_id = entry.get("voice_id"), entry.get("generated_voice_id")
        if not isinstance(voice_id, str) or not voice_id or not isinstance(preview_id, str) or not preview_id:
            raise ValueError("Original voice catalogue contains an invalid provider ID")
        checked_preview(root, entry)
        if (voice_id in provider_ids or preview_id in preview_ids or entry["sha256"] in hashes
                or entry["decoded_sha256"] in decoded_hashes):
            raise ValueError("Original voice catalogue contains duplicate IDs or preview audio")
        provider_ids.add(voice_id)
        preview_ids.add(preview_id)
        hashes.add(entry["sha256"])
        decoded_hashes.add(entry["decoded_sha256"])
        ready.append({"id": voice_id, "name": slot, "playable": True,
                      "sha256": entry["sha256"], "duration_seconds": entry["duration_seconds"]})
    return {"voices": ready, "pending": pending, "playable": len(ready), "requested": len(voices.SLOTS)}


def cached_preview(root, voice_id):
    catalog = local_catalog(root)
    matches = [voice for voice in catalog["voices"] if voice["id"] == voice_id]
    if len(matches) != 1:
        raise ValueError("Requested voice is not in the verified local catalogue")
    return Path(root) / "clips" / (matches[0]["name"].casefold().replace(" ", "-") + ".mp3")


def cast(root, key, slot, *, max_credits, request_ceiling, entitlement_confirmed):
    """Create one voice; ambiguous requests never automatically repeat."""
    if slot not in voices.SLOTS:
        raise ValueError("Unknown voice casting slot")
    if not entitlement_confirmed:
        raise ValueError("Voice Design entitlement must be confirmed before casting")
    if (type(max_credits) is not int or type(request_ceiling) is not int
            or max_credits <= 0 or request_ceiling <= 0 or request_ceiling > max_credits):
        raise ValueError("A positive approved credit budget and per-design ceiling are required")
    if not shutil.which("ffmpeg"):
        raise ValueError("ffmpeg is required before requesting voice previews")

    root = Path(root)
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock = root / ".casting-lock"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise ValueError("Casting is locked; verify no casting process is running before operator recovery") from exc
    try:
        return _cast_locked(root, key, slot, max_credits, request_ceiling)
    finally:
        lock.rmdir()


def _cast_locked(root, key, slot, max_credits, request_ceiling):
    path = root / "original-catalog.json"
    current_account = account(key)
    if path.exists():
        catalog = json.loads(path.read_text(encoding="utf-8"))
        if catalog.get("account") != current_account["identity"]:
            raise ValueError("Casting catalogue belongs to a different provider account")
        if catalog.get("max_credits") != max_credits or catalog.get("request_ceiling") != request_ceiling:
            raise ValueError("Casting budget differs from the original approved budget")
    else:
        catalog = {
            "account": current_account["identity"], "max_credits": max_credits,
            "request_ceiling": request_ceiling, "initial_remaining": current_account["remaining"],
            "credits_reserved": 0, "voices": {},
        }
        write_json(path, catalog)

    if catalog.get("budget_error"):
        raise ValueError("Casting budget needs operator reconciliation before further requests")
    entries = catalog["voices"]
    if any(item.get("state") in ("requesting_design", "requesting_save", "rejected")
           for item in entries.values()):
        raise ValueError("Previous provider request needs operator reconciliation; it will not be repeated")
    entry = entries.get(slot)
    if entry and entry["state"] == "complete":
        checked_preview(root, entry)
        return entry
    if entry and entry["state"] != "preview_ready":
        raise ValueError("Unknown casting state; operator reconciliation is required")

    if not entry:
        used = max(0, catalog["initial_remaining"] - current_account["remaining"])
        if (current_account["remaining"] < request_ceiling or used + request_ceiling > max_credits
                or catalog["credits_reserved"] + request_ceiling > max_credits):
            raise ValueError("The approved included-credit budget cannot cover another design")
        if current_account["slots"] < 1 or current_account["edits"] < 1:
            raise ValueError("The provider has no free voice slots or voice-add/edit allowance")
        entry = {"slot": slot, "state": "requesting_design",
                 "remaining_before_design": current_account["remaining"]}
        entries[slot] = entry
        catalog["credits_reserved"] += request_ceiling
        write_json(path, catalog)
        result = post_json("/text-to-voice/design", key, voices.design_payload(slot))
        if not isinstance(result, dict) or result.get("text") != voices.design_payload(slot)["text"]:
            raise ValueError("Provider preview text does not match the requested comparison")
        previews = result.get("previews")
        if not isinstance(previews, list) or not previews or not isinstance(previews[0], dict):
            raise ValueError("Provider did not return a usable voice preview")
        preview = previews[0]
        generated_id = preview.get("generated_voice_id")
        encoded = preview.get("audio_base_64")
        if not isinstance(generated_id, str) or not generated_id or not isinstance(encoded, str):
            raise ValueError("Provider preview is missing its ID or audio")
        try:
            audio = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Provider preview audio is not valid base64") from exc
        clips = root / "clips"
        clips.mkdir(mode=0o700, exist_ok=True)
        clip = clips / (slot.casefold().replace(" ", "-") + ".mp3")
        temporary = clip.with_suffix(".mp3.part")
        try:
            with temporary.open("wb") as handle:
                handle.write(audio)
                handle.flush()
                os.fsync(handle.fileno())
            metadata = voices.inspect_clip(temporary)
            os.replace(temporary, clip)
        finally:
            temporary.unlink(missing_ok=True)
        for other in entries.values():
            if other is entry:
                continue
            if (generated_id == other.get("generated_voice_id")
                    or metadata["sha256"] == other.get("sha256")
                    or metadata["decoded_sha256"] == other.get("decoded_sha256")):
                entry.update({"state": "rejected", "reason": "Preview duplicates another casting"})
                write_json(path, catalog)
                raise ValueError("Provider preview duplicates another casting; it is not counted")
        entry.update(metadata)
        entry.update({"state": "preview_ready", "generated_voice_id": generated_id})
        write_json(path, catalog)

    checked_preview(root, entry)
    current_account = account(key)
    if current_account["identity"] != catalog["account"]:
        raise ValueError("Casting catalogue belongs to a different provider account")
    if current_account["slots"] < 1 or current_account["edits"] < 1:
        raise ValueError("The provider has no free voice slots or voice-add/edit allowance; the preview remains saved")
    used = max(0, catalog["initial_remaining"] - current_account["remaining"])
    charged = max(0, entry["remaining_before_design"] - current_account["remaining"])
    if used > max_credits or charged > request_ceiling:
        catalog["budget_error"] = "Provider usage exceeded the approved budget or request ceiling"
        write_json(path, catalog)
        raise ValueError("Provider usage exceeded the approved budget or request ceiling; reconcile before continuing")
    entry["state"] = "requesting_save"
    write_json(path, catalog)
    result = post_json("/text-to-voice", key, voices.create_payload(slot, entry["generated_voice_id"]))
    voice_id = result.get("voice_id") if isinstance(result, dict) else None
    if not isinstance(voice_id, str) or not voice_id:
        raise ValueError("Provider did not return a saved voice ID; reconcile before retrying")
    if any(other is not entry and other.get("voice_id") == voice_id for other in entries.values()):
        raise ValueError("Provider returned a duplicate saved voice ID; reconcile before retrying")
    entry.update({"state": "complete", "voice_id": voice_id})
    write_json(path, catalog)
    return entry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--slot", choices=voices.SLOTS, required=True)
    parser.add_argument("--max-credits", type=int, required=True, help="Approved included-credit budget")
    parser.add_argument("--request-ceiling", type=int, required=True,
                        help="Provider-confirmed upper credit cost of one design request")
    parser.add_argument("--entitlement-confirmed", action="store_true")
    args = parser.parse_args()
    try:
        result = cast(args.root, voices.credential(), args.slot, max_credits=args.max_credits,
                      request_ceiling=args.request_ceiling, entitlement_confirmed=args.entitlement_confirmed)
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Casting stopped: {exc}") from exc
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
