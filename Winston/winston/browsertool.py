"""Nathan's side of Winston's browser: sign in, record a route by doing it once, try it, approve it.

    python -m winston.browsertool open wcu                    open the site to sign in
    python -m winston.browsertool record wcu "open complaints"  do it once by hand; Winston writes the route
    python -m winston.browsertool run wcu "open complaints" --detail building=TAR
    python -m winston.browsertool routes                      saved and suggested routes
    python -m winston.browsertool approve "open complaints"   start using a route Claude worked out
    python -m winston.browsertool set-key | forget-key        Claude's help on this PC
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys

from . import browserai
from .browser import DESCRIBE, Browser, BrowserProblem, find_site, risk
from .config import Config
from .jobs import web

WATCH = r"""(() => {
  if (window.__winstonWatch) return; window.__winstonWatch = true;
  const describe = %s;
  const tell = (event, e) => { const el = e.composedPath()[0]; if (!(el instanceof Element)) return;
    const d = describe(el); if (d.password) return;
    const c = el.closest('input,select,textarea') || el;
    d.event = event; d.value = event === 'change' ? (c.type === 'checkbox' ? c.checked : c.tagName === 'SELECT' ? c.selectedOptions[0].text : c.value) : '';
    window.winstonSaw(d); };
  addEventListener('click', e => tell('click', e), true);
  addEventListener('change', e => tell('change', e), true);
  addEventListener('keydown', e => { if (e.key === 'Enter') tell('enter', e); }, true);
})()""" % DESCRIBE


def steps_from(seen: list) -> tuple[list, list]:
    """Turn what was clicked and typed into route steps. Returns the steps and warnings."""
    steps, warnings = [], []
    for d in seen:
        named = d.get("role") and d.get("name")
        if d["event"] == "enter":
            if d["field"] and d["tag"] != "textarea":
                if named and d.get("typed"):
                    steps.append({"do": "fill", "role": d["role"], "name": d["name"], "value": d["typed"]})
                steps.append({"do": "press", "key": "Enter"})
            continue
        if d["event"] == "change":
            if named:
                steps.append({"do": "fill", "role": d["role"], "name": d["name"], "value": d["value"]})
            else:
                warnings.append("A field without a name was filled in. Claude will have to help there.")
            continue
        if d["field"]:
            continue               # clicking into a field; the change is what matters
        level = risk(d)
        if level == "never":
            steps.append({"do": "hand_over", "say": f"It's ready. Please check it and press “{d['name']}” yourself."})
            warnings.append(f"“{d['name']}” is always left for the user, so the route ends there.")
            break
        if not named:
            if d.get("role") or d.get("link"):
                warnings.append("Something without a name was clicked. Claude will have to help there.")
            continue
        step = {"do": "click", "role": d["role"], "name": d["name"]}
        if level == "change":
            step["allow"] = False
        steps.append(step)
    return steps, warnings


def record(site, name: str):
    seen = []
    with Browser(site, say=print) as browser:
        browser.context.expose_binding("winstonSaw", lambda source, d: seen.append(d))
        browser.context.add_init_script(WATCH)
        browser.open()
        for frame in browser.page.frames:
            try:
                frame.evaluate(WATCH)
            except Exception:
                pass
        print("Do the task in the browser window now. Every click counts, and what you press really happens.")
        print("When you're done, come back here and press Ctrl+C.")
        start = browser.page.url
        try:
            while True:
                browser.page.wait_for_timeout(300)
        except KeyboardInterrupt:
            pass
    steps, warnings = steps_from(seen)
    if not steps:
        print("Nothing was recorded.")
        return
    for step in steps:
        if step["do"] == "fill" and isinstance(step["value"], str):
            word = input(f"“{step['name']}” = {step['value']!r}. If this changes each time, give it a one-word name (Enter to keep it): ").strip()
            if word:
                step["value"] = "{" + web.slug(word).replace("-", "_") + "}"
        if step.get("allow") is False:
            step["allow"] = input(f"May Winston press “{step['name']}” by himself? (y/N): ").strip().casefold() == "y"
    path = web.save_route({"name": name, "site": site.key, "say": [name],
                           "steps": [{"do": "open", "url": start.split("?")[0]}, *steps]})
    print("\n".join([*warnings, f"Saved {len(steps)} steps to {path}"]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="winston.browsertool", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("open").add_argument("site")
    for cmd in ("record", "run"):
        p = sub.add_parser(cmd)
        p.add_argument("site")
        p.add_argument("task")
    p.add_argument("--route", default="")
    p.add_argument("--detail", action="append", default=[], metavar="NAME=VALUE")
    for cmd in ("routes", "set-key", "forget-key"):
        sub.add_parser(cmd)
    sub.add_parser("approve").add_argument("name")
    args = parser.parse_args(argv)
    sites = Config().get("browser_sites", {})
    try:
        if args.cmd == "open":
            with Browser(find_site(args.site, sites), say=print) as browser:
                browser.open()
                print(f"Open at {browser.page.url}")
        elif args.cmd == "record":
            record(find_site(args.site, sites), args.task)
        elif args.cmd == "run":
            rows = [dict(zip(("name", "value"), d.split("=", 1))) for d in args.detail]
            site, task, route, details = web.plan(args.site, args.task, args.route, rows, sites)
            key = browserai.load_key()
            with Browser(site, say=print) as browser:
                out = web.work(browser, task, route, details, step=print, log=print,
                               ask=(lambda payload: browserai.call_api(key, payload)) if key else None)
            print(json.dumps(out, indent=2, ensure_ascii=False))
        elif args.cmd == "routes":
            for title, rows in (("Saved", web.routes()), ("Suggested, not in use", web.routes(suggested=True))):
                print(f"{title}:")
                print("\n".join(f"  {r['site']}: {r['name']} ({len(r['steps'])} steps)" for r in rows) or "  none")
        elif args.cmd == "approve":
            route = next((r for r in web.routes(suggested=True) if web.slug(r["name"]) == web.slug(args.name)), None)
            if not route:
                raise BrowserProblem("There is no suggested route with that name.")
            print(json.dumps(route["steps"], indent=2, ensure_ascii=False))
            if input("Use this route from now on? (y/N): ").strip().casefold() == "y":
                print(f"Saved to {web.save_route(route)}")
        elif args.cmd == "set-key":
            browserai.save_key(getpass.getpass("Anthropic API key (not shown): "))
            print("Saved, encrypted for this Windows user. Pages Claude helps with are sent to Anthropic.")
        else:
            browserai.forget_key()
            print("Claude's help is off on this PC.")
    except (BrowserProblem, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
