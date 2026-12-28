"""Let Claude test tonight (tools/watch.py): the window only looks. Nothing here reaches a real machine."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT / "Winston" / "tools")]
import ask  # noqa: E402
import bench  # noqa: E402
import watch  # noqa: E402

CHANGES = ("update", "rollback", "restart", "send", "stage", "switch", "back", "receive", "wake", "rest", "run", "shell", "exec", "sudo",
           "overnight-run", "settings", "tick", "note", "say", "speak", "delete", "write", "install", "sign", "email")


class OnlyLooks(unittest.TestCase):
    def test_every_allowed_word_is_a_look(self):
        for where, words in watch.WORDS.items():
            for word in words:
                args = ["1"] if word == "test" else []
                kind, _, what = watch.plan({"where": where, "word": word, "args": args})
                self.assertEqual(kind, "look", (where, word))
                self.assertEqual(what[0], f"{where}-{word}")

    def test_nothing_that_changes_anything_can_be_asked_for(self):
        for where in ("pi", "pc", "all", "laptop", "", None):
            for word in CHANGES:
                for args in ([], ["build-three"], ["winston-talk"], ["1"]):
                    self.assertEqual(watch.plan({"where": where, "word": word, "args": args})[0], "refused", (where, word, args))

    def test_words_cannot_carry_a_command(self):
        for args in (["; reboot"], ["$(id)"], ["1", "2", "3"], ["../x"], [1], "1", None, ["a" * 13], ["build-three"]):
            self.assertEqual(watch.plan({"where": "pi", "word": "test", "args": args})[0], "refused", args)
        for bad in (None, [], "pi check", {"where": "pi"}, {"where": "pi", "word": "check", "args": ["now"]}, {"where": "pc", "word": "test", "args": ["1"]}):
            self.assertEqual(watch.plan(bad)[0], "refused", bad)

    def test_tests_that_make_him_speak_need_the_word_aloud_and_others_need_a_person(self):
        for quiet in watch.QUIET_TESTS:
            self.assertEqual(watch.plan({"where": "pi", "word": "test", "args": [quiet]})[0], "look")
        for loud in watch.LOUD_TESTS:
            self.assertEqual(watch.plan({"where": "pi", "word": "test", "args": [loud]})[0], "refused")
            self.assertEqual(watch.plan({"where": "pi", "word": "test", "args": [loud, "aloud"]})[0], "look")
        for needs_him in ("2", "7", "8", "9", "v", "a", "x"):
            self.assertEqual(watch.plan({"where": "pi", "word": "test", "args": [needs_him]})[0], "refused")

    def test_the_commands_a_look_runs_are_fixed_and_change_nothing(self):
        ran = []

        def run(command, **more):
            ran.append((command, more.get("input")))
            return type("Done", (), {"returncode": 0, "stdout": "  Email reading: ready\n  Looking at your screen: NOT READY: it is switched off (Settings)\nTrue\nFalse\n", "stderr": ""})()
        with patch("update_pi.find_pi", return_value="10.0.0.2"), patch("send_to_pc.find_pc", return_value="10.0.0.3"):
            for where, words in watch.WORDS.items():
                for word in words:
                    if where != "all":
                        watch.look((f"{where}-{word}", "1"), {"WINSTON_SSH": "ssh"}, run=run, greet=lambda *a: (True, "it answers"))
        said = " ".join(" ".join(map(str, command)) + " " + str(fed or "") for command, fed in ran)
        for word in ("--switch", "--stage", "--back", "--rollback", "update_pi", "setup_talk", "systemctl restart", "sudo", "shutdown", "reboot", "del ", "rm ",
                     "Remove-Item", "Set-", "Stop-", "Start-Process", "scp", "mkdir", " > "):
            self.assertNotIn(word, said, word)
        self.assertTrue(all(fed in (None, "1\nq\n", "x\nq\n") for _, fed in ran))


class Redaction(unittest.TestCase):
    def test_addresses_numbers_keys_and_quoted_words_are_taken_out(self):
        text = watch.redact("from craig@example.co.za to +27 82 555 0199 with sk-ant-abcdefghijklmnopqrstuvwxyz0123 saying “the levy is late”\n 12.3 s  What is it?\n           -> The repo rate is seven percent today.")
        for secret in ("craig@", "555 0199", "abcdefghijklmnop", "levy is late", "seven percent"):
            self.assertNotIn(secret, text)

    def test_times_dates_versions_and_results_stay(self):
        text = "2026-12-28T23:59:01+0200 winston-talk: warning\nRESULT|heat|desk unit|PASS|57.6 C\nversion fb3a6d3ebabe at 192.168.3.42, 5673 MB free"
        self.assertEqual(watch.redact(text), text)


class Window(unittest.TestCase):
    def test_a_look_is_answered_and_a_change_is_refused_without_running_anything(self):
        with tempfile.TemporaryDirectory() as folder:
            folder, ran, turns, waits = Path(folder), [], iter(range(1000)), iter(range(1000))
            (folder / "old.ask.json").write_text(json.dumps({"where": "pi", "word": "exercise", "args": []}))
            files = (("aa.ask.json", json.dumps({"where": "pi", "word": "check", "args": []})),
                     ("bb.ask.json", json.dumps({"where": "pi", "word": "update", "args": ["build-three"]})), ("cc.ask.json", "not json"))
            wait = lambda s: [(folder / name).write_text(text) for name, text in files] if next(waits) == 0 else None
            watch.serve({}, 10, folder, show=lambda *a: None, do=lambda what, env: (ran.append(what) or (0, "all four active, craig@example.com")),
                        clock=lambda: 0 if next(turns) < 12 else 99, wait=wait)
            self.assertEqual(ran, [("pi-check",)])                                 # the stale request from before the window opened was not run
            good, bad, broken = (json.loads((folder / f"{mark}.answer.json").read_text()) for mark in ("aa", "bb", "cc"))
            self.assertTrue(good["ok"])
            self.assertNotIn("craig@", good["text"])
            self.assertEqual((bad["decided"], broken["decided"]), ("refused", "refused"))
            self.assertFalse((folder / "open.json").exists())                      # closing ends it
            self.assertIn("refused", (folder / "log.txt").read_text())

    def test_asking_a_closed_window_gets_no_and_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as folder:
            answer = ask.ask("pi", "check", folder=folder)
            self.assertEqual(answer["decided"], "closed")
            self.assertEqual(list(Path(folder).iterdir()), [])
            (Path(folder) / "open.json").write_text(json.dumps({"until": 5}))
            self.assertEqual(ask.ask("pi", "check", folder=folder, clock=lambda: 10)["decided"], "closed")

    def test_the_hourly_round_only_starts_when_asked_and_writes_one_plain_page(self):
        with tempfile.TemporaryDirectory() as folder:
            folder, rounds, turns, waits = Path(folder), [], iter(range(1000)), iter(range(1000))
            wait = lambda s: (folder / "aa.ask.json").write_text(json.dumps({"where": "all", "word": "overnight", "args": []})) if next(waits) == 0 else None
            watch.serve({}, 10, folder, show=lambda *a: None, do=lambda what, env: (0, ""), clock=lambda: 0 if next(turns) < 30 else 99, wait=wait,
                        rounds=lambda env, show, do: rounds.append(1) or folder / "page.txt")
            self.assertEqual(len(rounds), 1)                                       # asked once, so one round within the hour; none before it was asked
        with tempfile.TemporaryDirectory() as folder:
            asked = []

            def do(what, env):
                asked.append(what[0])
                return (1, "I can't reach the Pi.") if what[0] == "pi-check" else (0, "RESULT|Piper|voice|PASS|made, not played\nRESULT|heat|desk unit|NOT READY|66 C\nplain line for craig@example.com")
            page = watch.one_round({}, show=lambda *a: None, do=do, folder=folder, clock=lambda: 0)
            self.assertEqual(asked, [f"{where}-{word}" for where, word in watch.ROUND])
            self.assertFalse(set(asked) & {"pi-test"})
            text = page.read_text(encoding="utf-8")
            self.assertLess(text.index("NOT READY heat"), text.index("PASS      Piper"))
            self.assertIn("FAIL      check on pi did not finish", text)
            self.assertNotIn("craig@", text)


class Hello(unittest.TestCase):
    def test_a_mail_server_is_only_greeted_never_signed_in_to(self):
        sent = []

        class Line:
            def recv(self, n):
                return b"* OK [CAPABILITY IMAP4rev1] ready\r\n"

            def sendall(self, data):
                sent.append(data)

            send = sendall

            def close(self):
                pass

        class Plain:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        fine, why = watch.hello("mail.example", 993, b"* OK", connect=lambda *a, **k: Plain(), wrap=lambda plain, server_hostname: Line())
        self.assertTrue(fine)
        self.assertEqual(sent, [])
        self.assertFalse(watch.hello("mail.example", 993, b"* OK", connect=lambda *a, **k: (_ for _ in ()).throw(OSError("down")))[0])


class Exercise(unittest.TestCase):
    def test_the_silent_exercise_never_asks_him_a_question_or_plays_a_sound(self):
        source = (ROOT / "pi" / "bench.py").read_text(encoding="utf-8")
        body = source[source.index("def exercise():"):source.index("# ------------------------------------------------------------------ 7")]
        for word in ("mind()", "voice()", "ears()", ".say(", ".news(", "tell.json", "ask.json", "aplay", "pw-play", "write(", "voices_ask", "background()"):
            self.assertNotIn(word, body, word)
        self.assertEqual(body.count('"op"'), 1)                                    # the one thing asked of the running service
        self.assertIn('{"op": "rehearse"', body)

    def test_the_rehearsal_reports_each_practice_request_and_says_when_the_desk_unit_is_too_old(self):
        said = []
        tools = {words: wanted[0] for words, wanted, _ in bench.PRACTICE}
        with patch.object(bench, "say", lambda *what: said.append(" ".join(map(str, what)))):
            bench.rehearsal(lambda asked: {"ok": True, "tool": "write_email" if "screen" in asked["text"] else tools[asked["text"]]})
            rows = watch.results("\n".join(said))
            self.assertEqual([row[2] for row in rows if row[0] == "looking at his screen"], ["FAIL", "FAIL"])
            self.assertTrue(all(row[2] == "PASS" for row in rows if row[0] != "looking at his screen"))
            self.assertEqual({row[1] for row in rows}, {"voice", "typed and WhatsApp"})
            said.clear()
            bench.rehearsal(lambda asked: {"ok": False, "error": "ValueError"})
            self.assertEqual([row[2] for row in watch.results("\n".join(said))], ["SKIPPED"])

    def test_rehearsing_decides_and_does_nothing(self):
        import winston_whatsapp
        planned = []

        class Dialogue:
            def plan(self, role, history, message, spoken=False, walk=None):
                planned.append((role, history, message, spoken))
                return "look_at_screen", {"request": "secret words"}

        class Store:
            def connect(self):
                raise AssertionError("a rehearsal must not touch what he keeps")
        gateway = type("Gateway", (), {"dialogue": Dialogue(), "store": Store()})()
        answer = winston_whatsapp.desk_request(gateway, {"op": "rehearse", "text": "Look at my screen.", "spoken": True})
        self.assertEqual(answer, {"ok": True, "tool": "look_at_screen"})           # the name only, never his words or the answer
        self.assertEqual(planned, [("operator", [], "Look at my screen.", True)])
        self.assertFalse(winston_whatsapp.desk_request(gateway, {"op": "rehearse", "text": "x" * 301})["ok"])
        for _ in range(20):
            last = winston_whatsapp.desk_request(gateway, {"op": "rehearse", "text": "Look at my screen."})
        self.assertEqual(last, {"ok": False, "error": "busy"})

    def test_piper_speaks_into_memory_only(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "voice.onnx.json").write_text(json.dumps({"audio": {"sample_rate": 22050}}))
            ran = []

            def run(command, **more):
                ran.append((command, more))
                return type("Done", (), {"returncode": 0, "stdout": b"\0\0" * 100, "stderr": b""})()
            sound, rate = bench.piper_sound("Hello.", folder, run)
            self.assertEqual((len(sound), rate), (200, 22050))
            self.assertIn("--output-raw", ran[0][0])
            self.assertNotIn("--output_file", " ".join(ran[0][0]))

    def test_results_are_gathered_from_the_lines(self):
        said = []
        with patch.object(bench, "say", lambda *what: said.append(" ".join(map(str, what)))):
            bench.result("Piper", "voice", "PASS", "made, not played")
        self.assertEqual(watch.results("\n".join(said) + "\nnoise"), [("Piper", "voice", "PASS", "made, not played")])


if __name__ == "__main__":
    unittest.main()
