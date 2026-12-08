"""Answers a Lookup question by quoting Wikipedia. The result shape is in desk/Lookup UI/NOTES.md.

There is no AI here. Every sentence shown is copied from the article, so its passage supports it by definition, and
`verify` checks that before anything is returned. If no sentence fits, the answer is a message, never a guess.

Only the subject's words go to Wikipedia, not the whole question. Article text is treated as text and nothing else.
This is separate from the proposed `lookup` tool, which opens websites (docs/tool-proposals/lookup.py).
"""
from __future__ import annotations

import base64
import html
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime

log = logging.getLogger("winston")

API = "https://en.wikipedia.org/w/api.php"
AGENT = "WinstonLookup/0.1 (desk assistant prototype)"
PICTURE_HOSTS = {"upload.wikimedia.org", "thumb.wikimedia.org"}
PICTURE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_TEXT, MAX_PICTURE, TIMEOUT = 8_000_000, 3_000_000, 10
MAX_QUESTION, PER_CHAPTER = 300, 3


KEEP_SECONDS, KEEP_REPLIES = 600, 24


class LookupFailed(Exception):
    """Wikipedia could not be reached, or sent something unusable."""


class LookupBusy(LookupFailed):
    """Wikipedia asked for fewer requests, or is having trouble itself."""


