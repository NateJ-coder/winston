"""Let Claude test tonight: Nathan's window, through which Claude may LOOK at the Pi and at Craige's PC. It changes nothing.

    python Winston/tools/watch.py [--hours 8]

Nathan starts it and types his own passphrase once. His key for the Pi is unlocked only for this window (a private ssh-agent
that is ended when the window closes or the time is up, as finish_pi.py does). Nothing is installed on the Pi or on the PC,
and no new key is made anywhere. Claude holds no key: it leaves a request file in %LOCALAPPDATA%\\Winston\\Requests
(tools/ask.py) and this window answers it, shows it here, and writes it to Requests\\log.txt.

Every word only reads or runs a test that changes nothing:
    pi check | pi errors | pi exercise | pi test <1, 3, 5, 0>            (4, 6 and b make him speak: add the word aloud)
    pc check | pc look | pc errors | pc report | pc matrix | pc exercise
    all overnight        one round of all of the above now, then one every hour, written to Winston\\Reports\\overnight-<date>.txt
Anything else is refused. There is no word that updates, restarts, switches, rolls back, sends, changes a setting, shows a
note on his dad's screen, or runs a command Claude wrote. Addresses, numbers, keys and quoted words are taken out of every
answer, and no email, calendar entry, message, picture of the screen or spoken sentence is read.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Winston"
REQUESTS, REPORTS = HOME / "Requests", HOME / "Reports"
SERVICES = ("winston-whatsapp", "winston-talk", "winston-touch", "winston-brain")
QUIET_TESTS, LOUD_TESTS = ("1", "3", "5", "0"), ("4", "6", "b")
WORDS = {"pi": ("check", "errors", "exercise", "test"), "pc": ("check", "look", "errors", "report", "matrix", "exercise"), "all": ("overnight",)}
MOST_HOURS, USUAL_HOURS = 12, 8
ROUND_EVERY = 3600
PC_REPORT = "AppData\\Local\\Winston\\Companion\\Report"
MAIL = (("fuzio.co.za mail, reading (IMAP)", "cp65.domains.co.za", 993, b"* OK"), ("fuzio.co.za mail, sending (SMTP)", "cp65.domains.co.za", 465, b"220"))
BRIDGE = (("Proton Bridge, reading", 1143), ("Proton Bridge, sending", 1025))
TROUBLE = re.compile(r"(?i)fail|error|unavailable|couldn.t|could not|refused|problem|traceback|exception|warn|no voice|not right|denied|timed? ?out")


def redact(text) -> str:
    """Addresses, numbers, keys and quoted words are taken out before anything is handed to Claude."""
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[address]", str(text))
    text = re.sub(r"(?<![\w.:|/-])(?!\d{4}-\d{2}-\d{2})\+?\d[\d \-]{7,}\d(?![\w.])", "[number]", text)
    text = re.sub(r"“[^”\n]{0,400}”", "“…”", text)
    text = re.sub(r"(?m)^(\s+->\s*).{12,}$", r"\1[his answer, not shown]", text)
    return re.sub(r"(?i)\b(?:sk|xi|AC|SK)[-_]?[A-Za-z0-9_-]{24,}", "[key]", text)


def plan(request):
    """What a request means: ("look", words for the window, what to run) or ("refused", why, None). Nothing is run here."""
    if not isinstance(request, dict):
        return "refused", "That isn't a request.", None
    where, word, args = request.get("where"), request.get("word"), request.get("args")
    if where not in WORDS or word not in WORDS[where] or not isinstance(args, list) or any(not isinstance(a, str) or not re.fullmatch(r"[a-z0-9]{1,12}", a) for a in args):
        return "refused", "not allowed: this window only looks", None
    machine = {"pi": "the Pi", "pc": "Craige's PC", "all": "both"}[where]
    if word == "test":
        if len(args) == 1 and args[0] in QUIET_TESTS:
            return "look", f"tester option {args[0]} on the Pi", ("pi-test", args[0])
        if len(args) == 2 and args[0] in LOUD_TESTS and args[1] == "aloud":
            return "look", f"tester option {args[0]} on the Pi (he will speak)", ("pi-test", args[0])
        return "refused", "not allowed: 4, 6 and b make him speak, so they need the word aloud; other options need a person", None
    if args:
        return "refused", "not allowed: this window only looks", None
    return "look", f"{word} on {machine}", (f"{where}-{word}",)


# ---------------------------------------------------------------- what each look runs. Fixed commands; nothing from the request is run.
def _run(command, env, fed=None, seconds=900, run=subprocess.run) -> tuple[int, str]:
    try:
        done = run(command, input=fed, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=seconds, env=os.environ | env,
                   **({} if fed is not None else {"stdin": subprocess.DEVNULL}))
    except subprocess.TimeoutExpired:
        return 1, "It took too long and was stopped."
    except OSError as error:
        return 1, f"It could not be started: {type(error).__name__}"
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _pi(env, remote, run=subprocess.run, seconds=120):
    import update_pi
    host = update_pi.find_pi()
    if not host:
        return 1, "I can't reach the Pi. Is it switched on?"
    return _run([env.get("WINSTON_SSH", "ssh"), "-o", f"HostName={host}", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", update_pi.ALIAS, remote], env, seconds=seconds, run=run)


def _pc(env, remote, run=subprocess.run, seconds=60):
    import send_to_pc
    host = send_to_pc.find_pc()
    if not host:
        return 1, "I can't reach his PC. Is it on?"
    return _run(["ssh", *send_to_pc.options(host), send_to_pc.ALIAS, remote], env, seconds=seconds, run=run)


def tester(choice, env, python=sys.executable, run=subprocess.run):
    """The Pi tester (test_pi.py) with one option, as Nathan would choose it. It unlocks nothing itself: the key is this window's."""
    return _run([python, str(HERE / "test_pi.py")], env | {"WINSTON_KEY_OPEN": "1"}, fed=f"{choice}\nq\n", seconds=1500, run=run)


