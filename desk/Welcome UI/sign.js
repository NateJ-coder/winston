// Signing a PDF: he picks the file in Windows' own window, points at the spot, and Winston asks for his fingerprint for that one use.
// The page never names a file; Winston remembers the one he picked. Opened without Winston, nothing happens.
(() => {
  const $ = id => document.getElementById(id);
  const token = new URLSearchParams(location.hash.slice(1)).get("t") || sessionStorage.getItem("winston-token") || "";
  if (location.hash) {
    sessionStorage.setItem("winston-token", token);
    history.replaceState(null, "", location.pathname);                 // keep the key out of the address bar
  }
  async function api(name, body = {}) {
    const response = await fetch("/api/" + name, { method: "POST", headers: { "Content-Type": "application/json", "X-Winston-Token": token }, body: JSON.stringify(body) });
    const value = await response.json().catch(() => ({}));
    if (!response.ok || value.error) throw new Error(value.error || "That didn’t work. Please try again.");
    return value;
  }
  const WIDE = 0.28;                       // the signature's width, as a part of the page
  const state = { pages: 0, page: 0, spot: null, ink: "", busy: false };
  const say = text => { $("status").textContent = text; };

  function draw() {
    $("pages").hidden = state.pages < 2;
    $("where").textContent = state.pages ? `Page ${state.page + 1} of ${state.pages}` : "";
    $("earlier").disabled = state.busy || state.page === 0;
    $("later").disabled = state.busy || state.page >= state.pages - 1;
    $("choose").disabled = state.busy;
    $("sign").disabled = state.busy || !state.spot || !!state.ink;
    const mark = $("mark");
    mark.hidden = !state.spot;
    if (state.spot) {
      const sheet = $("page");
      mark.style.left = state.spot.x * sheet.clientWidth + "px";
      mark.style.top = state.spot.y * sheet.clientHeight + "px";
      mark.style.width = WIDE * sheet.clientWidth + "px";
      mark.style.height = WIDE * sheet.clientWidth * 0.36 + "px";
    }
  }
  async function show(page) {
    state.busy = true; draw();
    try {
      $("page").src = (await api("sign-page", { page })).picture;
      state.page = page; state.spot = null;
      $("sheet").hidden = false;
      say(state.ink ? "" : "Click where your signature should go.");
    } catch (error) { say(error.message); }
    state.busy = false; draw();
  }
  $("choose").onclick = async () => {
    state.busy = true; draw(); say("Choose the document in the window that opened.");
    try {
      const found = await api("sign-choose");
      if (found.cancelled) { say(""); }
      else {
        Object.assign(state, { pages: found.pages, page: 0, spot: null, ink: found.ink || "" });
        $("title").textContent = found.name;
        $("warning").hidden = !state.ink;
        $("warning").textContent = state.ink ? `This looks like ${state.ink}. A signature like mine isn’t valid on that: it needs your pen. Print it and sign it with a pen.` : "";
        if (!found.saved) say("I don’t have your signature yet. You can sign on the pen pad in Welcome.");
        state.busy = false;
        return show(0);
      }
    } catch (error) { say(error.message); }
    state.busy = false; draw();
  };
  $("earlier").onclick = () => show(state.page - 1);
  $("later").onclick = () => show(state.page + 1);
  $("sheet").onclick = event => {
    if (state.busy || state.ink) return;
    const box = $("page").getBoundingClientRect();
    const x = Math.min(Math.max((event.clientX - box.left) / box.width - WIDE / 2, 0), 1 - WIDE);
    const y = Math.min(Math.max((event.clientY - box.top) / box.height - WIDE * 0.18 * box.width / box.height, 0), 0.95);
    state.spot = { x, y };
    say("That’s the spot. Choose Sign here, and I’ll ask for your fingerprint.");
    draw();
  };
  $("sign").onclick = async () => {
    if (!state.spot) return;
    state.busy = true; draw(); say("Waiting for your fingerprint…");
    try {
      const done = await api("sign-place", { page: state.page, x: state.spot.x, y: state.spot.y, wide: WIDE });
      state.spot = null;
      say(`Signed. The copy is “${done.name}”, next to the original.`);
    } catch (error) { say(error.message); }
    state.busy = false; draw();
  };
  $("back").onclick = () => { location.href = "/"; };
  addEventListener("resize", draw);
  if (!token) say("Open this from Winston’s Settings.");
  draw();
})();
