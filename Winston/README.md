# Winston — Windows companion (build 0.1.0)

A small per-user app for the PC. It runs as the signed-in Windows user, lives in the system tray, owns the outbound SSH connection to the Pi, polls the Pi's restricted job interface and runs approved, typed file jobs locally.

**Double-click:** `App\Winston\Winston.exe`, produced by `build.ps1` (see *Rebuild / tests*). `App\` is build output and is not in Git.

The Pi is not enrolled yet, so the app starts in a **clearly labelled local demo**. A striped banner and the “Simulated ·” connection label show this. The Pi, its job queue and the network link are simulated. The window, tray, worker, job store, folder handling, PDF and email work, and drafts on disk are real.

## Try it

1. Double-click `Winston.exe`. Setup opens. Click **Create sample folder…** and pick a location (for example Documents). Winston writes a synthetic “Winston sample - Azores” folder and selects it. To use a different folder, click **Choose folder…**.
2. On **Home**, click **Prepare Unit 3 Azores email draft**. Watch the steps. While it runs, try **Pause** / **Resume** and **Drop connection** / **Restore connection**.
3. Under *Recent jobs*, click **Open draft** (opens in your mail app as an unsent draft) or **Show in folder**. Close the window: Winston keeps running in the tray. Double-click the app again to bring the window back.

Drafts are saved in `Documents\Winston Drafts\<job-id>\`: the `.eml` draft, the combined PDF and `verification.json`. Nothing is sent.

## Lifecycle

| Action | Result |
| --- | --- |
| Close the window | The worker keeps running in the tray. Tray menu: Open, Pause/Resume, Quit. |
| Double-click again | The single-instance check finds the running worker and reopens or focuses its window. A second worker is never started. |
| Pause | Stops polling and holds any running job at its next safe step. The pause persists across restarts. |
| Quit Winston… | Asks for confirmation, then stops the worker and closes the window. |
| Start at sign-in | Offered in Setup. Adds an `HKCU\…\Run` entry with `--background` (tray only, no window). No administrator rights are needed. |

## Connection states shown

| State | Meaning |
| --- | --- |
| Connecting… | The worker is opening the connection. |
| Connected | The worker is polling for jobs. |
| Connection lost — retrying in Ns | Temporary failure. Backoff runs 2, 4, 8, 16, 32 then 60 seconds (capped), with jitter. **Retry now** skips the wait. |
| Paused | The user paused the worker. |
| Device identity changed — setup required | The Pi host key differs from the enrolled key. The worker stops trying until it is re-enrolled. |
| Pi refused this device — setup required | The device key isn't installed on the Pi, or was revoked. |
| Not set up | No Pi enrolled and demo mode is off. |

In demo mode each state is prefixed “Simulated ·”.

## Security design

- **Device key** `%LOCALAPPDATA%\Winston\Companion\device\winston_device_ed25519` is created on first enrollment and ACL-restricted to the user. It is separate from `~/.ssh` and any administrator key; the user's ssh config, agent and known_hosts are bypassed (`-F none`, `IdentityAgent=none`, `IdentitiesOnly`).
- **Host key verification:** enrollment reads the Pi's key with `ssh-keyscan`. The user then types the fingerprint shown on the Pi itself. Only a match is pinned, in the app's own known_hosts. After that `StrictHostKeyChecking=yes`, so a changed key stops the connection.
- **Restricted interface:** on the Pi the key is installed with `restrict,command="…winston-job-gate --device <id>"`, so it can only speak the JSON job protocol (`hello`, `poll`, `progress`, `result`). See `../pi/winston_job_gate.py`.
- **Typed jobs only:** the worker never executes commands from the Pi. Unknown job kinds are rejected.
- **Local window API:** bound to 127.0.0.1, with a per-run random token and Host-header check.
- **No machine details in code:** the Pi address, account, fingerprint, folders and sender mailbox live in `%LOCALAPPDATA%\Winston\Companion\config.json`. The Windows OpenSSH client is located via `%SystemRoot%`.

## Durable jobs (no second output)

- The Pi's job ID is the key in `state.db`. A redelivered or duplicate job that is already complete is never run again; its stored result is re-reported.
- The output folder is named after the job ID and written atomically (`.partial`, then renamed). If `verification.json` for that ID exists, it is reused.
- If the link drops mid-job, local work finishes. The result is held and reported after reconnecting.
- If the folder is renamed or moved, the job waits (“Choose it again in Setup”) and resumes when the folder is reselected.

## Unit 3 Azores checks (job `azores_financials_draft`)

Every PDF in the folder is opened and read; file names are not trusted. A document is accepted only if every page states Unit 3, Azores, a requested year and Status FINAL, and nothing is superseded. Exactly one document per year must be accepted; otherwise the job stops with “needs input”.

The current owner comes from `Owners register.csv` by date, so the previous owner is ignored. PDFs are combined in year order. The page count and per-page years are checked, and source hashes are re-checked before merging. The draft is written, then re-parsed: the actual attachment's SHA-256, page count, page years and recipient must match.

The synthetic sample includes:

- a superseded 2022 DRAFT
- a Unit 13 file (substring trap)
- a **wrong-unit decoy**: named “Unit 3 Azores 2022 accounts” but with Unit 5 pages

## Pi side (pending hardware)

1. Create a worker account on the Pi, for example `winston-worker`. Install `../pi/winston_job_gate.py` as `/usr/local/lib/winston/winston-job-gate` (executable). Its state directory defaults to `/var/lib/winston/jobs` on the system disk.
2. In Setup → *Connect to the Pi*, enter the address, port and worker account, then click **Read Pi identity**.
3. Paste the shown `authorized_keys` line into the worker account's `~/.ssh/authorized_keys`.
4. On the Pi, run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`. Type that fingerprint into Setup and click **Confirm and enroll**.

