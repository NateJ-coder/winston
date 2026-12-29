// The calm Today screen. Opened by Winston it is live: his own list, his appointments and Winston's work, from
// Winston/winston/day.py. Opened any other way (or with ?preview) it shows invented days and saves nothing.
const $ = id => document.getElementById(id);
const AT_ONCE = 3;                                  // never more than this on Today
const CLOCK = { morning: "08:00", day: "11:00", evening: "17:00" };
const PREVIEW = new URLSearchParams(location.search).has("preview");      // index.html?preview shows the switches
const TOKEN = new URLSearchParams(location.hash.slice(1)).get("t") || sessionStorage.getItem("winston-token");
const LIVE = Boolean(TOKEN) && TOKEN !== "fixture" && location.protocol === "http:" && !PREVIEW;
let name = "Craige";
try { name = JSON.parse(localStorage.getItem("winston.welcome"))?.settings?.name || name; } catch { /* walkthrough not done */ }

let day, dayName, moment, page, scene, card, open, done, later, plan, quiet, urgent, emergency, note;
let opened = null, folds = new Set();               // the item being read, and the open groups on a list page
const typed = {};                                   // half-typed answers, kept while the page redraws
let seen = "", saving = Promise.resolve(), lost = 0, search = { query: "", files: null, note: "", insteadOf: "" }, fixing = null, offer = null;

async function api(what, body = {}) {
  const response = await fetch("/api/" + what, { method: "POST", headers: { "Content-Type": "application/json", "X-Winston-Token": TOKEN }, body: JSON.stringify(body) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.error) throw new Error(data.error || "That didn't work. Please try again.");
  return data;
}
/** Remembered on this PC, for things like "Not now". */
const keep = { get: key => { try { return localStorage.getItem("winston.day." + key); } catch { return null; } },
  set: (key, value) => { try { localStorage.setItem("winston.day." + key, value); } catch { /* fine */ } } };

// ---------------------------------------------------------------- small helpers
function h(tag, props, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.flat(Infinity).filter(child => child !== null && child !== undefined && child !== false));
  return node;
}
const button = (text, onclick, className = "") => h("button", { type: "button", onclick, className }, text);
const heading = text => h("h1", { tabIndex: -1 }, text);
const words = ["No", "One", "Two", "Three"];
const count = (n, one, many = one + "s") => `${words[n] || n} ${n === 1 ? one : many}`;
const clock = () => LIVE ? day.now : CLOCK[moment];
const hello = part => `Good ${part}${name ? ", " + name : ""}.`;
/** What Winston does about it. `about` is the reason: the same one never moves him twice. See gestures.js.
 *  Until he has loaded, what happens is kept for him in winstonMoods. */
window.winstonMoods = [];
const tellWinston = detail => window.winstonMoods ? window.winstonMoods.push(detail) : document.dispatchEvent(new CustomEvent("winston:mood", { detail }));
function mood(to, about = "") {
  // Coming back to this page is not a new hello, or a new cup of tea.
  if (LIVE && to === "greet") { if (keep.get("bow") === about) return; keep.set("bow", about); }
  if (LIVE && to === "tea") { if (day.working || Date.now() - keep.get("tea") < 45 * 60e3) return; keep.set("tea", Date.now()); }
  tellWinston({ to, about: String(about) });
}
/** He thinks, or works, until it's over. */
const during = (to, on) => tellWinston({ to, on: Boolean(on) });
let puzzles = 0;
async function thinking(work) {
  if (++puzzles === 1) during("think", true);
  try { return await work; } finally { if (--puzzles === 0) during("think", false); }
}

// ---------------------------------------------------------------- what is left
const all = () => [...day.brief.first, ...day.brief.more];
const left = () => all().filter(item => !done.has(item.id) && !later.has(item.id));
const serious = item => item.level === "urgent" || item.level === "high";
const planned = () => left().filter(item => plan.has(item.id));
const daysTo = date => Math.round((Date.parse(date) - Date.parse(day.brief.date)) / 864e5);
const nextEvent = () => day.events.find(e => e.day === 0 && e.at > clock());
/** Winston's own questions come before everything: he can't carry on without an answer. */
const needs = () => LIVE ? [...day.questions.map(q => ({ ...q, ask: "question", title: q.question })), ...day.approvals.map(a => ({ ...a, ask: "approval" })), ...(day.update ? [{ ...day.update, ask: "update" }] : [])] : [];

/** The two strongest reasons, as a person would say them. */
function why(item) {
  const say = reason => reason
    .replace(/^due /, "it's due ").replace(/^overdue by (\d+) (days?)$/, "it's $1 $2 overdue")
    .replace(/^legal risk.*/, "it's a legal matter").replace(/^money involved.*/, "there's money involved")
    .replace(/^safety or essential service.*/, "someone may need help now").replace(/^waiting (\d+) (days?)$/, "it's been waiting $1 $2")
    .replace(/^waiting on /, "you're waiting on ").replace(/^asked by (.*)/, "$1 asked").replace(/^your rule for .*/, "you said it matters");
  const reasons = [...item.why].sort((a, b) => b.points - a.points).slice(0, 2).map(w => say(w.reason));
  if (!reasons.length) return "There's no rush.";
  const text = reasons.join(", and ");
  return text[0].toUpperCase() + text.slice(1) + ".";
}
function due(item) {
  if (item.status === "waiting") return "Waiting on " + item.waiting_on;
  if (!item.due_at) return "No date";
  const n = daysTo(item.due_at);
  return n < 0 ? `${-n} day${n === -1 ? "" : "s"} overdue` : n === 0 ? "Today" : n === 1 ? "Tomorrow"
    : new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(item.due_at));
}
function dueSentence(item) {
  if (!item.due_at) return "It has no date.";
  const when = due({ ...item, status: "open" });
  return when.endsWith("overdue") ? `It's ${when}.` : `It's due ${when === "Today" || when === "Tomorrow" ? when.toLowerCase() : "on " + when}.`;
}
/** "6 more today, and 24 can wait." Honest about today, quiet about the rest. */
function remaining(shown) {
  const today = planned().length - shown, rest = left().length - planned().length;
  const parts = [today > 0 && `${today} more for today`, rest > 0 && `${rest} can wait`].filter(Boolean);
  return parts.join(", and ");
}

