"""Publish a tested build so that Winston can fetch it: the PC app and the Pi's files as one release, signed by Nate.

    python Winston/tools/publish_build.py <build folder>        started by "Publish build to Winston.cmd"

Nate types two things, each time, into this window: the passphrase of his signing key (to ssh-keygen itself, never to this program)
and a GitHub key that may write to the one repository. Neither is kept. Everything is put in a draft first, so a broken upload is
never offered to Winston, and what was published is read back and checked before this says it worked.
"""
from __future__ import annotations

import argparse
import getpass
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import send_to_pc  # noqa: E402
import setup_talk  # noqa: E402
import update_pi  # noqa: E402
from winston import release  # noqa: E402

KEY = Path.home() / ".ssh" / "winston_release_ed25519"


def pi_package(version, target: Path):
    """pi/ and talk/, as committed in that very build."""
    _, packed = update_pi.bundle(version)
    with tarfile.open(target, "w:gz") as out:
        def add(name, data):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            out.addfile(info, io.BytesIO(data))
        with tarfile.open(fileobj=io.BytesIO(packed)) as tar:
            for item in tar:
                add("pi/" + item.name, tar.extractfile(item).read())
        for name in setup_talk.FILES:
            add("talk/" + Path(name).name, update_pi.git("show", f"{version}:pi/{name}").replace(b"\r\n", b"\n"))


def prepare(app: Path, folder: Path) -> tuple[dict, bytes]:
    """The two files and their manifest. The build says itself which commit it is."""
    inside = next((p for p in (app / "_internal/winston/build.json", app / "winston/build.json") if p.is_file()), None)
    if inside is None:
        raise SystemExit("That build doesn't say which version it is. It is from before the updater.")
    mine = json.loads(inside.read_text(encoding="utf-8"))
    if release.source(inside.with_name("release.json")) != release.source() or not release.source():
        raise SystemExit("That build has another repository or key in it than this folder, or none, so it couldn't update itself again.")
    version = mine["version"]
    names = release.names(version)
    send_to_pc.package(app, folder / names["pc"])
    pi_package(version, folder / names["pi"])
    manifest = {"format": 1, "version": version, "number": mine["number"], "files": {
        n: {"sha256": release.fingerprint(folder / n), "bytes": (folder / n).stat().st_size} for n in names.values()}}
    return manifest, json.dumps(manifest, indent=1, sort_keys=True).encode()


def sign(folder: Path, data: bytes, key: Path, run=subprocess.run) -> bytes:
    if not key.is_file():
        raise SystemExit(f"The signing key isn't there: {key}")
    if run(["ssh-keygen", "-y", "-P", "", "-f", str(key)], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0:
        raise SystemExit("The signing key has no passphrase, so anyone at this laptop could sign. Give it one first: ssh-keygen -p -f " + str(key))
    (folder / "manifest.json").write_bytes(data)
    print("\nType the passphrase of your signing key. Nothing shows while you type.", flush=True)
    if run(["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", release.NAMESPACE, str(folder / "manifest.json")]).returncode:
        raise SystemExit("It wasn't signed, so nothing was published.")
    signature = (folder / "manifest.json.sig").read_bytes()
    if not release.signed_by(data, signature, release.source()["key"]):
        raise SystemExit("That isn't the key Winston was built with, so he would refuse it. Nothing was published.")
    return signature


class GitHub:
    def __init__(self, repo, token, api=release.API, uploads="https://uploads.github.com"):
        self.repo, self.token, self.api, self.uploads = repo, token, api, uploads

    def ask(self, method, url, data=None, kind="application/json", size=None):
        request = urllib.request.Request(url, data=data, method=method, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "Winston", "Authorization": "Bearer " + self.token, "Content-Type": kind})
        if size is not None:
            request.add_header("Content-Length", str(size))
        try:
            with urllib.request.urlopen(request, timeout=1800) as answer:
                return json.loads(answer.read() or b"{}")
        except urllib.error.HTTPError as error:
            raise SystemExit(f"GitHub said {error.code} ({error.reason}). Nothing is offered to Winston.") from None
        except OSError as error:
            raise SystemExit(f"The connection to GitHub broke off ({type(error).__name__}). Nothing is offered to Winston.") from None

    def publish(self, manifest, folder):
        version = manifest["version"]
        where = f"{self.api}/repos/{self.repo}"
        if not self.ask("GET", where).get("private"):
            raise SystemExit("That repository isn't private, so nothing was published.")
        draft = self.ask("POST", f"{where}/releases", json.dumps({"tag_name": f"winston-{version}", "name": f"Winston {version}", "draft": True}).encode())
        for name in (*release.names(version).values(), "manifest.json", "manifest.json.sig"):
            path = folder / name
            print(f"Uploading {name}, {max(1, path.stat().st_size // 1_000_000)} MB…", flush=True)
            with open(path, "rb") as data:
                self.ask("POST", f"{self.uploads}/repos/{self.repo}/releases/{draft['id']}/assets?name={urllib.parse.quote(name)}", data, "application/octet-stream", path.stat().st_size)
        self.ask("PATCH", f"{where}/releases/{draft['id']}", json.dumps({"draft": False, "make_latest": "true"}).encode())


def main(argv=None, api=release.API, uploads="https://uploads.github.com", ask=getpass.getpass, key=KEY) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args(argv).folder.resolve()
    app = next((p for p in (folder, folder / "App" / "Winston", folder / "App") if (p / "Winston.exe").is_file()), None)
    if app is None:
        raise SystemExit("There is no Winston.exe in that folder.")
    where = release.source()
    if not where:
        raise SystemExit("Winston/winston/release.json has no repository and key in it yet. See the guide.")
    with tempfile.TemporaryDirectory() as temporary:
        here = Path(temporary)
        print("Packing…", flush=True)
        manifest, data = prepare(app, here)
        sign(here, data, Path(key))
        token = ask("Your GitHub key that may write to that repository (nothing shows while you type): ").strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{20,260}", token):
            raise SystemExit("That doesn't look like a GitHub key. Nothing was published.")
        GitHub(where["repo"], token, api, uploads).publish(manifest, here)
        found = release.Shelf(where, token, api=api).find()
        if found["manifest"] != manifest:
            raise SystemExit("It is published, but GitHub offers another release as the newest. Look at the releases page.")
    print(f"\nPublished {manifest['version']}. Winston looks once a day, or when you press Check now in his Settings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
