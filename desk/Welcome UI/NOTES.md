# Onboarding notes

What Craige needs to see, hear or choose the first time he signs in. Add to this list as things come up.

Keep real file names, folder paths and passwords out of this file.

## The walkthrough

**Redesigned 7 December 2026.** `welcome.html` is now the short first-run Welcome: hello, voice and personality,
introduction, face (optional), voice recognition (only when it exists), Microsoft 365, the first things on his list,
"Just let Nate know", and Finish. **Shortened 22 December:** it counts five steps, skips any step that isn't possible yet,
and leaves the microphone and the exact Microsoft choices to Settings. See `HANDOFF.md` for
the sequence, what is live, the runtime events still to wire, and the preview fixtures.

The longer walkthrough below now lives in `personalise.html`, the screen for making Winston his own. It can be reopened
any time and never marks Welcome complete. `welcome.html?shortcuts` forwards to its tap pages.

`personalise.html` steps are:

1. Hello
2. What Winston can do
3. What has changed on his PC, and whether to put it back
4. Customising Winston: his name for Craige, personality and voice
5. The toolbox: what he'd like help with
6. Tapping the raspberry for the first time
7. Choosing what each tap does
8. Practising the taps
9. Designing Winston's casing
10. Anything else: new abilities, other things to change back, anything he didn't see
11. A summary of his answers

| File | What it holds |
| --- | --- |
| `welcome.html`, `welcome.css`, `welcome.js` | The first-run Welcome |
| `welcome-flow.js` | What Welcome says, outcomes and resume rules. Tested by `welcome-flow.test.js` |
| `welcome-runtime.js` | Welcome's only calls to Winston; falls back when a capability isn't reported |
| `welcome-fixture.js` | Preview fixtures only (`?fixture=...`); never live |
| `personalise.html` | The longer personalisation pages |
| `toolbox.js` | Tool groups, voices, personalities, tap choices and the connections to add later |
| `tools-list.js` | Each tool's status and approval. Made by `build_tools.py`; don't edit it by hand. |
| `taps.js` | The tap tutorial |
| `pi.webp` | The Pi, from Nathan's photo. The raspberry is from the photo; the plain white case round it was redrawn. |
| `casing.js` | The casing designer |

**What works:** moving between steps, saving his answers in that browser, and saving a copy as a text file.

**What doesn't yet:** his answers don't reach Winston or move any files. For now, someone has to read them and act on them.

To start again while testing, open `welcome.html?restart` (Welcome) or `personalise.html?restart`. This deletes the saved answers in this browser.

Before Craige's first sign-in:

- [ ] Replace the example list of moved files with the real one, and set `MOVES_ARE_REAL` to `true`. Keep the real list out of Git.
- [ ] Run `build_tools.py`, so "Coming later" is correct. It goes by the tool library, where "live" means the Windows worker accepts the tool. Also check that the conversation can reach it.
- [ ] Remove any example on step 2 that Winston can't do yet.
- [ ] Connect the touch sensor to the tap pages.
- [ ] Agree the voices and personalities. The current ones are placeholders.
- [ ] Check that every casing shape, finish and extra can really be made. Remove any that can't from the lists in `casing.js`.
- [ ] Update the printer date in `welcome.html` if it changes or has passed, and `IN_STOCK` in `casing.js` as colours arrive.
- [ ] Replace the made-up tasks, emails and calendar on the desk screen.
- [ ] Clear any test answers on his device with `?restart`.
- [ ] Decide how his answers get to whoever is setting Winston up.

## Must include

### 1. His files have been rearranged, and he can undo it

**Status:** he can choose in the walkthrough. The undo itself is not built.

Some of Craige's files are being moved before he first signs in. If he doesn't like the new arrangement, he must be able to reverse it.

What he should get:

- Tell him at first sign-in, before he goes looking for a file and can't find it.
- Show what moved: where it was and where it is now.
- Two clear choices: **Keep this arrangement** or **Put everything back**.
- No rush. Closing the page keeps the files as they are, and he can still undo it later.

