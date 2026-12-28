# Launch day, 28 December 2026: what went wrong and where it stands

Build one went onto his dad's PC at 14:09 (`4cc3dac`), build one-b at about 18:00 (`f7979e4`).
This is every bug and gap found that day. "Real hardware" means it passes its tests here but has
not been seen working on the Pi or his dad's PC.

| # | What was seen | Cause | Status |
|---|---|---|---|
| 1 | Welcome ran off the right edge of his screen | `.surface` kept `--u` at no less than `0.0625rem`, too big on a scaled display | Fixed, `1c41c64` (hot-patched on his PC the same afternoon) |
| 2 | Taps did nothing after install | A face result of "no" from the Pi was turned into a silent `touch_noop`, even when camera checks were never asked for | Fixed, `60f9aba`. Real hardware: taps seen working at 18:10 |
| 3 | "Mic not available" on every tap | Not heat and not the Pi. A meeting question from an accidental press-and-hold sat unanswered inside Settings, and the tap path skips the desk microphones while one is pending | Fixed, `f7979e4`: the question expires after a minute, sits at the top, and a refused tap says why. Press-and-hold takes 2.5 s in build two |
| 4 | Welcome's voice step disappeared | The Pi did not answer with the voice list in time and the step hid itself | Fixed, `5ad92c3`: says so, offers Try again |
| 5 | Welcome's face step ("You must be Craige") was gone | The engine was proven on the webcam on 7 Dec, but nothing joined Welcome on the PC to it, and no installer put it on the Pi | Fixed, `89015e7`. Pi tester says "Camera for Welcome: ready". Real hardware: the step itself not yet run by a person |
| 6 | Microsoft sign-in failed, AADSTS500113 | No redirect address on the app registration | Fixed in Entra by hand (`http://localhost`), not code |
| 7 | "I can only draft or send" when asked to read an email | No tool to read mail existed | Fixed, `a387315` (email and calendar reading, meeting links). Real hardware: needs his tick and a fresh consent |
| 8 | The six voices could not be made | ElevenLabs only makes voices by API on a paid plan; the refusal's own words were hidden | Reason shown, `e6a055c`; plan upgraded by Nate |
| 9 | Winston went silent after two long answers | Our own cap of 5000 characters a day was used up; nothing else speaks | Build two: Piper, a British woman's voice that runs on the desk unit, stands in and says who she is once a day; one note on his PC; one WhatsApp to Nate. Real hardware: Piper's install on the Pi is untried |
| 10 | The first word he speaks is clipped | The Bluetooth speaker dozes and wakes late | Build two: 400 ms of quiet before he speaks. Real hardware |
| 11 | "I don't have access to your screen" by voice; lookups by voice never open the Lookup page | The dialogue on the Pi had no screen tool and no way to open a page on the PC | Build two: `look_at_screen` (one look, after his yes, and only with the setting on) and the Lookup page opens beside a spoken answer. Real hardware |
| 12 | Settings showed a card for the PC's own microphone | Left over from before the desk microphones | Fixed, `f7979e4` ("My microphones"). A listening test on that card is still to do |
| 13 | No way to hear a voice in Settings | No button | Fixed, `f7979e4` (Listen) |
| 14 | No logs reach Nate | Nothing collects them | Build two: a Report folder on his PC and `Get Winston's report.cmd` on Nate's laptop. Nothing of his in it; his choices only with his tick |
| 15 | His dad's PC is "out of sync" on Tailscale and cannot be seen from Nate's laptop | Unknown; Bitdefender's web scanning suspected | Parked. Not code |
| 16 | craig@stsec.co refused by Microsoft; fuzio.co.za cannot sign in | stsec.co is Proton Mail; fuzio.co.za is a cPanel mailbox at Domains.co.za. Neither is Microsoft | Not built yet. Next |
| 17 | A meeting question appeared by itself | Press-and-hold fires on any long touch, such as moving the unit | Build two: a hold now takes 2.5 s, and the meeting question it asks expires by itself |
| 18 | "Too hot" warning at 60 C | A Pi 5 runs at 50 to 60 C under load and only slows itself at 80 C; the flag was left over from before the fan was freed | Build two: the tester says "normal" below 65 C |

Also in build two: Winston rests when nobody has needed him for the time chosen in Settings (microphones closed, nothing listened to
or sent), one touch on his case wakes him and does nothing else, his PC says so once, and his window shows him having tea. WhatsApp
still reaches him while he rests. After a power cut he starts awake. Notes to Nate (a limit reached, a fault, "tell Nate ...") use
wording sent to WhatsApp for approval on 28 December when Nate has not written for a day. Whether WhatsApp has approved
it is not known to the code: each note tries it once, and a note it fails for is kept and goes as plain words the next time
Nate writes to Winston. Build two-b adds: a "Listen to me now" test for the microphones on the desk, the face check at a
waking touch when the camera check is on, a line under For Nate for the number his alerts go to, and typed questions in Ask
Winston going to the same conversation as spoken ones.

Not bugs, but found the same day: Winston runs on Nate's own Anthropic key; reading an email sends its text to
Anthropic and what is spoken to ElevenLabs, and his dad is to be told so plainly.

## Is everything reachable, however he asks

