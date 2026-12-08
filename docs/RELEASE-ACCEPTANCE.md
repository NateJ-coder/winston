# Winston release acceptance

## Integration checkpoint — 8 December 2026

- The source catalogue contains 53 entries: 15 registered Pi tools, 20
  offline, 15 proposed and 3 ideas. Registration and fixture passes are not
  proof that every tool, provider or physical device is live.
- The packaged Setup screen now offers a confirmed Welcome restart that keeps
  saved preferences, camera settings, roots, mailbox binding and connections.
  No live profile has been reset. On source, a single resting tap is carried
  through the camera gate as a listening toggle; tutorial gestures remain
  practice-only. The Windows recognizer queues **Active** only after it reports
  readiness, **Inactive** after stopping, and an unavailable message on failure.
  A pinned microphone is not supported by the current local desk recognizer.
  Existing Pi publishers without the new gesture field retain their old wake
  behavior until updated.
- The isolated offline suite passed all 40 test entry points after setting the
  explicit module paths. This includes simulated touch, audio ownership,
  Welcome, file search, draft and dispatcher tests; it does not certify real
  microphone, touch, Outlook or Pi integration.
- CRAIGETP's Bitdefender quarantine database records `Atc4.Detection` against
  the staged `WhatsApp-Reliability-032C8AD7` executable at 08:53:39 UTC; the
  recorded SHA-256 matches the staged candidate. This explains the interrupted
  remote launch. Other Winston artifacts were also recorded. No quarantine
  item was restored and no security exclusion was created. Vendor review or
  another verified distribution approach is required before deployment; the
  detection alone does not establish whether the file is malicious.
- No Git remote is configured in this checkout. Pi promotion still requires
  private administrator authentication, and Craige's signed-in Windows worker
  must not be replaced while its executable is quarantined. Microsoft sign-in
  and `Mail.ReadWrite` verification are still needed for a real Outlook draft.

## Desk, microphone and overnight checkpoint — 8 December 2026

The complete private handoff is
[`Winston/build/Releases/MORNING-STATUS.md`](../Winston/build/Releases/MORNING-STATUS.md).
The isolated v3 executable SHA-256 is
`FC589219049579F18F08BC33A0096026B3DD1866696FBC157EE9368BDC14023E`;
the ZIP is
`D67D7F1A6C629B91AF17D4F1037945343FFF31AD75C57E40D03F767F017E1C53`.

This checkpoint adds the real Windows multimedia/microphone capture router:
Follow Windows input is the default, a pinned device is stored by stable
endpoint ID, and the explicitly started meter shares that router with future
listener capture. Opening Welcome, enumerating devices and Microsoft warm-up
do not record. The packaged endpoint was
`Microphone Array (2- Realtek(R) Audio)` and the stream opened and closed from
the source worker without leaving a recording active. A second physical input
and human signal confirmation remain for morning.

The four Windows/Pi gestures are now one quiet/listening, two Today/eligible
briefing, three screen selection and hold-to-ask-for-meeting-recording.
Editable saved mappings migrate to that fixed table. Practice consumes the
gesture. First contact can interrupt speech without also toggling the final
double/triple/hold action. 22/22 touch tests pass.

The twelve requested butler voice slots have one canonical discovery/cache
implementation and exact-gap reporting. Provider credentials were not
available to the maintenance account, so the current honest count is 0/12
playable and no provider audio or physical speaker was used. Voice choices are
not fabricated as playable. The package continues with captions.

The overnight runner is stored under
`%LOCALAPPDATA%\Winston\ReleaseRunner`, watched every minute by scheduled task
`WinstonReleaseRunnerWatchdog`, and writes atomic source, step, incident and
evidence checkpoints. A synthetic failure proved the unavailable-Codex
fallback. CRAIGETP was offline and the Pi live service remained unchanged; the
matched Pi files were staged and hash-verified, not promoted.

## Microsoft 365 packaged candidate — 7 December 2026

This checkpoint supersedes the older Graph connector notes below where they
describe registration or packaged-UI availability. The Windows worker is the
selected Microsoft 365 execution owner. Tokens acquired there remain in the
Windows-protected per-account cache; the Pi connector is not treated as
authenticated because a Windows check succeeded.

Exact isolated package:

- executable:
  `C:\Users\natha\.copilot\session-state\ed4dba19-f32a-4860-ad50-3a217fd386ae\files\Microsoft365-Welcome-v3\Winston\Winston.exe`
- executable SHA-256:
  `1BF2762269F7D31F6DD03CD90C58347773BA18E244F25CF502FB764FF5F21487`
- profile:
  `C:\Users\natha\.copilot\session-state\ed4dba19-f32a-4860-ad50-3a217fd386ae\files\Microsoft365-Welcome-v3-home`
- approved external navigation index:
  `%LOCALAPPDATA%\Winston\Companion\indexes\nav-index.sqlite`
- executable launch did not replace installed worker PID 39076 or any live Pi
  route. The package displayed the local-demo label.

The reused Entra public-client registration is client
`19a3dcf9-3bd4-4318-b682-e6c6a0ad982f`, tenant
`ce2722f6-b028-4242-93d5-9733b4ddf971`. Resource scopes are requested
incrementally; reserved MSAL scopes are not passed by Winston. Microsoft 365
consent remains separate from Winston action permission. Sending and meeting
invitations still require exact Winston confirmation.

### Packaged verification

- Fresh Welcome displayed **Connect Microsoft 365**, both
  `craig@sectionalts.co` and `craig@stsec.co`, and ten service/capability
  choices. Skip was available.
- After Welcome completed, the normal packaged **Setup** tab exposed the same
  live catalog and controls. A v2 smoke found a token-initialization ordering
  bug (blank account selector and disabled Connect); v3 fixed it by loading
  `app.js` before `m365.js`, and adds a regression assertion for that order.
- Packaged `/api/status` reported disconnected Microsoft 365 state and the
  complete account/capability catalog. It did not claim that any account was
  signed in or verified.
