(() => {
  const $ = id => document.getElementById(id);
  const tokenMatch = location.hash.match(/(?:^|#|&)t=([^&]+)/);
  const token = tokenMatch ? decodeURIComponent(tokenMatch[1]) : sessionStorage.getItem("winston-token");
  if (token) sessionStorage.setItem("winston-token", token);
  let state, jobId, poller;

  async function api(name, body = {}) {
    const response = await fetch("/api/" + name, {
      method: "POST",
      headers: {"X-Winston-Token": token, "Content-Type": "application/json"},
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || `Request failed (${response.status})`);
    return data;
  }
  async function status() {
    const response = await fetch("/api/status", {headers: {"X-Winston-Token": token}});
    if (!response.ok) throw new Error("Winston is not available.");
    return response.json();
  }
  const toast = text => {
    $("toast").textContent = text;
    $("toast").classList.add("show");
    setTimeout(() => $("toast").classList.remove("show"), 2600);
  };
  const esc = text => String(text ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

  function view(name) {
    $("welcome").hidden = name !== "welcome";
    $("scenario").hidden = name !== "scenario";
    $("chooser").hidden = name !== "chooser";
  }

  function render(data) {
    state = data;
    const scenario = data.scenarios[data.current] || data.scenarios[0];
    $("scenarioCount").textContent = `Scenario ${data.current + 1} of ${data.scenarios.length}`;
    $("evidenceLabel").textContent = data.mode === "demo" ? "ISOLATED SYNTHETIC PROFILE" : "NOT A PRACTICE WORKER";
    $("scenarioTitle").textContent = scenario.title;
    $("scenarioHeading").textContent = scenario.next;
    $("scenarioSay").textContent = scenario.say;
    $("scenarioExpect").textContent = scenario.expect;
    $("typed").value = scenario.say;
    $("routerStatus").textContent = `${data.natural_language.message} The prompt is saved as a typed request, not treated as spoken audio.`;
    $("actual").textContent = data.observations?.[scenario.id]?.observation || "Not run yet.";
    $("outcome").value = data.observations?.[scenario.id]?.outcome || "";
    $("observation").value = data.observations?.[scenario.id]?.observation || "";
    $("run").disabled = !scenario.kind || data.mode !== "demo";
    $("openEntry").textContent = entryLabel(scenario.entry);
    $("diagnostics").textContent = JSON.stringify({scenario, attempt: data.attempts?.[scenario.id] || null}, null, 2);
    $("result").hidden = true;
    if (data.result) showResult(data.result);
  }

  function showResult(result) {
    const scenario = state.scenarios[state.current];
    const selected = result.sources_in_order?.map(source => `${source.year} ${source.file}`).join(", ");
    if (result.state === "completed" && result.attachment) {
      $("actual").textContent =
        `Completed one local .eml for ${result.owner?.name || result.recipient}. ` +
        `Selected: Azores Unit 3, ${selected || "verified source"}. ` +
        `Attachment ${result.attachment.matches_combined_pdf ? "matches the verified PDF bytes" : "does not match"}. Nothing was sent.`;
    } else {
      $("actual").textContent = result.state === "completed"
        ? (result.headline || result.message || "Completed through the Windows worker.")
        : result.message || `Worker state: ${result.state}.`;
    }
    $("diagnostics").textContent = JSON.stringify({
      scenario: scenario.id, result, path: "normal worker dispatcher",
    }, null, 2);
    $("result").hidden = true;
  }

  function entryLabel(entry) {
    return ({
      welcome: "Open Welcome", microsoft365: "Open Microsoft 365",
      worker: "Open worker jobs", ui: "Open desk interface",
    })[entry] || "Open normal entry point";
  }

  async function choose(index) {
    const id = state.scenarios[index].id;
    render(await api("practice-select", {scenario: id}));
    view("scenario");
  }

  async function pollJob(id) {
    clearInterval(poller);
    jobId = id;
    poller = setInterval(async () => {
      try {
        const current = await status();
        const job = (current.jobs || []).find(item => item.id === jobId);
        if (!job) return;
        showResult({state: job.status, message: job.message, ...job.result});
        $("diagnostics").textContent = JSON.stringify({job_id: jobId, job, path: "normal worker dispatcher"}, null, 2);
        if (["completed", "partial", "failed", "rejected", "needs_input"].includes(job.status)) clearInterval(poller);
      } catch (error) {
        clearInterval(poller);
        $("actual").textContent = error.message;
      }
    }, 900);
  }

  async function runCurrent() {
    const scenario = state.scenarios[state.current];
    try {
      const result = await api("practice-run", {scenario: scenario.id});
      render(result);
      if (result.result?.job_id) pollJob(result.result.job_id);
    } catch (error) {
      $("actual").textContent = error.message;
      toast(error.message);
    }
  }

  $("start").onclick = async () => {
    await choose(0);
    location.href = `/Welcome%20UI/welcome.html#t=${encodeURIComponent(token)}`;
  };
  $("resume").onclick = () => { render(state); view("scenario"); };
  $("choose").onclick = () => {
    $("scenarioList").innerHTML = state.scenarios.map((item, index) =>
      `<button data-scenario="${index}"><span class="num">${index + 1}</span><span><strong>${esc(item.title)}</strong><br><small>${esc(item.expect)}</small></span><span>Open</span></button>`
    ).join("");
    $("scenarioList").querySelectorAll("button").forEach(button => button.onclick = () => choose(Number(button.dataset.scenario)));
    view("chooser");
  };
  $("closeChooser").onclick = () => view("scenario");
  $("run").onclick = runCurrent;
  $("retry").onclick = runCurrent;
  $("openEntry").onclick = () => {
    const scenario = state.scenarios[state.current];
    const target = scenario.entry === "welcome"
      ? `/Welcome%20UI/welcome.html#t=${encodeURIComponent(token)}`
      : scenario.entry === "microsoft365"
        ? `/#t=${encodeURIComponent(token)}&setup=microsoft365`
        : `/#t=${encodeURIComponent(token)}`;
    location.href = target;
  };
  $("detailsToggle").onclick = () => { $("details").hidden = !$("details").hidden; };
  $("saveObservation").onclick = async () => {
    const scenario = state.scenarios[state.current];
    try {
      render(await api("practice-observe", {
        scenario: scenario.id, outcome: $("outcome").value, observation: $("observation").value,
      }));
      toast("Observation saved.");
    } catch (error) { toast(error.message); }
  };
  $("problem").onclick = async () => {
    $("outcome").value = "problem";
    $("observation").value ||= "Describe what happened, what was expected, and the last visible step.";
    $("saveObservation").click();
  };
  $("next").onclick = $("skip").onclick = () => choose(Math.min(state.current + 1, state.scenarios.length - 1));
  $("previous").onclick = () => choose(Math.max(0, state.current - 1));
  $("coverageToggle").onclick = async () => {
    $("coverage").hidden = !$("coverage").hidden;
    if (!$("coverage").hidden && !$("coverage").dataset.loaded) {
      const data = await fetch("coverage.json").then(response => response.json());
      const rows = data.rows.map(row =>
        `<tr><td>${esc(row.name)}</td><td>${esc(row.status)}</td><td>${esc(row.target)}</td><td>${esc(row.entry_point)}</td><td>${esc(row.prerequisite)}</td><td>${esc(row.expected)}</td><td>${esc(row.actual)}</td><td>${esc(row.remaining)}</td></tr>`
      ).join("");
      $("coverage").innerHTML = `<p>${data.baseline.total} catalog tools; ${data.baseline.registered} registered release tools, plus UI/hardware.</p><table><thead><tr><th>Tool/feature</th><th>Status</th><th>Target</th><th>Entry</th><th>Prerequisite</th><th>Expected</th><th>Evidence</th><th>Remaining</th></tr></thead><tbody>${rows}</tbody></table>`;
      $("coverage").dataset.loaded = "true";
    }
  };

  (async () => {
    try {
      state = await api("practice-status");
      render(state);
      view("welcome");
    } catch (error) {
      $("welcome").querySelector("p").textContent = error.message;
      toast(error.message);
    }
  })();
})();
