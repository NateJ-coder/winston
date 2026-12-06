# Pi side: job gate and operator tool

| File | Runs as | Purpose |
| --- | --- | --- |
| `winston_job_gate.py` | the Windows worker's SSH key (forced command) | Lets the worker `hello`, `poll`, report `progress` and report a `result` for **its own** jobs. It cannot create jobs. |
| `winston_jobs.py` | the Pi operator (your admin login, later the Pi service) | Records enrolled devices, submits `doc_search` / `doc_retrieve` jobs, shows status and recorded results. Python standard library only. |

Both use the same state directory (default `/var/lib/winston/jobs`, or `--state-dir` / `WINSTON_STATE_DIR`):

```
queue/<job-id>.json      job offered to the device (published by the operator tool, updated by the gate)
results/<job-id>.json    first result the device reported (gate)
checkins/<device>.json   when the device last connected (gate)
devices/<device>.json    enrolled device and its approved root names (operator tool only)
requests/<hash>.json     request ID -> job ID + payload fingerprint (operator tool only)
```

Rules the tool enforces:

- **Atomic publishing.** A new job is written under a temporary `.part` name and then hard-linked to `queue/<job-id>.json`, so the gate never reads a half-written request. An existing job file is never overwritten.
- **Request IDs.** Re-running a submission with the same `--request-id` and the same payload returns the existing job and creates no new work. The same ID with a different payload is refused with an error that names the existing job. If a submission is interrupted, re-running the same command completes the same job.
- **Device and root.** The device must be recorded with `device-add`, and the root must be one of its approved names. The Windows worker still checks the root against its own list; the Pi list only stops obviously wrong jobs early.
- **Retrieval** goes to the device that ran the search and only for one of that search's candidates. The worker checks on Windows that the file still exists in the approved root and still has the SHA-256 recorded by the search. **The Pi receives verification metadata (status, path, SHA-256, size), not the file.** File transfer is a later step.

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
