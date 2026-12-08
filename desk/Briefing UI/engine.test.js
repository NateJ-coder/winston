// node --test "desk/Briefing UI/engine.test.js"
const test = require("node:test"), assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path");
const Briefing = require("./engine.js"), BriefingPoints = require("./points.js");
const days = new Function(fs.readFileSync(path.join(__dirname, "../Today UI/sample-days.js"), "utf8") + ";return SAMPLE_DAYS")();

/** A voice and a clock worked by hand. `said` keeps every callback, so a test can fire an old one. */
function setup({ saved = {}, date = new Date(2026, 11, 7, 8), period } = {}) {
  const said = [], timers = new Map(), clock = { date };
  let stops = 0, id = 0;
  const b = Briefing.create({
    ...BriefingPoints.from(days.busy),
    voice: { say: (line, from, on) => said.push({ line, from, on }), stop: () => { stops += 1; } },
    store: { read: () => saved, write: changes => Object.assign(saved, changes) },
    period, now: () => clock.date, setTimer: f => { timers.set(++id, f); return id; }, clearTimer: n => timers.delete(n),
  });
  return { b, said, saved, timers, clock, finish: () => said.at(-1).on.done(), get stops() { return stops; } };
}
const at = b => b.state.point?.id ?? b.state.phase;

test("arrival asks, and Begin opens the first point", () => {
  const { b, said, finish } = setup();
  assert.ok(b.act("arrive"));
  assert.equal(said[0].line.text[0], "Ready for your morning briefing, sir?");
  finish();
  assert.ok(b.act("begin"));
  assert.equal(at(b), "draft");
  assert.equal(b.act("begin"), false);
});

test("silence puts the invitation away without counting as Not today", () => {
  const { b, finish, timers } = setup();
  b.act("arrive"); finish();
  [...timers.values()][0]();
  assert.equal(b.state.phase, "idle");
  assert.ok(b.act("arrive"));
});

test("an old silence timer can't close a briefing that has begun", () => {
  const { b, finish, timers } = setup();
  b.act("arrive"); finish();
  const old = [...timers.values()][0];
  b.act("begin"); old();
  assert.equal(at(b), "draft");
});

test("Not today survives a restart, lasts for the local date, and never blocks Catch me up", () => {
  const first = setup();
  first.b.act("arrive"); first.b.act("decline");
  const { b, clock } = setup({ saved: JSON.parse(JSON.stringify(first.saved)), date: new Date(2026, 11, 7, 23, 59) });
  assert.equal(b.act("arrive"), false);
  assert.equal(b.hear("Catch me up"), "catchUp");
  assert.equal(at(b), "draft");
  b.act("end");
  assert.equal(b.act("arrive"), false);
  clock.date = new Date(2026, 11, 8, 0, 1);
  assert.ok(b.act("arrive"));
});

/** What a restart keeps. */
const restart = (x, more) => setup({ saved: JSON.parse(JSON.stringify(x.saved)), ...more });

for (const [how, begin] of [["Begin", b => b.act("begin")], ["saying yes", b => b.hear("Yes please")]]) {
  test(`${how} covers the morning at once, even if he ends early and restarts`, () => {
    const x = setup();
    x.b.act("arrive");
    assert.equal(x.b.quiet(), null);
    begin(x.b);
    assert.deepEqual(x.saved, { covered: { morning: "2026-12-07" } });
    x.b.act("end");
    assert.equal(x.b.act("arrive"), false);
    const { b } = restart(x);
    assert.equal(b.act("arrive"), false);
    assert.ok(b.act("catchUp"));
    assert.equal(at(b), "draft");
  });
}

test("finishing the briefing, or asking for it first, covers the morning too", () => {
  const x = setup();
  x.b.hear("catch me up");
  assert.equal(x.b.quiet(), "covered");
  x.b.act("skip"); x.finish(); x.b.act("no"); x.finish();
  assert.equal(x.b.state.phase, "idle");
  assert.equal(x.b.act("arrive"), false);
  assert.equal(restart(x).b.act("arrive"), false);
});

test("a covered morning leaves the evening and the next morning free", () => {
  const x = setup();
  x.b.act("catchUp"); x.b.act("end");
  const evening = restart(x, { period: "evening", date: new Date(2026, 11, 7, 18) });
  assert.ok(evening.b.act("arrive"));
  evening.b.act("begin");
  assert.deepEqual(evening.saved.covered, { morning: "2026-12-07", evening: "2026-12-07" });
  assert.equal(restart(evening, { date: new Date(2026, 11, 7, 23, 59) }).b.act("arrive"), false);
  assert.ok(restart(evening, { date: new Date(2026, 11, 8, 0, 1) }).b.act("arrive"));
});

