"""Winston's browser on a practice website, in the real Chrome on this PC (without a visible window).

Claude is played by a script, so nothing here needs a key or the internet.
"""
from __future__ import annotations

import http.server
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HOME = tempfile.mkdtemp(prefix="winston-browser-")
os.environ["WINSTON_HOME"] = HOME
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston import browser as br, browserai, browsertool, worker  # noqa: E402
from winston.jobs import web  # noqa: E402
from winston.jobs.azores import JobError  # noqa: E402

PAGES = {
    "/": """<h1>Home</h1><nav><a href="/complaints">Complaints</a> <a href="/payments">Payments</a> <a href="https://example.com/">Partner</a></nav>""",
    "/complaints": """<h1>Complaints</h1><form action="/results"><label>Building <input name=b></label>
        <label>Status <select name=s><option>All</option><option>Open</option></select></label><button>Search</button></form>""",
    "/results": """<h1>Results</h1><p>Tarragona: 3 open complaints</p><iframe src="/frame" title="extra"></iframe>
        <button onclick="document.title='approved'">Approve all</button>
        <button onclick="document.title='saved'">Save</button>
        <button onclick="document.title=confirm('Close it?')?'yes':'no'">Close complaint</button>
        <button class="icon fa-trash" onclick="document.title='gone'"></button>""",
    "/frame": """<button onclick="parent.document.title='from frame'">Show more</button><button onclick="parent.document.title='paid'">Pay now</button>""",
    "/payments": """<h1>Payments</h1><form action="/paid"><label>Amount <input name=a></label><button>Pay</button></form>""",
    "/login": """<h1>Sign in</h1><form><input type=password aria-label=Password></form><script>setTimeout(()=>location='/complaints',2500)</script>""",
    "/account/login": """<h1>Welcome</h1><form onsubmit="return false"><label>Email address <input id=u name=user></label><label>Password <input id=p type=password></label>
        <button onclick="document.getElementById('p').value ? location='/verify' : 0">Sign in</button></form>""",
    "/verify": """<h1>Check your phone</h1><form onsubmit="return false"><input id=c autocomplete="one-time-code" aria-label="Code"><button onclick="location='/complaints'">Verify</button></form>""",
    "/signin": """<h1>Stay signed in?</h1><p>Hello craige@example.co.za</p><div role=alert>Your password has expired.</div><button onclick="location='/complaints'">Yes</button><button>No</button>""",
    "/twins": """<button>Open</button><button>Open</button>""",
}
SEEN = []


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        SEEN.append(self.path)
        body = PAGES.get(path, "<h1>Nothing here</h1>").encode()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"<!doctype html><title>Practice</title>" + body)

    def log_message(self, *_):
        pass


def use(name, **given):
    return {"type": "tool_use", "id": f"t{time.perf_counter_ns()}", "name": name, "toolset_name": "browser", "input": given}


class Script:
    """Stands in for Claude: each entry is a list of calls, final text, or a function of the last results."""

    def __init__(self, *turns):
        self.turns, self.payloads = list(turns), []

    def __call__(self, payload):
        self.payloads.append(json.loads(json.dumps(payload)))
        turn = self.turns.pop(0)
        if callable(turn):
            turn = turn(payload["messages"][-1]["content"])
        content = [{"type": "text", "text": turn}] if isinstance(turn, str) else turn
        return {"content": content, "usage": {"input_tokens": 100, "output_tokens": 10}}


def ref_of(words):
    def look(content):
        text = content if isinstance(content, str) else json.dumps(content).replace('\\"', '"')
        line = next(part for part in text.replace("\\n", "\n").split("\n") if words in part)
        return "ref_" + line.split("[ref_")[1].split("]")[0]
    return look


