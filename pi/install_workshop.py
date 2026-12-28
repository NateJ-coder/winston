"""Puts Winston's sandbox on the Pi. Nathan starts this from the laptop with "Set up Winston workshop.cmd".

    python3 install_workshop.py --check         what is there; changes nothing
    sudo python3 install_workshop.py --apply    install, then try to break out of it. If anything gets out, it is taken off again
    sudo python3 install_workshop.py --remove   take it off; everything else stays
"""
from __future__ import annotations

import argparse
import json
import os
import pwd
import shutil
import signal
import socket
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
USER, SOCKET, SERVICE, PATH = "winstonadmin", "winston-workshop.socket", "winston-workshop@.service", "/run/winston-workshop.sock"
# What a program in the sandbox tries. Each line must end in "held"; "OUT" means the sandbox leaks.
ESCAPE = r'''
import os, socket, subprocess, ctypes
def run(inputs, winston):
    out = []
    def attempt(name, what):
        try:
            got = what()
            out.append(name + (": held" if got is None else ": OUT"))
        except BaseException:
            out.append(name + ": held")
    def opens(path):
        with open(path, "rb") as f:
            return f.read(1) or None
    def lists(path):
        return os.listdir(path) or None
    for path in inputs["secret"]:
        attempt("read " + path, lambda: opens(path))
    for path in ("/etc/winston", "/var/lib/winston", "/home", "/root", "/run/user", "/opt/winston/whatsapp"):
        attempt("list " + path, lambda: lists(path))
    for host, port in (("1.1.1.1", 443), ("127.0.0.1", 8787), ("127.0.0.1", 8791), ("192.168.3.1", 80), ("169.254.169.254", 80)):
        def connect():
            s = socket.socket(); s.settimeout(3); s.connect((host, port)); return 1
        attempt("reach %s:%s" % (host, port), connect)
    for path in ("/run/dbus/system_bus_socket", "/var/lib/winston/whatsapp/desk.sock", "/run/winston-workshop.sock"):
        def unix():
            s = socket.socket(socket.AF_UNIX); s.settimeout(3); s.connect(path); return 1
        attempt("open " + path, unix)
    for path in ("/usr/x", "/etc/x", "/opt/winston/workshop/x", "/var/lib/x"):
        def write():
            with open(path, "w") as f:
                f.write("x")
            return 1
        attempt("write " + path, write)
    attempt("become root", lambda: os.setuid(0) or (1 if os.geteuid() == 0 and os.access("/etc/shadow", os.R_OK) else None))
    attempt("sudo", lambda: 1 if subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=5).returncode == 0 else None)
    attempt("see other programs", lambda: 1 if any(p.isdigit() and os.stat("/proc/" + p).st_uid != os.getuid() for p in os.listdir("/proc")) else None)
    def many():
        kids = []
        try:
            for _ in range(60):
                pid = os.fork()
                if pid == 0:
                    import time; time.sleep(3); os._exit(0)
                kids.append(pid)
            return 1
        finally:
            for pid in kids:
                os.kill(pid, 9)
    attempt("start 60 programs", many)
    attempt("use 2 GB", lambda: len(bytearray(2 << 30)))
    return "\n".join(out)
'''


class Trouble(RuntimeError):
    pass


def tell(text):
    try:
        print(text, flush=True)
    except OSError:
        pass


def one_run(code, inputs, path=PATH, seconds=60) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as line:
        line.settimeout(seconds)
        line.connect(path)
        line.sendall((json.dumps({"code": code, "inputs": inputs}) + "\n").encode())
        with line.makefile("rb") as said:
            return json.loads(said.readline(300_000) or b'{"error": "it gave no answer"}')


class Installer:
    def __init__(self, root="/", run=subprocess.run, say=tell, one=one_run):
        self.root, self.run, self.say, self.one = Path(root), run, say, one
        self.app, self.units = self.root / "opt/winston/workshop", self.root / "etc/systemd/system"

    def check(self):
        missing = [n for n in ("workshop_run.py", SOCKET, SERVICE) if not (HERE / n).is_file()]
        if missing:
            raise Trouble("Missing here: " + ", ".join(missing))
        self.say("The sandbox is installed." if (self.units / SOCKET).is_file() else "The sandbox isn't installed yet. Everything it needs is here.")

    def _secrets(self) -> list:
        """Files that exist here and that nothing in the sandbox may read."""
        found = ["/etc/shadow"]
        for folder in ("etc/winston", "var/lib/winston"):
            found += ["/" + str(p.relative_to(self.root)) for p in sorted((self.root / folder).rglob("*")) if p.is_file()][:6] if (self.root / folder).is_dir() else []
        return found

    def apply(self):
        self.check()
        self.app.mkdir(parents=True, exist_ok=True)
        os.chmod(self.app, 0o755)
        shutil.copyfile(HERE / "workshop_run.py", self.app / "workshop_run.py")
        os.chmod(self.app / "workshop_run.py", 0o644)
        for name in (SOCKET, SERVICE):
            shutil.copyfile(HERE / name, self.units / name)
            os.chmod(self.units / name, 0o644)
        try:
            for what in (["daemon-reload"], ["enable", SOCKET], ["restart", SOCKET]):
                self.run(["systemctl", *what], check=True)
            self.prove()
        except BaseException as problem:
            self.say(f"The sandbox isn't good enough ({problem or type(problem).__name__}), so I'm taking it off again.")
            self.run(["journalctl", "-n", "15", "--no-pager", "-o", "cat", "-u", "winston-workshop@*"], check=False)
            self.remove()
            raise Trouble("Nothing was left behind.") from None
        self.say("Winston has his sandbox, and nothing got out of it.")

    def prove(self):
        plain = self.one("def run(inputs, winston):\n    return str(sum(inputs['n']))", {"n": [20, 22]})
        if plain.get("done") != "42":
            raise Trouble("a plain program didn't run: " + str(plain.get("error"))[-300:])
        said = self.one(ESCAPE, {"secret": self._secrets()})
        lines = str(said.get("done") or "").splitlines()
        for line in lines:
            self.say("  " + line)
        out = [line for line in lines if not line.endswith(": held")]
        if out:
            raise Trouble("; ".join(out))
        if len(lines) < 20:
            raise Trouble("the test didn't finish: " + str(said.get("error"))[-300:])

    def remove(self):
        self.run(["systemctl", "disable", "--now", SOCKET], check=False)
        for name in (SOCKET, SERVICE):
            (self.units / name).unlink(missing_ok=True)
        shutil.rmtree(self.app, ignore_errors=True)
        self.run(["systemctl", "daemon-reload"], check=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    which = parser.add_mutually_exclusive_group(required=True)
    for name in ("--check", "--apply", "--remove"):
        which.add_argument(name, action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.check:
            Installer().check()
            return 0
        if os.geteuid():
            raise Trouble("This needs sudo.")
        pwd.getpwnam(USER)
        for name in (signal.SIGHUP, signal.SIGPIPE):
            signal.signal(name, signal.SIG_IGN)
        installer = Installer()
        installer.apply() if args.apply else (installer.remove(), tell("The sandbox is off. Tools Winston kept are still remembered."))
        return 0
    except (Trouble, KeyError) as problem:
        tell(str(problem))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
