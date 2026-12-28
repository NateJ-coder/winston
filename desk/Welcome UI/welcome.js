// Welcome: the first time Craige meets Winston.
// welcome-flow.js holds what is said; welcome-runtime.js is the only way out to Winston. This file draws and sequences.
//
// Promises kept here:
// - The camera and microphone are off on arrival. The preview opens only from "Open camera preview",
//   and stops on Skip, on leaving the step or page, or before any exclusive capture.
// - Opening the preview never saves a face. Only "Learn my face" does, once; Back and Retry never enroll twice.
// - Microsoft sign-in starts only from the component's own Connect button. Winston is quiet until it ends.
// - Only Finish marks Welcome complete. Every button works without waiting for narration.
(() => {
  const F = WelcomeFlow, R = WelcomeRuntime;
  const fixtureActive = () => typeof WelcomeFixture !== "undefined" && WelcomeFixture.active;
  const $ = id => document.getElementById(id);
  const surface = $("surface"), arch = $("arch"), point = $("point"), titleNode = $("title"), eyebrowNode = $("eyebrow");
  const bodyNode = $("body"), statusNode = $("status"), answersNode = $("answers"), captionNode = $("caption");
  const feed = $("feed"), feedImage = $("feedImage"), feedNote = $("feedNote"), cameraOn = $("cameraOn"), faceSeen = $("faceSeen");
  const backButton = $("back"), muteButton = $("mute"), captionsButton = $("captions"), skipButton = $("skipLine");
  FaceMesh.attach(feed, feedImage);                 // the glowing points over his face while Winston learns it
  const m365Root = document.querySelector("[data-m365]");

  const UI_KEY = "winston.welcome.ui";
  const ui = (() => { try { return { muted: false, captions: true, ...JSON.parse(localStorage.getItem(UI_KEY)) }; } catch { return { muted: false, captions: true }; } })();
  const keepUi = () => { try { localStorage.setItem(UI_KEY, JSON.stringify(ui)); } catch { /* fine */ } };

  const state = {
    stage: "hello", sub: null, busy: false,
    saved: {},            // settings saved earlier (in Settings or on an earlier visit)
    name: "", about: "", described: [], style: "butler", voice: null, voicePreviewTicket: 0, voiceStop: Promise.resolve(), choices: {},
    voiceTrouble: false,  // the voice was slow or failed: captions from now on
    previewAgreed: false, // this visit only. Never saved.
    jotted: [],           // what he put on his list in this visit
    preview: null,        // { poll, faces } while the preview is open
    m365: { signingIn: false, requested: [], mailbox: "", resource: "", result: "" },
  };
  const faceSaved = () => ["enrolled", "enrolled_unverified"].includes(state.choices.camera);

  // ------------------------------------------------------------ small helpers
  function make(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter(c => c !== null && c !== undefined && c !== false));
    return node;
  }
  function action(text, run, kind = "second") {
    const b = make("button", { type: "button", className: kind }, text);
    b.onclick = () => { if (!state.busy || b.dataset.always) run(); };
    return b;
  }
  const primary = (text, run) => action(text, run, "primary");
  const curly = s => String(s).replaceAll("'", "’");
  const choice = () => ({ voice: state.voice?.id || null, personality: F.style(state.style).id });

  // ------------------------------------------------------------ narration: voice when wired, captions always available
  const narrator = (() => {
    let ticket = 0, wake = null, speaking = false;
    const nap = (ms, mine) => new Promise(done => {
      if (mine !== ticket) return done();
      const timer = setTimeout(done, ms);
      wake = () => { clearTimeout(timer); done(); };
    });
    function caption(text) {
      captionNode.replaceChildren(...(text ? [make("b", {}, "Winston"), curly(text).replace(/\s*\((?:glances|looks)[^)]*\)\s*/g, " ").trim()] : []));
    }
    function showSkip(on) { skipButton.style.visibility = on ? "visible" : "hidden"; }
    async function line(text, mine) {
      caption(text);
      const voiced = R.caps.narration && !ui.muted && !state.voiceTrouble;
      if (voiced) {
        speaking = true;
        try {
          await state.voiceStop;
          if (mine !== ticket) return;
          await Promise.race([R.voice.say(text, choice()), new Promise(done => { wake = done; })]);
        } catch {
          if (!ui.muted && mine === ticket) {
            state.voiceTrouble = true;          // slow or unavailable: fall back to captions for the rest of Welcome
            ui.captions = true; drawControls();
            await nap(F.readingTime(text), mine);
          }
        } finally { speaking = false; }
      } else {
        await nap(F.readingTime(text), mine);
      }
    }
    /** Says parts in order. A new say() or skip() abandons the rest. */
    async function say(parts) {
      stop();
      const mine = ++ticket;
      showSkip(true);
      for (const part of parts) {
        if (mine !== ticket) return;
        if (part.glance) {
          caption("(glances aside)");
          if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
            arch.classList.add("glance");
            setTimeout(() => arch.classList.remove("glance"), 1100);
          }
          await nap(950, mine);
          continue;
        }
        await line(part.say, mine);
        await nap(160, mine);
      }
      if (mine !== ticket) return;
      await nap(900, mine);
      if (mine === ticket) { caption(""); showSkip(false); }
    }
    function stop() {
      ticket += 1;
      wake?.();
      wake = null;
      if (speaking) R.voice.stop();
      caption("");
      showSkip(false);
    }
    return { say: (...lines) => say(lines.flat().map(l => typeof l === "string" ? { say: l } : l)), stop };
  })();

  // ------------------------------------------------------------ drawing one step
  /**
   * Draws a step. Only words and answers change between steps: the light, the arch and the controls stay put.
   * `look` is "arch" (Winston), "feed" (the camera preview in the same frame) or "panel" (paper sheet on the right).
   */
  function draw({ eyebrow = "", title, small = false, body = [], status = "", answers = [], look = "arch", panel = null, focus = "title" }) {
    const step = F.STEP[state.stage];
    const part = { intro: "getting to know you", face: "your face", voiceid: "your voice" }[state.stage];
    const tail = part ? part + (eyebrow && !/recognising/.test(eyebrow) ? ", " + eyebrow : "") : eyebrow;
    eyebrowNode.textContent = step && !state.only ? `Step ${step} of ${F.STEPS}${tail ? ": " + tail : ""}` : eyebrow;
    titleNode.textContent = curly(title);
    point.classList.toggle("small", small);
    bodyNode.replaceChildren(...body.filter(Boolean));
    statusNode.textContent = curly(status);
    answersNode.replaceChildren(...answers.filter(Boolean));
    surface.classList.toggle("panel", look === "panel");
    arch.classList.toggle("hide", look === "panel");
    feed.hidden = look !== "feed";
    $("sheet").hidden = look !== "panel";
    $("m365Panel").hidden = panel !== "m365";
    $("summaryPanel").hidden = panel !== "summary";
    drawControls();
    if (focus === "title") titleNode.focus({ preventScroll: true });
    else if (focus === "primary") answersNode.querySelector(".primary")?.focus({ preventScroll: true });
  }
  const support = text => make("p", { className: "support" }, curly(text));
  const note = text => make("p", { className: "note" }, curly(text));
  function stopVoicePreview() {
    state.voicePreviewTicket += 1;
    state.voiceStop = R.voice.stop();
    return state.voiceStop;
  }
  function facts(rows) {
    return make("dl", { className: "facts" }, ...rows.map(([term, text]) => make("div", {}, make("dt", {}, term), make("dd", {}, curly(text)))));
  }
  function drawControls() {
    backButton.style.visibility = ["hello", "preparing"].includes(state.stage) ? "hidden" : "visible";
    backButton.disabled = state.busy;
    muteButton.textContent = ui.muted ? "Voice off" : "Voice on";
    muteButton.setAttribute("aria-pressed", String(ui.muted));
    captionsButton.textContent = ui.captions ? "Captions on" : "Captions off";
    captionsButton.setAttribute("aria-pressed", String(ui.captions));
    captionNode.classList.toggle("off", !ui.captions);
    const replay = $("voiceReplay");
    if (replay) replay.disabled = ui.muted || !R.caps.voicePreview ||
      !(R.caps.voices.some(voice => voice.id === state.voice?.id) || state.described.includes(state.voice?.id));
  }
  /** Saves where Welcome is. A failure is shown but never blocks the next step. */
  async function remember(stage, settings = {}) {
    try {
      await R.progress(stage, { choices: state.choices, about: state.about, ...settings });
    } catch (error) {
      console.error("welcome-progress", error);
      statusNode.textContent = "I couldn’t save that step just now. I’ll keep going and try again at the next one.";
    }
  }

  // ------------------------------------------------------------ the steps
  const steps = {
    hello() {
      draw({
        title: "Welcome to Winston",
        body: [support("I’m Winston. I keep your day in order, find your papers and write your emails, here at your desk."),
          note(`${["No", "One", "Two", "Three", "Four", "Five", "Six"][F.STEPS]} short steps, and then your day. Skip anything you like. If you stop halfway, I’ll keep your place.`)],
        answers: [primary("Continue", () => go("style"))],
        focus: "primary",
      });
    },

    style() {
      const options = make("fieldset", { className: "styles" }, make("legend", {}, "How Winston speaks"),
        ...F.STYLES.map(s => {
          const personality = Toolbox.PERSONALITIES.find(p => p.id === s.id);
          const input = make("input", { type: "radio", name: "style", value: s.id, checked: s.id === state.style });
          input.onchange = () => { state.style = s.id; };
          return make("label", {}, input, make("strong", {}, personality?.name || s.name), make("small", {}, s.about));       // the names from toolbox.js, one line each
        }));
      const sample = make("p", { className: "example", id: "example" });
      const selectedAvailable = () => R.caps.voices.some(voice => voice.id === state.voice?.id) || state.described.includes(state.voice?.id);
      const select = make("select", { id: "speakingVoice" });
      const savedUnavailable = state.voice && !selectedAvailable();
      if (savedUnavailable) {
        select.append(make("option", { value: state.voice.id, textContent: "Saved voice (currently unavailable)" }));
      }
      for (const voice of R.caps.voices) {
        select.append(make("option", { value: voice.id, textContent: voice.name }));
      }
      if (state.voice) select.value = state.voice.id;
      const replay = action("Replay voice", () => example(true));
      replay.id = "voiceReplay";
      replay.disabled = !R.caps.voicePreview || !selectedAvailable() || ui.muted;
      select.onchange = () => {
        state.voice = { id: select.value, library: "" };
        replay.disabled = !R.caps.voicePreview || !selectedAvailable() || ui.muted;
        example(true);
      };
      const picker = make("div", { className: "voice-picker" }, make("label", { htmlFor: "speakingVoice" }, "Speaking voice"), select, replay);
      picker.hidden = !R.caps.voices.length;
      // His own voice: he says what he'd like in plain words, I have a few made, and he picks one. Nothing is kept until he continues.
      const wish = make("input", { type: "text", maxLength: 300, placeholder: "Or describe a voice: older, dry, slow, a little gravel" });
      wish.setAttribute("aria-label", "Describe how you would like Winston to sound");
      const told = make("p", { className: "note describe-note" });
      const describe = make("form", { className: "jot describe" }, wish, make("button", { type: "submit", className: "primary" }, "Make it"));
      describe.hidden = !R.caps.voiceDescribe;
      describe.onsubmit = async event => {
        event.preventDefault();
        const words = wish.value.trim();
        if (!words || describe.dataset.busy) return wish.focus();
        describe.dataset.busy = "1";
        describe.querySelector("button").disabled = true;
        told.textContent = "Making a few voices from that. It takes about half a minute…";
        try {
          const made = await R.voice.describe(words);
          for (const old of [...select.options]) if (old.value.startsWith("own-")) old.remove();
          for (const one of made.samples || []) select.append(make("option", { value: one.id, textContent: one.name }));
          if (!(made.samples || []).length) throw new Error("No voices came back. Please try once more.");
          picker.hidden = false;
          state.described = (made.samples || []).map(one => one.id);
          select.value = made.samples[0].id;
          state.voice = { id: select.value, library: "" };
          told.textContent = curly(`Here they are, at the end of the list. Listen, and keep the one you like.${made.left === 0 ? " That was the last try for today." : ""}`);
          example(true);
        } catch (error) {
          told.textContent = curly(error.message || "I couldn’t make a voice just now.");
        }
        delete describe.dataset.busy;
        describe.querySelector("button").disabled = false;
      };
      // The voices live on the desk unit. When it doesn't answer with them, say so and let him ask again; never just leave the choice out.
      const unreached = make("div", { className: "voice-unreached", id: "voiceUnreached" });
      const sayUnreached = text => { unreached.firstChild.textContent = curly(text); };
      const again = action("Try again", async () => {
        again.disabled = true;
        sayUnreached("Asking my desk unit for its voices…");
        try { await R.voice.again(); } catch (error) { console.error("voice-refresh", error); }
        await R.refresh();
        if (state.stage !== "style") return;
        if (R.caps.voices.length) return steps.style();
        sayUnreached(F.VOICES_UNREACHED);
        again.disabled = false;
      });
      again.id = "voiceAgain";
      unreached.append(make("p", { className: "note" }, curly(F.VOICES_UNREACHED)), again);
      unreached.hidden = !R.connected || R.caps.voices.length > 0;
      const voiceControls = make("div", {}, picker, unreached, describe, told,
        !R.caps.voices.length && savedUnavailable ? note("Your saved voice is unavailable now; I’ll keep it. Captions are available.") : "");
      async function example(play) {
        const ticket = ++state.voicePreviewTicket;
        const line = "“" + curly(F.EXAMPLE) + "”";
        if (!R.caps.voicePreview || !selectedAvailable() || ui.muted) {
          sample.replaceChildren(line, make("span", {}, ui.muted ? "Written here, because Welcome is muted." : "Written here, because my voice isn’t connected yet."));
          return;
        }
        sample.replaceChildren(line, make("span", {}, play ? "Playing…" : "Choose a manner or a voice to hear it."));
        if (!play) return;
        narrator.stop();
        state.voiceStop = R.voice.stop();
        await state.voiceStop;
        if (ticket !== state.voicePreviewTicket) return;
        try {
          await R.voice.preview(choice(), F.EXAMPLE);
          if (ticket === state.voicePreviewTicket) sample.lastChild.textContent = "That’s how I’d sound.";
        } catch {
          if (ticket === state.voicePreviewTicket) sample.lastChild.textContent = "I couldn’t play that just now, so here it is in writing. I’ll remember your choice.";
        }
      }
      example(false);
      draw({
        eyebrow: "my manner",
        title: "How should I speak to you?",
        small: true,
        body: [options, voiceControls, sample],
        answers: [primary("Continue", usePreferences)],
      });
    },

    preparing() {
      draw({
        title: "One moment…",
        body: [make("p", { className: "support" }, make("span", { className: "working" }, "Saving your choices and getting my voice ready."))],
      });
    },

    intro() {
      const parts = F.greeting(state.style, state.name);
      const can = R.caps.cameraPreview;
      draw({
        title: F.text(parts),
        small: !can,                         // room for the line that says why
        // Without the camera the face step is said to be missing, and why: it is never just left out.
        body: [support(can ? F.RECOGNISE : "I’m here to keep your day in order. Two more things, and we can start."),
          !can && cameraNote(() => steps.intro())],
        status: state.voiceTrouble ? "I’ll show my words on screen for now." : "",
        answers: can
          ? [primary("Open camera preview", () => go("face", "open")), action("Skip for now", () => skipCamera("skipped"))]
          : [primary("Continue", () => skipCamera("unavailable"))],
      });
      narrator.say(parts, ...(can ? [F.RECOGNISE] : []));
    },

    face(sub = "closed") {
      state.sub = sub;
      const learn = [
        ["What I save", "A set of numbers, not a photo."],
        ["Where", "Only on Winston, on your desk. Nothing goes online or to an AI service."],
        ["Deleting it", "In Settings, under Recognising your face."],
        ["What it can do", "Help me greet you. I never send an email or open anything sensitive just because I recognise your face."],
      ];
      const faceWords = {
        eyebrow: "recognising you",
        title: "If you’d like, I can learn your face here on Winston.",
        small: true,
      };
      const thenLine = "Then, when you come back to your desk, a tap on my head lets me check it’s you before I speak.";
      const skip = action("Skip for now", () => skipCamera(faceSaved() ? "enrolled_unverified" : "skipped"));
      switch (sub) {
        case "open":
          if (faceSaved()) return steps.face("saved");
          if (R.caps.previewTransport === "private_link" && !state.previewAgreed) return steps.face("explain");
          return openPreview();
        case "explain":
          draw({
            eyebrow: "the camera",
            title: "Before I open the preview",
            small: true,
            body: [support("The picture goes straight from the camera on Winston to this screen, over a private link. It isn’t recorded or saved, and nothing goes online."),
              note("The preview closes when you skip, leave this page, or Winston needs the camera. Opening it doesn’t save your face: that’s a separate choice.")],
            answers: [primary("Open the preview", () => { state.previewAgreed = true; openPreview(); }), action("Not now", () => skipCamera("skipped"))],
          });
          return;
        case "position":
          draw({
            ...faceWords, look: "feed",
            body: [support(thenLine), facts(learn)],
            status: F.previewHint(state.preview?.faces).hint,
            answers: [primary("Learn my face", () => capture()), skip],
          });
          return;
        case "saved":
          draw({
            eyebrow: "recognising you",
            title: "Your face is saved on Winston.",
            small: true,
            body: [support("I won’t learn it again. You can delete it any time in Settings, under Recognising your face.")],
            answers: [primary("Continue", afterFace), action("Check again", () => verify())],
          });
          return;
        default:                  // "closed": arrived by Back, or reopened halfway. The camera stays off.
          draw({
            ...faceWords,
            body: [support(thenLine), facts(learn),
              !R.caps.cameraPreview && cameraNote(() => steps.face("closed"))],
            answers: R.caps.cameraPreview
              ? [primary("Open camera preview", () => steps.face("open")), skip]
              : [primary("Continue", () => skipCamera("unavailable"))],
          });
      }
    },

    voiceid() {
      if (state.choices.voiceId === "enrolled") {
        draw({ eyebrow: "recognising your voice", title: "Your voice is saved on Winston.", small: true,
          body: [support("I won’t learn it again. You can delete it in Settings.")],
          answers: [primary("Continue", () => afterVoice())] });
        return;
      }
      if (!R.caps.speakerVerification) {
        state.choices.voiceId = "not_available";          // nothing to set up yet, so there is nothing to show him
        return afterVoice();
      }
      draw({
        eyebrow: "recognising your voice",
        title: "I can also learn to recognise your voice.",
        small: true,
        body: [support("You read eight short lines aloud, and one more so I can check. They use the names, numbers and words you'll say to me most. It takes about two minutes, and it's best when the room is quiet."),
          note("I keep no recording, only a set of numbers that describes your voice, and the words I tend to mishear. When we talk, those words help Claude work out what you meant. Your voice alone is never enough for banking or passwords.")],
        answers: [primary("Learn my voice", learnVoice), action("Skip for now", () => { state.choices.voiceId = "skipped"; afterVoice(); })],
      });
    },

    microsoft365() {
      const keys = selectedCapabilities();
      draw({
        eyebrow: "email and calendar",
        title: "Shall I look after your email and calendar?",
        small: true,
        body: [make("p", { className: "support", id: "m365Intro" }, curly(F.m365Intro(keys))),
          !R.connected && note("Microsoft 365 can be connected when Welcome is opened from the Winston app. You can also do it later in Settings.")],
        // Until he has signed in, the one strong button on the page is Connect.
        status: state.m365.signingIn ? "Waiting for Microsoft sign-in. I’ll stay quiet until it’s done." : state.m365.result,
        answers: [microsoftNext()],
        look: "panel", panel: "m365",
      });
      if (!state.m365.signingIn && !state.m365.result) narrator.say(F.m365Intro(keys));
    },

    /** Draft or send: the two words that decide what happens to an email. Only when he connected his email. */
    email() {
      if (state.choices.microsoft365 !== "connected") return go("day");
      const way = (said, what) => make("p", { className: "example" }, said, make("span", {}, what));
      draw({
        eyebrow: "your emails",
        title: "Draft, or send?",
        small: true,
        body: [support("With emails, I go by the word you use."),
          way("“Draft an email to Antonio saying the plumber comes on Friday.”", "I write it and leave it unsent. Say “send it” later if you want it to go."),
          way("“Send an email to Antonio saying the plumber comes on Friday.”", "I write it and send it. Say “stop” straight away if you change your mind."),
          note("You can type either in the Ask Winston box at the bottom of Today, or WhatsApp it to me.")],
        answers: [primary("Got it", () => go("day"))],
      });
      narrator.say("With emails, I go by the word you use. Draft means I write it and leave it unsent. Send means it goes, straight away.");
    },

    /** The first things on his list, so Today is his from the start. */
    day() {
      const list = make("ul", { className: "jotted" });
      const box = make("input", { type: "text", maxLength: 200, placeholder: "Phone the plumber on Friday" });
      box.setAttribute("aria-label", "Something you need to do");
      const show = () => {
        list.replaceChildren(...state.jotted.map(text => make("li", {}, curly(text))));
        answersNode.replaceChildren(state.jotted.length ? primary("Continue", () => go("about")) : action("Skip for now", () => go("about")));
      };
      const form = make("form", { className: "jot" }, box, make("button", { type: "submit", className: "primary" }, "Add"));
      form.onsubmit = async event => {
        event.preventDefault();
        const text = box.value.trim();
        if (!text) return box.focus();
        try {
          const task = R.connected ? (await R.addTask(text)).task : { text };
          const added = task.text + (task.due_at ? ", " + new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(task.due_at)) : "");
          state.jotted.push(added);
          box.value = "";
          statusNode.textContent = R.connected ? (state.jotted.length === 1 ? "It’s on your list." : `That’s ${["", "one", "two", "three", "four", "five"][state.jotted.length] || state.jotted.length} on your list.`) : "This is a preview, so it isn’t saved.";
          show();
        } catch (error) { statusNode.textContent = error.message; }
        box.focus();
      };
      draw({
        eyebrow: "your day",
        title: "What’s on your mind today?",
        small: true,
        body: [support("Give me two or three things, and I’ll keep track of them so you don’t have to."), form, list],
      });
      show();
      box.focus({ preventScroll: true });
      if (!state.jotted.length) narrator.say("What’s on your mind today? Give me two or three things.");
    },

    /** What Winston already knows about working for him, and a box for anything he wants to add in his own words. */
    about() {
      const known = make("ul", { className: "jotted known" }, ...F.KNOWN.map(text => make("li", {}, curly(text))));
      const box = make("textarea", { className: "about", maxLength: F.ABOUT_MOST, rows: 3,
        placeholder: "For example: I start at seven. Tell me about arrears first." });
      box.setAttribute("aria-label", "Anything you want Winston to know about you, or how you want him to behave");
      box.value = state.about;
      const leave = () => { state.about = F.cleanAbout(box.value); go("signature"); };
      box.oninput = () => { state.about = F.cleanAbout(box.value); answersNode.replaceChildren(state.about ? primary("Continue", leave) : action("Skip for now", leave)); };
      draw({
        eyebrow: "about you",
        title: "Anything I should know?",
        small: true,
        body: [support("This is how I work to begin with:"), known,
          note("Add anything about yourself, or how you’d like me to be. Your words come first. You can change them in Settings."), box],
        answers: [state.about ? primary("Continue", leave) : action("Skip for now", leave)],
      });
      narrator.say("Here is how I work to begin with. If there’s anything you’d like me to know, or do differently, type it in the box.");
    },

    /** He signs on the pen pad, up to three tries, and keeps the one he likes. It stays on this PC, locked by Windows. */
    signature() {
      const pad = make("canvas", { className: "signpad", width: 900, height: 225 });
      pad.setAttribute("aria-label", "Sign here with the pen");
      const ink = pad.getContext("2d");
      ink.lineCap = ink.lineJoin = "round";
      ink.strokeStyle = "#12203a";
      let down = false, last = null, marks = 0;
      const tries = [], shelf = make("div", { className: "signtries" });
      const told = make("p", { className: "note" });
      const at = event => { const box = pad.getBoundingClientRect(); return [(event.clientX - box.left) * pad.width / box.width, (event.clientY - box.top) * pad.height / box.height]; };
      const wipe = () => { ink.clearRect(0, 0, pad.width, pad.height); marks = 0; };
      pad.onpointerdown = event => { down = true; last = at(event); pad.setPointerCapture(event.pointerId); event.preventDefault(); };
      pad.onpointermove = event => {
        if (!down) return;
        for (const one of (event.getCoalescedEvents ? event.getCoalescedEvents() : [event])) {
          const here = at(one);
          ink.lineWidth = one.pointerType === "pen" ? 1.6 + (one.pressure || 0.3) * 5 : 3;      // the harder he presses, the thicker the line
          ink.beginPath(); ink.moveTo(...last); ink.lineTo(...here); ink.stroke();
          last = here; marks += 1;
        }
      };
      pad.onpointerup = pad.onpointercancel = () => { down = false; buttons(); };
      const pick = n => { state.signaturePick = n; [...shelf.children].forEach((child, i) => child.classList.toggle("on", i === n)); buttons(); };
      const keepTry = () => {
        if (marks < 12 || tries.length >= F.SIGNATURE_TRIES) return;
        tries.push(pad.toDataURL("image/png"));
        const thumb = make("button", { type: "button", className: "signtry" }, make("img", { src: tries.at(-1), alt: `Try ${tries.length}` }));
        const n = tries.length - 1;
        thumb.onclick = () => pick(n);
        shelf.append(thumb);
        wipe();
        pick(n);
        told.textContent = tries.length >= F.SIGNATURE_TRIES ? "That’s three. Choose the one you like best." : "Kept. Sign again if you’d like another to choose from.";
      };
      const save = async () => {
        const chosen = tries[state.signaturePick] || (marks >= 12 ? pad.toDataURL("image/png") : null);
        if (!chosen) return;
        told.textContent = "Saving…";
        try {
          const kept = await R.saveSignature(chosen);
          if (kept.error) throw new Error(kept.error);
          state.choices.signature = "saved";
          tries.length = 0;                                   // the tries he didn't take are gone with the page
          go("feedback");
        } catch (error) { told.textContent = curly(error.message || "I couldn’t save it just now. Please try once more."); }
      };
      const skip = () => { state.choices.signature = state.choices.signature === "saved" ? "saved" : "skipped"; go("feedback"); };
      function buttons() {
        const some = marks >= 12, picked = tries[state.signaturePick] !== undefined;
        answersNode.replaceChildren(...[
          some && tries.length < F.SIGNATURE_TRIES && action("Keep and try again", keepTry),
          some && action("Clear", () => { wipe(); buttons(); }),
          (picked || some) && primary(picked ? "Use the chosen one" : "Use this one", save),
          action(state.choices.signature === "saved" ? "Leave it as it is" : "Skip", skip),
        ].filter(Boolean));
      }
      state.signaturePick = -1;
      draw({
        eyebrow: "your signature",
        title: "Sign here, once",
        small: true,
        body: [support("Sign in the box with the pen. It stays on this PC, locked to you, and needs your fingerprint each time it’s used."),
          pad, shelf, told],
        answers: [],
      });
      buttons();
      narrator.say("Sign in the box with the pen. You can try up to three times and keep the one you like.");
    },

    feedback() {
      const line = "If something goes wrong, or you have an idea, say “Just let Nate know” and then your message. I pass your words on to Nate, and nothing else.";
      draw({
        eyebrow: "if something’s wrong",
        title: "If something goes wrong",
        body: [support(line)],
        answers: [primary("Got it", () => go("finish"))],
      });
      narrator.say(line);
    },

    finish() {
      drawSummary();
      const name = state.name;
      draw({
        eyebrow: "All set",
        title: name ? `You’re all set, ${name}.` : "You’re all set.",
        small: true,
        body: [support("You can change any of this in Settings.")],
        answers: [primary("Start my day", finish)],
        look: "panel", panel: "summary",
      });
      narrator.say("You're all set. Choose Start my day whenever you're ready.");
    },
  };

  /** Under the sign-in panel: a quiet way past it, or Continue once he's in. */
  function microsoftNext() {
    if (state.choices.microsoft365 === "connected") return primary("Continue", () => go("email"));
    return action("Skip for now", () => { state.choices.microsoft365 = "skipped"; go("email"); });
  }

  /** Moves to a step. Leaving a step stops its narration and anything it had open. */
  function go(stage, sub) {
    narrator.stop();
    if (state.stage === "style") stopVoicePreview();
    if (state.stage === "face" || stage !== "face") stopPreview();
    state.stage = stage;
    if (F.STAGES.includes(stage)) remember(stage);
    steps[stage](sub);
  }

  async function usePreferences() {
    const s = F.style(state.style);
    const personality = Toolbox.PERSONALITIES.find(p => p.id === s.id) || Toolbox.PERSONALITIES[0];
    state.stage = "preparing";
    steps.preparing();
    await stopVoicePreview();
    if (state.stage !== "preparing") return;
    if (String(state.voice?.id || "").startsWith("own-")) {          // a sample he described: keep it as his voice now, and forget the others
      try {
        const kept = await R.voice.keep(state.voice.id);
        state.voice = { id: kept.voice.id, library: "" };
        state.described = [];
        await R.refresh();
      } catch (error) {
        state.voice = null;
        state.described = [];
        statusNode.textContent = curly("I couldn’t keep that voice just now. You can choose one in Settings later.");
      }
      if (state.stage !== "preparing") return;
    }
    const settings = { personality: { id: personality.id, prompt: personality.prompt },
      ...(state.voice ? { voice: state.voice } : {}) };
    const saving = remember("intro", settings);
    let voiceReady = false;
    const ready = R.voice.prepare(choice()).then(ok => { voiceReady = ok; });
    // Moves on as soon as both are done; never waits more than a few seconds.
    await Promise.race([Promise.all([saving, ready]), new Promise(done => setTimeout(done, 4500))]);
    if (R.caps.narration && !voiceReady) state.voiceTrouble = true;       // slow or unavailable: captions
    if (state.stage !== "preparing") return;          // he went somewhere else meanwhile
    state.stage = "intro";
    steps.intro();
  }

  /** Where the face step leads: on to his voice, or back to Settings when he came only for this. */
  const afterFace = () => { if (state.only) location.href = "/#camera"; else go("voiceid"); };
  function skipCamera(why) {
    stopPreview();
    state.choices.camera = why;
    afterFace();
  }
  /** Why the camera can't be used right now, with "Try again". `redraw` draws the step again once the desk unit has answered. */
  function cameraNote(redraw) {
    const words = make("p", { className: "note", id: "cameraTrouble" }, curly(F.cameraTrouble(R.caps.camera, R.connected)));
    if (!R.connected) return words;
    const again = action("Try again", async () => {
      again.disabled = true;
      words.textContent = "Asking my desk unit about its camera…";
      try { await R.camera.again(); } catch (error) { console.error("camera-refresh", error); }
      await R.refresh();
      redraw();
    });
    again.id = "cameraAgain";
    return make("div", { className: "voice-unreached" }, words, again);
  }

  // ------------------------------------------------------------ camera preview, capture and the fresh check
  async function openPreview() {
    stopPreview();
    state.preview = { poll: null, faces: undefined, live: false };
    const mine = state.preview;
    feedImage.hidden = true;
    feedNote.textContent = "Opening the preview…";
    cameraOn.hidden = faceSeen.hidden = true;
    steps.face("position");
    try {
      const started = await R.camera.previewStart();
      if (state.preview !== mine || state.stage !== "face") { R.camera.previewStop(); return; }
      mine.live = true;
      cameraOn.hidden = false;
      if (started.url) {
        feedImage.src = started.url;
        feedImage.hidden = false;
        feedNote.textContent = "";
      } else if (started.frames) {
        feedNote.textContent = "Waiting for the picture…";
        pumpFrames(mine);                       // the picture comes frame by frame from Winston, and the mesh follows each one
      } else {
        feedNote.textContent = "The preview is on Winston’s own screen.";
      }
      if (!started.frames) {
        mine.poll = setInterval(() => watchPreview(mine), 500);
        watchPreview(mine);
      }
      narrator.say(F.FACE_LINE);
    } catch (error) {
      console.error("camera-preview-start", error);
      if (state.preview !== mine) return;
      stopPreview("I couldn’t open the preview.");
      trouble("preview", "I couldn’t open Winston’s camera just now. Check that it’s plugged in, then try again.");
    }
  }
  /** Shows each frame Winston sends until the preview closes. A few missed frames are nothing; a long silence closes it. */
  async function pumpFrames(mine) {
    let missed = 0;
    while (state.preview === mine) {
      let now = null;
      try { now = await R.camera.frame(); } catch { missed += 1; }
      if (state.preview !== mine) return;
      if (now) {
        missed = 0;
        if (now.jpeg) {
          feedImage.src = "data:image/jpeg;base64," + now.jpeg;
          feedImage.hidden = false;
          feedNote.textContent = "";
        }
        showPreview(mine, now);
        if (state.preview !== mine) return;
      } else if (missed > 12) {
        showPreview(mine, { active: false });
        return;
      }
      await new Promise(done => setTimeout(done, now ? 120 : 400));
    }
  }
  async function watchPreview(mine) {
    let now;
    try { now = await R.camera.previewState(); } catch { return; }
    if (state.preview !== mine) return;
    showPreview(mine, now);
  }
  /** What the preview reports, shown on the page: whether it is still open, how many faces, and where the mesh goes. */
  function showPreview(mine, now) {
    if ((now.exclusive || now.active === false) && !state.posing) {         // while a pose is being taken, the camera is ours
      stopPreview(now.exclusive ? "Winston needed the camera for something else, so I’ve closed the preview." : "The preview has stopped.");
      if (state.sub === "position") {
        statusNode.textContent = "The preview closed. You can open it again, or skip this for now.";
        answersNode.replaceChildren(primary("Open the preview again", () => openPreview()), action("Skip for now", () => skipCamera("skipped")));
      }
      return;
    }
    const faces = Number.isInteger(now.faces) ? now.faces : undefined;
    if (faces === 1) { if (!state.posing) FaceMesh.show(now.box, "found"); else FaceMesh.show(now.box, "learning", state.posing); }
    else if (faces !== undefined && !state.posing) FaceMesh.hide();
    if (faces === mine.faces) return;
    mine.faces = faces;
    const { badge, hint } = F.previewHint(faces);
    faceSeen.hidden = !badge;
    if (state.sub === "position") statusNode.textContent = curly(hint);
  }
  /** Closes the preview, if it is open. Safe to call any number of times. */
  function stopPreview(message = "", keepMesh = false) {
    const open = state.preview;
    state.preview = null;
    if (!keepMesh) FaceMesh.hide();
    if (open) {
      clearInterval(open.poll);
      if (open.live) R.camera.previewStop();
    }
    feedImage.removeAttribute("src");
    feedImage.hidden = true;
    cameraOn.hidden = faceSeen.hidden = true;
    feedNote.textContent = message;
  }

  /** Saves the face profile once, then checks it once. Retry repeats only the step that failed. */
  async function capture() {
    if (state.busy || faceSaved()) return faceSaved() ? verify() : undefined;
    narrator.stop();
    state.busy = true;
    try { await poses(); } finally { state.busy = false; state.posing = null; }
  }
  /** The front shot, the Hollywood line, three poses, then the fresh check. */
  async function poses() {
    const pause = ms => new Promise(done => setTimeout(done, ms));
    const take = async pose => {
      try { return await R.camera.enroll(pose); } catch (error) { return { status: "camera_unavailable", reason: String(error.message || error) }; }
    };
    const failed = result => {
      const outcome = F.faceOutcome("enroll", result);
      if (outcome.ok) return false;
      FaceMesh.hide();
      trouble("enroll", outcome.instruction);
      return true;
    };
    // the front shot, while he is still looking at Winston
    state.sub = "capturing";
    state.posing = ["Front", "1 of 4"];
    FaceMesh.phase("learning", state.posing);
    draw({ eyebrow: "recognising you", title: "Hold still for a moment", small: true, look: "feed",
      body: [make("p", { className: "support" }, make("span", { className: "working" }, "Learning your face. This takes a few seconds."))] });
    let result = await take("front");
    if (state.stage !== "face") return;
    if (failed(result)) return;
    // then the rest of it, pose by pose, with the preview live so he can see himself turn
    narrator.say(F.HOLLYWOOD);
    await pause(F.readingTime(F.HOLLYWOOD) * 0.7);
    for (const [index, pose] of F.POSES.entries()) {
      if (state.stage !== "face") return;
      state.posing = [pose.label, `${index + 2} of 4`];
      FaceMesh.phase("learning", state.posing);
      draw({ eyebrow: "recognising you", title: pose.title, small: true, look: "feed",
        body: [make("p", { className: "support" }, make("span", { className: "working" }, "Hold it there for a moment."))] });
      narrator.say(pose.say);
      await pause(1600);
      result = await take(pose.id);
      if (state.stage !== "face") return;
      if (failed(result)) return;
    }
    state.posing = null;
    state.busy = false;
    state.choices.camera = "enrolled_unverified";
    remember("face");
    narrator.say(F.STRAIGHT);
    await pause(F.readingTime(F.STRAIGHT) * 0.8);
    if (state.stage !== "face") return;
    await verify();
  }
  async function verify() {
    if (state.busy) return;
    narrator.stop();
    FaceMesh.freeze();
    stopPreview("", true);                           // the check needs the camera to itself; the mesh stays on the last frame
    FaceMesh.phase("checking");
    state.busy = true;
    state.sub = "verifying";
    draw({ eyebrow: "recognising you", title: "Now one fresh check", small: true, look: "feed",
      body: [make("p", { className: "support" }, make("span", { className: "working" }, "Look towards Winston for a moment."))] });
    feedNote.textContent = "Checking…";
    cameraOn.hidden = false;
    let result;
    try { result = await R.camera.verify(); } catch (error) { result = { status: "camera_unavailable", reason: String(error.message || error) }; }
    state.busy = false;
    cameraOn.hidden = true;
    feedNote.textContent = "";
    if (state.stage !== "face") return;
    const outcome = F.faceOutcome("verify", result);
    if (!outcome.ok) { FaceMesh.hide(); return trouble("verify", outcome.instruction); }
    FaceMesh.phase("known");
    setTimeout(() => FaceMesh.hide(), 1800);
    state.choices.camera = "enrolled";
    remember("face");
    state.sub = "done";
    draw({
      eyebrow: "recognising you",
      title: "I recognise you.",
      body: [support("Your face is saved on Winston. You can delete it any time in Settings, under Recognising your face.")],
      answers: [primary("Continue", afterFace)],
    });
    narrator.say("I recognise you.");
  }
  /** One instruction, Retry and Skip. */
  function trouble(phase, instruction) {
    state.sub = "trouble";
    const retry = phase === "verify" || faceSaved() ? () => verify() : phase === "enroll" ? () => capture() : () => openPreview();
    draw({
      eyebrow: "recognising you",
      title: "Let’s try that again",
      small: true,
      look: "feed",
      body: [support(instruction)],
      answers: [primary("Retry", retry), action("Skip for now", () => skipCamera(faceSaved() ? "enrolled_unverified" : "skipped"))],
    });
    narrator.say(instruction);
  }

  /** On with Welcome, or back to Settings when he only came to do this. */
  const afterVoice = () => { if (state.only) location.href = "/#voice"; else go("microsoft365"); };

  /** He reads the lines aloud, then one more to see that it worked. Winston listens to each line until he pauses. */
  async function learnVoice() {
    if (state.busy || state.choices.voiceId === "enrolled") return;
    narrator.stop();
    state.busy = true;
    const here = () => state.stage === "voiceid", lines = F.VOICE_LINES, run = learnVoice.run = {};
    const skip = () => { learnVoice.run = null; state.busy = false; state.choices.voiceId = "skipped"; afterVoice(); };
    const show = (line, at, trouble) => draw({ eyebrow: at ? `line ${at} of ${lines.length}` : "one last line, to check", title: line, small: true,
      body: [support(trouble || "Say it aloud, in your normal voice."),
        make("p", { className: "support" }, make("span", { className: "working" }, "I'm listening."))],
      answers: [action("Skip for now", skip)] });
    const stop = (title, words) => {
      state.busy = false;
      draw({ eyebrow: "recognising your voice", title, small: true, body: [support(words)], answers: [primary("Try again", learnVoice), action("Skip for now", skip)] });
    };
    const heard = async (line, at) => {                   // the same line again until it's right, four times at most
      let trouble = "";
      for (let go = 0; go < 4; go += 1) {
        show(line, at, trouble);
        const result = at ? await R.speaker.listen(line) : await R.speaker.check();
        if (!here() || learnVoice.run !== run) return null;
        if (at ? result.status === "heard" : result.match) return true;
        trouble = at ? F.voiceTrouble(result.status) : F.voiceTrouble(result.why || "again");
      }
      return false;
    };
    try {
      await R.speaker.begin();
      for (const [at, line] of lines.entries()) {
        const good = await heard(line, at + 1);
        if (good === null) return;
        if (!good) return stop("Shall we leave it for now?", "I'm not hearing you well here. We can try again later, when it's quiet.");
      }
      const result = await R.speaker.finish();
      if (!here() || learnVoice.run !== run) return;
      if (result.status !== "learned") return stop("Let's try that again", F.voiceTrouble(result.status));
      const sure = await heard(F.VOICE_CHECK, 0);
      if (sure === null) return;
      state.busy = false;
      state.choices.voiceId = "enrolled";
      if (!state.only) remember("voiceid");
      draw({ eyebrow: "recognising your voice", title: sure ? "That's you. I'll know your voice." : "I've learned your voice.", small: true,
        body: [support(sure ? "It's saved only on Winston, and you can delete it in Settings." : "I wasn't sure of you just then. If that keeps happening, learn it again in Settings when it's quiet.")],
        answers: [primary("Continue", () => afterVoice())] });
      if (sure) narrator.say("That's you. I'll know your voice.");
    } catch (error) {
      if (here() && learnVoice.run === run) stop("Let's try that again", String(error.message || "I couldn't learn your voice just then."));
    }
  }

  // ------------------------------------------------------------ Microsoft 365: the existing component, followed from outside
  function selectedCapabilities() {
    const boxes = m365Root ? [...m365Root.querySelectorAll("[data-m365-details] input[type=checkbox]")] : [];
    return boxes.length ? boxes.filter(b => b.checked).map(b => b.value) : ["outlook_index", "calendar_read"];
  }
  if (m365Root) {
    m365Root.addEventListener("change", () => {
      const intro = $("m365Intro");
      if (intro && !state.m365.signingIn) intro.textContent = curly(F.m365Intro(selectedCapabilities()));
    });
    // Capture phase: noted before m365.js starts the sign-in. Welcome never starts one itself.
    m365Root.querySelector("[data-m365-connect]")?.addEventListener("click", () => {
      state.m365.requested = selectedCapabilities();
      state.m365.mailbox = m365Root.querySelector("[data-m365-account]")?.value || "";
      state.m365.resource = m365Root.querySelector("[data-m365-resource]")?.value || "";
      state.m365.signingIn = true;
      state.m365.result = "";
      narrator.stop();
      if (state.stage === "microsoft365") statusNode.textContent = "Waiting for Microsoft sign-in. I’ll stay quiet until it’s done.";
    }, true);
    m365Root.querySelector("[data-m365-skip]")?.addEventListener("click", () => {
      if (state.stage !== "microsoft365") return;
      state.choices.microsoft365 = state.choices.microsoft365 === "connected" ? "connected" : "skipped";
      go("day");
    });
    m365Root.addEventListener("m365:status", event => {
      const status = event.detail || {};
      state.m365.last = status;
      if (status.working) { state.m365.signingIn = true; return; }
      if (state.m365.signingIn) { state.m365.signingIn = false; signInFinished(status); }
    });
  }
  async function signInFinished(status) {
    const accounts = status.accounts || [];
    const account = accounts.find(a => a.mailbox === state.m365.mailbox) || accounts.find(a => a.mailbox === status.mailbox) || accounts[0];
    const checks = {};
    if (account?.state === "signed_in") {
      const keys = state.m365.requested.length ? state.m365.requested : Object.keys(account.capabilities || {}).filter(k => account.capabilities[k].requested);
      for (const key of keys) {                      // read-only checks, one at a time, with the saved sign-in
        if (account.capabilities?.[key]?.state === "verified") { checks[key] = "verified"; continue; }
        try {
          await R.m365.verify(account.mailbox, key, state.m365.resource);
          checks[key] = "verified";
        } catch (error) {
          checks[key] = String(error.message || error);
        }
      }
      state.choices.microsoft365 = "connected";
    } else {
      state.choices.microsoft365 = state.choices.microsoft365 === "connected" ? "connected" : "not_connected";
    }
    const line = F.m365Result(account, checks);
    state.m365.result = line;
    remember("microsoft365");
    if (state.stage === "microsoft365") {
      statusNode.textContent = curly(line);
      answersNode.replaceChildren(microsoftNext());
      narrator.say(line);
    }
  }

  // ------------------------------------------------------------ the summary, and Finish
  const DESK_DEFAULTS = { idleMinutes: 15, briefingMorning: "07:00", briefingEvening: "17:30", display: "ask" };
  function settingsToSave() {
    const s = F.style(state.style);
    const personality = Toolbox.PERSONALITIES.find(p => p.id === s.id) || Toolbox.PERSONALITIES[0];
    const before = state.saved.privacy || {};
    return {
      version: 1,
      ...(state.name ? { name: state.name } : {}),
      ...(state.voice ? { voice: state.voice } : {}),
      about: state.about,
      personality: { id: personality.id, prompt: personality.prompt },
      privacy: {
        ...before,
        cameraChecks: faceSaved() ? true : before.cameraChecks === true || R.status?.camera?.requested === true,
        voiceprintRequested: before.voiceprintRequested === true,
        photoCanMatch: true,
      },
      wake: { ...DESK_DEFAULTS, ...(state.saved.wake || {}) },
      choices: state.choices,
    };
  }
  function drawSummary() {
    const settings = settingsToSave();
    const camera = {
      enrolled: "Your face is saved on Winston and checked.",
      enrolled_unverified: "Your face is saved on Winston; the check can be repeated in Settings.",
      skipped: "Not now. You can set it up in Settings.",
      unavailable: "Later. My camera isn’t connected to this PC yet.",
    }[state.choices.camera] || "Not set up.";
    const voiceId = { enrolled: "Saved on Winston.", skipped: "Not now.", not_available: "Not available on this Winston yet." }[state.choices.voiceId] || "Not set up.";
    const signedIn = (state.m365.last?.accounts || R.status?.microsoft365?.accounts || []).filter(a => a.state === "signed_in").map(a => a.mailbox);
    const microsoft = signedIn.length ? "Connected: " + signedIn.join(", ") : { skipped: "Skipped. Connect any time in Settings." }[state.choices.microsoft365] || "Not connected. Connect any time in Settings.";
    const rows = [
      ["How I speak", (Toolbox.PERSONALITIES.find(p => p.id === settings.personality.id)?.name || "") +
        (R.caps.voices.find(v => v.id === state.voice?.id)?.name ? ", " + R.caps.voices.find(v => v.id === state.voice.id).name : "") +
        (R.caps.narration && !state.voiceTrouble ? "" : ", with captions")],
      ["Recognising you", camera],
      state.choices.signature === "saved" && ["Your signature", "Saved on this PC, locked to you."],
      state.about && ["In your words", state.about.length > 90 ? state.about.slice(0, 88).trimEnd() + "…" : state.about],
      state.choices.voiceId === "enrolled" && ["Your voice", voiceId],
      ["Email and calendar", microsoft],
      state.choices.microsoft365 === "connected" && ["Draft or send", "“Draft” writes an email and leaves it unsent. “Send” writes it and sends it."],
      state.jotted.length > 0 && ["Your list", `${state.jotted.length} ${state.jotted.length === 1 ? "thing" : "things"} to start with`],
    ].filter(Boolean);
    $("summary").replaceChildren(...rows.map(([term, text]) => make("div", {}, make("dt", {}, term), make("dd", {}, curly(text)))));
  }
  async function finish() {
    if (state.busy) return;
    narrator.stop();
    state.busy = true;
    drawControls();
    statusNode.textContent = "Saving…";
    try {
      await R.finish(settingsToSave());
    } catch (error) {
      console.error("welcome-finish", error);
      state.busy = false;
      drawControls();
      statusNode.textContent = "I couldn’t save your choices just now. Please try once more.";
      return;
    }
    // Today: the worker serves it at /Desk/. Opened any other way, it's the desk page beside this folder.
    location.href = R.connected && !fixtureActive() ? "/Desk/index.html" : "../index.html";
  }

  // ------------------------------------------------------------ controls, keys, leaving
  backButton.onclick = () => {
    if (state.busy) return;
    const from = state.stage;
    let to = F.previous(from);                       // back over the steps he was never shown
    if (to === "voiceid" && !R.caps.speakerVerification) to = "face";
    if (to === "face" && state.choices.camera === "unavailable") to = "intro";
    go(to, to === "face" ? (faceSaved() ? "saved" : "closed") : undefined);
  };
  muteButton.onclick = () => {
    ui.muted = !ui.muted;
    keepUi();
    if (ui.muted) stopVoicePreview();
    drawControls();
  };
  captionsButton.onclick = () => { ui.captions = !ui.captions; keepUi(); drawControls(); };
  skipButton.onclick = () => narrator.stop();
  addEventListener("keydown", event => {
    if (event.key === "Escape") { narrator.stop(); return; }
    if (event.key === "Enter" && (event.target === document.body || event.target === titleNode)) {
      const main = answersNode.querySelector(".primary");
      if (main && !main.disabled) { event.preventDefault(); main.click(); }
    }
  });
  addEventListener("pagehide", () => { stopPreview(); narrator.stop(); stopVoicePreview(); });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden" && state.preview) {
      stopPreview("The preview closed while this page was hidden.");
      if (state.sub === "position") answersNode.replaceChildren(primary("Open the preview again", () => openPreview()), action("Skip for now", () => skipCamera("skipped")));
    }
  });

  // ------------------------------------------------------------ start, or carry on where Craige left off
  (async () => {
    if (location.search === "?restart") {
      try { localStorage.removeItem("winston.welcome"); } catch { /* nothing saved */ }
      history.replaceState(null, "", location.pathname);
    }
    if (fixtureActive()) {
      $("fixtureNote").hidden = false;
      $("fixtureNote").textContent = "Preview fixture: " + WelcomeFixture.label;
    }
    skipButton.style.visibility = "hidden";
    skipButton.hidden = !ui.captions && ui.muted;
    drawControls();
    const [saved] = await Promise.all([R.load(), R.refresh()]);
    state.saved = saved.settings || {};
    state.name = String(state.saved.name || "").trim();
    state.about = F.cleanAbout(state.saved.about);
    const personality = state.saved.personality;
    state.style = F.style(typeof personality === "string" ? personality : personality?.id).id;
    state.voice = F.voiceChoice(state.saved.voice, R.caps.voices);
    state.choices = { ...(state.saved.choices || {}) };
    if (location.search === "?face") {       // from Settings: only the face step. When the camera can't be used it says why, with Try again.
      state.only = true;
      backButton.hidden = true;
      state.stage = "face";
      return steps.face(faceSaved() ? "saved" : "closed");
    }
    if (location.search === "?voice" && R.caps.speakerVerification) {      // from Settings: only this, and Welcome stays as it was
      state.only = true;
      state.choices.voiceId = "";
      backButton.hidden = true;
      state.stage = "voiceid";
      return steps.voiceid();
    }
    const stage = F.resumeAt(saved);
    state.stage = stage;
    if (stage === "face") steps.face(faceSaved() ? "saved" : "closed");
    else steps[stage]();
  })();
})();
