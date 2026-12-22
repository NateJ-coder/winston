# Getting Winston onto his dad's PC

Checked just after midnight on 23 December 2026, on Nathan's laptop, with the Pi off.

## Ready

- All tests pass from the source.
- A build from an empty folder starts, and `tools/check_build.py` passes: pages, tasks, searches, the Azores draft, the notebook, "Show me where", refusing work without an OK, quitting and restarting.
- The new version opens a profile made by the 7 December build and keeps the device identity, the folder and the finished work.
- Fixed on the way: `numpy` and `requests` were used but not on the install list. A build on a clean PC crashed at start. `test_requirements.py` now watches for that.

## Before it goes on his PC

1. `Winston\build.ps1`, then `tools\check_build.py`. The app in `Winston\App` is still the one from 7 December.
2. Quit the old Winston on his PC before replacing it, and keep the old folder until the new one has run for a day.
3. A Claude key made for that PC, with a spending limit. Without it, everything that asks Claude stays off and says so.
4. His Microsoft sign-in, by him.
5. One WeConnectU sign-in in Winston's own window, by him, then record the first routes.
6. In Settings, with him there: looking at the screen, letting Claude explain it, and learning his day. The first two and the last start off.

7. Show him Ctrl+Alt+Q (hush) and Ctrl+Alt+W (type to Winston), and let him go through Settings, How you like things. If Settings says another program uses the keys, pick others there.

## With the Pi on

See [PI-TEST-SESSION.md](PI-TEST-SESSION.md). First: do the microphones come back by themselves after a restart? Then the update, then WhatsApp.

## Not built yet

- Talking to Winston through the Pi's own microphones. They record, but nothing listens to them yet, and "Show me where" can't be asked for by voice.
- Speaking in the voice he chose. The Pi can play samples of its ElevenLabs voices, but nothing speaks new sentences yet. It would spend ElevenLabs credits, so agree a limit first.
- Corrections by voice or WhatsApp don't reach the notebook.
- Recording meetings.
- Websites other than WeConnectU.
