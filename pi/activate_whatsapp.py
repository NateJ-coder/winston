"""Run privately on Winston with sudo after staging the WhatsApp release and enabling Funnel."""
from getpass import getpass
import base64
import fcntl
import hashlib
import json
import os
import pwd
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error
import urllib.parse


def install_secret(creds, name, value):
    with tempfile.TemporaryDirectory(dir=creds) as folder:
        tmp = Path(folder) / name
        run("systemd-creds", "encrypt", "--with-key=host", "--name=" + name, "-", str(tmp),
            input=value.encode())
        tmp.replace(creds / name)


def provision_from_account(options, creds):
    sid = options["account_sid"]
    if not re.fullmatch(r"AC[0-9a-fA-F]{32}", sid):
        raise SystemExit("Invalid configured Account SID.")
    print("READY_FOR_TOKEN", flush=True)
    entry = json.loads(sys.stdin.buffer.readline(2048))
    token = entry["token"].strip()
    if not re.fullmatch(r"[0-9a-fA-F]{32}", token):
        raise SystemExit("Use the Account Auth Token from the Twilio account dashboard.")
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Keys"

    def request(path, method="GET", data=None):
        req = urllib.request.Request(url + path, method=method, data=data,
                                     headers={"Authorization": "Basic " + auth})
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                return json.load(response) if method != "DELETE" else None
        except urllib.error.HTTPError as exc:
            if method == "DELETE" and exc.code == 404:
                return
            raise SystemExit(f"Twilio returned HTTP {exc.code} during {method}. Check the Account Auth Token and account.") from None

    request(".json?PageSize=1")
    if entry.get("revoke") is True:
        old = options.get("exposed_key_sid", "")
        if not re.fullmatch(r"SK[0-9a-fA-F]{32}", old):
            raise SystemExit("Missing the exact key to revoke.")
        request("/" + old + ".json", "DELETE")
        print("Exposed key revoked or already absent.", flush=True)
    receipt = creds / "whatsapp-standard-key.sid"
    if receipt.is_file() and (creds / "TWILIO_API_KEY_SECRET").is_file():
        key = receipt.read_text().strip()
    else:
        pending = creds / "whatsapp-key-creation.pending"
        if pending.exists():
            raise SystemExit("Previous Twilio key creation needs reconciliation. No second key was requested.")
        pending.touch(exist_ok=False)
        result = request(".json", "POST", urllib.parse.urlencode({"FriendlyName": "Winston WhatsApp gateway"}).encode())
        key = result["sid"]
        if not re.fullmatch(r"SK[0-9a-fA-F]{32}", key) or not result.get("secret"):
            raise SystemExit("Unexpected key creation response.")
        install_secret(creds, "TWILIO_API_KEY_SECRET", result["secret"])
        receipt.write_text(key)
        pending.unlink()
    install_secret(creds, "TWILIO_AUTH_TOKEN", token)
    return sid, key


def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)


