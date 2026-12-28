# Winston prospective projects

The [context-building brief](context-building/README.md) owns case history, evidence, preferences and current obligations. The capabilities below are future work or extensions of tested prototypes. Each row describes a usable outcome and how to recognize it.

| Capability | Outcome and proof |
| --- | --- |
| Document search and delivery | Extend the tested Pi-to-Windows search and retrieval-metadata path to deliver a selected file to its consumer. Verify the delivered bytes, handle a changed file, and disclose incomplete coverage. Add approved OneDrive and SharePoint sources. |
| File creation, revision and organization | Create a document, apply a requested edit or merge statements for specified years. Preserve sources, verify property, unit and years, and preview proposed filing moves with a reversible record. |
| Outlook and attachments | Resolve a recipient and any CCs, draft in the user's confirmed writing style, attach verified files, send under the applicable authorization and record the receipt. Test each operation independently, including a retry after an uncertain send. |
| WhatsApp commands and updates | Accept a request from the authorized handset, associate it with a case, ask a clarification and report progress and completion on the same job. A redelivered message produces one job. |
| WhatsApp Business conversation history (deferred) | Revisit using existing work conversations as case evidence after primary-source discovery. Confirm account eligibility, authorization and actual coverage first. |
| Away mode and urgency | Triage incoming emails and calls using the user's priorities. Handle routine items within delegated authority, message about significant items and call for urgent ones. Record the reason for each escalation. |
| Provider calls and booking | Use a Twilio number to call a provider, wait on hold, explain the issue as the user's assistant and arrange a consultation within agreed limits. Confirm the actual booking details before updating the calendar. |
| Calendar, tasks and briefing | Check availability, track commitments, surface deadlines and follow up on active cases. Cover reschedules, cancellations and work already completed outside Winston. |
| Desk voice and audio | The tested touch input initiates a conversation. Try a selected Windows laptop or webcam mic first, with a listening indicator and playback volume restored on stop or error. Evaluate the Pi I2S mic and Bluetooth speaker in the final case. |
| Screen selection and editing | A keypad shortcut opens a crosshair. Read the selected text or region using OCR where needed, discuss it and preview the precise edit before applying it. |
| Research and desk UI | Show the current draft, calendar or research view on the preferred display. Research results can include attributed images, videos and maps. Test the laptop alone and with its second monitor. |
| Onboarding and keypad | Offer voice, personality, priorities, display layout and shortcut choices on first use. Save preferences and reopen them by voice. Map talk, selection, calendar, research, draft and error reporting. Evaluate a keypad unlock separately from website sign-in. |
| Conversation and tool selection | Let the model interpret a request, select tested tools and explain results across desk and messaging channels. Test an ambiguous contact, a missing attachment and a failed send. |
| Deployment and maintenance | Develop on the maintainer laptop, run the assistant on the Pi and enroll the background worker on the user's PC. Verify startup, reconnection, authorized updates, rollback and an actionable fault report. |
| New capabilities | Record unmet requests with a reproducible example. A coding assistant can develop a candidate tool in the development workspace for testing and release. |

## Meeting assistant and remote maintenance pilot

Proposed for the sandbox after the approval and reconnect checks pass. Capture online meetings on the Windows PC where Craige joins the call. The Pi coordinates the session and links the reviewed outcome to the case.

| Capability | Acceptance check |
| --- | --- |
| Schedule a meeting | Show available times, attendees, duration and time zone. After Craige confirms the exact proposal, create or update one calendar event. A reconnect produces one invitation per attendee. |
| Live transcript and notes | Start and stop explicitly with participants aware of capture and any cloud processing. Test both sides of a headset call. Show live text, timestamp Craige’s bookmarks, and preserve gaps after disconnect. Only finalized transcript passages support follow-up actions. |
| Update tasks from decisions | Link a proposed change to the meeting timestamp and existing task. If Friday changes to Monday, show one proposed revision with owner and due date. An unclear owner stays unassigned. Craige can accept, edit or dismiss; replay creates no duplicate. |

First remote maintenance test: deploy a transcript importer and timestamped bookmark action to Nathan’s isolated Windows profile, using a fictional meeting transcript. Disconnect and reconnect, check the installed version and saved bookmark, then roll back the feature and verify ordinary Winston search still works. Record the outcome before adding live microphones, provider credentials or calendar writes.