# ------------------------------------------------------------------ web
def _open(url: str, limit: int):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise LookupFailed("the reply was too large")
            return data, response.headers.get_content_type(), urllib.parse.urlsplit(response.url)
    except urllib.error.HTTPError as e:
        if e.code == 429 or e.code >= 500:
            wait = e.headers.get("Retry-After", "") if e.headers else ""
            busy = LookupBusy(f"HTTP {e.code}")
            busy.wait = min(int(wait), 300) if wait.isdigit() else 30
            raise busy from e
        raise LookupFailed(f"HTTP {e.code}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise LookupFailed(str(e)) from e


class Web:
    """The two things fetched from outside. Tests pass a stand-in.

    Replies are kept in memory for ten minutes, so a follow-up doesn't fetch the same article again.
    After a "too many requests" reply, nothing is sent until the wait is over.
    """

    def __init__(self):
        self._kept, self._quiet_until = {}, 0.0
        self._pages = {}        # by page number, because a follow-up asks for the article that way

    def _fetch(self, url, limit):
        now = time.monotonic()
        kept = self._kept.get(url)
        if kept and now - kept[0] < KEEP_SECONDS:
            return kept[1]
        if now < self._quiet_until:
            raise LookupBusy("still waiting")
        try:
            reply = _open(url, limit)
        except LookupBusy as e:
            self._quiet_until = now + getattr(e, "wait", 30)
            raise
        self._kept[url] = (now, reply)
        while len(self._kept) > KEEP_REPLIES:
            self._kept.pop(next(iter(self._kept)), None)
        return reply

    def page(self, **which) -> dict:
        kept = self._pages.get(str(which.get("pageids")))
        if kept and time.monotonic() - kept[0] < KEEP_SECONDS:
            return kept[1]
        page = (self.api(**PAGE, **which).get("pages") or [{}])[0]
        if page.get("pageid"):
            self._pages[str(page["pageid"])] = (time.monotonic(), page)
            while len(self._pages) > KEEP_REPLIES:
                self._pages.pop(next(iter(self._pages)), None)
        return page

    def api(self, **params) -> dict:
        query = urllib.parse.urlencode({"format": "json", "formatversion": 2, "action": "query", **params})
        data, _, _ = self._fetch(f"{API}?{query}", MAX_TEXT)
        try:
            reply = json.loads(data)
        except ValueError as e:
            raise LookupFailed("the reply was not readable") from e
        if not isinstance(reply, dict) or "error" in reply:
            raise LookupFailed("Wikipedia refused the request")
        return reply.get("query") or {}

    def picture(self, url: str) -> str:
        """The picture as a data: address, because the window may only show pictures that come from Winston."""
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in PICTURE_HOSTS:
            raise LookupFailed("unexpected picture address")
        data, kind, final = self._fetch(url, MAX_PICTURE)
        if kind not in PICTURE_TYPES or final.hostname not in PICTURE_HOSTS:
            raise LookupFailed("unexpected picture type")
        return f"data:{kind};base64,{base64.b64encode(data).decode()}"


WEB = Web()


# ------------------------------------------------------------------ the question
ASKS = r"(?:what|who|whom|where|when|why|how|which)"
STOP = set("""a an the is are was were be been being am do does did done has have had can could will would should shall may
might must of in on at to for from by with about into than then as or and but not no any some there here this that these
those they them their theirs it its he him his she her hers you your i me my we us our what who whom where when why how
which whose tell explain describe please like so very much many more most also just really actually exactly today now
currently nowadays still get got one ones thing things kind type mean means called name s t re ve d ll""".split())
PRONOUN = re.compile(r"\b(?:they|them|their|theirs|it|its|he|him|his|she|her|hers)\b", re.I)
CAUSE = re.compile(r"\bbecause\b|\bdue to\b|\bas a result of\b|\bresult(?:s|ed)? from\b|\bcaused by\b|\bin order to\b|\bso that\b"
                   r"|\bevolved (?:to|as|for|because|in response)\b|\badapt(?:ed|ations?) (?:to|for)\b", re.I)


@dataclass(frozen=True)
class Topic:
    title: str
    asks: str               # how the question sounds
    drop: str               # words of the question that belong to the topic, not the subject
    sections: str           # headings whose sentences are about this
    words: str              # what a sentence elsewhere must mention
    strict: bool = False    # sentences under those headings must mention it too
    unknown: str = ""       # said when none of `fuller` is found
    fuller: str = ""


TOPICS = {key: Topic(**value) for key, value in {
    "dates": dict(title="Dates", asks=r"\bwhen\b.*\b(?:born|die|died)\b", drop="born die died", sections=r"$^",
                  words=r"\b\d{4}\b.*\b\d{4}\b|\bborn\b.*\b\d{4}\b", strict=True),
    "size": dict(title="Size", asks=r"\bhow (?:big|large|tall|heavy|long)\b|\b(?:size|weigh|weight)\b", drop="big large tall heavy long size weigh weight",
                 sections=r"physical|description|appearance|characteristic|morphology|anatomy|dimensions", strict=True,
                 words=r"\d\s*(?:kg|g|lb|cm|mm|m|km|ft|in|metres?|tonnes?)\b"),
    "appearance": dict(title="Appearance", asks=r"\blooks?\b|\bappearance\b|\bcolou?rs?\b", drop="look looks looking appearance color colour colors colours",
                       sections=r"physical|description|appearance|characteristic|morphology|anatomy",
                       words=r"\b(?:colou?r\w*|faces?|fur|hair|feathers?|plumage|skin|coat|stripes?|spots?)\b"),
    "habitat": dict(title="Where found", asks=r"\bwhere\b(?!.*\b(?:come|came|from|originate)\b)|\bhabitats?\b|\b(?:live|lives|found) in\b", drop="live lives living found find habitat habitats located",
                    sections=r"distribution|habitat|^range|location|geography",
                    words=r"\bnative to\b|\bfound (?:in|from|throughout|across|mostly)\b|\binhabits?\b|\branges? (?:from|throughout|across)\b|\blocated\b|\bsituated\b|\bis home to\b|\blives? in\b"),
    "diet": dict(title="Diet", asks=r"\b(?:eat|eats|diet|feed|food)\b", drop="eat eats diet feed food", sections=r"\bdiet|feeding|food",
                 words=r"\b(?:eats?|diets?|feeds? on|herbivor\w+|carnivor\w+|omnivor\w+)\b", strict=True),
    "origin": dict(title="Origins", asks=r"\b(?:come|came|comes) from\b|\borigins?\b|\boriginate\b|\bevol(?:ve|ved|ution)\b", drop="come came comes origin origins originate evolve evolved evolution",
                   sections=r"evolution|origin|taxonomy|phylogen|fossil|history", strict=True,
                   words=r"\bnative to\b|\boriginat\w+|\bevolv\w+|\bdescend\w+|\bdiverg\w+|\bancest\w+|\bfossils?\b|\binvented\b",
                   fuller=r"\bevolv\w+|\bdescend\w+|\bdiverg\w+|\bancest\w+|\bfossils?\b|\binvented\b|\boriginat\w+",
                   unknown="I found no passage in this article on how or when this first came about."),
    "works": dict(title="How it works", asks=r"\bhow\b.*\b(?:work|works|operate|operates|function|functions)\b", drop="work works operate operates function functions",
                  sections=r"^operation|principle|mechanism|how it works|^function|^working", words=r"\bworks by\b|\bby means of\b|\btransfers?\b|\bconverts?\b"),
    "history": dict(title="History", asks=r"\bhistory\b", drop="history", sections=r"^history", words=r"$^"),
}.items()}
SUGGEST = (("habitat", "Where do they live?", r"habitat"), ("diet", "What do they eat?", r"\bdiet|feeding"), ("works", "How does it work?", TOPICS["works"].sections))


def _stem(word: str) -> str:
    word = word.lower().removesuffix("'s")
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")) else word


def _stems(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"\w+(?:'\w+)?", text.replace("’", "'"))}


