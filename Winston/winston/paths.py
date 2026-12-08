"""All machine locations are derived from the signed-in user's environment.

Nothing here names a specific machine, user or drive. Set WINSTON_HOME to run
an isolated copy (the test harness does this).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("WINSTON_HOME")
    if override:
        base = Path(override)
    else:
        # Own subfolder: %LOCALAPPDATA%\Winston also holds the archive backups.
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Winston" / "Companion"
    base.mkdir(parents=True, exist_ok=True)
    return base


def sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_file() -> Path:
    return data_dir() / "config.json"


def state_db() -> Path:
    return data_dir() / "state.db"


def instance_file() -> Path:
    return data_dir() / "instance.json"


def log_file() -> Path:
    return sub("logs") / "worker.log"


def device_dir() -> Path:
    """Dedicated device identity. Never the user's ~/.ssh admin keys."""
    return sub("device")


def known_hosts_file() -> Path:
    return device_dir() / "known_hosts"


def device_key_file() -> Path:
    return device_dir() / "winston_device_ed25519"


def ui_profile_dir() -> Path:
    return sub("window-profile")


def browser_profile_dir() -> Path:
    """Persistent profile reserved for Winston-controlled browser sessions."""
    return sub("browser-profile")


def default_drafts_dir() -> Path:
    override = os.environ.get("WINSTON_DRAFTS")
    if override:
        return Path(override)
    return Path.home() / "Documents" / "Winston Drafts"


def default_documents_dir() -> Path:
    return Path.home() / "Documents"


def analysis_dir() -> Path:
    return sub("analysis-stage")


def nav_index_path() -> Path:
    override = os.environ.get("WINSTON_NAV_INDEX")
    if override:
        return Path(override)
    return sub("indexes") / "nav-index.sqlite"


def resource_dir() -> Path:
    """Bundled read-only files (UI). Works from source and from the frozen exe."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "winston"
    return Path(__file__).resolve().parent


def ui_dir() -> Path:
    return resource_dir() / "ui"


def desk_dir() -> Path:
    """Unpackaged desk UI source. Frozen builds copy its Welcome assets into ui_dir."""
    if getattr(sys, "frozen", False):
        return ui_dir()
    return Path(__file__).resolve().parents[2] / "desk"


def desk_home_dir() -> Path:
    if getattr(sys, "frozen", False):
        return ui_dir() / "Desk"
    return desk_dir()


def launcher_command() -> list[str]:
    """Command that relaunches this app (used for start-at-sign-in)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pyw if pyw.exists() else sys.executable)
    return [exe, "-m", "winston"]
