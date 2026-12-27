# Pi side: job gate and operator tool

| File | Runs as | Purpose |
| --- | --- | --- |
| `winston_job_gate.py` | the Windows worker's SSH key (forced command) | Lets the worker `hello`, `poll`, report `progress` and report a `result` for **its own** jobs. It cannot create jobs. |
| `winston_jobs.py` | the Pi operator (your admin login, later the Pi service) | Records devices, submits approved search/screenwork jobs, and shows durable results. Standard library only. |
| `winston_touch.py` | a dedicated non-privileged systemd service | Publishes GPIO17 touch edges as durable broadcast events. |

## Voice preflight and preview verification

`winston_voices.py --preflight` reads the provider subscription and model list
without generating audio. Run it only in a service context with the
`ELEVENLABS_API_KEY` systemd credential; do not put the key on a command line.
The model list does not prove Voice Design or TTS entitlement. The operator must
also establish the agreed spend limit and provider retention settings.

The existing account-voice discovery is not original Voice Design. Its optional
legacy synthesis CLI remains disabled; it must not be used for original casting.
Cached previews count only after ffmpeg decodes non-silent audio,
the stored hash matches, and the provider ID and decoded audio are distinct.
The catalog is checkpointed after each preview; it does not make the Windows
Welcome voice service available by itself.

`winston_voice_casting.py` implements the original Design and create-from-preview
requests one slot at a time. Before using it, the operator must confirm
entitlement, the total included-credit budget, and a provider-confirmed upper
credit cost per design request. It requires overage to be disabled and explicit
credit, slot and voice-add/edit limits. It reserves the request ceiling before
each design. A lost or ambiguous response blocks **all** further casting until
the operator reconciles the provider account and local catalogue; it is never
automatically repeated. A stale `.casting-lock` also requires the operator to
verify that no casting process is active before recovery. Never put the key on
the command line. The helper has only been tested against synthetic responses.

`winston_voices.py --agent-privacy AGENT_ID` reads only the agent's retention
and recording settings into its output. Zero retention days schedules deletion;
it is not proof of the separately named Enterprise Zero Retention Mode. The
architecture's recording and retention checks must be met before private
conversation, and this read-only helper does not change provider settings.

`winston_voice_service.py` is an uninstalled preview-only candidate. It reads
verified original previews locally, checks the configured PipeWire output node
on each playback and exposes only status, prepare, preview and stop through a
Unix socket. Narration and microphone capture are unavailable. The candidate
job gate exposes those calls only when explicitly configured with both a voice
socket and a single permitted worker ID. The candidate touch publisher can send
first-contact stop to that socket. Socket directory and group permissions must
be restricted to the designated service and worker accounts; no live service,
gate or touch publisher has been changed.

The gate, operator tool and touch publisher use the same state directory (default `/var/lib/winston/jobs`, or `--state-dir` / `WINSTON_STATE_DIR`):

```
queue/<job-id>.json      job offered to the device (published by the operator tool, updated by the gate)
results/<job-id>.json    first result the device reported (gate)
checkins/<device>.json   when the device last connected (gate)
events/<event-id>.json   pending physical event targeted to its enrolled worker and acknowledged there
devices/<device>.json    enrolled device and its approved root names (operator tool only)
requests/<hash>.json     request ID -> job ID + payload fingerprint (operator tool only)
```

Rules the tool enforces:

- **Atomic publishing.** A new job is written under a temporary `.part` name and then hard-linked to `queue/<job-id>.json`, so the gate never reads a half-written request. An existing job file is never overwritten.
- **Request IDs.** Re-running a submission with the same `--request-id` and the same payload returns the existing job and creates no new work. The same ID with a different payload is refused with an error that names the existing job. If a submission is interrupted, re-running the same command completes the same job.
- **Device and root.** The device must be recorded with `device-add`, and the root must be one of its approved names. The Windows worker still checks the root against its own list; the Pi list only stops obviously wrong jobs early.
- **Retrieval** goes to the device that ran the search and only for one of that search's candidates. The worker checks on Windows that the file still exists in the approved root and still has the SHA-256 recorded by the search. **The Pi receives verification metadata (status, path, SHA-256, size), not the file.** File transfer is a later step.
- **Physical events** are targeted by `device`. The touch service accepts `--device` or infers the worker only when exactly one is enrolled. A replay cannot create a second local PC action. Event files are group-readable/writable by `winston-jobs`.