@dataclass
class Part:
    text: str
    topic: str | None       # a key of TOPICS, "define", or None for a question about particular words
    why: bool
    phrase: str             # the words that could name the subject, as typed
    content: set[str]


def read_question(question: str) -> list[Part]:
    """“What is X, why do they look like that, and where are they from?” is three questions about X."""
    parts = []
    for text in re.split(rf"[?;]+|,?\s+and\s+(?={ASKS}\b)|,\s*(?={ASKS}\b)", question, flags=re.I):
        text = re.sub(r"^(?:and|but|so|then|,)\s+", "", text.strip(" ,.!"), flags=re.I)
        if not text:
            continue
        why = bool(re.match(r"why\b|how come\b", text, re.I))
        topic = next((key for key, t in TOPICS.items() if re.search(t.asks, text, re.I)), None)
        if not topic and not why and re.match(r"(?:what|who)(?:'s|\s+(?:is|are|was|were|about))\b|tell me about\b", text.replace("’", "'"), re.I):
            topic = "define"
        ignore = STOP | set(TOPICS[topic].drop.split() if topic in TOPICS else ())
        words = [m for m in re.finditer(r"\w+(?:['’-]\w+)*", text)]
        keep = [m for m in words if m[0].lower().replace("’", "'") not in ignore and not re.fullmatch(rf"{ASKS}['’]s", m[0], re.I)]
        parts.append(Part(text, topic, why, text[keep[0].start():keep[-1].end()] if keep else "", {_stem(m[0]) for m in keep}))
    return parts


# ------------------------------------------------------------------ the article
SKIP = re.compile(r"^(?:references|see also|external links|further reading|notes|sources|bibliography|gallery|footnotes|citations|synonymy)$", re.I)
ABBREVIATION = re.compile(r"(?:\b(?:[A-Za-z]|Ch|St|Dr|Mr|Mrs|Ms|Prof|Gen|Lt|Col|Sr|Jr|vs|cf|ca|approx|No|Vol|Fig|Mt|Ft|spp?|subsp|var|al|etc|e\.g|i\.e|U\.S|Inc|Ltd)|^)\.$")
# These lean on the sentence before, so they are only used straight after it and their passage includes it.
LEANS = re.compile(r"(?:It|Its|They|Their|Them|He|His|She|Her|This|These|Those|Such|That|Both|However|Further|Furthermore|Moreover|Therefore|Thus|Also|Instead"
                   r"|Subsequently|Consequently|Then|Another|Others?|Here|Specifically|In (?:this|these|such|addition|contrast))\b")


@dataclass(frozen=True)
class Sentence:
    paragraph: str
    start: int
    end: int
    before: int | None      # where the previous sentence of the paragraph starts
    heading: str            # nearest heading, "" for the introduction
    headings: tuple

    @property
    def text(self):
        return self.paragraph[self.start:self.end]

    @property
    def leans(self):
        return bool(LEANS.match(self.text))


