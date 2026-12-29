// What Welcome says and where it goes. No page, sound or network in here, so `node --test` can check it.
// welcome.js draws it; welcome-runtime.js talks to Winston.
const WelcomeFlow = (() => {
  /** Saved stages, in order. "preparing" sits between style and intro but is never saved. */
  const STAGES = ["hello", "style", "intro", "face", "voiceid", "microsoft365", "email", "day", "about", "signature", "feedback", "finish"];
  /** What he sees as steps. Recognising his face and voice is one step, and is skipped when it isn't possible yet. */
  const STEP = { style: 1, intro: 2, face: 2, voiceid: 2, microsoft365: 3, email: 3, day: 4, about: 5, signature: 5, feedback: 5 }, STEPS = 5;   // the two email words belong to the email step, so skipping Microsoft leaves no gap

  /** The same three manners as toolbox.js; voice is selected separately. */
  const STYLES = [
    { id: "butler", name: "Discreet and formal", about: "A proper butler." },
    { id: "friendly", name: "Warm and dry", about: "Friendly, with a little humour." },
    { id: "brief", name: "Concise and direct", about: "As few words as possible." },
  ];
  /** Every option says the same line, so the difference is only how it sounds. */
  const EXAMPLE = "Good morning, Craige. Shall we look at your day?";

  const style = id => STYLES.find(s => s.id === id) || STYLES[0];
  const voiceChoice = (saved, voices) => {
    const choice = typeof saved === "string" ? { id: saved, library: "" } : saved;
    if (choice && typeof choice.id === "string" && choice.id) return { ...choice };
    return voices.length ? { id: voices[0].id, library: "" } : null;
  };
  /** What Winston starts out knowing, said to him in a few lines before he adds his own. */
  const KNOWN = [
    "The answer first, then I stop.",
    "One question at a time, put so you can answer in a word.",
    "I keep track of what is waiting on you.",
    "Emails I write end without a sign-off. Yours is added on sending.",
  ];
  const SIGNATURE_TRIES = 3;
  const ABOUT_MOST = 1200;
  /** His own words about himself and how he wants things, tidied: no stray spacing, never longer than fits. */
  const cleanAbout = text => String(text || "").replace(/\r\n?/g, "\n").replace(/[ \t]+/g, " ").replace(/\n{3,}/g, "\n\n").trim().slice(0, ABOUT_MOST);
  const cleanName = name => String(name || "").trim().slice(0, 40);

  /**
   * The introduction, as narration parts. `glance` is the butler's look aside before he says the name.
   * Without a name from setup, Winston never guesses one.
   */
  function greeting(styleId, name) {
    const who = cleanName(name);
    const parts = {
      butler: who
        ? [{ say: "Hello. You must be …" }, { glance: true }, { say: `${who}? A pleasure, sir. I'm Winston.` }]
        : [{ say: "Hello. I'm Winston. A pleasure." }],
      friendly: who
        ? [{ say: `Hi there. You must be … ${who}? I'm Winston. Good to meet you.` }]
        : [{ say: "Hi there. I'm Winston. Good to meet you." }],
      brief: who
        ? [{ say: `${who}? I'm Winston. Let's get you set up.` }]
        : [{ say: "I'm Winston. Let's get you set up." }],
    }[style(styleId).id];
    return parts;
  }
  const text = parts => parts.filter(p => p.say).map(p => p.say).join(" ");

  const RECOGNISE = "Would you like me to recognise you when you're at your desk, so I can greet you properly?";
  const FACE_LINE = "If you’d like, I can learn your face here on Winston. Then, when you come back to your desk, a tap on my head lets me check it’s you before I speak.";

  /** After the front shot, the rest of his face: each pose has what the screen says, what Winston says, and the readout. */
  const HOLLYWOOD = "Right, that’s the Hollywood shot. Would you mind following the prompts, so I can get the rest of your face?";
  const POSES = [
    { id: "left", title: "Turn a little to your left", say: "A little to your left, please.", label: "Left side" },
    { id: "right", title: "And now to your right", say: "And now to your right.", label: "Right side" },
    { id: "up", title: "Chin up a touch", say: "Chin up a touch. That’s it.", label: "Chin up" },
  ];
  const STRAIGHT = "Thank you. Now look at me straight on, for one fresh check.";

  /** He reads these aloud. Tongue twisters bring out more of a voice than plain sentences, and they're more fun. The last three have the names
      and words he uses at work, so Winston also learns which of those he mishears in his accent. */
  // The lines he reads so Winston learns his voice. Each one is also a hearing test: Winston compares what he read with what
  // Whisper made of it, and keeps the words that went wrong (pi/winston_voiceid.py). So every line is packed with the sounds
  // South African English is misheard on, in words he will really say. NOTES.md says what each line is for and where that comes
  // from. No well-known tongue twisters: Whisper knows those by heart and writes them right however they sounded.
  // Keep each line under about 16 words: Winston listens for 9 seconds at most. pi/bench.py tests with some of the same lines.
  const VOICE_LINES = [
    "Winston, remind me to phone Zerilda about the geyser at Genesis, unit twelve.",
    "Sixty tenants sent their rent to the bank, but six bills are still pending.",
    "Sign the file by five on Friday. The house account is about nine thousand rand out.",
    "Park the bakkie in the garden and send the owner the total for the burst pipe.",
    "On Tuesday the twelfth, the pool, the roof and the stairs are all due for repair.",
    "Units thirteen, thirty, fifteen and fifty each owe four thousand five hundred rand in levies.",
    "Please email Antonio and Sulize the Azores levy statement before Friday.",
    "Ask Mpho and Obekeng to read the meters at Phanda Lodge and Vista Del Monte.",
  ];
  const VOICE_CHECK = "Winston, it's me. Can you tell my voice from everybody else's now?";
  const VOICE_TROUBLE = {
    nothing: "I didn't hear anything. Sit a little closer to me, then say it again.",
    short: "That was a bit short for me. Please say the whole line.",
    loud: "That was very loud for me. Sit back a little, then say it again.",
    different: "I heard someone else, or a noise. When it's quiet, please say it again.",
    busy: "My microphones are busy. Please try again in a moment.",
    unclear: "Those lines didn't sound alike enough for me to know you by. Find a quiet moment and we'll start again.",
  };
  const voiceTrouble = status => VOICE_TROUBLE[status] || "I couldn't hear that properly. Please say it again.";

  // ------------------------------------------------------------ face outcomes, from the Pi verifier's statuses
  /** One instruction for each outcome that isn't a success. Every one offers Retry or Skip. */
  const FACE_TROUBLE = {
    multiple_faces: "I can see more than one face. Make sure only you are in view, then try again.",
    no_face: "I couldn't see your face. Sit facing Winston, about an arm's length away, then try again.",
    inconclusive: "The picture wasn't clear enough. Keep still, with light on your face, then try again.",
    no_match: "That check didn't match. Sit facing Winston in good light, then try again.",
    not_enrolled: "I don't have your face saved yet. Try learning it again.",
    camera_unavailable: "I can't reach Winston's camera just now. Check that it's plugged in, then try again.",
  };
  /** `phase` is "enroll" or "verify". The Pi's enroll reports "match" when the profile was saved. */
  function faceOutcome(phase, result) {
    const status = result?.status || "inconclusive";
    if (status === "match") return { ok: true, status };
    return { ok: false, status, phase, instruction: FACE_TROUBLE[status] || FACE_TROUBLE.inconclusive };
  }
  /** What the preview may say. "Face in view" only when the detector says exactly one face. */
  function previewHint(faces) {
    if (faces === 1) return { badge: "Face in view", hint: "That's good. Keep still when you're ready." };
    if (faces > 1) return { badge: "", hint: "I can see more than one face. Make sure only you are in view." };
    if (faces === 0) return { badge: "", hint: "Sit facing Winston, about an arm's length away." };
    return { badge: "", hint: "Waiting for the picture…" };
  }

  // ------------------------------------------------------------ Microsoft 365
  const PHRASES = [
    [["outlook_index", "outlook_read", "outlook_draft", "outlook_send"], "email"],
    [["calendar_read", "calendar_write"], "appointments"],
    [["onedrive", "sharepoint"], "files"],
    [["teams_chat", "teams_channel"], "Teams"],
  ];
  const SERVICE = { email: "Outlook", appointments: "your calendar", files: "your files", Teams: "Teams" };
  const list = words => words.length < 2 ? words.join("") : words.slice(0, -1).join(", ") + " and " + words.at(-1);
  const topics = keys => PHRASES.filter(([group]) => group.some(k => keys.includes(k))).map(([, word]) => word);

  /**
   * Why the face step can't be done now, said plainly. `camera` is { reached, ready, why } from the desk unit.
   * He must never just find the step gone.
   */
  function cameraTrouble(camera, connected = true) {
    if (!connected) return "My camera can be set up when Welcome is opened from the Winston app.";
    if (!camera || !camera.reached) return "I can't reach my camera just now, so I can't learn your face. Try again, or do this later from Settings.";
    const why = String(camera.why || "").trim().replace(/[.\s]+$/, "");
    return "I can't learn your face yet" + (why ? ": " + why + "." : ".") + " Nate has to finish that.";
  }

  /** Shown in place of the choice of voices when the desk unit didn't answer with them. */
  const VOICES_UNREACHED = "I can't reach my voices on the desk just now. Check that I'm switched on, then try again. You can also carry on and choose a voice later in Settings.";

  function m365Intro(keys) {
    const asked = topics(keys);
    const first = asked.length ? `I can help with ${list(asked)}. ` : "Choose what I may help with. ";
    return first + "Choose Connect Microsoft 365, and Microsoft will open a window for you to sign in. I'll wait here.";
  }

  /**
   * One line after sign-in, from what actually happened.
   * `account` is the Microsoft 365 registry entry; `checks` maps capability -> "verified" or an error message.
   */
  function m365Result(account, checks = {}) {
    if (!account || account.state !== "signed_in") {
      const message = String(account?.message || "");
      if (/did not finish|cancel/i.test(message)) return "Sign-in didn't finish. That's fine. You can try again now, or later from Settings.";
      return "I couldn't connect Microsoft 365 just then. You can try again now, or later from Settings.";
    }
    const good = [], admin = [], other = [];
    for (const [group, word] of PHRASES) {
      const mine = group.filter(k => k in checks);
      if (!mine.length) continue;
      const failed = mine.map(k => checks[k]).find(v => v !== "verified");
      if (!failed) good.push(SERVICE[word]);
      else if (/administrator|admin|consent/i.test(failed)) admin.push(SERVICE[word]);
      else other.push(SERVICE[word]);
    }
    const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
    const parts = [];
    if (good.length) parts.push(`${cap(list(good))} ${good.length > 1 ? "are" : "is"} connected.`);
    if (admin.length) parts.push(`${cap(list(admin))} ${admin.length > 1 ? "need" : "needs"} your administrator's approval.`);
    if (other.length) parts.push(`I couldn't check ${list(other)} yet. You'll find ${other.length > 1 ? "them" : "it"} in Settings.`);
    return parts.length ? parts.join(" ") : "You're signed in to Microsoft 365. I'll check each service in Settings.";
  }

  // ------------------------------------------------------------ resuming
  /**
   * Where to reopen. Nothing that uses the camera or Microsoft sign-in restarts by itself:
   * the page reopens on that step with the camera off and no sign-in started.
   */
  function resumeAt(saved) {
    if (saved?.complete) return "finish";
    const at = saved?.stage;
    return STAGES.includes(at) ? at : "hello";
  }
  const next = stage => STAGES[Math.min(STAGES.indexOf(stage) + 1, STAGES.length - 1)];
  const previous = stage => STAGES[Math.max(STAGES.indexOf(stage) - 1, 0)];

  /** A caption needs this long on screen when there is no voice to time it. */
  const readingTime = line => Math.max(1800, Math.min(9000, 62 * String(line).length));

  return { KNOWN, SIGNATURE_TRIES, ABOUT_MOST, cleanAbout, VOICE_LINES, VOICE_CHECK, voiceTrouble, STAGES, STEP, STEPS, STYLES, EXAMPLE, RECOGNISE, FACE_LINE, HOLLYWOOD, POSES, STRAIGHT, style, voiceChoice, greeting, text, faceOutcome, previewHint,
    topics, m365Intro, m365Result, resumeAt, next, previous, readingTime, VOICES_UNREACHED, cameraTrouble };
})();
if (typeof module === "object") module.exports = WelcomeFlow;
