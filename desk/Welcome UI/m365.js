(() => {
  const token = sessionStorage.getItem("winston-token");
  if (!token || location.protocol !== "http:") return;
  const root = document.querySelector("[data-m365]");
  if (!root) return;
  let timer;
  const status = root.querySelector("[data-m365-status]");
  const accounts = root.querySelector("[data-m365-accounts]");
  const account = root.querySelector("[data-m365-account]");
  const detail = root.querySelector("[data-m365-details]");
  const connect = root.querySelector("[data-m365-connect]");
  const verify = root.querySelector("[data-m365-verify]");
  const skip = root.querySelector("[data-m365-skip]");

  async function api(name, body = {}) {
    const response = await fetch("/api/" + name, {
      method: "POST",
      headers: {"X-Winston-Token": token, "Content-Type": "application/json"},
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || "Request failed");
    return data;
  }

  // What each choice means to him. Anything not listed keeps Microsoft's own wording.
  const PLAIN = {
    outlook_index: "See your list of emails: who, about what, and when", outlook_read: "Read your emails",
    outlook_draft: "Prepare drafts for you to check", outlook_send: "Send an email, when you tell me to “send” it",
    calendar_read: "See your appointments: what, when and where", calendar_write: "Book meetings, after you say yes each time",
    calendar_shared: "Shared calendars: read the ones other people share with you, never change them",
    onedrive: "Read the OneDrive folder you choose", sharepoint: "Read the SharePoint folder you choose",
    teams_chat: "Read the Teams chat you choose", teams_channel: "Read the Teams channel you choose",
  };
  // Said wherever he can switch reading on: Welcome and Settings both draw this list.
  const READING_NOTE = "When I read an email to you, its text is sent to Anthropic to be worked on, and what I say aloud is sent to ElevenLabs.";
  // What he has ticked is kept for each mailbox until Microsoft has been asked, so closing Settings does not lose it.
  const FIRST = ["outlook_index", "calendar_read"];
  let shownFor = null;
  let last = null;
  const kept = (mailbox) => { try { return JSON.parse(localStorage.getItem("winston-m365-ticks:" + mailbox) || "null"); } catch (_) { return null; } };
  const keep = (mailbox, keys) => { try { localStorage.setItem("winston-m365-ticks:" + mailbox, JSON.stringify(keys)); } catch (_) { /* not kept, that's all */ } };
  const ticked = () => [...detail.querySelectorAll("input[type=checkbox]:checked")].map(x => x.value);
  const grantedFor = (data, mailbox) => {
    const saved = (data.accounts || []).find(a => String(a.mailbox).toLowerCase() === String(mailbox).toLowerCase());
    const keys = saved && saved.state === "signed_in" ? Object.keys(saved.capabilities || {}).filter(k => saved.capabilities[k].requested && saved.capabilities[k].state !== "needs_consent") : [];
    return {saved, keys};
  };

  /** The boxes show what Microsoft has already allowed plus what he ticked and has not connected yet; the button says what pressing it does. */
  function ticks(data) {
    const mailbox = account.value;
    const {saved, keys} = grantedFor(data, mailbox);
    if (shownFor !== mailbox) {
      const wanted = kept(mailbox) || (keys.length ? keys : FIRST);
      detail.querySelectorAll("input[type=checkbox]").forEach(box => { box.checked = wanted.includes(box.value) || keys.includes(box.value); });
      shownFor = mailbox;
      detail.dispatchEvent(new Event("change"));
    }
    const waiting = ticked().filter(key => !keys.includes(key));
    const signedIn = !!saved && saved.state === "signed_in";
    const pending = detail.querySelector("[data-m365-pending]");
    connect.textContent = signedIn ? (waiting.length ? "Update what I may use for this mailbox" : "Add another account") : "Connect Microsoft 365";
    if (pending) {
      pending.hidden = !waiting.length || !!data.browser_pending;
      pending.textContent = waiting.length ? `Ticked, but not switched on yet. Press “${connect.textContent}” to finish: Microsoft has to ask you.` : "";
    }
    return waiting;
  }

  function capabilityList(catalog) {
    const more = document.createElement("details");
    more.className = "m365-more";
    more.innerHTML = "<summary>Choose exactly what I may use</summary>";
    const sum = document.createElement("p");
    sum.className = "m365-sum";
    const say = () => {
      const chosen = [...detail.querySelectorAll("input[type=checkbox]:checked")].map(x => (PLAIN[x.value] || x.value).split(":")[0].split(",")[0]);
      sum.textContent = chosen.length ? "I'd be able to: " + chosen.map(x => x[0].toLowerCase() + x.slice(1)).join("; ") + "." : "Nothing is chosen yet.";
    };
    const note = document.createElement("p");
    note.className = "m365-note";
    note.textContent = READING_NOTE;
    const pending = document.createElement("p");
    pending.className = "m365-note";
    pending.dataset.m365Pending = "";
    pending.setAttribute("role", "status");
    pending.hidden = true;
    detail.replaceChildren(sum, pending, note, more);
    detail.addEventListener("change", say);
    detail.addEventListener("change", (event) => { if (event.target && event.target.type === "checkbox") { keep(account.value, ticked()); api("microsoft365-wanted", {mailbox: account.value, capabilities: ticked()}).catch(() => {}); if (last) ticks(last); } });
    account.addEventListener("change", () => { if (last) ticks(last); });
    const groups = [
      ["Outlook", ["outlook_index", "outlook_read", "outlook_draft", "outlook_send"]],
      ["Calendar", ["calendar_read", "calendar_write", "calendar_shared"]],
      ["Files and Teams", ["onedrive", "sharepoint", "teams_chat", "teams_channel"]],
    ];
    groups.forEach(([title, keys]) => {
      const fieldset = document.createElement("fieldset");
      const legend = document.createElement("legend");
      legend.textContent = title;
      fieldset.append(legend);
      keys.forEach(key => {
        const capability = catalog.capabilities[key];
        const label = document.createElement("label");
        const input = document.createElement("input");
        input.type = "checkbox";
        input.value = key;
        input.checked = FIRST.includes(key);
        label.append(input, " " + (PLAIN[key] || capability.label));
        fieldset.append(label);
      });
      more.append(fieldset);
    });
    const resource = document.createElement("label");
    resource.innerHTML = "Link to that folder, chat or channel, if you chose one<input type=text data-m365-resource placeholder='Paste the link here'>";
    more.append(resource);
    say();
  }

  function render(data) {
    accounts.replaceChildren();
    const catalog = data.catalog;
    if (!detail.childElementCount) capabilityList(catalog);
    if (!account.options.length) account.replaceChildren(...catalog.accounts.map(item => {
      const option = document.createElement("option");
      option.value = item.label;
      option.textContent = item.label + (item.kind === "primary" ? "" : " (second mailbox)");
      return option;
    }));
    data.accounts.forEach(saved => {
      const row = document.createElement("li");
      const verified = Object.values(saved.capabilities || {}).filter(x => x.state === "verified").length;
      const disconnect = document.createElement("button");
      disconnect.type = "button";
      disconnect.textContent = "Disconnect";
      disconnect.setAttribute("aria-label", "Disconnect " + saved.mailbox);
      disconnect.onclick = () => refresh("microsoft365-disconnect", {mailbox: saved.mailbox});
      // Hosts style the three states by shape and colour; the first word says it as well.
      row.dataset.state = saved.waiting ? "waiting" : saved.state === "signed_in" ? "ok" : "attention";
      const warmLabels = {checking: "Checking saved sign-in", retrying: "Connection interrupted · retrying",
        needs_sign_in: "Sign-in required", check_setup: "Check Setup", ready: "Sign-in ready"};
      if (!saved.waiting && ["needs_sign_in", "check_setup", "retrying"].includes(saved.readiness)) row.dataset.state = "attention";
      const word = saved.waiting ? "Connecting" : warmLabels[saved.readiness] ||
        (saved.state === "signed_in" ? "Sign-in saved" : "Needs attention");
      const label = document.createElement("span");
      label.append(document.createElement("strong"), ` ${saved.mailbox}` + (verified ? `, ${verified} checked ` : " "));
      label.firstChild.textContent = word + " ·";
      row.append(label, disconnect);
      if (saved.sample_check) {
        const proof = document.createElement("small");
        const labels = {
          passed: "I can see your inbox.",
          empty: "I can see your inbox. It's empty.",
          pending: "I'll check your inbox in a moment.",
        };
        proof.textContent = labels[saved.sample_check] || "";
        if (saved.sample_check === "pending" && ["check_setup", "needs_sign_in"].includes(saved.readiness)) {
          proof.textContent = "I can't see your inbox yet. Connect this account again.";
        }
        row.append(proof);
      }
      if (saved.message && row.dataset.state !== "ok" && !warmLabels[saved.readiness]) {
        const why = document.createElement("small");
        why.textContent = saved.message;
        row.append(why);
      }
      accounts.append(row);
    });
    status.textContent = data.browser_pending
      ? "Finish signing in on the Microsoft page, then come back here."
      : data.working ? "Checking your Microsoft sign-in."
      : data.accounts.some(saved => saved.state === "signed_in")
        ? "Your sign-in is saved on this PC only."
        : "I can't see your email or calendar until you connect.";
    connect.disabled = data.working;
    last = data;
    ticks(data);            // names the button for what it does: connect, apply new ticks to this mailbox, or add a second mailbox
  }

  async function refresh(action, body) {
    clearTimeout(timer);
    timer = null;
    connect.disabled = true;
    try {
      const data = await api(action, body);
      const shown = data.catalog ? data : await api("microsoft365-status");
      render(shown);
      // Hosts such as Welcome follow sign-in through this event; it changes nothing here.
      root.dispatchEvent(new CustomEvent("m365:status", {detail: shown, bubbles: true}));
      // Keep checking until Microsoft sign-in has finished, so Connect is offered again afterwards.
      if (data.waiting || shown.working) timer = setTimeout(() => refresh("microsoft365-status"), 1500);
      else if (shown.accounts.some(saved => ["checking", "retrying"].includes(saved.readiness))) {
        timer = setTimeout(() => refresh("microsoft365-status"), 5000);
      }
    } catch (error) {
      status.textContent = error.message || "Couldn’t reach Winston. Retry from the current Windows app.";
    } finally {
      if (!timer) connect.disabled = false;
    }
  }

  connect.onclick = () => {
    const capabilities = [...detail.querySelectorAll("input[type=checkbox]:checked")].map(x => x.value);
    const resource = detail.querySelector("[data-m365-resource]").value;
    refresh("microsoft365-connect", {mailbox: account.value, capabilities, resource});
  };
  if (verify) verify.onclick = () => {
    const capability = detail.querySelector("input[type=checkbox]:checked")?.value || "outlook_index";
    const resource = detail.querySelector("[data-m365-resource]").value;
    refresh("microsoft365-verify", {mailbox: account.value, capability, resource});
  };
  skip.onclick = () => { status.textContent = "That's fine. You can connect any time in Settings."; };
  refresh("microsoft365-status");
  addEventListener("pagehide", () => clearTimeout(timer));
})();