def split_sentences(paragraph: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in re.finditer(r"[.!?][\"”’')\]]*(?=\s+[\"“‘'(\[]?[A-Z0-9]|\s*$)", paragraph):
        if m[0] == "." and m.end() < len(paragraph.rstrip()) and ABBREVIATION.search(paragraph[start:m.end()]):
            continue
        spans.append((start, m.end()))
        start = m.end() + len(paragraph[m.end():]) - len(paragraph[m.end():].lstrip())
    return spans


def read_article(text: str) -> list[Sentence]:
    out, path = [], []
    for line in text.split("\n"):
        heading = re.fullmatch(r"\s*(=+)\s*(.+?)\s*\1\s*", line)
        if heading:
            depth = len(heading[1]) - 2
            path = path[:max(depth, 0)] + [heading[2]]
            continue
        if any(SKIP.match(h) for h in path):
            continue
        before = None
        for start, end in split_sentences(line):
            start += len(line[start:end]) - len(line[start:end].lstrip())
            words = line[start:end]
            if 20 <= len(words) <= 420 and not re.search(r"[{}\\]|\s{3,}", words) and words[0] not in "abcdefghijklmnopqrstuvwxyz,;)":
                out.append(Sentence(line, start, end, before, path[-1] if path else "", tuple(path)))
            before = start
    return out


def _take(found, limit=PER_CHAPTER):
    chosen = []
    for s in found:
        if s in chosen:
            continue
        if s.leans and not (chosen and chosen[-1].paragraph == s.paragraph and chosen[-1].start == s.before):
            continue
        chosen.append(s)
        if len(chosen) == limit:
            break
    return chosen


MEASURE = re.compile(r"\b(?:weigh(?:s|ed)?|measures?|stands?|grows?|reach(?:es)?|(?:is|are|has|have)(?= [^,;]*\b(?:tall|long|high|heavy|body length|area of)\b))\b[^;]*?" + TOPICS["size"].words, re.I)
WHOLE = {"adult", "male", "female"}
BESIDE = WHOLE | set("a an the and or fully grown mature average typical typically usually generally normally can may on".split())


def gives_size(s: Sentence, subject: set[str]) -> bool:
    """Whether the thing measured is the subject itself, not its skin, its tusks or something nearby."""
    m = MEASURE.search(s.text)
    named = _stems(s.text[:m.start()]) if m else set()
    return bool(named & (subject | WHOLE)) and named <= subject | BESIDE


def gives_value(s: Sentence, part: Part, needed: set[str]) -> bool:
    """Whether the sentence says what the X of something is, not only mentions X. An old value doesn't answer “is”."""
    verb = r"(?:was|were|is|are)" if re.search(r"\b(?:was|were)\b", part.text, re.I) else r"(?:is|are)"
    name = r"\W+".join(re.escape(w) + r"\w*" for w in sorted(needed, key=part.text.lower().find))
    return bool(re.match(rf"(?:The |Its |Their )?{name}(?: of [^,.;]{{1,60}}?)? {verb}\b", s.text, re.I)
                or re.search(rf"\b(?:has|have) an? (?:\w+ )?{name} of\b", s.text, re.I))


def gives_reason(s: Sentence, needed: set[str]) -> bool:
    """Whether what was asked about comes before the “because”."""
    m = CAUSE.search(s.text)
    return bool(m and needed and needed <= _stems(s.text[:m.start()]))


def find(article: list[Sentence], part: Part, subject: set[str]) -> tuple[list[Sentence], str]:
    """The sentences that answer one part, and what stays open. No sentences means there is no evidence."""
    lead = [s for s in article if not s.headings]
    needed = part.content - subject
    if part.topic == "define":
        if not needed:
            return (_take(lead) if lead and re.search(r"\b(?:is|are|was|were)\b", lead[0].text) else []), ""
        return _take(s for s in article if gives_value(s, part, needed)), ""
    topic = TOPICS.get(part.topic)
    if not topic:
        # Sharing words with a question doesn't make a sentence its answer, so other kinds of question get none.
        return _take(s for s in article if part.why and gives_reason(s, needed)), ""

    def mentions(s):
        if part.topic == "size":
            return gives_size(s, subject)
        return re.search(topic.words, s.text, re.I)
    if part.topic == "dates":
        return _take(s for s in lead[:1] if mentions(s)), ""
    under = [s for s in article if any(re.search(topic.sections, h, re.I) for h in s.headings)]
    about = [s for s in under if not topic.strict or mentions(s)] + [s for s in lead if mentions(s)]
    if needed:
        about = [s for s in about + [s for s in article if mentions(s)] if needed <= _stems(s.text)]
    if part.why:
        reasons = _take(s for s in article if mentions(s) and CAUSE.search(s.text) and needed <= _stems(s.text))
        if reasons:
            return reasons, ""
        return _take(about), "I found no passage in this article that explains why, so I'm leaving the reason open."
    chosen = _take(about)
    return chosen, topic.unknown if chosen and topic.unknown and not any(re.search(topic.fuller, s.text, re.I) for s in chosen) else ""


# ------------------------------------------------------------------ finding the article
PAGE = dict(prop="extracts|revisions|pageimages|pageprops|info", inprop="url", explaintext=1, exsectionformat="wiki", rvprop="ids|timestamp",
            piprop="name|thumbnail", pithumbsize=960, pilicense="free", redirects=1)


def _page(web, **which):
    page = web.page(**which)
    return page if page.get("pageid") and page.get("extract") and page.get("revisions") else None


def _bare(title):
    return re.sub(r"\s*\([^)]*\)$", "", title)


def find_page(web, part: Part):
    """(page, the question's words that name it). The page is None if nothing is clearly the subject."""
    page = _page(web, titles=part.phrase.replace("|", " "))
    if page:
        return page, part.content
    hits = [h.get("title", "") for h in web.api(list="search", srlimit=10, srsearch=part.phrase).get("search") or []]
    # Every word of the title must be in the question. A near miss would answer about something else.
    fits = [(len(_stems(t)), -n, t) for n, t in enumerate(hits) if t and _stems(t) - STOP <= part.content and _stems(t) - STOP]
    if not fits:
        return None, set()
    title = max(fits)[2]
    return _page(web, titles=title), _stems(title)


def _picture(web, page):
    """The article's picture with its credit, or None. A missing picture never stops an answer."""
    try:
        name, thumb = page.get("pageimage"), (page.get("thumbnail") or {})
        if not name or not thumb.get("source"):
            return None
        files = web.api(titles=f"File:{name}", prop="imageinfo", iiprop="url|extmetadata").get("pages") or [{}]
        info = (files[0].get("imageinfo") or [{}])[0]
        meta = {k: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(v.get("value", ""))))).strip() for k, v in (info.get("extmetadata") or {}).items()}
        meta = {k: v.replace("( ", "(").replace(" )", ")").replace(" ,", ",") for k, v in meta.items()}
        if not (meta.get("Artist") and meta.get("LicenseShortName") and info.get("descriptionurl")):
            return None         # no credit, no picture
        about = split_sentences(meta.get("ImageDescription", ""))
        caption = meta["ImageDescription"][:about[0][1]] if about else meta.get("ImageDescription", "")
        picture = {"src": web.picture(thumb["source"]), "alt": f"Picture from the Wikipedia article “{page['title']}”",
                   "caption": caption if 0 < len(caption) <= 140 else page["title"], "credit": meta["Artist"][:80], "url": info["descriptionurl"],
                   "licence": meta["LicenseShortName"], "licenceUrl": meta.get("LicenseUrl", "")}
        if thumb.get("height", 0) > thumb.get("width", 0):
            picture["position"] = "50% 20%"
        return picture
    except (LookupFailed, AttributeError, KeyError, TypeError) as e:
        log.info("Lookup picture left out: %s", e)
        return None


