"""Working on a website: a saved route first, Claude only where the route doesn't fit or none exists.

Routes are small JSON files in Winston's data folder, under browser-routes. What Claude works out is
written to browser-routes/suggested and is not used until Nathan approves it:

    python -m winston.browsertool approve <name>

Every time Claude had to step in is added to browser-routes/repairs.jsonl.
"""
from __future__ import annotations

import json
import re
import time

from .. import browserai, helper, notebook, paths
from ..browser import Browser, BrowserProblem, HandOver, StepFailed, find_site, new_site
from .azores import JobError

KIND = "browser_task"
ACTIONS = {"open", "click", "fill", "press", "expect", "read", "hand_over"}
PLACE = re.compile(r"\{(\w+)\}")


def folder():
    return paths.sub("browser-routes")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")[:60] or "route"


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


def check_route(route: dict) -> dict:
    """Refuse a route this version can't follow, before it touches a page."""
    steps = route.get("steps") if isinstance(route, dict) else None
    if not (isinstance(steps, list) and steps and route.get("name") and route.get("site")):
        raise BrowserProblem("That saved route is incomplete.")
    for step in steps:
        if not isinstance(step, dict) or step.get("do") not in ACTIONS:
            raise BrowserProblem(f"The route “{route['name']}” has a step I don't know.")
    return route


def routes(site: str = "", suggested: bool = False) -> list[dict]:
    found = []
    for path in sorted((folder() / "suggested" if suggested else folder()).glob("*.json")):
        try:
            route = check_route(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, BrowserProblem):
            continue
        if not site or route["site"] == site:
            found.append(route)
    return found


