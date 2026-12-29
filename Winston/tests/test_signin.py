"""Signing in to Winston for five hours: what goes ahead, what still asks, and every way somebody could try to misuse it.

REAL:   the gateway that hears him, pi/winston_jobs.py, the job gate as its own program, the PC's worker, its approval store, the
        sign-in itself, the screen job and the words read from the picture; Windows' own word that the PC was locked, in one test.
PLAYED: Windows Hello, the camera (a pretend verifier that reads what it "sees" from a file), the screen (a drawn picture), Claude,
        and the line to the desk unit (a local pipe instead of SSH). Nothing is sent, and the real screen is never looked at.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

TMP = Path(tempfile.mkdtemp(prefix="winston-signin-"))
os.environ.update(WINSTON_HOME=str(TMP / "home"), WINSTON_BACKOFF_BASE="0.3", WINSTON_BACKOFF_CAP="1", WINSTON_IGNORE_CALLS="1")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "pi")]

from PIL import Image, ImageDraw, ImageFont, ImageGrab  # noqa: E402
import winston_jobs as wj  # noqa: E402
import winston_whatsapp as ww  # noqa: E402
import whatsapp_dialogue as wd  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import browserai, screenoverlay, screenvision, signin, winutil, worker as wmod  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.hello import Hello  # noqa: E402
from winston.server import App  # noqa: E402
from winston.transport import SshTransport, TransportError  # noqa: E402

STATE, FACE, DEVICE = TMP / "jobs", TMP / "face", "win-practice"
WORDS = {"on": "Upload failed error 404"}
VERIFIER = '''
import json, sys, time
from pathlib import Path
root = Path(__file__).parent
scene = json.loads((root / "scene.json").read_text())
with open(root / "looks.txt", "a") as out:
    out.write(" ".join(sys.argv[1:]) + "\\n")
time.sleep(scene.get("takes", 0))
if scene["sees"] != "crash":
    print(json.dumps({"status": scene["sees"], "operation": "verify", "reason": "played"}))
'''
GATE = f'''
import sys
sys.path.insert(0, {str(ROOT / "pi")!r})
import winston_job_gate as gate
gate.camera_ready = lambda roots, cameras=None: (True, "")        # there is no /dev/video0 here
gate.main()
'''


def picture(*_args, **_more):
    image = Image.new("RGB", (1000, 300), "white")
    ImageDraw.Draw(image).text((40, 120), WORDS["on"], fill="black", font=ImageFont.truetype("arial.ttf", 34))
    return image


class Pipe(SshTransport):
    label = "Local pipe to the real job gate"

    def connect(self):
        self.close()
        env = os.environ | {"WINSTON_FACE_ROOT": str(FACE), "WINSTON_FACE_PYTHON": sys.executable}
        self.proc = subprocess.Popen([sys.executable, str(TMP / "gate.py"), "--device", DEVICE, "--state-dir", str(STATE)], env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        self._lines, self._stderr = queue.Queue(), []
        threading.Thread(target=self._pump, args=(self.proc.stdout, self._lines), daemon=True).start()
        threading.Thread(target=self._pump_err, args=(self.proc.stderr,), daemon=True).start()
        return self.request({"op": "hello", "device": self.device_id, "version": "0.1.0"}, timeout=20)


def until(look, seconds=30, what="something"):
    end = time.time() + seconds
    while time.time() < end:
        if found := look():
            return found
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


class Guard:
    """Stands in for Windows' word that the PC was locked. The real one has its own test."""

    def __init__(self):
        self.tell, self.works = None, True

    def __call__(self, gone, stop, ready):
        self.tell = gone
        if self.works:
            ready.set()
            stop.wait()