# ------------------------------------------------------------------ the answer
def _sentence(s: Sentence) -> dict:
    start = s.before if s.leans else s.start
    where = f"From the section “{s.heading}”." if s.heading else "From the introduction."
    return {"text": s.text, "evidence": {"source": "wikipedia", "passage": [s.paragraph[start:s.end]], "note": f"{where} The answer quotes it word for word."}}


def verify(result: dict, article_text: str):
    """Stops an answer whose evidence isn't really there."""
    if not result["chapters"]:
        raise ValueError("answer has no chapters")
    for chapter in result["chapters"]:
        if not chapter["sentences"]:
            raise ValueError("chapter has no sentences")
        for s in chapter["sentences"]:
            evidence = s["evidence"]
            if evidence["source"] not in result["sources"] or not evidence["passage"]:
                raise ValueError("sentence has no source")
            if any(p not in article_text for p in evidence["passage"]) or not any(s["text"] in p for p in evidence["passage"]):
                raise ValueError("passage is not in the source")


def _message(text):
    return {"message": text}


def ask(question, previous=None, web=None) -> dict:
    """{"result": …} or {"message": …}. `previous` is the id of the answer on screen, for “they” and “it”."""
    question = re.sub(r"\s+", " ", question).strip() if isinstance(question, str) else ""
    if not question:
        return _message("What would you like to look up?")
    if len(question) > MAX_QUESTION:
        return _message("That question is too long for me. Please ask it in a shorter way.")
    web = web or WEB
    try:
        return _answer(question, previous, web)
    except LookupBusy as e:
        log.warning("Lookup was told to wait: %s", e)
        return _message("Wikipedia is too busy to answer me just now. Please try again in a minute or two.")
    except LookupFailed as e:
        log.warning("Lookup could not reach Wikipedia: %s", e)
        return _message("I couldn't reach Wikipedia just now, so I have no answer. Check the internet connection and try again.")


