"""One signed Winston release: where it is, whether Nate really made it, and fetching it. Used on the PC and on the Pi.

The machines fetch; nothing here lets anyone in. A release is a manifest (version, number, the fingerprint of every file) that Nate
signs on his laptop with a key that never leaves it. The matching public key and the name of the repository are in release.json,
built into the app and the Pi's files, and can't be changed by anything that is downloaded. Until both are filled in, updates are off.

What is refused, whoever offers it: a missing or wrong signature, a file that isn't the one in the manifest, and anything that
isn't newer than what runs now. Only the standard library is needed, plus `cryptography` (the PC) or ssh-keygen (the Pi) to
check the signature.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import struct
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
API, NAMESPACE, WHO = "https://api.github.com", "winston-release", "nate"
VERSION, REPO = re.compile(r"[0-9a-f]{12}"), re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
MOST = {"pc": 700 * 1024 * 1024, "pi": 200 * 1024 * 1024}
SMALL = 64 * 1024                       # a manifest or a signature


class ReleaseProblem(RuntimeError):
    """Said as it is, in the developer report. Nothing was installed."""


class Refused(ReleaseProblem):
    """It arrived, and it is not something to install."""


def source(path=None) -> dict:
    """{"repo", "key"}, or {} when updates aren't set up in this build."""
    try:
        found = json.loads(Path(path or HERE / "release.json").read_text(encoding="utf-8"))
        repo, key = str(found.get("repo") or "").strip(), " ".join(str(found.get("key") or "").split()[:2])
    except (OSError, ValueError, AttributeError):
        return {}
    return {"repo": repo, "key": key} if REPO.fullmatch(repo) and key.startswith("ssh-ed25519 ") else {}


# ------------------------------------------------------------------ is it Nate's
def _strings(blob: bytes) -> list:
    out, at = [], 0
    while at < len(blob):
        if at + 4 > len(blob):
            raise ValueError("short")
        size, = struct.unpack(">I", blob[at:at + 4])
        if at + 4 + size > len(blob):
            raise ValueError("short")
        out.append(blob[at + 4:at + 4 + size])
        at += 4 + size
    return out


def _pack(*parts: bytes) -> bytes:
    return b"".join(struct.pack(">I", len(p)) + p for p in parts)


def _check_here(data: bytes, signature: bytes, key: str) -> bool:
    """OpenSSH's own signature format (PROTOCOL.sshsig), checked with `cryptography`."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        text = signature.decode("ascii").strip()
        if not (text.startswith("-----BEGIN SSH SIGNATURE-----") and text.endswith("-----END SSH SIGNATURE-----")):
            return False
        blob = base64.b64decode("".join(text.splitlines()[1:-1]), validate=True)
        if blob[:10] != b"SSHSIG" + struct.pack(">I", 1):
            return False
        public, namespace, reserved, name, made = _strings(blob[10:])
        ours = base64.b64decode(key.split()[1], validate=True)
        if public != ours or namespace != NAMESPACE.encode() or name not in (b"sha512", b"sha256"):
            return False
        kind, raw = _strings(ours)
        algorithm, proof = _strings(made)
        if kind != b"ssh-ed25519" or algorithm != b"ssh-ed25519":
            return False
        signed = b"SSHSIG" + _pack(namespace, reserved, name, hashlib.new(name.decode(), data).digest())
        Ed25519PublicKey.from_public_bytes(raw).verify(proof, signed)
        return True
    except (ValueError, IndexError, UnicodeDecodeError, InvalidSignature):
        return False


def _check_with_ssh(data: bytes, signature: bytes, key: str, tool="ssh-keygen") -> bool:
    with tempfile.TemporaryDirectory() as folder:
        allowed, signed = Path(folder) / "allowed", Path(folder) / "sig"
        allowed.write_text(f'{WHO} namespaces="{NAMESPACE}" {key}\n', encoding="ascii")
        signed.write_bytes(signature)
        try:
            return subprocess.run([tool, "-Y", "verify", "-f", str(allowed), "-I", WHO, "-n", NAMESPACE, "-s", str(signed)],
                                  input=data, capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


def signed_by(data: bytes, signature: bytes, key: str) -> bool:
    try:
        import cryptography  # noqa: F401
    except ImportError:
        return _check_with_ssh(data, signature, key)
    return _check_here(data, signature, key)


def names(version: str) -> dict:
    return {"pc": f"winston-pc-{version}.zip", "pi": f"winston-pi-{version}.tar.gz"}


def read_manifest(data: bytes, signature: bytes, key: str) -> dict:
    """The signature first; nothing in the manifest is looked at before that."""
    if not signature or not key or not signed_by(data, signature, key):
        raise Refused("The update isn't signed with Nate's key, so it was refused.")
    try:
        found = json.loads(data)
        version, number, files = found["version"], found["number"], found["files"]
        good = (found["format"] == 1 and isinstance(version, str) and VERSION.fullmatch(version) and type(number) is int and number > 0
                and set(files) == set(names(version).values())
                and all(re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) and type(f["bytes"]) is int and f["bytes"] > 0 for f in files.values()))
    except (ValueError, KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise Refused("The update's list of files makes no sense, so it was refused.")
    return found


def newer(manifest: dict, running: dict) -> bool:
    return manifest["number"] > int(running.get("number") or 0)


# ------------------------------------------------------------------ fetching
class _Careful(urllib.request.HTTPRedirectHandler):
    """GitHub hands a file over from another address. His key for GitHub is not sent along there."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if new.scheme != "https" and old.scheme == "https":
            raise urllib.error.URLError("sent somewhere that isn't secure")
        fresh = super().redirect_request(req, fp, code, msg, headers, newurl)
        if fresh is not None and (new.scheme, new.netloc) != (old.scheme, old.netloc):
            for held in (fresh.headers, fresh.unredirected_hdrs):
                for name in [n for n in held if n.casefold() == "authorization"]:
                    del held[name]
        return fresh


