import test from 'node:test';
import assert from 'node:assert/strict';
import { Director, MOVES, PATIENCE } from './gestures.js';

function stage() {
  const seen = [], timers = new Map();
  let at = 0, ids = 0;
  const director = new Director((name, how) => seen.push(`${name}:${how}`), { now: () => at,
    later: (f, ms) => { timers.set(++ids, [at + ms, f]); return ids; }, cancel: id => timers.delete(id) });
  const pass = ms => { at += ms; for (const [id, [when, f]] of [...timers]) if (when <= at) { timers.delete(id); f(); } };
  return { director, seen, pass };
}

test('one reason moves him once, however often the page is drawn', () => {
  const { director, seen } = stage();
  assert.ok(director.moment('present', 'approval-1'));
  for (let i = 0; i < 5; i++) assert.equal(director.moment('present', 'approval-1'), false);
  director.finished();
  assert.equal(director.moment('present', 'approval-1'), false);
  assert.deepEqual(seen, ['present:once', 'still:rest']);
});
test('a new question moves him again', () => {
  const { director, seen } = stage();
  director.moment('present', 'a'); director.finished(); director.moment('present', 'b');
  assert.deepEqual(seen, ['present:once', 'still:rest', 'present:once']);
});
test('a quick answer needs no thinking pose', () => {
  const { director, seen, pass } = stage();
  director.state('think', true); pass(PATIENCE - 1); director.state('think', false); pass(5000);
  assert.deepEqual(seen, []);
});
test('he thinks every time he is asked, holds it, and comes out of it when he knows', () => {
  const { director, seen, pass } = stage();
  for (let i = 0; i < 2; i++) { director.state('think', true); pass(PATIENCE); pass(60000); director.state('think', false); director.finished(); }
  assert.deepEqual(seen, ['think:hold', 'think:finish', 'still:rest', 'think:hold', 'think:finish', 'still:rest']);
});
test('thinking while working goes back to work', () => {
  const { director, seen, pass } = stage();
  director.state('work', true); director.state('think', true); pass(PATIENCE); director.state('think', false);
  assert.deepEqual(seen, ['work:hold', 'think:hold', 'work:hold']);
  director.state('work', false); director.finished();
  assert.deepEqual(seen.slice(3), ['work:finish', 'still:rest']);
});
test('what needs him cuts in on work, then he carries on working', () => {
  const { director, seen } = stage();
  director.state('work', true); director.moment('present', 'q'); director.finished();
  assert.deepEqual(seen, ['work:hold', 'present:once', 'work:hold']);
});
test('work that ends during another movement leaves no typewriter behind', () => {
  const { director, seen } = stage();
  director.state('work', true); director.moment('present', 'q'); director.state('work', false); director.finished();
  assert.deepEqual(seen, ['work:hold', 'present:once', 'still:rest']);
});
test('no tea while he works, and not again within 45 minutes', () => {
  const { director, seen, pass } = stage();
  director.state('work', true);
  assert.equal(director.moment('tea', '1'), false);
  director.state('work', false); director.finished();
  assert.ok(director.moment('tea', '1')); director.finished();
  assert.equal(director.moment('tea', '2'), false);
  pass(MOVES.tea.rest);
  assert.ok(director.moment('tea', '2'));
  assert.equal(seen.filter(s => s === 'tea:once').length, 2);
});
test('less important waits its turn, more important does not', () => {
  const { director, seen } = stage();
  director.moment('greet', 'hello'); director.moment('tea', '1'); director.moment('present', 'q');
  assert.deepEqual(seen, ['greet:once', 'present:once']);
  director.finished();
  assert.equal(seen.at(-1), 'tea:once');
});
test('leaving the page drops what was waiting', () => {
  const { director, seen } = stage();
  director.moment('present', 'q'); director.moment('greet', 'x'); director.forget(); director.finished();
  assert.deepEqual(seen, ['present:once', 'still:rest']);
});
test('turning a state on or off twice does nothing extra', () => {
  const { director, seen } = stage();
  for (let i = 0; i < 4; i++) director.state('work', true);
  assert.deepEqual(seen, ['work:hold']);
  director.state('work', false); director.state('work', false);
  assert.deepEqual(seen, ['work:hold', 'work:finish']);
});