// ---------------------------------------------------------------- changes, always with Undo
function tell(text, undo) {
  clearTimeout(note);
  $("note").firstElementChild.textContent = text;
  $("note").lastElementChild.hidden = !undo;
  $("note").lastElementChild.onclick = () => { hush(); undo(); draw(true); };
  $("note").classList.add("show");
  note = setTimeout(hush, 8000);
}
function hush() { clearTimeout(note); $("note").classList.remove("show"); }
function finish(item, set, text, call, uncall) {
  const at = card;
  set.add(item.id);
  open = opened = null;
  draw(true);
  tell(text, () => { set.delete(item.id); card = at; save(uncall, { id: item.id }); });
  save(call, { id: item.id });
}
/** Changes are saved one after the other, so Undo can never overtake what it undoes. */
function save(what, body) {
  if (!LIVE) return Promise.resolve();
  saving = saving.then(() => api(what, body)).catch(error => tell(error.message)).then(() => load(true));
  return saving;
}
const markDone = item => finish(item, done, "Done. That's off your list.", "day-done", "day-undo");
const markLater = item => finish(item, later, item.due_at && daysTo(item.due_at) <= 0 ? "Moved to tomorrow. It was due by today." : "Moved to tomorrow.", "day-later", "day-now");

function itemActions(item, first) {
  const more = button(open === item.id ? "Show less" : "Tell me more", () => { open = open === item.id ? null : item.id; draw(); $("more").focus(); }, "plain");
  more.id = "more";
  more.setAttribute("aria-expanded", open === item.id);
  return [h("div", { className: "actions" }, first, button("Done", () => markDone(item), first ? "" : "main"), button("Later", () => markLater(item)), more),
    open === item.id && detail(item)];
}
const detail = item => h("p", { className: "detail" }, `${item.asked_by ? item.asked_by + " asked" : "Added"} on ${longDate(item.asked_at.slice(0, 10))}.${/^It's (due|\d+ days? overdue)/.test(why(item)) ? "" : " " + dueSentence(item)}`);
const longDate = date => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(date));

/** Every topic sits in its own block. The main one is tinted. */
const block = (...children) => h("section", { className: "block" }, ...children);
const mainBlock = (...children) => h("section", { className: "block first" }, ...children);

/** A row that opens something. The title comes first, then when it is due. */
function openRow(text, when, onclick, id) {
  const b = h("button", { type: "button", className: "open", onclick }, h("span", {}, text), h("small", {}, when));
  if (id) b.dataset.item = id;
  return b;
}
/** Urgent items say so in words, not only in colour. */
const flag = item => item.level === "urgent" && h("span", { className: "flag" }, "Urgent");
function openItem(item) {
  const row = openRow(item.text, due(item), () => { opened = item; hush(); draw(true); scrollTo(0, 0); }, item.id);
  if (flag(item)) row.firstChild.prepend(flag(item), " ");
  return row;
}

/** One item by itself, with a plain way back to where he came from. */
function reading(item) {
  const back = () => { opened = null; draw(); document.querySelector(`[data-item="${item.id}"]`)?.focus(); };
  return [button(`Back to ${page === "today" ? "Today" : "Tasks"}`, back, "back"), mainBlock(flag(item) && h("p", { className: "lead" }, flag(item)), heading(item.text), h("p", { className: "why" }, item.status === "waiting" ? `You're waiting on ${item.waiting_on}.` : why(item)),
    item.status !== "waiting" && h("div", { className: "actions" }, button("Done", () => markDone(item), "main"), button("Later", () => markLater(item))),
    LIVE && item.status === "waiting" && h("div", { className: "actions" }, button("Done", () => markDone(item), "main"), button("It's back with me", () => change("day-undo", item, {}, "Back on your list."))),
    detail(item)), LIVE && changes(item)];
}
function change(what, item, body, text) {
  opened = null;
  save(what, { id: item.id, ...body }).then(() => { draw(true); tell(text); });
}
/** The few things he may want to change about a task. */
function changes(item) {
  const date = h("input", { type: "date", value: item.due_at || "", onchange: () => change("day-due", item, { due: date.value }, date.value ? "Date changed." : "It has no date now.") });
  const who = h("input", { type: "text", maxLength: 60, placeholder: "For example, the plumber" });
  return block(h("div", { className: "field" }, h("label", {}, "Due", date)),
    item.status !== "waiting" && h("form", { className: "field", onsubmit: event => { event.preventDefault();
      if (who.value.trim()) change("day-wait", item, { who: who.value }, `Waiting on ${who.value.trim()}. I've taken it off today.`); else who.focus(); } },
      h("label", {}, "I'm waiting on", who), h("button", {}, "Save")),
    button("Take it off my list", () => { opened = null; finish(item, done, "Taken off your list.", "day-remove", "day-undo"); }, "link"));
}

