"""Helpers around the Windows built-in OpenSSH client (System32\\OpenSSH).

The device key and known_hosts file are private to this app. The user's own
~/.ssh keys and known_hosts are never read or modified.
"""
from __future__ import annotations

import base64
import hashlib
import os
import subprocess
from pathlib import Path

from . import paths

CREATE_NO_WINDOW = 0x08000000


class SshToolMissing(RuntimeError):
    pass


def openssh_dir() -> Path:
    override = os.environ.get("WINSTON_OPENSSH_DIR")
    if override:
        return Path(override)
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return Path(root) / "System32" / "OpenSSH"


def tool(name: str) -> str:
    p = openssh_dir() / f"{name}.exe"
    if not p.exists():
        raise SshToolMissing(
            f"Windows OpenSSH client not found ({name}.exe). Turn on 'OpenSSH Client' in Windows Optional features.")
    return str(p)


def run(args, timeout=20, input_text=None):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=input_text,
                          creationflags=CREATE_NO_WINDOW)


def restrict_to_current_user(path: Path):
    """OpenSSH refuses private keys readable by others; also good hygiene."""
    user = os.environ.get("USERNAME")
    if not user:
        return
    subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
                   capture_output=True, creationflags=CREATE_NO_WINDOW)


def ensure_device_key(comment: str) -> str:
    """Create the dedicated device key if needed; return the public key line."""
    key = paths.device_key_file()
    pub = Path(str(key) + ".pub")
    if not key.exists():
        r = run([tool("ssh-keygen"), "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", str(key)])
        if r.returncode != 0:
            raise RuntimeError("Could not create device key: " + (r.stderr or r.stdout).strip())
        restrict_to_current_user(key)
    return pub.read_text(encoding="utf-8").strip()


def fingerprint_of_key_blob(b64_blob: str) -> str:
    digest = hashlib.sha256(base64.b64decode(b64_blob)).digest()
    return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


def scan_host_keys(host: str, port: int, timeout=10):
    """Return [(keytype, b64blob, fingerprint)] offered by the host (unverified)."""
    r = run([tool("ssh-keyscan"), "-T", str(timeout), "-p", str(port), "-t", "ed25519,ecdsa,rsa", host],
            timeout=timeout + 5)
    keys = []
    for line in r.stdout.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 3:
            keys.append((parts[1], parts[2], fingerprint_of_key_blob(parts[2])))
    return keys, r.stderr.strip()


def known_hosts_entry(host: str, port: int) -> str:
    return host if int(port) == 22 else f"[{host}]:{port}"


def pin_host_key(host: str, port: int, keytype: str, blob: str):
    """Write the single verified host key to the app's own known_hosts."""
    f = paths.known_hosts_file()
    f.write_text(f"{known_hosts_entry(host, port)} {keytype} {blob}\n", encoding="utf-8")


def normalise_fingerprint(text: str) -> str:
    t = (text or "").strip()
    if t.upper().startswith("SHA256:"):
        t = t[7:]
    return "SHA256:" + t.rstrip("=")


def ssh_base_args(host: str, port: int, user: str, pinned_as: str = "") -> list[str]:
    """`pinned_as` is the enrolled address when the Pi is reached by another name: its key must still be exactly the pinned one."""
    return [
        tool("ssh"),
        "-F", "none",                                   # ignore user ssh config
        "-i", str(paths.device_key_file()),
        "-o", "IdentitiesOnly=yes",
        "-o", "IdentityAgent=none",
        "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"UserKnownHostsFile={paths.known_hosts_file()}",
        "-o", "GlobalKnownHostsFile=none",
        "-o", "UpdateHostKeys=no",
        "-o", "ConnectTimeout=10",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=2",
        *(["-o", f"HostKeyAlias={known_hosts_entry(pinned_as, port)}"] if pinned_as else []),
        "-T",
        "-p", str(int(port)),
        f"{user}@{host}",
    ]
