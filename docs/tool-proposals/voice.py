"""PROPOSAL, not wired in. Target: pi/winston_voice.py

Touch, listen, think, speak. The hardware and speech services are passed in, so this runs without either.

    parts.show(state)             the desk screen: idle, listening, thinking, speaking
    parts.record() -> bytes       stops after a pause; empty when nothing was said
    parts.transcribe(b) -> str
    parts.answer(text) -> str     Conversation.turn
    parts.speak(sentence)         returns when the sentence ends, or at once when touched
    parts.touched() -> bool       touched since it was last asked
    parts.quieter() / louder()    other sound on the speaker
"""
from __future__ import annotations

import re

STOP = {"stop", "never mind", "nevermind", "thanks", "thank you", "that's all"}


def session(parts) -> str:
    """One touch, one conversation. It carries on listening only when Winston has asked something."""
    misses = 0
    parts.quieter()
    try:
        while True:
            parts.show("listening")
            sound = parts.record()
            heard = parts.transcribe(sound).strip() if sound else ""
            if not heard:
                misses += 1
                if misses == 2:
                    return "nothing heard"
                say(parts, "Sorry, I didn't catch that.")
                continue
            misses = 0
            if heard.casefold().strip(" .!") in STOP:
                return "ended"
            parts.show("thinking")
            answer = parts.answer(heard)
            if not say(parts, answer):
                return "stopped"
            if not answer.rstrip().endswith("?"):
                return "answered"
    finally:
        parts.louder()              # also after an error, so the music is never left quiet
        parts.show("idle")


def say(parts, text: str) -> bool:
    """Sentence by sentence, so a touch stops it quickly. False if he stopped it."""
    parts.show("speaking")
    parts.touched()                 # forget the touch that started the conversation
    for sentence in for_ears(text):
        parts.speak(sentence)
        if parts.touched():
            return False
    return True


def for_ears(text: str, limit: int = 4) -> list[str]:
    """The screen has the full answer. Speech leaves out links, file paths and long lists."""
    text = re.sub(r"https?://\S+", "the link on your screen", text)
    text = re.sub(r"[A-Za-z]:\\[^\n]*?([^\\\n]+\.\w{2,4})\b", r"\1", text)
    text = re.sub(r"#sha256=[0-9a-f]+|[*_`#]", "", text)
    text = re.sub(r"\bR ?(\d[\d ,]*(?:\.\d+)?)", lambda m: m.group(1).rstrip(" ,") + " rand" + m.group(1)[len(m.group(1).rstrip(" ,")):], text)
    sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+|\n+", text) if s.strip()]
    if len(sentences) <= limit:
        return sentences
    # Keep a closing question: he needs to hear what he is being asked.
    last = [sentences[-1]] if sentences[-1].endswith("?") else []
    return sentences[:limit - 1] + ["The rest is on your screen."] + last
