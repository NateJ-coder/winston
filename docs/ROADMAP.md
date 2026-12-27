# Winston — architecture and milestones

Winston is a Raspberry Pi 5 desk companion and personal assistant for one principal user. The user can speak at the desk or send a message while away. Winston finds supporting evidence, uses established typed tools, asks focused questions when a decision matters, and reports the actual outcome.

The detailed working plan is kept privately outside this repository. This file holds only the shareable architecture and milestones.

## Architecture

| Part | Where | Responsibility |
| --- | --- | --- |
| Pi service | Raspberry Pi 5 | Conversations, desk UI, touch, audio, scheduler and the durable job queue. Writable job state lives on the system disk. |
| Desk UI | `desk/` | The on-screen companion with an animated 3D model (`desk/assets/Winston_animated_v2.glb`). |
| Shared core | `core/` | Cases, job records, tasks, priorities, email reading and drafts. Runs offline today; not yet called by the Pi service or the worker. |
| Windows worker | `Winston/` | A per-user tray app on the PC. It owns an outbound SSH connection to the Pi, polls a restricted job interface, and runs approved typed jobs on local files. |
| Pi job gate | `pi/winston_job_gate.py` | The forced command behind the worker's SSH key. It speaks only the JSON job protocol: `hello`, `poll`, `progress`, `result`. |

Design rules:

- **Typed jobs only.** The worker never runs commands sent from the Pi. Unknown job kinds are rejected.
- **Device identity.**
  - The worker has its own device key, separate from any administrator key.
  - The Pi host key is verified at enrollment and then pinned.
  - A changed host key stops the connection until the worker is enrolled again.
- **Durable jobs.** The Pi's job ID is the key. Redelivering a job never produces a second output, and the first recorded result wins.
- **Approved folders only.**
  - Files are identified by folder name and relative path.
  - Versions and hashes are checked before use.
  - Results report coverage, ambiguity and files changed since the search.
- **Shared channels.** The desk, messaging and voice channels share the job ID, permissions, tools and history.
- **External input is information, not authority.** An external email or caller can supply information but cannot authorize actions.
- **Explicit deployment.** One repository with a stable `main`, short-lived branches and tags for tested releases. The hosted remote stays private.

## Milestones

Updated 6 December 2026. "Sample data" means invented files and messages, with no real account.

| # | Milestone | Status |
| --- | --- | --- |
| 1 | Windows worker: tray app, reconnect, enrollment, durable jobs | Done |
| 2 | Combine two years of statements into a draft (one fixed job) | Done on sample data |
| 3 | Document search with coverage reporting | Done on sample data |
| 4 | Real Pi and enrolled worker: search and version check end to end | Done 5 December (v0.1.0) on sample data. The file itself is not transferred yet. |
| 5 | Offline core: case memory, case finder, job records, tasks, priorities, briefing, file tools, email drafts | Done on sample data. Not connected to the worker, Pi or desk screen. |
| 6 | Typed conversation that chooses between the tested tools | **Next.** Online AI agreed 7 December 2026. Needs an account and key. |
| 7 | First real sources on the principal's PC: one approved folder, then read email and create drafts | Pending. Needs the Outlook type, sign-in and agreed folders. |
| 8 | Messaging channel and away mode, using the same jobs and priorities | Pending. Needs a messaging account and test handset. |
| 9 | Voice: microphone, touch and speaker on top of the typed conversation | Pending. Needs working audio hardware. |
| 10 | Handover: restart behaviour, updates and rollback | Pending |

Every tool and its status is in [TOOLS.md](TOOLS.md). Drafts for the next ones, and the build order, are in [tool-proposals](tool-proposals/VSCODE-PROMPT.md).

Later ideas are in [PROSPECTIVE-PROJECTS.md](PROSPECTIVE-PROJECTS.md). The design behind case memory is in [context-building](context-building/README.md).

## Known gaps

- The knowledge base is not imported. Its entries should start as "to confirm"; current ownership should come from the property system.
- Cases and their property and unit are still supplied by the caller. Reading them from a new email is part of milestone 6.
- Priorities use fixed rules and word lists. They need tuning with the principal's own examples.
- No OCR, old `.doc`/`.xls` files or password-protected files. Workbooks with charts, images or pivot tables are left for Excel.

## Housekeeping

- The worker stays in `Winston/` while the installed app runs from `Winston/App`. Rename it to `worker/` at the next planned rebuild.
- The Pi scripts moved from `Winston/pi/` to `pi/`. The copies already on the Pi are unaffected.

## Hardware tests still pending

- Network disconnect and Pi reboot recovery
- PC sleep and wake
- Actual start at sign-in

## About the examples

Unit numbers, property and account names, people and email addresses in the tests, fixtures and README examples are **synthetic**. They are generated by `Winston/winston/fixtures.py` and `Winston/tests/docsearch_fixtures.py`, and use `example.com` / `example.invalid` addresses.

## After the first launch

First launch (28 December 2026): WhatsApp, the typed box and the pages on his PC. Not in it: talking at the desk, the camera.

- **Small human sounds.** A dry throat clear when Winston quietly disapproves, now and then a sigh or a small laugh, as cues in the
  text given to his voice. They follow the personality his dad picks in Welcome: rare and dry for formal, more for cheeky, none for
  plain. Never in bad news, in money or legal matters, on a call, or twice in a row. He can turn them up, down or off by saying so.