Needed to make it work:

- A record of every move, with the old and new location. **It has to be made when the files are moved.** Without it, Winston can't know where things were.
- Keep that record privately on his PC, outside this project.
- Undo must not overwrite or lose anything he has added or changed since.
- If a file can't go back, say which one and leave it where it is.

The files are being moved by hand, so the record comes from two lists of the same folder: one saved before moving and one after. Each has every file's location, size and modified date. Comparing them shows what moved. Files that can't be matched with certainty, such as identical copies, must be checked by a person. The lists are kept on his PC in `%LOCALAPPDATA%\Winston\File moves`.

Starting point: `docs/tool-proposals/filing.py` has a draft for recording and undoing moves. It only covers moves made with that script, not files moved by hand.

Still to decide:

- How long should "Put everything back" stay available?

### 2. A screen for customising Winston

**Status:** the walkthrough asks for his first choices and turns them into settings. The separate screen is not built. It can reuse `toolbox.js` and `taps.js`.

Craige needs a separate screen where he can make Winston his own. Onboarding should mention it and show him how to get back to it.

What he should be able to change:

- **Voice:** how Winston sounds.
- **Personality:** how Winston talks to him.
- **Tools:** what Winston may use.
- Anything else we decide on later.

Starting point: `core/winston_core/toollibrary.py` already lists the tools and what each may do. `setup_chat` in that list is the idea of changing settings by talking to Winston; both should change the same settings.

Still to decide:

- Which voices and personalities to offer.
- Which tools he can switch on or off himself.

### 3. Designing Winston's casing

**Status:** the sketch page is built. There is no 3D model or printable file.

He picks a shape, colours, a finish and extras, and the picture changes as he goes. He can add or remove colours, put his own words on a banner, and describe any other ideas. His choices are saved with colour codes for whoever makes the casing.

The shapes, colours and extras are in `casing.js`.

**Decided 7 December 2026:** the casing will be 3D printed.

- Print each colour as its own part: main, second, base, details and banner. This matches the choices on the page.
- The printer is expected around the end of December 2026. Until then, the page calls his design "pre-order number one".
- Only black and white PLA are available now. Other colours can be bought once he has chosen. His summary lists the ones to get.
- Match his colours to real filament. A colour picked with "Any other colour" may need paint.
- Use the black and white PLA for test pieces. PLA softens in heat, so check how warm the casing gets before using it for the final one. PETG copes better.
- Print a small test piece first, to check the clips and the fit around the screen.

The real design must also allow for:

- The screen, Pi, camera, microphones, touch sensor and speaker, once their sizes are final
- Cooling, cables and getting inside for repairs
- Extras that clip on and off, so the look can change without remaking the whole casing

Still to decide:

- The printer's model and largest print size
- Whether the final casing is PLA or PETG, before buying colours
- Whether shiny parts will use glossy filament or be sanded and painted
- Whether to show him a 3D version to approve before it is made

### 4. Teaching Winston his face

**Status:** wanted, not built. The walkthrough doesn't mention it yet.

Winston will use a plugged-in USB camera to recognise Craige. During onboarding, Craige can choose to teach Winston his face.

What he should get:

- A clear choice: **Teach Winston my face** or **Not now**. Everything else must work if he says no.
- A plain explanation first: what the camera is for, what is saved and where.
- A short guided session: look straight ahead, turn a little each way, and with and without glasses if he wears them. Then a quick test to show it worked.
- A way to redo it, switch it off or delete his face data later, from the customising screen.
- A clear sign whenever the camera is on.

Proposed rules:

- Recognise him on the device. Don't send pictures or face data to an online service.
- Save only the face measurements, not the photos. Keep them private and outside this project.
- Only learn the face of someone who has agreed. Don't save or identify visitors.
- Use it for greetings and to decide when to show private things. Don't accept it as approval to send, delete or pay for anything, because a photo may fool an ordinary camera.

