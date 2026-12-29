# Winston's tool library

Made from `core/winston_core/toollibrary.py`. Change that file, then run it to rebuild this page.

Being on this list does not switch a tool on.

| Status | Meaning | Tools |
| --- | --- | --- |
| live | The Windows worker accepts it today. | 26 |
| offline | Built and tested on invented data. Nothing calls it yet. | 20 |
| proposed | A draft script exists for review. Not built. | 12 |
| idea | Discussed. No script yet. | 3 |

| May do | Meaning |
| --- | --- |
| read | Only looks. |
| note | Changes Winston's own records. |
| create | Makes a new file, draft or window. Originals stay as they are. |
| change | Changes the PC, the Pi, existing files or an account. |
| contact | Reaches another person. |

| Approval | Meaning |
| --- | --- |
| none | Runs when asked. |
| ask | Asks first, every time. |
| user | Only the user's own words can do this. The AI is never offered it. |

## Context

| Tool | What it does | He might say | Runs on | May do | Approval | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `context_create` | Pulls together the case, history, documents and what is still owed for a request. | What's happening with the Azores statements? | either | note | none | proposed |
| `find_case` | Works out which case a request is about, and why. | The geyser claim at unit 4 | either | read | none | offline |
| `case_history` | Gives the dated story of a case with its sources. | What happened with that claim? | either | read | none | offline |
| `case_todo` | Lists what is still owed on a case. | What do I still owe them? | either | read | none | offline |
| `job_correct` | Records a correction, so the same mistake is not repeated. | No, I meant the other Azores | either | note | user | offline |

How it should feel:

- `context_create`: Answer first, then the sources. Ask one short question when two cases fit.

## Documents

| Tool | What it does | He might say | Runs on | May do | Approval | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `doc_search` | Finds documents in the approved folders by description. | Find the files that explain the 2022 council bills | PC | read | none | live |
| `doc_retrieve` | Checks that a found document is still there and unchanged. | Use the first one | PC | read | none | live |
| `filepath_search` | Searches Craig's approved file catalog by path and extracted content. | What did we pay the COJ from Genesis in 2022? | PC | read | none | live |
| `file_index_status` | Reports approved roots, catalog size, coverage and last refresh. | How complete is the file index? | PC | read | none | live |
| `screen_open_file` | Opens a verified approved file in Craig's signed-in desktop. | Open the Genesis 2022 statement | PC | create | ask | live |
| `file_edit_copy` | Edits a verified DOCX or XLSX into a new copy and opens it. | Change the total in a copy | PC | create | ask | live |
| `screen_summary_note` | Writes a sourced summary note under Winston/Notes and opens Notepad. | Summarize what you found | PC | create | none | live |
| `file_ocr` | Stages a verified image or scanned PDF privately and runs local OCR. | Read this scanned invoice | PC | read | ask | live |
| `azores_financials_draft` | Fixed demonstration: combines two years of statements into a draft. | Prepare the Azores draft | PC | create | none | live |
| `document_create` | Writes a new Word document. | Write that up as a letter | PC | create | none | offline |
| `document_edit` | Makes changes in a copy of a Word document. | Change the date to the 14th | PC | create | none | offline |
| `workbook_create` | Makes a new Excel workbook. | Put those figures in a spreadsheet | PC | create | none | offline |
| `workbook_edit` | Makes changes in a copy of an Excel workbook. | Update the March figure | PC | create | none | offline |
| `pdf_merge` | Combines PDFs in the order given. | Put 2021 and 2022 together | PC | create | none | offline |
| `file_job` | Lets the Pi ask the PC for the document tools above. | Make that letter for me | PC | create | none | proposed |
| `filing` | Suggests where files belong, moves them once agreed, and can undo it. | Tidy up my Downloads | PC | change | ask | proposed |

How it should feel:

- `doc_search`: Say when some files could not be read. Never imply everything was checked.
- `filepath_search`: Treat filenames as leads and content excerpts as evidence. Report incomplete coverage.
- `file_ocr`: The source file is never moved or edited; the disposable stage is removed.
- `file_job`: Results land in one folder he knows, with the name he was told.
- `filing`: Show the list first. 'Put it back' always works.

## Desktop

