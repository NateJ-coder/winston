// Words that more than one page uses: the three manners Welcome offers, and what each tap can do.
// They match Winston/winston/preferences.py and Winston/winston/touch.py, which decide. test_preferences.py compares them.
const Toolbox = (() => {
  // `prompt` is added to what Claude is told.
  const PERSONALITIES = [
    { id: "butler", name: "Discreet and formal",
      prompt: "Speak like a courteous, discreet butler. Be formal but warm, and never stiff or wordy." },
    { id: "friendly", name: "Warm and dry",
      prompt: "Speak warmly and naturally, with a restrained, dry sense of humour when appropriate." },
    { id: "brief", name: "Concise and direct",
      prompt: "Use as few words as you can while staying clear and polite." },
  ];

  const GESTURES = [
    { id: "one", name: "One tap", start: "listen_toggle" },
    { id: "two", name: "Two taps", start: "open_today" },
    { id: "three", name: "Three taps", start: "screen_select" },
    { id: "hold", name: "Press and hold", start: "meeting_prompt" },
  ];
  const ACTIONS = [
    { id: "listen_toggle", name: "Listen, or stop listening", would: "I’d open the microphone for you, or close it if it was open." },
    { id: "quiet_toggle", name: "Be quiet, or talk again", would: "I’d stop talking and stay quiet for a while. The same tap again lets me speak." },
    { id: "open_today", name: "Open Today", would: "I’d open your day." },
    { id: "screen_select", name: "Look at part of your screen", would: "You’d drag a box around the part you want me to see. Esc cancels." },
    { id: "command_bar", name: "Open a line for you to type on", would: "I’d open one line over whatever you’re doing, so you can type to me." },
    { id: "stop", name: "Stop what I'm doing", would: "I’d stop the task I’m busy with, or stop talking." },
    { id: "meeting_prompt", name: "Ask about recording a meeting", would: "I’d ask first, and record only if you say yes. Recording doesn’t work yet." },
    { id: "nothing", name: "Nothing", would: "Nothing would happen." },
  ];

  return { PERSONALITIES, GESTURES, ACTIONS };
})();
