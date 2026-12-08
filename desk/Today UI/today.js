// The calm Today screen. `day.brief` has the same shape as brief() in core/winston_core/priorities.py,
// so the real briefing can replace the sample. Nothing here is saved yet.
const $ = id => document.getElementById(id);
const AT_ONCE = 3;                                  // never more than this on Today
const CLOCK = { morning: "08:00", day: "11:00", evening: "17:00" };
const PREVIEW = new URLSearchParams(location.search).has("preview");      // index.html?preview shows the switches
let name = "Craige";
try { name = JSON.parse(localStorage.getItem("winston.welcome"))?.settings?.name || name; } catch { /* walkthrough not done */ }

let day, dayName, moment, page, scene, card, open, done, later, plan, quiet, urgent, emergency, note;
let opened = null, folds = new Set();               // the item being read, and the open groups on a list page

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
const mood = to => document.dispatchEvent(new CustomEvent("winston:mood", { detail: to }));

// ---------------------------------------------------------------- what is left
const all = () => [...day.brief.first, ...day.brief.more];
const left = () => all().filter(item => !done.has(item.id) && !later.has(item.id));
const serious = item => item.level === "urgent" || item.level === "high";
const planned = () => left().filter(item => plan.has(item.id));
const daysTo = date => Math.round((Date.parse(date) - Date.parse(day.brief.date)) / 864e5);
const nextEvent = () => day.events.find(e => e.day === 0 && e.at > CLOCK[moment]);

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
function finish(item, set, text) {
  const at = card;
  set.add(item.id);
  open = opened = null;
  draw(true);
  tell(text, () => { set.delete(item.id); card = at; });
}
const markDone = item => finish(item, done, "Done. That's off your list.");
const markLater = item => finish(item, later, item.due_at && daysTo(item.due_at) <= 0 ? "Moved to tomorrow. It was due by today." : "Moved to tomorrow.");

function itemActions(item, first) {
  const more = button(open === item.id ? "Show less" : "Tell me more", () => { open = open === item.id ? null : item.id; draw(); $("more").focus(); }, "plain");
  more.id = "more";
  more.setAttribute("aria-expanded", open === item.id);
  return [h("div", { className: "actions" }, first, button("Done", () => markDone(item), first ? "" : "main"), button("Later", () => markLater(item)), more),
    open === item.id && detail(item)];
}
const detail = item => h("p", { className: "detail" }, `${item.asked_by ? item.asked_by + " asked" : "Added"} on ${longDate(item.asked_at.slice(0, 10))}. ${dueSentence(item)}`);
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
    item.status !== "waiting" && h("div", { className: "actions" }, button("Done", () => markDone(item), "main"), button("Later", () => markLater(item))), detail(item))];
}