Still to decide:

- What Winston does when he recognises Craige, and when he sees someone else
- Whether the camera plugs into the Pi or the PC. The Pi is the natural place, as it sits on his desk.
- Which camera and which recognition software. Check its licence and its speed on the Pi.
- Where the camera goes in the casing, and whether it has a cover he can close

### 5. Winston uses an online AI

**Status:** decided 7 December 2026. Not connected, and the walkthrough doesn't mention it yet.

An online AI will work out what Craige is asking for and choose the tool. The private roadmap names OpenAI.

Tell him in plain words, before he first talks to Winston:

- What he asks goes to the AI company, with any document or email text needed to answer.
- His whole PC and mailbox are not sent.
- His face data and camera pictures are not sent.
- Without internet, Winston can't understand new requests. Winston should say so, and his to-do list should still open.

Still to decide:

- Whose account it is, who pays, and a monthly spending limit
- Any folders, people or subjects that must never be sent
- How long the provider keeps what it receives. Check its current terms before using real documents.

### 6. Teaching him to tap

**Status:** the Pi recognises the rhythm and sends one durable event for the recognised gesture. The page
uses the real pad while the Windows worker is connected; otherwise it clearly labels the picture as a preview.

1. **Tap the raspberry once.** Nathan's photo of the Pi, with a ring round the raspberry. The next page opens when the tap is felt. He can skip it.
2. **Choose what each tap does.**
3. **Practise.** Winston says what he would do. Nothing runs.

| Tap | Starts as | Tool |
| --- | --- | --- |
| One tap | Open Winston to talk | `show_winston` |
| Two taps | Select part of my screen | `select_screen` |
| Three taps | Nothing | none |
| Press and hold | Nothing | none |

Welcome offers only actions this build can execute directly. Old saved action IDs remain visible as
unavailable; they are never translated to a different tool.

Rules:

- A tap chooses a tool. It is never a yes: tools that ask first still ask.
- While Winston is speaking, any touch stops him.
- During the tutorial, recognised taps are acknowledged as practice feedback and run nothing. The page
  refreshes the temporary practice lease and the worker expires it after five minutes without a heartbeat.

He chooses what each tap does, on this page, in Settings or by telling Winston ("two taps should make you quiet").
Until 23 December 2026 the four were fixed and a choice was ignored. The PC's authoritative mapping is
`touch_shortcuts` in its per-user `config.json`; anything unknown falls back to Nathan's default for that tap. The worker snapshots
the effective action into a durable desktop request before acknowledging the Pi event, so a replay or a
later preference change cannot execute a second action.

Still to decide:

- Whether screenshots may go to the online AI. The current rule is no.
- Whether the tap timing suits him: up to half a second between taps, and 0.8 seconds for a hold. Try it on the real sensor.
- Where he taps once the Pi is inside the printed casing.

### 7. Connecting the toolbox

**Status:** the browser keeps a local draft and, when opened by Winston, sends the Finish action to the
local authenticated worker API. Tap choices can later be reopened from **Touch shortcuts → Change…**
without repeating the tutorial.

The page calls these names. Until one is connected, the walkthrough carries on without it.

| Name | When | What to connect |
| --- | --- | --- |
| `voice.preview` | He picks a voice | The voice library says one line |
| `settings.save` | He presses Save changes / Finish | The Windows worker atomically saves his settings and mapping |
| `touch.practice` | The tap pages open or close | The worker routes recognised events to page feedback only |

For each tap the Pi reports, call `Toolbox.touch("touch_pressed")` with the event's name.

The settings hold his name, voice, personality and allowed tools. `touch_shortcuts` is the single
authoritative mapping for runtime dispatch.

The settings say what he allows, not what is ready. The Pi must still offer the AI only tools that are built.

## To add

Nothing else yet.
