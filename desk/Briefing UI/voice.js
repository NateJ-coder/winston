// A stand-in for Winston's real voice. "aloud" uses the browser's speech. "silent" holds each line until finish() is called.
const DemoVoice = (() => {
  const BREATH = 160, BEAT = 900, NO_SOUND = 6000;    // between sentences, after a line, and how long to wait for sound to start
  const synth = globalThis.speechSynthesis;

  /** A British man if there is one, and one on this computer before one that sends the words away. */
  function choose() {
    const score = v => (v.localService ? 8 : 0) + (/^en[-_]GB/i.test(v.lang) ? 4 : /^en/i.test(v.lang) ? 1 : -20) + (/\b(male|george|ryan|thomas|daniel)\b/i.test(v.name) ? 2 : 0);
    return synth.getVoices().sort((a, b) => score(b) - score(a))[0];
  }

  function create({ trouble }) {
    let mode = synth ? "aloud" : "silent", current = null, timer = null;

    function stop() {
      current = null;
      clearTimeout(timer);
      synth?.cancel();
    }
    function speak(mine, n) {
      const said = new SpeechSynthesisUtterance(mine.line.text[n]), voice = choose();
      if (voice) { said.voice = voice; said.lang = voice.lang; }
      said.rate = mine.line.pace || 1;
      mine.said = said;                              // Chrome forgets to report the end if nothing holds on to this
      const after = (ms, then) => { clearTimeout(timer); timer = setTimeout(() => { if (current === mine) then(); }, ms); };
      const failed = () => { if (current === mine) trouble(); };
      said.onstart = () => { if (current === mine) clearTimeout(timer); };
      said.onerror = failed;
      said.onend = () => {
        if (current !== mine) return;
        if (n + 1 < mine.line.text.length) after(BREATH, () => speak(mine, n + 1));
        else after(BEAT, finish);
      };
      mine.on.sentence(n);
      after(NO_SOUND, failed);
      synth.speak(said);
    }
    function say(line, from, on) {
      stop();
      const mine = current = { line, on };
      if (mode === "aloud") timer = setTimeout(() => { if (current === mine) speak(mine, from); }, 60);      // cancel() needs a moment
    }
    /** The line has been said. In silent mode this is the only way it ends. */
    function finish() {
      if (!current) return false;
      const { on } = current;
      stop();
      on.done();
      return true;
    }
    return { say, stop, finish, available: Boolean(synth), get mode() { return mode; }, set mode(to) { mode = synth ? to : "silent"; } };
  }
  synth?.getVoices();                                // starts loading the list
  return { create };
})();
