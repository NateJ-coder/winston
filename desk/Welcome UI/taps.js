// The tap tutorial: feel the four taps, choose what each one does, then practise without running them.
// Gestures and actions are listed in toolbox.js. Nothing here runs a tool.
const Taps = (() => {
  const BETWEEN = 500, HOLD = 800;        // Keep in step with pi/winston_touch.py.

  // Nathan's photo of the real Pi, cleaned up. The ring is drawn on top, so it can move and change colour.
  const PICTURE = `<svg viewBox="-40 -20 800 1060" aria-hidden="true">
    <image href="pi.webp" width="720" height="1000"/>
    <circle class="ripple" cx="360" cy="845" r="126"/><circle class="ring" cx="360" cy="845" r="126"/>
    <g class="here"><path d="M360 640V700"/><rect x="225" y="548" width="270" height="92" rx="46"/><text x="360" y="609" text-anchor="middle">Tap here</text></g></svg>`;

  /** Turns presses and releases into "one", "two", "three" or "hold". */
  function recogniser(done) {
    let count = 0, held = false, holding, waiting;
    const finish = id => { count = 0; clearTimeout(waiting); done(id); };
    return {
      down() {
        clearTimeout(waiting);
        count += 1;
        if (count === 1) holding = setTimeout(() => { held = true; finish("hold"); }, HOLD);
      },
      up() {
        clearTimeout(holding);
        if (held) { held = false; return; }
        if (count >= 3) finish("three");
        else if (count) waiting = setTimeout(() => finish(count === 2 ? "two" : "one"), BETWEEN);
      },
      cancel() { clearTimeout(holding); clearTimeout(waiting); count = 0; held = false; },
    };
  }

  function clean(saved) {
    return Object.fromEntries(Toolbox.GESTURES.map(g => {
      return [g.id, Toolbox.actions().some(a => a.id === saved?.[g.id]) ? saved[g.id] : g.start];
    }));
  }

  /** `pages` holds the three sections. `help()` gives what he has switched on, `next()` moves on after the first tap. */
  function start(pages, saved, { help, changed, next }) {
    const chosen = clean(saved), tried = new Set();
    const part = name => document.querySelector(`[data-taps=${name}]`);
    const current = id => Toolbox.action(chosen[id]);
    const on = () => Object.values(pages).some(page => !page.hidden);
    let moving, practising = false;

    function tapped(id) {
      const { name } = Toolbox.GESTURES.find(g => g.id === id);
      if (!pages.first.hidden) {
        if (moving) return;
        part("felt").textContent = "I felt that. Well done!";
        pages.first.classList.add("felt");
        moving = setTimeout(() => { moving = null; if (!pages.first.hidden) next(); }, 1300);
      } else if (!pages.practice.hidden) {
        tried.add(id);
        part("heard").textContent = name;
        part("would").textContent = current(id).would;
        drawTried();
      }
    }
    addEventListener("winston:tap", event => tapped(event.detail));

    // Until the sensor is connected, the picture stands in for it.
    const pads = [...document.querySelectorAll("[data-taps=pad]")].map(pad => {
      const taps = recogniser(tapped), live = () => !Toolbox.physicalTouch();
      const press = down => { pad.classList.toggle("down", down); down ? taps.down() : taps.up(); };
      const isKey = event => event.key === " " || event.key === "Enter";
      let pressed = false;
      pad.innerHTML = PICTURE;
      pad.onpointerdown = event => { if (live() && event.button === 0 && !pressed) { pad.setPointerCapture(event.pointerId); pressed = true; press(true); } };
      pad.onpointerup = () => { if (pressed) { pressed = false; press(false); } };
      pad.onpointercancel = () => { pressed = false; pad.classList.remove("down"); taps.cancel(); };
      pad.onkeydown = event => { if (isKey(event)) { event.preventDefault(); if (live() && !pressed) { pressed = true; press(true); } } };
      pad.onkeyup = event => { if (isKey(event)) { event.preventDefault(); pad.onpointerup(); } };
      pad.onblur = () => { if (pressed) pad.onpointercancel(); };
      pad.oncontextmenu = event => event.preventDefault();
      return { stop: () => { pressed = false; pad.classList.remove("down"); taps.cancel(); } };
    });

    const make = (tag, text, props = {}) => { const node = Object.assign(document.createElement(tag), props); if (text) node.append(text); return node; };
    const mark = id => make("span", "", { className: "mark " + id });        // drawn in the page's styles

    function drawChoices() {
      part("choices").replaceChildren(...Toolbox.GESTURES.map(g => {
        const row = make("div"), label = make("label", "", { htmlFor: "tap-" + g.id }), hint = make("small", current(g.id).would);
        const pick = make("select", "", { id: "tap-" + g.id });
        pick.append(...Toolbox.actions().map(a => make("option", a.name, { value: a.id })));
        pick.value = chosen[g.id];
        pick.onchange = () => { chosen[g.id] = pick.value; hint.textContent = current(g.id).would; tried.delete(g.id); drawTried(); changed(); };
        label.append(mark(g.id), g.name);
        row.append(label, pick, hint);
        return row;
      }));
    }
    function drawTried() {
      part("tried").replaceChildren(...Toolbox.GESTURES.map(g => {
        const item = make("li", "", { className: tried.has(g.id) ? "yes" : "" }), words = make("span");
        words.append(make("strong", g.name), make("br"), current(g.id).name);
        item.append(mark(g.id), words, make("span", tried.has(g.id) ? "Tried" : "", { className: "done" }));
        return item;
      }));
    }

    return {
      value: () => ({ ...chosen }),
      describe: () => Toolbox.GESTURES.map(g => `${g.name}: ${current(g.id).name}`).join("\n"),
      /** Call whenever the step changes. */
      redraw() {
        clearTimeout(moving);
        moving = null;
        pads.forEach(pad => pad.stop());
        pages.first.classList.remove("felt");
        part("felt").textContent = "";
        part("heard").textContent = "Try a tap";
        part("would").textContent = "This is only practice, so nothing will happen.";
        document.querySelectorAll("[data-taps=preview]").forEach(note => { note.hidden = Toolbox.physicalTouch(); });
        drawChoices();
        drawTried();
        if (on() !== practising) { practising = on(); Toolbox.call("touch.practice", { on: practising }); }
      },
    };
  }
  return { start, recogniser };
})();
