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

  function capabilityList(catalog) {
    detail.replaceChildren();
    const groups = [
      ["Outlook", ["outlook_index", "outlook_read", "outlook_draft", "outlook_send"]],
      ["Calendar", ["calendar_read", "calendar_write"]],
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
        input.checked = ["outlook_index", "calendar_read"].includes(key);
        label.append(input, " " + capability.label);
        if (["outlook_send", "calendar_write"].includes(key)) {
          label.append(document.createElement("br"), " Requires a separate Winston confirmation.");
        }
        fieldset.append(label);
      });
      detail.append(fieldset);
    });
    const resource = document.createElement("label");
    resource.innerHTML = "Microsoft folder, site, chat or channel link (only if selected)<input type=text data-m365-resource placeholder='Paste a familiar Microsoft link'>";
    detail.append(resource);
  }

  function render(data) {
    accounts.replaceChildren();
    const catalog = data.catalog;
    if (!detail.childElementCount) capabilityList(catalog);
    if (!account.options.length) account.replaceChildren(...catalog.accounts.map(item => {
      const option = document.createElement("option");
      option.value = item.label;
      option.textContent = item.label + (item.kind === "primary" ? " · first account" : " · check for alias/shared access");
      return option;
    }));
    data.accounts.forEach(saved => {
      const row = document.createElement("li");
      const verified = Object.values(saved.capabilities || {}).filter(x => x.state === "verified").length;
      const disconnect = document.createElement("button");
      disconnect.type = "button";
      disconnect.textContent = "Disconnect " + saved.mailbox;
      disconnect.onclick = () => refresh("microsoft365-disconnect", {mailbox: saved.mailbox});
      // Hosts style the three states by shape and colour; the first word says it as well.
      row.dataset.state = saved.waiting ? "waiting" : saved.state === "signed_in" ? "ok" : "attention";
      const warmLabels = {checking: "Checking saved sign-in", retrying: "Connection interrupted · retrying",
        needs_sign_in: "Sign-in required", check_setup: "Check Setup", ready: "Sign-in ready"};
      if (!saved.waiting && ["needs_sign_in", "check_setup", "retrying"].includes(saved.readiness)) row.dataset.state = "attention";
      const word = saved.waiting ? "Connecting" : warmLabels[saved.readiness] ||
        (saved.state === "signed_in" ? "Sign-in saved" : "Needs attention");
      const label = document.createElement("span");
      label.append(document.createElement("strong"), ` ${saved.mailbox}: ${saved.state.replaceAll("_", " ")}; ${verified} verified `);
      label.firstChild.textContent = word + " ·";
      row.append(label, disconnect);
      if (saved.sample_check) {
        const proof = document.createElement("small");
        const labels = {
          passed: "Inbox check passed. Winston read and rechecked the same message’s metadata.",
          empty: "Inbox access confirmed. The inbox is empty.",
          pending: "Winston will check one message’s metadata automatically.",
        };
        proof.textContent = labels[saved.sample_check] || "";
        if (saved.sample_check === "pending" && ["check_setup", "needs_sign_in"].includes(saved.readiness)) {
          proof.textContent = "Inbox check needs attention. Reconnect this account in Setup to try again.";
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
      ? "Finish Microsoft sign-in in the browser, then return here."
      : data.working ? "Checking your saved Microsoft connection."
      : data.accounts.some(saved => saved.state === "signed_in")
        ? "Microsoft 365 connections are saved on this PC. Each account’s checks appear below."
        : "Optional. Sign in with Microsoft to connect the work services you choose. Winston can't see your Outlook or Calendar until you connect.";
    connect.disabled = data.working;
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
  skip.onclick = () => { status.textContent = "Microsoft 365 stays disconnected. You can connect later in Setup."; };
  refresh("microsoft365-status");
  addEventListener("pagehide", () => clearTimeout(timer));
})();