def _system_context():
    """The same check the app makes for the company's mail host: Windows' own (see winston/mailbox.py)."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return ssl.create_default_context()


def hello(host, port, wanted, connect=socket.create_connection, wrap=None, seconds=12) -> tuple[bool, str]:
    """Whether a mail server answers its greeting. It stops before any name or password: nothing is signed in to."""
    try:
        with connect((host, port), timeout=seconds) as plain:
            line = (wrap or _system_context().wrap_socket)(plain, server_hostname=host)
            try:
                first = line.recv(200)
            finally:
                line.close()
    except (OSError, ssl.SSLError) as error:
        return False, f"{type(error).__name__}"
    return first.startswith(wanted), "it answers and asks who is there; nobody signed in" if first.startswith(wanted) else "it answered, but not as a mail server"


def look(what, env, run=subprocess.run, python=sys.executable, greet=hello) -> tuple[int, str]:
    kind = what[0]
    if kind == "pi-check":
        return tester("1", env, python, run)
    if kind == "pi-test":
        return tester(what[1], env, python, run)
    if kind == "pi-exercise":
        return tester("x", env, python, run)
    if kind == "pi-errors":
        units = " ".join(f"-u {name}.service" for name in SERVICES)
        code, said = _pi(env, f"journalctl --no-pager -b -p warning -o short-iso -n 400 {units}", run)
        return code, "\n".join([line for line in said.splitlines() if line.strip()][-50:]) or "No warnings or errors since it was switched on."
    if kind in ("pc-check", "pc-matrix"):
        return _run([python, str(HERE / "send_to_pc.py"), "--check"], env, seconds=120, run=run)
    if kind == "pc-look":
        return _run([python, str(HERE / "send_to_pc.py"), "--look"], env, seconds=120, run=run)
    if kind in ("pc-errors", "pc-report"):
        days = [time.strftime("%Y-%m-%d", time.localtime(time.time() - back * 86400)) for back in (1, 0)]
        files = " & ".join(f"type {PC_REPORT}\\{day}.txt 2>nul" for day in days) + (f" & type {PC_REPORT}\\summary.json 2>nul" if kind == "pc-report" else "")
        code, said = _pc(env, f'cmd /c "{files} & ver >nul"', run)        # a day without a file is not a failure
        if kind == "pc-errors":
            said = "\n".join([line for line in said.splitlines() if TROUBLE.search(line)][-50:]) or "No trouble in his report for yesterday and today."
        return code, said
    if kind == "pc-exercise":
        code, said = _run([python, str(HERE / "send_to_pc.py"), "--check"], env, seconds=120, run=run)
        lines = [said.strip()]
        for line in said.splitlines():
            found = re.match(r"\s*(.+?): (NOT READY: (.+)|ready\b.*|no trouble reported\.?)$", line.strip())
            if found:
                lines.append(f"RESULT|{found[1]}|his PC|{'NOT READY' if found[3] else 'PASS'}|{found[3] or 'ready'}")
        if code:
            lines.append("RESULT|Winston on his PC answers|his PC|FAIL|he did not answer the check")
        ports = "; ".join(f"(Test-NetConnection 127.0.0.1 -Port {port} -WarningAction SilentlyContinue).TcpTestSucceeded" for _, port in BRIDGE)
        bridge_code, heard = _pc(env, f'powershell -NoProfile -NonInteractive -Command "{ports}"', run, 90)
        answers = [word for word in heard.split() if word in ("True", "False")]
        for (name, port), answer in zip(BRIDGE, answers + ["?"] * len(BRIDGE)):
            status = "PASS" if answer == "True" else "NOT READY" if answer == "False" else "SKIPPED"
            lines.append(f"RESULT|{name}|his PC|{status}|" + {"True": f"the Bridge is listening on his PC (port {port}); nobody signed in",
                                                             "False": f"the Bridge is not running on his PC (nothing on port {port})"}.get(answer, "I could not ask his PC"))
        for name, host, port, wanted in MAIL:
            fine, why = greet(host, port, wanted)
            lines.append(f"RESULT|{name}|from this network|{'PASS' if fine else 'FAIL'}|{why}")
        for name in ("reading a real email or calendar entry", "looking at his screen for real", "signing a PDF for real"):
            lines.append(f"RESULT|{name}|his PC|SKIPPED|private or needs him; only its readiness is checked, above")
        return code, "\n".join(lines)
    return 1, "not allowed"


# ---------------------------------------------------------------- the hourly round
ROUND = (("pi", "check"), ("pi", "exercise"), ("pi", "errors"), ("pc", "check"), ("pc", "look"), ("pc", "exercise"), ("pc", "errors"))


def results(text) -> list:
    return [tuple(part.strip() for part in line.split("|")[1:5]) for line in text.splitlines() if line.startswith("RESULT|") and line.count("|") >= 4]


def round_report(answers, at=None) -> str:
    """The plain page for one round: a line for every tool and route, then what was said in full."""
    lines = [f"==== Round at {time.strftime('%d %B %Y, %H:%M', time.localtime(at))} ===="]
    found = [row for _, _, _, text in answers for row in results(text)]
    for status in ("FAIL", "NOT READY", "SKIPPED", "PASS"):
        for tool, route, state, detail in found:
            if state == status:
                lines.append(f"{state:<9} {tool}  [{route}]" + (f"  {detail}" if detail else ""))
    for where, word, code, text in answers:
        if code:
            lines.append(f"FAIL      {word} on {where} did not finish (code {code})")
    for where, word, code, text in answers:
        lines += ["", f"---- {where} {word} (code {code})", *[line for line in text.splitlines() if not line.startswith("RESULT|")]]
    return "\n".join(lines) + "\n"


def one_round(env, show=print, do=None, folder=None, clock=time.time) -> Path:
    answers = []
    for where, word in ROUND:
        show(f"  round: {word} on {where}…")
        code, text = (do or look)((f"{where}-{word}",), env)
        answers.append((where, word, code, redact(text)))
    folder = Path(folder or REPORTS)
    folder.mkdir(parents=True, exist_ok=True)
    page = folder / f"overnight-{time.strftime('%Y-%m-%d', time.localtime(clock()))}.txt"
    with open(page, "a", encoding="utf-8") as out:
        out.write(round_report(answers, clock()) + "\n")
    return page


# ---------------------------------------------------------------- the window
def unlock(hours) -> dict:
    """Nathan's Pi key in a private agent for this window only, for at most `hours`. {} when that isn't possible here."""
    import finish_pi
    tools = next((folder for folder in finish_pi.GIT if all((folder / f"{name}.exe").is_file() for name in ("ssh", "ssh-agent", "ssh-add"))), None)
    if tools is None:
        return {}
    said = subprocess.run([str(tools / "ssh-agent.exe"), "-s"], capture_output=True, text=True).stdout
    found = dict(re.findall(r"(SSH_AUTH_SOCK|SSH_AGENT_PID)=([^;\s]+)", said))
    if len(found) != 2:
        return {}
    env = {**found, "WINSTON_SSH": str(tools / "ssh.exe")}
    keys = re.findall(r"(?m)^identityfile (.+)$", subprocess.run(["ssh", "-G", "winston-admin"], capture_output=True, text=True).stdout)
    key = next((k for k in (Path(os.path.expanduser(k.strip().strip('"'))) for k in keys) if k.is_file()), None)
    if key is None:
        finish_pi.lock(env)
        return {}
    print("Type the passphrase of your key once. Take your time. Nothing shows while you type.\n", flush=True)
    if subprocess.run([str(tools / "ssh-add.exe"), "-t", str(int(hours * 3600)), str(key)], env=os.environ | env).returncode:
        finish_pi.lock(env)
        raise SystemExit("The key wasn't unlocked, so nothing was started.")
    return env


def note(folder, line):
    with open(Path(folder) / "log.txt", "a", encoding="utf-8") as log:
        log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def answer_one(path, env, folder, show=print, do=None, state=None) -> dict:
    """Read one request, do it if it is a look, and leave the answer beside it. Returns the answer."""
    mark = path.name.removesuffix(".ask.json")
    try:
        request = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        request = None
    path.unlink(missing_ok=True)
    kind, words, what = plan(request)
    asked = f"{(request or {}).get('where')} {(request or {}).get('word')} {' '.join(map(str, (request or {}).get('args') or []))}".strip() if isinstance(request, dict) else "unreadable"
    if kind == "refused":
        answer = {"ok": False, "code": 4, "decided": "refused", "text": words}
        show(f"{time.strftime('%H:%M')}  REFUSED: {asked[:80]}  ({words})")
    elif what == ("all-overnight",):
        if state is not None:
            state["rounds"], state["next"] = True, 0.0
        answer = {"ok": True, "code": 0, "decided": "look", "text": f"A round of every look starts now and then every hour while this window is open. The page is {REPORTS / ('overnight-' + time.strftime('%Y-%m-%d') + '.txt')}"}
        show(f"{time.strftime('%H:%M')}  Claude asked for the hourly rounds.")
    else:
        show(f"{time.strftime('%H:%M')}  Claude looks: {words}")
        code, text = (do or look)(what, env)
        answer = {"ok": code == 0, "code": code, "decided": "look", "text": redact(text)}
        show("        " + ("done." if code == 0 else f"it did not finish (code {code})."))
    note(folder, f"{asked[:120]} -> {answer['decided']}, code {answer['code']}")
    part = Path(folder) / f"{mark}.answer.part"
    part.write_text(json.dumps(answer), encoding="utf-8")
    part.replace(Path(folder) / f"{mark}.answer.json")
    return answer


def serve(env, until, folder=None, show=print, do=None, clock=time.time, wait=time.sleep, rounds=None) -> None:
    folder = Path(folder or REQUESTS)
    folder.mkdir(parents=True, exist_ok=True)
    for old in list(folder.glob("*.ask.json")) + list(folder.glob("*.answer.json")) + list(folder.glob("*.part")):
        old.unlink(missing_ok=True)
    state = {"rounds": False, "next": 0.0}
    try:
        while clock() < until:
            (folder / "open.json").write_text(json.dumps({"until": until, "at": clock(), "looks_only": True}), encoding="utf-8")
            for path in sorted(folder.glob("*.ask.json")):
                answer_one(path, env, folder, show, do, state)
            if state["rounds"] and clock() >= state["next"]:
                state["next"] = clock() + ROUND_EVERY
                show(f"{time.strftime('%H:%M')}  The hourly round starts.")
                page = (rounds or one_round)(env, show, do)
                note(folder, f"hourly round written to {page}")
                show(f"        written to {page}")
            wait(1)
    finally:
        (folder / "open.json").unlink(missing_ok=True)


def on_close(env):
    """Closing the window with its cross ends the private agent too, so the key is locked at once."""
    if os.name != "nt" or not env:
        return None
    import ctypes
    import finish_pi

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(event):
        (REQUESTS / "open.json").unlink(missing_ok=True)
        finish_pi.lock(env)
        return 0
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)
    return handler


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hours", type=float, default=0)
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    import finish_pi
    print("Let Claude test tonight\n\nClaude may LOOK at the Pi and at Craige's PC and run the tests that change nothing.\n"
          "It cannot update, restart, switch, send or change anything from here, and it never gets your key.\n"
          "Close this window to end it at once.\n")
    hours = args.hours
    while not 0 < hours <= MOST_HOURS:
        typed = input(f"For how many hours? (Enter = {USUAL_HOURS}, at most {MOST_HOURS}) ").strip()
        try:
            hours = float(typed) if typed else USUAL_HOURS
        except ValueError:
            hours = 0
    env = unlock(hours)
    if not env:
        print("I couldn't unlock your key here, so the Pi can't be looked at. Nothing was started.")
        return 1
    kept = on_close(env)                                   # held so that it is not thrown away while the window is open
    until = time.time() + hours * 3600
    print(f"\nOpen until {time.strftime('%H:%M', time.localtime(until))}. What Claude asks shows below, and in {REQUESTS / 'log.txt'}.\n", flush=True)
    try:
        serve(env, until)
    except KeyboardInterrupt:
        pass
    finally:
        finish_pi.lock(env)
        del kept
        print("\nClosed. Your key is locked again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
