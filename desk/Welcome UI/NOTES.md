# Welcome and the tap pages

## Files

| File | What it holds |
| --- | --- |
| `welcome.html`, `welcome.css`, `welcome.js` | The first-run Welcome. Settings can start it again |
| `welcome-flow.js` | What Welcome says, outcomes and resume rules. Tested by `welcome-flow.test.js` |
| `welcome-runtime.js` | Welcome's only calls to Winston. A part he doesn't report is skipped, or shown as captions |
| `welcome-fixture.js` | Previews only (`?fixture=all`, `none`, `cancel` or `twofaces`, and `&reset` to start over). Never used over a real Winston |
| `facemesh.js` | The points over his face while Winston learns it |
| `m365.js`, `microphone.js` | The Microsoft and microphone panels. Settings uses the same ones |
| `taps.html`, `taps.js`, `taps-link.js` | What each tap does, and practising. Opened from Settings, "Tapping my head", "Try them" |
| `toolbox.js` | The words both pages share: the three manners and the tap choices |
| `lid-logo.webp` | The Fuzio mark on the lid he taps on screen while the real sensor isn't connected |

To preview: `python -m http.server 8124 --bind 127.0.0.1 --directory desk`, then `/Welcome%20UI/welcome.html?fixture=all&reset`.

## Welcome

Five steps: his manner and voice; getting to know him (face, then voice); Microsoft 365 and draft or send; the first things
on his list; "Just let Nate know". Then a summary, and Today.

- Any step can be skipped, a step that isn't possible yet isn't shown, and it carries on where he stopped.
- The camera opens only from his own click, and closes on Skip, Back or leaving the page. Opening it never saves his face.
- Winston is quiet during the Microsoft sign-in, then says one line about what really happened.
- Only Finish marks Welcome done.
- His face and voice are never enough to send, delete or pay for anything.

## Taps

He can choose here, in Settings, or by telling Winston. `touch_shortcuts` in his `config.json` decides, and anything unknown
falls back to the default. While he practises, taps run nothing. Winston ends practice by himself after five minutes without
word from the page. A tap chooses something to do. It is never a yes.

## Removed on 28 December 2026

The longer "Make Winston yours" pages, the casing sketch and the old home screen. Settings covers the first. The casing will
come back as designs that have really been made: see "Casings he can choose" in `docs/PROSPECTIVE-PROJECTS.md`.
The old files are in Git before that date.
