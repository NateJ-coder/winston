// Winston's toolbox: turns Craige's choices into settings, and is the one place the page calls out from.
// It only names tools. The tools themselves, and whether each must ask first, belong to core/winston_core/toollibrary.py.
// TOOL_LIST comes from tools-list.js. Run build_tools.py after the library changes.
const Toolbox = (() => {
  // ------------------------------------------------------------ what he can switch on
  // A new tool in the library stays off until it is placed here.
  const DRAWERS = [
    { name: "Documents", help: [
      { name: "Finding documents", about: "Find a file, read it and open it on your PC.",
        tools: ["doc_search", "doc_retrieve", "filepath_search", "file_index_status", "screen_open_file", "file_ocr", "screen_summary_note"] },
      { name: "Writing and editing", about: "Letters, spreadsheets and PDFs. Your originals stay as they are.",
        tools: ["document_create", "document_edit", "workbook_create", "workbook_edit", "pdf_merge", "file_edit_copy", "file_job"] },
      { name: "Tidying my files", about: "Suggest where files belong. You agree before anything moves.", off: true, tools: ["filing"] },
    ] },
    { name: "My day", help: [
      { name: "To-dos and reminders", about: "Keep your list and tell you what matters first.",
        tools: ["task_add", "task_status", "task_due", "task_pin", "daily_brief", "reminders"] },
      { name: "My calendar", about: "See when you're free and book time for yourself.", tools: ["calendar", "calendar_add"] },
    ] },
    { name: "Email and messages", help: [
      { name: "Drafting emails", about: "Read what came in and prepare replies. You press Send.",
        tools: ["mail_saved", "contact_find", "draft_create", "draft_revise", "draft_approve", "draft_discard", "outlook_read", "outlook_draft", "microsoft365_check_one"] },
      { name: "Sending email", about: "Send a draft from your mailbox, only after you've checked the exact version.", off: true,
        tools: ["outlook_confirmed_send"] },
      { name: "Messages when I'm out", about: "Let you know if something can't wait.", tools: ["away_mode"] },
    ] },
    { name: "My PC", help: [
      { name: "Looking at my screen", about: "Explain what's on your screen, when you ask.",
        tools: ["screen_observe", "screen_watch", "screen_describe_latest", "screen_point", "screen_select"] },
      { name: "Opening websites", about: "Put a page on the screen you choose.", tools: ["lookup"] },
      { name: "Working on websites", about: "Do a task on a site like WeConnectU. You sign in, and you press the final button.", off: true,
        tools: ["browser_task"] },
      { name: "Checking my PC", about: "Work out what's wrong, one question at a time, and offer to fix it.",
        tools: ["pc_check", "pc_repair", "troubleshoot"] },
    ] },
  ];
  // Part of Winston himself, so there is no switch.
  const ALWAYS = ["conversation", "voice", "setup_chat", "pi_check", "context_create", "find_case", "case_history", "case_todo", "job_correct"];
  // Left out on purpose: a fixed demonstration, and an idea with no script.
  const LEFT_OUT = ["azores_financials_draft", "phone_calls"];

  // ------------------------------------------------------------ how he sounds
  // `library` is the voice's own ID. Fill it in once the voice library is installed.
  const VOICES = [
    { id: "deep", name: "Deep and calm", library: "" },
    { id: "warm", name: "Warm and gentle", library: "" },
    { id: "bright", name: "Bright and clear", library: "" },
  ];
  // `prompt` is added to the online AI's instructions.
  const PERSONALITIES = [
    { id: "butler", name: "Discreet and formal", sample: "Good morning. Your first matter today is the attorney's letter.",
      prompt: "Speak like a courteous, discreet butler. Be formal but warm, and never stiff or wordy." },
    { id: "friendly", name: "Warm and dry", sample: "Morning! Let's get that attorney's letter out of the way first.",
      prompt: "Speak warmly and naturally, with a restrained, dry sense of humour when appropriate." },
    { id: "brief", name: "Concise and direct", sample: "Attorney's letter first. Due tomorrow.",
      prompt: "Use as few words as you can while staying clear and polite." },
  ];

  // ------------------------------------------------------------ taps
  const GESTURES = [
    { id: "one", name: "One tap", event: "touch_pressed", start: "listen_toggle" },
    { id: "two", name: "Two taps", event: "touch_double_pressed", start: "open_today" },
    { id: "three", name: "Three taps", event: "touch_triple_pressed", start: "screen_select" },
    { id: "hold", name: "Press and hold", event: "touch_held", start: "meeting_prompt" },
  ];
  // `available` is deliberately separate from the tool library: these are direct, typed PC actions.
  const ACTIONS = [
    { id: "listen_toggle", name: "Quiet or listening", would: "I'd switch between quiet and available to hear the wake word. If I was speaking, the first contact stops me.", tool: "voice", available: true },
    { id: "open_today", name: "Open Today or an eligible briefing", would: "I'd open your current desk view, respecting Not today and meeting quiet mode.", tool: "daily_brief", available: true },
    { id: "screen_select", name: "Select part of my screen", would: "I'd put one crosshair on your screen. Press Escape to cancel.",
      tool: "screen_select", available: true },
    { id: "meeting_prompt", name: "Ask before recording a meeting", would: "I'd ask “Begin recording this meeting?” and record only after a separate yes.", tool: "meeting_record", available: true },
  ];

  // ------------------------------------------------------------ choices into settings
  const help = DRAWERS.flatMap(drawer => drawer.help);
  const byName = (items, name) => items.find(item => item.name === name) || items[0];
  const ready = names => names.some(name => TOOL_LIST[name]?.status === "live");
  /** Every tool he has allowed. Tools only his own words may use are never offered to the AI, so they are not listed. */
  const allowed = chosen => [...ALWAYS, ...help.filter(h => chosen.includes(h.name)).flatMap(h => h.tools)]
    .filter(name => TOOL_LIST[name] && TOOL_LIST[name].approval !== "user");
  const actions = () => ACTIONS.filter(action => action.available);
  const action = id => ACTIONS.find(a => a.id === id) || {
    id, name: "Saved action unavailable", would: "That saved action is unavailable in this build.", tool: null,
  };

  function settings(answers) {
    const voice = byName(VOICES, answers.voice), personality = byName(PERSONALITIES, answers.personality);
    return {
      version: 1,
      name: answers.name,
      voice: { id: voice.id, library: voice.library },
      personality: { id: personality.id, prompt: personality.prompt },
      privacy: {
        cameraChecks: answers.cameraChoice === "on",
        voiceprintRequested: answers.voiceprintRequested === true,
        photoCanMatch: true,
      },
      wake: {
        idleMinutes: answers.idleMinutes,
        briefingMorning: answers.briefingMorning,
        briefingEvening: answers.briefingEvening,
        display: answers.displayChoice,
      },
      tools: allowed(answers.tools),
      taps: Object.fromEntries(GESTURES.map(g => {
        const actionChoice = action(g.start);
        return [g.id, { action: actionChoice.id, tool: actionChoice.tool }];
      })),
    };
  }

  // ------------------------------------------------------------ connections, added later
  // Toolbox.connect("voice.preview",  async ({ voice, library, text }) => ...)   say the text, stopping any earlier preview
  // Toolbox.connect("settings.save",  async settings => ...)                     keep them on the Pi
  // Toolbox.connect("touch.practice", async ({ on }) => ...)                     while on, taps come to this page and run nothing
  // Toolbox.touch("touch_pressed")                                               call this for each tap the Pi reports
  const connections = {};
  const connect = (name, run) => { connections[name] = run; };
  const connected = name => name in connections;
  /** Returns "done", "failed" or "not connected". It never throws, so a missing part can't stop the walkthrough. */
  async function call(name, details) {
    if (!connected(name)) return "not connected";
    try { await connections[name](details); return "done"; } catch (error) { console.error(name, error); return "failed"; }
  }
  async function read(name, details) {
    if (!connected(name)) return null;
    return await connections[name](details);
  }
  let physicalTouch = false;
  const setPhysicalTouch = ready => { physicalTouch = !!ready; };
  const touch = event => {
    const gesture = GESTURES.find(g => g.event === event);
    if (gesture) dispatchEvent(new CustomEvent("winston:tap", { detail: gesture.id }));
  };

  return { DRAWERS, ALWAYS, LEFT_OUT, VOICES, PERSONALITIES, GESTURES, ACTIONS, ready, actions, action, settings,
    connect, connected, call, read, touch, physicalTouch: () => physicalTouch, setPhysicalTouch };
})();
