"use strict";
// Winston on his phone. His fingerprint opens it (a passkey), and while it's open that is his yes.
// Nothing is kept on the phone: close the page and it's gone. winston_phone.py on the Pi decides everything.
(() => {
  const $ = id => document.getElementById(id);
  const LOCKED = "locked";
  let code = new URLSearchParams(location.hash.slice(1)).get("add") || "";
  if (location.hash) history.replaceState(null, "", location.pathname);      // the code never stays in the address
  let timer = null, drawn = "", busy = false, pending = [];

  const bytes = text => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(text.length / 4) * 4, "=")), c => c.charCodeAt(0));
  const text64 = buffer => btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  function make(tag, props, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter(Boolean));
    return node;
  }
  async function api(what, body = {}) {
    let answer;
    try {
      answer = await fetch("api/" + what, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    } catch { throw new Error("I can't reach Winston just now. Check your phone's internet, then try again."); }
    const data = await answer.json().catch(() => ({}));
    if (!answer.ok) throw Object.assign(new Error(data.error || "That didn't work. Please try again."), { name: answer.status === 401 ? LOCKED : "Error" });
    return data;
  }

  // ---------------------------------------------------------------- the door
  function door(title, words, button, run, trouble = "") {
    clearTimeout(timer);
    drawn = "";
    $("messages").replaceChildren();
    $("needs").replaceChildren();
    $("room").hidden = true;
    $("door").hidden = false;
    $("doorTitle").textContent = title;
    $("doorText").textContent = words;
    $("doorTrouble").textContent = trouble;
    $("doorButton").hidden = !button;
    $("doorButton").textContent = button;
    $("doorButton").disabled = false;
    $("doorButton").onclick = async () => {
      if (busy) return;
      busy = $("doorButton").disabled = true;
      $("doorTrouble").textContent = "";
      try { await run(); } catch (error) { $("doorTrouble").textContent = plain(error); }
      busy = $("doorButton").disabled = false;
    };
    $("doorTitle").focus();
  }
  /** What the phone itself says when it goes wrong, in words. */
  const plain = error => ({
    NotAllowedError: "I didn't get your fingerprint. Please try again.",
    InvalidStateError: "This phone has already been added. Close this page and open Winston again.",
    NotSupportedError: "This phone can't do this yet. Please switch on a fingerprint or screen lock first.",
    SecurityError: "This page isn't at the right address. Please scan the code on your PC again.",
  })[error.name] || error.message;

  const locked = words => door("Good to see you.", words || "Use your fingerprint to come in.", "Open with my fingerprint", open);

  async function open() {
    const start = await api("open-start");
    if (!start.keys.length) return notAdded();
    const key = await navigator.credentials.get({ publicKey: { challenge: bytes(start.challenge), rpId: start.host, userVerification: "required", timeout: 120000,
      allowCredentials: start.keys.map(id => ({ type: "public-key", id: bytes(id) })) } });
    await api("open-finish", { id: key.id, client_data: text64(key.response.clientDataJSON), authenticator_data: text64(key.response.authenticatorData), signature: text64(key.response.signature) });
    await enter();
  }
  async function add() {
    const start = await api("add-start", { code });
    const key = await navigator.credentials.create({ publicKey: { challenge: bytes(start.challenge), rp: { id: start.host, name: "Winston" },
      user: { id: bytes(start.user), name: "Winston", displayName: "Winston" }, pubKeyCredParams: [{ type: "public-key", alg: -7 }], attestation: "none", timeout: 120000,
      authenticatorSelection: { authenticatorAttachment: "platform", residentKey: "preferred", userVerification: "required" } } });
    await api("add-finish", { id: key.id, client_data: text64(key.response.clientDataJSON), authenticator_data: text64(key.response.getAuthenticatorData()), public_key: text64(key.response.getPublicKey()) });
    code = "";
    door("Your phone is added.", "Put Winston on your home screen: open your browser's menu and choose \u201cAdd to Home screen\u201d or \u201cInstall app\u201d. Then come in with your fingerprint.", "Open with my fingerprint", open);
  }
  const notAdded = () => door("This phone isn't added yet.", "On your PC, open Settings in Winston and choose \u201cWinston on my phone\u201d. Then scan the code with this phone's camera.", "", null);

  // ---------------------------------------------------------------- the room
  async function enter() {
    await look();
    $("door").hidden = true;
    $("room").hidden = false;
    $("talk").scrollTop = $("talk").scrollHeight;
  }
  async function look() {
    clearTimeout(timer);
    draw(await api("look"));
    timer = setTimeout(again, document.hidden ? 15000 : 2000);
  }
  async function again() {
    try { await look(); } catch (error) {
      if (error.name === LOCKED) return locked("I locked myself after 20 quiet minutes. Use your fingerprint to come back in.");
      $("trouble").textContent = error.message;
      timer = setTimeout(again, 5000);
    }
  }
  function draw(now) {
    const known = new Set(now.messages.map(m => m.id));
    pending = pending.filter(m => !known.has("app-" + m.id));
    const shown = JSON.stringify([now.messages, now.thinking, now.needs, now.away, pending]);
    if (shown === drawn) return;
    const talk = $("talk"), atEnd = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 80 || !drawn;
    drawn = shown;
    $("trouble").textContent = "";
    $("away").hidden = !now.away;
    const rows = [...now.messages, ...pending.map(m => ({ who: "you", body: m.text }))].map(m => make("li", { className: m.who === "you" ? "you" : "", textContent: m.body }));
    if (!rows.length) rows.push(make("li", { textContent: `Good to see you${now.name ? ", " + now.name : ""}. What can I do for you?` }));
    if (now.thinking || pending.length) rows.push(make("li", { className: "quiet", textContent: "One moment." }));
    $("messages").replaceChildren(...rows);
    if (!$("needs").contains(document.activeElement) || !now.needs.some(n => n.id === document.activeElement.dataset.need)) $("needs").replaceChildren(...now.needs.map(need));
    if (atEnd) talk.scrollTop = talk.scrollHeight;
  }
  function need(item) {
    const reply = yes => async event => {
      const both = event.target.parentElement.querySelectorAll("button");
      both.forEach(b => { b.disabled = true; });
      try { await api("answer", { id: item.id, yes }); } catch (error) { if (error.name === LOCKED) return locked(error.message); $("trouble").textContent = error.message; }
      event.target.blur();
      again();
    };
    const button = (words, yes, className) => { const b = make("button", { type: "button", className, textContent: words, onclick: reply(yes) }); b.dataset.need = item.id; return b; };
    return make("article", { className: "need" }, make("h2", { textContent: item.title }), item.about && make("p", { textContent: item.about }),
      item.rows.length && make("dl", {}, ...item.rows.map(([term, words]) => make("div", {}, make("dt", { textContent: term }), make("dd", { textContent: words })))),
      make("div", { className: "row" }, button(item.yes || "Yes, go ahead", true, "main"), button(item.no || "No", false, "")));
  }
  $("form").onsubmit = async event => {
    event.preventDefault();
    const text = $("text").value.trim();
    if (!text) return $("text").focus();
    const message = { id: crypto.randomUUID(), text };
    pending.push(message);
    $("text").value = "";
    size();
    try { await api("say", message); } catch (error) {
      pending = pending.filter(m => m !== message);
      if (!$("text").value) $("text").value = text;       // his words stay
      if (error.name === LOCKED) return locked("I locked myself. Use your fingerprint, then press Send again. Your words are still there.");
      drawn = "";
      await look().catch(() => {});
      $("trouble").textContent = error.message;
      return;
    }
    again();
  };
  const size = () => { $("text").style.height = "auto"; $("text").style.height = $("text").scrollHeight + 2 + "px"; };
  $("text").oninput = size;
  $("text").onkeydown = event => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("form").requestSubmit(); } };
  $("lock").onclick = async () => { await api("lock").catch(() => {}); locked("Locked. Use your fingerprint to come back in."); };
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("room").hidden) again(); });

  // ---------------------------------------------------------------- start
  if (!window.PublicKeyCredential) door("Winston", "This browser can't use your fingerprint. Please open this page in Chrome, or in Safari on an iPhone.", "", null);
  else if (code) door("Hello. I'm Winston.", "Let me get to know this phone. I'll ask for your fingerprint, and it never leaves the phone.", "Add this phone", add);
  else enter().catch(error => error.name === LOCKED ? locked() : door("Winston", error.message, "Try again", enter));
})();
