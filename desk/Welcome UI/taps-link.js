// How the tap pages (taps.html) reach Winston: his saved taps, and each real tap while he practises.
// Opened without Winston, nothing is saved and the picture stands in for the sensor.
const TapsLink = (() => {
  const token = new URLSearchParams(location.hash.slice(1)).get("t") || sessionStorage.getItem("winston-token") || "";
  if (location.hash) {
    sessionStorage.setItem("winston-token", token);
    history.replaceState(null, "", location.pathname);                 // keep the key out of the address bar
  }
  async function api(name, body = {}) {
    const response = await fetch("/api/" + name, { method: "POST", headers: { "Content-Type": "application/json", "X-Winston-Token": token }, body: JSON.stringify(body) });
    const value = await response.json().catch(() => ({}));
    if (!response.ok || value.error) throw new Error(value.error || "Request failed");
    return value;
  }

  let after = Date.now() / 1000 - 10, polling, heartbeat, real = false;
  /** While he practises, real taps come to this page and run nothing. Winston ends it by himself after five quiet minutes. */
  async function practise(on) {
    clearInterval(polling);
    clearInterval(heartbeat);
    if (!token) return;
    try { await api("touch-practice", { on }); } catch (error) { return console.error("touch practice", error); }
    if (!on) return;
    heartbeat = setInterval(() => api("touch-practice", { on: true }).catch(() => {}), 60_000);
    polling = setInterval(async () => {
      try {
        for (const tap of (await api("touch-practice-events", { after })).events || []) {
          after = Math.max(after, tap.created);
          dispatchEvent(new CustomEvent("winston:tap", { detail: tap.payload.gesture }));
        }
      } catch (error) { console.error("touch practice", error); }
    }, 400);
  }
  async function connection() {
    try {
      const status = await (await fetch("/api/status", { headers: { "X-Winston-Token": token } })).json();
      real = status.mode === "pi" && status.worker.code === "connected";
    } catch { real = false; }
  }
  if (token) {
    connection();
    setInterval(connection, 4000);
    addEventListener("pagehide", () => api("touch-practice", { on: false }).catch(() => {}));
  }

  return {
    /** True while the desk unit is connected, so the sensor counts and the picture doesn't. */
    real: () => real,
    practise,
    async load() {
      if (!token) return {};
      const { taps } = await api("welcome-settings");
      return Object.fromEntries(Object.entries(taps).map(([gesture, { action }]) => [gesture, action]));
    },
    save: taps => token ? api("welcome-settings", { settings: { taps } }) : Promise.resolve(),
  };
})();
