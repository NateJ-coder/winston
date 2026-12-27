"""Lookup on the whole web: what is kept, what is left out, what may leave, and where each question goes. Never goes online."""
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from winston import browserai, commands, lookup_desk, lookup_web as web  # noqa: E402

BANK, NEWS, CLIP = "https://www.resbank.co.za/rates", "https://www.news24.com/rates", "https://www.youtube.com/watch?v=abcdefghijk"


def cite(url, words, title="Current rates"):
    return {"type": "web_search_result_location", "url": url, "title": title, "encrypted_index": "x", "cited_text": words}


def text(words, *cited):
    return {"type": "text", "text": words, **({"citations": list(cited)} if cited else {})}


FOUND = {"type": "web_search_tool_result", "tool_use_id": "1", "content": [
    {"type": "web_search_result", "url": BANK, "title": "Rates", "encrypted_content": "e", "page_age": "20 November 2026"},
    {"type": "web_search_result", "url": NEWS, "title": "News", "encrypted_content": "e", "page_age": None},
    {"type": "web_search_result", "url": CLIP, "title": "Clip", "encrypted_content": "e", "page_age": None}]}
REPLY = [
    text("I'll search for that."), FOUND,
    text("FACT: "), text("9.99%", cite(BANK, "The rate is 9.99%")), text(" | the example rate\nFACT: 12% | a figure nobody backs up\n# Answer\n"),
    text("The example rate is 9.99%.", cite(BANK, "The rate is 9.99%"), cite(NEWS, "the rate stayed at 9.99%")),
    text(" It is a nice number."), text(" It changed on 3 Nov. at the St. George meeting.", cite(NEWS, "changed on 3 Nov.")),
    text("\n# Why it matters\n"), text("Loans follow it.", cite(NEWS, "Loans follow the rate")),
    text("\n# Empty part\nNothing here has a source.\nOPEN: The next date is not published.\nPICTURE: reserve bank building\nVIDEO: none\nNEXT: When does it change?\nNEXT: Who decides?")]


def answer(blocks=REPLY, stop="end_turn"):
    return {"content": blocks, "stop_reason": stop}


class Reading(unittest.TestCase):
    def setUp(self):
        self.result = web.search("What is the example rate?", "k", call=lambda *a: answer(), today=date(2026, 12, 26))

    def test_only_what_a_source_supports_is_kept(self):
        chapters = self.result["chapters"]
        self.assertEqual([c["title"] for c in chapters], ["Answer", "Why it matters"])
        self.assertEqual([s["text"] for s in chapters[0]["sentences"]],
                         ["The example rate is 9.99%.", "It changed on 3 Nov. at the St. George meeting."])
        self.assertEqual([f["value"] for f in self.result["facts"]], ["9.99%"])
        self.assertNotIn("nice number", str(self.result))
        web.verify(self.result)

    def test_the_proof_says_who_and_when(self):
        proof = self.result["chapters"][0]["sentences"][0]["evidence"]
        source = self.result["sources"][proof["source"]]
        self.assertEqual((source["publisher"], source["date"], source["url"]), ("South African Reserve Bank", "20 November 2026", BANK))
        self.assertEqual(proof["passage"], ["The rate is 9.99%"])
        self.assertEqual(proof["note"], "Also in: News24.")

    def test_what_is_open_what_to_show_and_what_to_ask_next(self):
        self.assertEqual(self.result["chapters"][0]["open"], "The next date is not published.")
        self.assertEqual(self.result["wants"], {"picture": "reserve bank building"})
        self.assertEqual(self.result["suggestions"], ["When does it change?", "Who decides?"])
        self.assertEqual(self.result["seen_videos"], ["abcdefghijk"])

    def test_no_source_means_no_answer(self):
        self.assertEqual(web.search("q", "k", call=lambda *a: answer([FOUND, text("# Answer\nI just know it.")])), {})

    def test_an_address_that_is_not_a_web_page_is_no_source(self):
        self.assertEqual(web.search("q", "k", call=lambda *a: answer([text("# Answer\n"), text("Click me.", cite("javascript:alert(1)", "x"))])), {})

    def test_as_a_message_it_fits_and_names_its_sources(self):
        said = web.as_text(self.result)
        self.assertTrue(said.startswith("The example rate is 9.99%."))
        self.assertIn("South African Reserve Bank, 20 November 2026: " + BANK, said)
        self.assertLess(len(said), 1400)