Checked by `Winston/tests/test_callable_matrix.py`, which compares the dialogue's tools on the desk unit with the jobs the PC has code
for, the Ask box's own sentences and what a tap can be set to. "yes" means the request has a real place to go. Anything else says
where it is done instead.

| What | Aloud at the desk | WhatsApp | Typed in the Ask box | A tap |
|---|---|---|---|---|
| Read an email | yes | yes | handed to the same conversation | not a tap |
| Draft or send an email | yes | yes | yes | not a tap |
| Send the draft he has | yes | yes | handed to the same conversation | not a tap |
| Read the calendar | yes | yes | handed to the same conversation | not a tap |
| Open a meeting link | yes | yes | handed to the same conversation | not a tap |
| Look something up, spoken | yes | yes | handed to the same conversation | not a tap |
| Lookup page on his screen | yes (new) | yes | yes | not a tap |
| Look at his screen | yes (new) | yes (new) | yes | yes |
| Show me where | yes | yes | yes | not a tap |
| Find a file | yes | yes | handed to the same conversation | not a tap |
| Print a document | yes | yes | handed to the same conversation | not a tap |
| Check the PC | yes | yes | handed to the same conversation | not a tap |
| Change how Winston behaves | yes | yes | yes | not a tap |
| Open a setting | yes | yes | yes | not a tap |
| Microphones on or off | "be quiet" aloud; a tap or the box opens them | same | yes | yes |
| Open Today | a window on his PC | a window on his PC | yes | yes |
| Quiet | yes | yes | yes | yes |
| Stop what he is doing | "stop" is heard before the dialogue | same | yes | yes |
| Meeting recording question | asked on his PC | asked on his PC | yes | yes |
| A tool made in the workshop | yes | yes | handed to the same conversation | not a tap |
| Anything else (the fallback) | yes | yes | handed to the same conversation | not a tap |
| His signature | Settings only: needs his own hands | same | same | not a tap |
| Teach his face | Settings only: needs his own hands | same | same | not a tap |
| Choose or hear a voice | yes | yes | handed to the same conversation | not a tap |

The Ask box knows its own short commands and, from build two-b, hands everything else to the same conversation as a spoken
question when the desk unit is connected; the answer comes up on his screen and is said aloud. When the desk unit can't be
reached it offers to look the question up, put it on his list or look for a file.

Pop-up cards, all of them. Winston's own, in one style, in the corner chosen in Settings: working, waiting for his OK, done,
stopped, a problem, his spoken words, a notice, choosing part of the screen, watching, the microphone tag ("Mic on", "Mic off"),
the box drawn round something he is shown, and the "Winston is asleep" page in his window. Windows' own style appears in three
places only: a Windows notification instead of a card while a full-screen program or a presentation is in front, or while
Winston is looking at the screen (build two-b makes that one say "Mic on" or "Mic off" too, where it said "Active" or
"Inactive"); and two Windows message boxes, "Quit Winston?" and "Winston is already running but did not respond".

Build two-c adds his other mailboxes. Under "Email and calendar" in Settings, "Add a mailbox" takes the fuzio.co.za mailbox
(cp65.domains.co.za, ports 993 and 465, both editable) or Proton Mail through the Bridge on this PC (127.0.0.1, ports 1143 and
1025, the Bridge's own password, and only the certificate the Bridge exported). He types the password; Windows locks it to his
account in a file of its own, and removing the mailbox deletes it. Each mailbox has its own "Winston may read this" tick, off
for Proton until he ticks it, and admin@fuzio.co.za says plainly that it is shared. "Read my fuzio mail" then reads it the
same way as his Microsoft mailbox: unread stays unread, and other people's words are read to him once and kept nowhere.
Not in two-c: sending from these mailboxes (the code that sends is written and tested against a made-up server, but nothing
calls it yet, so Winston cannot send from them), adding a mailbox in Welcome, and reading a whole thread there. None of it has
met the real servers. Scheduled requests, creating a meeting and signing a PDF are for another day.

Build two-c also has "Check his PC.cmd" (send_to_pc.py --check). The Winston running on his dad's PC checks himself and the
laptop shows the answer: the build, whether the desk unit is connected, by which route and whether it answered just now, the
desk microphones, the voice and Piper, and for each thing he can be asked for "ready" or "NOT READY" with the reason and the
setting. It changes nothing, does nothing, reads no email, calendar or screen, and prints no address, number or name. It
cannot see the desk unit's version or the WhatsApp route; "2 Test the Pi" covers those. It needs build two-c on his PC.

Build three adds signing a PDF. He says "sign" and names the document himself; Winston finds it, checks that it may be signed
(not password-protected, not already digitally signed or certified, and not a document that asks for ink or a certified
signature), works out the place from the PDF's own signature field or the words "Signature", "Signed" or "Sign here", and
opens it on his PC with the place in a box. Nothing is signed until he presses "Sign here" there and gives Windows his
fingerprint, asked afresh every time. He can click another place, turn the page, tick a date, or say no. The picture of his
signature goes on a copy saved beside the original as "<name> (signed).pdf"; the original is only read, and the copy is not
sent anywhere. It is a picture, not a digital certificate, and Winston says so. It needs Windows Hello on his PC and a
signature saved in Welcome. Not yet proven on his PC with a real fingerprint reader or a real document.
