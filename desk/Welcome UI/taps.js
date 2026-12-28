// The tap pages: he chooses what each tap does, then practises without running them.
// Gestures and actions are listed in toolbox.js. Nothing here runs a tool.
const Taps = (() => {
  const BETWEEN = 500, HOLD = 800;        // Keep in step with pi/winston_touch.py.

  // The lid of the printed case, from above: 74 mm square, with the Fuzio mark 40 mm tall. The touch pad is under the mark.
  const PICTURE = `<svg viewBox="-30 -20 800 800" aria-hidden="true">
    <rect class="lid" width="740" height="740" rx="64"/><rect class="edge" x="10" y="10" width="720" height="720" rx="56"/>
    <circle class="ripple" cx="370" cy="370" r="262"/><circle class="ring" cx="370" cy="370" r="262"/>
    <image href="lid-logo.webp" x="231" y="170" width="277" height="400"/></svg>`;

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
      return [g.id, Toolbox.ACTIONS.some(a => a.id === saved?.[g.id]) ? saved[g.id] : g.start];
    }));
  }

  /** `pages` holds the two sections, `choose` and `practice`. */
  function start(pages, saved) {
    const chosen = clean(saved), tried = new Set();
    const part = name => document.querySelector(`[data-taps=${name}]`);
    const current = id => Toolbox.ACTIONS.find(a => a.id === chosen[id]);
    const on = () => Object.values(pages).some(page => !page.hidden);
    let practising = false;

    function tapped(id) {
      const { name } = Toolbox.GESTURES.find(g => g.id === id);
      if (pages.practice.hidden) return;
      tried.add(id);
      part("heard").textContent = name;
      part("would").textContent = current(id).would;
      drawTried();
    }
    addEventListener("winston:tap", event => tapped(event.detail));

    // Until the sensor is connected, the picture stands in for it.
    const pads = [...document.querySelectorAll("[data-taps=pad]")].map(pad => {
      const taps = recogniser(tapped), live = () => !TapsLink.real();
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
        pick.append(...Toolbox.ACTIONS.map(a => make("option", a.name, { value: a.id })));
        pick.value = chosen[g.id];
        pick.onchange = () => { chosen[g.id] = pick.value; hint.textContent = current(g.id).would; tried.delete(g.id); drawTried(); };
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
      /** Call whenever the step changes. */
      redraw() {
        pads.forEach(pad => pad.stop());
        part("heard").textContent = "Try a tap";
        part("would").textContent = "This is only practice, so nothing will happen.";
        document.querySelectorAll("[data-taps=preview]").forEach(note => { note.hidden = TapsLink.real(); });
        drawChoices();
        drawTried();
        if (on() !== practising) { practising = on(); TapsLink.practise(practising); }
      },
    };
  }
  return { start };
})();
