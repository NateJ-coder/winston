# Welcome: handoff for wiring the runtime

The first-run Welcome is `welcome.html`. The old long walkthrough (toolbox, taps, casing, moved files and desk times) is now `personalise.html`, the "make Winston yours" screen. It can be revisited at any time and never marks Welcome complete. `welcome.html?shortcuts` still forwards to the tap settings.

## Sequence

1. **Welcome.** Winston's arch, "Welcome to Winston" and one Continue (Enter works). Only the light behind the arch moves. The camera and microphone are off.
2. **Voice and personality.** Proper butler, Friendly, or Short and to the point. Each has the same example line. "Use these preferences" saves progress, then shows "One moment…" until the save and the voice warm-up finish (at most 4.5 s).
3. **Introduction.** The greeting for the chosen style, using the name from setup. If there's no name, Winston doesn't guess one. Then "Would you like me to recognise you…?" with **Open camera preview** or **Skip for now**.
4. **Face** (only if the camera runtime exists). Private-link explanation → live preview → **Learn my face** (one enrolment) → one fresh verification → "I recognise you."
5. **Voice recognition.** Offered only when a speaker-verification backend exists. Otherwise there's an explanation and one Continue.
6. **Microsoft 365.** The existing `[data-m365]` component, unchanged, inside a paper panel. Narration names the capabilities that are ticked. Winston is quiet during sign-in, then speaks one line about the real result.
7. **Finish.** A summary: style, face, voice, Microsoft 365, taps, privacy and desk. Finish → `welcome-finish` → Today (`/Desk/index.html`). "Personalise more" opens `personalise.html`.

Captions, Mute and "Skip line" (or Escape) are always available. No button waits for narration.

## Live today

| Piece | Where |
| --- | --- |
| Progress and resume | `welcome-progress` (new, `server.py`). Stores `welcome_progress.stage` and merges `name`, `voice`, `personality` and `choices` into `welcome_settings`. It never touches taps, camera consent, the camera revision or completion. |
| Completion | `welcome-finish` (new). Calls `cfg.save_welcome(..., complete=True)`, keeps the current taps, and keeps camera checks on only if the face step saved a profile or they were already on. |
| Microsoft 365 | `m365.js` as it was, plus two small changes (below). Welcome runs read-only `microsoft365-verify` for each ticked capability after a successful sign-in, so it can say "Teams needs your administrator's approval". It never calls `microsoft365-connect` itself. |
| Fallbacks | Everything below is reported unavailable until `/api/status` says otherwise. Welcome then shows captions, a camera "set this up later in Setup", and one-click voice recognition. |

`m365.js` changes: polling continues while `working` is true. Before, it stopped after the first status, so Connect stayed disabled after a cancelled sign-in. It also dispatches a bubbling `m365:status` event with each status it renders. Hooks and markup are untouched.

## Runtime events Welcome needs (not built yet)

Report availability in `/api/status`:

```json
"welcome_runtime": {
  "voice":  { "say": true, "preview": true },
  "camera": { "preview": true, "preview_transport": "private_link" | "pi_screen", "enroll": true, "verify": true },
  "speaker_verification": false
}
```

Missing keys mean "not available". The camera preview is used only when `preview_transport` is one of the two values. Speaker verification also needs `camera.voiceprint` to be something other than `"not_installed"`.

| POST `/api/…` | Body | Reply | Notes |
| --- | --- | --- | --- |
| `voice-prepare` | `{voice, personality}` | anything | Warm the TTS. If it doesn't answer within 4 s, Welcome uses captions. |
| `voice-say` | `{text, voice, personality}` | when finished speaking | The timeout is about 140 ms per character (6 s minimum). On error or timeout, Welcome uses captions for the rest of the session. |
| `voice-stop` | `{}` | | Called on Mute, Skip line, step change and leaving the page. |
| `voice-preview` | `{text, voice, personality}` | when finished | The example line. On failure, the written line stays. |
| `camera-preview-start` | `{}` | `{url}` (same origin; MJPEG or image) | `url` may be omitted for `pi_screen`. The CSP allows `self`, `data:` and `blob:` images. |
| `camera-preview-state` | `{}` | `{active, faces, exclusive}` | Polled every 500 ms. `faces` must come from the Pi detector; "Face in view" shows only when it's 1. If `exclusive` is true or `active` is false, Welcome closes the preview. |
| `camera-preview-stop` | `{}` | | Called on Skip, Back, leaving the step, hiding the page, `pagehide`, and before enrol or verify. Must be idempotent. |
| `face-enroll` | `{consent: true, purpose: "enrollment"}` | the Pi verifier's JSON (`status`) | `verify.py enroll_once`. `status: "match"` means the profile was saved. Welcome calls this once; Retry after success only verifies. |
| `face-verify` | `{purpose: "authorized_retest"}` | `{status}` | `verify_once`. "I recognise you" appears only for `match`. |
| `speaker-enroll` | `{consent: true}` | `{status: "enrolled"}` | Only if a local backend exists. The page records no audio. |

The statuses `multiple_faces`, `no_face`, `inconclusive`, `no_match`, `not_enrolled` and `camera_unavailable` each map to one instruction, with Retry and Skip (`welcome-flow.js`).

### Privacy notes for whoever builds the preview

- The copy for `private_link` says the picture travels from the Pi to this PC over a private, encrypted link between the two, isn't recorded or saved, and nothing goes online. Build it to match that (for example, over the pinned SSH connection), or change the copy.
- The device key's `authorized_keys` line uses `restrict`, which disables port forwarding. A tunnel would need `permitopen` scoped to the preview port, or the job gate would have to relay frames.
- `pi/briefing_arrival/preview.py` doesn't check camera consent and has no face detector. The preview service needs both, or the detector count must come from somewhere else.
- A face or voice match never authorises email or any sensitive action. Welcome says so, and nothing it saves changes approvals.

## Preview fixtures (not live)

`welcome-fixture.js` loads only with `?fixture=all|none|cancel|twofaces` and when no real Winston token is present. It answers `/api/*` in the browser; no camera, voice or Microsoft call is made. Add `&reset` to start again. Serve `desk/` with `python -m http.server 8124 --bind 127.0.0.1 --directory desk` and open `/Welcome%20UI/welcome.html?fixture=all&reset`. The fixture records `violations` (enrolment while the preview is open, a second enrolment) in `WelcomeFixture.state`.

## Known gaps

- `m365.js` redraws its capability checkboxes on every status poll, so ticks reset while a sign-in is pending. Welcome captures the ticked capabilities at the moment Connect is clicked. The component's status line also says "connections are saved on this PC" for an account that is disconnected.
- After Welcome verifies capabilities, the component's "N verified" count updates only on its next render.
- The "Today" redirect in `desk/index.html` drops `?fixture`, so reopen fixture runs with the parameter.
- Reduced motion was checked against the loaded CSS rules, not by emulating the media query in a browser.

## Tests

- `python run_tests.py` includes `Winston/tests/test_welcome_flow.py` (10 checks).
- `node --test "desk/Welcome UI/welcome-flow.test.js"` (6 tests).
- Screenshots: `screenshots/` (fixture runs at 1280×720 and 1440×900).
