(() => {
  const hash = new URLSearchParams(location.hash.slice(1));
  if (hash.get("t")) {
    sessionStorage.setItem("winston-token", hash.get("t"));
    sessionStorage.setItem("winston-welcome-offered", "1");
    history.replaceState(null, "", location.pathname + location.search);
  }
  const token = sessionStorage.getItem("winston-token") || "";
  if (!token) return;

  async function api(name, body) {
    const response = await fetch("/api/" + name, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Winston-Token": token },
      body: JSON.stringify(body || {}),
    });
    const value = await response.json().catch(() => ({}));
    if (!response.ok || value.error) throw new Error(value.error || "Request failed");
    return value;
  }

  let practiceAfter = Date.now() / 1000 - 10;
  let polling = null;
  let heartbeat = null;
  Toolbox.connect("settings.load", () => api("welcome-settings"));
  Toolbox.connect("settings.save", async settings => {
    const current = await api("welcome-settings");
    const oldVoice = current.voice;
    const placeholder = Toolbox.VOICES.some(v => v.id === settings.voice?.id && !v.library);
    if (oldVoice?.id && !Toolbox.VOICES.some(v => v.id === oldVoice.id) && placeholder) {
      settings = { ...settings, voice: oldVoice };
    }
    return api("welcome-settings", {
      // Only Welcome's own Finish (welcome.html) marks Welcome complete. Personalise and tap settings never do.
      settings, complete: location.search.includes("complete"),
    });
  });
  Toolbox.connect("touch.practice", async ({ on }) => {
    clearInterval(polling);
    clearInterval(heartbeat);
    await api("touch-practice", { on });
    if (!on) return;
    heartbeat = setInterval(() => api("touch-practice", { on: true }).catch(error =>
      console.error("touch practice heartbeat", error)), 60_000);
    polling = setInterval(async () => {
      try {
        const result = await api("touch-practice-events", { after: practiceAfter });
        for (const request of result.events || []) {
          practiceAfter = Math.max(practiceAfter, request.created);
          Toolbox.touch(touch.GESTURE_EVENTS[request.payload.gesture]);
        }
      } catch (error) {
        console.error("touch practice", error);
      }
    }, 400);
  });

  async function connectionStatus() {
    try {
      const response = await fetch("/api/status", { headers: { "X-Winston-Token": token } });
      const status = await response.json();
      Toolbox.setPhysicalTouch(status.mode === "pi" && status.worker.code === "connected");
    } catch {
      Toolbox.setPhysicalTouch(false);
    }
  }
  connectionStatus();
  setInterval(connectionStatus, 4000);
  addEventListener("pagehide", () => api("touch-practice", { on: false }).catch(() => {}));
})();

const touch = {
  GESTURE_EVENTS: {
    one: "touch_pressed",
    two: "touch_double_pressed",
    three: "touch_triple_pressed",
    hold: "touch_held",
  },
};