class Shelf:
    """The one private repository, read with a key that can only read."""

    def __init__(self, where: dict, token: str, api=API, timeout=60):
        self.repo, self.key, self.token, self.api, self.timeout = where["repo"], where["key"], token, api, timeout
        self.opener = urllib.request.build_opener(_Careful)

    def _open(self, url, accept):
        request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "Winston", "X-GitHub-Api-Version": "2022-11-28"})
        request.add_header("Authorization", "Bearer " + self.token)
        try:
            return self.opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as error:
            why = {401: "GitHub doesn't accept the saved key. It may have expired.", 403: "GitHub refused the saved key.",
                   404: "There is no such release, or the saved key can't see the repository."}.get(error.code, f"GitHub answered {error.code}.")
            raise ReleaseProblem(why) from None
        except (OSError, ValueError):
            raise ReleaseProblem("GitHub can't be reached just now.") from None

    def _small(self, url, accept, most=SMALL) -> bytes:
        try:
            with self._open(url, accept) as answer:
                data = answer.read(most + 1)
        except (OSError, ValueError):
            raise ReleaseProblem("The connection to GitHub broke off.") from None
        if len(data) > most:
            raise Refused("The update's description is far too big, so it was refused.")
        return data

    def find(self, version="") -> dict:
        """The newest release, or one by its version: {"manifest", "assets"}, already checked against Nate's key."""
        if version and not VERSION.fullmatch(version):
            raise ReleaseProblem("That isn't a version.")
        told = self._small(f"{self.api}/repos/{self.repo}/releases/" + (f"tags/winston-{version}" if version else "latest"), "application/vnd.github+json", 1 << 20)
        try:
            assets = {str(a["name"]): int(a["id"]) for a in json.loads(told)["assets"]}
        except (ValueError, KeyError, TypeError):
            raise ReleaseProblem("GitHub's answer makes no sense.") from None
        if not {"manifest.json", "manifest.json.sig"} <= set(assets):
            raise Refused("The update has no signature, so it was refused.")
        data, signature = (self._small(self._asset(assets[n]), "application/octet-stream") for n in ("manifest.json", "manifest.json.sig"))
        manifest = read_manifest(data, signature, self.key)
        if version and manifest["version"] != version:
            raise Refused("That release holds another version than it says, so it was refused.")
        return {"manifest": manifest, "assets": assets}

    def _asset(self, number) -> str:
        return f"{self.api}/repos/{self.repo}/releases/assets/{number}"

    def fetch(self, found: dict, part: str, folder: Path) -> Path:
        """One file of a release, only under its own name once every byte is right."""
        manifest = found["manifest"]
        name = names(manifest["version"])[part]
        want, target = manifest["files"][name], Path(folder) / name
        if want["bytes"] > MOST[part]:
            raise Refused("The update is far too big, so it was refused.")
        if target.is_file() and fingerprint(target) == want["sha256"]:
            return target
        if name not in found["assets"]:
            raise ReleaseProblem("The release isn't complete yet.")
        fresh, digest, count = target.with_name(name + ".part"), hashlib.sha256(), 0
        try:
            with self._open(self._asset(found["assets"][name]), "application/octet-stream") as answer, open(fresh, "wb") as out:
                while piece := answer.read(1 << 20):
                    count += len(piece)
                    if count > want["bytes"]:
                        raise Refused("The update isn't the size it should be, so it was refused.")
                    digest.update(piece)
                    out.write(piece)
            if count < want["bytes"]:
                raise ReleaseProblem("The download broke off. I'll try again later.")
            if digest.hexdigest() != want["sha256"]:
                raise Refused("The update isn't the file Nate signed, so it was refused.")
            swap(fresh, target)
        except ReleaseProblem:
            raise
        except (OSError, ValueError):
            raise ReleaseProblem("The download broke off. I'll try again later.") from None
        except Exception as error:                      # http.client.IncompleteRead is neither
            raise ReleaseProblem(f"The download broke off ({type(error).__name__}). I'll try again later.") from None
        finally:
            fresh.unlink(missing_ok=True)
        return target


def swap(fresh, target):
    """os.replace, patient for a moment: on Windows a virus scanner or a reader may hold the old file open."""
    for attempt in range(40):
        try:
            return os.replace(fresh, target)
        except PermissionError:
            if os.name != "nt" or attempt == 39:
                raise
            time.sleep(0.05)


def fingerprint(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as data:
        while piece := data.read(1 << 20):
            digest.update(piece)
    return digest.hexdigest()