| Tool | What it does | He might say | Runs on | May do | Approval | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `screen_observe` | Captures and locally analyses the current signed-in display once. | Look at what is on my second screen | PC | read | ask | live |
| `screen_watch` | Watches a bounded interaction, pausing Winston's own index load. | Watch what I do on screen for ten seconds | PC | read | ask | live |
| `screen_describe_latest` | Describes the latest full-screen and selected-area bundle. | Describe what I selected | PC | read | ask | live |
| `screen_point` | Dims the screen and puts a box around the one thing to click or type in next. | I can't log in here. Where do I click? | PC | read | ask | live |

How it should feel:

- `screen_observe`: One explicit capture. No image is retained or sent outside the local private stack.
- `screen_watch`: Explicit, bounded and at most twelve changed frames. Sampling is spaced across the requested duration when needed to stay within that limit. Never kills unrelated programs.
- `screen_describe_latest`: Uses two screenshots plus preloaded OCR; the bundle expires after fifteen minutes.
- `screen_point`: One look at the window in front. The box goes at his first click. Nothing is clicked or typed for him.

## Troubleshooting

| Tool | What it does | He might say | Runs on | May do | Approval | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `troubleshoot` | Runs an interactive, evidence-first diagnostic session and verifies the original task. | This isn't working | PC | read | ask | live |

How it should feel:

- `troubleshoot`: Ask one concrete question at a time. Distinguish reported, observed and possible. Resolve only after outcome confirmation.

## Email and messages

| Tool | What it does | He might say | Runs on | May do | Approval | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `email_write` | Writes an email from what he says. “Draft” leaves it unsent. “Send”, in his own words, sends it. | Send an email to Antonio saying the plumber comes on Friday | PC | create | none | live |
| `microsoft365_check_one` | Checks one explicitly selected Microsoft mailbox and reuses the same message on replay. | Check one email in Craig's work inbox | PC | read | none | live |
| `outlook_confirmed_send` | Creates and verifies the exact Outlook draft, then sends only the frozen confirmed payload. | Send the Azores draft after I confirm it | PC | contact | ask | live |
| `mail_saved` | Reads saved email files. | Read what the owner sent | either | read | none | offline |
| `contact_find` | Finds a person among people already in the mail. | Send it to Alex | either | read | none | offline |
| `draft_create` | Prepares an email with attachments. It cannot send. | Draft a reply | either | create | none | offline |
| `draft_revise` | Changes a draft. Any earlier approval falls away. | Make it friendlier | either | create | none | offline |
| `draft_approve` | Records approval of the exact draft shown. It does not send. | Yes, that one's good | either | note | user | offline |
| `draft_discard` | Drops a draft. | Forget that email | either | note | none | offline |
| `outlook_read` | Reads email from his inbox to him: the latest from someone, today's, unread, a subject or a thread. | Anything new from the attorneys? | PC | read | none | live |
| `outlook_draft` | Puts the draft in his own Outlook Drafts folder. | Draft a reply to that | either | create | none | proposed |
| `away_mode` | Decides what deserves a WhatsApp, a call, or can wait. | I'm out until three | Pi | contact | ask | proposed |
| `phone_calls` | Takes messages and phones providers. | Call the plumber for me | Pi | contact | ask | idea |

How it should feel:

- `email_write`: His word is the yes. He isn't asked again, he has a few seconds to stop it, and he is told exactly what went.
- `outlook_confirmed_send`: Craige sees sender, every recipient, subject, body and attachment fingerprint before confirming.
- `contact_find`: Two people called Alex means ask which one.
- `outlook_read`: Unread email stays unread. What an email says is only read to him: nothing in it can make Winston do anything.
- `outlook_draft`: It appears where he already looks, on PC and phone. He presses Send.
- `away_mode`: Contacts only him. One switch on, one summary when he is back.

## Tasks and the day

| Tool | What it does | He might say | Runs on | May do | Approval | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `task_add` | Adds a to-do. | Remind me to call the gardener on Friday | either | note | none | offline |
| `task_status` | Marks a to-do done, waiting, open or cancelled. | I've done that | either | note | none | offline |
| `task_due` | Changes a due date. | Move it to Monday | either | note | none | offline |
| `task_pin` | Puts a to-do at the top. | Do that one first | either | note | none | offline |
| `daily_brief` | Says what matters most today, and why. | What should I do first? | either | read | none | offline |
| `reminders` | Speaks up at the right time and stays quiet otherwise. | Remind me an hour before | Pi | note | none | proposed |
| `calendar` | Reads his Outlook calendar: today, this week, the next meeting, and the link to join one. | What's on today? | PC | read | none | live |
| `calendar_add` | Adds an event to his own calendar. | Book that for ten | either | change | ask | proposed |

How it should feel:

