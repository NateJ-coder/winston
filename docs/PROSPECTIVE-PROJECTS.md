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

## Reference workflow

A message asks for two years of a property's financials to be combined and sent to its owner. Resolve the property, years and recipient. Find and verify the source versions. Apply the agreed merge specification to a new file and check its contents. Draft the email, attach the verified output, send under the user's instruction, record the outcome and return a status update. Keep each operation callable on its own. Use fixtures to verify each tool and the sequence before allowing a model to choose it.
