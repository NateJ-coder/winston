// The briefing as Craige sees it. It only draws the state and passes his clicks on.
// The parts are made once, so the light keeps its rhythm and the controls never move between points.
function briefingSurface(root, act) {
  const doc = root.ownerDocument, calm = doc.defaultView.matchMedia("(prefers-reduced-motion: reduce)");
  function make(tag, className, ...children) {
    const node = doc.createElement(tag);
    node.className = className;
    node.append(...children);
    return node;
  }
  function button(className, text) {
    const b = make("button", className, text);
    b.type = "button";
    b.onclick = () => act(b.dataset.act);
    return b;
  }
  const eyebrow = make("p", "eyebrow"), headline = make("h1", ""), support = make("p", "support");
  headline.tabIndex = -1;
  const primary = button("primary"), second = button("second"), actions = make("div", "answers", primary, second);
  const point = make("div", "point", eyebrow, headline, support, actions);
  const sheet = make("article", "sheet");
  sheet.tabIndex = 0;
  const controls = make("div", "controls", ...["Pause", "Repeat", "Skip", "End"].map(name => button("", name)));
  const [hold, repeat, skip, end] = controls.children;
  repeat.dataset.act = "repeat"; skip.dataset.act = "skip"; end.dataset.act = "end";
  const light = make("div", "light");
  light.setAttribute("aria-hidden", "true");
  point.setAttribute("aria-live", "polite");
  root.replaceChildren(make("section", "surface", light, point, sheet, controls));
  root.firstChild.setAttribute("aria-label", "Morning briefing");

  function set(b, text, name) { b.hidden = !text; if (text) { b.textContent = text; b.dataset.act = name; } }
  function drawSheet({ to, subject, body, attachment }) {
    const row = (name, value) => make("div", "", make("dt", "", name), make("dd", "", value));
    sheet.setAttribute("aria-label", "Sample draft email");
    sheet.replaceChildren(make("p", "sample", "Sample draft. Invented, and not sent."),
      make("dl", "", row("To", to), row("Subject", subject), row("Attached", attachment)), ...body.map(text => make("p", "", text)));
    sheet.scrollTop = 0;
  }

  let shown = "";
  return function render(s) {
    const { point: p, reading, returned } = s, closing = s.phase === "closing";
    set(hold, s.paused || reading ? "Resume" : "Pause", s.paused || reading ? "resume" : "pause");
    const key = [s.index, reading, returned].join();
    if (key === shown) return;
    const had = doc.activeElement;
    shown = key;
    root.firstChild.classList.toggle("reading", reading);
    root.firstChild.classList.toggle("closing", closing);
    eyebrow.textContent = reading ? "Sample draft" : "Morning briefing";
    headline.textContent = closing ? s.line.text[0] : reading ? p.draft.title : p.headline;
    support.textContent = closing ? "" : reading ? "Nothing is sent from here." : p.support;
    for (const node of [headline, support]) node.textContent = node.textContent.replaceAll("'", "’");
    if (reading) { drawSheet(p.draft); set(primary, "Back to the briefing", "back"); set(second, ""); }
    else if (returned) { set(primary, "Continue", "skip"); set(second, "Open it again", "review"); }
    else { set(primary, p?.yes, "yes"); set(second, p?.no, "no"); }
    sheet.hidden = !reading;
    if (!calm.matches) for (const node of [point, sheet]) node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 350, easing: "ease-out" });
    if (!controls.contains(had)) headline.focus({ preventScroll: true });      // someone on Skip stays on Skip
  };
}
