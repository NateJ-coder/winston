// Live answers, when this page is opened from Winston. The service looks them up: Winston/winston/lookup_desk.py.
// Opened any other way there is no service, so the labelled demo in sample-data.js stays.
(() => {
  const given = new URLSearchParams(location.hash.slice(1)).get("t");
  if (given) {
    sessionStorage.setItem("winston-token", given);
    history.replaceState(null, "", location.pathname + location.search);      // keep the key out of the address bar
  }
  const token = location.protocol === "file:" ? "" : sessionStorage.getItem("winston-token");
  if (!token) return;

  window.LookupSource = {
    label: "",
    /** lookup.html?q=… opens with that question. Without one, the page waits for him: a search may cost money. */
    opening: new URLSearchParams(location.search).get("q") || "",
    examples: ["What is the repo rate now?", "What does the CSOS do?", "How does a heat pump work?"],
    suggestions: result => result.suggestions || [],
    async ask(question, previous) {
      let response;
      try {
        response = await fetch("/api/lookup-ask", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Winston-Token": token },
          body: JSON.stringify({ question, previous: previous?.id }),
          signal: AbortSignal.timeout(150_000),
        });
      } catch {
        return { message: "Winston isn't answering. Check that it's running, then open Lookup from its window again." };
      }
      if (response.status === 401) return { message: "Winston has restarted since this page opened. Please open Lookup from its window again." };
      const answer = await response.json();
      if (!response.ok || !(answer.result || answer.message)) throw new Error(answer.error || "Lookup failed");
      return answer;
    },
  };
})();