## Casings he can choose

Nathan's idea, 28 December 2026, for after the launch. It replaces the casing sketch that used to be in Welcome.

Nathan designs and test-prints a few casings that work. He sends one, or a few, to Winston. Craige gets a notification on his PC, opens it, turns the real model round, picks from the colours Nathan can print, and sends his choice back.

| Part | What there is, and what is needed |
| --- | --- |
| The notification | The "I need you" card already opens Winston's window, and stays until he answers or presses Later. It needs one new kind: "Nate has something to show you". |
| The page | 3D already works offline in Winston's window. Needed: a page that shows a model Nathan sent and recolours its named parts. |
| Sending it | A small package: the model (GLB), a name, a sentence, and for each part the colours Nathan can really print. It must arrive on the Pi signed or over Nathan's own admin connection, hold data only, never a page or a script, and be size-limited and checked before it is shown. |
| His answer | Saved on his PC and passed to Nathan the way "Just let Nate know" is. It holds the casing, the colour of each part and an optional note. |

Rules: only designs that have been printed and fitted. Only colours that can be bought. Nothing is ordered or printed until Nathan confirms. "Later" is always there, and it never interrupts work.

The same page can then show him other things from Nathan, such as a choice between two designs.

## Reference workflow

### Proposed morning and evening briefing on arrival

The Pi starts a lightweight arrival listener at boot. With the user's opt-in, a USB webcam checks locally for the enrolled user seated at the desk. Enable, pause and remove enrollment from settings. A sustained match during the user's chosen morning or evening window makes a briefing eligible. Check the signed-in Windows worker and presentation display before offering. Keep raw camera frames transient. Offer manual start by voice or touch as well.

Speak a short invitation and wait. Acceptance starts narration and the corresponding Today presentation. “Not today” suppresses further automatic briefing invitations for that local date, including after restart. Silence returns Winston to idle. A manual request can start the briefing at any time. Afternoon or evening eligibility should also be checked when a window begins while the user is already seated.

In Welcome and later settings, show the current Windows display mode. Offer an explicit, reversible change from Duplicate to Extend, identify the screens visually, let the user choose the briefing screen, and preview placement. The Windows worker records the previous configuration before applying a change, reverts an unconfirmed preview on timeout and offers Restore previous layout. If the chosen screen is unavailable, offer voice-only or a window on request. Keep the user's active work window focused during automatic presentation.

Reuse Today's morning and evening scenes. Advance at narration boundaries with short transitions and support pause, repeat, skip, stop and reduced motion. Verify the invitation and suppression rules with simulated arrival before testing recognition, audio and both physical displays.

### Document delivery

A message asks for two years of a property's financials to be combined and sent to its owner. Resolve the property, years and recipient. Find and verify the source versions. Apply the agreed merge specification to a new file and check its contents. Draft the email, attach the verified output, send under the user's instruction, record the outcome and return a status update. Keep each operation callable on its own. Use fixtures to verify each tool and the sequence before allowing a model to choose it.

## One-time codes for staff (asked for 28 Dec 2026, not built)

Antonio, Zerilda, Nathan and others often ask Craige for a one-time code (OTP) that was sent to his email or phone. The idea:
a staff member sends Winston a WhatsApp, "Winston, I need the OTP for X", Winston finds the code in Craige's mail and passes it on.

A one-time code is the second lock on an account, so this needs more care than any other tool:

- Only people on a short list Craige sets, matched by their own WhatsApp number. Nobody else gets an answer at all.
- Craige says yes to each code, at first: Winston shows him who is asking and for what, and he answers with a tap or a word.
  Later he may allow some senders (say, the property system) to go through without asking; banks and payments never do.
- Never a code for a bank, a payment, a password reset on his own accounts, or anything Winston can't name the sender of.
- Winston passes on the code and what it is for, nothing else from the email. Codes older than ten minutes are not sent.
- Every code handed out is written in his record: who asked, what for, when, and that Craige agreed.
- A message that says it is from Antonio is not Antonio. The number decides, never the words.

Better still, where a service allows it: give each staff member their own sign-in, so no codes need passing around.