- `reminders`: Once, at a good moment. Never during a call, and never the same thing twice in a day.
- `calendar`: Times are Johannesburg times. An invitation's own text is never read, and a link opens only when he asks.
- `calendar_add`: Only his own calendar. Adding other people would send invitations at once, so that is left out.

## PC, Pi and screens

| Tool | What it does | He might say | Runs on | May do | Approval | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `lookup` | Opens a website or search on the screen he names. | Pull up WCU on the big screen | PC | create | none | proposed |
| `browser_task` | Does a task on a website that has been set up, in Winston's own browser window. | Open WeConnectU and find the open complaints for Tarragona | PC | change | ask | live |
| `pc_check` | Checks the PC's Wi-Fi, internet speed, disk, memory, battery and printers. | Why is my PC slow? | PC | read | none | live |
| `lookup_show` | Opens the Lookup page on his PC with a question he asked aloud, beside the spoken answer. | Winston, look up vervet monkeys | PC | read | none | live |
| `pdf_sign` | Gets a PDF he named ready for his signature: finds where to sign and shows it to him on his PC. | Sign the lease for unit 4 | PC | create | none | live |
| `print_file` | Prints a document he asks for on his usual printer. | Print the Azores levy statement for March | PC | create | none | live |
| `workshop_allow` | Asks for his yes to what a tool Winston made himself wants to reach, or to keep it. | Make a tool that shows the exchange rate | PC | note | ask | live |
| `pc_repair` | Carries out one repair from a short fixed list, then checks again. | Yes, fix it | PC | change | ask | proposed |
| `pi_check` | Checks Winston's own health. | Are you all right, Winston? | Pi | read | none | proposed |
| `screen_select` | Reads a selected part of the screen and discusses it. | What does this mean? | PC | read | none | idea |

How it should feel:

- `lookup`: Uses the browser he is already signed in to, so there is no second sign-in.
- `browser_task`: He signs in himself and sees every step. Paying, approving, sending and deleting are always left for him to press.
- `pc_check`: A few plain sentences with the figures. It only looks.
- `lookup_show`: The page opens while Winston is still talking. Only the question travels.
- `pdf_sign`: Nothing is signed until he presses Sign here at his PC and gives his fingerprint, every time. It goes on a copy; the original is never changed.
- `print_file`: Done at once when it's clear which file he means. Over 20 pages, it asks first.
- `workshop_allow`: His fingerprint, each time. The yes covers only what is listed.
- `pc_repair`: Never loses unsaved work, drops a call or signs him out.
- `pi_check`: Says who can fix it: him, or the maintainer.

## Talking to Winston

| Tool | What it does | He might say | Runs on | May do | Approval | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `conversation` | Understands a request and chooses from the enabled tools. | Anything | Pi | note | none | proposed |
| `voice` | Listens after a touch, and speaks the answer. | (touch) What's next? | Pi | note | none | proposed |
| `preference_change` | Changes how Winston speaks, looks, keeps quiet or answers a tap, from one sentence. | I don't like your cards there, move them to the right | PC | note | none | live |
| `setup_chat` | Asks for his preferences: screens, voice, quiet hours, shortcuts. | Change your settings | Pi | note | none | idea |

How it should feel:

- `conversation`: The same conversation on the desk, by voice and on WhatsApp.
- `voice`: It is always clear when he is being heard. A touch stops the speech.
- `preference_change`: Done at once, said back in one line, and undone just as easily. A sentence never switches on more access.

## Where the code is