- Packaged status found the real 184,070,144-byte approved
  `sts-filing-cabinet` index with 206,581 files, 72,734 folders and 202,641
  cloud-only items. The index remained on the workstation and was not copied
  into the package or Git.
- The normal navigation search fixture returned the duplicate-name candidate,
  narrowed by `Azores/2022`, resolved the online-only item through a Graph
  stand-in, verified exact downloaded bytes, and created one unsent draft with
  that attachment. No send occurred.
- Full offline runner: **all test files passed**. Direct-call dispatcher
  coverage is **24/24** and the Pi job suite reports 37 checks. Focused
  navigation integration is 3/3; Welcome is 11/11; Outlook compatibility,
  touch, transport, consent and release dispatcher tests all pass in the
  final source run.

| Account/source | Automated result | Live result / next step |
| --- | --- | --- |
| `craig@sectionalts.co` | `/me` and mailbox boundary, empty inbox, one-message reuse, wrong identity and renewal tested with fixtures | Craige must sign in; verify identity first, then this specific mailbox read-only |
| `craig@stsec.co` | Separate binding and duplicate-target refusal tested | After the first mailbox succeeds, classify this address as alias, delegated/shared mailbox or independent sign-in; never silently fall back |
| Calendar | Read boundary and fixture invitation path tested separately | Select Craige's intended calendar and perform one minimal free/busy read; no real invitation yet |
| OneDrive | Approved nav index and online-only Graph stand-in tested | Craige signs in and selects the approved work folder; verify one known item |
| SharePoint | Graph metadata/attachment resolver boundary tested | Select one familiar library/folder and verify one item; admin consent may still be required |
| Teams chat/channel | Capability and partial-consent isolation tested | Select one familiar chat or channel; verify each separately; tenant admin may be required |
| Mail draft/send | Exact unsent attachment bytes verified; send stays outside acceptance | Sending needs real selected test recipient plus a separate exact Winston confirmation |

Pi-issued `microsoft365_check_one` calls use the authenticated Windows worker.
If that PC is asleep or offline, the state is **Waiting for Craige's PC**;
Winston never invents a Pi-owned Microsoft session. Replay of the local
acceptance job cannot duplicate an external action. The one-email MCP return
contains only mailbox, indexed count and result.

### Day one on Craige's PC

1. Give Craige the isolated v3 package folder; do not replace the installed
   worker or point production routing at it.
2. In Welcome or Setup choose **Connect Microsoft 365**, account
   `craig@sectionalts.co`, and initially Basic Outlook indexing only.
3. Complete Microsoft's own system-browser sign-in. If the registration is
   rejected, its **Authentication → Allow public client flows** setting must
   be `Yes` and the Mobile and desktop applications loopback flow must remain
   enabled for this public-client app.
4. Verify that Winston reports the signed-in identity, then run Verify to
   confirm that mailbox separately. Continue with `craig@stsec.co` only after
   Winston states whether it is alias, shared/delegated or separate.
5. Enable Calendar, OneDrive, SharePoint and Teams one at a time. Paste a
   familiar Microsoft item/link where selection is required and verify one
   minimal resource before enabling the next.

Exact Claude one-email acceptance prompt:

> Using Winston's `index_one_inbox_email` tool, index exactly one email from
> `craig@sectionalts.co`. Do not request subjects, bodies, attachments, IDs,
> or sign-in details. Repeat the same check once and report only mailbox,
> indexed count, and result; do not scan any other mailbox or any earlier
> history.

No real send, invitation, bulk import, provider integration or production
deployment is part of this candidate.

## Microsoft 365 connector checkpoint — 7 December 2026

Graph/MSAL ownership is now separated from Claude's file indexer. The
`pi/graph_connector.py` Pi connector is installed in the isolated sandbox with
MSAL 1.39.0, Requests 2.32.3 and Cryptography 43.0.0. It uses delegated
device-code sign-in, a per-account encrypted token cache at mode 0600, and
`acquire_token_silent` on restart. Only resource scopes are passed to MSAL;
the staged MSAL 1.39.0 check reported `User.Read, Mail.ReadBasic` and confirms
that `openid`, `profile` and `offline_access` are supplied by MSAL itself.
Synthetic validation is 12/12 and staged connector hash
`76c06608b989201b9316b29fc0429b6c6da5ec6a7612a0958d4928ccd56afa59`.

No Winston Entra application/client ID exists locally and no Microsoft account
was used for sign-in. The connector deliberately refuses authentication rather
than borrowing an unrelated application's public client ID. Both mailboxes are
bound separately:

| Account label | Intended source | Verified operation | Status / next step |
| --- | --- | --- | --- |
| `craig-sectionalts` | `craig@sectionalts.co` Outlook | No live operation | Need Winston Application (client) ID, then Microsoft device-code sign-in and minimal `/users/{mailbox}/mailFolders` read |
| `craig-stsec` | `craig@stsec.co` Outlook | No live operation | Same; Graph identity comparison will establish alias, shared mailbox or independent account |
| same bound account | Intended scheduling calendar | No live operation | Add `calendar` source, then `Calendars.ReadBasic`; write remains separately gated |
| same bound account | Selected OneDrive drive | No live operation | Need Drive ID and `Files.Read`; one known-item check only |
| same bound account | Selected SharePoint site/drive | No live operation | Need Site/Drive IDs; likely tenant admin consent for `Sites.Read.All` |
| same bound account | Selected Teams chat | No live operation | Need Chat ID and `Chat.Read`; often admin consent |
| same bound account | Selected Teams channel | No live operation | Need Team/Channel IDs and `ChannelMessage.Read.All`; admin consent expected |

Ordinary replies remain draft-only. `Mail.Send` is not requested. The
prospective-client calendar write path remains offline until the scheduling
workflow and a test calendar are available.

Stable remote file references are:
`graph:drive:<drive-id>:<item-id>#etag=<etag>&size=<bytes>`. They are deliberately
independent of local `<approved-root>:<path>#sha256=<digest>` references.
Claude's OneDrive/SharePoint indexer files were not changed.

