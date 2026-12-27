// Which movement Winston makes, and when. No drawing here: winston.js carries it out, gestures.test.js checks it.
//
// Two kinds, so a movement always means something:
//   a moment   happens once, for one reason: he bows, he shows something, he has his tea.
//   a state    lasts: he is working, or thinking about what he was asked. He moves into the pose and holds it still until it is over.
// Nothing repeats by itself. The same reason never moves him twice, however often the page is drawn again.

export const MOVES = {
  // hold: the second where the pose says it best, and where he waits while it lasts
  think: { clip: 'Winston_05_Thinking', weight: 2, hold: 4.2 },            // hand on chin; afterwards the raised finger
  work: { clip: 'Winston_04_Working_Console', weight: 1, hold: 7.5 },      // at his typewriter
  present: { clip: 'Winston_02_Present_Information', weight: 3 },          // something needs his attention
  greet: { clip: 'Winston_06_Courteous_Greeting', weight: 2 },             // hello, good evening, good night
  tea: { clip: 'Winston_03_Tea_Sip', weight: 0, rest: 45 * 60e3 },         // nothing needs him; at most every 45 minutes
  still: { clip: 'Winston_01_Idle_Levitation', weight: 0 },
};
export const PATIENCE = 500;       // an answer that comes sooner needs no thinking pose
const STATES = ['think', 'work'];  // the first one that is on wins

export class Director {
  /** `act(name, how)` moves him. how: "hold" (into the pose, and stay), "once", "finish" (out of the pose) or "rest". */
  constructor(act, { now = () => Date.now(), later = (f, ms) => setTimeout(f, ms), cancel = id => clearTimeout(id) } = {}) {
    Object.assign(this, { act, now, later, cancel, on: new Set(), waits: {}, doing: null, how: 'rest', next: null, reasons: new Map(), last: {} });
  }
  /** One movement for one reason. True when he will make it. */
  moment(name, about = '') {
    const move = MOVES[name];
    if (!move || name === 'still' || STATES.includes(name)) return false;
    if (this.reasons.get(name) === about) return false;
    if (move.rest && this.now() - (this.last[name] ?? -Infinity) < move.rest) return false;
    const busy = this.how === 'once' || this.how === 'hold' ? MOVES[this.doing].weight : -1;
    if (move.weight < busy && this.how === 'hold') return false;       // no tea while he works
    this.reasons.set(name, about);
    if (this.how === 'once' && move.weight <= busy) this.next = !this.next || move.weight >= MOVES[this.next].weight ? name : this.next;
    else this._start(name, 'once');
    return true;
  }
  /** Turn a state on or off. */
  state(name, on) {
    if (!STATES.includes(name) || on === (this.on.has(name) || name in this.waits)) return;
    if (!on) {
      if (name in this.waits) { this.cancel(this.waits[name]); delete this.waits[name]; return; }
      this.on.delete(name);
      if (this.doing === name && this.how === 'hold') this._after(true);
      return;
    }
    const begin = () => {
      delete this.waits[name];
      this.on.add(name);
      if (this.how !== 'once' || MOVES[name].weight > MOVES[this.doing].weight) this._settle();
    };
    if (name === 'think') this.waits[name] = this.later(begin, PATIENCE); else begin();
  }
  /** What is waiting is no longer about what he is looking at. */
  forget() { this.next = null; }
  /** The movement ran to its end. */
  finished() { if (this.how === 'once' || this.how === 'finish') this._after(false); }

  _start(name, how) { this.doing = name; this.how = how; if (how === 'once') this.last[name] = this.now(); this.act(name, how); }
  _settle() {
    const state = STATES.find(s => this.on.has(s));
    if (state) { if (this.doing !== state || this.how !== 'hold') this._start(state, 'hold'); }
    else this._start('still', 'rest');
  }
  _after(outOfPose) {
    const next = this.next;
    this.next = null;
    if (next) this._start(next, 'once');
    else if (outOfPose && !this.on.size) this._start(this.doing, 'finish');
    else this._settle();
  }
}
