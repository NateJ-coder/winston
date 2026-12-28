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

## The lines he reads aloud

The eight lines in `welcome-flow.js` do two jobs. They teach Winston his voice, and each is a hearing test: Winston compares
what he read with what Whisper wrote and keeps the words that went wrong, so Claude is told "X was heard as Y" when he talks
at the desk. Nothing retrains Whisper. So a line is only useful if it holds words he will really say, built on the sounds
South African English is misheard on. Well-known tongue twisters are out: Whisper knows them by heart and writes them
correctly however they sounded, so they show nothing.

| Line | What it tests |
|---|---|
| Zerilda, geyser, Genesis, unit twelve | names; "geyser" said "geezer"; "twelve" before an L |
| Sixty tenants sent their rent... six bills... pending | the short e and i: sent/rent/tenants/pending against six/sixty/bills ("pen" heard as "pin", "bill" as "bell") |
| Sign the file by five on Friday... house... about nine thousand... out | "five" and "nine" said flat ("faav", "naan"); "house", "about", "out" said flat |
| Park the bakkie in the garden... owner... total... burst pipe | "park" and "garden" said far back ("pork", "Gordon"); "total" heard as "turtle"; "burst"; an SA word |
| Tuesday the twelfth, the pool, the roof and the stairs are all due for repair | "Tuesday" and "due" said "Choosday" and "Jew"; pool/roof; "stairs" and "repair" |
| thirteen, thirty, fifteen and fifty... four thousand five hundred rand | -teen against -ty, the worst number mix-up; rand amounts |
| Antonio, Sulize, Azores, levy statement, Friday | names and office words |
| Mpho, Obekeng, meters, Phanda Lodge, Vista Del Monte | names an English model has never met |

Where this comes from: AfriSpeech-MultiBench (2025) measured Whisper large-v3 getting about one word in five wrong on South
African speakers, and about seven names in ten wrong on African names; numbers were the next weakest. The sounds are from
Lanham's description of South African English in the Dictionary of South African English and the phonology literature.
Numbers are compared as digits (`plain` in `pi/winston_voiceid.py`), so "unit 12" for "unit twelve" is not counted as
wrong. Each line stays under about 16 words, because Winston listens for 9 seconds at most. `pi/bench.py` (the Pi tester)
uses five of the same lines.

## Added 28 December 2026

- **Anything I should know?** (`about`, after his day). Four lines say how Winston works to begin with; a box takes his own words
  (at most 1200 characters). They are saved with his other choices, shown in Settings under "In your words", and given to Claude on
  the PC, at the desk and on WhatsApp as his wishes about manner and attention. They can't unlock anything.
- **A voice he describes** (in the manner step). He types what he would like; Claude writes one description from those words alone
  (never naming a real person or character); the desk unit asks ElevenLabs for samples; they appear at the end of the voice list.
  Only the one he has chosen when he continues is kept as a voice. Three tries a day. The six ready-made voices are made once on the
  desk unit from the Pi tester (option v), and are the list he starts with. The key never leaves the talking program on the Pi.
- **Sign here, once** (`signature`, before "If something goes wrong"). Up to three tries on the pen pad, he keeps one. The picture
  goes to this PC only and is locked by Windows to his account (`Winston/winston/signature.py`). It comes out only straight after a
  fresh Windows Hello check. Putting it on a document is not built yet. Settings shows it and can delete it.