test("a Not today saved by the earlier version still covers every period", () => {
  for (const period of ["morning", "evening"]) {
    const { b, saved } = setup({ saved: { voice: "silent", display: "main", declined: "2026-12-07" }, period });
    assert.equal(b.act("arrive"), false);
    assert.ok(b.act("catchUp"));
    assert.equal(saved.declined, "2026-12-07");
    assert.equal(saved.voice, "silent");
  }
});

test("an invitation he ignores or waves away doesn't cover the morning", () => {
  const { b } = setup();
  b.act("arrive"); b.hear("not now");
  assert.ok(b.act("arrive"));
});

test("a decision waits with no timer running; information moves on when it has been said", () => {
  const { b, finish, timers } = setup();
  b.act("catchUp"); finish();
  assert.equal(at(b), "draft");
  assert.equal(timers.size, 0);
  b.act("skip");
  assert.equal(at(b), "visit");
  finish();
  assert.equal(at(b), "claim");
  finish();
  assert.equal(at(b), "claim");
  assert.equal(timers.size, 0);
});

test("Skip during narration moves once, even if the old line reports back late", () => {
  const { b, said } = setup();
  b.act("catchUp"); b.act("skip");
  const visit = said.at(-1);
  b.act("skip");
  assert.equal(at(b), "claim");
  said[0].on.done(); visit.on.done(); visit.on.done(); visit.on.sentence(1);
  assert.equal(at(b), "claim");
  assert.equal(b.state.at, 0);
});

test("End stops the voice, and nothing late reopens it", () => {
  const x = setup(), { b, said } = x;
  b.act("catchUp"); b.act("skip");
  const before = x.stops;
  assert.equal(b.hear("That's enough."), "end");
  assert.ok(x.stops > before);
  said.forEach(line => line.on.done());
  assert.equal(b.state.phase, "idle");
});

test("the draft holds everything, comes back to the same point, and waits again", () => {
  const { b, said, finish } = setup();
  b.act("catchUp");
  const opening = said.at(-1);
  b.act("yes");
  assert.ok(b.state.reading);
  opening.on.done();
  assert.ok(b.state.reading);
  b.act("back");
  assert.equal(at(b), "draft");
  finish();
  assert.equal(at(b), "draft");
  assert.equal(b.hear("continue"), "skip");
  assert.equal(at(b), "visit");
  assert.equal(b.state.outcomes.draft, "viewed");
});

test("Pause holds, Resume picks up the sentence, Repeat starts the same point again", () => {
  const { b, said, finish } = setup();
  b.act("catchUp"); b.act("skip");
  said.at(-1).on.sentence(1);
  const cut = said.at(-1);
  b.act("pause"); cut.on.done();
  assert.equal(at(b), "visit");
  b.act("resume");
  assert.equal(said.at(-1).from, 1);
  b.act("pause"); b.act("repeat");
  assert.equal(said.at(-1).from, 0);
  assert.equal(b.state.paused, false);
  assert.equal(at(b), "visit");
  finish();
  assert.equal(at(b), "claim");
  finish(); b.act("pause"); const lines = said.length; b.act("resume");
  assert.equal(said.length, lines, "pausing while he decides doesn't replay the question");
});

test("changing the voice keeps a paused line paused", () => {
  const { b, said } = setup();
  b.act("catchUp"); b.act("pause");
  const lines = said.length;
  b.revoice();
  assert.equal(said.length, lines);
  b.act("resume"); b.revoice();
  assert.equal(said.length, lines + 2);
});

test("the closing sentence says what he did, and finishing it ends the briefing", () => {
  const { points, closing } = BriefingPoints.from(days.busy);
  assert.equal(points.length, 3);
  for (const draft of ["viewed", "deferred"]) for (const claim of ["accepted", "deferred"]) {
    const line = closing({ draft, claim });
    assert.equal(line.match(/[.?!]/g).length, 1, line);
    assert.doesNotMatch(line, /approved|I'll send|has been sent/);
    assert.equal(/You've seen/.test(line), draft === "viewed");
    assert.equal(/claim ready/.test(line), claim === "accepted");
  }
  const { b, finish } = setup();
  b.act("catchUp"); b.act("yes"); b.act("back"); b.act("skip"); finish(); b.hear("yes please");
  assert.equal(b.state.phase, "closing");
  finish();
  assert.equal(b.state.phase, "idle");
});

test("phrases it isn't sure of do nothing", () => {
  const { b } = setup();
  b.act("catchUp");
  for (const said of ["don't stop", "what's next week like", "", "constructor"]) assert.equal(b.hear(said), null);
  assert.equal(at(b), "draft");
  assert.equal(b.act("constructor"), false);
  assert.equal(b.hear("Winston, next point please"), "skip");
  assert.equal(b.hear("repeat that"), "repeat");
  assert.equal(at(b), "visit");
});
