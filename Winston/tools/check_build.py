"""Start a freshly built Winston.exe in a throwaway profile and use it once. Installs nothing.

    .venv\\Scripts\\python.exe tools\\check_build.py            after build.ps1, before it goes on his PC

The tests run from the source and can't see what is missing from the build. Nothing is shown on the screen, so somebody can go on
working there. Add --show for the part that has to be seen: it opens a small practice window and points at something in it.
"""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.request, urllib.error
from pathlib import Path
WINSTON = Path(__file__).resolve().parents[1]
show = "--show" in sys.argv; given = [a for a in sys.argv[1:] if a != "--show"]
exe = Path(given[0]) if given else WINSTON / "App" / "Winston" / "Winston.exe"; home = Path(tempfile.mkdtemp(prefix="winston-smoke-")); good = bad = 0
def check(name, ok, more=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok); print(("ok   " if ok else "FAIL ") + name, more if not ok or more else "", flush=True)
env = dict(os.environ, WINSTON_HOME=str(home), WINSTON_DRAFTS=str(home / "Drafts"), WINSTON_TEST_API="1", WINSTON_DEMO_STEP_DELAY="0", **({"WINSTON_TEST_SHOW": "1"} if show else {}))
t = time.time(); p = subprocess.Popen([str(exe), "--background"], env=env)
inst = home / "instance.json"
while not inst.is_file() and time.time() - t < 60: time.sleep(.2)
check("starts", inst.is_file(), f"{time.time()-t:.1f}s")
if not inst.is_file(): p.kill(); sys.exit(1)
i = json.loads(inst.read_text()); base = f"http://127.0.0.1:{i['port']}"
def api(name, body=None, method="POST"):
    r = urllib.request.Request(base + "/api/" + name, method=method, data=None if method == "GET" else json.dumps(body or {}).encode(),
                               headers={"X-Winston-Token": i["token"], "Content-Type": "application/json"})
    try: return json.load(urllib.request.urlopen(r, timeout=40))
    except urllib.error.HTTPError as e: return {"http": e.code, "body": e.read()[:200].decode(errors="replace")}
status = lambda: api("status", method="GET")
time.sleep(4); s = status()
check("status", s.get("version"), s.get("worker", {}).get("label", str(s)[:200]))
check("desktop helper ready", s["desktop"]["helper"]["ready"], s["desktop"]["helper"]["last_error"] or "")
check("reads scans (Tesseract)", s["capabilities"]["ocr"]["available"])
try: urllib.request.urlopen(base + "/api/status"); check("no token refused", False)
except urllib.error.HTTPError as e: check("no token refused", e.code in (401, 403), e.code)
check("add a task", "task" in api("day-add", {"text": "Phone the plumber on Friday"}))
d = api("day"); check("today", d["brief"]["first"] and d["name"] is not None, str(d)[:150] if not d.get("brief") else "")
check("guide", api("capability-help", {"question": "How do I select part of my screen?"}).get("handled"))
sample = home / "docs"; sample.mkdir(); made = api("create-sample", {"path": str(sample)}); check("sample folder", made.get("ok"), made if not made.get("ok") else "")
r = api("demo-submit", {}); jid = r.get("job_id")
for _ in range(100):
    s = status(); j = next((x for x in s["jobs"] if x["id"] == jid), None)
    if j and j["status"] in ("completed", "failed", "partial", "rejected"): break
    time.sleep(.3)
check("prepares the Azores draft", j and j["status"] == "completed", j and j.get("message"))
for kind, params in (("filepath_search", {"query": "Azores"}), ("file_index_status", {}), ("doc_search", {"description": "Azores financial statements 2022"})):
    r = api("demo-submit-job", {"kind": kind, "params": params}); jid = r.get("job_id"); j = None
    for _ in range(100):
        j = next((x for x in status()["jobs"] if x["id"] == jid), None)
        if j and j["status"] in ("completed", "failed", "partial", "rejected"): break
        time.sleep(.3)
    check("job " + kind, j and j["status"] in ("completed", "partial"), j and f"{j['status']}: {j.get('message')}")