`winston_touch.py` recognises the rhythm on the Pi. The default double-tap interval is 0.5 seconds
and the hold interval is 0.8 seconds. Both are command-line options so the values can be tuned after
the physical hardware check without rebuilding Winston.

Job states shown by `status`:

| State | Meaning |
| --- | --- |
| `queued` | Not collected yet. Check `device last seen`. |
| `running` | Collected; the last progress step is shown. |
| `needs_input`, `waiting_folder` | The worker is waiting on a question or folder on the PC; the text is shown. |
| `lease_expired`, `requeued` | The device went quiet; the job is offered again on reconnect. The worker re-sends a stored result rather than redoing the work. |
| `completed`, `partial`, `failed`, `rejected` | The device's recorded result. `partial` means coverage was incomplete: see `pending` and `unreadable`. |

## Deployment requirement (not part of this change)

The gate runs as the worker account and the tool runs as the operator, so both need to write the state directory. Use one group for both, for example `winston-jobs`. Give the directories mode `2770` (setgid, no sticky bit) so the gate can replace queue files the tool created. Only the forced-command line in the worker account's `authorized_keys` gives the worker key access; this change does not alter that line.

## First physical Genesis search

Run on the Pi as the operator. Replace the placeholders:

- `<device-id>` is the value after `--device` in the worker's `authorized_keys` line (`win-…`).
- `<root-name>` is the folder name shown by `python -m winston.docsearch roots list` on the PC.

```sh
J=/usr/local/lib/winston/winston_jobs.py   # or wherever VS Code deploys it

python3 $J device-add <device-id> --root <root-name> --label "office PC"
python3 $J devices

python3 $J search --device <device-id> --root <root-name> --request-id genesis-coj-2022-2023-1 \
  "Find the files that explain how we calculated the Genesis COJ bills in 2022 and 2023."
#   -> prints the job ID, e.g. job-20261206-1a2b3c4d5e

python3 $J status <job-id>            # repeat until completed / partial / needs_input
python3 $J --json status <job-id>     # the recorded result exactly as the worker sent it

python3 $J retrieve --from-job <job-id> --pick 2 --request-id genesis-coj-2022-2023-1-pick2
python3 $J status <retrieve-job-id>   # ok / changed_since_search / missing ... (metadata only)
```

If a command fails or the connection drops, re-run it with the same `--request-id`. You get the same job back, not a duplicate.

## Tests

`Winston/tests/pi_jobs_test.py` runs the committed gate as a subprocess, the real worker loop, job store and document runners, and this tool's CLI. Everything is in a temporary state directory with synthetic files. Only SSH is replaced, by a local pipe.

## File catalog jobs

The operator can queue `path-search` and `index-status` for a device whose
approved roots are registered with `device-add`. The Windows worker keeps the
derived SQLite catalog local; an integrity-checked administrative snapshot may
also be retained under `/var/lib/winston/indexes`. The worker key cannot create
jobs or replace that snapshot.

## Screen selection and watching

The operator tools are:

```sh
python3 $J watch-screen "Explain what changed while I use the application" \
  --device <device-id> --duration 10 --interval 1
python3 $J describe-selection --device <device-id> \
  --question "Describe the selected control and its surrounding context"
```

`watch-screen` is bounded to 30 seconds and 12 changed frames. It is not a
constant screen monitor.

## Troubleshooting sessions

`troubleshoot` creates one durable job and one question at a time:

```sh
python3 $J troubleshoot "The internet is slow" --device <device-id> \
  --goal "Open the finance portal" --service finance.example

python3 $J status <job-id>
python3 $J troubleshoot-answer <job-id> --reply "same error"
python3 $J troubleshoot-answer <job-id> --action cancel
```

Replies use immutable reply IDs and are acknowledged by the worker. A lost
connection redelivers an unacknowledged answer; an acknowledged answer is not
replayed. The operator remains directly callable while natural-language
routing is not yet wired to translate an arbitrary Craig sentence into this
command.

