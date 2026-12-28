"""His handwritten signature, drawn once on the pen pad in Welcome.

Kept only on this PC, in Winston's own folder, locked by Windows to his Windows account (DPAPI), so the file is useless on
another PC or under another account. It is never sent to the desk unit, to Claude or anywhere else, and never written to a log.
It is handed out only straight after Windows Hello has said it is him: one fingerprint, one use. Putting it on a document is
not built yet; this is the keeping, and the taking out.
"""
from __future__ import annotations

import base64
import binascii
import ctypes
import os
import time
from ctypes import POINTER, byref, c_char, c_void_p, wintypes
from pathlib import Path

from . import paths

MOST = 400_000                    # bytes of picture: a signature is a few thousand
PNG = b"\x89PNG\r\n\x1a\n"
PURPOSE = b"Winston: his signature"


class SignatureProblem(Exception):
    """Something he can be told in plain words."""


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", POINTER(c_char))]


def _dpapi(protect: bool, data: bytes) -> bytes:
    """Windows locks or unlocks it for the account that is signed in. No key of ours exists anywhere."""
    try:
        crypt, kernel = ctypes.windll.crypt32, ctypes.windll.kernel32
    except AttributeError:
        raise SignatureProblem("This only works on his Windows PC") from None
    source, extra, out = _Blob(len(data), ctypes.create_string_buffer(data, len(data))), _Blob(len(PURPOSE), ctypes.create_string_buffer(PURPOSE, len(PURPOSE))), _Blob()
    call = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    call.argtypes = [POINTER(_Blob), c_void_p, POINTER(_Blob), c_void_p, c_void_p, wintypes.DWORD, POINTER(_Blob)]
    call.restype = wintypes.BOOL
    if not call(byref(source), None, byref(extra), None, None, 0x1, byref(out)):          # 0x1: never show a Windows prompt
        raise SignatureProblem("Windows wouldn't lock the signature" if protect else "Windows wouldn't unlock the signature. It was saved under another account or on another PC")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree.argtypes = [c_void_p]
        kernel.LocalFree(ctypes.cast(out.data, c_void_p))


def picture(sent) -> bytes:
    """The PNG from what the page sent: a data URL. Anything else is refused."""
    start = "data:image/png;base64,"
    if not isinstance(sent, str) or not sent.startswith(start) or len(sent) > MOST * 2:
        raise SignatureProblem("That isn't a signature I can keep")
    try:
        data = base64.b64decode(sent[len(start):], validate=True)
    except (binascii.Error, ValueError):
        raise SignatureProblem("That isn't a signature I can keep") from None
    if not data.startswith(PNG) or not 200 < len(data) <= MOST:
        raise SignatureProblem("That isn't a signature I can keep")
    return data


class Signature:
    def __init__(self, folder=None, lock=None, unlock=None, clock=time.time):
        self._folder, self.clock = folder, clock
        self.lock, self.unlock = lock or (lambda data: _dpapi(True, data)), unlock or (lambda data: _dpapi(False, data))

    @property
    def file(self) -> Path:
        return Path(self._folder or paths.sub("signature")) / "signature.bin"

    def saved(self) -> bool:
        try:
            return self.file.stat().st_size > 0
        except OSError:
            return False

    def status(self) -> dict:
        try:
            return {"saved": self.file.stat().st_size > 0, "at": self.file.stat().st_mtime}
        except OSError:
            return {"saved": False, "at": None}

    def save(self, sent) -> dict:
        """Locks the picture and keeps only the locked file. The picture itself is never written to disk."""
        locked = self.lock(picture(sent))
        self.file.parent.mkdir(parents=True, exist_ok=True)
        part = self.file.with_suffix(".part")
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
            out.write(locked)
        os.replace(part, self.file)
        return self.status()

    def delete(self) -> dict:
        self.file.unlink(missing_ok=True)
        self.file.with_suffix(".part").unlink(missing_ok=True)
        return self.status()

    def release(self, hello, what: str) -> bytes:
        """The picture, for one use, and only straight after his fingerprint. Without Windows Hello on this PC it stays locked."""
        if not self.saved():
            raise SignatureProblem("There is no signature saved yet")
        if not hello.ready():
            raise SignatureProblem("Your signature needs your fingerprint, and Windows Hello isn't set up on this PC")
        refused = hello.confirm(f"Winston wants to use your signature: {what}"[:200], always=True)
        if refused:
            raise SignatureProblem(refused)
        return self.unlock(self.file.read_bytes())