r = api("demo-submit-job", {"kind": "browser_task", "params": {"site": "wcu", "task": "x"}}); time.sleep(3)
j = next((x for x in status()["jobs"] if x["id"] == r.get("job_id")), None); check("a website task without his OK is refused", j and j["status"] == "rejected", j and j["status"])
n = api("notebook"); check("notebook", "week" in n, str(n)[:200] if "week" not in n else "")
check("switches save", api("screen-analysis", {"enabled": True}).get("ok") and api("helper", {"enabled": True}).get("ok") and api("mute", {"muted": True}).get("ok"))
r = api("preference-say", {"text": "I don't like your cards there, move them to the right"}); check("changes a preference from a sentence", r.get("undo") and "right" in r.get("said", ""), r.get("said", str(r)[:150]))
check("and changes it back", "left" in api("preference-undo").get("said", ""))
r = api("command", {"text": "quiet for 10 minutes"}); check("one line keeps him quiet", str(r.get("said", "")).startswith("Quiet until") and status()["quiet"] in ("asked", "muted"), str(r)[:150])
check("and lets him talk", "speak" in str(api("command", {"text": "talk"}).get("said")))
check("his keys are free on this PC", not status()["keys_taken"], ", ".join(status()["keys_taken"]))
check("a bad Claude key is refused", "error" in api("ai-key", {"key": "nonsense"}))
pages = ["/", "/Desk/index.html", "/Desk/index.html?page=tasks", "/Desk/index.html?page=find", "/Desk/index.html?page=work", "/Welcome%20UI/welcome.html", "/Welcome%20UI/taps.html", "/Lookup%20UI/lookup.html", "/Practice/practice.html"]
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome")
    for path in pages:
        g = b.new_page(); errs = []
        g.on("pageerror", lambda e: errs.append(str(e))); g.on("response", lambda r: errs.append(f"{r.status} {r.url.split('?')[0][-60:]}") if r.status >= 400 and "favicon" not in r.url else None)
        g.goto(base + path + "#t=" + i["token"]); g.wait_for_timeout(1800)
        check("page " + path, not errs and len(g.inner_text("body")) > 40, "; ".join(errs[:4])); g.close()
    b.close()
# Show me where, inside the built app, on a practice window of its own. No key, so nothing can be sent.
import win32gui, win32con
sys.path.insert(0, str(WINSTON))
from winston.browser import chrome_path
from winston import winutil
page = home / "p.html"; page.write_text("<title>Practice portal</title><h1>Practice portal</h1><label>Email<input></label><label>Password<input type=password></label><button>Sign in</button>", encoding="utf-8")
if show: subprocess.Popen([chrome_path(), f"--app={page.as_uri()}", f"--user-data-dir={home/'c'}", "--window-size=800,600", "--no-first-run"])
h = 0
for _ in range(60 if show else 0):
    time.sleep(.25); h = win32gui.FindWindow(None, "Practice portal")
    if h: break
if show: time.sleep(2); winutil.focus_window(h); time.sleep(.6)
if not show: print("not tried: show me where, because it has to be seen (--show)")
elif win32gui.GetForegroundWindow() == h:
    api("show-me", {"question": "I can't log in here"}); said = ""
    for _ in range(40):
        time.sleep(.5); said = " | ".join(e["text"] for e in status()["events"] if "where to click" in e["text"])
        if said: break
    check("show me where, in the built app", said.startswith("Showed him"), said or "no answer")
else: print("skip show me where: the laptop is locked or another window holds the front")
if h: win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
api("quit"); 
try: p.wait(25); check("quits cleanly", p.returncode == 0, p.returncode)
except subprocess.TimeoutExpired: check("quits cleanly", False); subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
log = (home / "logs" / "worker.log").read_text(encoding="utf-8", errors="replace")
print("log warnings:", [l[20:220] for l in log.splitlines() if " ERROR " in l or "Traceback" in l or "Unexpected" in l][:8])
q = subprocess.Popen([str(exe), "--background"], env=env); t = time.time(); inst2 = None
while time.time() - t < 40:
    time.sleep(.4)
    if inst.is_file(): inst2 = json.loads(inst.read_text()); break
if inst2:
    i = inst2; base = f"http://127.0.0.1:{i['port']}"; time.sleep(3); d = api("day"); check("after a restart his list is still there", any("plumber" in x["text"] for x in d["brief"]["first"])); api("quit")
    try: q.wait(25)
    except subprocess.TimeoutExpired: subprocess.run(["taskkill", "/PID", str(q.pid), "/T", "/F"], capture_output=True)
else: check("restarts", False)
print(f"BUILD CHECK: {good} ok, {bad} failed"); time.sleep(1); shutil.rmtree(home, ignore_errors=True); sys.exit(bool(bad))
