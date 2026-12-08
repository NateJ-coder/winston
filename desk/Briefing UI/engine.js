// The briefing conversation: who is waiting for whom, and what each answer does. No page, sound or sample data in here.
// Buttons, typed phrases and (later) real speech all go through act(), so they cannot behave differently.
//
// `voice` needs say(line, from, { sentence, done }) and stop(). A line is { text: [sentences], pace }.
// `store` needs read() and write(changes). It must survive a restart. It holds:
//   declined: the local date he said "Not today", which covers every period
//   covered:  the last local date he started each period's briefing, such as { morning: "2026-12-07" }
const Briefing = (() => {
  const SILENCE = 45_000;                            // an unanswered invitation goes away. Decisions in the briefing never do.
  const INVITATION = { text: ["Ready for your morning briefing, sir?"] };
  const READY = { text: ["Whenever you're ready, sir."] };
  const localDate = d => [d.getFullYear(), d.getMonth() + 1, d.getDate()].map(n => String(n).padStart(2, "0")).join("-");

  function create({ points, closing, voice, store, period = "morning", changed = () => {}, now = () => new Date(), setTimer = (f, ms) => setTimeout(f, ms), clearTimer = id => clearTimeout(id) }) {
    const idle = () => ({ phase: "idle", index: -1, point: null, line: null, at: 0, speaking: false, paused: false, reading: false, returned: false, outcomes: {} });
    let s = idle(), ticket = 0, silence = null, held = null;      // held: what happens once the current line has been said

    /** Stops the voice and every timer. Anything still on its way back holds an old ticket, so it is ignored. */
    function hush() {
      ticket += 1;
      clearTimer(silence);
      silence = null;
      s.speaking = false;
      voice.stop();
    }
    function tell(line, then, from = 0) {
      hush();
      const mine = ticket;
      Object.assign(s, { line, at: from, speaking: true, paused: false });
      held = then;
      voice.say(line, from, {
        sentence(n) { if (mine === ticket) { s.at = n; changed(s); } },
        done() {
          if (mine !== ticket) return;
          ticket += 1;
          s.speaking = false;
          held = null;
          then();
          changed(s);
        },
      });
    }
    const wait = () => {};                           // he answers when he likes

    function show(n) {
      if (n >= points.length) {
        Object.assign(s, { phase: "closing", index: n, point: null, reading: false, returned: false });
        return tell({ text: [closing(s.outcomes)] }, stop);
      }
      const point = points[n];
      Object.assign(s, { phase: "presenting", index: n, point, reading: false, returned: false });
      tell(point.say, point.yes ? wait : () => { s.outcomes[point.id] = "heard"; show(n + 1); });
    }
    function stop() { hush(); held = null; s = idle(); }
    /** Begin and "Catch me up" both come here. It counts from this moment, even if he ends early. */
    function start() {
      store.write({ covered: { ...store.read().covered, [period]: localDate(now()) } });
      s.outcomes = {};
      show(0);
    }
    const live = () => s.phase === "presenting" || s.phase === "closing";
    /** Why Winston won't invite him by himself right now: "declined", "covered" or null. */
    function quiet() {
      const { declined, covered } = store.read(), today = localDate(now());
      return declined === today ? "declined" : covered?.[period] === today ? "covered" : null;
    }

    // Each returns false when it makes no sense right now, and then nothing has changed.
    const actions = {
      /** Automatic: the only one that stays quiet once he has answered. */
      arrive() {
        if (s.phase !== "idle" || quiet()) return false;
        s.phase = "invited";
        tell(INVITATION, () => { silence = setTimer(() => { silence = null; if (s.phase === "invited") { stop(); changed(s); } }, SILENCE); });
      },
      begin() { if (s.phase !== "invited") return false; start(); },
      decline() { if (s.phase !== "invited") return false; store.write({ declined: localDate(now()) }); stop(); },
      dismiss() { if (s.phase !== "invited") return false; stop(); },
      /** He asked, so it always works. */
      catchUp() { if (live()) return false; start(); },

      pause() {
        if (!live() || s.paused || s.reading) return false;
        const then = s.speaking ? held : null;
        hush();
        held = then;
        s.paused = true;
      },
      /** Picks up from the start of the sentence that was cut off. */
      resume() {
        if (s.reading) return actions.back();
        if (!s.paused) return false;
        s.paused = false;
        if (held) tell(s.line, held, s.at);
      },
      repeat() { if (!live()) return false; show(s.index); },
      skip() {
        if (!live()) return false;
        if (s.phase === "closing") return void stop();
        s.outcomes[s.point.id] ??= s.point.yes ? "deferred" : "skipped";
        show(s.index + 1);
      },
      end() { if (s.phase === "idle") return false; stop(); },

      /** Opening something only means he has seen it. */
      review() {
        if (!s.point?.draft || s.reading) return false;
        hush();
        held = null;
        Object.assign(s, { reading: true, paused: false, returned: false });
        s.outcomes[s.point.id] = "viewed";
      },
      back() {
        if (!s.reading) return false;
        Object.assign(s, { reading: false, returned: true });
        tell(READY, wait);
      },
      yes() {
        if (!s.point?.yes || s.reading) return false;
        if (s.returned) return actions.skip();
        if (s.point.draft) return actions.review();
        s.outcomes[s.point.id] = "accepted";
        show(s.index + 1);
      },
      no() {
        if (!s.point?.yes || s.reading || s.returned) return false;
        if (s.outcomes[s.point.id] !== "viewed") s.outcomes[s.point.id] = "deferred";
        show(s.index + 1);
      },
    };

    function act(name) {
      const did = Object.hasOwn(actions, name) && actions[name]() !== false;
      if (did) changed(s);
      return did;
    }

    // Whole phrases only, so "don't stop" is never heard as "stop".
    const PHRASES = {
      yes: ["yes", "yes please", "please do", "go ahead", "sure", "ok", "okay"],
      no: ["no", "no thanks", "no thank you", "not now", "later", "leave it", "leave it for now"],
      skip: ["next", "next point", "skip", "skip it", "skip that", "move on"],
      repeat: ["repeat", "repeat that", "say that again", "again"],
      end: ["thats enough", "that is enough", "enough", "stop", "end", "end the briefing"],
      pause: ["pause", "hold on", "wait", "one moment"],
      resume: ["resume", "continue", "carry on", "go on"],
      review: ["review draft", "review the draft", "show me", "show me the draft", "open the draft", "open it"],
      back: ["back", "go back", "back to the briefing"],
      begin: ["begin", "start", "im ready"],
      decline: ["not today"],
      catchUp: ["catch me up", "brief me", "start the briefing"],
    };
    /** Turns what he said into an action, or null when Winston shouldn't guess. */
    function understand(said) {
      const text = said.toLowerCase().replace(/['’]/g, "").replace(/[^a-z ]/g, " ").replace(/\b(winston|sir)\b/g, " ").replace(/\s+/g, " ").trim();
      const meant = Object.keys(PHRASES).find(name => PHRASES[name].includes(text) || PHRASES[name].includes(text.replace(/ please$/, "")));
      if (!meant) return null;
      if (s.phase === "invited") return { yes: "begin", catchUp: "begin", no: "dismiss" }[meant] || meant;
      if (meant === "resume" && live() && !s.paused && !s.reading) return s.speaking ? null : "skip";
      return meant;
    }
    const hear = said => { const name = understand(said); return name && act(name) ? name : null; };

    /** The voice changed, so say the rest of the current line with the new one. */
    const revoice = () => { if (s.speaking) tell(s.line, held, s.at); };
    return { act, hear, revoice, quiet, get state() { return s; } };
  }
  return { create, localDate };
})();
if (typeof module !== "undefined") module.exports = Briefing;
