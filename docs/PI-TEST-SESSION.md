# One session with the Pi on

Everything that needs Winston's Pi, in an order that wastes no time. Written 22 December 2026. The microphone part is done; see Results.

## Wiring

As worked out with Nate on 22 December. Use these pins in the code.

| Part | Its pin | Pi 5 pin | GPIO |
|---|---|---|---|
| Touch sensor | VCC | 1 (3.3 V) | |
| Touch sensor | GND | 6 | |
| Touch sensor | signal | 11 | 17, the line `winston_touch.py` reads |
| Both mics (INMP441), through a Y joint | VDD | 17 (3.3 V, never 5 V) | |
| Both mics | GND | 34 and 39 | |
| Both mics | SCK | 12 | 18 |
| Both mics | WS | 35 | 19 |
| Both mics | SD | 38 | 20 |
| Left mic | L/R | its own GND, on the solder stubs at the back | |
| Right mic | L/R | its own VDD, on the solder stubs at the back | |

The signal pin comes from the code, not from the conversation, so look at the wire before switching on. None of the pins clash.

## Before switching on (Nate)

1. Look for solder bridges between the header stubs, above all L/R to its neighbours.
2. With the Pi off, measure between pin 17 and pin 39. A beep means a short: don't switch on.
3. Turn on the PC app too, so WhatsApp tests have something to talk to.

## With the Pi on

1. **Reach it** (Claude). `ssh winston-admin`.
2. **Update it** (Nate types the Pi's password). `Update Winston Pi.cmd`. It undoes itself if WhatsApp or touch doesn't come back.
3. **Is there a Claude key?** (Nate, with sudo). `sudo ls /etc/winston/credentials.encrypted`. It should list `ANTHROPIC_API_KEY`. That key stays on the Pi; the PC gets one of its own, with its own spending limit.
4. **Switch the mics on** (Claude prepares it, Nate approves). Add `dtoverlay=googlevoicehat-soundcard` to `/boot/firmware/config.txt`, then restart.
5. **While it restarts and Nate checks the mics**, do the WhatsApp tests below.

### Mics (Nate talks, Claude reads the numbers)

- `arecord -l` shows the card and its number. Use that number for N.
- `arecord -D plughw:N -c2 -r 48000 -f S32_LE -d 10 test.wav`. Tap the left mic, then the right one, then speak from where his dad sits.
- Each tap must be loudest on its own side. Both the same: an L/R jumper is off. One side silent: that mic's SD or VDD. All silent: SCK or WS.
- Then tap the touch pad, to see that it still works with the mics running.

### WhatsApp

Jobs are only taken from the operator's number (his dad's). Nate's number gets status replies.

1. From Nate's phone: "status". A reply within seconds.
2. From his dad's phone, with his dad there: a file search, for example "find the Azores levy statement 2022". The answer arrives whole.
3. Close the PC app and ask again. The reply says the PC is off.
4. Open it again. The waiting request finishes once, not twice.
5. "Cancel" on a request that is waiting.
6. Restart the Pi and send "status" again.

### Preferences

- In Settings, change his manner to "Concise and direct". Within a minute the next WhatsApp answer sounds like it. `preferences/<device>.json` in the jobs folder shows it arrived.
- From his dad's phone: "I don't like your cards there, move them to the right". The next card on the PC is on the right, and WhatsApp says what changed.
- Set two taps to "Be quiet, or talk again" and tap twice.

### Together

- Ask by WhatsApp for something that needs an OK. The card shows bottom right on the PC.
- Tap Winston's head during a task. It stops at the next step.

Write what happened next to each line, and move faults to FEATURE-HANDOFFS.md.

## Results

22 December, 23:36, mics on the bench, music off:

- `dtoverlay=googlevoicehat-soundcard` is in `/boot/firmware/config.txt` under `[all]`, with a backup beside it (`config.txt.before-mics-20261222-233615`). The driver was loaded by hand for the test; a restart hasn't been tried yet.
- Both mics work, on card `sndrpigooglevoi`. The one with L/R to GND is the left channel (taps 6 to 21 dB louder there), the one with L/R to VDD is the right channel (10 to 31 dB).
- They match within about 1 dB when he talks. Speech at an arm's length is about 10 dB above the quiet room, so the voice code needs gain.
- There is a strong slow rumble below 200 Hz. Filter it out (high-pass at 100 to 200 Hz) before listening for speech.
- Wire colours: green SCK, white 3.3 V, grey GND, purple WS, blue SD.
- `ANTHROPIC_API_KEY`, `ELEVENLABS_API_KEY` and the Twilio secrets are in the Pi's encrypted store. None was tested. The touch sensor was not connected.
