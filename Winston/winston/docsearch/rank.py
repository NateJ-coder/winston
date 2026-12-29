"""Turn a plain-language description into constraints and rank cached documents.

Nothing here knows about particular properties, people, years or test files.
It recognises general patterns:
  * qualified numbers  — "<word> <number>" such as unit 3, flat 12, lot 4;
                         matched exactly, so 3 never matches 13
  * years              — the year a document is *about* (statement, billing,
                         policy period) read from its content; file dates and
                         years that only appear in a file name count for little
  * version status     — final / draft / superseded, from content first
  * names              — capitalised words in the request (Azores, COJ ...)
  * topic words        — with light stemming and a small business thesaurus
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

STOP = set("""a an the of for to in on at by and or with from about that this these those which who whom what
find get show me my our we us you i it its is are was were be been please can could would should will
all any some files file document documents doc docs copy copies one ones how where when why give need want
look looking search fetch pull up into than then there their them also""".split())

# Generic business vocabulary: a request word -> words that count as the same topic.
THESAURUS = {
    "calculat": ["calculat", "calculation", "workings", "formula", "method", "methodology", "apportion",
                 "breakdown", "computed", "derived", "rate", "tariff", "allocation"],
    "explain": ["explain", "explanation", "method", "methodology", "notes", "approach", "basis"],
    "bill": ["bill", "billing", "invoice", "charge", "recharge"],
    "statement": ["statement", "accounts", "account"],
    "financial": ["financial", "accounts", "income", "expenditure"],
    "certificate": ["certificate", "cert", "schedule"],
    "insurance": ["insurance", "insured", "policy", "cover"],
    "lease": ["lease", "tenancy", "agreement"],
}

STATUS_WORDS = {"final", "draft", "superseded", "signed", "executed", "approved", "revised", "current", "latest"}
YEAR_RE = re.compile(r"\b(19[5-9]\d|20\d\d)\b")
SUBJECT_CONTEXT = re.compile(
    r"(year|period|fy|f/y|financial|billing|billed|bills?|ended|ending|policy|cover|insurance|statement|"
    r"accounts|budget|tariff|for|from|to|during|calendar)[^.\n]{0,25}$", re.I)


def stem(w: str) -> str:
    w = w.lower()
    for suf in ("ations", "ation", "ings", "ing", "ions", "ion", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokens(text: str):
    return re.findall(r"[A-Za-z][A-Za-z'&-]*|\d+", text)


# ------------------------------------------------------------------ query
def parse(description: str) -> dict:
    text = description.strip().rstrip(".?!")
    years = sorted({int(y) for y in YEAR_RE.findall(text)})
    qualified = []
    for word, num in re.findall(r"\b([A-Za-z]{2,})\.?\s*#?\s*(\d{1,4})\b", text):
        if word.lower() in STOP or len(num) == 4 and YEAR_RE.match(num):
            continue
        qualified.append((word.lower(), int(num)))
    toks = tokens(text)
    names, topics, status = [], [], set()
    for i, t in enumerate(toks):
        low = t.lower()
        if t.isdigit() or low in STOP:
            continue
        if low in STATUS_WORDS:
            status.add(low)
            continue
        if any(low == q[0] for q in qualified):
            continue
        if i > 0 and (t[0].isupper() or t.isupper()) and len(t) > 1:
            names.append(t)
        elif len(low) > 2:
            topics.append(stem(low))
    multi = bool(re.search(r"\b(files|documents|docs|all|everything|papers|records)\b", text, re.I))
    return {"text": text, "years": years, "qualified": qualified, "names": names, "topics": topics,
            "status": sorted(status), "multi": multi}


def _expand(topic: str):
    for k, words in THESAURUS.items():
        if topic.startswith(k) or k.startswith(topic):
            return {stem(w) for w in words} | {topic}
    return {topic}


# --------------------------------------------------------------- analysis
SELF_STATUS = [
    # (status, pattern) - only wording by which a document declares its OWN status
    ("superseded", re.compile(r"\b[Ss]uperseded\s+by\b|\bSUPERSEDED\b|\b[Tt]his (?:version|document|copy|workbook|file)"
                              r" (?:is|has been) (?:now )?superseded\b")),
    ("draft", re.compile(r"\bDRAFT\b|\bthis (?:is a )?draft\b")),
    ("final", re.compile(r"\bFINAL\b")),
]


def _status_of(units, rel):
    """(status, location, evidence): explicit status line, then self-declarations, then file name."""
    for loc, text in units:
        m = re.search(r"\bstatus\s*[:\-]\s*([A-Za-z]+)", text, re.I)
        if m:
            st = m.group(1).lower()
            # a superseded banner elsewhere still wins over the status line
            for loc2, text2 in units:
                if SELF_STATUS[0][1].search(text2) and st != "superseded":
                    return "superseded", loc2, _excerpt(text2, "supersed", 40)
            return st, loc, m.group(0)
    for status, pat in SELF_STATUS:
        for loc, text in units:
            m = pat.search(text)
            if m:
                return status, loc, _excerpt(text, m.group(0), 40)
    name = rel.lower()
    for w in ("superseded", "draft", "final"):
        if re.search(rf"\b{w}\b", name):
            return w, "file name", rel
    return None, None, None


def _subject_years(units):
    """Years the content is about, with weight and first location."""
    out = {}
    for loc, text in units:
        for m in YEAR_RE.finditer(text):
            y = int(m.group(1))
            before = text[max(0, m.start() - 40): m.start()]
            weight = 3 if SUBJECT_CONTEXT.search(before) else 1
            w, l, ex = out.get(y, (0, loc, None))
            out[y] = (w + weight, l, ex or _excerpt(text, m.group(1)))
    return out


def _excerpt(text: str, needle: str, width=70) -> str:
    i = text.lower().find(needle.lower())
    if i < 0:
        return text[:width * 2].replace("\n", " ")
    s = max(0, i - width)
    e = min(len(text), i + len(needle) + width)
    return ("…" if s else "") + re.sub(r"\s+", " ", text[s:e]).strip() + ("…" if e < len(text) else "")


def _cell(loc: str, text: str, needle: str) -> str:
    """For spreadsheet rows, narrow the location to the cell containing the needle."""
    if not loc.startswith("sheet"):
        return loc
    for part in text.split(" | "):
        if needle.lower() in part.lower() and ":" in part:
            return loc.split(" row ")[0] + " cell " + part.split(":", 1)[0]
    return loc


# ----------------------------------------------------------------- scoring
def score(q: dict, f: dict) -> dict:
    rel, units = f["rel"], f["units"]
    name_text = rel.replace("/", " ").replace("_", " ")
    all_text = "\n".join(t for _, t in units)
    ev, notes, reject = [], [], None
    s = 0.0

    # qualified numbers: exact, from content
    for word, num in q["qualified"]:
        pat = re.compile(rf"\b{re.escape(word)}s?\.?\s*(?:no\.?\s*)?#?\s*0*(\d{{1,4}})\b", re.I)
        content_nums = {}
        for loc, text in units:
            for m in pat.finditer(text):
                content_nums.setdefault(int(m.group(1)), (loc, _excerpt(text, m.group(0))))
        name_nums = {int(n) for n in pat.findall(name_text)}
        label = f"{word.title()} {num}"
        if num in content_nums:
            loc, ex = content_nums[num]
            s += 25
            ev.append(f"{label}: {loc} “{ex}”")
            others = sorted(n for n in content_nums if n != num)
            if others:
                notes.append(f"also mentions {word.title()} {', '.join(map(str, others))}")
        elif content_nums:
            other = ", ".join(f"{word.title()} {n}" for n in sorted(content_nums))
            reject = f"content is about {other}, not {label}" + (
                f" (file name claims {label} — mislabelled)" if num in name_nums else "")
        elif num in name_nums:
            s += 6
            notes.append(f"{label} appears only in the file name, not in the content")
        else:
            s -= 10
            notes.append(f"{label} not mentioned")

    # years: what the document is about
    if q["years"]:
        subj = _subject_years(units)
        name_years = {int(y) for y in YEAR_RE.findall(name_text)}
        strong = {y for y, (w, _, _) in subj.items() if w >= 3}
        matched = [y for y in q["years"] if y in subj]
        for y in matched:
            w, loc, ex = subj[y]
            s += 15 if y in strong else 6
            ev.append(f"{y}: {loc} “{ex}”" + ("" if y in strong else " (mentioned, not clearly the period)"))
        if not matched:
            if strong:
                about = ", ".join(map(str, sorted(strong)))
                claim = [y for y in q["years"] if y in name_years]
                reject = reject or (f"content covers {about}, not {', '.join(map(str, q['years']))}"
                                    + (f" (file name says {claim[0]})" if claim else ""))
            elif any(y in name_years for y in q["years"]):
                s += 3
                notes.append("year appears only in the file name")
            else:
                s -= 8
                notes.append(f"no mention of {', '.join(map(str, q['years']))}")
        missing = [y for y in q["years"] if y not in matched]
        if matched and missing:
            notes.append(f"covers {', '.join(map(str, matched))} only")

    before_status = s
    # status / version
    status, sloc, sev = _status_of(units, rel)
    wants_final = bool({"final", "current", "latest", "signed", "executed", "approved"} & set(q["status"]))
    if status:
        ev_text = f"status {status.upper()}: {sloc}" + (f" “{sev}”" if sev and sloc != "file name" else "")
        if status in ("superseded", "draft"):
            s -= 30 if (wants_final or status == "superseded") else 8
            notes.append(f"{status} version — {sloc}")
            if wants_final or status == "superseded":
                reject = reject or f"{status} version ({sloc}), not the final one"
        elif wants_final and status in ("final", "executed", "signed", "approved"):
            s += 15
            ev.append(ev_text)
        else:
            ev.append(ev_text)
    elif wants_final:
        notes.append("no final/draft marking found")

    status_adj = s - before_status
    # names (capitalised words in the request)
    for n in q["names"]:
        hit = next(((loc, t) for loc, t in units if re.search(rf"\b{re.escape(n)}\b", t, re.I)), None)
        if hit:
            s += 12
            if len(ev) < 6:
                ev.append(f"“{n}”: {_cell(hit[0], hit[1], n)} “{_excerpt(hit[1], n, 45)}”")
        elif re.search(rf"\b{re.escape(n)}\b", name_text, re.I):
            s += 5
            notes.append(f"“{n}” only in the file name/path")
        else:
            s -= 15
            notes.append(f"“{n}” not found")

    # topic words
    if q["topics"]:
        doc_stems = {stem(t) for t in tokens(all_text)}
        name_stems = {stem(t) for t in tokens(name_text)}
        hits, best = 0, None
        for t in q["topics"]:
            syn = _expand(t)
            if syn & doc_stems:
                hits += 1
                if best is None and t.startswith(("calculat", "explain")):
                    best = syn & doc_stems
            elif syn & name_stems:
                hits += 0.5
        s += 25 * hits / len(q["topics"])
        # He called it by its name. Without a year, a unit or a person in the request nothing else can reach the 30 a match needs.
        if len(q["topics"]) > 1 and all(_expand(t) & name_stems for t in q["topics"]):
            s += 20
            ev.append("the file name has every word he used")
        if best is None:
            for t in q["topics"]:
                found = _expand(t) & doc_stems
                if found:
                    w = sorted(found)[0]
                    hit = next(((loc, x) for loc, x in units if w in x.lower()), None)
                    if hit:
                        ev.append(f"topic “{t}”: {_cell(hit[0], hit[1], w)} “{_excerpt(hit[1], w, 50)}”")
                    break
        if best:
            word = sorted(best)[0]
            hit = next(((loc, t) for loc, t in units if word in t.lower()), None)
            if hit:
                ev.append(f"explains: {_cell(hit[0], hit[1], word)} “{_excerpt(hit[1], word, 60)}”")
        formulas = [(loc, t) for loc, t in units if loc.startswith("sheet") and "=" in t]
        if formulas and any(t.startswith(("calculat", "explain")) for t in q["topics"]):
            loc, t = formulas[0]
            cell = next((p for p in t.split(" | ") if ": =" in p), "")
            ev.append(f"formulas: {loc.split(' row ')[0]} cell {cell.split(':')[0]} “{cell.split(': ', 1)[-1]}”"
                      + (f" (+{len(formulas) - 1} more rows)" if len(formulas) > 1 else ""))
            s += 5

    return {"rel": rel, "score": round(s, 1), "evidence": ev, "notes": notes, "reject": reject, "status": status,
            "relevance": round(s - status_adj, 1)}


def distinguish(a: dict, b: dict, fa: dict, fb: dict) -> list[str]:
    """What would tell two equally plausible files apart."""
    out = []
    if a["status"] != b["status"]:
        out.append(f"version: {a['status'] or 'unmarked'} vs {b['status'] or 'unmarked'}")
    ya = {y for y, (w, _, _) in _subject_years(fa["units"]).items() if w >= 3}
    yb = {y for y, (w, _, _) in _subject_years(fb["units"]).items() if w >= 3}
    if ya != yb:
        out.append(f"period: {'/'.join(map(str, sorted(ya))) or '?'} vs {'/'.join(map(str, sorted(yb))) or '?'}")

    def lines(f):
        return {re.sub(r"\s+", " ", x).strip() for _, t in f["units"] for x in re.split(r"\n| \| ", t)
                if x.strip()}

    la, lb = lines(fa), lines(fb)
    da = [t for t in la - lb if re.search(r"\d", t)]
    db_ = [t for t in lb - la if re.search(r"\d", t)]
    for x in sorted(da, key=len)[:2]:
        partner = max(db_, key=lambda y: SequenceMatcher(None, x, y).ratio(), default=None)
        if partner:
            out.append(f"“{x[:80]}” vs “{partner[:80]}”")
    ea, eb = fa["rel"].rsplit(".", 1)[-1], fb["rel"].rsplit(".", 1)[-1]
    if ea != eb:
        out.append(f"format: {ea.upper()} vs {eb.upper()}")
    return out[:4] or ["no content difference found — check with the sender which copy is current"]