class Asking(unittest.TestCase):
    def test_private_details_stay_here(self):
        sent = []
        web.search("Is jan@example.com or 082 555 0199 a scam number?", "k", call=lambda key, payload, left: sent.append(payload) or answer(),
                   before=("Who is sam@example.com?", "Nobody."))
        self.assertNotRegex(str(sent), r"example\.com|555")
        self.assertIn("(email address)", str(sent))
        self.assertEqual(web.private("Rules since 2011, section 3(1), R1 500"), "Rules since 2011, section 3(1), R1 500")

    def test_years_dates_and_amounts_are_not_private(self):
        for plain in ("tax brackets for 2025 2026", "tables for 2025-2026", "Is 2027-01-01 a public holiday", "a flat of R10 000 000"):
            self.assertEqual(web.private(plain), plain)
        for hidden in ("call 082 555 0199", "ID 8001015009087", "account 1234-5678-90", "+27 82 555 0199"):
            self.assertIn("(number)", web.private(hidden), hidden)

    def test_a_long_answer_keeps_whole_links(self):
        result = {"sources": {f"s{n}": {"publisher": "Pub", "url": f"https://x.org/{n}" + "a" * 150, "title": "t"} for n in range(3)},
                  "chapters": [{"open": "o" * 300, "sentences": [{"text": "w" * 420 + ".", "evidence": {"source": f"s{n}", "passage": ["p"]}} for n in range(3)]}]}
        said = web.as_text(result)
        self.assertLessEqual(len(said), 1350)
        self.assertTrue(said.split("From:\n")[1])

    def test_a_paused_search_goes_on_where_it_stopped(self):
        sent, replies = [], [answer(REPLY[:2], "pause_turn"), answer(REPLY[2:])]
        result = web.search("q", "k", call=lambda key, payload, left: sent.append(list(payload["messages"])) or replies.pop(0))
        self.assertEqual(sent[1][1], {"role": "assistant", "content": REPLY[:2]})
        self.assertEqual(result["sources"]["s1"]["date"], "20 November 2026")

    def test_a_search_that_is_down_is_said_plainly(self):
        down = [{"type": "web_search_tool_result", "content": {"type": "web_search_tool_result_error", "error_code": "unavailable"}}, text("Sorry.")]
        with self.assertRaises(web.SearchFailed):
            web.search("q", "k", call=lambda *a: answer(down))

    def test_searches_are_limited(self):
        sent = []
        web.search("q", "k", call=lambda key, payload, left: sent.append(payload) or answer())
        self.assertEqual((sent[0]["tools"][0]["max_uses"], sent[0]["tools"][0]["user_location"]["country"]), (web.SEARCHES, "ZA"))