// ---------------------------------------------------------------- what Winston needs from him
function needBlock(need) {
  mood("present", need.id);
  const send = async (what, body, text, pressed) => {
    pressed.disabled = true;
    try { const reply = await api(what, body); tell(reply.message || text); delete typed[need.id]; } catch (error) { tell(error.message); }
    await load(true);
  };
  if (need.ask === "question") {
    const answer = h("textarea", { rows: 2, maxLength: 1000, value: typed[need.id] || "", placeholder: "Type your answer", oninput: () => { typed[need.id] = answer.value; } });
    answer.setAttribute("aria-label", "Your answer");
    const go = button("Send", () => answer.value.trim() ? send("troubleshoot-reply", { job_id: need.id, reply: answer.value }, "Sent.", go) : answer.focus(), "main");
    const stop = button("Stop looking into it", () => send("troubleshoot-reply", { job_id: need.id, action: "cancel" }, "Stopped.", stop));
    return mainBlock(h("p", { className: "lead" }, `About: ${need.symptom || "the problem you told me about"}`), heading(need.title), answer, h("div", { className: "actions" }, go, stop));
  }
  if (need.ask === "update") {
    const pick = (label, choice, said, look) => { const b = button(label, () => send("update-answer", { choice }, said, b), look); return b; };
    return mainBlock(h("p", { className: "lead" }, "From Nate"), heading(need.title), h("p", { className: "why" }, need.about),
      h("div", { className: "actions" }, pick(need.yes, "now", "Thank you. I'll be back in about two minutes.", "main"),
        pick(need.later, "tonight", "All right. I'll do it this evening."), pick(need.no, "no", "All right, not now.")));
  }
  const yes = button(need.yes || "Yes, go ahead", () => send("approval-confirm", { approval_id: need.id }, need.yes ? "Thank you. It's going now." : "Thank you. I'm on it.", yes), "main");
  const no = button(need.no || "No", () => send("approval-decline", { approval_id: need.id }, "All right, I won't.", no));
  yes.disabled = need.state === "confirming";
  return mainBlock(h("p", { className: "lead" }, "I need your OK"), heading(need.title), need.about && h("p", { className: "why" }, need.about),
    need.rows.length > 0 && h("dl", { className: "facts" }, need.rows.map(([term, text]) => h("div", {}, h("dt", {}, term), h("dd", {}, text)))),
    h("div", { className: "actions" }, yes, no),
    h("details", { className: "exact" }, h("summary", {}, "Exactly what was asked"), h("pre", {}, `${need.exact}\n\n${need.request}`)));
}
/** What Winston is doing and has done, as one line each. */
function winstonBars() {
  if (!LIVE) return [];
  const today = day.jobs.filter(j => j.at >= day.midnight), good = today.filter(j => j.state === "ok").length, bad = today.filter(j => j.state === "attention").length;
  const parts = [good && `${good} finished`, bad && `${bad} to look at`].filter(Boolean).join(", ");
  return [(day.working || parts) && h("section", { className: "block bar" }, h("h2", {}, "Winston's work"),
    openRow(day.working ? day.working.title : "Today", day.working ? "Busy now" : parts, () => go("work")))];
}

// ---------------------------------------------------------------- Today
const scenes = {
  /** The morning briefing: hello, each main item by itself, then the day. */
  brief() {
    if (card === 0) mood("greet", "morning " + day.brief.date); else mood("present", "brief " + day.brief.date);     // a bow, then the list
    const items = all().filter(item => plan.has(item.id)).slice(0, AT_ONCE);
    while (card > 0 && card <= items.length && (done.has(items[card - 1].id) || later.has(items[card - 1].id))) card += 1;
    const go = () => { card += 1; open = null; draw(true); }, start = () => { scene = "home"; keep.set("brief", day.brief.date); draw(true); };
    if (card === 0) {
      const events = day.events.filter(e => e.day === 0), n = items.filter(i => !done.has(i.id) && !later.has(i.id)).length;
      return [mainBlock(h("p", { className: "lead" }, hello("morning")),
        heading(n ? `${count(n, "thing")} to start with today` : "Nothing needs you today"),
        h("p", { className: "why" }, !events.length ? unread() || "Your calendar is clear."
          : `You have ${count(events.length, "appointment").toLowerCase()}${events.length > 1 ? ". First" : ""}: ${events[0].text} at ${events[0].at}.`),
        h("div", { className: "actions" }, n ? [button(n > 1 ? "Go through them" : "Show me", go, "main"), button("Skip for now", start)] : button("Start my day", start, "main")))];
    }
    if (card <= items.length) {
      const item = items[card - 1];
      return [mainBlock(h("p", { className: "lead" }, `${card} of ${items.length} `, flag(item)), heading(item.text), h("p", { className: "why" }, why(item)), itemActions(item, button("Next", go, "main")))];
    }
    const rest = remaining(Math.min(planned().length, AT_ONCE));
    return [mainBlock(h("p", { className: "lead" }, "That's your briefing."), heading("You're ready to start"),
      h("p", { className: "why" }, rest ? `${rest}. I'll keep track.` : "There's nothing else on your list."),
      h("div", { className: "actions" }, button("Start my day", start, "main")))];
  },

  home() {
    const [need, ...others] = needs();
    if (need) {
      const list = planned().slice(0, AT_ONCE), next = nextEvent(), more = remaining(list.length);
      return [needBlock(need), others.length > 0 && h("p", { className: "why" }, `${count(others.length, "more question")} after this.`),
        list.length > 0 && block(h("h2", {}, "Then your day"), h("ul", { className: "list" }, list.map(item => h("li", {}, openItem(item))))),
        next && h("section", { className: "block bar" }, h("h2", {}, "Next appointment"), openRow(next.text, next.at, () => go("calendar"))),
        more && h("section", { className: "block bar" }, openRow(more, "", () => go("tasks"))), winstonBars()];
    }
    const [main, ...after] = planned().slice(0, AT_ONCE);
    if (!main) return scenes.calm();
    mood("still");
    const rest = remaining(1 + after.length), event = nextEvent();
    return [mainBlock(h("p", { className: "lead" }, after.length ? "First " : "Just one thing for today ", flag(main)), heading(main.text), h("p", { className: "why" }, why(main)), itemActions(main)),
      after.length > 0 && block(h("h2", {}, "After that"), h("ul", { className: "list" }, after.map(item => h("li", {}, openItem(item))))),
      event && h("section", { className: "block bar" }, h("h2", {}, "Next appointment"), openRow(event.text, event.at, () => go("calendar"))),
      rest && h("section", { className: "block bar" }, openRow(rest, "", () => go("tasks"))), winstonBars()];
  },

  /** Nothing needs him: the time, the next event, and Winston. */
  calm() {
    mood("tea", clock());                              // gestures.js allows it every 45 minutes at most
    const event = nextEvent(), waiting = left();
    if (LIVE) {
      const free = waiting.filter(i => i.status !== "waiting").slice(0, AT_ONCE), rest = waiting.length - free.length;
      const next = event ? `Next: ${event.text} at ${event.at}.` : day.calendar.state === "ready" ? unread() || "No more appointments today." : "";
      return [mainBlock(h("p", { className: "time" }, clock()), heading(waiting.length ? "Nothing is due right now" : "Your list is clear"),
        next && h("p", { className: "why" }, next),
        h("div", { className: "actions" }, button("Add a task", () => { go("tasks"); $("add").focus(); }, "main"))),
        free.length > 0 && block(h("h2", {}, "When you have a moment"), h("ul", { className: "list" }, free.map(item => h("li", {}, openItem(item))))),
        rest > 0 && h("section", { className: "block bar" }, openRow(`${rest} more on your list`, "", () => go("tasks"))), winstonBars()];
    }
    return [mainBlock(h("p", { className: "time" }, CLOCK[moment]), heading("Nothing needs you right now"),
      h("p", { className: "why" }, event ? `Next: ${event.text} at ${event.at}.` : "No more appointments today."),
      waiting.length > 0 && h("div", { className: "actions" }, button("Give me something to do", () => { plan.add(waiting[0].id); draw(true); })))];
  },

  evening() {
    mood("greet", "evening " + day.brief.date);
    const finished = [...day.done, ...all().filter(i => done.has(i.id)).map(i => i.text)];
    const tomorrow = [...planned(), ...all().filter(i => later.has(i.id) && !done.has(i.id))], event = day.events.find(e => e.day === 1);
    return [mainBlock(h("p", { className: "lead" }, hello("evening")), heading(finished.length ? `You got ${count(finished.length, "thing").toLowerCase()} done` : "That's the day"),
      h("ul", { className: "why" }, finished.slice(-3).map(text => h("li", {}, text)))),
      (tomorrow.length > 0 || event) && block(h("h2", {}, "Tomorrow"),
        tomorrow[0] && h("p", {}, `First: ${tomorrow[0].text}`),
        event && h("p", {}, event.at ? `${event.text} at ${event.at}` : event.text),
        tomorrow.length > 1 && h("p", {}, `${tomorrow.length - 1} more carried over. I'll put them in order.`)),
      h("div", { className: "actions" }, button("Good night", () => { scene = "night"; keep.set("evening", day.brief.date); draw(true); }, "main"),
        LIVE && button("I'm still working", () => { scene = "home"; keep.set("evening", day.brief.date); draw(true); }))];
  },
  night() {
    mood("greet", "night " + day.brief.date);
    return [mainBlock(h("p", { className: "time" }, clock()), heading("Good night"), h("p", { className: "why" }, "I'll be quiet unless something can't wait."),
      LIVE && h("div", { className: "actions" }, button("Back to my day", () => { scene = "home"; draw(true); })))];
  },
};

