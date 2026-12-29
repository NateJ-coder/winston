"""Where Winston may look on this PC, and what he says when the answer may lie outside it.

His dad chooses every folder himself, in Settings at his PC. Nothing here is switched on by a request, an email, a document
or a web page, and Winston never adds a folder for himself. Windows, program and credential folders are never offered.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

USUAL = ("Documents", "Desktop", "Downloads")
OPEN_IT = "Say or type “open that setting” at your PC and I’ll open it, and you can add more folders there."
CLOUD = "your OneDrive online, SharePoint or Teams"


def _never() -> list:
    env = os.environ.get
    places = [env("SystemRoot"), env("ProgramFiles"), env("ProgramFiles(x86)"), env("ProgramData"), env("APPDATA"), env("LOCALAPPDATA")]
    return [Path(place).resolve() for place in places if place]


def refuse(folder, home=None) -> str:
    """Why this folder may not be added, or "" when it may."""
    try:
        path = Path(folder).resolve()
    except (OSError, ValueError):
        return "That folder does not exist."
    if not path.is_dir():
        return "That folder does not exist."
    home = Path(home).resolve() if home else Path.home().resolve()
    if path == Path(path.anchor) or path == home or path == home.parent:
        return "That is too much at once: choose the folders inside it that I should read."
    hidden = {".ssh", ".aws", ".azure", ".gnupg", ".config", "appdata"}
    below = path.relative_to(home).parts if home in path.parents else path.parts
    if any(part.casefold() in hidden for part in below):
        return "I don’t read folders that hold keys, passwords or programs’ own data."
    for never in _never():
        if path == never or never in path.parents:
            return "I don’t read Windows’ or programs’ own folders."
    return ""


def usual(home=None) -> list:
    """Documents, Desktop and Downloads, and the OneDrive folder as it is kept on this PC, where they exist."""
    home = Path(home) if home else Path.home()
    found = [home / name for name in USUAL]
    synced = os.environ.get("OneDrive") if home == Path.home() else str(home / "OneDrive")
    if synced:
        found.append(Path(synced))
    return [folder for folder in found if folder.is_dir()]


def name_for(folder, roots) -> str:
    """A short name for the folder that no other chosen folder has. The first folder keeps its old name, "sample"."""
    base = re.sub(r"[^a-z0-9]+", "-", Path(folder).name.casefold()).strip("-")[:24] or "folder"
    name, at = base, 2
    while name in roots or name == "sample":
        name, at = f"{base}-{at}", at + 1
    return name


def forget(cfg, root_id) -> bool:
    roots = cfg.get("roots")
    if root_id not in roots:
        return False
    with cfg._lock:
        cfg.load()
        cfg._data["roots"].pop(root_id, None)
        cfg.save()
    return True


FILLER = {"the", "a", "an", "my", "our", "that", "this", "of", "for", "and", "file", "document", "pdf", "please", "to", "in", "from"}
WHY = {"image_only": "a scan or a picture, with no words in it that I can read", "unsupported": "a kind of file I can’t use for this",
       "unreadable": "a file I can’t open"}


def cannot_use(report: dict, query: str) -> str:
    """When nothing fits but a file by that name is there: which one, and why not, in one sentence. "" when there is none."""
    words = [w for w in re.findall(r"\w+", query.casefold()) if w not in FILLER]
    for row in report.get("not_checked") or []:
        name = Path(str(row.get("path") or "")).name
        if words and row.get("reason") in WHY and all(w in re.findall(r"\w+", name.casefold().replace("_", " ")) for w in words):
            return f"I found {name}, but it’s {WHY[row['reason']]}. I can only use PDFs with words in them, Word and Excel files here."
    return ""


def not_found(labels, lead="I didn’t find it.") -> str:
    """Never a bare "I can't find that": where he looked, what he has not been given, and how his dad can give him more."""
    labels = [str(label) for label in labels if label][:6]
    looked = ("I looked in " + (", ".join(labels[:-1]) + " and " + labels[-1] if len(labels) > 1 else labels[0]) + ".") if labels else "I haven’t been given any folder to look in yet."
    return f"{lead} {looked} I haven’t been given any other folder on this PC, and I can’t look in {CLOUD} yet. {OPEN_IT}"
