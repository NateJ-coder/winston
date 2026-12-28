"""Voices made for Winston with ElevenLabs Voice Design, from a description in words.

Two uses. Six voices are made once, ahead of Welcome, so Craige only listens and chooses. And he can describe a voice himself:
his words become one description (Claude writes it, on the PC), ElevenLabs answers with a few samples, he listens, and only the
one he picks is kept as a voice. The others are never saved.

The key stays in the talking program (winston_talk.py), which is the only thing that calls this. Nothing here reads his files.
A description is about how a voice sounds. It never names a real person, an actor or a character: voices are not copied.
"""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.elevenlabs.io/v1"
MODEL = "eleven_multilingual_ttv_v2"
LINE = "Good morning, Craige. Shall we look at your day? Two things are waiting for you, and the first one is quick. I'll keep the rest until you ask."
ROUNDS_A_DAY = 3            # times a day he may ask for samples of a described voice: each one costs credit
LABEL = "winston_slot"      # the label a kept voice carries, so Winston finds his own voices in the account again

# The six made ahead of Welcome. One type, six shades of it: an older, dry, unhurried English butler or hotel manager.
SIX = {
    "Quiet Valet": "An English man in his sixties, a butler of long service. Low, soft baritone with a little grain. Unhurried, discreet, "
                   "received pronunciation, each sentence ending calmly. Easy to hear at low volume. Studio quality.",
    "Dry Wit": "An English man in his late fifties, the manager of an old city hotel. Dry and wry, a textured midrange, exact timing, "
               "a faint smile on the last word. Southern English accent, measured pace. Studio quality.",
    "Night Porter": "An older English man with a deep, close, slightly gravelly voice. Speaks slowly and quietly, as late at night, "
                    "with clear word endings and complete calm. Neutral southern English accent. Studio quality.",
    "Measured Counsel": "An English man of about sixty, a trusted family solicitor. Low, steady and precise. Leaves space around names, "
                        "dates and figures. Received pronunciation, formal but kind, never hurried. Studio quality.",
    "London Steward": "A seasoned English club steward from London, in his sixties. Forward, clear voice with clipped consonants and a trace of London. "
                      "Direct, courteous and dry, brisk without rushing. Studio quality.",
    "Formal Evening": "An English man in his sixties with polished, old-fashioned diction. Smooth lower-middle register, stately pauses "
                      "and a gentle downward finish to each sentence. Reserved, dry and perfectly polite. Studio quality.",
}
REAL = re.compile(r"\b(?:sounds? like|voice of|impression of|imitat\w*|clone\w*|just like|played by|as played|from the (?:film|movie|series|show))\b", re.I)


class Problem(Exception):
    """Something he can be told in plain words."""


def tidy(description) -> str:
    """One description ElevenLabs will take: plain text, 20 to 1000 characters. Raises Problem for anything that asks to copy somebody."""
    text = " ".join(str(description or "").split())[:1000]
    if len(text) < 20:
        raise Problem("that description is too short to make a voice from")
    if REAL.search(text):
        raise Problem("I don't copy a real person's or a character's voice. Describe how it should sound instead")
    return text


def reason(error) -> str:
    """ElevenLabs' own words for a refusal, so the cause isn't guessed from the number. Short, one line, and never anything we sent."""
    try:
        said = json.loads(error.read(4000).decode("utf-8", "replace"))
        detail = said.get("detail", said) if isinstance(said, dict) else said
        words = " ".join(str(detail.get(k)) for k in ("status", "message") if detail.get(k)) if isinstance(detail, dict) else str(detail)
    except Exception:
        return ""
    return " ".join("".join(c for c in words if c.isprintable()).split()).replace('"', "'")[:220]


