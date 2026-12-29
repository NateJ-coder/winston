"use strict";
// Settings. Today (desk/index.html) has his day, Winston's questions and Winston's work.
(() => {
  const hashToken = new URLSearchParams(location.hash.slice(1)).get("t");
  const wanted = hashToken ? (new URLSearchParams(location.hash.slice(1)).get("open") || "") : location.hash.slice(1);          // "/#files" opens that setting
  if (hashToken) { sessionStorage.setItem("winston-token", hashToken); history.replaceState(null, "", "/" + location.search); }
  const token = sessionStorage.getItem("winston-token") || "";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let last = null, failures = 0;

  async function api(name, body) {
    const r = await fetch("/api/" + name, { method: "POST", headers: { "Content-Type": "application/json", "X-Winston-Token": token }, body: JSON.stringify(body || {}) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok || data.error) throw new Error(data.error || "Request failed");
    return data;
  }
  function toast(t) { const el = $("toast"); el.textContent = t; el.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("show"), 4500); }
  async function act(name, body, ok) { try { const d = await api(name, body); if (ok && !d.cancelled) toast(ok); await refresh(); return d; } catch (e) { toast(e.message); refresh(); } }

  // ---------------------------------------------------------------- his settings
  $("retryBtn").onclick = () => act("retry", {}, "Trying again");
  $("restartWelcome").onclick = async () => {
    if (!confirm("Restart Welcome? Your saved preferences and Microsoft connections will be kept.")) return;
    try {
      await api("welcome-restart", { confirm: true });
      location.href = "/Welcome%20UI/welcome.html#t=" + encodeURIComponent(token);
    } catch (error) { toast(error.message); }
  };
  $("quitBtn").onclick = () => { if (confirm("Turn Winston off?\n\nHe won't do anything on this PC until you open him again.")) api("quit").catch(() => {}); };
  $("deleteSignature").onclick = () => confirm("Delete your signature from this PC?") && act("signature-delete", {}, "Deleted. I don't have your signature any more.");
  $("signinBegin").onclick = async () => {
    $("signinBegin").disabled = true;
    $("signinTrouble").textContent = "";
    toast("Windows is asking for your fingerprint or PIN.");
    try { const d = await api("signin-begin"); toast(`You're signed in until ${d.until}.`); } catch (error) { $("signinTrouble").textContent = error.message; }
    $("signinBegin").disabled = false;
    refresh();
  };
  $("signinEnd").onclick = () => act("signin-end", {}, "You're signed out. I'll ask each time.");
  $("saveAbout").onclick = async () => { await act("welcome-settings", { settings: { about: $("aboutWords").value } }, "Saved. I'll go by that."); delete $("aboutWords").dataset.edited; };
  $("aboutWords").oninput = () => { $("aboutWords").dataset.edited = "1"; };
  $("tapSettings").onclick = () => { location.href = "/Welcome%20UI/taps.html#t=" + encodeURIComponent(token); };
  $("meetingConfirm").onclick = async () => {
    try {
      const result = await api("meeting-confirm-start");
      toast(result.error || "Meeting recording confirmed.");
    } catch (error) { toast(error.message); }
  };
  $("meetingDecline").onclick = () => act("meeting-decline");
  $("openDrafts").onclick = () => act("open-drafts");
  $("chooseFolder").onclick = () => act("choose-folder", {}, "Saved. I'll look in that folder from now on.");
  $("addFolder").onclick = () => act("add-folder", {}, "Added. I'll look there too.");
  $("addUsual").onclick = () => act("add-usual-folders", {}, "Added the ones that are on this PC.");
  $("moreFolders").onclick = (e) => { const id = e.target && e.target.dataset && e.target.dataset.forget; if (id) act("remove-folder", { id }, "Removed. I won't look there any more."); };
  $("startAtSignIn").onchange = (e) => act("start-at-sign-in", { enabled: e.target.checked }, e.target.checked ? "I'll start by myself when this PC is turned on." : "I won't start by myself.");
  $("screenAnalysis").onchange = (e) => act("screen-analysis", { enabled: e.target.checked }, e.target.checked ? "Tap three times to show me a part, or type “show me where” in Ask Winston." : "I won't look at your screen.");
  $("screenAi").onchange = (e) => act("screen-ai", { enabled: e.target.checked }, e.target.checked ? "I'll explain what you show me." : "Nothing on your screen will be sent to Claude.");
  $("helperOn").onchange = (e) => act("helper", { enabled: e.target.checked }, e.target.checked ? "Claude will step in when I'm stuck." : "I'll stop when I'm stuck, and tell you.");
  $("learnDay").onchange = async (e) => { await act("notebook-learn", { enabled: e.target.checked }, e.target.checked ? "I'll start today. Give me a few days." : "I've stopped. What I already know is still here."); notebook(); };
  $("forgetAll").onclick = async () => { if (confirm("Forget everything in my notebook?\n\nThat's what you asked for, what you told me and what I know about your day. I can't bring it back.")) { await act("notebook-forget", { all: true }, "Forgotten."); notebook(); } };
  // ---- which of his Outlook calendars are read
  let calendarBox = "", calendarAsked = 0;
  function drawCalendars(d) {
    calendarBox = d.accounts[0] || "";
    $("calendars").hidden = !calendarBox;
    const may = d.standing === "ready";
    $("calendarAdd").hidden = !may;
    $("calendarAbout").textContent = may ? "I only read these. I never add or change anything in a calendar somebody shares with you, and a private appointment in one I only call “busy”."
      : d.standing === "refused" ? "Microsoft hasn’t agreed to shared calendars yet. Press the button above and finish the Microsoft page. If it asks for an administrator, tell Nate."
      : "To let me read calendars other people share with you, open “Choose exactly what I may use” above, tick “Shared calendars” and press the button below it.";
    $("calendarRows").replaceChildren(...d.calendars.filter(c => c.may).map(c => {
      const row = document.createElement("div"); row.className = "row";
      const tick = document.createElement("label"); tick.className = "switch";
      const input = document.createElement("input"); input.type = "checkbox"; input.checked = c.on;
      input.onchange = async () => { try { await api("calendar-switch", { mailbox: c.mailbox, key: c.key, on: input.checked }); } catch (error) { input.checked = !input.checked; $("calendarSaid").textContent = error.message; } };
      const name = document.createElement("span"); name.textContent = c.name[0].toUpperCase() + c.name.slice(1);
      const whose = document.createElement("span"); whose.className = "muted"; whose.textContent = c.shared || c.main ? " " + c.address : "";
      const words = document.createElement("span"); words.append(name, whose); words.className = "calendar-name";
      tick.append(input, document.createElement("span"), words); row.append(tick);
      if (c.added) {
        const gone = document.createElement("button"); gone.type = "button"; gone.className = "text-button danger"; gone.textContent = "Remove"; gone.setAttribute("aria-label", "Remove " + c.name);
        gone.onclick = () => calendars("calendar-remove", { mailbox: c.mailbox, address: c.address });
        row.append(gone);
      }
      return row;
    }));
    $("calendarSaid").textContent = d.message || (d.missing ? "I couldn’t get the whole list from Microsoft just now. Close this card and open it again to retry." : "");
  }
  async function calendars(name = "calendars", body = {}) {
    calendarAsked = Date.now();
    try { drawCalendars(await api(name, body)); return true; } catch (error) { $("calendars").hidden = false; $("calendarSaid").textContent = error.message; return false; }
  }
  $("calendarForm").onsubmit = async (e) => {
    e.preventDefault();
    const address = $("calendarAddress").value.trim();
    if (!address) return;
    $("calendarSaid").textContent = "Asking Microsoft…";
    if (await calendars("calendar-add", { mailbox: calendarBox, address })) $("calendarAddress").value = "";
  };
  $("microsoft").addEventListener("toggle", () => { if ($("microsoft").open) calendars(); });
  document.addEventListener("m365:status", (e) => { if ($("microsoft").open && !e.detail.working && Date.now() - calendarAsked > 4000) calendars(); });
  // ---- his other mailboxes
  let mailInfo = null, mailCert = "", mailDrawn = "";
  function mailKind() {
    if (!mailInfo) return;
    const kind = $("mailboxKind").value, preset = mailInfo.presets[kind], proton = kind === "proton";
    $("mailboxAddress").value = preset.address;
    $("mailboxImapHost").value = preset.imap_host; $("mailboxImapPort").value = preset.imap_port;
    $("mailboxSmtpHost").value = preset.smtp_host; $("mailboxSmtpPort").value = preset.smtp_port;
    $("mailboxImapHost").readOnly = $("mailboxSmtpHost").readOnly = proton;
    $("mailboxCertRow").hidden = !proton;
    $("mailboxMayRead").checked = !proton;
    $("mailboxPasswordLabel").textContent = proton ? "The Bridge’s own password for this mailbox (in the Bridge, under Mailbox details), not your Proton password" : "Password";
    $("mailboxAbout").textContent = proton
      ? "Proton Mail Bridge must be running on this PC, as it is for Outlook. I only accept the certificate the Bridge exported: in the Bridge, open Settings, Advanced settings, Export TLS certificates, then choose cert.pem here."
      : "The server names are the usual ones for fuzio.co.za. Change them only if Nate says so.";
    mailAbout();
  }
  function mailAbout() {
    const shared = $("mailboxAddress").value.trim().toLowerCase() === "admin@fuzio.co.za";
    $("mailboxReadAbout").textContent = (shared ? mailInfo.shared + " " : "") + mailInfo.anthropic;
  }
  function drawMail(info) {
    const first = !mailInfo; mailInfo = info;
    if (first) mailKind();
    const drawn = JSON.stringify(info.added);
    if (drawn === mailDrawn) return;
    mailDrawn = drawn;
    $("mailboxRows").replaceChildren(...info.added.map(box => {
      const row = document.createElement("div"); row.className = "row";
      const name = document.createElement("strong"); name.textContent = box.address;
      const tick = document.createElement("label"); tick.className = "switch";
      const input = document.createElement("input"); input.type = "checkbox"; input.checked = box.may_read;
      input.onchange = async () => { try { await api("mailbox-read", { id: box.id, may_read: input.checked }); } catch (error) { $("mailboxSaid").textContent = error.message; } };
      tick.append(input, document.createElement("span"), "Winston may read this");
      const gone = document.createElement("button"); gone.type = "button"; gone.className = "text-button danger"; gone.textContent = "Remove";
      gone.onclick = async () => { try { $("mailboxSaid").textContent = (await api("mailbox-remove", { id: box.id })).message; } catch (error) { $("mailboxSaid").textContent = error.message; } };
      const about = document.createElement("p"); about.className = "muted"; about.textContent = (box.shared ? info.shared + " " : "") + info.anthropic;
      const wrap = document.createElement("div"); row.append(name, tick, gone); wrap.append(row, about);
      return wrap;
    }));
  }
  $("mailboxKind").onchange = mailKind;
  $("mailboxAddress").oninput = () => mailInfo && mailAbout();
  $("mailboxCert").onclick = async () => {
    try { const d = await api("mailbox-certificate", {}); if (d.path) { mailCert = d.path; $("mailboxCertName").textContent = d.path.split(/[\\/]/).pop(); } }
    catch (error) { $("mailboxSaid").textContent = error.message; }
  };
  $("mailboxForm").onsubmit = async (e) => {
    e.preventDefault();
    const password = $("mailboxPassword").value; $("mailboxPassword").value = "";
    $("mailboxSaid").textContent = "Trying it…";
    try {
      const d = await api("mailbox-add", { kind: $("mailboxKind").value, address: $("mailboxAddress").value, password, imap_host: $("mailboxImapHost").value, imap_port: $("mailboxImapPort").value,
        smtp_host: $("mailboxSmtpHost").value, smtp_port: $("mailboxSmtpPort").value, certificate: mailCert, may_read: $("mailboxMayRead").checked });
      $("mailboxSaid").textContent = d.message; $("mailboxAdd").open = false;
    } catch (error) { $("mailboxSaid").textContent = error.message; }
  };
  // ---------------------------------------------------------------- people I know
  let suggested = [];
  function drawPeople(d) {
    if (!d || !d.people) return;
    const row = (p, more) => { const li = document.createElement("li"); li.append(p.name + "  "); const a = document.createElement("span"); a.className = "muted"; a.textContent = p.address + (more || ""); li.append(a); return li; };
    $("peopleNow").textContent = d.proposed.length ? "Nate has a suggestion" : d.people.length ? `${d.people.length} ${d.people.length === 1 ? "person" : "people"}` : "Nobody yet";
    $("peopleRows").replaceChildren(...d.people.map(p => { const li = row(p), b = document.createElement("button"); b.type = "button"; b.className = "text-button danger"; b.textContent = "Remove"; b.setAttribute("aria-label", "Remove " + p.name);
      b.onclick = async () => { if (confirm(`Forget ${p.name}'s address?`)) drawPeople(await act("people-remove", { name: p.name }, "Forgotten")); }; li.append(" ", b); return li; }));
    suggested = d.proposed.map(p => [p.name, p.address]);
    $("peopleProposed").hidden = !suggested.length;
    $("peopleProposedRows").replaceChildren(...d.proposed.map(p => row(p, p.now ? ` (now ${p.now})` : "")));
  }
  $("peopleForm").onsubmit = async (e) => { e.preventDefault(); const d = await act("people-add", { name: $("personName").value, address: $("personAddress").value }, "Added"); if (d) { $("personName").value = $("personAddress").value = ""; drawPeople(d); } };
  $("peopleYes").onclick = async () => drawPeople(await act("people-proposed", { yes: true, rows: suggested }, "Added"));
  $("peopleNo").onclick = async () => drawPeople(await act("people-proposed", { yes: false, rows: suggested }, "All right. Nobody was added."));
  api("people").then(drawPeople).catch(() => {});
  $("people").addEventListener("toggle", () => { if ($("people").open) api("people").then(drawPeople).catch(() => {}); });
  $("updateForm").onsubmit = async (e) => { e.preventDefault(); const key = $("updateKey").value.trim(); if (!key) return; $("updateKey").value = ""; await act("update-key", { key }, "Key saved"); };
  $("updateForget").onclick = () => confirm("Remove the update key from this PC?") && act("update-key", {}, "Key removed");
  $("updateCheck").onclick = async () => { $("updateCheck").disabled = true; try { const d = await act("update-check", {}, ""); if (d && d.message) toast(d.message); } finally { $("updateCheck").disabled = false; } };
  $("nateNumberForm").onsubmit = async (e) => {
    e.preventDefault();
    try { const d = await api("nate-number", { number: $("nateNumber").value }); $("nateNumberSaid").textContent = d.error || d.message || ""; if (!d.error) $("nateNumber").value = ""; }
    catch (error) { $("nateNumberSaid").textContent = error.message || "I couldn’t save that just now."; }
  };
  $("aiForm").onsubmit = async (e) => { e.preventDefault(); const key = $("aiKey").value.trim(); if (!key) return; $("aiKey").value = ""; await act("ai-key", { key }, "Key saved"); };
  $("aiForget").onclick = () => confirm("Remove the Claude key from this PC?") && act("ai-key", {}, "Key removed");
  $("tubeForm").onsubmit = async (e) => { e.preventDefault(); const key = $("tubeKey").value.trim(); if (!key) return; $("tubeKey").value = ""; await act("youtube-key", { key }, "Key saved"); };
  $("tubeForget").onclick = () => confirm("Remove the YouTube key from this PC?") && act("youtube-key", {}, "Key removed");
  $("cameraChecks").onchange = (e) => act("camera-settings", { enabled: e.target.checked },
    e.target.checked ? "Saved. It starts once my desk unit agrees and your face is saved." : "The camera is off here. I'm telling my desk unit too.");
  $("deleteFace").onclick = () => confirm("Delete your face from Winston?") && act("camera-delete", {}, "I've asked my desk unit to delete it. I'll show here when it's done.");

  // ---------------------------------------------------------------- for Nate
  $("pauseBtn").onclick = () => last && (last.worker.paused ? act("resume", {}, "Resumed") : act("pause", {}, "Paused. Winston won't take new work."));
  $("createSample").onclick = () => act("create-sample", {}, "Synthetic sample folder created and selected");
  $("wholePc").onchange = (e) => act("index-scope", { scope: e.target.checked ? "whole_pc" : "approved_roots" }, "PC indexing scope updated");
  $("demoSubmit").onclick = async () => { const d = await act("demo-submit"); if (d) toast(d.new ? `Simulated Pi queued ${d.job_id}` : `Already requested as ${d.job_id}. No duplicate.`); };
  $("demoLink").onclick = () => act("demo-link", { up: !last.demo.link_up }, last.demo.link_up ? "Simulated connection dropped" : "Simulated connection restored");
  $("demoIdentity").onclick = () => act("demo-identity", { changed: !last.demo.identity_changed });
  $("demoRedeliver").onclick = () => { const j = last.jobs[0]; if (!j) return toast("No job yet"); act("demo-redeliver", { job_id: j.id }, "Simulated Pi re-sent " + j.id); };
  $("demoReset").onclick = () => confirm("Clear the simulated job queue? Drafts already on disk are kept.") && act("demo-reset", {}, "Demo queue cleared");
  $("useDemo").onclick = () => act("use-demo", {}, "Using local demo");
  $("copyAk").onclick = () => { navigator.clipboard.writeText($("akLine").value); toast("Copied"); };
  $("enrollForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    $("enrollMsg").textContent = "Reading the Pi identity…";
    try {
      const d = await api("enroll-scan", Object.fromEntries(f));
      $("fpList").innerHTML = d.fingerprints.map((k) => `<li>${esc(k.type)} ${esc(k.fingerprint)}</li>`).join("");
      $("akLine").value = d.authorized_keys_line; $("enrollStep2").hidden = false;
      $("enrollMsg").textContent = "Compare with the fingerprint shown on the Pi before confirming.";
    } catch (err) { $("enrollMsg").textContent = err.message; }
  };
  $("enrollConfirm").onclick = async () => {
    try { await api("enroll-confirm", { fingerprint: $("fpConfirm").value }); $("enrollMsg").textContent = "Enrolled. Winston is connecting to the Pi."; $("enrollStep2").hidden = true; refresh(); }
    catch (err) { $("enrollMsg").textContent = err.message; }
  };

  // ---------------------------------------------------------------- how he likes things (Winston/winston/preferences.py)
  function likeRow(row) {
    const id = "like-" + row.key, about = row.about ? `<small>${esc(row.about)}</small>` : "", words = `<span>${esc(row.name)}${about}</span>`;
    if (row.choices.length === 2 && row.choices[0].value === "off")
      return `<label class="switch like"><input type="checkbox" id="${id}" data-like="${row.key}" ${row.value === "on" ? "checked" : ""}><span></span>${words}</label>`;
    // The voices made for him live on the desk unit. When it hasn't answered with them, say so and let him ask again.
    if (row.kind === "voice" && !row.choices.length)
      return `<div class="like">${words}<em id="voiceNone">I can’t reach my voices on the desk just now. <button type="button" class="text-button" data-voice-again>Try again</button></em></div>`;
    const field = row.kind === "text" ? `<input type="text" maxlength="40" id="${id}" data-like="${row.key}" value="${esc(row.value)}">`
      : row.kind === "time" ? `<input type="time" id="${id}" data-like="${row.key}" value="${esc(row.value)}">`
        : `<select id="${id}" data-like="${row.key}">${row.value === "" ? `<option value="">Choose one</option>` : ""}${row.choices.map((c) => `<option value="${esc(c.value)}" ${c.value === row.value ? "selected" : ""}>${esc(c.label)}</option>`).join("")}</select>`;
    // A voice can be heard before it is chosen: one short line through the speaker on his desk.
    const listen = row.kind === "voice" ? `<div class="like listen"><span></span><span><button type="button" class="text-button" id="voiceListen" data-voice-listen="${id}">Listen</button> <em id="voiceHeard" role="status"></em></span></div>` : "";
    return `<label class="like" for="${id}">${words}${field}</label>${listen}`;
  }
  async function likes() {
    let p;
    try { p = await api("preferences"); } catch { return; }
    const drawn = JSON.stringify(p);
    if (drawn === likes.drawn || document.activeElement?.matches("input[data-like]:not([type=checkbox])")) return;
    likes.drawn = drawn;
    likes.rows = Object.fromEntries(p.groups.flatMap((g) => g.rows.map((r) => [r.key, r])));
    const open = [...document.querySelectorAll("#likeRows details[open]")].map((d) => d.id);
    const focus = document.activeElement?.id, rows = (id) => p.groups.find((g) => g.id === id).rows.map(likeRow).join("");
    $("likeRows").innerHTML = p.groups.filter((g) => !["taps", "keys"].includes(g.id))
      .map((g) => `<details class="inner" id="group-${g.id}" ${open.includes("group-" + g.id) ? "open" : ""}><summary>${esc(g.title)}</summary>${rows(g.id)}</details>`).join("");
    $("tapRows").innerHTML = rows("taps");
    $("keyRows").innerHTML = rows("keys");
    const hush = likes.rows.quiet_key;
    now("typedNow", hush.value === "off" ? "Short lines to type" : `${hush.choices.find((c) => c.value === hush.value).label} hushes me`);
    if (focus?.startsWith("like-")) $(focus)?.focus();
  }
  function said(result) {
    $("likeSaid").replaceChildren(Object.assign(document.createElement("p"), { textContent: result.said }));
    const add = (text, run) => { const b = Object.assign(document.createElement("button"), { type: "button", className: "button secondary", textContent: text }); b.onclick = run; $("likeSaid").append(b); };
    for (const pick of result.choices || []) add(pick.label, async () => { const d = await act("preference-set", { key: pick.key, value: pick.value }); if (d) said({ said: "Done. " + d.said, undo: d.changed }); likes(); });
    if (result.undo) add("Undo", async () => { const d = await act("preference-undo"); if (d) said(d); likes(); });
  }
  // The microphones on his desk: ask how they stand, or switch them as a tap would.
  for (const [id, body] of [["deskMicCheck", {}], ["deskMicToggle", { do: "toggle" }], ["deskMicHear", { do: "hear" }]]) $(id).onclick = async () => {
    $("deskMicSaid").textContent = body.do === "hear" ? "Say a few words now. I’m listening for ten seconds, and nothing you say is kept." : "Asking my desk unit…";
    try { const d = await api("desk-microphones", body); $("deskMicSaid").textContent = d.said; }
    catch { $("deskMicSaid").textContent = "I can’t reach my microphones on the desk just now."; }
    refresh();
  };
  let listening = 0;
  document.addEventListener("click", async (e) => {
    const listen = e.target.closest?.("[data-voice-listen]");
    if (!listen) return;
    const voice = $(listen.dataset.voiceListen)?.value, note = $("voiceHeard"), turn = ++listening;
    if (!voice) { note.textContent = "Choose a voice first."; return; }
    listen.textContent = "Playing…";
    note.textContent = "";
    try { await api("voice-stop", {}); } catch { /* nothing was playing, or the desk unit is away: the next call says so */ }
    try {
      await api("voice-preview", { voice });
      if (turn === listening && listen.isConnected) listen.textContent = "Listen again";
    } catch {
      if (turn !== listening) return;                 // he pressed again meanwhile; that press speaks for itself
      const button = $("voiceListen") || listen;
      button.textContent = "Try again";
      ($("voiceHeard") || note).textContent = "I can’t reach my speaker just now.";
    }
  });
  document.addEventListener("click", async (e) => {
    const again = e.target.closest?.("[data-voice-again]");
    if (!again) return;
    again.disabled = true;
    again.textContent = "Asking…";
    try { const d = await api("voice-refresh", {}); toast(d.reached ? "Here are my voices." : d.said); } catch (err) { toast(err.message); }
    likes.drawn = ""; likes();
  });
  document.addEventListener("change", async (e) => {
    const key = e.target.dataset?.like;
    if (!key) return;
    const value = e.target.type === "checkbox" ? (e.target.checked ? "on" : "off") : (likes.rows[key].choices.find((c) => String(c.value) === e.target.value)?.value ?? e.target.value);
    const d = await act("preference-set", { key, value });
    if (d) toast(d.said);
    likes.drawn = ""; e.target.matches("[type=text]") && e.target.blur(); likes();
  });
  $("likeForm").onsubmit = async (e) => {
    e.preventDefault();
    const text = $("likeText").value.trim();
    if (!text) return;
    try {
      const d = await api("preference-say", { text });
      said(d.handled ? d : { said: "I'm not sure which setting you mean. They're all below." });
      if (d.handled) $("likeText").value = "";
    } catch (error) { said({ said: error.message }); }
    likes();
  };
  likes(); setInterval(likes, 4000);

  // ---------------------------------------------------------------- his voice and his phone (Winston/winston/itshim.py)
  $("learnFace").onclick = () => { location.href = "/Welcome%20UI/welcome.html?face#t=" + encodeURIComponent(token); };
  $("learnVoice").onclick = () => { location.href = "/Welcome%20UI/welcome.html?voice#t=" + encodeURIComponent(token); };
  $("deleteVoice").onclick = () => confirm("Delete your voice from Winston?") && act("voiceid-forget", {}, "Deleted. I don't know your voice any more.");
  async function phones() {
    clearTimeout(phones.t);
    if (!$("phone").open) return;
    let p;
    try { p = await api("phone-status"); $("phoneTrouble").textContent = ""; } catch (error) {
      now("phoneNow", ""); $("phoneTrouble").textContent = error.message; $("phoneCode").hidden = true; return;
    }
    if (!p.waiting) { if (!$("phoneCode").hidden && p.phones.length) toast("Your phone is added."); $("phoneCode").hidden = true; }
    now("phoneNow", p.phones.length ? "Added" : "Not added", p.phones.length ? "ok" : "");
    $("addPhone").textContent = p.phones.length ? "Add another phone" : "Add my phone";
    $("addPhone").hidden = !$("phoneCode").hidden;
    $("phoneList").innerHTML = p.phones.map((k) => `<div class="kv"><span class="k">Added on</span><span class="v">${when(k.added)} <button class="text-button danger" type="button" data-unphone="${esc(k.id)}">Remove</button></span></div>`).join("");
    phones.t = setTimeout(phones, p.waiting ? 2000 : 15000);
  }
  $("phone").addEventListener("toggle", phones);
  $("addPhone").onclick = async () => {
    $("phoneTrouble").textContent = "";
    try {
      const d = await api("phone-add");
      $("phonePicture").innerHTML = d.picture;              // drawn by this PC from its own link
      $("phonePicture").firstElementChild?.setAttribute("role", "img");
      $("phonePicture").firstElementChild?.setAttribute("aria-label", "A code for your phone's camera");
      $("phoneWait").textContent = `It works once, for the next ${d.minutes} minutes.`;
      $("phoneCode").hidden = false;
      phones();
    } catch (error) { $("phoneTrouble").textContent = error.message; }
  };
  document.addEventListener("click", async (e) => {
    const id = e.target.dataset?.unphone;
    if (!id || !confirm("Remove this phone? It won't open Winston any more.")) return;
    await act("phone-remove", { id }, "Removed.");
    phones();
  });

  // ---------------------------------------------------------------- the notebook
  const when = (at) => new Date(at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
  const list = (rows) => `<ul class="notes">${rows.join("")}</ul>`;
  async function notebook() {
    let n;
    try { n = await api("notebook"); } catch { return; }
    const drawn = JSON.stringify(n);
    if (drawn === notebook.drawn) return;
    notebook.drawn = drawn;
    $("learnDay").checked = n.learning;
    const known = n.lessons.length + n.files;
    now("notebookNow", known ? `${known} thing${known === 1 ? "" : "s"} noted` : n.learning ? "Learning" : "Nothing yet");
    $("notebookBody").innerHTML =
      `<h3>Your usual day</h3>` + (n.programs.length ? list(n.programs.map((p) => `<li><strong>${esc(p.name)}</strong><span>${esc(p.text)}</span></li>`))
        : `<p class="muted">${n.learning ? "I need to see a program on three different days before I list it." : "Switched off."}</p>`) +
      (n.often.length ? `<h3>What you often ask for</h3>` + list(n.often.map((o) => `<li><strong>${esc(o.asked)}</strong><span>${o.times} times in the last month</span></li>`)) : "") +
      `<h3>What you've told me</h3>` + (n.lessons.length ? list(n.lessons.map((l) => `<li><strong>${esc(l.note)}</strong><span>About “${esc(l.asked)}”, ${when(l.at)}</span><button class="text-button" type="button" data-forget="${l.id}">Forget this</button></li>`))
        : `<p class="muted">Nothing yet. When I get something wrong, press “Not right” next to it in Winston's work.</p>`);
    $("weekLine").textContent = n.week.asked ? `${n.week.asked} asked, ${n.week.worked} worked, ${n.week.missed} to look at.` : "Nothing asked in the last 7 days.";
    $("weekMisses").innerHTML = n.misses.map((m) => `<li><strong>${esc(m.asked)}</strong><span>${esc(m.why)}${m.help ? ` Claude's advice: ${esc(m.help)}` : ""}</span></li>`).join("");
    $("routeNote").textContent = n.suggestions.length ? "Claude worked these out on a website. Check the steps, then let Winston use them. After that he does it the same way each time, without Claude."
      : "Nothing waiting. When Claude works out a new task on a website, it shows here for you to approve.";
    $("routeList").innerHTML = n.suggestions.map((r) => `<div class="route"><strong>${esc(r.name)}</strong><ol>${r.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
      <div class="row"><button class="button secondary" type="button" data-keep="${esc(r.name)}">Use this from now on</button><button class="text-button danger" type="button" data-drop="${esc(r.name)}">Throw away</button></div></div>`).join("");
  }
  document.addEventListener("click", async (e) => {
    const { forget, keep, drop } = e.target.dataset || {};
    if (forget) await act("notebook-forget", { id: Number(forget) }, "Forgotten.");
    else if (keep) await act("notebook-route-keep", { name: keep }, "Saved. Winston will do it this way.");
    else if (drop) await act("notebook-route-drop", { name: drop }, "Thrown away.");
    else return;
    notebook();
  });
  notebook(); setInterval(notebook, 15000);

  // ---------------------------------------------------------------- drawing
  /** One line at the top: all is well, or the one thing to do about it. */
  function headline(s, broken) {
    const w = s.worker;
    if (w.paused) return "I'm paused. Nate can start me again below.";
    if (w.code === "identity_changed") return "My desk unit doesn't look the same as before, so I've stopped to be safe. Please tell Nate.";
    if (w.code === "auth_failed") return "My desk unit won't let this PC in. Please tell Nate.";
    if (w.code === "reconnecting") return "I can't reach my desk unit just now. I keep trying.";
    if (w.code === "not_setup") return "My desk unit isn't connected yet. Nate can do that below.";
    if (s.mode === "demo") return "Practice: my desk unit isn't connected yet.";
    if (broken) return "I'm working, but there's something for Nate to look at below.";
    return w.code === "connected" ? "Everything is working." : "Connecting to my desk unit…";
  }
  /** What a closed row says. `state` is ok, attention or empty; the words carry the meaning. */
  function now(id, text, state = "") { $(id).textContent = text; $(id).dataset.state = state; }
  /** Where his tea page is: beside the other desk pages in the installed app, at the top when run from the source. */
  async function teaPage() {
    for (const page of ["/Desk/Today%20UI/asleep.html", "/Today%20UI/asleep.html"]) {
      try { if ((await fetch(page)).ok) return page; } catch { /* the next one */ }
    }
    return "about:blank";
  }
  addEventListener("message", (e) => { if (e.data === "winston-3d-ready") $("asleep").classList.add("three-d"); });
  function render(s) {
    last = s;
    if ($("asleep").hidden === Boolean(s.resting)) {     // he has gone to rest, or was woken
      $("asleep").hidden = !s.resting;
      // The real Winston has his tea once (desk/Today UI/asleep.html). His still picture is underneath, in case 3D cannot load.
      $("asleep").classList.remove("three-d");
      $("asleepWinston").src = "about:blank";
      if (s.resting) teaPage().then((page) => { if (!$("asleep").hidden) $("asleepWinston").src = page; });
    }
    const w = s.worker, demo = s.mode === "demo";
    $("demoBanner").hidden = !demo;
    $("retryBtn").hidden = !["reconnecting", "auth_failed"].includes(w.code);

    const accounts = s.microsoft365?.accounts || [], signedIn = accounts.filter((a) => a.state === "signed_in");
    const trouble = accounts.some((a) => ["needs_sign_in", "check_setup"].includes(a.readiness));
    now("m365Now", trouble ? "Please sign in again" : signedIn.length ? "Connected" : "Not connected", trouble ? "attention" : signedIn.length ? "ok" : "");

    const r = s.roots.sample;
    now("filesNow", !r ? "No folder chosen" : r.available ? r.label : "I can't find the folder", r ? (r.available ? "ok" : "attention") : "");
    $("folderInfo").innerHTML = r
      ? `<span class="k">Folder</span><span class="v">${esc(r.label)}</span><span class="k">Where</span><span class="v">${esc(r.path)}</span>` +
        (r.available ? "" : `<span class="k">Problem</span><span class="v bad-text">It has been moved or renamed. Choose it again and I'll carry on.</span>`)
      : "";
    const more = Object.entries(s.roots).filter(([id]) => id !== "sample");
    $("moreFolders").innerHTML = more.map(([id, f]) => `<div class="kv"><span class="k">Also</span><span class="v">${esc(f.label)} <span class="muted">${esc(f.path)}</span>` +
      (f.available ? "" : ` <span class="bad-text">I can't find it now.</span>`) + ` <button class="button secondary" type="button" data-forget="${esc(id)}">Remove</button></span></div>`).join("");
    $("draftsInfo").innerHTML = `<span class="k">Drafts go to</span><span class="v">${esc(s.drafts_dir)}</span>`;

    $("startAtSignIn").checked = s.start_at_sign_in;
    if (s.mailboxes) drawMail(s.mailboxes);
    if (s.updates) {
      const u = s.updates;
      $("updateNow").textContent = [u.version ? `This is ${u.version}.` : "", !u.on ? "Updates aren't set up in this build yet." : !u.key_saved ? "Save the key first." : u.ready ? `${u.ready} is ready and waits for a yes in Today.` : "",
        u.outcome ? `Last: ${u.outcome}` : ""].filter(Boolean).join(" ");
      $("updateForget").hidden = !u.key_saved;
      $("updateCheck").disabled = !u.on || !u.key_saved || u.busy;
    }
    $("nateNumberNow").textContent = s.nate_alert_number
      ? "WhatsApp alerts about limits and faults go to " + s.nate_alert_number + ", set here."
      : "WhatsApp alerts about limits and faults go to the number Nate gave when my desk unit was first set up. Type another here to change it.";
    $("screenAnalysis").checked = !!s.capabilities.screen_analysis_enabled;
    $("screenAi").checked = !!s.capabilities.screen_ai_enabled;
    $("screenAiNote").textContent = !s.capabilities.ai_key_saved ? "This needs a Claude key first. Nate can add it below."
      : "What you show me, or agree to let me watch, is sent to Anthropic, the company that makes Claude. I never send anything that looks like a password or a card number.";
    $("helperOn").checked = !!s.capabilities.helper_enabled;
    $("helperNote").textContent = !s.capabilities.ai_key_saved ? "This needs a Claude key first. Nate can add it below."
      : "Claude is told what I was trying to do and what went wrong. On a website, it also sees the page I'm working on. While you sign in, it never sees what you type.";
    $("aiTag").textContent = s.capabilities.ai_key_saved ? "KEY SAVED" : "NO KEY";
    $("aiTag").className = "tag " + (s.capabilities.ai_key_saved ? "ok" : "warn");
    $("aiForget").hidden = !s.capabilities.ai_key_saved;
  $("tubeTag").textContent = s.capabilities.youtube_key_saved ? "KEY SAVED" : "NO KEY";
  $("tubeTag").className = "tag " + (s.capabilities.youtube_key_saved ? "ok" : "warn");
  $("tubeForget").hidden = !s.capabilities.youtube_key_saved;
    const mic = s.microphone || {};
    now("micNow", s.touch?.listening_available ? "On" : "Off, or not reached");
    document.documentElement.style.zoom = { large: 1.15, larger: 1.3 }[s.text_size] || "";
    $("keysTaken").hidden = !s.keys_taken?.length;
    $("keysTaken").textContent = s.keys_taken?.length ? `Another program already uses ${s.keys_taken.join(" and ")}. Please choose something else.` : "";
    $("meetingActions").hidden = !s.touch?.meeting_prompt_pending;
    if (s.touch?.meeting_prompt_pending) $("meetingStatus").textContent = "Begin recording this meeting? Nothing has been recorded. If you leave this, I’ll drop the question in a minute.";

    const camera = s.camera || {}, status = camera.pi_status || "off", waiting = String(status).startsWith("pending");
    $("cameraChecks").checked = !!camera.requested;
    now("cameraTag", waiting ? "Waiting for my desk unit" : status === "off" || status === "disabled" ? "Off" : "On", waiting ? "attention" : "");
    $("cameraStatus").textContent = {
      off: "The camera is off.",
      pending_enable: "Your choice is saved. I won't use the camera until my desk unit agrees and your face is saved.",
      pending_disable: "Off on this PC, and nothing here will use it. I'm waiting for my desk unit to let go of the camera.",
      pending_delete: "I've asked for your face to be deleted. It isn't gone until my desk unit confirms.",
    }[status] || "The camera is " + String(status).replaceAll("_", " ") + ".";

    const inside = s.signin || { on: false, goes_ahead: [], still_asks: [] };
    now("signinNow", inside.on ? `Signed in until ${inside.until}` : "Not signed in", inside.on ? "ok" : "");
    $("signinAbout").textContent = (inside.on ? `You're signed in until ${inside.until}. I won't ask about everyday things while I can see it's you.`
      : "Sign in once, and for five hours I won't ask about everyday things while my camera can see it's you.") + ({
      off: " First switch on “Use my camera to check it’s you” below, under Recognising your face.",
      "not learned": " First teach me your face, below, under Recognising your face.",
      "no camera": " My camera isn't ready on my desk unit, so I'll keep asking.",
      old: " My desk unit needs its update first, so I'll keep asking.",
      away: " I can't reach my desk unit just now, so I'll keep asking.",
    }[inside.camera] || "");
    $("signinBegin").textContent = inside.on ? "Start the 5 hours again" : "Sign in for 5 hours";
    $("signinEnd").hidden = !inside.on;
    for (const [id, rows] of [["signinGoes", inside.goes_ahead], ["signinAsks", inside.still_asks]]) {
      const lines = rows.map((line) => `<li>${esc(line)}</li>`).join("");
      if ($(id).innerHTML !== lines) $(id).innerHTML = lines;
    }

    const signed = s.signature?.saved === true;
    now("signatureNow", signed ? "Saved" : "Not saved", signed ? "ok" : "");
    $("signatureAbout").textContent = signed ? "I have your signature." : "You haven't signed yet. Restart Welcome to sign on the pen pad.";
    $("deleteSignature").hidden = !signed;

    const words = String(s.welcome?.settings?.about || "");
    now("aboutNow", words ? "Saved" : "Nothing yet", words ? "ok" : "");
    if (!$("aboutWords").dataset.edited && document.activeElement !== $("aboutWords")) $("aboutWords").value = words;

    const known = camera.voiceprint === "learned", can = known || camera.voiceprint === "ready";
    now("voiceNow", known ? "I know your voice" : can ? "Not learned yet" : "Not available yet", known ? "ok" : "");
    $("voiceAbout").textContent = known ? "I can tell your voice from other people's." : can ? "You read eight short lines aloud, and I learn how you sound. It takes about two minutes."
      : "My desk unit can't do this yet, or it isn't connected.";
    $("learnVoice").hidden = !can;
    $("learnVoice").textContent = known ? "Learn it again" : "Learn my voice";
    $("deleteVoice").hidden = !known;

    // ------------------------------------------------------------ for Nate
    const helper = s.desktop?.helper || {}, idx = s.index || {}, nav = s.navigation_index || {}, caps = s.capabilities || {}, pi = s.pi;
    const desktopState = helper.last_error || helper.failed ? "bad" : !helper.ready ? "warn" : "ok";
    const broken = [pi.identity_changed || w.code === "auth_failed", desktopState === "bad", idx.state === "failed"].filter(Boolean).length;
    $("heroTitle").textContent = headline(s, broken);
    now("techNow", broken ? "Needs a look" : "Desk unit, search and log", broken ? "attention" : "");
    $("stateDetail").textContent = [w.label + (w.code === "reconnecting" && w.retry_in != null ? ` in ${w.retry_in}s` : ""), w.detail].filter(Boolean).join(". ");
    $("pauseBtn").textContent = w.paused ? "Resume" : "Pause";
    $("enrollTag").textContent = pi.identity_changed ? "IDENTITY CHANGED" : pi.enrolled ? "ENROLLED" : "NOT ENROLLED";
    $("enrollTag").className = "tag " + (pi.identity_changed ? "bad" : pi.enrolled ? "ok" : "warn");
    $("enrollIntro").textContent = pi.enrolled ? `${pi.user}@${pi.host}:${pi.port}, host key ${pi.host_key_fingerprint}` : "";
    $("useDemo").hidden = demo;
    $("desktopTag").textContent = { bad: "NEEDS ATTENTION", warn: "STARTING", ok: "READY" }[desktopState];
    $("desktopTag").className = "tag " + desktopState;
    $("desktopStatus").textContent = helper.last_error ? `Desktop action needs attention: ${helper.last_error}`
      : !helper.ready ? "The desktop helper is starting. Actions on screen wait until it's ready."
        : helper.pending ? `${helper.pending} desktop action${helper.pending === 1 ? "" : "s"} queued.`
          : "Notifications and on-screen actions are available in this signed-in session.";
    $("indexTag").textContent = String(idx.state || "idle").replaceAll("_", " ").toUpperCase();
    $("indexTag").className = "tag " + (idx.state === "failed" ? "bad" : ["running", "not_started"].includes(idx.state) ? "warn" : "ok");
    $("indexStatus").textContent = (idx.message || `${idx.files_indexed || 0} paths indexed.`) + " " + (nav.available
      ? `Company navigation: ${nav.files} items across ${nav.roots} approved folders; ${nav.cloud_only} online-only.` : nav.message || "");
    $("analysisStatus").textContent = `${caps.index_scope === "whole_pc" ? "All fixed drives" : "Approved folders only"}. Reading scans on this PC: ${caps.ocr?.available ? "ready" : "not installed"}.` +
      (caps.vision_provider_configured ? " Local AI vision ready." : "");
    $("wholePc").checked = caps.index_scope === "whole_pc";
    $("demoCard").hidden = !demo;
    if (demo) {
      $("demoLink").textContent = s.demo.link_up ? "Drop connection" : "Restore connection";
      $("demoIdentity").textContent = s.demo.identity_changed ? "Re-enroll demo device" : "Simulate Pi identity change";
    }
    $("pidInfo").textContent = `worker pid ${s.pid}, ${s.user}`;
    const evHtml = s.events.slice().reverse().map((e) => `<li class="${esc(e.level)}"><time>${new Date(e.t * 1000).toLocaleTimeString([], { hour12: false })}</time><span>${esc(e.text)}</span></li>`).join("");
    if (evHtml !== render.evHtml) { $("events").innerHTML = evHtml; render.evHtml = evHtml; }
  }

  async function refresh() {
    try {
      const r = await fetch("/api/status", { headers: { "X-Winston-Token": token } });
      if (!r.ok) throw new Error(r.status);
      render(await r.json()); failures = 0; $("gone").hidden = true;
    } catch { if (++failures > 3) $("gone").hidden = false; }
  }
  refresh(); setInterval(refresh, 1500);

  const row = wanted && document.querySelector(`details#${CSS.escape(wanted)}`);
  if (row) { row.open = true; row.scrollIntoView({ block: "center" }); row.querySelector("summary").focus({ preventScroll: true }); }

  // A new Winston starts with Welcome, unless Settings was asked for by name.
  let welcomeChecked = new URLSearchParams(location.search).get("view") === "setup" || Boolean(wanted);
  setInterval(() => {
    if (welcomeChecked || !last) return;
    welcomeChecked = true;
    if (!last.welcome?.complete && !sessionStorage.getItem("winston-welcome-offered")) {
      sessionStorage.setItem("winston-welcome-offered", "1");
      location.href = "/Welcome%20UI/welcome.html#t=" + encodeURIComponent(token);
    }
  }, 250);
})();