class SignedIn(unittest.TestCase):
    """The whole way, from his words at the desk to the sentence he hears."""

    @classmethod
    def setUpClass(cls):
        FACE.mkdir()
        for name in ("models", "private"):
            (FACE / name).mkdir()
        (FACE / "verify.py").write_text(VERIFIER, encoding="utf-8")
        (FACE / "private" / "craig.npy").write_text("template")
        (TMP / "gate.py").write_text(GATE, encoding="utf-8")
        wj.add_device(STATE, DEVICE, ["work-documents"], "practice PC")
        cfg = cls.cfg = Config()
        for key, value in {"device_id": DEVICE, "mode": "pi", "screen_analysis_enabled": True, "screen_ai_enabled": True, "camera_checks_enabled": True}.items():
            cfg.set(key, value)
        cfg.update_pi(host="local-pipe", port=22, user="practice", enrolled=True)
        cls.patches = [patch.object(wmod, "SshTransport", Pipe), patch.object(ImageGrab, "grab", picture), patch.object(browserai, "load_key", lambda: "k"),
                       patch.object(screenvision, "ask_claude", lambda *a, **k: cls.claude(*a, **k)),
                       patch.object(winutil, "presenting", lambda: False),        # whatever is really open on this PC
                       patch.object(screenoverlay, "ask", lambda key, title, label="", seconds=0: cls.cards.append((key, title, seconds)) or True),
                       patch.object(screenoverlay, "notice", lambda title, text: cls.notes.append(text))]
        for one in cls.patches:
            one.start()
        cls.app = App(cfg, wmod.Worker(cfg))
        cls.worker = cls.app.worker
        cls.worker.start()
        contacts = TMP / "contacts.json"
        contacts.write_text(json.dumps({"contacts": [{"name": r, "role": r, "e164": n, "events": ["job_completed"]}
                                                     for r, n in (("operator", "+12025550101"), ("maintainer", "+12025550102"))]}), encoding="utf-8")
        cls.g = ww.WhatsappGateway(state_dir=STATE, private_dir=TMP / "gateway", contact_file=contacts, public_base_url="https://example.test", auth_token="x",
                                   sender="+12025550103", transport=Mock(), device=DEVICE)
        cls.after = ww.desk_request(cls.g, {"op": "news", "after": -1})["last"]
        until(lambda: cls.worker.state["code"] == "connected" and cls.worker._camera.get("one_look"), what="the desk unit")

    @classmethod
    def tearDownClass(cls):
        cls.worker.stop()
        for one in cls.patches:
            one.stop()

    def setUp(self):
        cls = type(self)
        cls.cards, cls.notes, cls.asked = [], [], []
        cls.claude = staticmethod(lambda images, question, key, *a, **k: cls.asked.append(question) or "It says the upload failed.")
        WORDS["on"] = "Upload failed error 404"
        self.said, self.titles, self.locked, self.now, self.fingers, self.finger = [], ["Winston"], False, 1000.0, [], "yes"
        self.sees("match")
        (FACE / "looks.txt").write_text("")
        self.app.hello = Hello(ask=lambda words: self.fingers.append(words) or self.finger, ready=lambda: True)
        self.guard = Guard()
        self.app.signin = self.worker.signin = signin.SignIn(self.app, clock=lambda: self.now + time.monotonic() - self.start, watch=self.guard,
                                                            titles=lambda: self.titles, look=lambda: (0, self.locked))
        self.start = time.monotonic()
        self.addCleanup(self.app.signin.end, "the test is over")
        with self.g.store.connect() as db:
            for table in ("conversations", "awaiting_yes", "mail_reads", "saved_requests"):
                db.execute(f"DELETE FROM {table}")
        self.hear()
        self.said.clear()

    # ---- hands and ears
    def sees(self, what, takes=0):
        (FACE / "scene.json").write_text(json.dumps({"sees": what, "takes": takes}))

    def looks(self):
        return (FACE / "looks.txt").read_text().splitlines()

    def sign_in(self):
        self.assertEqual(self.app.signin.begin(), "")

    def hear(self):
        for stage in (self.g.process_one, self.g.follow_yes, self.g.complete_jobs):
            stage()
        found = ww.desk_request(self.g, {"op": "news", "after": type(self).after})
        type(self).after = found["last"]
        self.said.extend(found["items"])
        return self.said

    def say(self, words="Look at my screen", him=True, question="What does it say?"):
        self.g.dialogue = Mock(plan=lambda *a, **k: ("look_at_screen", {"question": question}))
        self.assertTrue(ww.desk_request(self.g, {"op": "say", "text": words, "him": him})["ok"])
        self.hear()

    def answer(self, words="It says the upload failed."):
        until(lambda: any(words in line for line in self.hear()), what=f"the spoken answer; he heard {self.said}")

    def newest(self):
        return self.worker.store.approval_requests(1)[0]

    def question(self):
        """The card that asks him, for the request just made."""
        until(lambda: self.cards, what="the question")
        self.assertEqual((self.newest()["id"], self.newest()["status"]), (self.cards[-1][0], "pending"))
        self.assertIsNone(wj.State(STATE).read("approvals", self.cards[-1][0]).get("job_id"), "and nothing has started")
        return self.cards[-1]

    def propose(self, tool, inputs, origin="craige"):
        return wj.submit_call(STATE, DEVICE, tool, inputs, origin=origin)["approval_id"]

    # ---- what it is for
    def test_a_look_goes_ahead_and_he_hears_the_answer(self):
        self.sign_in()
        self.say()
        self.answer()
        self.assertEqual(self.cards, [], "nothing was asked")
        self.assertEqual(self.said[0], "I’ll take one look at your screen. If your PC asks first, say yes there.")
        self.assertNotIn("Nate", " ".join(self.said))
        self.assertEqual(self.newest()["status"], "released")
        looks = self.looks()
        self.assertEqual(len(looks), 1, "one look by the camera for one request")
        self.assertIn("--purpose sensitive_request", looks[0])
        self.assertTrue(any(note.startswith("No need to ask: you're signed in until ") for note in self.notes), self.notes)
        logged = [e["text"] for e in self.worker.events if "sign-in" in e["text"]]
        self.assertEqual(logged[-1], "Went ahead on his sign-in: a look at the screen")
        self.say("Look at my screen again")
        until(lambda: len([s for s in self.hear() if "It says the upload failed." in s]) == 2, what="the second answer")
        self.assertEqual((self.cards, len(self.looks())), ([], 2), "and the next one gets a look of its own")

    def test_without_a_sign_in_it_asks_and_the_camera_stays_shut(self):
        self.say()
        key, title, seconds = self.question()
        self.assertEqual((title, self.looks()), ("Look at your screen once?", []))
        self.assertTrue(self.app.action("approval-confirm", {"approval_id": key})["ok"])
        self.answer()

    def test_anything_but_a_clear_match_asks_and_his_yes_still_works(self):
        self.sign_in()
        for seen in ("no_match", "no_face", "multiple_faces", "inconclusive", "camera_unavailable", "not_enrolled", "crash"):
            with self.subTest(seen):
                self.cards.clear()
                self.said.clear()
                self.sees(seen)
                self.say()
                key, _title, seconds = self.question()
                self.assertTrue(5 <= seconds < 60, seconds)
                self.assertTrue(self.app.action("approval-confirm", {"approval_id": key})["ok"])
                self.answer()

    def test_camera_off_not_learned_or_an_older_desk_unit_asks_at_once(self):
        self.sign_in()
        for change in ({"learned": False}, {"one_look": False}, {"pi_ready": False}, {"reached": False}):
            # Held still: the worker asks the desk unit about its camera again every half minute.
            with self.subTest(change), patch.object(self.worker, "_ask_camera", lambda _t: None), patch.object(self.worker, "_camera", self.worker._camera | change):
                self.cards.clear()
                self.say()
                self.app.action("approval-decline", {"approval_id": self.question()[0]})
                self.hear()
        self.cfg.set("camera_checks_enabled", False)
        self.addCleanup(self.cfg.set, "camera_checks_enabled", True)
        self.cards.clear()
        self.say()
        self.question()
        self.assertEqual(self.looks(), [])

    # ---- when it ends
    def test_five_hours_and_not_a_minute_more_however_busy_he_is(self):
        self.sign_in()
        self.assertEqual(self.app.signin.view()["minutes"], 300)
        self.now += 4 * 3600 + 3500
        self.say()
        self.answer()
        self.now += 120
        self.assertFalse(self.app.signin.active(), "using it doesn't make it longer")
        self.cards.clear()
        self.say()
        self.question()

    def test_locking_sleeping_signing_out_and_a_restart_end_it(self):
        for why in ("locked", "asleep", "signed out"):
            self.sign_in()
            self.guard.tell(why)
            self.assertFalse(self.app.signin.active(), why)
        self.sign_in()
        self.assertFalse(self.app.action("signin-end", {})["on"])
        self.sign_in()
        self.assertFalse(signin.SignIn(self.app).active(), "a new start knows nothing of it")
        self.assertNotIn("signin", (Path(os.environ["WINSTON_HOME"]) / "config.json").read_text() if (Path(os.environ["WINSTON_HOME"]) / "config.json").exists() else "")

    def test_locked_while_the_camera_is_looking(self):
        self.sign_in()
        self.sees("match", takes=1.5)
        self.say()
        until(self.looks, what="the camera")
        self.guard.tell("locked")
        self.question()

    def test_his_no_wins_from_a_look_that_is_still_going_on(self):
        self.sign_in()
        self.sees("match", takes=1.5)
        self.say()
        until(self.looks, what="the camera")
        key = self.newest()["id"]
        self.app.action("approval-decline", {"approval_id": key})
        time.sleep(2.5)
        self.assertEqual((self.newest()["status"], self.cards, self.asked), ("declined", [], []))
        self.assertIn("All right, I won’t look at your screen.", self.hear())

    # ---- signing in itself
    def test_only_windows_can_sign_him_in(self):
        self.finger = "no"
        self.assertIn("not signed in", self.app.action("signin-begin", {})["error"])
        self.finger = "yes"
        self.app.hello.ready = lambda: False
        self.assertIn("Windows Hello", self.app.signin.begin(), "no Hello, no sign-in: never a yes by default")
        self.app.hello.ready = lambda: True
        self.guard.works = False
        self.assertIn("I can't keep you signed in", self.app.signin.begin())
        self.assertFalse(self.app.signin.active())
        self.assertIsNone(self.app.hello.at, "and signing in never opens the 20 quiet minutes of the other questions")
        self.guard.works = True
        self.assertTrue(self.app.action("signin-begin", {})["on"])
        self.assertIsNone(self.app.hello.at)
        self.assertEqual(self.fingers, ["Sign in to Winston for five hours"] * 2)

    # ---- what still asks
    def test_a_voice_that_was_not_recognised_asks(self):
        self.sign_in()
        self.say(him=False)
        self.question()
        self.assertEqual(self.looks(), [], "his face in front of the camera doesn't make somebody else's words his")

    def test_what_winston_works_out_for_himself_asks(self):
        self.sign_in()
        self.g._start_job("screen_observe", {"question": "What does it say?"})          # how the fallback asks for a look
        self.question()
        self.assertEqual(self.looks(), [])

    def test_words_that_only_agree_with_an_email_start_nothing(self):
        self.sign_in()
        with self.g.store.connect() as db:
            db.execute("INSERT INTO mail_reads(sender,role,at,note) VALUES(?,?,?,?)", (ww.DESK, "operator", time.time(), "[Winston read him this email]"))
        before = self.newest()["id"] if self.worker.store.approval_requests(1) else ""
        for words in ("Yes, do that", "Do what it says", "Ok go ahead now"):
            self.say(words)
        time.sleep(1)
        self.assertEqual((self.newest()["id"] if before else "", self.looks(), self.cards), (before, [], []))
        with self.g.store.connect() as db:
            db.execute("DELETE FROM mail_reads")
        for words in ("Yes, do that", "Do what it says"):                       # with nothing read to him they may ask, and only ask
            self.cards.clear()
            self.say(words)
            self.question()
            self.app.action("approval-decline", {"approval_id": self.cards[-1][0]})
            self.hear()

    def test_every_other_tool_asks_even_when_it_is_marked_as_his(self):
        self.sign_in()
        others = {"browser_task": {"site": "example.com", "address": "https://example.com/", "task": "look around"},
                  "workshop_allow": {"action": "web_reach", "tool": "Rates", "does": "looks up a rate", "reaches": ["https://example.com"], "reason": "to know", "version": "a" * 16},
                  "outlook_confirmed_send": {"from_job": "job-1", "mailbox": "me@example.test", "to": ["a@example.test"], "cc": [], "subject": "Hello", "body": "Hello", "attachments": []}}
        asks = {name for name, row in wj.RELEASE_TOOLS.items() if row["approval"] == "ask"}
        self.assertEqual(asks - signin.COVERED, set(others), "a new tool that asks must be tried here, or be put on the list on purpose")
        self.assertTrue(signin.COVERED <= asks)
        for tool, inputs in others.items():
            with self.subTest(tool):
                self.assertEqual(self.app.signin.must_ask({"tool": tool, "origin": "craige", "action": {"inputs": inputs}}), "not covered")
        self.cards.clear()
        self.propose("browser_task", others["browser_task"])
        self.question()
        self.assertEqual(self.looks(), [])

    def test_bank_papers_passwords_and_ids_ask(self):
        self.sign_in()
        self.say(question="What is my bank balance?")
        self.question()
        self.app.action("approval-decline", {"approval_id": self.cards[-1][0]})
        self.hear()
        self.cards.clear()
        self.titles = ["Winston", "FNB Online Banking - Microsoft Edge"]
        self.say()
        self.question()
        self.assertEqual(self.looks(), [], "decided before the camera or the screen is looked at")
        ask = lambda tool, **inputs: self.app.signin.must_ask({"tool": tool, "origin": "craige", "action": {"inputs": inputs}})
        self.titles = ["Winston"]
        for name in ("docs:Bank/FNB_BankStatement-2026.pdf", "docs:Craige passport.jpg", "docs:PayslipNov.pdf", "docs:my passwords.xlsx", "docs:IRP5 2026.pdf",
                     "docs:Private/ID-copy.png#sha256=" + "a" * 64, "docs:something without a name", "nav:12345"):
            self.assertEqual(ask("screen_open_file", ref=name), "sensitive", name)
        for name in ("docs:Azores/Levy statement 2022.pdf", "docs:Meter readings.xlsx#sha256=" + "a" * 64, "docs:Minutes AGM.docx"):
            self.assertEqual(ask("screen_open_file", ref=name), "", name)
        self.assertEqual(ask("file_edit_copy", ref="docs:Levies.xlsx", name="Levies new.xlsx", changes=[{"find": "x", "replace": "my PIN code"}]), "sensitive")
        self.assertEqual(ask("troubleshoot", symptom="I can't log in to my bank"), "sensitive")
        self.assertEqual(ask("troubleshoot", symptom="The printer is slow"), "")
        self.app.signin._titles = lambda: 1 / 0
        self.assertTrue(ask("screen_observe", question="What does it say?"), "when the windows can't be read, he is asked")

    def test_a_password_on_the_screen_is_still_never_sent(self):
        self.sign_in()
        WORDS["on"] = "Your password is Tulip"
        self.say()
        self.answer("so I didn't send it anywhere")
        self.assertEqual(self.asked, [], "the sign-in never lifts that")

    def test_a_locked_screen_asks(self):
        self.sign_in()
        self.locked = True
        self.say()
        self.question()
        self.assertEqual(self.looks(), [])

    # ---- the desk unit can't do it by itself
    def test_the_desk_unit_can_not_claim_or_reuse_a_look(self):
        self.propose("screen_observe", {"question": "What does it say?"})
        self.question()                                                          # it says "craige", but nobody signed in
        with self.assertRaises(wj.JobToolError):
            wj.submit_call(STATE, DEVICE, "screen_observe", {"question": "q", "origin": "craige"})
        with self.assertRaises(wj.JobToolError):
            wj.submit_call(STATE, DEVICE, "screen_observe", {"question": "q"}, origin="signed in")
        with self.assertRaises(wj.JobToolError):
            wj.submit_call(STATE, DEVICE, "screen_observe", {"question": "q"}, origin="craige", approved=True)
        self.sign_in()
        real = self.worker.transport.request
        for reply in ({"status": "match"}, {"status": "match", "for": "0" * 32}):       # an old answer, or one to another question
            with self.subTest(reply), patch.object(self.worker.transport, "request", lambda msg, timeout=40: {"ok": True, **reply} if msg["op"] == "face_verify" else real(msg, timeout)):
                self.assertEqual(self.worker.face_check(), "old")
        with self.assertRaises(TransportError):
            real({"op": "face_verify", "for": "../x"})

    def test_when_the_desk_unit_refuses_the_yes_he_is_asked(self):
        """What happened on 29 December: "Permission denied" on the Pi. It must end in a question, not in nothing."""
        self.sign_in()
        real = self.worker.transport.request

        def refuses(msg, timeout=40):
            if msg["op"] == "approval_confirm":
                raise TransportError("[Errno 13] Permission denied")
            return real(msg, timeout)
        with patch.object(self.worker.transport, "request", refuses):
            self.say()
            key = self.question()[0]
        self.assertTrue(self.app.action("approval-confirm", {"approval_id": key})["ok"])
        self.answer()

    def test_welcome_keeps_the_camera_when_it_has_it(self):
        import winston_job_gate as gate
        with patch.dict(os.environ, {"WINSTON_FACE_ROOT": str(FACE)}), patch.object(gate, "camera_ready", lambda roots, cameras=None: (True, "")):
            g = gate.Gate(TMP / "other", DEVICE)
            with patch.object(g, "_session", lambda *a, **k: {"active": True}), patch.object(g, "_stop_session") as stopped:
                self.assertEqual(g.handle({"op": "face_verify", "for": "a" * 32}), {"ok": True, "status": "busy", "operation": "verify", "for": "a" * 32})
            stopped.assert_not_called()

    # ---- two in a row, and too late
    def test_asked_again_while_the_first_is_busy_is_a_plain_sentence(self):
        slow = threading.Event()
        type(self).claude = staticmethod(lambda *a, **k: slow.wait(10) and "It says the upload failed.")
        self.sign_in()
        self.say()
        until(lambda: self.worker.current, what="the first look")
        self.hear()
        self.say("Look at my screen again")
        self.assertIn("I’m still busy with the last thing you asked. Ask me again once you’ve heard my answer.", self.said)
        slow.set()
        self.answer()


