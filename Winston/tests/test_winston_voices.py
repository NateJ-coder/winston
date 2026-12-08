"""Twelve distinct voice slots without exposing unavailable provider voices."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("winston_voices", ROOT.parent / "pi" / "winston_voices.py")
voices = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voices)
RESULTS = []


def check(name, value):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}")


payload = {"voices": [
    {"voice_id": f"id-{index}", "name": name, "description": description,
     "labels": {"language": "en", "gender": "male", "accent": "British"}}
    for index, (name, description) in enumerate([
        ("Quiet George", "quiet mature"),
        ("Warm Arthur", "warm mature"),
        ("Dry Edward", "dry wit"),
        ("London Steward", "London precise"),
        ("Counsel", "measured counsel"),
        ("Library", "old library warm"),
        ("Porter", "night porter"),
        ("Kind Butler", "kindly butler"),
        ("Morning", "crisp morning"),
        ("Oak", "weathered oak gravelly"),
        ("Northern", "understated northern"),
        ("Formal", "formal evening"),
    ])
]}


result = voices.assign(payload)
check("all twelve mature English casting slots map to distinct provider IDs",
      result["working"] == 12 and len({voice["id"] for voice in result["voices"]}) == 12)
check("an undiscovered catalogue never claims playable previews",
      result["playable"] == 0 and result["gap"] == 0 and result["state"] == "discovered")
partial = voices.assign({"voices": payload["voices"][:4]})
original = payload["voices"][0]
mixed = voices.assign({"voices": [original, original, {
    **original, "voice_id": "wrong-gender", "labels": {**original["labels"], "gender": "female"},
}, {**original, "voice_id": "wrong-accent", "labels": {**original["labels"], "accent": "American"}}]})
check("duplicates and voices outside the casting brief cannot fill missing slots", mixed["working"] == 1)
check("a partial account reports the exact gap rather than duplicating voices",
      partial["working"] == 4 and partial["gap"] == 8 and partial["state"] == "partial")
check("every playable comparison will use the approved synthetic line",
      voices.COMPARISON_LINE == "Good morning, Craige. Shall we look at your day?")

requests = [voices.design_payload(slot) for slot in voices.SLOTS]
check("all original casting requests use the same short sentence within the design API length limits",
      len({item["text"] for item in requests}) == 1
      and 100 <= len(requests[0]["text"]) <= 1000
      and requests[0]["text"] == " ".join([voices.COMPARISON_LINE] * 3)
      and len({item["voice_description"] for item in requests}) == 12)
save_request = voices.create_payload("Fireside", "generated-preview-1")
check("create-from-preview binds the chosen generated preview to its requested slot",
      save_request["generated_voice_id"] == "generated-preview-1"
      and save_request["voice_name"] == "Fireside"
      and save_request["voice_description"] == voices.design_payload("Fireside")["voice_description"])
for bad in ("", " "):
    try:
        voices.create_payload("Fireside", bad)
    except ValueError:
        rejected = True
    else:
        rejected = False
    check("create-from-preview rejects an empty preview ID", rejected)

with tempfile.TemporaryDirectory(prefix="winston-voice-test-") as directory:
    root = Path(directory)
    tone = root / "tone.mp3"
    silence = root / "silence.mp3"
    for source, output in (
        ("sine=frequency=440:duration=1", tone),
        ("anullsrc=r=16000:cl=mono", silence),
    ):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source,
                        "-t", "1", "-y", str(output)], check=True)
    inspected = voices.inspect_clip(tone)
    check("actual decoded audio has a measured duration and content hash",
          0.9 <= inspected["duration_seconds"] <= 1.1 and len(inspected["sha256"]) == 64)
    retagged = root / "retagged.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(tone), "-codec", "copy",
                    "-metadata", "title=another-container", "-y", str(retagged)], check=True)
    retagged_info = voices.inspect_clip(retagged)
    check("different container metadata cannot disguise identical decoded audio",
          retagged_info["sha256"] != inspected["sha256"]
          and retagged_info["decoded_sha256"] == inspected["decoded_sha256"])
    for name, audio in (("silent", silence), ("corrupt", root / "corrupt.mp3")):
        if name == "corrupt":
            audio.write_bytes(b"not an mp3")
        try:
            voices.inspect_clip(audio)
        except ValueError:
            rejected = True
        else:
            rejected = False
        check(f"{name} audio cannot count as a playable preview", rejected)

    calls = []

    def fake_synthesize(key, voice_id, target):
        calls.append(voice_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tone if len(calls) == 1 else retagged, target)
        return voices.inspect_clip(target)

    cache = root / "cache"
    with patch.object(voices, "request_json", return_value={"voices": payload["voices"][:2]}), \
            patch.object(voices, "synthesize", side_effect=fake_synthesize):
        first = voices.refresh(cache, "not-a-real-key", synth=True)
        check("identical audio for different provider IDs is not counted twice",
              first["playable"] == 1 and len(calls) == 2)
        calls.clear()
        second = voices.refresh(cache, "not-a-real-key", synth=True)
        check("verified cached audio is reused without provider synthesis",
              second["playable"] == 1 and not calls and not second["original_designed"])
        playable = next(voice for voice in second["voices"] if "sha256" in voice)
        Path(playable["clip"]).write_bytes(b"changed")
        changed = voices.refresh(cache, "not-a-real-key")
        check("a changed or undecodable cached clip is not counted",
              all("sha256" not in voice for voice in changed["voices"] if voice["id"] == playable["id"]))

    interrupted_cache = root / "interrupted"
    calls.clear()

    def fail_second(key, voice_id, target):
        if calls:
            raise RuntimeError("injected provider failure")
        return fake_synthesize(key, voice_id, target)

    with patch.object(voices, "request_json", return_value={"voices": payload["voices"][:2]}), \
            patch.object(voices, "synthesize", side_effect=fail_second):
        try:
            voices.refresh(interrupted_cache, "not-a-real-key", synth=True)
        except RuntimeError:
            pass
        else:
            raise AssertionError("injected provider failure was swallowed")
    saved_id = calls[0]
    calls.clear()
    with patch.object(voices, "request_json", return_value={"voices": payload["voices"][:2]}), \
            patch.object(voices, "synthesize", side_effect=fake_synthesize):
        voices.refresh(interrupted_cache, "not-a-real-key", synth=True)
    check("a provider failure preserves verified previews for the next run",
          len(calls) == 1 and calls[0] != saved_id)

with patch.object(voices.shutil, "which", return_value=None), \
        patch.object(voices, "request_json") as provider:
    try:
        voices.refresh("unused", "not-a-real-key", synth=True)
    except ValueError:
        blocked = True
    else:
        blocked = False
    check("missing audio decoder blocks provider requests before synthesis",
          blocked and not provider.called)

subscription = {"character_count": 250, "character_limit": 1000, "voice_slots_used": 3,
                "voice_limit": 5, "voice_add_edit_counter": 1, "max_voice_add_edits": 4}
models = [{"model_id": "tts-one", "can_do_text_to_speech": True},
          {"model_id": "other", "can_do_text_to_speech": False}]
with patch.object(voices, "request_json", side_effect=[subscription, models]):
    account = voices.preflight("not-a-real-key")
check("read-only account preflight reports remaining included characters and voice slots",
      account["remaining_included_characters"] == 750 and account["voice_slots_available"] == 2
      and account["listed_tts_models"] == ["tts-one"]
      and account["voice_design_entitlement"].startswith("not established"))
with patch.object(voices, "request_json", side_effect=[{}, models]):
    try:
        voices.preflight("not-a-real-key")
    except ValueError:
        rejected = True
    else:
        rejected = False
    check("incomplete account limits fail closed", rejected)

privacy_response = {"agent_id": "agent-fixture", "platform_settings": {"privacy": {
    "retention_days": 0, "record_voice": False, "zero_retention_mode": False,
}}, "private_configuration": "must not appear in output"}
with patch.object(voices, "request_json", return_value=privacy_response):
    privacy = voices.agent_privacy("not-a-real-key", "agent-fixture")
    check("privacy readback returns only the explicit retention and recording fields",
          privacy["architecture_gate_passed"] and privacy["zero_retention_mode"] is False
          and "private_configuration" not in privacy)
    privacy_response["platform_settings"]["privacy"].pop("record_voice")
    try:
        voices.agent_privacy("not-a-real-key", "agent-fixture")
    except ValueError:
        rejected = True
    else:
        rejected = False
    check("missing recording settings cannot satisfy the privacy gate", rejected)
with patch.object(voices, "request_json") as provider:
    try:
        voices.agent_privacy("not-a-real-key", "../invalid")
    except ValueError:
        rejected = True
    else:
        rejected = False
    check("an invalid agent ID is rejected without a provider request", rejected and not provider.called)

with tempfile.TemporaryDirectory(prefix="winston-credential-test-") as directory:
    credential_file = Path(directory) / "ELEVENLABS_API_KEY"
    credential_file.write_text("test-key\n", encoding="utf-8")
    with patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": directory,
                                "ELEVENLABS_API_KEY": "stale-key"}, clear=False):
        check("systemd credential takes precedence over the legacy environment", voices.credential() == "test-key")
        credential_file.unlink()
        try:
            voices.credential()
        except ValueError:
            rejected = True
        else:
            rejected = False
        check("a missing systemd credential cannot fall back to an environment key", rejected)

print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
raise SystemExit(0 if all(RESULTS) else 1)
