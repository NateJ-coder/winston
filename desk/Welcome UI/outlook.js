(() => {
  const button = document.getElementById("connectOutlook");
  const message = document.getElementById("outlookStatus");
  if (!button || !message || location.protocol !== "http:") return;
  const token = sessionStorage.getItem("winston-token");
  if (!token) return;
  let timer;
  async function refresh(action) {
    clearTimeout(timer);
    button.disabled = true;
    try {
      const response = await fetch("/api/outlook-" + action, {
        method: "POST", headers: {"X-Winston-Token": token, "Content-Type": "application/json"}, body: "{}"
      });
      const data = await response.json();
      if (!response.ok || data.error || !data.state) throw new Error();
      message.textContent = data.message || (data.state === "saved"
        ? "Sign-in saved on this PC for " + data.mailbox + "." : "Optional · " + data.mailbox);
      button.textContent = data.state === "saved" ? "Reconnect Outlook" : "Connect Outlook";
      button.disabled = data.state === "waiting";
      if (button.disabled) timer = setTimeout(() => refresh("status"), 1500);
    } catch {
      message.textContent = "Couldn’t reach Winston. Open the current Windows app to retry.";
      button.disabled = false;
    }
  }
  button.onclick = () => refresh("connect");
  refresh("status");
  addEventListener("pagehide", () => clearTimeout(timer));
})();