## Rebuild / tests

From the `Winston` folder of the repository (any location; needs Python 3.14, see `WINSTON_PYTHON` in `build.ps1`):

```powershell
.\build.ps1 -Dev        # creates .venv, installs pinned requirements(-dev).txt, builds App\Winston\Winston.exe
.\.venv\Scripts\python.exe tests\test_azores_job.py
.\.venv\Scripts\python.exe tests\test_docsearch_large_folder.py
```

Dependencies are pinned in `requirements.txt` (runtime + PyInstaller) and `requirements-dev.txt` (adds paramiko and pyflakes for tests). `build.ps1` without `-Dev` installs only the runtime set.

- `tests\lifecycle_demo.py` drives the built exe (requires Winston to be quit first).
- `tests\ssh_loopback_test.py` tests the real Windows OpenSSH client against a local paramiko test server. It needs `WINSTON_HOME` set to a scratch folder.
- `WINSTON_TEST_API=1` lets test scripts pass folder paths instead of using the picker. Normal launches ignore it.

Not in this build: Outlook/Graph, sending, external HDD changes, automatic updates. `winston/filetools.py` (create, edit and combine files) is tested from source but is not a worker job yet.

## Document search tool (`winston.docsearch`)

The tool searches approved folders by description and returns ranked files with page, paragraph or sheet/cell evidence. A separate retrieval step re-verifies the chosen version. It is a callable API (`winston.docsearch.search`, `retrieve`, `register_root`) with a terminal entry point. It never modifies source files.

```powershell
# from the repository's Winston folder; tests\docsearch_demo.py generates "Test fixtures\work-documents"
.\.venv\Scripts\python.exe -m winston.docsearch roots add work-documents "$PWD\Test fixtures\work-documents"
.\.venv\Scripts\python.exe -m winston.docsearch search "Find the final 2022 financial statements for Unit 3 at Azores."
.\.venv\Scripts\python.exe -m winston.docsearch retrieve "<ref printed by search>"
```

Options: `--folder NAME`, `--within SUBFOLDER`, `--json`. `roots add` with an existing name repoints it, for example on another PC. Folder names live in `config.json`, the same `roots` map the worker uses.

- **Windows Search:** Winston queries the SystemIndex through `Search.CollatorDSO` to report each folder's index coverage and to take full-text hits. Hits only set the order in which uncached documents are read, for folders above 500 documents. They never exclude a document, because an index listing does not prove the contents were indexed. On this laptop Windows indexes PDF and DOCX text but not XLSX cell contents.
- **Coverage:** every search reports `coverage` as COMPLETE or PARTIAL, with checked/eligible counts and what remains (deferred, unreadable, folder unavailable). `no_match` is returned only when coverage is complete. `--max-reads N` caps reads per call; the rest are deferred and the next search continues from the cache.
- **Cache:** `%LOCALAPPDATA%\Winston\Companion\docsearch.db` holds text extracted by pypdf, python-docx and openpyxl (formulas included). A file is reread only when its size or modified time changes.
- **Ranking:** the request is parsed generically into:
  - qualified numbers, matched exactly (Unit 3 never matches Unit 13)
  - the years a document is about, read from content (file dates are never used)
  - final/draft/superseded status, only where the document declares it itself
  - capitalised names and topic words
- **Outcomes:** `match`, `ambiguous` (with what distinguishes the files), `no_match` (everything was searched), or `partial_no_match` (a document was unreadable or image-only, or a folder was unavailable).
- **Retrieval statuses:** `ok`, `changed_since_search`, `missing`, `folder_unavailable`, `outside_folder`, `unknown_folder`.
- **Tests:**
  - `tests\test_docsearch_large_folder.py` is the coverage regression: 520 synthetic documents, the production 500 threshold and stubbed Windows Search hits.
  - `tests\docsearch_demo.py` runs on synthetic data with an isolated config and writes `TEST-RESULTS-docsearch.txt`.
- **Not supported yet:** OCR of scanned PDFs, legacy .doc/.xls, .msg/.eml, .txt/.csv, password-protected files, and synonyms beyond a small business thesaurus.

### Worker jobs (document search)

The background worker runs these typed jobs from the Pi job queue, including with the window closed. Both are read-only.

| Kind | Params | Result to the Pi (`summary`) |
| --- | --- | --- |
| `doc_search` | `description`, optional `folder`, `within`, `limit`, `max_reads` | outcome, message, candidates (ref, path, score, why, caveats), distinguish, ruled_out, warnings, coverage (complete, checked, eligible, pending, unreadable) |
| `doc_retrieve` | `ref` | retrieval_status (`ok` / `changed_since_search` / `missing` / `folder_unavailable` …), path, sha256, selected_sha256, size |

- **Partial searches:** a `doc_search` with incomplete coverage finishes with job status `partial`. The Pi sees the pending count.
- **Full report:** the local job store keeps the full report with all evidence.
- **One result per job:** the Pi (simulated and `../pi/winston_job_gate.py`) records the first result for a job ID and counts later duplicate reports without overwriting.
- **Tests:** `tests\worker_docsearch_demo.py` drives the packaged exe in an isolated profile.