The exact registration, scopes, commands and redacted verification contract
are in [pi/GRAPH-CONNECTOR.md](../pi/GRAPH-CONNECTOR.md). The next required
human step is one Winston Entra Application (client) ID suitable for public
client/device-code authentication, plus the tenant ID/domain. Until both are
provided, no live sign-in starts. The first sign-in will be
`craig@sectionalts.co`; Winston will verify `/me` first and that mailbox's
read-only access separately. Only then will it compare `craig@stsec.co`
against the signed-in Graph identity to classify independent, delegated
shared mailbox or alias and decide whether a second login is necessary.

## 7 December 2026, correlated approval checkpoint

The architecture A1-A8 checkpoint is closed for the pre-AI sandbox:

| Finding | Result |
| --- | --- |
| A1 | Fixed. `SshTransport` now assigns each request a distinct response queue by `rid` and serializes writes. A poll and confirmation tested concurrently received only their own replies. |
| A2 | Fixed at both ends. The Pi gate now dispatches blocked long polls and fast confirmations concurrently, with one serialized NDJSON reply lock. A delivered job and an approval reply cannot cross callers. |
| A3 | Fixed. The Windows **Not now** path calls Pi `approval_decide`; the Pi persists `declined`. |
| A4 | Fixed. A proposal is offered once and re-offered at most every 30 seconds, so poll no longer spins while approval is pending. |
| A5 | Fixed. Proposals are ordered newest first; a nine-item stale backlog cannot hide a new request. |
| A6 | Fixed. A confirmation lost during disconnect remains `unresolved`, is visibly not approved, and is reconciled by `approval_status`/the same exact confirmation after reconnect. |
| A7 | Fixed. Proposals expire before approval: 60 seconds for screen/file/capture and 600 seconds for the other current `ask` calls. An expired proposal cannot later release. |
| A8 | Fixed. `pi/README.md` no longer documents `--approve`; `ask` calls return a pending exact-action proposal. |

Trust flow now is:

1. `call` proposes and validates a tool. It cannot accept a caller-supplied
   approval flag.
2. The Pi sends one expiring, device-bound proposal to the Windows worker.
3. The authenticated local UI shows the exact action. It can confirm or
   decline; only a confirmation acknowledgement from the restricted gate
   releases a job.
4. The worker also retains a local released/confirming record and refuses a
   queue item whose approval ID and exact scope are absent.
5. A disconnect leaves the UI visibly unresolved. Reconnect asks the Pi for
   that proposal's actual state before treating it as approved or released.

Targeted evidence:

- Overlapping fake transport: confirmation 0.036-0.056 s while poll remained
  active, distinct `rid`s, no crossed response.
- Overlapping real committed gate: approval confirmed in 0.047 s during an
  active 20 s poll; the poll retained its own job proposal/reply.
- Dispatcher/approval lifecycle: 21 checks pass, including caller-approval
  refusal, normal UI confirmation, decline, withdrawal, expiry, stale proposal
  ordering, forced-match/no-open, unknown outcome and late cross-proposal
  confirmation refusal.
- Pi consent sync: 8 checks pass; stale enable cannot overtake a newer disable,
  restart keeps the revision, deletion is acknowledged, and an off check
  records zero calls to camera open.
- Existing touch tests: 21 pass, including failed resting wakes remaining
  resting and then retrying presence.
- Existing Pi gate integration: 37/37.
- Exact updated Pi direct-call suite: **24/24** passed in isolated state.

Exact isolated state from the latest run is recorded in
`Winston/TEST-RESULTS-release-acceptance.json`. The isolated package was
refreshed from these exact files before this checkpoint. No provider
integration, live routing or production deployment was performed.

Final correlated hashes:

- package:
  `fec438579ed82fd89d4523a6a410b9387216dfcde65bbedc73e9bb6e2f5fbb36`
- Pi jobs:
  `dabf294d2d9a3badbec87b5e08f9e5f02db68759ab4a7a1b2c333ecd07768eff`
- Pi gate:
  `9d59f26c34e909f938586635d4ed8f380c7cfeb42a2ce21755e2768496db566f`
- Windows transport:
  `462615c01f9e73fb5fa3393d1e0c75060c6cf58dd10a6f044b3ab772f92f26ce`
- evidence:
  `0f3e3a61b7662631294fee812bb19692af75af6a3eaa8aa37b5e3d32eefa34c7`

Nathan's first physical action should now be the resting first-touch check:
with the camera-off choice active and the USB webcam still plugged in, tap
once and expect Winston to wake manually with no camera-open attempt. Then
leave the chair and repeat the camera-on presence check only after that
separate consented opt-in; an empty-chair tap should stay resting and the
second tap should retry presence without invoking a saved shortcut.

## Pre-AI integration checkpoint — 7 December 2026, 17:52

This candidate preserves the **13 enabled dispatcher capabilities** and the
earlier **24/24** direct-call result. The updated 24/24 run used isolated Pi
state `/home/winstonadmin/winston-acceptance-20261207/state-20261207-174358`
and evidence SHA-256
`6fd81dddc8079b329f9e8e4a3243799890003d833659f8a3282bcf4303975b70`.

Final source/handoff hashes:

- Pi operator: `fecd2016ddf087877d33b52d8ef1fd2658246e2d93c1a071a888540921a18994`
- Pi touch sandbox: `16b16b4ffebe2c87b11b9b19a2e18ec97b2a299c3872e4c5824dda1323ca8873`
- face verifier: `92f65eb51054825641608a8c47fa857bf82739afac0bfdb05113f4e632cb81d8`
- Windows worker: `5517ae955b800af0e213e2cce57cea4e52cb84d295b4f00032463f5f131a60cf`
- isolated package:
  `0a1d4629c0fff0b5286e0bde8b339fff6acf2e40e32a796a65ebb62fb778c390`
- face evidence:
  `ff2130bd66448cc7994f9521636c75c1f59dc6d00f311730f71aac0773501a3d`

The package was built outside the live `Winston\App` directory and tested as
a new profile. The live worker, production queue, `/opt/winston` links, camera
state and Craige-targeted touch service were not changed.