// ---------------------------------------------------------------- Today
const scenes = {
  /** The morning briefing: hello, each main item by itself, then the day. */
  brief() {
    mood("present");
    const items = all().filter(item => plan.has(item.id)).slice(0, AT_ONCE);
    while (card > 0 && card <= items.length && (done.has(items[card - 1].id) || later.has(items[card - 1].id))) card += 1;
    const go = () => { card += 1; open = null; draw(true); }, start = () => { scene = "home"; draw(true); };
    if (card === 0) {
      const events = day.events.filter(e => e.day === 0), n = items.filter(i => !done.has(i.id) && !later.has(i.id)).length;
      return [mainBlock(h("p", { className: "lead" }, `Good morning, ${name}.`),
        heading(n ? `${count(n, "thing")} to start with today` : "Nothing needs you today"),
        h("p", { className: "why" }, !events.length ? "Your calendar is clear."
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
    const [main, ...after] = planned().slice(0, AT_ONCE);
    if (!main) return scenes.calm();
    mood("still");
    const rest = remaining(1 + after.length), event = nextEvent();
    return [mainBlock(h("p", { className: "lead" }, after.length ? "First " : "Just one thing for today ", flag(main)), heading(main.text), h("p", { className: "why" }, why(main)), itemActions(main)),
      after.length > 0 && block(h("h2", {}, "After that"), h("ul", { className: "list" }, after.map(item => h("li", {}, openItem(item))))),
      event && h("section", { className: "block bar" }, h("h2", {}, "Next appointment"), openRow(event.text, event.at, () => go("calendar"))),
      rest && h("section", { className: "block bar" }, openRow(rest, "", () => go("tasks")))];
  },

  /** Nothing needs him: the time, the next event, and Winston. */
  calm() {
    mood("tea");
    const event = nextEvent(), waiting = left();
    return [mainBlock(h("p", { className: "time" }, CLOCK[moment]), heading("Nothing needs you right now"),
      h("p", { className: "why" }, event ? `Next: ${event.text} at ${event.at}.` : "No more appointments today."),
      waiting.length > 0 && h("div", { className: "actions" }, button("Give me something to do", () => { plan.add(waiting[0].id); draw(true); })))];
  },

  evening() {
    mood("still");
    const finished = [...day.done, ...all().filter(i => done.has(i.id)).map(i => i.text)];
    const tomorrow = [...planned(), ...all().filter(i => later.has(i.id))], event = day.events.find(e => e.day === 1);
    return [mainBlock(h("p", { className: "lead" }, `Good evening, ${name}.`), heading(`You got ${count(finished.length, "thing").toLowerCase()} done`),
      h("ul", { className: "why" }, finished.slice(-3).map(text => h("li", {}, text)))),
      block(h("h2", {}, "Tomorrow"),
        tomorrow[0] && h("p", {}, `First: ${tomorrow[0].text}`),
        event && h("p", {}, `${event.text} at ${event.at}`),
        tomorrow.length > 1 && h("p", {}, `${tomorrow.length - 1} more carried over. I'll put them in order.`)),
      h("div", { className: "actions" }, button("Good night", () => { scene = "night"; draw(true); }, "main"))];
  },
  night() {
    mood("still");
    return [mainBlock(h("p", { className: "time" }, CLOCK[moment]), heading("Good night"), h("p", { className: "why" }, "I'll be quiet unless something can't wait."))];
  },
};

/** One at a time, only during the day, and "Not now" means not again today. */
function suggestion() {
  if (moment !== "day" || quiet || urgent || opened || page !== "today") return [];
  return [h("p", {}, day.suggestion),
    button("Yes please", () => { quiet = true; draw(true); tell("This is a sample, so I can't fetch it yet."); }, "link"),
    button("Not now", () => { quiet = true; draw(true); }, "link")];
}

/** The only thing allowed to interrupt. It leads Today until he answers, and stays in sight on the other pages. */
function interruption() {
  mood("present");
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
    return [heading("Tasks"),
      day.brief.sources_behind.length + day.brief.sources_missing.length > 0 && h("p", { className: "why" }, "This may not be complete. I haven't been able to check everything."),
      block(h("h2", {}, "Today"),
        today.length ? h("ul", { className: "list" }, today.map(i => row(i, doneButton(i)))) : h("p", { className: "lead" }, "Nothing left for today.")),
      fold("This week", soon.map(i => row(i, doneButton(i)))),
      fold("When there's time", far.map(i => row(i, doneButton(i)))),
      fold("Waiting on others", left().filter(i => i.status === "waiting").map(i => row(i))),
      fold("Moved to tomorrow", all().filter(i => later.has(i.id)).map(i => h("li", {}, h("div", {}, i.text, h("small", {}, due(i))), button("Bring back", () => { later.delete(i.id); plan.add(i.id); draw(true); }, "link")))),
      unsure && block(h("h2", {}, "Is this still needed?"), h("p", {}, unsure.text),
        h("div", { className: "actions" },
          button("Yes, keep it", () => { day.brief.more.push({ ...unsure, status: "open" }); day.brief.to_confirm = day.brief.to_confirm.filter(i => i !== unsure); draw(true); tell("Kept."); }),
          button("No", () => finish(unsure, done, "Removed."))))];
  },
  calendar() {
    const list = n => day.events.filter(e => e.day === n).map(e => h("li", { className: n === 0 && e.at < CLOCK[moment] ? "past" : "" }, h("div", { className: "at" }, h("span", {}, e.at), h("span", {}, e.text, h("small", {}, e.where)))));
    return [heading("Calendar"), ["Today", "Tomorrow"].map((title, n) => block(h("h2", {}, title),
      list(n).length ? h("ul", { className: "list" }, list(n)) : h("p", { className: "lead" }, "Nothing planned.")))];
  },
  email() {
    const rows = answer => day.mail.filter(m => m.answer === answer).map(m => h("li", {}, h("div", {}, `${m.who}: ${m.about}`, h("small", {}, m.gist))));
    return [heading("Email"), block(h("h2", {}, "Needs an answer"),
      rows(true).length ? h("ul", { className: "list" }, rows(true)) : h("p", { className: "lead" }, "Nothing to answer.")), fold("To read when you like", rows(false))];
  },
};

// ---------------------------------------------------------------- drawing
function draw(focus) {
  const onToday = page === "today", alarm = urgent && onToday;
  if (!onToday || opened) mood("still");
  const content = alarm ? interruption() : [urgent && reminder(), opened ? reading(opened) : onToday ? scenes[scene]() : pages[page]()];
  if (document.querySelector("summary")) folds = new Set([...document.querySelectorAll("details[open] summary")].map(s => s.firstChild.data));
  $("view").replaceChildren(...content.flat(Infinity).filter(Boolean));
  $("view").querySelectorAll("summary").forEach(s => { s.parentNode.open = folds.has(s.firstChild.data); });
  $("says").replaceChildren(...suggestion());
  $("view").className = alarm ? "urgent" : "";
  document.body.classList.toggle("wide", !onToday);
  // The light behind Winston only moves while he says hello or good evening. Reading keeps the page still.
  document.body.classList.toggle("greeting", onToday && !alarm && !opened && ((scene === "brief" && card === 0) || scene === "evening"));
  $("clock").textContent = `${new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(day.brief.date))}, ${CLOCK[moment]}`;
  document.querySelectorAll("nav button").forEach(b => b.dataset.page === page ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  document.querySelectorAll("[data-day]").forEach(b => b.setAttribute("aria-pressed", b.dataset.day === dayName));
  document.querySelectorAll("[data-moment]").forEach(b => b.setAttribute("aria-pressed", b.dataset.moment === moment));
  $("emergency").setAttribute("aria-pressed", Boolean(urgent));
  if (focus) $("view").querySelector("h1").focus({ preventScroll: true });
}
function go(to) { page = to; open = opened = null; hush(); draw(true); scrollTo(0, 0); }

function begin(which, when) {
  if (which !== dayName) {
    dayName = which;
    day = structuredClone(SAMPLE_DAYS[which]);
    done = new Set(); later = new Set(); quiet = false;
    // Today is everything serious. A light day is topped up to three, but never with things that have no rush.
    const main = all().filter(serious);
    plan = new Set([...main, ...all().filter(i => i.level === "normal").slice(0, Math.max(0, AT_ONCE - main.length))].map(i => i.id));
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
$("emergency").onclick = () => { urgent = true; go("today"); };
let lastFeedback = null;
$("ask").onsubmit = async event => {
  event.preventDefault();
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
  const token = new URLSearchParams(location.hash.slice(1)).get("t") || sessionStorage.getItem("winston-token");
  if (!PREVIEW && token && token !== "fixture" && location.protocol === "http:") {
    question.readOnly = true;
    try {
      const response = await fetch("/api/capability-help", {method: "POST",
        headers: {"Content-Type": "application/json", "X-Winston-Token": token},
        body: JSON.stringify({question: question.value})});
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (result.handled) {
        $("says").replaceChildren(h("p", {}, result.answer));
        $("says").setAttribute("role", "status");
        question.value = "";
        return;
      }
    } catch {
      tell("I couldn’t load the capability guide. Your question is still here.");
      return;
    } finally { question.readOnly = false; }
  }
  $("question").value = "";
  mood("think");
  tell("This is a sample, so I can't answer yet.");
};
document.querySelector(".skip").onclick = event => { event.preventDefault(); $("question").focus(); };
addEventListener("keydown", event => {              // "/" goes to Ask Winston from anywhere
  if (event.key !== "/" || event.ctrlKey || event.altKey || event.metaKey || event.target.matches("input, textarea")) return;
  event.preventDefault();
  $("question").focus();
});
begin("busy", "day");                               // Today opens on the thing that needs him most