def _answer(question, previous, web):
    parts = read_question(question)
    if isinstance(previous, dict):          # the page may send the whole answer
        previous = previous.get("id")
    earlier = re.fullmatch(r"wikipedia:(\d{1,12})", previous) if isinstance(previous, str) else None
    first = next((p for p in parts if p.content), None)
    if not parts or PRONOUN.search(parts[0].text) or not first:
        if not earlier:
            return _message("I'm not sure who or what you mean. Please name it in your question.")
        page, subject = _page(web, pageids=earlier[1]), set()
        if page:
            subject = _stems(_bare(page["title"]))
    else:
        # Instructions such as “Find the statements for unit 3” are for another tool. They must not be sent out.
        asking = re.match(rf"(?:{ASKS}|is|are|was|were|do|does|did|can|has|have|tell me about)\b", question, re.I)
        if not asking or not any(p.topic or p.why for p in parts):
            return _message("I can't look up that kind of question yet. Try “What is…”, “Where…”, “Why…” or “How does… work?”")
        page, subject = find_page(web, first)
    if not page:
        return _message("I couldn't find a Wikipedia article that is clearly about that, so I'd rather not guess. Try naming it another way.")
    title = page["title"]
    if "disambiguation" in (page.get("pageprops") or {}):
        return _message(f"“{title}” can mean several things. Please say which one you mean.")

    text = page["extract"]
    article, chapters, missing = read_article(text), {}, []
    for part in parts:
        sentences, left_open = find(article, part, subject)
        if not sentences:
            missing.append(part.text)
            continue
        name = "Overview" if part.topic == "define" and not part.content - subject else TOPICS[part.topic].title if part.topic in TOPICS else "Answer"
        chapter = chapters.setdefault(name, {"id": re.sub(r"\W+", "-", name.lower()), "title": name, "sentences": [], "open": ""})
        chapter["sentences"] += [s for s in map(_sentence, sentences) if s not in chapter["sentences"]]
        chapter["open"] = " ".join(filter(None, (chapter["open"], left_open)))
    if not chapters:
        return _message(f"I read Wikipedia's article “{title}”, but found no passage that answers this. I'd rather not guess.")

    edited = datetime.fromisoformat(page["revisions"][0]["timestamp"].replace("Z", "+00:00"))
    day = f"{edited.day} {edited:%B %Y}"
    ordered = sorted(chapters.values(), key=lambda c: c["title"] != "Overview")
    if missing:
        ordered[0]["open"] = " ".join(filter(None, (ordered[0]["open"], "I found no passage for: " + "; ".join(f"“{m}”" for m in missing) + ".")))
    if re.search(r"\b(?:today|now|nowadays|currently|current|latest)\b", question, re.I):
        ordered[0]["open"] = " ".join(filter(None, (ordered[0]["open"], f"The article was last edited on {day}, but facts in it may be older.")))
    for chapter in ordered:
        if not chapter["open"]:
            del chapter["open"]
    asked = {p.topic for p in parts}
    headings = {h for s in article for h in s.headings}
    result = {
        "id": f"wikipedia:{page['pageid']}", "question": question,
        "sources": {"wikipedia": {"title": title, "publisher": f"Wikipedia, edited {day} (CC BY-SA 4.0)",
                                  "url": f"https://en.wikipedia.org/w/index.php?oldid={page['revisions'][0]['revid']}"}},
        "chapters": ordered, "media": [],
        "suggestions": [say for key, say, heading in SUGGEST if key not in asked and any(re.search(heading, h, re.I) for h in headings)
                        and find(article, Part(say, key, False, "", set()), subject)[0]][:2],
    }
    verify(result, text)
    picture = _picture(web, page)
    if picture:
        result["image"] = picture
    return {"result": result}


def main(questions) -> int:
    """python -m winston.lookup_answers "What is a heat pump?" "How does it work?"   (each follows the one before)"""
    previous, answered = None, True
    for question in questions:
        answer = ask(question, previous)
        print(f"\n{question}")
        if "message" in answer:
            print(f"  {answer['message']}")
            answered = False
            continue
        result = answer["result"]
        previous = result["id"]
        for chapter in result["chapters"]:
            print(f"  [{chapter['title']}]")
            for s in chapter["sentences"]:
                print(f"    {s['text']}\n      passage: {' / '.join(s['evidence']['passage'])}")
            if chapter.get("open"):
                print(f"    Still open: {chapter['open']}")
        print(f"  Source: {result['sources']['wikipedia']['title']}, {result['sources']['wikipedia']['url']}")
    return 0 if answered else 1


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:] or ["What is a vervet monkey?", "Where do they live today?"]))