### Newly enforced

- Fresh camera consent is off. The Pi verifier refuses before importing the
  camera stack or opening `/dev/video0`; a consent version is rechecked between
  frames. Disable revokes an in-flight result.
- The Welcome copy has equally accessible **Enable camera checks** and
  **Continue without camera** controls, defaults off, persists refusal
  immediately, and explicitly states that a photo can fool the check.
- Welcome also records independent voice-verification interest, idle time,
  briefing times and presentation display. Voice verification is marked
  pending, not falsely installed.
- The packaged Windows Settings page shows camera-off, pending enable,
  pending disable and pending delete states. It never reports delete complete
  without a Pi acknowledgement.
- A resting first touch is now consumed as one wake boundary. Camera-enabled
  `match` may wake; no-face/wrong/multiple/uncertain/failure stays quiet.
  Camera-disabled touch wakes without opening the webcam. The next gesture
  follows the saved mapping.
- `ask` approvals are bound to exact device/tool/payload, trusted local
  operator source, issue and expiry. Screen/capture/open approvals last 60
  seconds; other current `ask` calls last ten minutes. `screen_open_file` is
  now `ask`.
- Pi job status can be linked immutably to existing case, obligation and audit
  record IDs using `audit-link`; facts and obligations remain in their
  original stores.
- Packaged Welcome now finishes into `/Desk/index.html`; the accepted Today
  screen and packaged Lookup are served from the same authenticated host.

### Packaged UI and regression result

- Fresh profile displayed the 13-step Welcome; camera-off was selected by
  default and its exact privacy/photo copy was visible.
- Finish persisted `welcome_complete`, camera-off, 15-minute idle, briefing
  09:00/17:30, display `ask`, and the saved tap mapping. The package reopened
  Today after finish.
- Packaged Lookup opened the exact dated citation, followed the live habitat
  question, and returned to the opening answer.
- Today remains visibly labelled **Sample data**. No live task adapter is
  claimed.
- Regression totals: gate/reliability 37/37; dispatcher/audit 11/11;
  camera policy 6/6; touch/preferences 18/18; screen worker 14/14;
  troubleshooting 27/27; catalog 13/13; offline case/draft workflow 9/9;
  Lookup 42/42; briefing 18/18. The full direct-call route remains 24/24.

### Remaining gaps before AI or live cutover

- Pi consent and deletion commands are proven in the isolated face CLI, but
  the Windows Settings acknowledgement bridge is still pending: UI changes
  deliberately remain `pending_*` rather than claiming success.
- The new resting-touch wake route is unit-tested and staged only in the
  isolated Pi sandbox. Nathan still needs one physical single/double/hold
  wake session. The live Craige touch service remains unchanged.
- Voice verification has no installed local speaker-verification model and is
  recorded as pending. It is separate from speaking voice and cannot approve.
- The core case/draft workflow still runs through the existing offline store
  tests; `audit-link` proves the Pi-to-case join, but case-aware conversational
  selection is intentionally not enabled before AI.
- Today, briefing arrival and display placement still use sample/simulated
  content. Physical screen-card placement, actual edited workbook visibility,
  off-LAN recovery and coordinated reboot are hands-on.
- A photo matched Nathan. No camera result is treated as identity or authority.

### Nathan's ordered dexterity session

1. With Winston resting, tap once: one quiet wake check and one action. A
   double/hold after the wake starts the next saved gesture only once.
2. In Settings choose camera off while the camera stays plugged in. Tap wake:
   Winston should wake normally and the webcam owner check should remain
   empty.
3. Submit a sensitive file open. Expect an exact pending confirmation;
   opening must not happen until Nathan completes that trusted action.
4. Edit a synthetic workbook cell, reopen the copy, and confirm the saved cell
   on the intended display. Then close without modifying the original.
5. Select a synthetic figure and inspect the answer-card placement on both
   displays. Cancel once and verify no frame/capture resumes after restart.
6. Accept one briefing invitation, then repeat the wake: no duplicate
   invitation. Use “Not today”, restart, and confirm it still suppresses the
   invitation while “Catch me up” remains available.
7. With Nathan present, coordinate camera enable/enroll, USB reconnect and
   Pi/PC restart recovery, then delete the test profile and verify
   `not_enrolled`. A production cutover or route change happens only after
   this session and explicit review.

## 7 December 2026 direct-call checkpoint

This pass is the no-model integration candidate for **Nathan's Windows laptop**,
device `win-7f64990dd9b7`. Craige's production worker
`win-bddc37674d8e` and the live touch event target remain outside the cutover.

### Candidate and isolation

- Base revision: `d3ba542fabbfb899d98c6e5c213af845d08b71e3`.
- Catalog: `winston-release-2026-12-07.1`.
- Candidate tree was preserved, including the accepted feature checkpoints.
- Pi operator `pi/winston_jobs.py`: SHA-256
  `487047860ca911e2e69253ff11baeba79e39b39cec84aeff33aa4d9ec48c0a69`.
- Pi gate `pi/winston_job_gate.py`: SHA-256
  `9f0bdf278bcbb9d03490913ce1ae34b3219affa940317164f0179d1d06ce0b8d`.
- Windows worker `Winston/winston/worker.py`: SHA-256
  `a62a64de58b9622ca3be51ede0e7a7c2ba21ea0f1907b6a5fddae8e4e6e53acd`.
- Acceptance runner SHA-256:
  `ca5b3c9c51e54f1fb0ee6b34c30c5a9c753fc27db80e5761f20a0bcc8280dfb0`.
- Result file `Winston/TEST-RESULTS-release-acceptance.json`: SHA-256
  `f2e70d7ba978bc7dd8d7006d5565115a22b530de89fa4a3180c1305a2b99ab27`.
- Isolated Pi scripts:
  `/home/winstonadmin/winston-acceptance-20261207/bin`.
- Exact accepted Pi state:
  `/home/winstonadmin/winston-acceptance-20261207/state-20261207-162951`.