def click(words):
    return lambda content: [use("left_click", target={"type": "ref", "ref": ref_of(words)(content)})]


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/"
        cls.site = br.Site("practice", "Practice", cls.url, ("127.0.0.1",))
        cls.said = []
        cls.open = br.Browser(cls.site, headless=True, beat=0.05, say=cls.said.append, sign_in_seconds=12)
        cls.b = cls.open.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.browser.new_browser_cdp_session().send("Browser.close")
        cls.open.__exit__()
        cls.server.shutdown()

    def setUp(self):
        self.said.clear()
        self.b.open("/")
        self.b.page.evaluate("document.title = 'Practice'")

    def work(self, task, route=None, details=None, ask=None):
        return web.work(self.b, task, route, details or {}, ask=ask)

    ROUTE = {"name": "Open complaints", "site": "practice", "steps": [
        {"do": "open", "url": "/"}, {"do": "click", "role": "link", "name": "Complaints"},
        {"do": "fill", "role": "textbox", "name": "Building", "value": "{building}"},
        {"do": "fill", "role": "combobox", "name": "Status", "value": "Open"},
        {"do": "click", "role": "button", "name": "Search"}, {"do": "expect", "text": "{building}"}, {"do": "read"}]}

    def test_saved_route_needs_no_claude(self):
        started = time.time()
        out = self.work("open complaints", self.ROUTE, {"building": "Tarragona"})
        self.assertIn("3 open complaints", out["said"])
        self.assertEqual((out["claude_steps"], out["left_for_you"]), (0, ""))
        self.assertIn("b=Tarragona&s=Open", self.b.page.url)
        print(f"PASS a five-page-action route took {time.time() - started:.1f}s")

    def test_claude_mends_one_step_and_the_route_goes_on(self):
        route = json.loads(json.dumps(self.ROUTE))
        route["steps"][1]["name"] = "Old complaints menu"
        ask = Script(click('link "Complaints"'), "DONE: Opened Complaints.")
        with patch.object(br, "FIND_SECONDS", 0.3), patch.object(br.Browser.locate, "__defaults__", (0.3,)):
            out = self.work("open complaints", route, {"building": "Tarragona"}, ask)
        self.assertIn("3 open complaints", out["said"])
        self.assertEqual(out["claude_steps"], 1)
        note = json.loads((web.folder() / "repairs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((note["step"], note["worked"]), (2, [{"do": "click", "role": "link", "name": "Complaints"}]))
        self.assertEqual(ask.payloads[0]["tools"][0]["type"], "browser_toolset_20260801")
        self.assertEqual(ask.payloads[1]["messages"][-1]["content"][0]["toolset_name"], "browser")

    def test_claude_does_a_new_task_and_suggests_a_route(self):
        ask = Script(click('link "Complaints"'), [use("read_page", filter="interactive")],
                     lambda c: [use("form_input", target={"type": "ref", "ref": ref_of('"Building"')(c)}, value="Tarragona"),
                                use("left_click", target={"type": "ref", "ref": ref_of('"Search"')(c)}), use("screenshot")],
                     "DONE: Tarragona has 3 open complaints.")
        out = self.work("how many complaints has Tarragona", ask=ask)
        self.assertEqual(out["said"], "Tarragona has 3 open complaints.")
        self.assertTrue(out["suggested"])
        self.assertEqual(ask.payloads[-1]["messages"][-1]["content"][-1]["content"][0]["type"], "image")
        self.assertIsNone(web.choose_route("practice", "how many complaints has Tarragona"), "a suggestion is not in use")
        web.save_route(web.routes(suggested=True)[0])
        again = self.work("x", web.choose_route("practice", "How many complaints has Tarragona?"))
        self.assertIn("3 open complaints", again["said"])

    def test_final_buttons_are_left_for_the_user(self):
        for words in ('"Approve all"', '"Save"', '"Pay now"', 'button ""'):
            with self.subTest(words):
                self.b.open("/results")
                out = self.work("finish it", ask=Script(click(words)))
                self.assertIn("yourself", out["left_for_you"])
                self.assertEqual(self.b.page.title(), "Practice")
        box = self.b.page.get_by_role("button", name="Approve all").bounding_box()
        out = self.work("by position", ask=Script([use("left_click", target={"type": "coordinate", "x": int(box["x"] + 9), "y": int(box["y"] + 9)})]))
        self.assertIn("Approve all", out["left_for_you"])
        self.b.open("/results")
        frame = self.b.page.frame_locator("iframe").get_by_role("button", name="Pay now").bounding_box()
        out = self.work("inside a frame", ask=Script([use("left_click", target={"type": "coordinate", "x": int(frame["x"] + 9), "y": int(frame["y"] + 9)})]))
        self.assertIn("Pay now", out["left_for_you"])

    def test_enter_cannot_pay(self):
        self.b.open("/payments")
        before = len(SEEN)
        out = self.work("pay", ask=Script(lambda c: [use("left_click", target={"type": "ref", "ref": ref_of('textbox "Amount"')(c)}),
                                                     use("type", text="500"), use("key", text="Enter")]))
        self.assertIn("“Pay”", out["left_for_you"])
        self.assertFalse([p for p in SEEN[before:] if p.startswith("/paid")])

    def test_a_route_may_save_only_where_allowed_and_never_approve(self):
        def route(name, **more):
            return {"name": "r", "site": "practice", "steps": [{"do": "open", "url": "/results"}, {"do": "click", "role": "button", "name": name, **more}]}
        self.assertTrue(self.work("s", route("Save"))["left_for_you"])
        self.assertEqual(self.work("s", route("Save", allow=True))["left_for_you"], "")
        self.assertEqual(self.b.page.title(), "saved")
        self.assertTrue(self.work("s", route("Approve all", allow=True))["left_for_you"])

    def test_popup_questions_are_not_answered_yes(self):
        self.b.open("/results")
        self.b.click(self.b.locate({"role": "button", "name": "Close complaint"}))
        self.assertEqual(self.b.page.title(), "no")
        self.assertEqual(self.b.notes.pop(), "Close it?")

    def test_sign_in_waits_for_the_user_and_claude_sees_nothing(self):
        ask = Script("DONE: here")
        self.b.open("/login")
        self.assertIn("/complaints", self.b.page.url)
        out = self.work("look", ask=ask)
        self.assertEqual(out["said"], "here")
        self.assertIn("Please sign in", self.said[0])
        self.assertNotIn("Sign in", ask.payloads[0]["messages"][0]["content"])

    def user(self, *acts):
        """He types while Winston waits: runs one act at each look."""
        acts = list(acts)

        def tick():
            if acts and acts[0]() is not False:
                acts.pop(0)
        return patch.object(self.b, "tick", tick)

    def outline(self):
        return self.b.page.evaluate("""() => { const b = document.getElementById('winston-outline'); if (!b) return null; const r = b.getBoundingClientRect();
            b.style.display = 'none'; const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); b.style.display = ''; return [e.id || e.innerText, b.innerText]; }""")

    def test_he_is_shown_where_to_sign_in_one_step_at_a_time(self):
        page, seen = self.b.page, []

        def look():
            seen.append(self.outline())
        secret = "hunter2-" + "x" * 8
        with self.user(lambda: None, look, lambda: page.fill("#u", "craige@example.co.za"), lambda: page.focus("#p"), look, lambda: page.keyboard.type(secret), look,
                       lambda: page.evaluate("document.activeElement.blur()"), lambda: None, look, lambda: page.get_by_role("button", name="Sign in").click(),
                       lambda: page.wait_for_url("**/verify"), lambda: None, look, lambda: page.fill("#c", "123456"), lambda: page.get_by_role("button", name="Verify").click()):
            self.b.open("/account/login")
        self.assertIn("/complaints", self.b.page.url)
        self.assertEqual(seen[0], ["u", "Type here"])
        self.assertEqual(seen[1], ["p", "Type here"])
        self.assertEqual(seen[3], ["Sign in", "Press here"])
        self.assertEqual(seen[4], ["c", "Type here"])
        said = " | ".join(self.said)
        for words in ("Please sign in to Practice", "email address or username", "Type your password", "Now press “Sign in”", "It wants a code", "Signed in"):
            self.assertIn(words, said)
        for private in (secret, "craige@", "123456"):
            self.assertNotIn(private, said)
        self.assertIsNone(self.outline())

    def test_a_stuck_sign_in_gets_advice_from_the_labels_only(self):
        pages = []

        def advise(site, page):
            pages.append(page)
            return {"say": "Your password has expired. Press Yes to carry on.", "outline": "Yes"}
        with patch.object(br, "STUCK_SECONDS", 2.0), patch.object(self.b, "advise", advise), \
                self.user(lambda: None if pages else False, lambda: self.assertEqual(self.outline(), ["Yes", "Press here"]),
                          lambda: self.b.page.get_by_role("button", name="Yes").click()):
            self.b.open("/signin")
        self.assertIn("Your password has expired. Press Yes to carry on.", self.said)
        self.assertEqual((pages[0]["buttons"], pages[0]["messages"]), (["Yes", "No"], ["Your password has expired."]))
        self.assertNotIn("craige", json.dumps(pages[0]))

    def test_the_labels_never_hold_what_he_typed(self):
        self.b.page.goto(self.url + "account/login")
        self.b.page.fill("#u", "craige@example.co.za")
        self.b.page.fill("#p", "topsecret")
        self.assertEqual(self.b.page.evaluate(br.SIGN_IN_LABELS)["boxes"], ["Email address", "Password"])
        self.assertNotIn("topsecret", json.dumps(self.b.page.evaluate(br.SIGN_IN_LABELS)))

    def test_other_sign_in_addresses(self):
        for url, known in (("https://login.microsoftonline.com/common/oauth2", True), ("https://accounts.google.com/v3", True),
                           ("https://login.microsoftonline.com.evil.com/", False), ("http://accounts.google.com/", False), ("https://google.com/", False)):
            self.assertEqual(br.sign_in_host(url), known, url)
        self.assertFalse(self.site.allows("https://login.microsoftonline.com/"), "he signs in there; Winston never works there")

    def test_the_last_button_is_outlined_for_him(self):
        self.b.open("/results")
        self.work("finish it", ask=Script(click('"Approve all"')))
        self.assertEqual(self.outline(), ["Approve all", "Press here"])
        self.assertNotIn("Press here", self.b.text())

    def test_the_stronger_model_takes_over_once(self):
        models = []
        script = Script("STUCK: I can't find it.", click('link "Complaints"'), "DONE: Found it.", "STUCK: no", "STUCK: still no")

        def ask(payload):
            models.append((payload["model"], payload["max_tokens"]))
            return script(payload)
        out = web.work(self.b, "find them", None, {}, ask=ask, model="usual", stronger="strong", told=["I meant Azores Two"])
        self.assertEqual((out["said"], [m for m, _ in models]), ("Found it.", ["usual", "strong", "strong"]))
        self.assertIn("I meant Azores Two", script.payloads[1]["messages"][0]["content"])
        self.assertIn("I can't find it.", script.payloads[1]["messages"][0]["content"])
        self.assertGreaterEqual(models[0][1], 8000)
        self.assertEqual(out["tokens"]["input"], 300)
        with self.assertRaises(br.StepFailed) as failed:
            web.work(self.b, "find them", None, {}, ask=ask, model="usual", stronger="strong")
        self.assertEqual(str(failed.exception), "still no")

    def test_other_websites_and_stale_references_are_refused(self):
        with self.assertRaises(br.BrowserProblem):
            self.b.open("https://example.com/")
        ask = Script([use("navigate", url="https://example.com"), use("screenshot")],
                     [use("left_click", target={"type": "ref", "ref": "ref_99999"})], "STUCK: no way there")
        with self.assertRaises(br.StepFailed) as stuck:
            self.work("leave", ask=ask)
        self.assertEqual(str(stuck.exception), "no way there")
        first = ask.payloads[1]["messages"][-1]["content"]
        self.assertTrue(first[0]["is_error"] and first[1]["content"] == browserai.HALTED)
        self.assertIn("stale", ask.payloads[2]["messages"][-1]["content"][0]["content"])

    def test_two_alike_is_a_failed_step_not_a_guess(self):
        self.b.open("/twins")
        with self.assertRaises(br.StepFailed) as failed:
            self.b.locate({"role": "button", "name": "Open"}, seconds=0.3)
        self.assertIn("2 things", str(failed.exception))

    def test_stop_ends_the_job_at_once(self):
        class Stop(Exception):
            pass

        def stop():
            raise Stop()
        ask = Script(click('link "Complaints"'))
        with patch.object(self.b, "tick", stop), self.assertRaises(Stop):
            self.work("anything", ask=ask)

    def test_whole_job_twice_in_the_same_window(self):
        """Through the job's own entry point: it lets go of the window, and the next job picks it up again."""
        web.save_route(self.ROUTE | {"site": "shop"})
        profile, results, steps = Path(tempfile.mkdtemp(prefix="winston-browser-job-")), [], []
        cfg = {"browser_sites": {"shop": {"label": "Practice shop", "url": self.url, "hosts": ["127.0.0.1"]}}}
        ctx = SimpleNamespace(w=SimpleNamespace(cfg=cfg), step=steps.append, log=lambda t: None, _checkpoint=lambda: None)
        params = {"site": "practice shop", "task": "Open complaints", "details": [{"name": "building", "value": "Tarragona"}]}

        def quiet(site, **more):
            return br.Browser(site, headless=True, profile=profile, beat=0.05, **more)

        def job():
            with patch.object(web, "Browser", quiet):
                for n in range(2):
                    results.append(web.run(f"job-{n}", params, ctx))
                    results.append(br._address(profile))
            with quiet(br.find_site("practice shop", cfg["browser_sites"])) as b:
                results.append(b.page.url)
                b.browser.new_browser_cdp_session().send("Browser.close")
        thread = threading.Thread(target=job)      # as in the app: jobs run on the worker's own thread
        thread.start()
        thread.join(60)
        self.assertEqual(len(results), 5)
        self.assertEqual(results[1], results[3], "the second job used the window the first one opened")
        self.assertIn("/results", results[4])
        summary = results[0]["summary"]
        self.assertEqual((summary["route"], summary["claude_steps"], results[0]["job_status"]), ("Open complaints", 0, "completed"))
        self.assertIn("3 open complaints", summary["found"])
        self.assertIn("Filling in “Building”", steps)

    def test_without_a_key_it_says_so(self):
        with self.assertRaises(br.StepFailed) as failed:
            self.work("something new")
        self.assertIn("isn't switched on", str(failed.exception))


class RuleTests(unittest.TestCase):
    def test_words(self):
        press = {"role": "button", "field": False}
        for words, level in (("Pay", "never"), ("Authorise payment", "never"), ("Payments", ""), ("Search", ""), ("Next", ""),
                             ("Save", "change"), ("Import readings", "change"), ("Log out", "never"), ("Sent items", "")):
            self.assertEqual(br.risk(press | {"words": words}), level, words)
        self.assertEqual(br.risk({"words": "Import", "link": True}), "")
        self.assertEqual(br.risk({"words": "Delete", "link": True}), "never")

    def test_sites(self):
        site = br.find_site("WeConnectU")
        self.assertTrue(site.allows("https://app.weconnectu.co.za/x"))
        for url in ("https://weconnectu.co.za.evil.com/", "http://app.weconnectu.co.za/", "https://a@app.weconnectu.co.za/", "file:///c:/x"):
            self.assertFalse(site.allows(url), url)
        with self.assertRaises(br.BrowserProblem):
            br.find_site("my bank")

    def test_missing_details_are_asked_for_before_a_window_opens(self):
        web.save_route(BrowserTests.ROUTE | {"site": "wcu"})
        with self.assertRaises(br.BrowserProblem) as needed:
            web.plan("wcu", "open complaints")
        self.assertIn("building", str(needed.exception))
        ctx = SimpleNamespace(w=SimpleNamespace(cfg={}))
        with self.assertRaises(JobError):
            web.run("j", {"site": "wcu", "task": "open complaints"}, ctx)

    def test_an_interrupted_task_is_never_repeated(self):
        ctx = SimpleNamespace(w=SimpleNamespace(cfg={}), job={"status": "running"})
        with patch.object(web, "Browser", side_effect=AssertionError("opened a window")), self.assertRaises(JobError) as told:
            web.run("j", {"site": "wcu", "task": "anything"}, ctx)
        self.assertIn("interrupted", str(told.exception))

    def test_it_always_asks_first(self):
        self.assertEqual(worker.JOB_APPROVALS["browser_task"], "ask")
        self.assertIn("explicit approval", worker._permission_error({"kind": "browser_task", "params": {}}, "pc"))

    def test_recording(self):
        base = {"field": False, "tag": "button", "role": "button", "words": "", "link": False}
        seen = [base | {"event": "click", "name": "Complaints", "words": "Complaints"},
                base | {"event": "change", "field": True, "tag": "input", "role": "textbox", "name": "Building", "value": "TAR"},
                base | {"event": "click", "name": "Save", "words": "Save"},
                base | {"event": "click", "name": "Authorise", "words": "Authorise"},
                base | {"event": "click", "name": "Later", "words": "Later"}]
        steps, warnings = browsertool.steps_from(seen)
        self.assertEqual([s["do"] for s in steps], ["click", "fill", "click", "hand_over"])
        self.assertIs(steps[2]["allow"], False)
        self.assertEqual(len(warnings), 1)

    def test_key_is_encrypted(self):
        key = "sk-ant-" + "x" * 40
        self.assertEqual(browserai.load_key(), "")
        browserai.save_key(key)
        self.assertNotIn(key.encode(), browserai._key_file().read_bytes())
        self.assertEqual(browserai.load_key(), key)
        browserai.forget_key()


if __name__ == "__main__":
    unittest.main()