/** One at a time, only during the day, and "Not now" means not again today. */
function suggestion() {
  if (LIVE) return page === "today" && !opened ? liveSays() : [];
  if (moment !== "day" || quiet || urgent || opened || page !== "today") return [];
  return [h("p", {}, day.suggestion),
    button("Yes please", () => { quiet = true; draw(true); tell("This is a sample, so I can't fetch it yet."); }, "link"),
    button("Not now", () => { quiet = true; draw(true); }, "link")];
}

/** One thing at a time beside Winston: first anything wrong, then an answer to what he typed, then one offer. */
function liveSays() {
  const settings = text => button(text, () => { location.href = "/"; }, "link");
  const hide = (key, text) => button(text, () => { keep.set(key, "1"); draw(); }, "link");
  if (offer) return offer;
  if (needs().length && day.link.ok) return [];         // one question at a time
  if (!day.link.ok) return [h("p", {}, day.link.says), day.link.paused ? button("Carry on", () => save("resume"), "link")
    : day.link.code === "reconnecting" ? button("Try now", () => save("retry"), "link") : settings("Open Settings")];
  if (day.unsure[0]) return [h("p", {}, `I'm still finding out whether “${day.unsure[0].title}” went through. Please don't ask for it again yet.`)];
  const missed = day.missed.find(m => !keep.get("missed." + m.id));
  if (missed) return [h("p", {}, `I asked about “${missed.title}” but the time ran out, so I didn't do it. Ask me again if you still want it.`), hide("missed." + missed.id, "All right")];
  if (day.calendar.state === "problem") return [h("p", {}, "I couldn't read your calendar just now. I'll try again.")];
  if (day.calendar.state === "off" && !keep.get("calendar")) return [h("p", {}, "Shall I show your appointments here? I need you to sign in to Microsoft once."), settings("Open Settings"), hide("calendar", "Not now")];
  return signingIn(hide);
}
/** A calendar that couldn't be read is named, so a day never looks clear when it may not be. */
function unread() {
  const missing = day.calendar?.missing || [];
  return missing.length ? `I couldn't read ${missing.join(" and ")} just now, so there may be more.` : "";
}
/** Signing in to Winston: how long it lasts, or the offer, only when his face is known so that it would do something. */
function signingIn(hide) {
  const now = day.signin;
  if (!now) return [];
  if (now.on) return [h("p", {}, now.camera ? `You're signed in until ${now.until}, but my camera can't see you just now, so I still ask.` : `You're signed in until ${now.until}. I won't ask about everyday things while I can see it's you.`),
    button("Sign out", async () => { await api("signin-end").catch(() => {}); await load(true); tell("You're signed out. I'll ask each time."); }, "link")];
  if (now.camera || keep.get("signin") === day.brief.date) return [];
  const go = button("Sign in", async () => {
    go.disabled = true;
    tell("Windows is asking for your fingerprint or PIN.");
    try { const done = await api("signin-begin"); await load(true); tell(`You're signed in until ${done.until}.`); } catch (error) { go.disabled = false; tell(error.message); }
  }, "link");
  return [h("p", {}, "Sign in once, and for five hours I won't ask about everyday things while I can see it's you."), go,
    button("Not today", () => { keep.set("signin", day.brief.date); draw(); }, "link")];
}