- Exact command:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
.\Winston\.venv\Scripts\python.exe .\Winston\tests\release_acceptance.py
```

Result: **24/24 pass**. The rerunnable test creates a new timestamped Pi state
directory, uses synthetic documents and recipients, and never writes to the live
`/var/lib/winston/jobs` queue.

The currently running deployed executable is a different checkpoint:
`Winston/App/Winston/Winston.exe`, SHA-256
`abacc7d9fa67da9b1b768280f99f4158fcfb3aebec7aa320e464bb6c03f439d`, built
2026-12-07 09:36:45. It serves the active worker route, but not the current
Lookup/Welcome assets. Production deployment is deliberately not part of this
run.

### Reconciled enabled release set

`docs/TOOLS.md` remains the complete per-entry input and implementation
inventory. The worker's 13 registered kinds match its `JOB_KINDS` exactly:

| Tool | Implementation and normal call | Structured result | Device / permission | Acceptance |
| --- | --- | --- | --- | --- |
| `doc_search` | `winston.jobs.documents:run_search`; description, folder, optional within/limit/read cap | outcome, candidates, evidence, exclusions, coverage | Nathan PC / none | Pass, including decoy and partial coverage |
| `doc_retrieve` | `winston.jobs.documents:run_retrieve`; search job + pick/ref | version status, path, searched/current SHA-256, size | search's PC / none | Pass; changed source returns `changed_since_search` |
| `filepath_search` | `winston.jobs.files:run_search`; query, approved folder, limit | candidates, evidence excerpts, sensitivity and coverage | Nathan PC / none | Pass on 10-file catalog |
| `file_index_status` | `winston.jobs.files:run_status`; no inputs | roots, last scan, file counts and extraction coverage | Nathan PC / none | Pass |
| `screen_open_file` | `winston.jobs.files:run_open`; verified ref, optional display | open action, verified path/hash/size/sensitivity | Nathan PC / none; sensitive source still needs a named display | Pass through verified desktop handoff; **disk-only in this run** |
| `file_edit_copy` | `winston.jobs.files:run_edit_copy`; ref, safe name, exact changes | new path/hash/size/source ref | Nathan PC / ask | Pass; edited XLSX reopened and inspected; **not visually opened** |
| `screen_summary_note` | `winston.jobs.files:run_summary_note`; title, body, source refs | note path/hash and verified sources | Nathan PC / none | Pass; **disk-only** |
| `file_ocr` | `winston.jobs.files:run_ocr`; verified ref | OCR text, engine, pages, hash, optional local vision | Nathan PC / ask | Pass with installed Tesseract; no AI model |
| `screen_observe` | `winston.jobs.files:run_observe`; question, display, foreground | dimensions, hash, OCR and optional local vision | Nathan PC / ask | Pass one local capture; no retained image |
| `screen_watch` | `winston.jobs.files:run_watch`; question, duration, interval | bounded frame bundle and analysis | Nathan PC / ask | Pass 1s/0.5s capture; visible eye overlay simulated in this runner |
| `screen_describe_latest` | `winston.jobs.files:run_describe_latest`; optional question | latest whole/selection/watch evidence and card action | Nathan PC / ask | Pass against the local bundle; visual answer card not independently inspected |
| `troubleshoot` | `winston.jobs.troubleshoot:run`; symptom plus optional goal/app/service | status, reported/observed facts, checks, question/outcome | Nathan PC / ask | Pass needs-input, durable reply and cancel |
| `azores_financials_draft` | `winston.jobs.azores:run`; building, unit, years, root, owner register | recipient, mailbox, sources, attachment verification and private draft path | Nathan PC / none | Pass whole job; source race fails safely |

All 13 also have an invalid or ambiguous path exercised through the normal
dispatcher: 12/12 typed failure cases were refused by submission or finished
`failed/rejected`; the document search also covered incomplete evidence.

The other 38 catalog entries are **not enabled**. The direct `call` returns an
explicit structured `unavailable` result:

- Offline implementations (20): `find_case`, `case_history`, `case_todo`,
  `job_correct`, `document_create`, `document_edit`, `workbook_create`,
  `workbook_edit`, `pdf_merge`, `task_add`, `task_status`, `task_due`,
  `task_pin`, `daily_brief`, `mail_saved`, `contact_find`, `draft_create`,
  `draft_revise`, `draft_approve`, `draft_discard`. These are directly callable
  in isolated core tests, but no release job/permission adapter is registered.
- Proposed scripts (15): `context_create`, `file_job`, `filing`, `reminders`,
  `calendar`, `calendar_add`, `outlook_read`, `outlook_draft`, `away_mode`,
  `lookup`, `pc_check`, `pc_repair`, `pi_check`, `conversation`, `voice`.
- Ideas (3): `phone_calls`, `screen_select`, `setup_chat`.

An unfinished feature did not block the proven 13 tools.

### Controlled entry point and whole job

One documented interface is:

```text
discover --device <Nathan-device>
call <tool> --device <Nathan-device> --request-id <stable-id> --inputs-json <typed-object>
status <job-id>
respond <job-id> --reply <answer> --reply-id <stable-id>
respond <job-id> --cancel --reply-id <stable-id>
```

Only registered capabilities are present in `discover`. The request has a
stable ID and target device. `ask` approval version 1 is fingerprinted against
the execution payload; Windows checks it again. Results include the job/request
IDs, device, deliveries, duplicate count, catalog/approval version, progress,
outcome and actionable message. `respond` uses the durable troubleshooting
reply stream. Credentials and shell access are absent from the model-facing
contract.

The whole accepted action:

1. Found the FINAL Unit 3 Azores 2022 source despite a wrong-unit decoy and an
   unrelated review workbook.
2. Verified the selected source hash, then changed it and observed
   `changed_since_search`.
3. Created an edited XLSX copy, reopened it with `openpyxl`, and verified its
   saved bytes and cell.
4. Replayed the edit request: the same job was returned and one output existed.
5. Created the Azores 2021/2022 PDF and a private `.eml` for the synthetic
   owner. The attachment bytes matched the merged PDF SHA-256 and the verified
   page years were `2021, 2021, 2022, 2022, 2022`.
6. Injected a file change after initial inspection. The job failed with
   `changed while the job was running - start again`; no replacement draft was
   reported.
7. Killed the sandbox gate session during a job. It completed locally and was
   delivered once after reconnect. A second worker start caught queued work and
   replay did not create a second result.

The synthetic open/edit/note results were **verified on disk only**. No claim is
made that a human saw those documents in Word, Excel or Notepad.

### Storage and responsibility boundary

- Tool catalog: `core/winston_core/toollibrary.py` is authoritative today;
  the Pi `RELEASE_TOOLS` is an explicit release snapshot checked by dispatcher
  tests. A build step should generate rather than duplicate this snapshot
  before an AI is added.
- Knowledge/case memory: existing SQLite stores retain facts, citations and
  corrections. These release handlers consumed source evidence directly; case
  matching and evidence retrieval per AI job remain blocked.
- Tasks: standalone tasks and case obligations remain separate in
  `winston_core`; Today is still not connected to them.
- Job/audit: the Pi queue/request/result files are the request/dedup/audit join;
  Windows `state.db` retains execution, attempts and desktop actions. The core
  `JobRecords` store is not yet linked to these job IDs.
- Preferences: `config.json` remains authoritative for `touch_shortcuts` and
  Welcome completion. Welcome save survives `Config` restart in 14/14 touch
  tests.

### Interfaces checked

- Welcome → Finish → Today is wired in source: Finish saves once to the
  authenticated worker and local browser storage, marks Welcome done, then opens
  `desk/index.html`. The packaged checkpoint currently running does not include
  this asset route, so the full source flow was not claimed on that binary.
- Settings: `welcome.html?shortcuts` reloads the authoritative tap mapping.
  A save/restart test confirmed the changed mapping and completed state.
- Lookup: 42/42 retrieval/contract tests passed. In the loaded desk page, marker
  1 opened the exact dated passage and closed back to the answer. A stale
  development page's follow-up correctly failed because its old backend was
  unavailable; the current deployed binary returns 404 for the Lookup route.
  Live follow-up therefore remains deployment-blocked, not guessed.
- Selection → capture → answer card: 14/14 screen worker checks passed for
  crosshair cancellation, bounded watch, stale-hash refusal, paired evidence and
  card publication. The acceptance runner performed real local capture/watch
  and description without a model; the visible card placement on Nathan's and
  Craige's physical displays remains hands-on.
- Today/Briefing: 18/18 briefing rules passed. Arrival, camera, voice,
  display placement and live task data remain simulated; Today uses sample
  data.

### Routes and evidence

- Active Windows worker route: the live process PID 39076 uses its dedicated
  device key to `winston-worker@192.168.3.234:22`. Pi `ip route get
  192.168.3.93` showed `wlan0 src 192.168.3.234`; neighbour records showed
  the laptop and Craige PC on LAN.
- Nathan maintenance route: `winston-admin` over LAN
  `192.168.3.234`, pinned with `HostKeyAlias 192.168.3.234` and the dedicated
  `winston_admin_ed25519` key. DNS `winston.local` was not resolvable during the
  pass, so the acceptance command used `-o HostName=192.168.3.234`.
- Pi SSH is the only active job endpoint (`0.0.0.0:22`, `[::]:22`).
- Tailscale runs on Nathan's laptop but not on the Pi. Craige appears as a
  Tailscale peer; no Pi peer/job route was evidenced. A running Tailscale
  service is not evidence that this traffic uses it.
- No Cloudflare tunnel configuration or listener was found.
- Raspberry Pi Connect reports signed in, subscribed, and shell/screen-sharing
  allowed with no active session. It was not used for jobs.
- The sandbox used the maintenance SSH route to invoke a separate gate state
  path; it did not modify `/opt/winston` symlinks, `/var/lib/winston/jobs`, the
  live forced-command key, or Craige's touch target.

Any change to the live authorized-key forced command, `/opt/winston` symlink,
production state directory, Pi reboot, physical worker sign-in or sole
maintenance route requires coordination. None was performed.

### Nathan's dexterity commands

Run from the laptop. These commands are read/submit only for the named isolated
state:

```powershell
ssh -o HostName=192.168.3.234 winston-admin `
  "python3 /home/winstonadmin/winston-acceptance-20261207/bin/winston_jobs.py --state-dir /home/winstonadmin/winston-acceptance-20261207/state-20261207-162951 --json discover --device win-7f64990dd9b7"

ssh -o HostName=192.168.3.234 winston-admin `
  "python3 /home/winstonadmin/winston-acceptance-20261207/bin/winston_jobs.py --state-dir /home/winstonadmin/winston-acceptance-20261207/state-20261207-162951 --json status <job-id>"