def save_route(route: dict, suggested: bool = False):
    where = folder() / "suggested" if suggested else folder()
    where.mkdir(exist_ok=True)
    path = where / f"{slug(route['name'])}.json"
    path.write_text(json.dumps(check_route(route), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def in_words(step: dict) -> str:
    """A saved step as Nathan would say it, with the value it fills in."""
    text = {"open": "Open {}", "click": "Press “{}”", "fill": "Fill in “{}”", "press": "Press {}", "expect": "Check for “{}”",
            "read": "Read the page", "hand_over": "Leave the last press to him"}[step["do"]]
    name = step.get("name") or step.get("label") or step.get("text") or step.get("key") or step.get("url") or ""
    return text.format(name) + (f" with “{step['value']}”" if step["do"] == "fill" else "")


def settle_suggestion(name: str, keep: bool):
    """Start using a way of doing it that Claude worked out, or throw it away."""
    route = next((r for r in routes(suggested=True) if r["name"] == name), None)
    if not route:
        raise BrowserProblem("That suggestion isn't there any more.")
    if keep:
        save_route(route)
    (folder() / "suggested" / f"{slug(route['name'])}.json").unlink(missing_ok=True)


def choose_route(site: str, task: str, wanted: str = "") -> dict | None:
    """A route is used when it is named, or when the task is one of the phrases saved with it. No guessing."""
    saved = routes(site)
    if wanted:
        for route in saved:
            if _plain(route["name"]) == _plain(wanted):
                return route
        raise BrowserProblem(f"I don't have a saved route called “{wanted}”.")
    return next((r for r in saved if _plain(task) in {_plain(p) for p in [r["name"], *r.get("say", [])]}), None)


def _filled(step: dict, details: dict) -> dict:
    def put(value):
        return PLACE.sub(lambda m: str(details[m[1]]), value) if isinstance(value, str) else value
    return {key: put(value) for key, value in step.items()}


def _words(step: dict) -> str:
    name = step.get("name") or step.get("label") or step.get("text") or step.get("key") or step.get("url") or ""
    return {"open": "Opening the page", "click": f"Opening “{name}”", "fill": f"Filling in “{name}”", "press": f"Pressing {name}",
            "expect": f"Checking for “{name}”", "read": "Reading the page", "hand_over": "Handing over to you"}[step["do"]]


def follow(browser: Browser, step: dict):
    """One saved step. Returns text for a read, otherwise nothing."""
    do = step["do"]
    if do == "open":
        browser.open(step.get("url", ""))
    elif do == "click":
        browser.click(browser.locate(step), allow=step.get("allow") is True)
    elif do == "fill":
        browser.fill(browser.locate(step), step.get("value", ""))
    elif do == "press":
        browser.press(step["key"], allow=step.get("allow") is True)
    elif do == "expect":
        browser.expect(step["text"])
    elif do == "read":
        return browser.text()[:1500]
    else:
        raise HandOver(step.get("say") or "It's ready. Please check the page and finish it yourself.")


def work(browser: Browser, task: str, route: dict | None, details: dict, *, ask=None, model=browserai.MODEL, stronger="", told=(),
         step=lambda text: None, log=lambda text: None) -> dict:
    """Do the task. `ask` is Claude, or None when no key is saved. When the usual model gets stuck, `stronger` tries once."""
    out = {"route": (route or {}).get("name", ""), "claude_steps": 0, "said": "", "left_for_you": "",
           "tokens": {"input": 0, "output": 0}, "suggested": ""}

    def help_with(what: str, why: str, position=None):
        if ask is None:
            raise StepFailed(f"{why} Claude's help isn't switched on yet, so I stopped there.")
        step("Working out the page with Claude's help")
        if told:
            what += "\n\nWhat the user said about this kind of task before, newest first:\n" + "\n".join(f"- {note}" for note in told)
        hand = browserai.Helper(browser, ask, model=model, log=log)
        last = {"do": "read"}
        try:
            try:
                return hand.run(what)
            except StepFailed as stuck:
                if not stronger or stronger == model:
                    raise
                log(f"{model} got stuck, so {stronger} is trying: {stuck}")
                step("That was harder than I thought. Trying another way")
                if position is None:
                    browser.open()          # from the start, so what works can be saved as a whole
                for kind in out["tokens"]:
                    out["tokens"][kind] += hand.tokens[kind]
                hand = browserai.Helper(browser, ask, model=stronger, log=log)
                return hand.run(f"{what}\n\nAn earlier attempt stopped here: {stuck} Check the page before you repeat anything.")
        except HandOver as exc:
            last = {"do": "hand_over", "say": str(exc)}
            raise
        finally:
            out["claude_steps"] += 1
            for kind in out["tokens"]:
                out["tokens"][kind] += hand.tokens[kind]
            if position is not None:
                _note_repair(route, position, why, hand.learned)
            elif hand.learned and hand.complete:
                draft = {"name": task[:60], "site": browser.site.key, "say": [task],
                         "steps": [{"do": "open", "url": browser.site.url}, *hand.learned, last]}
                out["suggested"] = save_route(draft, suggested=True).name

    try:
        if route is None:
            step(f"Opening {browser.site.label}")
            if not browser.site.allows(browser.page.url) or browser.asks_sign_in():
                browser.open()
            else:
                browser.check()
            facts = "".join(f"\n{key}: {value}" for key, value in details.items())
            out["said"] = help_with(task + facts, f"I don't have a saved route for that on {browser.site.label}.")
        else:
            for position, saved in enumerate(route["steps"]):
                now = _filled(saved, details)
                step(_words(now))
                try:
                    out["said"] = follow(browser, now) or out["said"]
                except StepFailed as exc:
                    log(f"Route “{route['name']}”, step {position + 1}: {exc}")
                    said = help_with(f"The overall job is: {task}. Do only this one step of it, then stop: {_words(now)}"
                                     + (f", with the value {now['value']!r}" if now.get("value") else "")
                                     + f". The saved way didn't work: {exc}", str(exc), position)
                    if now["do"] == "read":
                        out["said"] = said
    except HandOver as exc:
        out["left_for_you"] = str(exc)
    return out


def _note_repair(route, position, why, learned):
    entry = {"at": time.strftime("%Y-%m-%d %H:%M"), "route": route["name"], "step": position + 1, "why": why,
             "saved": route["steps"][position], "worked": learned}
    with (folder() / "repairs.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")


def details_from(rows) -> dict:
    details = {}
    for row in rows or []:
        if not isinstance(row, dict) or not re.fullmatch(r"\w{1,40}", str(row.get("name", ""))) or len(str(row.get("value", ""))) > 500:
            raise BrowserProblem("Each detail needs a one-word name and a short value.")
        details[row["name"]] = str(row["value"])
    return details


def plan(site_name, task, route_name="", rows=None, configured=None, address=""):
    """Check everything that can be checked before a window opens."""
    task = " ".join(str(task or "").split())
    if not task or len(task) > 500:
        raise BrowserProblem("Tell me what to do there, in a sentence or two.")
    details = details_from(rows)
    try:
        site = find_site(site_name, configured)
    except BrowserProblem:
        if not address:
            raise
        site = new_site(address)
        if site.label != str(site_name).casefold():             # he said yes to the name he saw
            raise BrowserProblem("That website's name and address don't match, so I stopped.") from None
    route = choose_route(site.key, task, str(route_name or ""))
    if route:
        needed = {name for s in route["steps"] for v in s.values() if isinstance(v, str) for name in PLACE.findall(v)}
        if missing := sorted(needed - set(details)):
            raise BrowserProblem(f"For that I still need: {', '.join(missing)}.")
    return site, task, route, details


def run(job_id, params, ctx):
    cfg = ctx.w.cfg
    if (getattr(ctx, "job", None) or {}).get("status", "received") != "received":
        # Unlike a search, half a website task may not be repeated: it could save the same thing twice.
        raise JobError("I was interrupted partway through that on the website, so I haven't repeated it. "
                       "Please check the page, then ask me again if it still needs doing.")
    try:
        site, task, route, details = plan(params.get("site"), params.get("task"), params.get("route"),
                                          params.get("details"), cfg.get("browser_sites", {}), params.get("address") or "")
        key = helper.key_for(cfg)
        advise = (lambda label, page: helper.sign_in_step(cfg, label, page)) if key else None
        with Browser(site, tick=ctx._checkpoint, say=ctx.step, advise=advise) as browser:
            out = work(browser, task, route, details, step=ctx.step, log=ctx.log,
                       ask=(lambda payload: browserai.call_api(key, payload)) if key else None,
                       model=cfg.get("browser_ai_model") or browserai.MODEL,
                       stronger=cfg.get("helper_model") or helper.MODEL, told=notebook.told(KIND, task))
            address, title = browser.page.url.split("?")[0][:300], browser.page.title()[:120]
    except BrowserProblem as exc:
        raise JobError(str(exc)) from None
    if out["claude_steps"]:
        ctx.log(f"Claude helped {out['claude_steps']} time(s) on {site.label}: "
                f"{out['tokens']['input']} tokens in, {out['tokens']['output']} out")
    headline = out["left_for_you"] or (out["said"].splitlines() or [""])[0][:200] or f"Done on {site.label}"
    return {"job_id": job_id, "kind": KIND, "job_status": "completed", "headline": headline,
            "summary": {"action": KIND, "site": site.label, "task": task, "route": out["route"] or "none saved",
                        "claude_steps": out["claude_steps"], "left_for_you": out["left_for_you"],
                        "found": out["said"][:1500], "page": address, "title": title,
                        "suggested_route": out["suggested"]}}