class Media(unittest.TestCase):
    def picture(self, name, about=None, url="https://x.org/1"):
        return {"name": name, "about": about or name, "from": "https://upload.wikimedia.org/a.jpg", "by": "Ada", "url": url, "licence": "CC BY 4.0", "licenceUrl": "", "site": "Wikimedia Commons", "tall": False}

    def test_a_near_miss_is_never_shown(self):
        with patch.object(web, "_commons", return_value=[self.picture("Heat map"), self.picture("A pipeline", "pipeline with heat pump"), self.picture("Heat pumps outside")]), \
                patch.object(web, "_openverse", side_effect=OSError), patch.object(web, "get_picture", return_value="data:x"):
            self.assertEqual([p["title"] for p in web.pictures("heat pump")], ["Heat pumps outside"])

    def test_the_first_picture_leads_and_is_not_repeated(self):
        shown = [{"type": "image", "title": str(n), "publisher": "Ada", "site": "Flickr", "url": f"https://x.org/{n}", "licence": "CC0", "licenceUrl": "", "alt": "", "file": "data:x", "thumbnail": "data:x"} for n in range(3)]
        with patch.object(web, "pictures", side_effect=lambda q: list(shown)):
            fresh = web.add_media({"wants": {"picture": "bank"}})
            self.assertEqual((fresh["image"]["caption"], [m["title"] for m in fresh["media"]]), ("0", ["1", "2"]))
            has_one = web.add_media({"image": {"url": "https://x.org/1"}, "wants": {"picture": "bank"}})
            self.assertEqual([m["title"] for m in has_one["media"]], ["0", "2"])
            self.assertNotIn("wants", has_one)

    def test_one_broken_download_does_not_cost_the_rest(self):
        import http.client
        with patch.object(web, "_commons", return_value=[self.picture("Heat pump"), self.picture("Heat pump two")]), patch.object(web, "_openverse", return_value=[]), \
                patch.object(web, "get_picture", side_effect=[http.client.IncompleteRead(b""), "data:x"]):
            self.assertEqual(len(web.pictures("heat pump")), 1)

    def test_nothing_is_fetched_when_nothing_fits(self):
        with patch.object(web, "_get", side_effect=AssertionError("fetched")):
            self.assertEqual(web.add_media({"wants": {}, "seen_videos": []})["media"], [])

    def test_videos_come_with_what_the_player_needs(self):
        pages = {"search": {"items": [{"id": {"videoId": "abcdefghijk"}, "snippet": {"title": "Tom &amp; heat", "channelTitle": "Chan"}}]},
                 "videos": {"items": [{"id": "abcdefghijk", "contentDetails": {"duration": "PT1H2M3S"}}]}}
        with patch.object(web, "get_json", side_effect=lambda url, headers=None: pages[url.split("/v3/")[1].split("?")[0]]) as asked, patch.object(web, "get_picture", return_value="data:x"):
            clip = web.videos("heat pump", "KEY")[0]
        self.assertEqual((clip["youtube"], clip["title"], clip["duration"]), ("abcdefghijk", "Tom & heat", "1:02:03"))
        self.assertNotIn("KEY", str([c.args[0] for c in asked.call_args_list]))          # never in an address, where logs keep it
        self.assertIn("safeSearch=strict", asked.call_args_list[0].args[0])

    def test_without_a_key_seen_videos_are_checked_first(self):
        def about(url, headers=None):
            if "gone" in url:
                raise OSError("404")
            return {"title": "Clip", "author_name": "Chan"}
        with patch.object(web, "get_json", side_effect=about), patch.object(web, "get_picture", return_value="data:x"):
            self.assertEqual([v["youtube"] for v in web.videos("", "", ["goneabcdefg", "abcdefghijk"])], ["abcdefghijk"])

    def test_only_youtube_addresses_are_videos(self):
        for url, video in ((CLIP, "abcdefghijk"), ("https://youtu.be/abcdefghijk", "abcdefghijk"), ("https://www.youtube.com/shorts/abcdefghijk", "abcdefghijk"),
                           ("https://evil.example/watch?v=abcdefghijk", ""), ("https://www.youtube.com/@channel", "")):
            self.assertEqual(web._video_id(url), video, url)

    def test_pictures_come_only_from_known_places(self):
        for url in ("http://upload.wikimedia.org/a.jpg", "https://evil.example/a.jpg", "file:///c:/a.jpg"):
            with self.assertRaises(ValueError):
                web.get_picture(url)


