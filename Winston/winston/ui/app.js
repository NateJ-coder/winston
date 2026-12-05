"use strict";
(() => {
  const hashToken = new URLSearchParams(location.hash.slice(1)).get("t");
  if (hashToken) { sessionStorage.setItem("winston-token", hashToken); history.replaceState(null, "", "/"); }
  const token = sessionStorage.getItem("winston-token") || "";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const AZORES_STEPS = ["Locate folder", "Inspect documents", "Verify unit, years and versions", "Resolve current owner",
    "Combine PDFs in year order", "Verify combined PDF", "Prepare email draft", "Verify actual attachment", "Save result"];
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
  $("quitBtn").onclick = () => { if (confirm("Quit Winston?\n\nThe worker stops and no jobs will run on this PC until Winston is opened again.")) api("quit").catch(() => {}); };
  $("openDrafts").onclick = () => act("open-drafts");
  $("chooseFolder").onclick = () => act("choose-folder", {}, "Folder saved");
  $("createSample").onclick = () => act("create-sample", {}, "Synthetic sample folder created and selected");
  $("startAtSignIn").onchange = (e) => act("start-at-sign-in", { enabled: e.target.checked }, e.target.checked ? "Winston will start when you sign in" : "Start at sign-in turned off");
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

  function renderJobs(jobs) {
    if (!jobs.length) return '<p class="muted">No jobs yet.</p>';
    return jobs.map((j) => {
      const tagCls = { completed: "ok", failed: "bad", rejected: "bad", waiting_folder: "warn", needs_input: "warn", paused: "warn" }[j.status] || "";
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
      return `<div class="job"><div class="job-head"><strong>${esc({ azores_financials_draft: "Unit 3 Azores financials", doc_search: "Document search", doc_retrieve: "Retrieve document" }[j.kind] || j.kind)}</strong><span class="tag ${tagCls}">${esc(j.status.replace("_", " ").toUpperCase())}</span></div>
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
      const done = new Set(w.current.steps);
      $("steps").innerHTML = AZORES_STEPS.map((n) => `<li class="${done.has(n) ? "done" : n === w.current.step ? "now" : ""}">${esc(n)}</li>`).join("");
    }
    $("setupNudge").hidden = !!s.roots.sample;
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
  if (!sessionStorage.getItem("winston-first")) { sessionStorage.setItem("winston-first", "1"); setTimeout(() => last && !last.roots.sample && go("setup"), 300); }
})();