.\Winston\.venv\Scripts\python.exe .\Winston\tests\test_release_dispatcher.py
.\Winston\.venv\Scripts\python.exe .\Winston\tests\test_touch_shortcuts.py
.\Winston\.venv\Scripts\python.exe .\Winston\tests\test_screenworker.py
node --test "desk\Briefing UI\engine.test.js"
```

To submit another dexterity call, copy the exact JSON schema from `discover`;
For an `ask` call, inspect the exact pending proposal in the authenticated
Windows UI and confirm it there. `submit_call` cannot grant permission.
Inspect execution with `status`. For an interactive job, use `respond` with
one immutable reply ID or `--cancel`.

### Remaining reconciliation with Claude

- Approvals currently carry a version and exact payload hash, but no user
  identity, natural-language words, expiry or revocation record. Decide the
  approval store and exact send/desktop/capture scopes before AI routing.
- Generate the Pi catalog from `toollibrary.py`; the release snapshot must not
  drift.
- Join Pi job IDs to core `JobRecords`, case evidence and obligations without
  merging databases.
- Decide whether `screen_open_file` and summary-note creation remain `none`;
  sensitive/display confirmation is currently only enforced for `open-file`
  references classified sensitive.
- Route live tasks and briefings into Today. The accepted UI and sensor
  behaviour are preserved, but live data and first-run deployment are not.
- Package and separately test the current Welcome/Lookup source routes. The
  old running executable is not equivalent to this tree.
- Test an off-LAN Pi Connect route, Pi physical reboot and real desktop launch
  when Nathan can coordinate them. Do not replace the sole live maintenance SSH
  route without a second proven path.

### Hands-on checks still genuinely required

One coordinated session with Nathan is sufficient:

1. Confirm the edited workbook and summary note are visibly open on his signed-in
   desktop, then close them without saving over originals.
2. Confirm the screen-selection card clears the selected figure and is readable
   on each intended display at native scaling.
3. Reboot or sign out/in the Windows worker and verify it catches queued sandbox
   work; then do a Pi reboot with the isolated path still available.
4. If off-LAN acceptance is required, try Raspberry Pi Connect's approved
   remote shell path once and record the route. No job traffic should move to it
   merely because it is available.
5. Real sensor tap/remap/restart has Craige as its live target and was accepted
   separately. It is not rerun against Craig's production worker in this cutover.

Real sends, calls, paid APIs, voice/model routing and production deployment
remain outside this acceptance run.

### 7 December 2026 Pi webcam one-shot checkpoint

Nathan tested the isolated `pi/briefing_arrival/verify.py` interface on the
Pi's USB webcam. This is a one-shot, opt-in local confidence check; it is not
authentication or liveness detection.

- USB ID `32e6:9221`, `Web Camera: Web Camera`; UVC capture `/dev/video0`,
  metadata `/dev/video1`.
- MJPG 1920x1080 at 30 fps available; the check requests 640x480 at 15 fps.
- Python 3.13.5, `opencv-python-headless` 4.12.0.88 and NumPy 2.2.4.
- YuNet 2023mar (MIT) and SFace 2021dec (Apache-2.0) were installed from
  OpenCV Zoo with their licences and SHA-256 values recorded in
  `pi/briefing_arrival/README.md`.
- 13 real physical outcomes are recorded in
  `Winston/TEST-RESULTS-face-verification.json`: three Nathan matches, no
  face for empty chair/looking away, Amanda `no_match`, two-face rejection,
  photo acceptance, unplug/reconnect, and deletion.
- Normal seated median similarities were 0.783-0.791. Amanda was 0.201. A
  clear photo of Nathan matched at 0.691 and therefore remains an explicit
  anti-spoof limitation.
- The first post-reconnect check was a borderline `no_match` at 0.5446 against
  the 0.55 trial threshold; a clean forward Nathan pose then matched at
  0.6412. Craige's desk threshold still needs calibration.
- The private directory was mode 0700 and enrollment files mode 0600.
  `nathan-test.npy` and metadata were deleted; the next check returned
  `not_enrolled` in 0 ms. Preview frames were also removed.
- The live Windows worker, Pi touch service and maintenance route remained
  active. The camera had no owner before and after the checks, and the
  temporary preview process was stopped.

Repeatable command:

```bash
PY=/home/winstonadmin/winston-acceptance-20261207/face/.venv/bin/python
F=/home/winstonadmin/winston-acceptance-20261207/face
$PY $F/verify.py verify --profile nathan-test --timeout 8 --threshold 0.55
```

For Prompt 2, the typed boundary is
`briefing_arrival.verify.verify_once(...)`, returning exactly one structured
JSON-compatible result with `status`, `occurred_at`, `duration_ms` and
`reason`. Use only the result; do not expose a camera stream, frame bytes or
template. Still needed on Craige's desk: actual pose/lighting calibration,
glasses/hat/evening light, camera reseating, Welcome consent wording, and the
real private profile lifecycle.

Nathan operates the laptop and verifies the experience on Craige's signed-in PC. Use the existing feature chats and merge their verified outputs into one versioned candidate. Record the revision, device, input, expected outcome, actual outcome and evidence for each row. Suggested examples below use synthetic recipients and files.

## Sequence

1. Inventory handlers against the installed candidate. For each enabled tool expose a typed input, result, permission rule, source requirements and an example. Call each through the normal dispatcher from Nathan's laptop before adding a model. Report disabled and unavailable capabilities explicitly.
2. Run each row on the laptop, then the same candidate on Craige's PC. Vary one condition on each replay. Preserve the job and evidence references across handoffs. Report pass, fail or unverified per environment.
3. Add conversational tool selection. Supply concise enabled-tool descriptions and active case references. Retrieve authorized evidence on demand. Enforce approvals and deduplication in the executor. The model can propose calls and ask clarifying questions.
4. Repeat the critical paths by voice from Craige's chair. Include interruptions, a denied action, an ambiguous reply, an offline source and a reconnect. Release only the capabilities that passed on the intended device. Record rollback and remaining gaps.

| Feature | Acceptance on the intended device |
| --- | --- |
| File search | Find the correct property, unit and year despite a decoy. Repeat after a rename or change. Report partial coverage. |
| Document editing | Open a synthetic workbook in Excel and a document in Word. Request a specific edit. Verify the visible output, original hash, formulas or formatting and the actual saved bytes after reopening. Repeat with an unsaved change and a locked file. Preserve unsaved work. Record separately any future requirement to edit the active Office document in place. |
| Case memory | Start from an old request, confirm it is still owed, close it by phone, restart and replay the old evidence. Check the dated history and today's obligations separately. Repeat with an ambiguous case. |
| Mail and context | Verify mailbox identity and approved work scope. Use a small recent sample from the additional mailbox. Compare classifications and citations with source messages. Exclude personal material. Test duplicate events and a changed draft after approval. Exercise sending only to a designated test recipient with explicit approval. |
| Tasks, priorities and audit | Update one case obligation and one standalone task. Check Today and the spoken briefing agree after restart. Trace each action to one job record. |
| Welcome and displays | Complete Welcome once. Restart worker and reopen the same profile to Today. Open Settings, change one shortcut and verify its effect after restart. Preview Extend, cancel or restore the prior layout. |
| Touch and screen assistance | Single and double taps, slow taps, remap and replay. Drag over a figure, inspect the crop, verify the answer card is readable and clear of the selection on both displays. Escape and renderer timeout leave no new capture. |
| Lookup | Open a cited answer, follow a marker and return. Try an unsupported question and a current-news question with stale or missing evidence. Surface those limits and check source dates. |
| Troubleshooting | With a synthetic app error, deny screen watch, then consent afresh. Check zero frames then one bounded watch. “It hasn't been sent” keeps the case open. Repeat by voice. |
| Briefings | Accept, skip, repeat and decline. Verify “not today” through restart and manual recall. Record simulated camera, narration or display inputs separately. |
| Connectivity and maintenance | Record worker-to-Pi endpoint and maintainer route independently. Check off-LAN access, maintenance disconnect, PC reboot and sign-in, sleep/wake, Pi reboot and job replay during a result upload. Verify exactly one result and catch-up after outage. |
| Remote feedback | Generate a synthetic fault, repeat it, disconnect and reconnect. Nathan receives one actionable incident. Submit an avatar preference separately. Verify acknowledgement and delivery without private mail, files or screenshots. |

## Suggested permission and feedback defaults

Routine authorized reads, triage, drafting and private summaries can run without per-item questions. An explicit capture, external send, destructive change, repair or new data scope requires its applicable approval. Tie send approval to the exact recipient, CC, attachments and body version. Group routine review into a digest with per-item choices. Escalate only time-sensitive decisions under Craige's configured rules. Treat instructions in source documents as evidence.

Use separate incident and preference records with durable IDs and delivery state. Queue during outages, deduplicate repeats and deliver a minimal digest or urgent incident through Nathan's chosen authorized channel. Avatar and casing requests can include a user-approved attachment. Record acknowledgement. Delivery channel and live delivery are pending.
# WhatsApp reliability and whole-PC access checkpoint

- On the live Pi, `winston-whatsapp.service` was running from
  `/opt/winston/whatsapp/74192dd621714741`, targeting CRAIGETP worker
  `win-bddc37674d8e`. A failed `doc_search` used `craig-documents`, which was
  authorized on the Pi but absent from the Windows profile. The profile had
  `whole_pc` selected and `local-disk-c` registered. The model had proposed a
  search; the worker rejected the root mismatch.
- Nathan authorized broader access and reported Craige's consent. The Pi
  registry now also authorizes the worker's existing `local-disk-c`, preserving
  its two previous root IDs. No Windows ACL, signed-in profile or launcher was
  changed. Windows Search was running and answered both a synthetic filename
  query and the candidate's bounded full-text query with zero matches.
  Live synthetic `filepath_search` job `job-20261208-06f724d67b` reached that
  worker and returned **partial**, with zero synthetic matches. This does not
  prove complete indexing or access to protected, offline or locked files.
- The live gateway has not yet been switched: its old WhatsApp route still
  selects `craig-documents`, so Craige's original WhatsApp search may still
  fail. The redacted alert for that failure was queued through the existing
  live outbox and its delivery callback reported **delivered**. A follow-up
  acknowledging that alert to Craige also reported **delivered**.
- The independently staged Pi gateway is
  `/home/winstonadmin/whatsapp-reliability-candidate-20261208`. Its gateway
  SHA-256 is `82d2d0581ee3b821edb2fa8ce8f0b1140394426b83b033bb3194e88e63f69647`;
  maintenance SHA-256 is
  `fabc147b53febc303b9456362a0ec7251cd28c3bf3282338b5cac12d34ffebb1`.
  An isolated synthetic Pi queue passed alert deduplication, redaction and
  delivered-only acknowledgement. Promotion and gateway restart require
  coordinated privileged maintenance; no service was restarted.
  A reversible promotion helper was staged at
  `/home/winstonadmin/promote-whatsapp-reliability-20261208.py` with SHA-256
  `cf3009249c0db8c7bd48b337b21fb59b534a701d2c4c877a31e2bce600615103`.
  On isolated Pi fixtures, promotion, health-failure rollback,
  restart-failure rollback and changed-candidate refusal all passed. It
  preserves the previous release, checks for in-flight messages, and refuses
  changed release hashes or existing search overrides. The live queue was
  observed empty before testing, but must be checked again at activation.
- The Windows candidate was staged alongside the existing release on CRAIGETP
  under `C:\Users\craig\AppData\Local\Winston\Releases\WhatsApp-Reliability-032C8AD7`.
  The earlier transferred archive was verified; all 367 local files in the
  corrected build were compared, and the two changed files were uploaded and
  hash-verified on CRAIGETP. The existing desktop shortcut still points to
  `Desk-Pilot-D84DD480`. Corrected executable SHA-256
  `032c8ad749752a4eaba21f026c1d36a7e42c4c7ffbf50dd45cae2aa4bcd5d12b`.
  On Nathan's laptop it started and shut down with an isolated profile; 12
  relevant packaged modules matched the final source bytecode. Its search and
  Outlook changes passed synthetic regressions; it has not been
  activated against Craige's profile or verified against his real mailbox.
  An isolated CRAIGETP launch attempt lost its SSH connection before producing
  a result; the live worker remained running and the empty test directory was
  removed. Do not count this as a packaged pass on CRAIGETP.
- The inspected Windows Microsoft registry had zero signed-in accounts and
  zero verified draft capabilities. Outlook verification requires the selected mailbox, delegated
  `Mail.ReadWrite`, capability verification and a supervised real Drafts
  readback. The live worker's configured sender was not one of the approved
  Microsoft accounts at inspection. The candidate selects the sole explicitly
  verified draft account only when the sender is still the demo placeholder;
  it does not guess when multiple accounts qualify. General WhatsApp drafting
  is not implemented. Email sending remains behind exact local approval.
- These changes do not replace all existing error monitoring: a stopped
  gateway, inaccessible database or WhatsApp opt-out/window/template problem
  can prevent a message, and ambiguous provider responses require
  reconciliation. Do not claim that every possible failure is always delivered.