/** The only thing allowed to interrupt. It leads Today until he answers, and stays in sight on the other pages. */
function interruption() {
  mood("present", "urgent " + emergency.text);
  return [h("p", { className: "lead" }, "Urgent: this can't wait"), heading(emergency.text), h("p", { className: "why" }, `${emergency.asked_by} reported it just now.`),
    h("div", { className: "actions" }, button("I'm on it", () => { urgent = false; draw(true); tell("All right. Everything else can wait."); }, "main"),
      button("Remind me in 10 minutes", () => { urgent = false; draw(true); tell("I'll remind you in 10 minutes."); }))];
}

const reminder = () => h("button", { type: "button", className: "alert", onclick: () => go("today") }, h("strong", {}, "Urgent: " + emergency.text), h("span", {}, "Open"));

// ---------------------------------------------------------------- the other pages
const row = (item, ...actions) => h("li", {}, openItem(item), ...actions);
const doneButton = item => { const b = button("Done", () => markDone(item), "link"); b.setAttribute("aria-label", "Done: " + item.text); return b; };
const fold = (title, rows) => rows.length > 0 && h("details", { className: "block" }, h("summary", {}, title, h("span", {}, String(rows.length))), h("ul", { className: "list" }, rows));

const pages = {
  tasks() {
    const items = left().filter(i => i.status !== "waiting"), today = items.filter(i => plan.has(i.id)), rest = items.filter(i => !plan.has(i.id));
    const soon = rest.filter(i => i.due_at && daysTo(i.due_at) <= 7), far = rest.filter(i => !soon.includes(i));
    const unsure = day.brief.to_confirm.filter(i => !done.has(i.id) && !later.has(i.id))[0];
    return [heading("Tasks"), LIVE && addForm(),
      day.brief.sources_behind.length + day.brief.sources_missing.length > 0 && h("p", { className: "why" }, "This may not be complete. I haven't been able to check everything."),
      block(h("h2", {}, "Today"),
        today.length ? h("ul", { className: "list" }, today.map(i => row(i, doneButton(i)))) : h("p", { className: "lead" }, "Nothing left for today.")),
      fold("This week", soon.map(i => row(i, doneButton(i)))),
      fold("When there's time", far.map(i => row(i, doneButton(i)))),
      fold("Waiting on others", left().filter(i => i.status === "waiting").map(i => row(i))),
      fold("Moved to tomorrow", all().filter(i => later.has(i.id)).map(i => h("li", {}, h("div", {}, i.text, h("small", {}, due(i))), button("Bring back", () => { later.delete(i.id); plan.add(i.id); draw(true); save("day-now", { id: i.id }); }, "link")))),
      unsure && block(h("h2", {}, "Is this still needed?"), h("p", {}, unsure.text),
        h("div", { className: "actions" },
          button("Yes, keep it", () => { day.brief.more.push({ ...unsure, status: "open" }); day.brief.to_confirm = day.brief.to_confirm.filter(i => i !== unsure); draw(true); tell("Kept."); }),
          button("No", () => finish(unsure, done, "Removed."))))];
  },
  calendar() {
    const list = n => day.events.filter(e => e.day === n).map(e => h("li", { className: n === 0 && e.at && e.at < clock() ? "past" : "" }, h("div", { className: "at" }, h("span", {}, e.at || "All day"), h("span", {}, e.text, h("small", {}, e.where)))));
    return [heading("Calendar"), unread() && h("p", { className: "why" }, unread()), ["Today", "Tomorrow"].map((title, n) => block(h("h2", {}, title),
      list(n).length ? h("ul", { className: "list" }, list(n)) : h("p", { className: "lead" }, "Nothing planned.")))];
  },
  email() {
    const rows = answer => day.mail.filter(m => m.answer === answer).map(m => h("li", {}, h("div", {}, `${m.who}: ${m.about}`, h("small", {}, m.gist))));
    return [heading("Email"), block(h("h2", {}, "Needs an answer"),
      rows(true).length ? h("ul", { className: "list" }, rows(true)) : h("p", { className: "lead" }, "Nothing to answer.")), fold("To read when you like", rows(false))];
  },

  /** What Winston is doing and has done, newest first, in his words. */
  work() {
    const time = at => new Date(at * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
    const date = at => new Date(at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
    const line = job => h("li", {}, h("div", {}, job.title, h("small", {}, [job.at >= day.midnight ? time(job.at) : date(job.at), job.about].filter(Boolean).join(". ")),
        job.help && h("p", { className: "advice" }, h("strong", {}, "What you can do: "), job.help)),
      h("div", { className: "side" }, h("span", { className: "w-state " + job.state }, job.word), job.draft && button("Open the draft", () => run("open-result", { job_id: job.id, which: "draft" }), "link")),
      job.ask && verdict(job));
    const today = day.jobs.filter(j => j.at >= day.midnight), before = day.jobs.filter(j => j.at < day.midnight);
    return [heading("Winston's work"),
      day.working && block(h("h2", {}, "Busy now"), h("p", {}, day.working.title + (day.working.step ? `: ${day.working.step}` : "") + ".")),
      block(h("h2", {}, "Today"), today.length ? h("ul", { className: "list" }, today.map(line)) : h("p", { className: "lead" }, "Nothing yet today. Ask me here, by voice or on WhatsApp.")),
      fold("Earlier", before.map(line)),
      h("div", { className: "actions" }, button("Open my drafts folder", () => run("open-drafts")))];
  },

  find() {
    const box = h("input", { type: "search", id: "find", maxLength: 200, value: search.query, placeholder: "For example, Azores levy statement 2022", oninput: () => { search.query = box.value; search.insteadOf = ""; } });
    box.setAttribute("aria-label", "Words from the file");
    const files = search.files || [];
    return [heading("Find a file"),
      block(h("form", { className: "field wide", onsubmit: event => { event.preventDefault(); find(); } }, box, h("button", {}, "Find")),
        h("p", { className: "lead" }, day.folders ? "Use words from the name, or from what's inside it." : "I haven't been given any folders to search yet."),
        !day.folders && button("Choose a folder in Settings", () => { location.href = "/#files"; }, "link")),
      search.note && h("p", { className: "why" }, search.note),
      files.length > 0 && block(h("ul", { className: "list" }, files.map(file => h("li", {}, openRow(file.name, file.chosen ? "You opened this last time" : "", () => run("day-open", { ...file, query: search.asked, instead_of: search.insteadOf })), h("div", { className: "side" }, button("Show folder", () => run("day-open", { ...file, folder: true }), "link")), h("small", { className: "under" }, file.where))))),
      h("p", { className: "why" }, h("a", { href: "/Lookup%20UI/lookup.html" }, "Look something up on the web instead"))];
  },
};
/** "Was this right?" What he answers goes in Winston's notebook, so the next time goes better. */
function verdict(job) {
  const say = async (right, text = "") => {
    try {
      const about = await api("notebook-verdict", { job_id: job.id, right, text });
      fixing = null; delete typed["fix" + job.id];
      await load(true);
      if (!right && text && ["filepath_search", "doc_search"].includes(about.kind)) {     // show him the files, and remember which one he meant
        search = { query: text, files: null, note: "", insteadOf: about.asked };
        go("find"); find();
      }
      tell(right ? "Good. I'll keep doing it that way." : "Thank you. I've written that down.");
    } catch (error) { tell(error.message); }
  };
  if (job.verdict) return h("small", { className: "under" }, job.verdict === "right" ? "You said this was right." : "You said this wasn't right. I've noted it.");
  if (fixing !== job.id) {
    const yes = button("That's right", () => say(true), "link"), no = button("Not right", () => { fixing = job.id; draw(); document.getElementById("fix").focus(); }, "link");
    yes.setAttribute("aria-label", "That's right: " + job.title); no.setAttribute("aria-label", "Not right: " + job.title);
    return h("div", { className: "under rate" }, yes, no);
  }
  const box = h("input", { type: "text", id: "fix", maxLength: 500, value: typed["fix" + job.id] || "", placeholder: "For example, I meant the other Azores", oninput: () => { typed["fix" + job.id] = box.value; } });
  return h("form", { className: "field wide under", onsubmit: event => { event.preventDefault(); say(false, box.value.trim()); } },
    h("label", {}, "What did you want instead?", box), h("button", {}, "Save"), button("Cancel", () => { fixing = null; draw(); }, "link"));
}
const run = (what, body) => api(what, body).catch(error => tell(error.message));
async function find() {
  if (!search.query.trim()) return $("find")?.focus();
  search.files = null; search.note = "Looking…"; search.asked = search.query; draw();
  try {
    search.files = (await thinking(api("day-find", { query: search.query }))).files;
    search.note = search.files.length ? "" : "I didn't find that. Try fewer words, or a different one.";
  } catch (error) { search.note = error.message; }
  if (page === "find") draw();
}
function addForm() {
  const box = h("input", { type: "text", id: "add", maxLength: 200, value: typed.add || "", placeholder: "Phone the plumber on Friday", oninput: () => { typed.add = box.value; } });
  box.setAttribute("aria-label", "New task");
  return block(h("h2", {}, "Add a task"), h("form", { className: "field wide", onsubmit: async event => {
    event.preventDefault();
    if (!box.value.trim()) return box.focus();
    try { const { task } = await api("day-add", { text: box.value }); typed.add = ""; box.value = ""; box.blur(); await load(true); tell(`Added. ${dueSentence(task)}`, () => save("day-remove", { id: task.id })); $("add").focus(); }
    catch (error) { tell(error.message); }
  } }, box, h("button", {}, "Add")));
}

// ---------------------------------------------------------------- drawing
function draw(focus) {
  const onToday = page === "today", alarm = urgent && onToday;
  if (!onToday || opened) mood("still");
  const waiting = LIVE && (!onToday || opened || ["brief", "evening", "night"].includes(scene)) && needs()[0];
  const focused = !focus && $("view").contains(document.activeElement) ? document.activeElement.textContent : null;
  const content = alarm ? interruption() : [urgent && reminder(), waiting && h("button", { type: "button", className: "alert calm", onclick: () => { scene = "home"; go("today"); } }, h("strong", {}, "I need you: " + waiting.title), h("span", {}, "Open")), opened ? reading(opened) : onToday ? scenes[scene]() : pages[page]()];
  if (document.querySelector("summary")) folds = new Set([...document.querySelectorAll("details[open] summary")].map(s => s.firstChild.data));
  $("view").replaceChildren(...content.flat(Infinity).filter(Boolean));
  $("view").querySelectorAll("summary").forEach(s => { s.parentNode.open = folds.has(s.firstChild.data); });
  if (focused) [...$("view").querySelectorAll("button, summary")].find(b => b.textContent === focused)?.focus({ preventScroll: true });
  $("says").replaceChildren(...suggestion());
  $("view").className = alarm ? "urgent" : "";
  document.body.classList.toggle("wide", !onToday);
  // The light behind Winston only moves while he says hello or good evening. Reading keeps the page still.
  document.body.classList.toggle("greeting", onToday && !alarm && !opened && ((scene === "brief" && card === 0) || scene === "evening"));
  $("clock").textContent = `${new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(day.brief.date))}, ${clock()}`;
  document.querySelectorAll("nav button").forEach(b => b.dataset.page === page ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  document.querySelectorAll("[data-day]").forEach(b => b.setAttribute("aria-pressed", b.dataset.day === dayName));
  document.querySelectorAll("[data-moment]").forEach(b => b.setAttribute("aria-pressed", b.dataset.moment === moment));
  $("emergency").setAttribute("aria-pressed", Boolean(urgent));
  if (focus) $("view").querySelector("h1").focus({ preventScroll: true });
}
function go(to) { page = to; open = opened = null; offer = null; hush(); draw(true); scrollTo(0, 0); }

/** Today is everything serious. A light day is topped up to three, but never with things that have no rush. */
function choose() {
  const main = all().filter(serious);
  plan = new Set([...main, ...all().filter(i => i.level === "normal").slice(0, Math.max(0, AT_ONCE - main.length))].map(i => i.id));
}

// ---------------------------------------------------------------- the real day
/** Asks Winston for the day. The page is redrawn only when something changed, and never under his hands while he types. */
async function load(changed) {
  let data;
  try { data = await api("day"); lost = 0; } catch {
    if (++lost === 3) { $("says").replaceChildren(h("p", {}, "I've stopped running on this PC. Open Winston again from the Start menu.")); $("says").setAttribute("role", "status"); }
    return;
  }
  const first = !day, now = JSON.stringify({ ...data, now: "" }), same = now === seen;
  day = { ...data, events: data.calendar.events, mail: [], suggestion: null };
  seen = now;
  name = data.name;
  done = new Set(); later = new Set(data.later); urgent = false;
  choose();
  const date = data.brief.date, when = data.now >= data.evening ? "evening" : data.now < "12:00" ? "morning" : "day";
  document.documentElement.style.zoom = { large: 1.15, larger: 1.3 }[data.text_size] || "";
  if (first || when !== moment) {
    moment = when;
    scene = when === "evening" && data.done.length && keep.get("evening") !== date ? "evening" : when === "morning" && data.now >= data.morning && keep.get("brief") !== date && planned().length ? "brief" : "home";
    if (scene === "brief") card = 0;
    if (first && scene === "home") mood("greet", `${when} ${date}`);      // the first time he looks this morning, or this afternoon
  }
  if (opened) opened = all().find(i => i.id === opened.id) || null;
  during("work", data.working && data.link.ok);
  const calendar = document.querySelector("[data-page=calendar]");
  calendar.hidden = data.calendar.state === "off" && page !== "calendar";
  $("label").hidden = !data.practice;
  if (first) { $("ask").hidden = false; const wanted = new URLSearchParams(location.search).get("page"); return go(["tasks", "calendar", "find", "work"].includes(wanted) ? wanted : "today"); }
  const typing = $("view").contains(document.activeElement) && document.activeElement.matches("input, textarea");
  if (typing && !changed) { if (!same) seen = ""; return; }
  if (!same || changed) draw();
  else $("clock").textContent = $("clock").textContent.replace(/\d\d:\d\d$/, data.now);
  if (same && document.querySelector(".time")) document.querySelector(".time").textContent = data.now;
}

function begin(which, when) {
  if (which !== dayName) {
    dayName = which;
    day = structuredClone(SAMPLE_DAYS[which]);
    done = new Set(); later = new Set(); quiet = false;
    choose();
  }
  moment = when; card = 0; urgent = false;
  scene = { morning: "brief", day: "home", evening: "evening" }[when];
  go("today");
}

emergency = SAMPLE_DAYS.urgent;
$("preview").hidden = !PREVIEW;
document.querySelectorAll("nav button").forEach(b => { b.onclick = () => go(b.dataset.page); });
document.querySelectorAll("[data-day]").forEach(b => { b.onclick = () => begin(b.dataset.day, moment); });
document.querySelectorAll("[data-moment]").forEach(b => { b.onclick = () => begin(dayName, b.dataset.moment); });
document.querySelectorAll("[data-move]").forEach(b => { b.onclick = () => {        // ?preview: see each movement, as often as you like
  const to = b.dataset.move, lasts = to === "think" || to === "work", on = b.getAttribute("aria-pressed") !== "true";
  if (lasts) { b.setAttribute("aria-pressed", on); during(to, on); } else mood(to, `preview ${Date.now()}`);
}; });
$("emergency").onclick = () => { urgent = true; go("today"); };
let lastFeedback = null;
const LOOKUP = "/Lookup%20UI/lookup.html?q=";
$("ask").onsubmit = event => { event.preventDefault(); thinking(answerHim()); };
async function answerHim() {
  const question = $("question");
  if (!question.value.trim() || question.readOnly) return;
  const command = question.value.trim().match(/^just let nate know\b[\s,:-]*(.*)$/is);
  if (command) {
    const message = command[1].trim();
    if (!message || message.length > 480) return tell("What should I tell Nate? Keep your note under 481 characters.");
    const token = sessionStorage.getItem("winston-token") || new URLSearchParams(location.hash.slice(1)).get("t");
    if (PREVIEW || !token || location.protocol !== "http:") return tell("This is a preview. Your note stays here.");
    if (lastFeedback?.message !== message) lastFeedback = {id: crypto.randomUUID(), message};
    question.readOnly = true;
    try {
      const response = await fetch("/api/maintenance-feedback", {method: "POST",
        headers: {"Content-Type": "application/json", "X-Winston-Token": token},
        body: JSON.stringify(lastFeedback)});
      const result = await response.json();
      if (!response.ok || result.error) throw new Error(result.error || "Please retry the note.");
      tell(result.message);
      question.value = "";
      lastFeedback = null;
    } catch (error) {
      tell(error.message || "Couldn’t reach Winston. Your note is still here.");
    } finally { question.readOnly = false; }
    return;
  }
  const wantsWeb = question.value.trim().match(/^(?:please )?(?:look up|google|look online for|search (?:the )?(?:web|internet|online)(?: for)?)\s+(.+)$/i);
  if (LIVE && wantsWeb) { location.href = LOOKUP + encodeURIComponent(wantsWeb[1].slice(0, 300)); return; }
  if (LIVE) {
    // One line for everything a tap can do, for when the tap isn’t felt.
    try {
      const result = await api("command", { text: question.value.trim() });
      if (result.handled) {                             // "keep": he left something out, so his words stay in the box
        if (!result.keep) question.value = "";
        if (result.said) tell(/[.!?”]$/.test(result.said) ? result.said : result.said + ".");
        return;
      }
    } catch (error) { return tell(error.message); }
    // Stuck in another program: Winston steps aside, looks at it once and puts a box around the right spot.
    if (/^(?:please )?(?:show me (?:where|how|which)|point (?:to|at|me)|where (?:do|can|must|should) i|which button|i can'?t (?:log|sign|find|see|get|work|open|send|print|save)|i'?m (?:stuck|struggling|lost)|i don'?t know (?:where|how|what)|help me (?:log|sign|find|with this))/i.test(question.value.trim())) {
      try { await api("show-me", { question: question.value.trim() }); question.value = ""; } catch (error) { tell(error.message); }
      return;
    }
    const said = question.value.trim(), wanted = said.match(/^(?:please )?(?:find|open|search for|look for|where is|where's)\s+(?:me\s+)?(?:the\s+|my\s+)?(.+?)\??$/i);
    if (wanted) { search.query = wanted[1]; question.value = ""; go("find"); find(); return; }
    // "No, I meant the other Azores" is about what Winston did last.
    if (/^(?:no\b[,.\s]|not that|that'?s (?:wrong|not right)|that was wrong|wrong\b|i meant\b)/i.test(said)) {
      try {
        const result = await api("notebook-correct", { text: said });
        if (result.handled) { question.value = ""; await load(true); return tell(`Thank you. I've written that down about “${result.asked}”.`); }
      } catch (error) { return tell(error.message); }
    }
    // "I don’t like your cards there, move them to the right"
    try {
      const result = await api("preference-say", { text: said });
      if (result.handled) {
        question.value = "";
        if (!result.choices) { await load(true); return tell(result.said, result.undo && (async () => tell((await api("preference-undo")).said))); }
        if (page !== "today" || opened) go("today");
        hush();                                      // nothing may cover the choices
        const done = async pick => { offer = null; draw(); try { tell("Done. " + (await api("preference-set", { key: pick.key, value: pick.value })).said, async () => tell((await api("preference-undo")).said)); } catch (error) { tell(error.message); } };
        offer = [h("p", {}, result.said), ...result.choices.map(pick => button(pick.label, () => done(pick), "link")), button("Leave it", () => { offer = null; draw(); }, "link")];
        $("says").setAttribute("role", "status");
        return $("says").replaceChildren(...offer);
      }
    } catch (error) { return tell(error.message); }
    try {
      const result = await api("day-say", { text: said });
      if (result.handled) {
        question.value = "";
        await load(true);
        return tell(`On your list: ${result.task.text}. ${dueSentence(result.task)}`, () => save("day-remove", { id: result.task.id }));
      }
    } catch (error) { return tell(error.message); }
  }
  const token = TOKEN;
  if (LIVE) {
    question.readOnly = true;
    try {
      const response = await fetch("/api/capability-help", {method: "POST",
        headers: {"Content-Type": "application/json", "X-Winston-Token": token},
        body: JSON.stringify({question: question.value})});
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (result.handled) {
        if (page !== "today" || opened) go("today");
        offer = [h("p", {}, result.answer), button("Thanks", () => { offer = null; draw(); }, "link")];
        $("says").replaceChildren(...offer);
        $("says").setAttribute("role", "status");
        question.value = "";
        return;
      }
    } catch {
      tell("I couldn’t load the capability guide. Your question is still here.");
      return;
    } finally { question.readOnly = false; }
  }
  if (LIVE) {
    // Anything else goes to the same conversation as a spoken question, when my desk unit can take it.
    try {
      const result = await api("ask-desk", { text: question.value.trim() });
      if (result.handled) { question.value = ""; return tell(result.said); }
    } catch { /* not reachable: the choices below still help */ }
  }
  if (LIVE) {
    const said = question.value.trim();
    question.value = "";
    if (page !== "today" || opened) go("today");
    const close = then => { offer = null; then?.(); draw(); };
    offer = [h("p", {}, `I can't answer “${said}” from my own notes. Shall I:`),
      button("Look it up on the web", () => { location.href = LOOKUP + encodeURIComponent(said.slice(0, 300)); }, "link"),
      button("Put it on my list", async () => { try { await api("day-add", { text: said.slice(0, 200) }); close(); await load(true); tell("It's on your list."); } catch (error) { tell(error.message); } }, "link"),
      button("Look for a file", () => { search.query = said; go("find"); find(); }, "link")];
    $("says").setAttribute("role", "status");
    $("says").replaceChildren(...offer);
    return;
  }
  $("question").value = "";
  await new Promise(done => setTimeout(done, 5000));
  tell("This is a sample, so I can't answer yet.");
}
document.querySelector(".skip").onclick = event => { event.preventDefault(); $("question").focus(); };
addEventListener("keydown", event => {              // "/" goes to Ask Winston from anywhere
  if (event.key !== "/" || event.ctrlKey || event.altKey || event.metaKey || event.target.matches("input, textarea")) return;
  event.preventDefault();
  $("question").focus();
});
if (LIVE) {
  document.querySelectorAll("nav [data-live]").forEach(b => { b.hidden = false; });
  document.querySelectorAll("nav [data-sample]").forEach(b => { b.hidden = true; });
  $("label").textContent = "Practice";
  $("label").hidden = true;
  const TRY = ["Remind me to phone the plumber on Friday", "Draft an email to Antonio saying the plumber comes on Friday", "Send an email to Antonio saying the plumber comes on Friday"];
  const turn = (Number(keep.get("try")) || 0) % TRY.length;
  keep.set("try", turn + 1);
  $("question").placeholder = `Try “${TRY[turn]}”`;
  load();
  setInterval(load, 3000);
} else begin("busy", "day");                        // Today opens on the thing that needs him most
