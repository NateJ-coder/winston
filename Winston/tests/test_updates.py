"""An update from asking to done, on a pretend PC and a pretend Pi with the real job gate between them. Nothing is really installed or spoken."""
import datetime as dt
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

HOME = tempfile.mkdtemp(prefix="winston-updates-")
os.environ["WINSTON_HOME"] = HOME
os.environ["WINSTON_IGNORE_CALLS"] = "1"
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "pi"), str(Path(__file__).resolve().parent)]
from fake_releases import GitHub, Key, pi_files  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import release, report, screenoverlay, updates  # noqa: E402
sys.modules["release"] = release                       # on the Pi it lies beside winston_update.py
import winston_job_gate  # noqa: E402
import winston_update  # noqa: E402

OLD, NEW = {"version": "a" * 12, "number": 100}, {"version": "b" * 12, "number": 200}


class Config(dict):
    def set(self, key, value):
        self[key] = value


class Reach:
    def __init__(self):
        self.how, self.told, self.still = "spoken", [], 0

    def tell(self, what, text, card=None, **_):
        self.told.append(what)
        if card and self.how != "held":
            card()
        return self.how

    def idle(self):
        return self.still

    def on_a_call(self):
        return False


class Pair(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.enterContext(patch.dict(os.environ, {"WINSTON_HOME": str(base / "data"), "LOCALAPPDATA": str(base / "local"),
                                                  "WINSTON_UPDATE_STATE": str(base / "pi/var/lib/winston-update")}))
        self.enterContext(patch.object(report, "add"))
        self.enterContext(patch.object(screenoverlay, "answered"))
        (base / "data").mkdir()
        self.key, self.hub = Key(), GitHub(self)
        self.where = {"repo": self.hub.repo, "key": self.key.public}
        self.root, self.jobs = base / "pi", base / "pi/var/lib/winston/jobs"
        for name in ("release", "talk", "events"):
            (self.jobs / name).mkdir(parents=True)
        (self.root / "etc/winston").mkdir(parents=True)
        (self.root / "etc/winston/release-key").write_text(self.hub.TOKEN)
        source = base / "release.json"
        source.write_text(json.dumps(self.where))
        self.gate = winston_job_gate.Gate(self.jobs, "pc")
        self.connected, self.asked = True, []
        self.steps, self.pi_works = [], True
        self.pi = winston_update.Update(self.root, lambda where, token: release.Shelf(where, token, api=self.hub.api, timeout=5),
                                        run=self.pi_run, say=lambda t: None, sleep=lambda s: time.sleep(.01), source=source)
        self.pi._write("installed.json", OLD)
        self.reach, self.needs, self.events = Reach(), [], []
        self.app = SimpleNamespace(cfg=Config(mode="pi"), practice_mode=False, reach=self.reach, worker=SimpleNamespace(
            transport=self, event=lambda *a: self.events.append(a[0]), _needs_him=lambda *a: self.needs.append(a), status=lambda: {}))
        self.scripts, self.pc_runs, self.pc_works = [], OLD, True
        self.now = self.start(OLD)
        self.pi_thread = None

    simulated = False

    # the PC's line to the Pi: the real gate
    def request(self, message, timeout=10):
        if not self.connected:
            raise OSError("away")
        self.asked.append(message["op"])
        answer = self.gate.handle({"rid": 1, **message})
        if message["op"] == "release_install" and answer["ok"]:
            self.pi_thread = threading.Thread(target=self.pi.requested, daemon=True)          # as winston-update.path does
            self.pi_thread.start()
        return answer

    def pi_run(self, command, **_):
        script = Path(command[1]).name if command[0] == sys.executable else command[0]
        self.steps.append((script, *command[2:3]))
        if script == "update_winston.py" and "--apply" in command:
            record = self.root / "var/backups/winston/20261229-010101"
            record.mkdir(parents=True, exist_ok=True)
            (record / "record.json").write_text("{}")
            return SimpleNamespace(returncode=0 if self.pi_works else 1)
        return SimpleNamespace(returncode=0)

    def start(self, mine):
        """Winston starts on the PC, as the build in `mine`."""
        self.pc_runs = mine
        one = updates.Updates(self.app, shelf=lambda where, token: release.Shelf(where, token, api=self.hub.api, timeout=5),
                              script=self.script, source=self.where, mine=mine, key=lambda: self.hub.TOKEN)
        one._pause = lambda seconds: time.sleep(.01)
        return one

    def script(self, *words, wait=None):
        self.scripts.append(words[1])
        if words[1] == "switch":
            time.sleep(.02)
            self.now = self.start(NEW if self.pc_works else OLD)
        if words[1] == "back":
            self.now = self.start(OLD)
        return True, ""

    def settle(self):
        for _ in range(300):
            self.now.turn()
            if not self.now.state.get("phase") and not (self.pi_thread and self.pi_thread.is_alive()):
                return
            time.sleep(.01)
        self.fail(f"it never settled: {self.now.state} {self.pi._read(self.pi.place / 'status.json')}")

    def versions(self):
        return self.pc_runs["version"], self.pi.running()["version"]

    def ready(self, **more):
        self.hub.publish(self.key, NEW["version"], NEW["number"], **more)
        said = self.now.check()
        self.assertIn("ready", said)

    # ---- the whole way
    def test_a_good_update_ends_with_both_on_it(self):
        self.ready()
        self.assertEqual(self.scripts, ["stage"], "nothing but unpacking before he says yes")
        self.assertEqual(self.now.card()["yes"], "Install now")
        self.now.install()
        self.assertEqual(self.pi._read(self.pi.place / "status.json")["state"], "awaiting", "the Pi waits for the PC")
        self.settle()
        self.assertEqual(self.versions(), (NEW["version"], NEW["version"]))
        self.assertIn("is on, on this PC and the desk unit", self.now.state["outcome"])
        self.assertIsNone(self.now.card())
        self.assertIn("updated", self.reach.told)
        self.assertEqual(self.now.check(), "This is the newest version.")

    def test_a_pc_that_does_not_start_the_new_one_brings_both_back(self):
        self.ready()
        self.pc_works = False
        self.now.install()
        self.settle()
        self.assertEqual(self.versions(), (OLD["version"], OLD["version"]))
        self.assertIn(("update_winston.py", "--rollback"), self.steps)
        self.assertIn("didn't start on this PC", self.now.state["outcome"])
        self.assertIn("came off again", self.now.check(), "the same one isn't offered every day")

    def test_a_pi_that_fails_its_own_check_leaves_the_pc_alone(self):
        self.ready()
        self.pi_works = False
        self.assertFalse(self.now.install())
        self.assertNotIn("switch", self.scripts)
        self.assertEqual(self.versions(), (OLD["version"], OLD["version"]))
        self.assertIn("didn't start properly on the Pi", self.now.state["outcome"])

    def test_a_pc_that_never_answers_makes_the_pi_go_back_and_the_pc_follows(self):
        self.ready()
        with patch.object(winston_update, "CONFIRM_SECONDS", .3):
            self.now.install()                                       # the new version starts, but can't reach the desk unit
            self.connected = False
            self.now.turn()
            self.pi_thread.join(5)
        self.assertEqual(self.pi.running()["version"], OLD["version"])
        self.connected = True
        self.settle()
        self.assertEqual(self.scripts[-1], "back")
        self.assertEqual(self.versions(), (OLD["version"], OLD["version"]))

    def test_the_pi_checks_for_itself_what_the_pc_asks(self):
        """A PC that asks for something Nate didn't sign, or something older, gets nothing."""
        def ask(version):
            self.request({"op": "release_install", "id": os.urandom(16).hex(), "version": version})
            self.pi_thread.join(10)
            return self.pi._read(self.pi.place / "status.json")
        self.hub.publish(Key(), "c" * 12, 300)
        self.assertIn("isn't signed", ask("c" * 12)["says"])
        self.hub.publish(self.key, "d" * 12, 50)
        self.assertIn("isn't newer", ask("d" * 12)["says"])
        self.hub.publish(self.key, "e" * 12, 300, swap={"pi": pi_files() + b""}, pi=b"other bytes")
        self.assertIn("refused", ask("e" * 12)["says"])
        for names in (("pi/../../etc/x", "pi/update_winston.py"), ("pi/update_winston.py",), ("/etc/passwd",)):
            self.hub.publish(self.key, "f" * 12, 300, pi=pi_files(names))
            self.assertIn("refused", ask("f" * 12)["says"])
        self.assertEqual(self.steps, [], "nothing was run")
        self.assertEqual(self.pi.running(), OLD)
        for odd in ({"version": "../x"}, {"id": "x", "version": "c" * 12}):
            self.assertFalse(self.gate.handle({"op": "release_install", "rid": 1, "id": os.urandom(16).hex(), **odd})["ok"])

    def test_a_broken_or_tampered_download_is_not_offered(self):
        self.hub.publish(self.key, NEW["version"], NEW["number"], swap={"pc": b"THE PC app"})
        self.assertIn("isn't the file Nate signed", self.now.check())
        self.hub.publish(self.key, NEW["version"], NEW["number"], pc=b"app" * 90000)
        self.hub.cut.add(self.hub.asset(NEW["version"], "-pc-"))
        self.assertIn("broke off", self.now.check())
        self.assertIsNone(self.now.card())
        self.assertEqual(self.scripts, [])
        self.hub.publish(self.key, "c" * 12, 99)
        self.assertEqual(self.now.check(), "This is the newest version.")

    def test_the_power_going_on_the_pi_puts_it_right_at_the_next_start(self):
        self.pi._write("undo.json", {"version": NEW["version"], "before": OLD, "record": "", "talk": "", "unit": "", "at": time.time()})
        self.pi._write("status.json", {"state": "installing", "version": NEW["version"], "at": time.time()})
        self.pi.requested()
        self.assertEqual(self.pi._read(self.pi.place / "status.json")["state"], "back")
        self.assertEqual(self.pi.running(), OLD)

    def test_a_surprise_in_the_middle_puts_the_pi_back(self):
        self.ready()
        with patch.object(self.pi, "_step", side_effect=OSError("No space left on device")):
            self.assertFalse(self.now.install())
        self.assertEqual(self.versions(), (OLD["version"], OLD["version"]))
        self.assertIn("Something went wrong (OSError)", self.now.state["outcome"])

    def test_a_surprise_by_hand_is_put_back_too(self):
        self.hub.publish(self.key, NEW["version"], NEW["number"])
        with patch.object(self.pi, "_step", side_effect=OSError("full")):
            self.assertFalse(self.pi.install(NEW["version"]))
        self.assertEqual(self.pi._read(self.pi.place / "status.json")["state"], "back")
        self.assertEqual(self.pi.running(), OLD)

    def test_a_pi_that_nate_already_updated_by_hand_is_not_said_to_have_gone_back(self):
        self.ready()
        self.assertTrue(self.pi.install(NEW["version"]))
        self.pc_works = False
        self.now.install()
        self.settle()
        self.assertEqual(self.versions(), (OLD["version"], NEW["version"]))
        self.assertIn("Nate has to bring them together", self.now.state["outcome"])

    def test_a_yes_during_todays_look_is_not_lost(self):
        self.ready()
        self.now.busy.acquire()
        threading.Timer(.2, self.now.busy.release).start()
        self.assertTrue(self.now.install())
        self.settle()
        self.assertEqual(self.versions(), (NEW["version"], NEW["version"]))

    def test_by_hand_on_the_pi_checks_the_signature_too_and_waits_for_nobody(self):
        self.hub.publish(Key(), NEW["version"], NEW["number"])
        self.assertFalse(self.pi.install(NEW["version"]))
        self.hub.publish(self.key, NEW["version"], NEW["number"])
        self.assertTrue(self.pi.install(NEW["version"]))
        self.assertEqual(self.pi.running()["version"], NEW["version"])
        self.assertTrue(self.pi.undo("Put back by hand."))
        self.assertEqual(self.pi.running(), OLD)

    # ---- asking
    def test_he_is_asked_once_a_day_and_only_when_he_is_there(self):
        self.ready()
        self.reach.how = "held"
        self.now.ask()
        self.assertEqual(self.needs, [])
        self.reach.how = "spoken"
        for _ in range(3):
            self.now.ask()
        self.assertEqual(len(self.needs), 1)
        self.assertEqual(self.asked.count("release_ask"), 1)
        self.assertTrue((self.jobs / "talk/update.json").is_file())

    def spoken(self, answer="yes", late=0, ask=None):
        """The answer to the question the desk was given, as the desk sends it back."""
        key = json.loads((self.jobs / "talk/update.json").read_text())["id"]
        if late:
            self.now.clock = lambda: time.time() + late
        with patch.object(self.now, "install") as install:
            self.now.heard({"ask": ask or key, "answer": answer})
            for _ in range(50):
                if install.called:
                    break
                time.sleep(.01)
            self.now.clock = time.time
            return install.called

    def test_only_a_yes_to_the_question_just_asked_installs(self):
        self.ready()
        self.now.ask()
        for wrong in ({"answer": "unsure"}, {"ask": "0" * 32}, {"late": 90}):
            self.now._set(asked=None)
            self.now.ask()
            self.assertFalse(self.spoken(**wrong), wrong)
        self.now._set(asked=None)
        self.now.ask()
        self.assertTrue(self.spoken())
        self.assertFalse(self.spoken(), "the same yes isn't used twice")
        self.assertEqual(self.scripts, ["stage"])

    def test_tonight_waits_until_he_has_left_the_pc_alone(self):
        self.ready()
        self.now.answer("tonight")
        self.assertIsNone(self.now.card())
        with patch.object(self.now, "install") as install:
            for hour, still, expected in ((15, 9999, 0), (20, 30, 0), (20, 700, 1), (23, 700, 1)):
                at = dt.datetime.now().replace(hour=hour, minute=30).timestamp()
                self.now.clock, self.reach.still = (lambda at=at: at), still
                self.now.state["checked"] = at
                self.now.turn()
                self.assertEqual(install.call_count, expected, (hour, still))

    def test_not_now_means_tomorrow(self):
        self.ready()
        self.now.answer("no")
        self.assertIsNone(self.now.card())
        self.now.clock = lambda: time.time() + 86400
        self.assertIsNotNone(self.now.card())

    def test_a_build_without_nates_key_never_looks(self):
        plain = updates.Updates(self.app, shelf=None, script=None, source={}, mine=OLD, key=lambda: "x")
        self.assertFalse(plain.on)
        plain.turn()
        self.assertIn("aren't set up", plain.check())
        self.assertIsNone(plain.card())

    def test_only_a_key_that_looks_like_one_is_kept_and_only_for_root(self):
        for odd in ("", "hello", "github_pat_short", "x; rm -rf /"):
            with self.assertRaises(release.ReleaseProblem):
                self.pi.keep_key(odd)
            with self.assertRaises(ValueError):
                updates.save_key(odd)
        self.pi.keep_key("github_pat_" + "a" * 40)
        if os.name != "nt":
            self.assertEqual((self.root / "etc/winston/release-key").stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