class Choosing(unittest.TestCase):
    """Which way a question goes."""

    def setUp(self):
        self.desk = lookup_desk.Desk()
        self.wiki = Mock(return_value={"result": {"id": "wikipedia:1", "question": "w", "sources": {"wikipedia": {"title": "Heat pump"}}, "chapters": [{"sentences": [{"text": "It moves heat."}]}], "media": []}})
        self.web = Mock(side_effect=lambda question, key, before=None: {"id": "web:1", "question": question, "sources": {}, "chapters": [{"sentences": [{"text": "It is 9.99%."}]}], "media": []})
        self.key = Mock(return_value="k")
        for patched in (patch.object(lookup_desk.lookup_answers, "ask", self.wiki), patch.object(lookup_desk.lookup_web, "search", self.web),
                        patch.object(lookup_desk.lookup_web, "add_media"), patch.object(browserai, "load_key", self.key)):
            patched.start()
            self.addCleanup(patched.stop)

    def test_a_plain_question_costs_nothing(self):
        self.assertEqual(self.desk.ask("What is a heat pump?")["result"]["id"], "wikipedia:1")
        self.web.assert_not_called()

    def test_current_legal_and_local_questions_go_to_the_web(self):
        for question in ("What is the current repo rate?", "What does the law say about levies?", "Who is the mayor of Johannesburg?", "Compare LED and halogen", "How much is a geyser?"):
            self.assertEqual(self.desk.ask(question)["result"]["id"], "web:1", question)
        self.wiki.assert_not_called()

    def test_what_wikipedia_cannot_answer_goes_to_the_web(self):
        self.wiki.return_value = {"message": "I couldn't find a Wikipedia article."}
        self.assertEqual(self.desk.ask("What is a smart geyser timer?")["result"]["id"], "web:1")

    def test_a_follow_up_knows_what_came_before(self):
        first = self.desk.ask("What is the current repo rate?")["result"]
        self.desk.ask("Why did they do that?", first["id"])
        self.assertEqual(self.web.call_args.kwargs["before"], ("What is the current repo rate?", "It is 9.99%."))
        self.wiki.assert_not_called()

    def test_his_own_things_are_never_sent_out(self):
        for question in ("What did my tenant say in her email?", "Find the statements for unit 3", "What does unit 12 owe?", "Show our latest invoices"):
            self.assertIn("haven't sent it out", self.desk.ask(question)["message"], question)
        self.web.assert_not_called(), self.wiki.assert_not_called()

    def test_without_a_key_it_says_what_is_missing(self):
        self.key.return_value = ""
        self.assertIn("result", self.desk.ask("What is a heat pump?"))
        self.wiki.return_value = {"message": "I couldn't find that."}
        self.assertIn("Nate can add it in Settings", self.desk.ask("What is the current repo rate?")["message"])
        self.web.assert_not_called()

    def test_when_the_web_fails_wikipedia_still_may_answer(self):
        self.web.side_effect = web.SearchFailed("I couldn't reach the web just now.")
        self.assertEqual(self.desk.ask("What is the law of gravity?")["result"]["id"], "wikipedia:1")
        self.wiki.return_value = {"message": "no"}
        self.assertEqual(self.desk.ask("What is the current repo rate?")["message"], "I couldn't reach the web just now.")

    def test_broken_pictures_never_cost_him_the_answer(self):
        with patch.object(lookup_desk.lookup_web, "add_media", side_effect=RuntimeError), self.assertLogs("winston.lookup", "ERROR"):
            self.assertEqual(self.desk.ask("What is a heat pump?")["result"]["id"], "wikipedia:1")

    def test_look_up_in_the_command_line_opens_the_page(self):
        app = Mock()
        for line in ("look up the repo rate", "Google the repo rate", "search the web for the repo rate"):
            with patch.object(commands, "email", return_value=None):
                self.assertTrue(commands.say(app, line)["handled"])
            app.show_lookup.assert_called_with("the repo rate")


if __name__ == "__main__":
    unittest.main()
