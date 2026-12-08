#!/usr/bin/env python3
"""Discover and cache twelve distinct ElevenLabs voices without playing them."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path


SLOTS = (
    "Quiet Valet", "Fireside", "Dry Wit", "London Steward",
    "Measured Counsel", "Old Library", "Night Porter", "Kindly Butler",
    "Crisp Morning", "Weathered Oak", "Understated Northern", "Formal Evening",
)
COMPARISON_LINE = "Good morning, Craige. Shall we look at your day?"
MODEL = "eleven_turbo_v2_5"
DESIGN_MODEL = "eleven_multilingual_ttv_v2"
DESIGN_DIRECTIONS = {
    "Quiet Valet": "Mature southern English baritone, soft onset, light grain and deliberate pauses. Easy to hear at low volume.",
    "Fireside": "Warm mid-low register with rounded vowels. Unhurried, reassuring cadence for the evening.",
    "Dry Wit": "Light London inflection, textured midrange, quick timing and a restrained smile on the final word.",
    "London Steward": "Older Londoner, forward resonance and clipped consonants. Direct and amiable.",
    "Measured Counsel": "Low, steady southern English voice. Give names, dates and figures space to register.",
    "Old Library": "Airy upper baritone with a weathered edge. Reflective, articulate delivery for longer passages.",
    "Night Porter": "Close, quiet bass with a little rasp. Gentle attacks and clear word endings.",
    "Kindly Butler": "Mature Midlands warmth, easy rhythm and a slight lift when offering help.",
    "Crisp Morning": "Brisk, bright English baritone. Short pauses and clean articulation for the day's first briefing.",
    "Weathered Oak": "Broad low register, the most gravel in the collection. Patient phrasing without a growl.",
    "Understated Northern": "Soft Yorkshire inflection, level pitch, economical phrasing and a dry sense of humour.",
    "Formal Evening": "Polished English diction, smooth lower-middle register, stately pauses and a discreet downward finish.",
}


def design_payload(slot):
    if slot not in DESIGN_DIRECTIONS:
        raise ValueError("Unknown voice casting slot")
    # Voice Design requires at least 100 characters; repeat the same neutral line.
    return {
        "voice_description": DESIGN_DIRECTIONS[slot],
        "model_id": DESIGN_MODEL,
        "text": " ".join([COMPARISON_LINE] * 3),
    }


def create_payload(slot, generated_voice_id):
    if slot not in DESIGN_DIRECTIONS:
        raise ValueError("Unknown voice casting slot")
    if not isinstance(generated_voice_id, str) or not generated_voice_id.strip():
        raise ValueError("A generated preview ID is required")
    return {
        "voice_name": slot,
        "voice_description": DESIGN_DIRECTIONS[slot],
        "generated_voice_id": generated_voice_id,
        "labels": {"winston_slot": slot},
    }


def request_json(url, key):
    req = urllib.request.Request(url, headers={"xi-api-key": key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def preflight(key):
    subscription = request_json("https://api.elevenlabs.io/v1/user/subscription", key)
    models = request_json("https://api.elevenlabs.io/v1/models", key)
    fields = ("character_count", "character_limit", "voice_slots_used", "voice_limit")
    if any(type(subscription.get(name)) is not int or subscription[name] < 0 for name in fields):
        raise ValueError("Provider subscription response is missing usable character or voice-slot limits")
    if not isinstance(models, list):
        raise ValueError("Provider model response is not a list")
    return {
        "remaining_included_characters": max(0, subscription["character_limit"] - subscription["character_count"]),
        "configured_overage_limit": subscription.get("max_credit_limit_extension"),
        "voice_slots_available": max(0, subscription["voice_limit"] - subscription["voice_slots_used"]),
        "voice_add_edits_used": subscription.get("voice_add_edit_counter"),
        "voice_add_edits_limit": subscription.get("max_voice_add_edits"),
        "listed_tts_models": sorted(
            model["model_id"] for model in models
            if isinstance(model, dict) and isinstance(model.get("model_id"), str)
            and model.get("can_do_text_to_speech") is True
        ),
        "model_entitlement": "not established by model listing",
        "voice_design_entitlement": "not established by subscription or model listing",
    }


def agent_privacy(key, agent_id):
    if not isinstance(agent_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", agent_id):
        raise ValueError("A valid provider agent ID is required")
    response = request_json(f"https://api.elevenlabs.io/v1/convai/agents/{agent_id}", key)
    if not isinstance(response, dict) or response.get("agent_id") != agent_id:
        raise ValueError("Provider agent response does not match the requested agent")
    settings = response.get("platform_settings")
    privacy = settings.get("privacy") if isinstance(settings, dict) else None
    if not isinstance(privacy, dict):
        raise ValueError("Provider agent privacy settings are unavailable")
    retention = privacy.get("retention_days")
    record_voice = privacy.get("record_voice")
    if type(retention) is not int or type(record_voice) is not bool:
        raise ValueError("Provider retention or recording settings were not explicitly returned")
    zero_mode = privacy.get("zero_retention_mode")
    if zero_mode is not None and type(zero_mode) is not bool:
        raise ValueError("Provider zero-retention setting is invalid")
    return {
        "retention_days": retention,
        "record_voice": record_voice,
        "architecture_gate_passed": retention == 0 and record_voice is False,
        "zero_retention_mode": zero_mode,
        "note": "Zero days schedules deletion; it does not by itself establish Zero Retention Mode.",
    }


def credential():
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if directory:
        path = Path(directory) / "ELEVENLABS_API_KEY"
        if not path.is_file():
            raise ValueError("Missing systemd credential: ELEVENLABS_API_KEY")
        key = path.read_text(encoding="utf-8").strip()
    else:
        key = os.environ.get("ELEVENLABS_API_KEY", "")
    if not key or any(character.isspace() for character in key):
        raise ValueError("ELEVENLABS_API_KEY is unavailable or invalid in this service context")
    return key


def eligible_voices(payload):
    found = []
    seen = set()
    for item in payload.get("voices", []):
        voice_id = str(item.get("voice_id") or "")
        if not voice_id or voice_id in seen or item.get("available_for_tiers") == []:
            continue
        labels = item.get("labels") if isinstance(item.get("labels"), dict) else {}
        language = str(labels.get("language") or item.get("language") or "").lower()
        accent = str(labels.get("accent") or "").lower()
        if language and language not in ("en", "english") and not language.startswith("en-"):
            continue
        if str(labels.get("gender") or "").strip().lower() != "male":
            continue
        if not any(region in accent for region in ("british", "england", "london", "yorkshire", "received pronunciation")):
            continue
        if str(labels.get("age") or "").strip().lower() in {"young", "child", "teen", "teenager"}:
            continue
        seen.add(voice_id)
        found.append({
            "id": voice_id,
            "name": str(item.get("name") or voice_id),
            "description": str(item.get("description") or ""),
            "labels": labels,
            "accent": accent,
        })
    return found


def score(slot, voice):
    words = (voice["name"] + " " + voice["description"] + " " + " ".join(
        f"{key} {value}" for key, value in voice["labels"].items()
    )).lower()
    score = 0
    for hint in slot.lower().replace("butler", "").replace("understated", "").split():
        if hint and hint in words:
            score += 8
    if "english" in words or "british" in words or "northern" in words:
        score += 3
    if any(term in words for term in ("male", "man", "mature", "middle aged")):
        score += 2
    if any(term in words for term in ("young", "child", "teen")):
        score -= 10
    return score, voice["name"].casefold(), voice["id"]


def assign(payload):
    available = eligible_voices(payload)
    remaining = list(available)
    selected = []
    for slot in SLOTS:
        if not remaining:
            break
        voice = max(remaining, key=lambda item: score(slot, item))
        selected.append({
            "slot": slot, "id": voice["id"], "provider_name": voice["name"],
            "labels": voice["labels"], "distinct": True,
        })
        remaining.remove(voice)
    return {
        "slots": SLOTS,
        "voices": selected,
        "working": len(selected),
        "requested": len(SLOTS),
        "gap": max(0, len(SLOTS) - len(selected)),
        "playable": 0,
        "state": "discovered" if len(selected) == len(SLOTS) else "partial",
    }


def inspect_clip(path):
    """Decode a comparison clip and reject empty, silent or invalid audio."""
    try:
        decoded = subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", str(path),
             "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Voice preview could not be decoded with ffmpeg") from exc
    if len(decoded) < 8000 or len(decoded) % 2:
        raise ValueError("Voice preview is too short or has invalid decoded audio")
    if not any(decoded):
        raise ValueError("Voice preview contains only silence")
    return {
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "decoded_sha256": hashlib.sha256(decoded).hexdigest(),
        "duration_seconds": len(decoded) / 32000,
    }


def synthesize(key, voice_id, output_path):
    request = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
        method="POST",
        data=json.dumps({
            "text": COMPARISON_LINE, "model_id": MODEL,
            "voice_settings": {"stability": 0.72, "similarity_boost": 0.72},
        }).encode(),
        headers={
            "xi-api-key": key, "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        audio = response.read()
    if len(audio) < 1024 or not any(audio[:32]):
        raise ValueError("Provider returned an empty or invalid audio preview")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    staging = output_path.with_suffix(output_path.suffix + ".part")
    try:
        staging.write_bytes(audio)
        metadata = inspect_clip(staging)
        staging.replace(output_path)
    finally:
        staging.unlink(missing_ok=True)
    return metadata


def refresh(root, key, synth=False):
    if synth and not shutil.which("ffmpeg"):
        raise ValueError("ffmpeg is required before requesting any voice previews")
    root = Path(root)
    catalog = assign(request_json("https://api.elevenlabs.io/v1/voices", key))
    catalog["provenance"] = "account voice discovery; not original voice design"
    catalog["original_designed"] = False
    catalog_path = root / "catalog.json"
    previous = {}
    if catalog_path.is_file():
        old = json.loads(catalog_path.read_text(encoding="utf-8"))
        if old.get("line") == COMPARISON_LINE and old.get("model") == MODEL:
            previous = {voice["slot"]: voice for voice in old.get("voices", [])}
    catalog["line"] = COMPARISON_LINE
    catalog["model"] = MODEL
    hashes = set()
    decoded_hashes = set()
    for voice in catalog["voices"]:
        voice["clip"] = str(root / "clips" / f"{voice['slot'].casefold().replace(' ', '-')}.mp3")
        clip = Path(voice["clip"])
        cached = previous.get(voice["slot"], {})
        metadata = None
        if cached.get("id") == voice["id"] and clip.is_file():
            try:
                inspected = inspect_clip(clip)
            except ValueError:
                inspected = None
            if inspected and inspected["sha256"] in (cached.get("sha256"), cached.get("duplicate_sha256")):
                metadata = inspected
        if metadata:
            if metadata["sha256"] in hashes or metadata["decoded_sha256"] in decoded_hashes:
                voice["error"] = "Preview duplicates another voice's audio; not counted as playable"
                voice["duplicate_sha256"] = metadata["sha256"]
                continue
            hashes.add(metadata["sha256"])
            decoded_hashes.add(metadata["decoded_sha256"])
            voice.update(metadata)
    root.mkdir(parents=True, exist_ok=True)

    def save():
        catalog["playable"] = sum("sha256" in voice for voice in catalog["voices"])
        if catalog["playable"] == len(SLOTS):
            catalog["state"] = "discovered_previews_ready"
        temporary = catalog_path.with_suffix(".json.part")
        try:
            temporary.write_text(json.dumps(catalog, indent=2), encoding="utf-8")
            temporary.replace(catalog_path)
        finally:
            temporary.unlink(missing_ok=True)

    save()
    if synth:
        for voice in catalog["voices"]:
            if "sha256" in voice or "duplicate_sha256" in voice:
                continue
            metadata = synthesize(key, voice["id"], Path(voice["clip"]))
            if metadata["sha256"] in hashes or metadata["decoded_sha256"] in decoded_hashes:
                voice["error"] = "Preview duplicates another voice's audio; not counted as playable"
                voice["duplicate_sha256"] = metadata["sha256"]
            else:
                hashes.add(metadata["sha256"])
                decoded_hashes.add(metadata["decoded_sha256"])
                voice.pop("error", None)
                voice.update(metadata)
            save()
    return catalog


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path)
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--preflight", action="store_true", help="Read subscription and listed models without generating audio")
    checks.add_argument("--agent-privacy", metavar="AGENT_ID", help="Read an agent's retention and recording settings")
    parser.add_argument("--synthesize", action="store_true")
    args = parser.parse_args()
    if args.synthesize:
        parser.error("Legacy stock-voice synthesis is disabled; original Voice Design and budget checks are not yet wired")
    if not args.preflight and not args.agent_privacy and not args.root:
        parser.error("--root is required unless a read-only check is selected")
    try:
        key = credential()
        if args.preflight:
            result = preflight(key)
        elif args.agent_privacy:
            result = agent_privacy(key, args.agent_privacy)
        else:
            result = refresh(args.root, key)
    except (ValueError, OSError, urllib.error.URLError) as exc:
        raise SystemExit(f"Voice check failed: {exc}") from exc
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
