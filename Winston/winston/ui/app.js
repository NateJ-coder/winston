"use strict";
(() => {
  const hashToken = new URLSearchParams(location.hash.slice(1)).get("t");
  if (hashToken) { sessionStorage.setItem("winston-token", hashToken); history.replaceState(null, "", "/"); }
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
  function toast(t) { const el = $("toast"); el.textContent = t; el.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("show"), 3200); }
  async function act(name, body, ok) { try { const d = await api(name, body); if (ok && !d.cancelled) toast(ok); await refresh(); return d; } catch (e) { toast(e.message); } }

  // tabs
  function go(tab) {
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.dataset.view === tab));
  }
  document.querySelectorAll(".tab").forEach((b) => b.onclick = () => go(b.dataset.tab));
  document.querySelectorAll("[data-goto]").forEach((b) => b.onclick = () => go(b.dataset.goto));

  // controls
  $("pauseBtn").onclick = () => last && (last.worker.paused ? act("resume", {}, "Resumed") : act("pause", {}, "Paused — Winston will not take new work"));
  $("retryBtn").onclick = () => act("retry", {}, "Retrying now");
  $("restartWelcome").onclick = async () => {
    if (!confirm("Restart Welcome? Your saved preferences and Microsoft connections will be kept.")) return;
    try {
      await api("welcome-restart", { confirm: true });
      location.href = "/Welcome%20UI/welcome.html#t=" + encodeURIComponent(token);
    } catch (error) { toast(error.message); }
  };
  $("openLookup").onclick = () => { location.href = "/Lookup%20UI/lookup.html#t=" + encodeURIComponent(token); };
  $("quitBtn").onclick = () => { if (confirm("Quit Winston?\n\nThe worker stops and no jobs will run on this PC until Winston is opened again.")) api("quit").catch(() => {}); };
  $("tapSettings").onclick = () => { location.href = "/Welcome%20UI/personalise.html?shortcuts#t=" + encodeURIComponent(token); };
  $("meetingConfirm").onclick = async () => {
    try {
      const result = await api("meeting-confirm-start");
      toast(result.error || "Meeting recording confirmed.");
    } catch (error) { toast(error.message); }
  };
  $("meetingDecline").onclick = () => act("meeting-decline");
  $("openDrafts").onclick = () => act("open-drafts");
  $("chooseFolder").onclick = () => act("choose-folder", {}, "Folder saved");
  $("createSample").onclick = () => act("create-sample", {}, "Synthetic sample folder created and selected");
  $("startAtSignIn").onchange = (e) => act("start-at-sign-in", { enabled: e.target.checked }, e.target.checked ? "Winston will start when you sign in" : "Start at sign-in turned off");
  $("wholePc").onchange = (e) => act("index-scope", { scope: e.target.checked ? "whole_pc" : "approved_roots" }, "PC indexing scope updated");
  $("screenAnalysis").onchange = (e) => act("screen-analysis", { enabled: e.target.checked }, e.target.checked ? "Explicit screen analysis enabled" : "Screen analysis disabled");
  $("muteWinston").onchange = (e) => act("mute", { muted: e.target.checked }, e.target.checked ? "Winston is muted. What he says shows on screen." : "Winston can speak again");
  $("cameraChecks").onchange = (e) => act("camera-settings", { enabled: e.target.checked },
      e.target.checked ? "Camera enablement requested; Pi enrollment is still required"
        : "Camera disabled locally; waiting for Pi release confirmation");
  $("deleteFace").onclick = () => act("camera-delete", {}, "Face profile deletion requested; waiting for Pi confirmation");
  $("finishSetup").onclick = async () => { await act("finish-setup"); go("home"); };
  $("demoSubmit").onclick = async () => { const d = await act("demo-submit"); if (d) toast(d.new ? `Simulated Pi queued ${d.job_id}` : `Already requested as ${d.job_id} — no duplicate`); };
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

  function heroTitle(s) {
    const w = s.worker;
    if (w.code === "identity_changed") return "Device identity changed — setup required";
    if (w.code === "auth_failed") return "Setup required";
    if (w.paused) return "Paused";
    if (w.current) return "Working on a job";
    if (w.code === "connected") return s.mode === "demo" ? "Ready (local demo)" : "Ready for jobs";
    if (w.code === "reconnecting") return "Trying to reconnect";
    if (w.code === "not_setup") return "Let’s get set up";
    return "Connecting";
  }

  // Troubleshooting: Winston's question waits here for Craige's answer, and each session keeps its record.
  // Redrawn only when a session changes, so a half-typed answer is never wiped by the refresh.
  const answerDrafts = {};
  let troubleKey = null;
  const TROUBLE_TAGS = {
    needs_input: ["warn", "YOUR ANSWER"], running: ["", "WORKING"], completed: ["ok", "FINISHED"],
    partial: ["warn", "NOT RESOLVED"], failed: ["bad", "FAILED"],
  };
  function renderTroubleshooting(list) {
    const key = JSON.stringify(list || []);
    if (key === troubleKey) return;
    troubleKey = key;
    const box = $("troubleshooting");
    if (!list || !list.length) {
      box.innerHTML = '<p class="muted">Nothing is being troubleshot. When you tell Winston something isn’t working, his questions appear here one at a time.</p>';
      return;
    }
    const record = (label, rows) => rows && rows.length
      ? `<details><summary>${esc(label)} (${rows.length})</summary><ul>${rows.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></details>` : "";
    box.innerHTML = list.map((t) => {
      const [cls, label] = TROUBLE_TAGS[t.status] || ["", String(t.status || "").replace("_", " ").toUpperCase()];
      const ask = t.waiting
        ? `<p><strong>${esc(t.question)}</strong></p>
           <textarea class="answer" data-answer="${esc(t.id)}" rows="2" maxlength="1000" placeholder="Type your answer">${esc(answerDrafts[t.id] || "")}</textarea>
           <div class="row"><button class="button primary" data-send="${esc(t.id)}">Send answer</button>
           <button class="button secondary" data-stop="${esc(t.id)}">Stop troubleshooting</button></div>`
        : (t.outcome ? `<p>${esc(t.outcome)}</p>` : "");
      return `<div class="job"><div class="job-head"><strong>${esc(t.symptom || "Troubleshooting")}</strong><span class="tag ${cls}">${esc(label)}</span></div>
        <div class="job-id">${esc(t.id)}${t.app ? " · " + esc(t.app) : ""}${t.goal ? " · trying to " + esc(t.goal) : ""}</div>
        ${ask}${record("You told Winston", t.told)}${record("Winston checked", t.checked)}${record("Winston found", t.found)}</div>`;
    }).join("");
    box.querySelectorAll("[data-answer]").forEach((a) => { a.oninput = () => { answerDrafts[a.dataset.answer] = a.value; }; });
    box.querySelectorAll("[data-send]").forEach((b) => b.onclick = async () => {
      const id = b.dataset.send, text = (answerDrafts[id] || "").trim();
      if (!text) return toast("Type your answer first");
      b.disabled = true;
      const d = await act("troubleshoot-reply", { job_id: id, reply: text });
      if (!d) { b.disabled = false; return; }
      delete answerDrafts[id];
      const field = box.querySelector(`[data-answer="${CSS.escape(id)}"]`);
      if (field) { field.value = ""; field.disabled = true; }
      b.textContent = "Sent";
      toast(d.message);
    });
    box.querySelectorAll("[data-stop]").forEach((b) => b.onclick = async () => {
      if (!confirm("Stop troubleshooting this problem? Winston will close it and keep the record.")) return;
      b.disabled = true;
      const d = await act("troubleshoot-reply", { job_id: b.dataset.stop, action: "cancel" });
      if (d) toast(d.message); else b.disabled = false;
    });
  }

  function renderJobs(jobs) {
    if (!jobs.length) return '<p class="muted">No jobs yet.</p>';
    return jobs.map((j) => {
      const tagCls = { completed: "ok", failed: "bad", rejected: "bad", cancelled: "warn", waiting_folder: "warn", needs_input: "warn", paused: "warn" }[j.status] || "";
      const r = j.result;
      let body = `<p>${esc(j.message || "")}</p>`;
      if (r && j.kind !== "azores_financials_draft") {
        body += `<p>${esc(r.headline || "")}</p>`;
      } else if (r) {
        const rejected = (r.documents_considered || []).filter((d) => !d.accepted);
        body += `<div class="kv">
          <span class="k">To</span><span class="v">${esc(r.owner?.name)} &lt;${esc(r.recipient)}&gt;</span>
          <span class="k">From mailbox</span><span class="v">${esc(r.sending_mailbox)}</span>
          <span class="k">Attachment</span><span class="v">${esc(r.attachment?.name)} · ${r.attachment?.pages} pages · years ${esc((r.attachment?.page_years || []).join(", "))} <span class="ok-text">✓ verified</span></span>
          <span class="k">Sources</span><span class="v">${(r.sources_in_order || []).map((s) => `${s.year}: ${esc(s.file)}`).join("<br>")}</span>
          <span class="k">Draft</span><span class="v">${esc(r.draft_file)}</span></div>
          <details><summary>${rejected.length} documents rejected</summary><ul>${rejected.map((d) => `<li><strong>${esc(d.file)}</strong> — ${esc(d.reason)}</li>`).join("")}</ul></details>
          <div class="row"><button class="button primary" data-open="draft" data-job="${esc(j.id)}">Open draft</button><button class="button secondary" data-open="folder" data-job="${esc(j.id)}">Show in folder</button></div>`;
      }
      if (j.status === "waiting_folder") body += `<div class="row"><button class="button primary" data-goto2="setup">Choose folder again</button></div>`;
      const info = `delivered ${j.deliveries}× · ${j.reported ? "reported to Pi" : "result not yet reported"}`;
      return `<div class="job"><div class="job-head"><strong>${esc({ azores_financials_draft: "Unit 3 Azores financials", doc_search: "Document search", doc_retrieve: "Retrieve document", troubleshoot: "Troubleshooting", browser_task: "Website task" }[j.kind] || j.kind)}</strong><span class="tag ${tagCls}">${esc(j.status.replace("_", " ").toUpperCase())}</span></div>
        <div class="job-id">${esc(j.id)} · ${esc(info)}</div>${body}</div>`;
    }).join("");
  }

  function render(s) {
    last = s;
    const w = s.worker, demo = s.mode === "demo";
    $("demoBanner").hidden = !demo;
    const line = $("stateLine");
    line.className = "availability " + w.code;
    $("stateLabel").textContent = (demo && !["paused", "not_setup"].includes(w.code) ? "Simulated · " : "") + w.label +
      (w.code === "reconnecting" && w.retry_in != null ? ` in ${w.retry_in}s` : "");
    $("heroTitle").textContent = heroTitle(s);
    $("stateDetail").textContent = w.detail || (demo ? "Local demo: no Pi is connected yet." : "");
    const pb = $("pauseBtn");
    pb.textContent = w.paused ? "Resume" : "Pause"; pb.classList.toggle("paused", w.paused);
    $("retryBtn").hidden = !["reconnecting", "auth_failed"].includes(w.code);

    // current job
    $("currentCard").hidden = !w.current;
    if (w.current) {
      $("currentId").textContent = w.current.id;
      const steps = [...(w.current.steps || []), ...(w.current.step ? [w.current.step] : [])];
      $("steps").innerHTML = steps.map((n, index) => `<li class="${index < steps.length - 1 ? "done" : "now"}">${esc(n)}</li>`).join("") +
        `<li class="small">Running for ${esc(w.current.elapsed_seconds || 0)}s</li>`;
    }
    $("setupNudge").hidden = !!s.roots.sample;
    const desktop = s.desktop || {};
    const camera = s.camera || {};
    const unresolved = (s.approvals || []).filter(a =>
      ["pending", "confirming", "unresolved", "unresolved_decline"].includes(a.status));
    $("approvals").innerHTML = unresolved.length
      ? unresolved.map(a => `<div class="job"><div class="job-head"><strong>${esc(a.tool)}</strong><span class="tag warn">${a.status === "pending" ? "EXACT ACTION" : "UNRESOLVED"}</span></div><pre>${esc(JSON.stringify(a.action, null, 2))}</pre><p>${a.status === "pending" ? "Waiting for your trusted confirmation." : "The outcome is unknown. Winston is reconciling it with the Pi; it is not approved yet."}</p><p>Request ${esc(a.request_id)} · ${esc(a.scope_sha256.slice(0, 16))}…</p><div class="row"><button class="button primary" data-approve="${esc(a.id)}" ${a.status === "confirming" ? "disabled" : ""}>Confirm this action</button><button class="button secondary" data-decline="${esc(a.id)}">Not now</button></div></div>`).join("")
      : '<p class="muted">No exact action is waiting.</p>';
    document.querySelectorAll("[data-approve]").forEach(button =>
      button.onclick = () => act("approval-confirm", { approval_id: button.dataset.approve }, "Exact action confirmed"));
    document.querySelectorAll("[data-decline]").forEach(button =>
      button.onclick = () => act("approval-decline", { approval_id: button.dataset.decline }, "Action declined"));
    renderTroubleshooting(s.troubleshooting);
    $("cameraChecks").checked = !!camera.requested;
    $("cameraTag").textContent = String(camera.pi_status || "off").replace("_", " ").toUpperCase();
    $("cameraTag").className = "tag " + (String(camera.pi_status || "").startsWith("pending") ? "warn" : "ok");
    $("cameraStatus").textContent = camera.pi_status === "off"
      ? "Camera checks are off. Please unplug the USB webcam if you do not want it attached."
      : camera.pi_status === "pending_delete"
        ? "Deletion is pending. The face profile is not reported deleted until the Pi confirms."
        : camera.pi_status === "pending_disable"
          ? "Off locally; camera-triggering work is blocked. Waiting for the Pi to release the device."
          : camera.pi_status === "pending_enable"
            ? "Enabled choice is saved, but no camera check may start until the Pi confirms consent and a profile is enrolled."
            : "Pi camera state is " + camera.pi_status + ".";
    const helper = desktop.helper || {};
    // Three states, told apart by word and shape: an error needs attention; a helper still starting is waiting for the PC.
    const desktopState = helper.last_error || helper.failed ? "bad" : !helper.ready ? "warn" : "ok";
    $("desktopTag").textContent = { bad: "NEEDS ATTENTION", warn: "WAITING FOR THE PC", ok: "READY" }[desktopState];
    $("desktopTag").className = "tag " + desktopState;
    $("desktopStatus").textContent = !desktop.notifications_enabled
      ? "Desktop event routing is active; notifications are disabled by preference."
      : helper.last_error
      ? `Desktop action needs attention: ${helper.last_error}`
      : !helper.ready
        ? "Desktop helper is starting. Physical actions will remain queued."
        : helper.pending
          ? `${helper.pending} desktop action${helper.pending === 1 ? "" : "s"} queued.`
          : "Notifications and visible UI are available in this signed-in session.";
    const tapLabels = {
      listen_toggle: "Quiet/listening",
      open_today: "Open Today or a briefing",
      screen_select: "Select part of the screen",
      meeting_prompt: "Ask before recording",
    };
    const mapping = s.touch?.mapping || {};
    $("tapSummary").textContent = `One: ${tapLabels[mapping.one]} · Two: ${tapLabels[mapping.two]} · ` +
      `Three: ${tapLabels[mapping.three]} · Hold: ${tapLabels[mapping.hold]}. ` +
      `Listening is ${s.touch?.listening_available ? "available for a wake word" : "quiet"}.`;
    const meeting = s.touch || {};
    $("meetingTag").textContent = meeting.meeting_recording ? "RECORDING" : "NOT RECORDING";
    $("meetingTag").className = "tag " + (meeting.meeting_recording ? "bad" : "ok");
    $("meetingActions").hidden = !meeting.meeting_prompt_pending;
    $("meetingStatus").textContent = meeting.meeting_prompt_pending
      ? "Begin recording this meeting? Nothing has been captured."
      : meeting.meeting_backend === "not_wired"
        ? "Meeting capture is not wired in this candidate. A hold only asks for confirmation."
        : "No meeting recording is active.";
    const idx = s.index || {};
    const nav = s.navigation_index || {};
    const caps = s.capabilities || {};
    $("indexTag").textContent = String(idx.state || "idle").toUpperCase();
    $("indexTag").className = "tag " + (idx.state === "failed" ? "bad" : idx.state === "running" ? "warn" : "ok");
    $("indexStatus").textContent = idx.message || `${idx.files_indexed || 0} paths indexed.`;
    if (nav.available) {
      $("indexStatus").textContent += ` Company navigation: ${nav.files} metadata items across ${nav.roots} approved root(s); ${nav.cloud_only} online-only.`;
    } else {
      $("indexStatus").textContent += ` ${nav.message || "Company navigation index unavailable."}`;
    }
    const ocrCap = caps.ocr || {};
    $("analysisStatus").textContent = `${caps.index_scope === "whole_pc" ? "All fixed drives" : "Approved roots"} · ` +
      `local OCR ${ocrCap.available ? "ready" : "not installed"} · ` +
      `${caps.vision_provider_configured ? "local AI vision ready · " : ""}` +
      `screen capture ${caps.screen_analysis_enabled ? "enabled by request" : "disabled"}.`;
    $("demoCard").hidden = !demo;
    if (demo) {
      $("demoLink").textContent = s.demo.link_up ? "Drop connection" : "Restore connection";
      $("demoIdentity").textContent = s.demo.identity_changed ? "Re-enroll demo device" : "Simulate Pi identity change";
    }
    const jobsHtml = renderJobs(s.jobs);
    if (jobsHtml !== render.jobsHtml) {
      const open = [...document.querySelectorAll("#jobs details")].map((d) => d.open);
      $("jobs").innerHTML = jobsHtml; render.jobsHtml = jobsHtml;
      document.querySelectorAll("#jobs details").forEach((d, i) => d.open = !!open[i]);
      document.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => act("open-result", { job_id: b.dataset.job, which: b.dataset.open }));
      document.querySelectorAll("[data-goto2]").forEach((b) => b.onclick = () => go("setup"));
    }

    // setup
    const r = s.roots.sample;
    $("folderInfo").innerHTML = r
      ? `<span class="k">Folder</span><span class="v">${esc(r.label)}</span><span class="k">Location</span><span class="v">${esc(r.path)}</span>
         <span class="k">Status</span><span class="v ${r.available ? "ok-text" : "bad-text"}">${r.available ? "Available" : "Not found — choose it again"}</span>`
      : `<span class="k">Folder</span><span class="v">Not chosen yet</span>`;
    const pi = s.pi;
    $("enrollTag").textContent = pi.identity_changed ? "IDENTITY CHANGED" : pi.enrolled ? "ENROLLED" : "NOT ENROLLED";
    $("enrollTag").className = "tag " + (pi.identity_changed ? "bad" : pi.enrolled ? "ok" : "warn");
    $("enrollIntro").textContent = demo
      ? "The Pi is not enrolled yet, so Winston is running a clearly labelled local demo. When the Pi is ready, enter its details here."
      : `Connected device: ${pi.user}@${pi.host}:${pi.port} · host key ${pi.host_key_fingerprint}`;
    $("useDemo").hidden = demo;
    $("startAtSignIn").checked = s.start_at_sign_in;
    $("wholePc").checked = s.capabilities.index_scope === "whole_pc";
    $("screenAnalysis").checked = !!s.capabilities.screen_analysis_enabled;
    $("muteWinston").checked = !!s.desktop?.muted;
    $("draftsInfo").innerHTML = `<span class="k">Saved to</span><span class="v">${esc(s.drafts_dir)}</span><span class="k">From mailbox</span><span class="v">${esc(s.sender.address)}${demo ? " (demo)" : ""}</span>`;

    // activity
    $("pidInfo").textContent = `worker pid ${s.pid} · ${s.user}`;
    const evHtml = s.events.slice().reverse().map((e) => `<li class="${e.level}"><time>${new Date(e.t * 1000).toLocaleTimeString([], { hour12: false })}</time><span>${esc(e.text)}</span></li>`).join("");
    if (evHtml !== render.evHtml) { $("events").innerHTML = evHtml; render.evHtml = evHtml; }
  }

  async function refresh() {
    try {
      const r = await fetch("/api/status", { headers: { "X-Winston-Token": token } });
      if (!r.ok) throw new Error(r.status);
      render(await r.json()); failures = 0; $("gone").hidden = true;
    } catch { if (++failures > 3) $("gone").hidden = false; }
  }
  refresh(); setInterval(refresh, 1000);
  const explicitlySetup = new URLSearchParams(location.search).get("view") === "setup";
  if (explicitlySetup) go("setup");
  let welcomeChecked = explicitlySetup;
  setInterval(() => {
    if (welcomeChecked || !last) return;
    welcomeChecked = true;
    if (!last.welcome?.complete && !sessionStorage.getItem("winston-welcome-offered")) {
      sessionStorage.setItem("winston-welcome-offered", "1");
      location.href = "/Welcome%20UI/welcome.html#t=" + encodeURIComponent(token);
    }
  }, 250);
  if (!sessionStorage.getItem("winston-first")) { sessionStorage.setItem("winston-first", "1"); setTimeout(() => last && !last.roots.sample && go("setup"), 300); }
})();