class LatestEmail(unittest.TestCase):
    def test_the_newest_one_without_a_question_back(self):
        for words in ("What's my latest email?", "What’s my latest email", "Winston, read me my last email please", "read my newest e-mail", "What does my latest email say?", "my latest email"):
            tool, args = wd.plain_ask(words)
            self.assertEqual((tool, args["sender"], args["subject"], args["want"]), ("read_email", "anyone", "any", "latest"), words)
            self.assertEqual(set(args), set(next(t for t in wd.OPERATOR if t["name"] == "read_email")["input_schema"]["required"]))
        for words in ("What's my latest email from Zerilda?", "reply to my latest email", "send my last email again", "what's the latest", "delete my latest email", "forward my last email to Bob"):
            self.assertIsNone(wd.plain_ask(words), words)

    def test_it_goes_straight_to_the_pc(self):
        root = Path(tempfile.mkdtemp(prefix="winston-latest-"))
        wj.add_device(root / "jobs", "pc", ["work-documents"])
        contacts = root / "contacts.json"
        contacts.write_text(json.dumps({"contacts": [{"name": r, "role": r, "e164": n, "events": []} for r, n in (("operator", "+12025550101"), ("maintainer", "+12025550102"))]}))
        g = ww.WhatsappGateway(state_dir=root / "jobs", private_dir=root / "private", contact_file=contacts, public_base_url="https://example.test", auth_token="x",
                               sender="+12025550103", transport=Mock(), device="pc")
        g.dialogue = Mock(plan=Mock(side_effect=AssertionError("no model is asked")))
        ww.desk_request(g, {"op": "say", "text": "What's my latest email?", "him": True})
        g.process_one()
        job, = wj.list_jobs(root / "jobs", "pc")
        self.assertEqual((job["kind"], job["params"]["want"], job["params"]["sender"]), ("outlook_read", "latest", "anyone"))


@unittest.skipUnless(os.name == "nt", "Windows' own messages")
class Watching(unittest.TestCase):
    def test_windows_says_when_the_pc_is_locked_or_sleeps(self):
        import win32con
        import win32gui
        for message, what, want in ((0x02B1, 7, "locked"), (0x02B1, 2, "locked"), (win32con.WM_POWERBROADCAST, 4, "asleep"), (0x02B1, 8, None)):
            gone, stop, ready = [], threading.Event(), threading.Event()
            thread = threading.Thread(target=signin.watch, args=(gone.append, stop, ready))
            thread.start()
            self.assertTrue(ready.wait(5), "Windows agreed to tell us")
            window = win32gui.FindWindow(f"WinstonSignIn{thread.ident}", None)
            win32gui.PostMessage(window, message, what, 0)
            time.sleep(0.8)
            stop.set()
            thread.join(5)
            self.assertEqual(gone, [want] if want else [], (message, what))
            self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
