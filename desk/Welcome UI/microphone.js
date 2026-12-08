(() => {
  const token = () => sessionStorage.getItem("winston-token");

  async function api(name, body = {}) {
    if (!token() || location.protocol !== "http:") {
      return { unavailable: true, reason: "Open the Winston Windows app to choose and test a microphone." };
    }
    const response = await fetch("/api/" + name, {
      method: "POST",
      headers: {"X-Winston-Token": token(), "Content-Type": "application/json"},
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || "Request failed");
    return data;
  }

  function mount(root) {
    if (!root || root.dataset.mounted === "true") return;
    root.dataset.mounted = "true";
    root.className += " microphone";
    root.innerHTML = `
      <p class="muted">Windows captures with its main Sound input. Pi playback is a separate output and is not changed here.</p>
      <fieldset>
        <legend>Microphone routing</legend>
        <label class="radio-row"><input type="radio" name="microphone-mode" value="follow"> <span><strong>Follow Windows input</strong><small>Use the device selected in Windows Settings → System → Sound → Input.</small></span></label>
        <label class="radio-row"><input type="radio" name="microphone-mode" value="pinned"> <span><strong>Use a specific microphone</strong><small>Keep using this device even if the Windows default changes.</small></span></label>
      </fieldset>
      <label data-microphone-picker-label>Specific microphone<select data-microphone-device></select></label>
      <p class="muted" data-microphone-configured></p>
      <div class="row">
        <button class="button primary" type="button" data-microphone-start>Start microphone test</button>
        <button class="button secondary" type="button" data-microphone-stop hidden>Stop</button>
      </div>
      <div class="mic-meter" aria-label="Microphone input level"><span data-microphone-meter></span></div>
      <p role="status" data-microphone-status>Microphone test stopped. Nothing is recording.</p>`;
    const modeInputs = [...root.querySelectorAll("input[name=microphone-mode]")];
    const select = root.querySelector("[data-microphone-device]");
    const pickerLabel = root.querySelector("[data-microphone-picker-label]");
    const configured = root.querySelector("[data-microphone-configured]");
    const status = root.querySelector("[data-microphone-status]");
    const start = root.querySelector("[data-microphone-start]");
    const stop = root.querySelector("[data-microphone-stop]");
    const meter = root.querySelector("[data-microphone-meter]");
    let timer;
    let latest;

    function render(data) {
      latest = data;
      if (data.unavailable) {
        status.textContent = data.reason;
        start.disabled = true;
        return;
      }
      modeInputs.forEach(input => { input.checked = input.value === data.mode; });
      const activePinned = data.configured_device?.id || "";
      select.replaceChildren(...(data.devices || []).map(device => {
        const option = document.createElement("option");
        option.value = device.id;
        const suffix = device.duplicated_name ? ` (${device.id.slice(-12)})` : "";
        option.textContent = device.name + suffix + (device.default ? " — Windows input" : "");
        option.selected = device.id === activePinned;
        return option;
      }));
      if (!select.options.length) {
        const option = new Option("No capture input is available", "");
        select.add(option);
        select.disabled = true;
      } else {
        select.disabled = data.active;
      }
      pickerLabel.hidden = data.mode !== "pinned";
      configured.textContent = data.mode === "pinned"
        ? (data.configured_device?.available
          ? `Configured: ${data.configured_device.name}. Currently ${data.device_id === activePinned ? "capturing" : "ready"}.`
          : `Configured microphone is missing: ${data.configured_device?.name || "Unknown device"}. It will be remembered.`)
        : `Follows the main Windows input: ${data.default_device?.name || "none available"}.`;
      const active = !!data.active;
      start.hidden = active;
      start.disabled = active || !data.devices?.length;
      stop.hidden = !active;
      meter.style.width = `${Math.round((data.level || 0) * 100)}%`;
      status.textContent = data.reason || (active ? "Listening for the test." : "Microphone test stopped. Nothing is recording.");
      status.classList.toggle("attention", ["error", "waiting", "retrying"].includes(data.state));
      clearTimeout(timer);
      if (active) timer = setTimeout(refresh, 650);
    }

    async function refresh() {
      try { render(await api("microphone-status")); }
      catch (error) { status.textContent = error.message || "Could not reach Winston."; start.disabled = true; }
    }

    async function choose() {
      const mode = modeInputs.find(input => input.checked)?.value || "follow";
      try {
        render(await api("microphone-configure", {
          mode,
          device_id: mode === "pinned" ? select.value : "",
        }));
      } catch (error) {
        status.textContent = error.message;
      }
    }
    modeInputs.forEach(input => { input.onchange = choose; });
    select.onchange = choose;
    start.onclick = async () => {
      start.disabled = true;
      try { render(await api("microphone-test-start")); }
      catch (error) { status.textContent = error.message; start.disabled = false; }
    };
    stop.onclick = async () => {
      try { render(await api("microphone-test-stop")); }
      catch (error) { status.textContent = error.message; }
    };
    addEventListener("pagehide", () => clearTimeout(timer), {once: true});
    refresh();
  }

  window.WinstonMicrophone = {mount};
  addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-microphone]").forEach(mount);
  });
})();
