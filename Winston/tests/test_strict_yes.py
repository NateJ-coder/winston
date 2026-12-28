"""A yes to Winston's own tools, a walk-through or a new website is the finger itself, each time."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2] / "core")]
from winston import asks, browser, itshim  # noqa: E402
from winston.jobs import web  # noqa: E402


class Yes(unittest.TestCase):
    def ask(self, tool, inputs, ready=True):
        seen = []
        row = {"id": "a", "status": "pending", "tool": tool, "created": 0, "action": {"inputs": inputs}, "request_id": ""}
        app = SimpleNamespace(worker=SimpleNamespace(store=SimpleNamespace(approval_requests=lambda n: [row])),
                              hello=SimpleNamespace(ready=lambda: ready, confirm=lambda text, always=False: seen.append((text, always)) or ""))
        return itshim.before_yes(app, "a"), seen, asks.approval_view(row, 0)

    def test_always_the_finger(self):
        walk = {"action": "walk_through", "tool": "A {odd} topic", "does": "d", "reaches": ["x"], "reason": "r", "version": "v"}
        for tool, inputs in (("workshop_allow", walk), ("browser_task", {"site": "a.org", "task": "t", "address": "https://a.org/"})):
            said, seen, _ = self.ask(tool, inputs)
            self.assertEqual((said, seen[0][1]), ("", True))
            said, seen, _ = self.ask(tool, inputs, ready=False)
            self.assertIn("fingerprint", said)
            self.assertEqual(seen, [])
        self.assertIs(self.ask("browser_task", {"site": "WeConnectU", "task": "t"})[1][0][1], False)

    def test_he_can_read_what_it_is(self):
        view = self.ask("workshop_allow", {"action": "walk_through", "tool": "A {odd} topic", "does": "d", "reaches": ["x"], "reason": "r", "version": "v"})[2]
        self.assertIn("walk you through this: A {odd} topic", view["title"])
        self.assertIn("only if you asked me yourself", view["about"])
        view = self.ask("browser_task", {"site": "a.org", "task": "t", "address": "https://a.org/"})[2]
        self.assertIn("Check that the name is right", view["about"])
        self.assertIn("https://a.org/", str(view["rows"]))

    def test_a_new_website_is_only_that_website(self):
        site = web.plan("www.example.org", "look", address="https://www.example.org/bills")[0]
        self.assertEqual((site.url, site.new, site.allows("https://pay.example.org/x"), site.allows("https://example.org.evil.com/")), ("https://www.example.org/bills", True, True, False))
        for name, address in (("a.org", "https://b.org/"), ("a.org", "http://a.org/"), ("192.168.1.1", "https://192.168.1.1/"), ("xn--a.org", "https://xn--a.org/"), ("a.org", "")):
            with self.assertRaises(browser.BrowserProblem, msg=address):
                web.plan(name, "look", address=address)
        self.assertFalse(web.plan("WeConnectU", "look", address="https://evil.org/")[0].new, "a website that is set up keeps its own address")

    def test_a_sign_in_page_elsewhere_ends_it(self):
        for new, stops in ((True, True), (False, False)):
            it = browser.Browser.__new__(browser.Browser)
            it.site, it.page = browser.Site("a", "a.org", "https://a.org/", ("a.org",), new), SimpleNamespace(url="https://a-org-login.evil.com/")
            it._in_frames, it.asks_sign_in = lambda script: script is browser.ASKS_SIGN_IN, lambda: False
            if stops:
                with self.assertRaisesRegex(browser.BrowserProblem, "led away"):
                    it.check()
            else:
                it.check()


if __name__ == "__main__":
    unittest.main()