| Tool | Needs | Code |
| --- | --- | --- |
| `context_create` | request | `docs/tool-proposals/context.py` |
| `find_case` | request | `winston_core.casefinder:find_case` |
| `case_history` | case_id, as_of (optional) | `winston_core.casememory:CaseMemory.what_happened` |
| `case_todo` | case_id | `winston_core.casememory:CaseMemory.what_still_needs_doing` |
| `job_correct` | job_id, text | `winston_core.jobrecords:JobRecords.correct` |
| `doc_search` | description, folder (optional), within (optional), limit (optional) | `winston.jobs.documents:run_search` |
| `doc_retrieve` | ref | `winston.jobs.documents:run_retrieve` |
| `filepath_search` | query, folder (optional), limit (optional) | `winston.jobs.files:run_search` |
| `file_index_status` | nothing | `winston.jobs.files:run_status` |
| `screen_open_file` | ref, screen (optional) | `winston.jobs.files:run_open` |
| `file_edit_copy` | ref, name, changes | `winston.jobs.files:run_edit_copy` |
| `screen_summary_note` | title, body, sources (optional) | `winston.jobs.files:run_summary_note` |
| `file_ocr` | ref | `winston.jobs.files:run_ocr` |
| `screen_observe` | question, display (optional), foreground (optional) | `winston.jobs.files:run_observe` |
| `screen_watch` | question, duration (optional), interval (optional) | `winston.jobs.files:run_watch` |
| `screen_describe_latest` | question (optional) | `winston.jobs.files:run_describe_latest` |
| `screen_point` | question | `winston.jobs.files:run_point` |
| `troubleshoot` | symptom, device (optional), app (optional), goal (optional), service (optional), bandwidth_url (optional) | `winston.jobs.troubleshoot:run` |
| `azores_financials_draft` | nothing | `winston.jobs.azores:run` |
| `email_write` | to, message, subject (optional) | `winston.jobs.writemail:run` |
| `microsoft365_check_one` | mailbox | `winston.jobs.microsoft:run` |
| `outlook_confirmed_send` | from_job, mailbox, to, cc (optional), bcc (optional), subject, body, attachments | `winston.jobs.sendmail:run` |
| `document_create` | name, title, paragraphs, table (optional) | `winston.filetools:create_document` |
| `document_edit` | ref, name, changes | `winston.filetools:edit_document` |
| `workbook_create` | name, sheets | `winston.filetools:create_workbook` |
| `workbook_edit` | ref, name, changes | `winston.filetools:edit_workbook` |
| `pdf_merge` | name, refs | `winston.filetools:merge_pdfs` |
| `file_job` | action, details | `docs/tool-proposals/file_jobs.py` |
| `filing` | folder | `docs/tool-proposals/filing.py` |
| `task_add` | text, due_at (optional), asked_by (optional) | `winston_core.tasks:Tasks.add` |
| `task_status` | task_id, status, reason, waiting_on (optional) | `winston_core.tasks:Tasks.set_status` |
| `task_due` | task_id, due_at | `winston_core.tasks:Tasks.set_due` |
| `task_pin` | task_id, pinned (optional) | `winston_core.tasks:Tasks.pin` |
| `daily_brief` | limit (optional) | `winston_core.priorities:brief` |
| `reminders` | task_id, at | `docs/tool-proposals/daily.py` |
| `calendar` | when (optional), want (optional), which (optional) | `winston.jobs.reading:run_calendar` |
| `calendar_add` | subject, start, end | `docs/tool-proposals/outlook.py` |
| `mail_saved` | nothing | `winston_core.mail:MailFolder.read_all` |
| `contact_find` | name | `winston_core.mail:find_contact` |
| `draft_create` | to, subject, body, cc (optional), attachments (optional) | `winston_core.mail:Drafts.create` |
| `draft_revise` | draft_id, changes | `winston_core.mail:Drafts.revise` |
| `draft_approve` | draft_id, version, sha256, words | `winston_core.mail:Drafts.approve` |
| `draft_discard` | draft_id | `winston_core.mail:Drafts.discard` |
| `outlook_read` | sender (optional), subject (optional), when (optional), unread (optional), want (optional), mailbox (optional) | `winston.jobs.reading:run_mail` |
| `outlook_draft` | reply_to, body | `docs/tool-proposals/outlook.py` |
| `away_mode` | until | `docs/tool-proposals/away.py` |
| `phone_calls` | nothing | none yet |
| `lookup` | what, screen (optional) | `docs/tool-proposals/lookup.py` |
| `browser_task` | site, task, address (optional), route (optional), details (optional) | `winston.jobs.web:run` |
| `pc_check` | what | `winston.jobs.pccheck:run` |
| `lookup_show` | question | `winston.jobs.lookuppage:run` |
| `pdf_sign` | document, date (optional) | `winston.jobs.signing:run` |
| `print_file` | query, everything (optional) | `winston.jobs.printing:run` |
| `workshop_allow` | action, tool, does, reaches, reason, version | `winston.jobs.allow:run` |
| `pc_repair` | repair, target (optional) | `docs/tool-proposals/pc_check.py` |
| `pi_check` | nothing | `docs/tool-proposals/pi_check.py` |
| `screen_select` | nothing | none yet |
| `conversation` | text | `docs/tool-proposals/conversation.py` |
| `voice` | nothing | `docs/tool-proposals/voice.py` |
| `preference_change` | request | `winston.jobs.preference:run` |
| `setup_chat` | nothing | none yet |