class Maker:
    def __init__(self, key, folder, opener=urllib.request.urlopen, clock=time.time):
        self.key, self.folder, self.open, self.clock = key, Path(folder) / "made", opener, clock

    # ---- the account
    def _ask(self, path, payload=None, timeout=90):
        request = urllib.request.Request(f"{API}/{path}", data=None if payload is None else json.dumps(payload).encode(),
                                         headers={"xi-api-key": self.key, "Accept": "application/json",
                                                  **({} if payload is None else {"Content-Type": "application/json"})})
        try:
            with self.open(request, timeout=timeout) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as error:
            why = reason(error)
            raise Problem({400: "ElevenLabs refused the request", 401: "the ElevenLabs key isn't allowed to make voices. Give it Voices: Write and Voice Generation on the ElevenLabs website",
                           402: "the ElevenLabs account has no credit left for this", 403: "this ElevenLabs plan can't make voices from a description",
                           422: "ElevenLabs didn't accept that description", 429: "ElevenLabs is busy, or the account is out of credit or voice places"}
                          .get(error.code, f"ElevenLabs refused ({error.code})") + (f'. ElevenLabs says: "{why}"' if why else "")) from None
        except (OSError, ValueError) as error:
            raise Problem(f"ElevenLabs can't be reached ({type(error).__name__})") from None

    def made(self) -> dict:
        """The voices in the account that were made for Winston: {name: voice ID}."""
        found = self._ask("voices", timeout=20)
        return made(found)

    # ---- making
    def design(self, description) -> list:
        """Samples of a described voice: [{"id", "clip"}]. Nothing is kept in the account yet."""
        reply = self._ask("text-to-voice/design", {"voice_description": tidy(description), "model_id": MODEL, "text": LINE})
        out = []
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for preview in (reply.get("previews") if isinstance(reply, dict) else None) or []:
            mark, sound = preview.get("generated_voice_id") if isinstance(preview, dict) else None, None
            try:
                sound = base64.b64decode(preview.get("audio_base_64") or "", validate=True)
            except (binascii.Error, ValueError, AttributeError):
                pass
            if not isinstance(mark, str) or not re.fullmatch(r"[A-Za-z0-9_-]{4,80}", mark) or not sound or len(sound) < 1024:
                continue
            clip = self.folder / f"{mark}.mp3"
            part = clip.with_suffix(".part")
            part.write_bytes(sound)
            os.replace(part, clip)
            out.append({"id": mark, "clip": str(clip)})
        if not out:
            raise Problem("ElevenLabs sent no samples back")
        return out[:3]

    def keep(self, mark, name, description) -> str:
        """Keeps one sample as a voice in the account. The voice ID."""
        reply = self._ask("text-to-voice", {"voice_name": f"Winston: {name}"[:60], "voice_description": tidy(description),
                                              "generated_voice_id": mark, "labels": {LABEL: name[:40]}})
        voice = reply.get("voice_id") if isinstance(reply, dict) else None
        if not isinstance(voice, str) or not voice:
            raise Problem("ElevenLabs didn't say the voice was kept")
        return voice

    def six(self, told=lambda line: None) -> dict:
        """Makes whichever of the six the account doesn't have yet, one at a time, and stops at the first refusal. Safe to run again."""
        have, new = self.made(), []
        for name, description in SIX.items():
            if name in have:
                continue
            told(f"Making {name}…")
            sample = self.design(description)[0]
            have[name] = self.keep(sample["id"], name, description)
            new.append(name)
            told(f"{name} is made.")
        return {"voices": {name: have[name] for name in SIX if name in have}, "new": new}

    # ---- the one he describes himself
    def _own(self) -> dict:
        try:
            found = json.loads((self.folder / "own.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = {}
        today = dt.date.fromtimestamp(self.clock()).isoformat()
        return found if isinstance(found, dict) and found.get("day") == today else {"day": today, "rounds": 0, "samples": [], "description": ""}

    def _save(self, own):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        part = self.folder / "own.part"
        part.write_text(json.dumps(own), encoding="utf-8")
        os.replace(part, self.folder / "own.json")

    def left(self) -> int:
        return max(0, ROUNDS_A_DAY - int(self._own().get("rounds", 0)))

    def describe(self, description) -> dict:
        """Samples of his own description: {"samples": ["own-1", ...], "left"}. Counted before asking, so a failure can't be repeated for free."""
        description, own = tidy(description), self._own()
        if own["rounds"] >= ROUNDS_A_DAY:
            raise Problem(f"that's {ROUNDS_A_DAY} tries today, which is the limit. Choose one of these, or try again tomorrow")
        own["rounds"] += 1
        self._save(own)
        for old in own["samples"]:                                   # the samples he didn't take are thrown away
            Path(old["clip"]).unlink(missing_ok=True)
        own.update(samples=self.design(description), description=description)
        self._save(own)
        return {"samples": [f"own-{n}" for n in range(1, len(own["samples"]) + 1)], "left": ROUNDS_A_DAY - own["rounds"]}

    def sample(self, which) -> dict:
        found = re.fullmatch(r"own-([1-3])", str(which))
        samples = self._own()["samples"]
        if not found or int(found[1]) > len(samples):
            raise Problem("that sample isn't here any more. Ask for the voice again")
        return samples[int(found[1]) - 1]

    def choose(self, which, name="Your own") -> str:
        """Keeps the sample he picked as his voice, and forgets the others. The voice ID."""
        own = self._own()
        picked = self.sample(which)
        voice = self.keep(picked["id"], name, own["description"])
        for other in own["samples"]:
            Path(other["clip"]).unlink(missing_ok=True)
        self._save({**own, "samples": []})
        return voice


def made(payload) -> dict:
    """From the account's list of voices, the ones made for Winston: {name: voice ID}."""
    out = {}
    for item in (payload.get("voices") if isinstance(payload, dict) else None) or []:
        labels = item.get("labels") if isinstance(item, dict) else None
        name, voice = (labels or {}).get(LABEL) if isinstance(labels, dict) else None, item.get("voice_id") if isinstance(item, dict) else None
        if isinstance(name, str) and name.strip() and isinstance(voice, str) and voice:
            out[name.strip()[:40]] = voice
    return out
