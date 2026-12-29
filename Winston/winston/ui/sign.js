"use strict";
// The page that shows him where his signature would go. Nothing here signs without his own press and his fingerprint.
(() => {
  const hash = new URLSearchParams(location.hash.slice(1)).get("t");
  if (hash) { sessionStorage.setItem("winston-token", hash); history.replaceState(null, "", location.pathname + location.search); }
  const token = sessionStorage.getItem("winston-token") || "";
  const mark = new URLSearchParams(location.search).get("mark") || "";
  const $ = (id) => document.getElementById(id);
  let now = null, done = false;

  async function api(name, body) {
    const r = await fetch("/api/" + name, { method: "POST", headers: { "Content-Type": "application/json", "X-Winston-Token": token }, body: JSON.stringify({ mark, ...(body || {}) }) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok || data.error) throw new Error(data.error || "That didn’t work.");
    return data;
  }
  function over(text) {
    done = true;
    for (const id of ["signYes", "signNo", "signBack", "signNext", "signDate"]) $(id).disabled = true;
    $("signPage").style.cursor = "default";
    $("signSaid").textContent = text;
  }
  function draw(d) {
    now = d;
    $("signTitle").textContent = "Sign “" + d.name + "”?";
    $("signAbout").textContent = (d.placed
      ? (d.how === "field" ? "The document has its own place for a signature. It’s in the box" : d.how === "words" ? "I’d sign in the box" : "You chose the place in the box")
        + ", on page " + d.page + " of " + d.pages + ". Click anywhere on the page to move it."
      : "This page doesn’t show where to sign. Click the place where your signature should go.")
      + " The signed copy will be “" + d.saved_as + "”.";
    $("signImage").src = d.image;
    $("signYes").disabled = !d.placed;
    $("signBack").disabled = d.page <= 1; $("signNext").disabled = d.page >= d.pages;
    if (d.date) $("signDate").checked = true;
  }
  async function ask(name, body) {
    if (done) return;
    try { draw(await api(name, body)); $("signSaid").textContent = ""; }
    catch (error) { over(error.message); }
  }
  $("signPage").onclick = (e) => {
    if (done || !now) return;
    const box = $("signImage").getBoundingClientRect();
    ask("sign-move", { page: now.page - 1, across: (e.clientX - box.left) / box.width, down: (e.clientY - box.top) / box.height });
  };
  $("signBack").onclick = () => now && ask("sign-move", { page: now.page - 2 });
  $("signNext").onclick = () => now && ask("sign-move", { page: now.page });
  $("signNo").onclick = async () => { try { over((await api("sign-cancel")).message); } catch (error) { over(error.message); } };
  $("signYes").onclick = async () => {
    if (done) return;
    $("signYes").disabled = true;
    $("signSaid").textContent = "Windows is asking for your fingerprint…";
    try { over((await api("sign-confirm", { date: $("signDate").checked })).message); }
    catch (error) {
      // A fingerprint that wasn't given leaves the page as it was, so he can try again; anything else ends it.
      if (/fingerprint|Windows Hello/i.test(error.message)) { $("signSaid").textContent = error.message; $("signYes").disabled = false; }
      else over(error.message);
    }
  };
  ask("sign-page");
})();