def main():
    from_form = sys.argv[1:] == ["--account-token-stdin"]
    if os.geteuid() or (not from_form and not os.isatty(0)):
        raise SystemExit("Run from an interactive sudo terminal on the Pi.")
    os.umask(0o077)
    stage = Path(__file__).resolve().parent
    etc = Path("/etc/winston")
    etc.mkdir(mode=0o700, parents=True, exist_ok=True)
    creds = etc / "credentials.encrypted"
    creds.mkdir(mode=0o700, exist_ok=True)
    options = json.loads((stage / "installation.json").read_text())
    host = options["host"]
    if not re.fullmatch(r"[a-z0-9-]+\.[a-z0-9.-]+\.ts\.net", host):
        raise SystemExit("Invalid Tailscale public host")
    device = options["device"]
    if not re.fullmatch(r"win-[a-z0-9]+", device):
        raise SystemExit("Invalid worker device")
    jobs = Path("/var/lib/winston/jobs")
    if options["root"] not in json.loads((jobs / "devices" / (device + ".json")).read_text())["roots"]:
        raise SystemExit("The selected documents root must be enrolled on the Pi")
    settings = etc / "whatsapp.env"
    lock = (etc / "whatsapp-setup.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if from_form and settings.exists():
        raise SystemExit("WhatsApp configuration already exists. Check the running service before reconfiguring.")
    if from_form:
        sid, key = provision_from_account(options, creds)
    elif not settings.exists():
        sid = options.get("account_sid") or input("Twilio Account SID (AC...): ").strip()
        if options.get("account_sid"):
            print("Using the configured Twilio account ending in " + sid[-4:] + ".")
        key = input("New Twilio Standard API key SID (SK...): ").strip()
        if not re.fullmatch(r"AC[0-9a-fA-F]{32}", sid) or not re.fullmatch(r"SK[0-9a-fA-F]{32}", key):
            raise SystemExit("Expected a Twilio Account SID and Standard API key SID.")
    print("Secret entry is hidden. Paste one value at its prompt and press Enter, even though no characters appear.")
    for name in ("TWILIO_AUTH_TOKEN", "TWILIO_API_KEY_SECRET"):
        dest = creds / name
        if not dest.exists():
            value = getpass(name + " (hidden): ").strip()
            if not value or any(ch.isspace() for ch in value):
                raise SystemExit("Empty credential")
            install_secret(creds, name, value)
    contacts = etc / "notification-contacts.json"
    if not contacts.exists():
        run("install", "-m", "0600", str(stage / "contacts.json"), str(contacts))
    sender = json.loads(contacts.read_text())["whatsapp_sender"]
    sender = sender["e164"] if isinstance(sender, dict) else sender.removeprefix("whatsapp:")
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", sender):
        raise SystemExit("Invalid WhatsApp sender in the contact configuration")
    if not settings.exists():
        settings.write_text(f"PUBLIC_BASE_URL=https://{host}\nWINSTON_WINDOWS_DEVICE={device}\n"
                            f"WINSTON_WHATSAPP_ROOT={options['root']}\nWINSTON_WHATSAPP_FROM=whatsapp:{sender}\n"
                            f"TWILIO_ACCOUNT_SID={sid}\nTWILIO_API_KEY_SID={key}\n")
    app = Path("/opt/winston/whatsapp")
    app.mkdir(mode=0o755, exist_ok=True)
    os.chmod(app, 0o755)
    source = stage / "release"
    if any(p.is_symlink() for p in source.rglob("*")):
        raise SystemExit("Unexpected link in staged code")
    digest = hashlib.sha256()
    for p in sorted(source.rglob("*")):
        if p.is_file():
            digest.update(str(p.relative_to(source)).encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    target = app / digest.hexdigest()[:16]
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=app) as folder:
            copied = Path(folder) / "release"
            shutil.copytree(source, copied)
            run("chmod", "-R", "a+rX,go-w", str(copied))
            copied.rename(target)
    link = app / "current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(target)
    link.replace(app / "current")
    for name in ("audit", "approvals", "maintenance-feedback", "requests", "queue", "replies"):
        directory = jobs / name
        if not directory.exists():
            run("install", "-d", "-o", "winstonadmin", "-g", "winston-jobs", "-m", "2770", str(directory))
        elif name in ("approvals", "requests", "queue", "replies"):      # his PC's account works in these too
            run("chgrp", "winston-jobs", str(directory))
            run("chmod", "g+rwxs", str(directory))
    run("install", "-m", "0644", str(stage / "winston-whatsapp.service.template"),
        "/etc/systemd/system/winston-whatsapp.service")
    if (creds / "ANTHROPIC_API_KEY").is_file() and (target / "whatsapp_dialogue.py").is_file():
        dropins = Path("/etc/systemd/system/winston-whatsapp.service.d")
        dropins.mkdir(mode=0o755, exist_ok=True)
        (dropins / "dialogue.conf").write_text(
            "[Service]\nLoadCredentialEncrypted=ANTHROPIC_API_KEY:/etc/winston/credentials.encrypted/ANTHROPIC_API_KEY\n"
        )
    run("loginctl", "enable-linger", "winstonadmin")
    run("systemctl", "daemon-reload")
    uid = pwd.getpwnam("winstonadmin").pw_uid
    userctl = ["runuser", "-u", "winstonadmin", "--", "env", f"XDG_RUNTIME_DIR=/run/user/{uid}",
               f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus", "systemctl", "--user"]
    if subprocess.run(userctl + ["is-active", "--quiet", "winston-whatsapp-preflight"]).returncode == 0:
        run(*userctl, "stop", "winston-whatsapp-preflight")
    run("systemctl", "enable", "winston-whatsapp.service")
    run("systemctl", "restart", "winston-whatsapp.service")
    for _ in range(20):
        try:
            if urllib.request.urlopen("http://127.0.0.1:8787/healthz", timeout=2).read() == b"ok":
                print("Local gateway ready. Verify public HTTPS and signed delivery in Twilio.")
                return
        except OSError:
            time.sleep(0.5)
    raise SystemExit("The gateway did not become ready. Check systemctl status winston-whatsapp.")


if __name__ == "__main__":
    main()
