// Welcome's only way out to Winston. Every call goes to the local Windows worker's authenticated API.
// A capability is used only when the worker reports it in /api/status `welcome_runtime`. Anything missing falls back:
// no voice -> captions, no camera preview -> the camera steps offer Skip, no speaker verification -> one-click Continue.
// With no worker at all (the page opened from disk or a plain web server) progress is kept in this browser only.
const WelcomeRuntime = (() => {
  const hash = new URLSearchParams(location.hash.slice(1));
  if (hash.get("t")) {
    sessionStorage.setItem("winston-token", hash.get("t"));
    sessionStorage.setItem("winston-welcome-offered", "1");
    history.replaceState(null, "", location.pathname + location.search);
  }
  const token = sessionStorage.getItem("winston-token") || "";
  const connected = Boolean(token) && location.protocol === "http:";

  async function api(name, body = {}, { timeout = 15000 } = {}) {
    if (!connected) throw new Error("Winston isn't connected");
    const stop = new AbortController(), timer = setTimeout(() => stop.abort(), timeout);
    try {
      const response = await fetch("/api/" + name, {
        method: "POST", signal: stop.signal,
        headers: { "Content-Type": "application/json", "X-Winston-Token": token },
        body: JSON.stringify(body),
      });
      const value = await response.json().catch(() => ({}));
      if (!response.ok || value.error) throw new Error(value.error || "Request failed");
      return value;
    } finally {
      clearTimeout(timer);
    }
  }

  let caps = { narration: false, voicePreview: false, voiceDescribe: false, voices: [], camera: { reached: false, ready: false, why: "" }, cameraPreview: false, previewTransport: null,
    faceEnroll: false, faceVerify: false, speakerVerification: false };
  let status = null;

  /** Reads what this Winston can do right now. Missing entries mean "not available". */
  async function refresh() {
    if (!connected) return caps;
    try {
      const response = await fetch("/api/status", { headers: { "X-Winston-Token": token } });
      status = await response.json();
    } catch {
      return caps;
    }
    const rt = status.welcome_runtime || {};
    const ids = new Set();
    const voices = (Array.isArray(rt.voice?.catalog) ? rt.voice.catalog : []).filter(v => {
      if (!v || v.playable !== true || typeof v.id !== "string" || !v.id ||
          typeof v.name !== "string" || !v.name || ids.has(v.id)) return false;
      ids.add(v.id);
      return true;
    }).map(({ id, name }) => ({ id, name }));
    caps = {
      narration: rt.voice?.say === true,
      voicePreview: rt.voice?.preview === true,
      voiceDescribe: rt.voice?.describe === true,
      voices,
      cameraPreview: rt.camera?.preview === true && ["pi_screen", "private_link"].includes(rt.camera?.preview_transport),
      previewTransport: rt.camera?.preview_transport || null,
      faceEnroll: rt.camera?.enroll === true,
      faceVerify: rt.camera?.verify === true,
      // Why the camera can't be used, in the desk unit's own plain words; `reached` is false when it didn't answer at all.
      camera: { reached: rt.camera?.reached === true, ready: rt.camera?.pi_ready === true, why: String(rt.camera?.why || "") },
      // The worker reports voiceprint "not_installed" until a local speaker-verification backend exists.
      speakerVerification: rt.speaker_verification === true && status.camera?.voiceprint !== "not_installed",
    };
    return caps;
  }

  // ------------------------------------------------------------ progress, kept locally too
  const LOCAL = "winston.welcome";        // ../index.html reads `.done` to show Welcome only once
  const local = {
    read() { try { return JSON.parse(localStorage.getItem(LOCAL)) || {}; } catch { return {}; } },
    write(value) { try { localStorage.setItem(LOCAL, JSON.stringify({ ...local.read(), ...value })); return true; } catch { return false; } },
  };

  async function load() {
    const here = local.read();
    if (!connected) return { complete: !!here.done, stage: here.stage, settings: here.settings || {} };
    try {
      return await api("welcome-progress");
    } catch {
      return { complete: !!here.done, stage: here.stage, settings: here.settings || {} };
    }
  }
  async function progress(stage, settings = {}) {
    local.write({ stage, settings: { ...(local.read().settings || {}), ...settings } });
    if (!connected) return null;
    return api("welcome-progress", { stage, settings });
  }
  async function finish(settings) {
    if (connected) await api("welcome-finish", { settings });
    local.write({ stage: "finish", done: true, settings: { ...(local.read().settings || {}), ...settings } });
  }

  // ------------------------------------------------------------ voice. Every call may fail; the page then shows captions.
  const voice = {
    /** Warms Winston's speaking voice. Resolves false if it isn't ready in time. */
    async prepare(choice, ms = 4000) {
      if (!caps.narration) return false;
      try { await api("voice-prepare", choice, { timeout: ms }); return true; } catch { return false; }
    },
    /** Resolves when the line has been spoken. Rejects if the voice is slow or fails. */
    say(line, choice) { return api("voice-say", { text: line, ...choice }, { timeout: Math.max(6000, line.length * 140) }); },
    stop() { return caps.narration || caps.voicePreview ? api("voice-stop").catch(() => {}) : Promise.resolve(); },
    preview(choice, line) { return api("voice-preview", { text: line, ...choice }, { timeout: 70000 }); },
    /** Samples of a voice he described in his own words. Slow: the desk unit asks for them to be made. */
    describe(words) { return api("voice-describe", { words }, { timeout: 130000 }); },
    /** Keeps the sample he picked as his voice. Resolves with { voice: { id, name } }. */
    keep(voice) { return api("voice-keep", { voice }, { timeout: 80000 }); },
    /** Asks the desk unit for its voices again. Resolves with { voices, reached }; `refresh()` afterwards shows them. */
    again() { return api("voice-refresh", {}, { timeout: 30000 }); },
  };

  // ------------------------------------------------------------ the Pi camera. Preview, enroll and verify are separate.
  const camera = {
    /** Starts the live preview. Returns { url } for this page to show. */
    /** Asks the desk unit about its camera again. `refresh()` afterwards shows what it said. */
    again() { return api("camera-refresh", {}, { timeout: 20000 }); },
    previewStart() { return api("camera-preview-start"); },
    /** { active, faces, exclusive }. `faces` is only what the Pi's detector reports. */
    previewState() { return api("camera-preview-state"); },
    /** One frame of the live picture, { jpeg, faces, box }, when the preview comes as frames instead of a link. */
    frame() { return api("camera-preview-frame", {}, { timeout: 5000 }); },
    previewStop() { return connected ? api("camera-preview-stop").catch(() => {}) : Promise.resolve(); },
    /** Saves a face profile on the Pi. Only called after Craige chose "Learn my face". */
    /** One pose of his face, taken from the live preview's own frames: "front" first, then the rest. */
    enroll(pose = "front") { return api("face-enroll", { consent: true, purpose: "enrollment", pose }, { timeout: 40000 }); },
    /** One fresh check with the Pi verifier. */
    verify() { return api("face-verify", { purpose: "authorized_retest" }, { timeout: 20000 }); },
  };
  /** Learning his voice on the Pi, one line at a time. The microphones are Winston's own; this page records nothing. */
  const speaker = {
    begin() { return api("voiceid-begin", { consent: true }); },
    listen(line) { return api("voiceid-listen", { line }, { timeout: 50000 }); },
    finish() { return api("voiceid-finish"); },
    check() { return api("voiceid-check", {}, { timeout: 50000 }); },
  };

  /** Puts something on his list. It is on Today when Welcome is finished. */
  const addTask = text => api("day-add", { text });
  /** His signature as a PNG data URL: kept only on this PC, locked by Windows to his account. */
  const saveSignature = picture => api("signature-save", { picture }, { timeout: 15000 });

  const m365 = {
    status() { return api("microsoft365-status"); },
    verify(mailbox, capability, resource) { return api("microsoft365-verify", { mailbox, capability, resource }, { timeout: 30000 }); },
  };

  return { connected, refresh, get caps() { return caps; }, get status() { return status; }, load, progress, finish, local,
    voice, camera, speaker, m365, addTask, saveSignature };
})();
