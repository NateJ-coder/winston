"""Winston's own browser window: Playwright steering the Chrome that is installed on this PC.

Chrome no longer lets a program steer the everyday profile, so Winston keeps a profile of his own
(paths.browser_profile_dir). The user signs in there once, by hand. Winston never sees a password or a
code: while a page asks for one, nothing he types is read, and nothing is typed for him. Winston outlines the box or
button that comes next, and checks only whether a box is still empty. If the sign-in gets stuck, `advise` may be
given the labels on the page (see helper.py).

The window is visible and nothing hides that it is automated. Between jobs Winston lets go of it, so the
page stays open and behaves normally when the user takes over.

What may be clicked is decided here, in code, for saved routes and for Claude alike (see `risk`).
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import paths

BEAT = 0.3                    # a short pause between actions
FIND_SECONDS = 8.0            # how long a saved step looks for its button or field
SIGN_IN_SECONDS = 5 * 60
SITES = {"wcu": {"label": "WeConnectU", "url": "https://app.weconnectu.co.za/", "hosts": ["weconnectu.co.za"],
                 "names": ["weconnectu", "we connect u"]}}

# The user presses these himself, always: money, approvals, sending, deleting, signing out.
NEVER = re.compile(r"\b(pay|pay now|make payment|approve|authori[sz]e|delete|remove|send|release|transfer|sign|"
                   r"reject|decline|reverse|refund|terminate|void|log ?out|sign ?out)\b", re.I)
# These change something. A saved route may press one only where its step says "allow": true.
CHANGE = re.compile(r"\b(save|submit|update|create|add|upload|import|process|post|confirm|accept|agree|allocate|"
                    r"finali[sz]e|publish|archive|cancel|apply|generate|run|yes|ok|okay|proceed)\b", re.I)
ICON_RISK = re.compile(r"trash|delete|remove|bin\b|save|send|paper-plane|check|tick|plus|add|upload", re.I)
# Where other companies' sign-ins live. Winston only waits there; he never works on these sites.
SIGN_IN_HOSTS = ("login.microsoftonline.com", "login.microsoft.com", "login.live.com", "accounts.google.com", "b2clogin.com",
                 "auth0.com", "okta.com")
STUCK_SECONDS, MOST_ADVICE = 45.0, 3
SIGN_IN_PATH = re.compile(r"/(login|log-in|signin|sign-in|logon|mfa|otp|2fa|two-factor|verify)(/|$)", re.I)


def sign_in_host(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").casefold()
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in SIGN_IN_HOSTS)


class BrowserProblem(RuntimeError):
    """Written so it can be shown or spoken to the user."""


class StepFailed(BrowserProblem):
    """A saved step did not match the page. Claude may take over from here."""


class HandOver(Exception):
    """Everything is ready and the last press belongs to the user."""


# ---- describing elements. Runs in the page; returns words, never the value of a password field.
DESCRIBE = r"""
(el) => {
  const c = el.closest('button,a,[role=button],[role=link],[role=menuitem],[role=tab],[role=checkbox],[role=radio],[role=option],input,select,textarea,summary')
        || (el.closest('label') && el.closest('label').control) || el;
  const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 160);
  const tag = c.tagName.toLowerCase(), type = (c.getAttribute('type') || '').toLowerCase();
  const field = (tag === 'input' && !['submit', 'button', 'reset', 'image'].includes(type)) || tag === 'select' || tag === 'textarea';
  const press = tag === 'input' && !field;
  const by = (c.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => i && document.getElementById(i) ? document.getElementById(i).innerText : '').join(' ');
  const labels = c.labels ? [...c.labels].map(l => l.innerText).join(' ') : '';
  const shown = field ? '' : press ? (c.value || c.alt || '') : c.innerText;
  const name = clean(by) || clean(c.getAttribute('aria-label')) || clean(labels) || clean(shown) || clean(c.title) || clean(c.placeholder);
  const icons = [c, ...c.querySelectorAll('i,svg,span,img')].slice(0, 6).map(n => (n.getAttribute('class') || '') + ' ' + (n.getAttribute('data-icon') || '') + ' ' + (n.getAttribute('alt') || '')).join(' ');
  const kinds = {a: 'link', button: 'button', select: 'combobox', textarea: 'textbox', summary: 'button'};
  let role = c.getAttribute('role') || (press ? 'button' : kinds[tag]) || '';
  if (!role && field) role = {checkbox: 'checkbox', radio: 'radio', search: 'searchbox', number: 'spinbutton'}[type] || 'textbox';
  const href = tag === 'a' ? (c.getAttribute('href') || '') : '';
  return {tag, type, role, name, field, words: clean([name, shown, c.getAttribute('aria-label'), c.title].join(' ')), icons: icons.slice(0, 300),
          submit: (tag === 'button' && !!c.form && type !== 'button' && type !== 'reset') || ['submit', 'image'].includes(type),
          link: !!href && !href.startsWith('#') && !/^javascript:/i.test(href), password: type === 'password',
          editable: field || c.isContentEditable};
}"""

READ = r"""
({start, filter, root}) => {
  const W = window.__winston || (window.__winston = {ids: new WeakMap(), els: {}});
  let n = start, lines = [], size = 0;
  const describe = %s;
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const seen = el => !el.checkVisibility || el.checkVisibility({opacityProperty: true, visibilityProperty: true});
  const near = el => { const r = el.getBoundingClientRect(); return r.bottom >= 0 && r.top <= innerHeight && r.right >= 0 && r.left <= innerWidth; };
  const ref = el => { let id = W.ids.get(el); if (!id) { id = 'ref_' + (++n); W.ids.set(el, id); W.els[id] = new WeakRef(el); } return id; };
  const put = (depth, text) => { if (lines.length < 600 && size < 24000) { lines.push(' '.repeat(Math.min(depth, 12)) + text); size += text.length; } };
  const act = 'a,button,input,select,textarea,summary,[role=button],[role=link],[role=menuitem],[role=tab],[role=checkbox],[role=radio],[role=option],[contenteditable=true]';
  const walk = (el, depth) => {
    if (['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE'].includes(el.tagName) || !seen(el)) return;
    const box = el.getBoundingClientRect(), inside = filter === 'all' || near(el) || !box.width;
    const pointer = !el.matches(act) && getComputedStyle(el).cursor === 'pointer' && (!el.parentElement || getComputedStyle(el.parentElement).cursor !== 'pointer');
    if (el.matches(act) || pointer) {
      if (el.type === 'hidden') return;
      if (inside) {
        const d = describe(el);
        let line = (d.role || 'clickable') + ' ' + JSON.stringify(d.name) + ' [' + ref(el) + ']';
        if (d.field && !d.password && !['checkbox', 'radio'].includes(d.type) && el.value) line += ' value=' + JSON.stringify(clean(el.tagName === 'SELECT' ? (el.selectedOptions[0] || {}).text : el.value).slice(0, 120));
        if (el.checked) line += ' checked';
        if (el.disabled) line += ' disabled';
        if (el.tagName === 'SELECT') line += ' options=' + JSON.stringify([...el.options].slice(0, 40).map(o => clean(o.text)));
        put(depth, line);
      }
      if (!pointer) return;
    } else if (inside && /^H[1-6]$/.test(el.tagName)) { put(depth, 'heading ' + JSON.stringify(clean(el.innerText).slice(0, 200))); return; }
    else if (inside && filter !== 'interactive') {
      const own = clean([...el.childNodes].filter(c => c.nodeType === 3).map(c => c.data).join(' '));
      if (own.length > 1) put(depth, 'text ' + JSON.stringify(own.slice(0, 400)));
    }
    for (const child of (el.shadowRoot ? [...el.shadowRoot.children] : [])) walk(child, depth + 1);
    for (const child of el.children) walk(child, depth + 1);
  };
  const top = root ? (W.els[root] && W.els[root].deref()) : document.body;
  if (top) walk(top, 0);
  return {lines, last: n};
}""" % DESCRIBE

AT_POINT = r"""([x, y]) => { let e = document.elementFromPoint(x, y);
  while (e && e.shadowRoot) { const i = e.shadowRoot.elementFromPoint(x, y); if (!i || i === e) break; e = i; } return e; }"""
FOCUSED = r"""() => { let e = document.activeElement; while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement; return e; }"""
SUBMITTER = r"""(el) => el.form ? el.form.querySelector('[type=submit],button:not([type])') : null"""
ASKS_SIGN_IN = r"""() => [...document.querySelectorAll('input[type=password],input[autocomplete=one-time-code]')]
  .some(e => e.getClientRects().length && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true})))"""
# The box or button a sign-in needs next. Says what kind it is and never what is in it.
SIGN_IN_NEXT = r"""(want) => {
  const seen = e => e.getClientRects().length && !e.disabled && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true, opacityProperty: true}));
  const about = e => [e.name, e.id, e.placeholder, e.getAttribute('aria-label'), e.autocomplete, ...(e.labels ? [...e.labels].map(l => l.innerText) : [])].join(' ');
  const kind = e => {
    const type = (e.getAttribute('type') || 'text').toLowerCase();
    if (type === 'password') return /otp|one.?time|\bpin\b|code/i.test(about(e)) ? 'code' : 'password';
    if (!['text', 'email', 'tel', 'number'].includes(type)) return '';
    if (/one-time-code|otp|one.?time|verification|authenticator|security code|passcode|\b(code|token|mfa|2fa)\b/i.test(about(e))) return 'code';
    return type === 'email' || /user|e-?mail|log.?in|account|\bphone\b/i.test(about(e)) ? 'name' : '';
  };
  const boxes = [...document.querySelectorAll('input')].filter(seen).map(e => [e, kind(e)]).filter(([, k]) => k);
  if (!boxes.length) return want ? null : '';
  let next = boxes.find(([e]) => !e.value || e === document.activeElement);
  if (!next) {
    const words = b => (b.innerText || b.value || '').trim(), root = boxes[boxes.length - 1][0].form || document;
    const buttons = [...root.querySelectorAll('button,input[type=submit],[role=button]')].filter(seen);
    const go = buttons.find(b => /^(sign ?in|log ?in|log ?on|next|continue|verify|submit)$/i.test(words(b))) || buttons.find(b => b.type === 'submit');
    next = go ? [go, 'press:' + words(go).slice(0, 40)] : [null, ''];
  }
  return want ? next[0] : next[1];
}"""
# Labels only, for working out a sign-in that is stuck. Values of boxes are left out.
SIGN_IN_LABELS = r"""() => {
  const seen = e => e.getClientRects().length && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true, opacityProperty: true}));
  const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 160);
  const all = (q, read) => [...new Set([...document.querySelectorAll(q)].filter(seen).map(e => clean(read(e))).filter(Boolean))].slice(0, 20);
  return {headings: all('h1,h2,h3,[role=heading]', e => e.innerText),
    boxes: all('input:not([type=hidden]):not([type=submit]):not([type=button]),select', e => (e.labels && e.labels[0] && e.labels[0].innerText) || e.getAttribute('aria-label') || e.placeholder || e.name),
    buttons: all('button,a,[role=button],input[type=submit]', e => e.tagName === 'INPUT' ? e.value : e.innerText || e.getAttribute('aria-label')),
    messages: all('[role=alert],[aria-live=assertive],.error,.alert,.validation-summary-errors,[class*=error i]', e => e.innerText)};
}"""
OUTLINE = r"""(el, words) => {
  const old = document.getElementById('winston-outline');
  if (old) old.remove();
  const r = el.getBoundingClientRect(), box = document.createElement('div'), tag = document.createElement('div');
  box.id = 'winston-outline';
  box.setAttribute('aria-hidden', 'true');
  Object.assign(box.style, {position: 'fixed', left: r.left - 7 + 'px', top: r.top - 7 + 'px', width: r.width + 14 + 'px', height: r.height + 14 + 'px',
    boxSizing: 'border-box', border: '4px solid #c26a35', borderRadius: '10px', pointerEvents: 'none', zIndex: '2147483647', boxShadow: '0 0 0 2px #fff'});
  Object.assign(tag.style, {position: 'absolute', left: '-4px', [r.top > 44 ? 'bottom' : 'top']: '100%', margin: '5px 0', padding: '4px 11px', whiteSpace: 'nowrap',
    background: '#1b2d3a', color: '#fff', font: '600 15px "Segoe UI", sans-serif', borderRadius: '7px'});
  tag.textContent = words;
  box.append(tag);
  document.documentElement.append(box);
  if (!window.__winstonClear) {          // it points at a place, so it goes as soon as the page moves under it
    window.__winstonClear = () => { const b = document.getElementById('winston-outline'); if (b) b.remove(); };
    for (const what of ['click', 'scroll', 'resize']) addEventListener(what, window.__winstonClear, true);
  }
}"""
CLEAR_OUTLINE = "() => { const b = document.getElementById('winston-outline'); if (b) b.remove(); }"
HUMAN_CHECK = r"""() => [...document.querySelectorAll('iframe')].some(f => /challenge/i.test((f.title || '') + ' ' + f.src) && /captcha|turnstile|challenges\.cloudflare/i.test(f.src + ' ' + f.title)
  && f.getBoundingClientRect().height > 60 && (!f.checkVisibility || f.checkVisibility({visibilityProperty: true, opacityProperty: true})))"""


def risk(info: dict) -> str:
    """'never' (the user presses it), 'change' (only a route step that allows it) or '' (free to press)."""
    if info.get("field"):
        return ""
    words = info.get("words") or info.get("name") or ""
    if NEVER.search(words):
        return "never"
    if info.get("link"):           # a real link only opens another page
        return ""
    if CHANGE.search(words):
        return "change"
    if not words.strip() and (info.get("submit") or ICON_RISK.search(info.get("icons") or "")):
        return "change"            # an unnamed button is not pressed on a guess
    return ""


# ---- sites
@dataclass(frozen=True)
class Site:
    key: str
    label: str
    url: str
    hosts: tuple
    new: bool = False          # an address from a request, not one that was set up: a sign-in page anywhere else ends it

    def allows(self, url: str) -> bool:
        parts = urlsplit(url)
        host = (parts.hostname or "").casefold()
        local = host in ("127.0.0.1", "localhost")
        return (parts.scheme == "https" or (parts.scheme == "http" and local)) and not parts.username and any(
            host == h or host.endswith("." + h) for h in self.hosts)


def find_site(name: str, configured: dict | None = None) -> Site:
    wanted = " ".join(str(name or "").split()).casefold()
    known = {**SITES, **(configured or {})}
    for key, row in known.items():
        names = {key, str(row.get("label", "")), *row.get("names", [])}
        if wanted and wanted in {n.casefold() for n in names}:
            site = Site(key, row.get("label") or key, row["url"], tuple(h.casefold() for h in row["hosts"]))
            if not site.allows(site.url):
                raise BrowserProblem(f"The saved address for {site.label} is not a safe one. Check it in Winston's settings.")
            return site
    raise BrowserProblem("I can only work on websites that have been set up: "
                         + ", ".join(row.get("label") or key for key, row in known.items()) + ".")


def new_site(address: str) -> Site:
    """A website nobody set up, for a task he has just approved with his finger. Only plain, public https, and only that website."""
    parts = urlsplit(str(address or ""))
    host = (parts.hostname or "").casefold()
    if parts.scheme != "https" or parts.username or parts.port not in (None, 443) or "xn--" in host or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}", host) \
            or host.endswith((".local", ".internal", ".lan", ".home", ".ts.net", ".localhost")):
        raise BrowserProblem("That isn't a website address I can use.")
    return Site(re.sub(r"\W+", "-", host), host, f"https://{host}{parts.path or '/'}", (host.removeprefix("www."),), True)


# ---- starting Chrome
def chrome_path() -> str:
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        path = Path(os.environ.get(base, "")) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if os.environ.get(base) and path.is_file():
            return str(path)
    raise BrowserProblem("Google Chrome isn't installed on this PC.")


def _address(profile: Path) -> str:
    try:
        port, path = (profile / "DevToolsActivePort").read_text(encoding="utf-8").splitlines()[:2]
        return f"ws://127.0.0.1:{int(port)}{path}"
    except (OSError, ValueError):
        return ""


def _connect(playwright, profile: Path, headless: bool):
    """Take hold of Winston's Chrome if it is open, or open it."""
    if address := _address(profile):
        try:
            return playwright.chromium.connect_over_cdp(address, timeout=4000)
        except Exception:  # left over from a closed window
            (profile / "DevToolsActivePort").unlink(missing_ok=True)
    args = [chrome_path(), f"--user-data-dir={profile}", "--remote-debugging-port=0", "--no-first-run",
            "--no-default-browser-check", "--start-maximized"]
    if headless:
        args += ["--headless=new", "--window-size=1280,860"]
    subprocess.Popen(args + ["about:blank"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    end = time.time() + 20
    while time.time() < end:
        if address := _address(profile):
            try:
                return playwright.chromium.connect_over_cdp(address, timeout=5000)
            except Exception:
                pass
        time.sleep(0.2)
    raise BrowserProblem("Winston's browser window didn't open. Close any Winston browser window and try again.")


class Browser:
    """One job's hold on the window. `tick` runs often and may raise to stop the job; `say` tells the user."""

    def __init__(self, site: Site, *, tick=lambda: None, say=lambda text: None, profile: Path | None = None,
                 headless: bool = False, beat: float = BEAT, sign_in_seconds: float = SIGN_IN_SECONDS, advise=None):
        self.site, self.tick, self.say, self.advise = site, tick, say, advise
        self.profile = Path(profile or paths.browser_profile_dir())
        self.headless, self.beat, self.sign_in_seconds = headless, beat, sign_in_seconds
        self.page = None
        self.notes = []            # pop-up messages the page showed
        self._last_ref = 0

    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise BrowserProblem("The browser component isn't installed with this Winston.") from None
        self._playwright = sync_playwright().start()
        try:
            self.browser = _connect(self._playwright, self.profile, self.headless)
            self.context = self.browser.contexts[0]
            self.context.set_default_timeout(8000)
            pages = self.context.pages
            self.page = (next((p for p in pages if self.site.allows(p.url)), None)
                         or next((p for p in pages if p.url in ("about:blank", "chrome://newtab/")), None)
                         or self.context.new_page())
            for page in self.context.pages:
                page.on("dialog", self._dialog)
            self.context.on("page", self._opened)
            self.page.bring_to_front()
        except BaseException:
            self._playwright.stop()
            raise
        return self

    def __exit__(self, *_exc):
        self._playwright.stop()    # lets go of Chrome; the window and its page stay open

    def _opened(self, page):
        page.on("dialog", self._dialog)
        self.page = page           # a link that opens a new tab carries the work with it

    def _dialog(self, dialog):
        """A yes/no pop-up is a decision, so it is never accepted for the user."""
        self.notes.append(dialog.message[:300])
        dialog.accept() if dialog.type == "alert" else dialog.dismiss()

    # ---- keeping to the rules
    def settle(self):
        """Wait for the page to finish what the last action started, then check it is still a page we may use."""
        self.page.wait_for_timeout(self.beat * 1000)
        if self.page.is_closed():
            self.page = self.context.pages[-1] if self.context.pages else self.context.new_page()
        for state, limit in (("domcontentloaded", 15000), ("networkidle", 2500)):
            try:
                self.page.wait_for_load_state(state, timeout=limit)
            except Exception:
                pass
        self.tick()
        self.check()

    def check(self):
        url = self.page.url
        if url not in ("about:blank", "") and not self.site.allows(url):
            where = urlsplit(url).hostname or "another page"
            if not sign_in_host(url) and (self.site.new or not self._in_frames(ASKS_SIGN_IN)):   # a sign-in may live on another address; the user is there anyway
                raise BrowserProblem(f"That led away from {self.site.label} to {where}, so I stopped.")
        if self._in_frames(HUMAN_CHECK):
            raise HandOver(f"{self.site.label} wants to check that a person is there. Please answer it, then ask me again.")
        if self.asks_sign_in():
            self.wait_for_sign_in()

    def _in_frames(self, script) -> bool:
        for frame in self.page.frames:
            try:
                if frame.evaluate(script):
                    return True
            except Exception:      # a frame that is loading or gone
                continue
        return False

    def asks_sign_in(self) -> bool:
        return (sign_in_host(self.page.url) or bool(SIGN_IN_PATH.search(urlsplit(self.page.url).path + "/"))
                or self._in_frames(ASKS_SIGN_IN))

    def wait_for_sign_in(self):
        """He signs in himself. Winston shows him where, one box at a time, and asks for advice if it gets stuck."""
        self.page.bring_to_front()
        end, clear, stage, since, asked = time.time() + self.sign_in_seconds, 0, None, time.time(), 0
        while time.time() < end:
            now = self._sign_in_stage()
            if now != stage:
                words = self._sign_in_words(now[0])
                self.say(words if stage else f"Please sign in to {self.site.label}. I don't see what you type. {words}".strip())
                stage, since = now, time.time()
            if now[0]:
                self._outline_next(now[0])
            # A page with no box at all, such as "Stay signed in?", needs explaining sooner.
            if self.advise and asked < MOST_ADVICE and time.time() - since > (STUCK_SECONDS if now[0] or asked else STUCK_SECONDS / 4):
                asked, since = asked + 1, time.time()
                self._show_advice()
            self.page.wait_for_timeout(500)
            self.tick()
            clear = 0 if self.asks_sign_in() or not self.site.allows(self.page.url) else clear + 1
            if clear == 1:
                self.unpoint()
            if clear >= 3:         # stayed clear, so not just a page change between password and code
                self.say("Signed in. Carrying on.")
                return
        raise BrowserProblem(f"Nobody signed in to {self.site.label}, so I stopped. Ask me again when you're ready.")

    def _sign_in_stage(self) -> tuple:
        """(what comes next, which website). A change in either is worth saying something about."""
        kind = ""
        for frame in self.page.frames:
            try:
                kind = kind or frame.evaluate(SIGN_IN_NEXT, False)
            except Exception:
                continue
        return kind, urlsplit(self.page.url).hostname or ""

    def _sign_in_words(self, kind: str) -> str:
        if kind.startswith("press:"):
            return f"Now press “{kind[6:]}”." if kind[6:] else "Now press the button I've outlined."
        return {"name": "Type your email address or username in the box I've outlined.",
                "password": "Type your password in the box I've outlined, then sign in.",
                "code": "It wants a code. Look for it in a text message, an email or the authenticator app on your phone, and "
                        "type it in the box I've outlined. Never read that code to anyone who phones you."}.get(kind, "")

    def _outline_next(self, kind: str):
        for frame in self.page.frames:
            try:
                element = frame.evaluate_handle(SIGN_IN_NEXT, True).as_element()
                if element:
                    element.evaluate(OUTLINE, "Press here" if kind.startswith("press:") else "Type here")
                    return
            except Exception:
                continue

    def _show_advice(self):
        """The sign-in isn't moving. Only the labels on the page are given away, never what he typed."""
        page = {"address": urlsplit(self.page.url).hostname or ""}
        for frame in self.page.frames:
            try:
                for key, found in frame.evaluate(SIGN_IN_LABELS).items():
                    page[key] = (page.get(key) or []) + found
            except Exception:
                continue
        advice = self.advise(self.site.label, page) or {}
        if advice.get("say"):
            self.say(advice["say"])
        if name := advice.get("outline"):
            for frame in self.page.frames:
                for role in ("button", "link", "textbox"):
                    try:
                        found = [h for h in frame.get_by_role(role, name=name, exact=True).element_handles() if h.is_visible()]
                        if len(found) == 1:
                            return self.point(found[0], "Type here" if role == "textbox" else "Press here")
                    except Exception:
                        continue

    def point(self, element, words: str = "Press here"):
        """Outline one thing on the page. It is only drawn; it can't be clicked and changes nothing."""
        try:
            element.scroll_into_view_if_needed(timeout=2000)
            element.evaluate(OUTLINE, words)
        except Exception:          # showing him where is a courtesy, never a reason to fail
            pass

    def unpoint(self):
        for frame in self.page.frames:
            try:
                frame.evaluate(CLEAR_OUTLINE)
            except Exception:
                continue

    def guard(self, info: dict, allow: bool = False):
        level = risk(info)
        if level == "never" or (level == "change" and not allow):
            label = info.get("name") or "the button I've stopped at"
            raise HandOver(f"I've got it ready. Please check the page and press “{label}” yourself.")

    # ---- actions
    def open(self, url: str = ""):
        target = urljoin(self.site.url, url or "")
        if not self.site.allows(target):
            raise BrowserProblem(f"That address isn't part of {self.site.label}.")
        for attempt in range(2):
            try:
                self.page.goto(target, wait_until="domcontentloaded", timeout=30000)
            except Exception as exc:
                raise BrowserProblem(f"{self.site.label} didn't open: {str(exc).splitlines()[0][:160]}") from None
            asked = self.asks_sign_in()
            self.settle()
            if not (asked and attempt == 0 and url and not SIGN_IN_PATH.search(urlsplit(target).path + "/")
                    and urlsplit(self.page.url).path != urlsplit(target).path):
                return

    def describe(self, element) -> dict:
        return element.evaluate(DESCRIBE)

    def click(self, element, allow: bool = False, **options) -> dict:
        info = self.describe(element)
        try:
            self.guard(info, allow)
        except HandOver:
            self.point(element)    # the last press is his, so show him which button it is
            raise
        element.click(timeout=8000, **options)
        self.settle()
        return info

    def fill(self, element, value) -> dict:
        info = self.describe(element)
        if info["password"]:
            raise BrowserProblem("I never type passwords.")
        if not info["editable"]:
            raise StepFailed(f"“{info['name']}” isn't something that can be filled in.")
        if info["type"] in ("checkbox", "radio"):
            element.set_checked(value if isinstance(value, bool) else str(value).casefold() in ("true", "yes", "on", "1"))
        elif info["tag"] == "select":
            try:
                element.select_option(label=str(value), timeout=3000)
            except Exception:
                element.select_option(value=str(value), timeout=3000)
        else:
            element.fill(str(value))
        self.settle()
        return info

    def press(self, key: str, times: int = 1, allow: bool = False):
        for one in key.split():
            parts = [p.casefold() for p in one.split("+")]
            if len(parts) > 1 and not (parts[:-1] == ["shift"] or one.casefold() in ("ctrl+a", "control+a", "ctrl+c", "control+c")):
                raise BrowserProblem(f"I don't use the shortcut {one} on websites.")
            if parts[-1] in ("enter", "return", "space"):
                self._guard_enter(allow)
            names = {"return": "Enter", "enter": "Enter", "space": "Space", "esc": "Escape", "ctrl": "Control"}
            chord = "+".join(names.get(p, p if len(p) == 1 else p[0].upper() + p[1:]) for p in parts)
            chord = re.sub(r"Arrow(\w)|Page(\w)", lambda m: m[0][:-1] + m[0][-1].upper(), chord)
            chord = {"Up": "ArrowUp", "Down": "ArrowDown", "Left": "ArrowLeft", "Right": "ArrowRight"}.get(chord, chord)
            for _ in range(max(1, min(int(times), 50))):
                self.page.keyboard.press(chord)
        self.settle()

    def _guard_enter(self, allow):
        """Enter presses whatever has the focus, or the form's own button."""
        element = self.focused()
        if element is None:
            return
        info = self.describe(element)
        self.guard(info, allow)
        if info["field"] and info["tag"] != "textarea":
            button = element.evaluate_handle(SUBMITTER).as_element()
            if button:
                self.guard(self.describe(button), allow)

    def type(self, text: str) -> dict:
        element = self.focused()
        info = self.describe(element) if element else {}
        if not info.get("editable"):
            raise StepFailed("Nothing that can be typed in has the focus. Click the field first.")
        if info["password"]:
            raise BrowserProblem("I never type passwords.")
        if "\n" in text and info["tag"] != "textarea":
            raise StepFailed("Leave Enter out of the text and press it separately.")
        self.page.keyboard.type(text)
        self.settle()
        return info

    # ---- finding things
    def focused(self):
        return self._through_frames(lambda frame, point: frame.evaluate_handle(FOCUSED), None)

    def at(self, x: float, y: float):
        return self._through_frames(lambda frame, point: frame.evaluate_handle(AT_POINT, list(point)), (x, y))

    def _through_frames(self, get, point):
        frame = self.page.main_frame
        for _ in range(6):
            element = get(frame, point).as_element()
            inner = element.content_frame() if element else None
            if inner is None:
                return element
            if point is not None:
                left, top = element.evaluate("e => { const r = e.getBoundingClientRect(); return [r.left + e.clientLeft, r.top + e.clientTop]; }")
                point = (point[0] - left, point[1] - top)
            frame = inner
        return None

    def locate(self, step: dict, seconds: float = FIND_SECONDS):
        """The one visible element a saved step means. None, or several alike, is a failed step, not a guess."""
        name = str(step.get("name") or "")
        end = time.time() + seconds
        while True:
            for exact in (True, False):
                found = []
                for frame in self.page.frames:
                    try:
                        if step.get("role"):
                            query = frame.get_by_role(step["role"], name=name, exact=exact)
                        elif step.get("label") or not name:
                            query = frame.get_by_label(str(step.get("label") or ""), exact=exact)
                        else:
                            query = frame.get_by_text(name, exact=exact)
                        found += [h for h in query.element_handles() if h.is_visible()]
                    except Exception:
                        continue
                if len(found) == 1:
                    return found[0]
                if len(found) > 1:
                    if exact:
                        break      # looser matching can only find more
            if time.time() >= end:
                what = name or step.get("label") or step.get("role")
                raise StepFailed(f"There are {len(found)} things called “{what}” on this page." if len(found) > 1
                                 else f"I can't find “{what}” on this page.")
            self.page.wait_for_timeout(250)
            self.tick()

    def ref(self, ref: str):
        for frame in self.page.frames:
            try:
                element = frame.evaluate_handle("r => { const e = window.__winston && window.__winston.els[r]; const n = e && e.deref(); return n && n.isConnected ? n : null; }", ref).as_element()
            except Exception:
                continue
            if element:
                return element
        raise StepFailed(f"{ref} is stale or not found on the current page. Re-read the page to get fresh references.")

    def read(self, filter: str = "", root: str = "") -> str:
        self.unpoint()
        lines = []
        for frame in self.page.frames:
            try:
                out = frame.evaluate(READ, {"start": self._last_ref, "filter": filter, "root": root})
            except Exception:
                continue
            self._last_ref = max(self._last_ref, out["last"])
            if out["lines"] and frame is not self.page.main_frame:
                lines.append("(embedded frame)")
            lines += out["lines"]
        return "\n".join(lines)[:40000] or "(nothing visible)"

    def text(self) -> str:
        self.unpoint()
        parts = []
        for frame in self.page.frames:
            try:
                parts.append(frame.evaluate("() => document.body ? document.body.innerText : ''"))
            except Exception:
                continue
        return re.sub(r"\n\s*\n+", "\n", "\n".join(parts)).strip()

    def expect(self, text: str, seconds: float = FIND_SECONDS):
        wanted, end = " ".join(text.split()).casefold(), time.time() + seconds
        while wanted not in " ".join(self.text().split()).casefold():
            if time.time() >= end:
                raise StepFailed(f"I expected to see “{text}” on this page and don't.")
            self.page.wait_for_timeout(250)
            self.tick()
