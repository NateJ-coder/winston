"""Put a checked build of Winston on Craige's PC, over Tailscale or the office network.

    python Winston/tools/send_to_pc.py --look
    python Winston/tools/send_to_pc.py --stage App_folder --version <commit>     copies and unpacks it there; changes nothing he uses
    python Winston/tools/send_to_pc.py --switch --version <commit>               quits the old one and starts the new one
    python Winston/tools/send_to_pc.py --back                                    the version and settings from before
    python Winston/tools/send_to_pc.py --check                                   Winston on his PC checks himself; nothing is changed

It uses the login Nathan already set up for that PC (`craig-admin` in the SSH settings), so it only talks to the PC whose
key is known. pc_release.ps1 does the work there. No key, password or setting of Nathan's goes along.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ALIAS, TAILSCALE_NAME, LAN = "craig-admin", "craig-winston", "192.168.3.42"
INBOX = "AppData/Local/Winston/Incoming"
SCRIPT = Path(__file__).with_name("pc_release.ps1")
NEVER = re.compile(r"(?i)\.(?:dpapi|key|pem|env|sqlite|db|db-wal|db-shm|log)$|(?:^|/)(?:id_(?:rsa|dsa|ecdsa|ed25519)|winston_craig_)|(?:^|/)(?:config|instance|token_cache)\.json$")


def find_pc() -> str:
    from update_pi import answers, tailscale_address, tailscale_status
    address = tailscale_address(tailscale_status(), TAILSCALE_NAME)
    return next((host for host in (address, LAN) if host and answers(host)), "")


def options(host) -> list:
    return ["-o", f"HostName={host}", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15"]


def ssh(host, command, seconds=60) -> int:
    try:
        return subprocess.run(["ssh", *options(host), ALIAS, command], stdin=subprocess.DEVNULL, timeout=seconds).returncode
    except subprocess.TimeoutExpired:
        print("His PC stopped answering. Look again before trying anything else.", file=sys.stderr)
        return 1


def scp(host, source, name, seconds=900) -> int:
    try:
        return subprocess.run(["scp", "-q", *options(host), str(source), f"{ALIAS}:{INBOX}/{name}"], stdin=subprocess.DEVNULL, timeout=seconds).returncode
    except subprocess.TimeoutExpired:
        return 1


def remote(host, *arguments, seconds=60) -> int:
    """Runs pc_release.ps1 there. The arguments are checked words, never free text."""
    if any(not re.fullmatch(r"[\w-]+", a) for a in arguments):
        raise ValueError("unexpected argument")
    folder = INBOX.replace("/", "\\")
    if ssh(host, f"cmd /c if not exist {folder} mkdir {folder}") or scp(host, SCRIPT, SCRIPT.name, 60):
        print("I couldn't reach his PC properly. Nothing was changed.", file=sys.stderr)
        return 1
    # His virus scanner holds a new file for a moment, so wait until it can be read. The script itself runs once only.
    script = f"{folder}\\{SCRIPT.name}"
    wait = f"for ($i = 0; $i -lt 40; $i++) {{ try {{ [IO.File]::OpenRead((Resolve-Path {script})).Dispose(); break }} catch {{ Start-Sleep -Milliseconds 500 }} }}"
    return ssh(host, f'powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "{wait}; & .\\{script} {" ".join(arguments)}; exit $LASTEXITCODE"', seconds)


def package(app: Path, target: Path) -> str:
    """Zips the built app and gives its fingerprint. Refuses a build that has anything private in it."""
    files = sorted(p for p in app.rglob("*") if p.is_file())
    if not (app / "Winston.exe").is_file():
        raise SystemExit(f"There is no Winston.exe in {app}.")
    if private := [str(p.relative_to(app)) for p in files if p.name != "cacert.pem" and NEVER.search(p.relative_to(app).as_posix())]:
        raise SystemExit("These don't belong in a build, so I stopped: " + ", ".join(private[:5]))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
        for path in files:
            out.write(path, "Winston/" + path.relative_to(app).as_posix())
    digest = hashlib.sha256()
    with open(target, "rb") as data:
        while piece := data.read(1 << 20):
            digest.update(piece)
    return digest.hexdigest()


REPORT = "AppData/Local/Winston/Companion/Report"


def fetch_report(host, kept=None, copy=subprocess.run) -> int:
    """Copies the Report folder from his PC into a dated folder here. It only reads there."""
    import os
    import time
    kept = Path(kept or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Winston" / "Reports from his PC") / time.strftime("%Y-%m-%d %H%M")
    kept.mkdir(parents=True, exist_ok=True)
    try:
        code = copy(["scp", "-q", "-r", *options(host), f"{ALIAS}:{REPORT}", str(kept)], stdin=subprocess.DEVNULL, timeout=300).returncode
    except subprocess.TimeoutExpired:
        code = 1
    if code:
        print("I couldn't copy the report. His PC may not have made one yet (it starts with build two).", file=sys.stderr)
        return 1
    print(f"Winston's report is in {kept}", flush=True)
    return 0


THERE = "AppData\\Local\\Winston\\Companion\\Report"


def check(host, run=subprocess.run, pause=None, tries=15) -> int:
    """Ask the Winston that is running on his PC to check himself, and print what he says. It leaves one empty file in his
    report folder for a moment; Winston answers with a text file beside it. Nothing he uses is changed and nothing is done."""
    import time
    pause = pause or time.sleep

    def there(command, seconds=30):
        try:
            return run(["ssh", *options(host), ALIAS, command], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=seconds)
        except subprocess.TimeoutExpired:
            return None
    asked = there(f'cmd /c "if exist {THERE} (del /q {THERE}\\check.txt 2>nul & type nul > {THERE}\\check.ask & echo asked) else (echo nofolder)"')
    if asked is not None and not asked.returncode and "nofolder" in asked.stdout:
        print("NOT TESTED: the Winston on his PC is from before this check. He needs build two-c or newer there; the connection to his PC is fine.", file=sys.stderr)
        return 3
    if asked is None or asked.returncode or "asked" not in asked.stdout:
        print("I couldn't log in to his PC to ask. Is it on, and on the same network?", file=sys.stderr)
        return 1
    for _ in range(tries):
        pause(2)
        got = there(f'cmd /c "if exist {THERE}\\check.ask (echo waiting) else (type {THERE}\\check.txt)"')
        if got is not None and not got.returncode and got.stdout.strip() and got.stdout.strip() != "waiting":
            print(got.stdout.strip(), flush=True)
            return 0
    there(f'cmd /c "del /q {THERE}\\check.ask 2>nul"')
    print("Winston did not answer. He is not running on his PC, or the version there is from before this check (build two-c).", file=sys.stderr)
    return 1


PROPOSED = "AppData/Local/Winston/Companion/Proposed"


def contacts(host, source: Path) -> int:
    """Leaves a list of names and addresses on his PC as a suggestion. Nobody is added until somebody there presses "Add them"."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from winston import people
    try:
        rows = people.read_list(source.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as why:
        print(f"I haven't sent it. {why}", file=sys.stderr)
        return 1
    folder = PROPOSED.replace("/", "\\")
    if ssh(host, f"cmd /c if not exist {folder} mkdir {folder}"):
        return 1
    try:
        code = subprocess.run(["scp", "-q", *options(host), str(source), f"{ALIAS}:{PROPOSED}/contacts.csv"], stdin=subprocess.DEVNULL, timeout=60).returncode
    except subprocess.TimeoutExpired:
        code = 1
    print(f"Suggested {len(rows)} people. They wait in Settings, People I know, until he presses Add them." if not code else "It didn't arrive.", flush=True)
    return code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--look", action="store_true")
    mode.add_argument("--stage", type=Path, metavar="APP_FOLDER")
    mode.add_argument("--switch", action="store_true")
    mode.add_argument("--back", action="store_true")
    mode.add_argument("--report", action="store_true", help="copy Winston's fault record from his PC to this laptop; nothing there is changed")
    mode.add_argument("--check", action="store_true", help="ask the Winston running on his PC to check himself: the desk unit, and whether each thing is ready")
    mode.add_argument("--contacts", type=Path, metavar="LIST.csv", help="suggest people for Winston to know (name,email on each line); he adds them himself")
    parser.add_argument("--version", default="")
    args = parser.parse_args(argv)
    version = args.version[:12]
    if (args.stage or args.switch) and not re.fullmatch(r"[0-9a-f]{12}", version):
        parser.error("--version needs the commit the build was made from")
    host = find_pc()
    if not host:
        print("I can't reach his PC. Is it on, and is Tailscale running on it?", file=sys.stderr)
        return 1
    print(f"Found his PC at {host}.", flush=True)
    if args.look:
        return remote(host, "-Do", "look")
    if args.report:
        return fetch_report(host)
    if args.check:
        return check(host)
    if args.contacts:
        return contacts(host, args.contacts)
    if args.back:
        return remote(host, "-Do", "back", seconds=300)
    if args.switch:
        return remote(host, "-Do", "switch", "-Version", version, seconds=420)
    with tempfile.TemporaryDirectory() as folder:
        packed = Path(folder) / f"{version}.zip"
        digest = package(args.stage.resolve(), packed)
        print(f"Sending {packed.stat().st_size // 1_000_000} MB…", flush=True)
        if remote(host, "-Do", "look") or scp(host, packed, f"{version}.zip"):
            print("The package didn't arrive. Nothing was changed on his PC.", file=sys.stderr)
            return 1
    return remote(host, "-Do", "stage", "-Version", version, "-Sha", digest, seconds=600)


if __name__ == "__main__":
    raise SystemExit(main())