The troubleshooting job never executes an arbitrary command. Connectivity,
process, service, disk, event-log and screen checks are named read-only
operations in the Windows worker. Process termination, service restart, system
changes and shell text are outside the model's discretion.

## Controlled release entry point

The direct-call release path uses one operator CLI. Run it with no model:

```sh
J=/home/winstonadmin/winston-acceptance-20261207/bin/winston_jobs.py
S=/home/winstonadmin/winston-acceptance-20261207/state-EXAMPLE
D=win-7f64990dd9b7

python3 "$J" --state-dir "$S" --json discover --device "$D"
python3 "$J" --state-dir "$S" --json call doc_search \
  --device "$D" --request-id "search-001" \
  --inputs-json '{"description":"Find the final 2022 Azores Unit 3 statement","folder":"work-documents"}'
python3 "$J" --state-dir "$S" --json status <job-id>
python3 "$J" --state-dir "$S" --json respond <job-id> \
  --reply "The same error is still visible" --reply-id "answer-001"
python3 "$J" --state-dir "$S" --json respond <job-id> \
  --cancel --reply-id "cancel-001"
```

Discovery lists only the registered, enabled release tools. `call` validates a
typed input, pins the target device, records a stable request ID and returns a
structured unavailable result for a known proposed/offline tool. Tools whose
permission is `ask` return a pending proposal. The Windows app shows the exact
action and only its authenticated local UI can release that proposal through
the restricted gate. Approval version 1 is bound to the request, device,
exact payload and expiry; the Windows worker checks it again. Shell,
credentials and arbitrary paths are not part of this interface.

`status` is the audit join between Pi request state and the first result. It
includes the request ID, target device, deliveries, duplicate reports, catalog
version, approval version, progress and structured worker result. `respond` is
only for an interactive job: it durably resumes or cancels the same job.

## Screenworker jobs

Screenwork accepts only typed actions. A file is never opened by an arbitrary
path: `open-file` first resolves and hash-checks an approved search reference.
Edits use the same verification, create a new DOCX/XLSX copy under
`Documents\Winston\Notes`, and never overwrite the source. Summary notes are
UTF-8 `.txt` files in the same folder and are opened with Notepad.

```sh
python3 $J open-file <verified-ref> --device <device-id>
python3 $J edit-copy <verified-ref> --device <device-id> --name "Revised.docx" \
  --changes-json '[{"find":"old","replace":"new","count":1}]'
python3 $J summary-note --device <device-id> --title "Genesis review" \
  --body "..." --source <verified-ref>
```

`open-file`, `edit-copy`, `ocr-file`, `observe-screen`, `watch-screen`,
`describe-selection` and `troubleshoot` need Craige's yes on the PC. The command
prints an approval ID; the job starts once he agrees (`jobs` then lists it).

Each desktop action is durable and attempted by the signed-in user's helper.
The operator receives completion only after that helper reports `done`; an
unavailable desktop remains a visible, explicit failure rather than being
silently attempted through another profile.

## His phone and his voice

- **`winston_phone.py`** serves the page at `/app/` on the same address as WhatsApp. `phone/` holds its files, `passkey.py` checks the fingerprint’s signature and
  `asks.py` words the questions (both live in `Winston/winston/` and are copied here). Phones are added from Settings on the PC. The keys are in
  `jobs/phone/<device>.json`, and only the public half is ever on the Pi.
- **`winston_brain.py`**, **`winston_ears.py`** and **`install_brain.py`** are the local models: Qwen (Apache 2.0) through llama.cpp (MIT), and Whisper (MIT). They go to `/opt/winston/brain` and `/opt/winston/ears`, the model answers only on this Pi (127.0.0.1:8791), and `Set up Winston local models.cmd` installs or removes them (`--remove`). Not connected to anything yet.
- **`winston_voiceid.py`** learns his voice for the job gate. Its parts (sherpa-onnx, Apache 2.0, and WeSpeaker’s ResNet34-LM, CC BY 4.0) go to `/opt/winston/voiceid`. His
  voice is kept as numbers in `/var/lib/winston/voiceid/voice.json`, readable only by the gate’s account. No recording is kept.
- `update_winston.py` installs both, gives the WhatsApp service its folder through `phone.conf`, and lets the gate’s account use the microphones.
