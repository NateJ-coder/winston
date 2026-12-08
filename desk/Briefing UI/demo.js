// Runs the prototype on one computer: pretend arrival, pretend second screen, pretend voice.
(() => {
  const $ = id => document.getElementById(id), KEY = "winston.briefing";
  let memory = {};                                   // used if the browser won't save
  const store = {
    read() { try { return JSON.parse(localStorage.getItem(KEY)) || memory; } catch { return memory; } },
    write(changes) { memory = { ...store.read(), ...changes }; try { localStorage.setItem(KEY, JSON.stringify(memory)); } catch { /* this visit only */ } },
  };
  let render = null, other = null, note = "";

  const voice = DemoVoice.create({ trouble() {
    voice.mode = $("voice").value = "silent";
    note = "The browser voice didn't work, so it's now silent.";
    briefing.revoice();
    draw(briefing.state);
  } });
  const briefing = Briefing.create({ ...BriefingPoints.from(SAMPLE_DAYS.busy), voice, store, changed: draw });
  const live = s => s.phase === "presenting" || s.phase === "closing";

  // ---------------------------------------------------------------- where the briefing appears
  /** The second screen is a plain window he can drag across. Real placement belongs to the Windows worker. */
  function openSecond() {
    const w = window.open("", "winston-briefing", "popup,width=1376,height=768");
    if (!w) { note = "The browser blocked the second window, so it's on this screen."; return null; }
    const css = Object.assign(w.document.createElement("link"), { rel: "stylesheet", href: new URL("briefing.css", location.href).href });
    const root = Object.assign(w.document.createElement("div"), { className: "screen" });
    w.document.title = "Winston: morning briefing";
    w.document.documentElement.lang = "en";
    w.document.head.replaceChildren(css, Object.assign(w.document.createElement("title"), { textContent: "Winston: morning briefing" }));
    w.document.body.replaceChildren(root);
    w.addEventListener("pagehide", () => { if (other === w) { other = null; act("end"); } });      // closing the window ends it
    other = w;
    return root;
  }
  function openSurface() {
    const second = store.read().display === "second" && openSecond();
    if (!second) { $("screen").hidden = false; $("work").inert = true; }
    render = briefingSurface(second || $("screen"), act);
  }
  function closeSurface() {
    const w = other;
    render = other = null;
    w?.close();
    const here = !$("screen").hidden;
    $("screen").hidden = true;
    $("screen").replaceChildren();
    $("work").inert = false;
    if (here) $("work").querySelector("textarea").focus({ preventScroll: true });
  }

  // ---------------------------------------------------------------- drawing
  function draw(s) {
    if (live(s) && !render) openSurface();
    if (!live(s) && render) closeSurface();
    render?.(s);
    $("invitation").hidden = s.phase !== "invited";
    $("invite").textContent = s.phase === "invited" ? s.line.text[0] : "";
    $("recall").hidden = s.phase !== "idle";
    $("finish").disabled = !s.speaking;
    $("display").disabled = live(s);
    const quiet = briefing.quiet();
    $("forget").hidden = !quiet || s.phase !== "idle";      // appearing mid-briefing could resize the screen
    const doing = s.phase === "idle" ? ({ declined: "Idle. No more invitations today.", covered: "Idle. No more invitations this morning." }[quiet] || "Idle.")
      : s.reading ? "Craige is reading. The briefing is waiting." : s.paused ? "Paused." : s.speaking ? `Winston: “${s.line.text.join(" ")}”` : "Waiting for Craige.";
    $("status").textContent = [note, doing].filter(Boolean).join(" ");
  }
  function act(name) {
    note = "";
    const did = briefing.act(name);
    if (!did && name === "arrive") note = { declined: "Craige said “Not today”, so Winston stays quiet.", covered: "Craige has already started this morning's briefing, so Winston stays quiet." }[briefing.state.phase === "idle" && briefing.quiet()] || "";
    draw(briefing.state);
    return did;
  }
  function hear(said) {
    note = "";
    if (!briefing.hear(said)) note = `“${said}” does nothing here.`;
    draw(briefing.state);
  }

  // ---------------------------------------------------------------- controls
  document.querySelectorAll("[data-act]").forEach(b => { b.onclick = () => act(b.dataset.act); });
  document.querySelectorAll("[data-say]").forEach(b => { b.onclick = () => hear(b.dataset.say); });
  $("demo").addEventListener("mousedown", e => { if (e.target.closest("button")) e.preventDefault(); });      // his cursor stays in his work
  $("finish").onclick = () => voice.finish();
  $("say").onsubmit = e => { e.preventDefault(); const said = $("phrase").value.trim(); $("phrase").value = ""; if (said) hear(said); };
  $("voice").onchange = () => { voice.mode = $("voice").value; store.write({ voice: voice.mode }); briefing.revoice(); draw(briefing.state); };
  $("display").onchange = () => store.write({ display: $("display").value });
  $("forget").onclick = () => { store.write({ declined: null, covered: null }); note = ""; draw(briefing.state); };
  $("full").onclick = () => (other ? other.document.documentElement : $("stage")).requestFullscreen?.().catch(() => { note = "This browser can't go full screen here."; draw(briefing.state); });
  addEventListener("pagehide", () => { voice.stop(); const w = other; other = null; w?.close(); });

  const saved = store.read();
  if (saved.voice) voice.mode = saved.voice;
  if (!voice.available) $("voice").options[0].disabled = true;
  $("voice").value = voice.mode;
  $("display").value = saved.display === "second" ? "second" : "main";
  draw(briefing.state);
})();
