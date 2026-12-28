// PREVIEW FIXTURE ONLY. Simulates Winston's local API so Welcome can be tried without the worker, the Pi or Microsoft.
// It is active only with ?fixture=<scenario>, and never when a real Winston token is present.
// Nothing here is live: no camera opens, no voice plays, nothing is signed in. welcome.js and m365.js run unchanged;
// only fetch("/api/...") is answered from this file.
//
//   ?fixture=all       every runtime capability is reported, everything succeeds (Teams verification needs admin approval)
//   ?fixture=none      nothing is wired: captions only, no camera preview, no speaker verification
//   ?fixture=cancel    as "all", but the first Microsoft sign-in is cancelled; the next one succeeds
//   ?fixture=twofaces  as "all", but the first capture sees two faces
// Add &reset to forget the fixture's saved state and Welcome's progress.
const WelcomeFixture = (() => {
  const params = new URLSearchParams(location.search);
  const scenario = params.get("fixture");
  const hasRealToken = new URLSearchParams(location.hash.slice(1)).has("t")
    || (sessionStorage.getItem("winston-token") && sessionStorage.getItem("winston-token") !== "fixture");
  if (!scenario || hasRealToken || !["all", "none", "cancel", "twofaces"].includes(scenario)) return { active: false };

  const KEY = "winston.welcome.fixture." + scenario;
  if (params.has("reset")) {
    localStorage.removeItem(KEY);
    localStorage.removeItem("winston.welcome");
    params.delete("reset");
    history.replaceState(null, "", location.pathname + "?" + params);
  }
  sessionStorage.setItem("winston-token", "fixture");

  const MAILBOX = "craige@example.test", SECOND = "office@example.test";
  const LABELS = {
    outlook_index: "Basic Outlook indexing", outlook_read: "Read messages", outlook_draft: "Prepare drafts with attachments",
    outlook_send: "Send approved mail", calendar_read: "Read availability", calendar_write: "Arrange meetings and issue invitations",
    onedrive: "Read selected OneDrive folders", sharepoint: "Read selected SharePoint folders",
    teams_chat: "Read selected Teams chats", teams_channel: "Read selected Teams channels",
  };
  const fresh = () => ({
    settings: { name: "Craige", wake: { idleMinutes: 15, briefingMorning: "09:00", briefingEvening: "17:30", display: "ask" } },
    stage: "hello", complete: false, cameraRequested: false,
    face: { profile: false, enrolls: 0, verifies: 0 }, preview: { active: false, started: 0 },
    m365: { accounts: {}, attempts: 0, workingUntil: 0, signIns: 0 },
    violations: [],
  });
  let db;
  try { db = { ...fresh(), ...JSON.parse(localStorage.getItem(KEY)) }; } catch { db = fresh(); }
  const keep = () => localStorage.setItem(KEY, JSON.stringify(db));
  const violation = text => { db.violations.push(text); console.error("Welcome fixture violation:", text); };
  const wired = scenario !== "none";
  const wait = ms => new Promise(done => setTimeout(done, ms));

  function m365Status() {
    const now = Date.now();
    const working = db.m365.workingUntil > now;
    if (!working && db.m365.pending) {                 // the simulated browser sign-in has ended
      const { mailbox, capabilities } = db.m365.pending;
      const cancelled = scenario === "cancel" && db.m365.attempts === 1;
      const previous = db.m365.accounts[mailbox] || {};
      db.m365.accounts[mailbox] = cancelled
        ? { ...previous, mailbox, state: previous.state === "signed_in" ? "signed_in" : "disconnected", capabilities: previous.capabilities || {},
          message: "Microsoft sign-in did not finish (AADSTS50126). You can retry or skip." }
        : { mailbox, state: "signed_in", message: "Signed in. Target mailbox is primary.",
          capabilities: Object.fromEntries(capabilities.map(k => [k, { requested: true, state: previous.capabilities?.[k]?.state || "needs_verification" }])) };
      db.m365.pending = null;
      keep();
    }
    const accounts = Object.values(db.m365.accounts).map(a => ({ ...a, id: a.mailbox, waiting: working && db.m365.pending?.mailbox === a.mailbox }));
    const primary = accounts.find(a => a.mailbox === MAILBOX);
    return {
      accounts, working,
      catalog: { accounts: [{ label: MAILBOX, kind: "primary" }, { label: SECOND, kind: "secondary" }],
        capabilities: Object.fromEntries(Object.entries(LABELS).map(([k, label]) => [k, { label }])) },
      state: working ? "waiting" : primary?.state === "signed_in" ? "saved" : "disconnected",
      mailbox: MAILBOX, message: primary?.message || "",
    };
  }

  function preview() {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="380" height="560" viewBox="0 0 380 560"><rect width="380" height="560" fill="#24313a"/>
      <circle cx="190" cy="250" r="78" fill="#7c8f99"/><path d="M60 560c0-110 60-170 130-170s130 60 130 170z" fill="#7c8f99"/></svg>`;
    // A drawn stand-in, not a camera picture. The page shows it mirrored, as it would a real preview.
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  }

  const handlers = {
    async status() {
      return {
        mode: "pi", worker: { code: "connected" }, user: "fixture",
        welcome: { complete: db.complete },
        camera: { requested: db.cameraRequested, pi_status: db.cameraRequested ? "on" : "off", voiceprint: wired ? "fixture" : "not_installed" },
        welcome_runtime: wired ? {
          voice: { say: true, preview: true, describe: true, catalog: [
            { id: "fixture-valet", name: "Fixture valet", playable: true },
            { id: "fixture-fireside", name: "Fixture fireside", playable: true },
          ] },
          camera: { preview: true, preview_transport: "private_link", enroll: true, verify: true },
          speaker_verification: true,
        } : { camera: { reached: true, pi_ready: false, why: "the part that shows the camera picture on the PC and saves a face from Welcome isn't built yet" } },
        microsoft365: m365Status(),
      };
    },
    async "welcome-progress"(body) {
      if ("stage" in body) {
        db.stage = body.stage;
        Object.assign(db.settings, body.settings || {});
        keep();
      }
      return { complete: db.complete, stage: db.stage, settings: db.settings };
    },
    async "welcome-finish"(body) {
      Object.assign(db.settings, body.settings || {});
      db.complete = true;
      db.stage = "finish";
      db.cameraRequested = body.settings?.privacy?.cameraChecks === true;
      keep();
      return { complete: true, stage: "finish", settings: db.settings };
    },
    async "welcome-settings"() { return db.settings; },
    async "day-add"(body) { return { handled: true, task: { id: String(Math.random()), text: body.text, due_at: null } }; },
    async "voice-prepare"() { await wait(600); return { ok: true }; },
    async "voice-say"(body) { await wait(Math.max(1200, 55 * String(body.text || "").length)); return { ok: true, simulated: true }; },
    async "voice-stop"() { return { ok: true }; },
    async "voice-preview"() { await wait(1600); return { ok: true, simulated: true }; },
    async "signature-save"(body) {
      if (!String(body.picture || "").startsWith("data:image/png;base64,")) return { error: "That isn't a signature I can keep" };
      db.signature = true; keep();
      return { saved: true, at: Date.now() / 1000 };
    },
    async "voice-describe"(body) {
      await wait(1200);
      if (!String(body.words || "").trim()) return { error: "Tell me a little about how I should sound" };
      db.described = (db.described || 0) + 1;
      if (db.described > 3) return { error: "That's 3 tries today, which is the limit. Choose one of these, or try again tomorrow" };
      return { samples: [1, 2, 3].map(n => ({ id: "own-" + n, name: "Your description, " + n })), left: 3 - db.described };
    },
    async "voice-keep"(body) { await wait(600); return { voice: { id: "kept-" + body.voice, name: "Your own" } }; },
    async "camera-preview-start"() {
      if (!wired) return { error: "Camera preview isn't available" };
      db.preview = { active: true, started: Date.now() };
      keep();
      return { url: preview(), transport: "private_link" };
    },
    async "camera-preview-state"() {
      if (!db.preview.active) return { active: false };
      const since = Date.now() - db.preview.started;
      const faces = since < 1500 ? 0 : scenario === "twofaces" && db.face.enrolls === 0 ? 2 : 1;
      return { active: true, faces, exclusive: false, box: faces === 1 ? [0.295, 0.307, 0.41, 0.279] : undefined };
    },
    async "camera-preview-stop"() { db.preview.active = false; keep(); return { active: false }; },
    async "face-enroll"(body) {
      if (!["front", "left", "right", "up"].includes(body?.pose)) violation("enrollment without a pose");
      if (db.face.profile) violation("a second enrollment was requested after the profile was saved");
      db.face.enrolls += 1;
      keep();
      await wait(2500);
      if (scenario === "twofaces" && db.face.enrolls === 1) return { status: "multiple_faces", operation: "enroll" };
      if (body.pose === "up") { db.face.profile = true; db.cameraRequested = true; }
      keep();
      return { status: "match", operation: "enroll", pose: body.pose, reason: "Fixture pose kept; no frames were retained." };
    },
    async "face-verify"() {
      if (db.preview.active) violation("verification started while the preview was still open");
      db.face.verifies += 1;
      keep();
      await wait(1800);
      return { status: db.face.profile ? "match" : "not_enrolled", operation: "verify" };
    },
    async "camera-refresh"() { await wait(600); return { reached: true, pi_ready: false, why: "no camera is plugged into this Pi" }; },
    async "voice-refresh"() { await wait(600); return wired ? { voices: [{ id: "fixture-valet", name: "Fixture valet" }], reached: true } : { voices: [], reached: false }; },
    async "voiceid-begin"() { db.voiceLines = 0; keep(); return { available: true, learned: false }; },
    async "voiceid-listen"() {
      await wait(1500);
      if (db.voiceLines === 1 && !db.voiceMissed) { db.voiceMissed = true; keep(); return { status: "nothing" }; }
      db.voiceLines += 1; keep();
      return { status: "heard", lines: db.voiceLines };
    },
    async "voiceid-finish"() { return db.voiceLines >= 5 ? { status: "learned" } : { status: "more" }; },
    async "voiceid-check"() { await wait(1500); return { match: true }; },
    async "microsoft365-status"() { return m365Status(); },
    async "microsoft365-connect"(body) {
      const status = m365Status();
      if (status.working) return { ...(db.m365.accounts[db.m365.pending.mailbox] || {}), waiting: true };
      db.m365.attempts += 1;
      db.m365.signIns += 1;
      db.m365.workingUntil = Date.now() + 3500;
      db.m365.pending = { mailbox: body.mailbox || MAILBOX, capabilities: body.capabilities || [], resource: body.resource || "" };
      keep();
      return { mailbox: body.mailbox || MAILBOX, state: "disconnected", waiting: true };
    },
    async "microsoft365-verify"(body) {
      const account = db.m365.accounts[body.mailbox];
      if (!account || account.state !== "signed_in") return { error: "Sign in to this Microsoft 365 account first." };
      await wait(500);
      if (String(body.capability).startsWith("teams_")) {
        return { error: "Microsoft did not allow this selected resource. Check consent, sharing, or administrator approval. (Authorization_RequestDenied)", state: "unverified" };
      }
      if (["onedrive", "sharepoint"].includes(body.capability) && !body.resource) return { error: "Paste a familiar Microsoft link first.", state: "unverified" };
      account.capabilities[body.capability] = { ...(account.capabilities[body.capability] || {}), state: "verified" };
      keep();
      return { account: body.mailbox, capability: body.capability, state: "verified" };
    },
    async "microsoft365-disconnect"(body) { delete db.m365.accounts[body.mailbox]; keep(); return { disconnected: true }; },
  };

  const realFetch = window.fetch.bind(window);
  window.fetch = async (url, init = {}) => {
    const path = new URL(url, location.href).pathname;
    if (!path.startsWith("/api/")) return realFetch(url, init);
    const name = path.slice(5);
    let body = {};
    try { body = JSON.parse(init.body || "{}"); } catch { /* empty */ }
    await wait(120);
    const handler = handlers[name];
    const value = handler ? await handler(body) : { error: "unknown action" };
    return new Response(JSON.stringify(value), { status: handler ? 200 : 404, headers: { "Content-Type": "application/json" } });
  };

  const LABEL = { all: "everything available", none: "nothing wired", cancel: "first Microsoft sign-in cancelled", twofaces: "two faces on first capture" };
  return { active: true, scenario, label: `${LABEL[scenario]}. Simulated; nothing here is live.`, get state() { return db; } };
})();
