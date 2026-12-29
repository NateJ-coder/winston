// node --test "desk/Welcome UI/welcome-flow.test.js"
const test = require("node:test");
const assert = require("node:assert/strict");
const F = require("./welcome-flow.js");

test("greetings use the name from setup, and never guess one", () => {
  assert.equal(F.text(F.greeting("butler", "Craige")), "Hello. You must be … Craige? A pleasure, sir. I'm Winston.");
  assert.ok(F.greeting("butler", "Craige").some(p => p.glance), "the butler glances aside before the name");
  assert.equal(F.text(F.greeting("friendly", "Craige")), "Hi there. You must be … Craige? I'm Winston. Good to meet you.");
  assert.equal(F.text(F.greeting("brief", "Craige")), "Craige? I'm Winston. Let's get you set up.");
  for (const id of ["butler", "friendly", "brief"]) assert.doesNotMatch(F.text(F.greeting(id, "")), /\?|undefined|must be/);
});

test("all three options share one example line", () => {
  assert.equal(F.STYLES.length, 3);
  assert.equal(typeof F.EXAMPLE, "string");
  assert.deepEqual(F.STYLES.map(s => s.id), ["butler", "friendly", "brief"]);
});

test("speaking voice is independent of manner and survives an unavailable catalogue", () => {
  const saved = { id: "fireside", library: "saved" };
  assert.deepEqual(F.voiceChoice(saved, []), saved);
  assert.notStrictEqual(F.voiceChoice(saved, []), saved);
  assert.deepEqual(F.voiceChoice(null, [{ id: "valet" }]), { id: "valet", library: "" });
  assert.equal(F.voiceChoice(null, []), null);
  for (const style of F.STYLES) assert.equal("voice" in style, false);
});

test("face outcomes: only a real match succeeds, everything else is one instruction", () => {
  assert.equal(F.faceOutcome("verify", { status: "match" }).ok, true);
  for (const status of ["no_match", "no_face", "multiple_faces", "inconclusive", "camera_unavailable", "not_enrolled", undefined]) {
    const out = F.faceOutcome("verify", status ? { status } : null);
    assert.equal(out.ok, false);
    assert.equal(out.instruction.split(". ").length <= 3, true);
  }
  assert.match(F.faceOutcome("enroll", { status: "multiple_faces" }).instruction, /only you/);
});

test("'Face in view' only when the detector reports exactly one face", () => {
  assert.equal(F.previewHint(1).badge, "Face in view");
  for (const faces of [0, 2, 3, undefined]) assert.equal(F.previewHint(faces).badge, "");
});

test("Microsoft 365 narration follows what was selected and what happened", () => {
  assert.match(F.m365Intro(["outlook_index", "calendar_read"]), /^I can help with email and appointments\. Choose Connect Microsoft 365, and Microsoft will open a window for you to sign in\. I'll wait here\.$/);
  assert.match(F.m365Intro(["teams_chat"]), /help with Teams\./);
  const signedIn = { state: "signed_in" };
  assert.equal(F.m365Result(signedIn, { outlook_index: "verified", teams_chat: "Microsoft did not allow this selected resource. Check consent, sharing, or administrator approval." }),
    "Outlook is connected. Teams needs your administrator's approval.");
  assert.equal(F.m365Result(signedIn, { outlook_index: "verified", calendar_read: "verified" }), "Outlook and your calendar are connected.");
  assert.match(F.m365Result({ state: "disconnected", message: "Microsoft sign-in did not finish. You can retry or skip." }), /didn't finish/);
  assert.match(F.m365Result(null), /couldn't connect/);
});

test("reopening resumes where Craige was, and a finished Welcome opens on Finish", () => {
  assert.equal(F.resumeAt(null), "hello");
  assert.equal(F.resumeAt({ stage: "face" }), "face");
  assert.equal(F.resumeAt({ stage: "microsoft365" }), "microsoft365");
  assert.equal(F.resumeAt({ stage: "preparing" }), "hello");
  assert.equal(F.resumeAt({ stage: "intro", complete: true }), "finish");
  assert.equal(F.next("voiceid"), "microsoft365");
  assert.equal(F.next("microsoft365"), "email");
  assert.equal(F.next("email"), "day");
  assert.equal(F.next("day"), "about");
  assert.equal(F.next("about"), "signature");
  assert.equal(F.next("signature"), "feedback");
  assert.equal(F.resumeAt({stage: "signature"}), "signature");
  assert.equal(F.SIGNATURE_TRIES, 3);
  assert.equal(F.resumeAt({stage: "about"}), "about");
  assert.equal(F.cleanAbout("  Call me   Craige.\r\n\n\n\nStart at seven. "), "Call me Craige.\n\nStart at seven.");
  assert.equal(F.cleanAbout("x".repeat(5000)).length, F.ABOUT_MOST);
  assert.ok(F.KNOWN.length >= 3 && F.KNOWN.every(line => line.length < 110));
  assert.equal(F.resumeAt({stage: "day"}), "day");
  assert.equal(F.resumeAt({stage: "feedback"}), "feedback");
  assert.equal(F.previous("finish"), "feedback");
  assert.equal(F.next("feedback"), "finish");
  assert.equal(F.previous("hello"), "hello");
});

test("a face step that can't be done says why", () => {
  assert.match(F.cameraTrouble({ reached: false }), /^I can't reach my camera just now, so I can't learn your face\. Try again/);
  assert.equal(F.cameraTrouble({ reached: true, ready: false, why: "no camera is plugged into this Pi." }),
    "I can't learn your face yet: no camera is plugged into this Pi. Nate has to finish that.");
  assert.match(F.cameraTrouble({ reached: true, why: "" }), /^I can't learn your face yet\. Nate has/);
  assert.match(F.cameraTrouble(null, false), /opened from the Winston app/);
  assert.match(F.VOICES_UNREACHED, /^I can't reach my voices on the desk just now\./);
});
