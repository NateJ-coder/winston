# Test results — Winston companion 0.1.0

Run on the development laptop on 4 December 2026. Raw output was written to `TEST-RESULTS-lifecycle.json` and `TEST-RESULTS-ssh-loopback.txt`; those files are regenerated on each run and are not in Git.

Labels:

- **REAL** means the actual component on this laptop.
- **SIMULATED** means the stand-in Pi or network link in demo mode.
- **LOOPBACK** means the real Windows OpenSSH client talking to a local test SSH server, not the Pi.

## A. Built app lifecycle (`App\Winston\Winston.exe`, real user profile) — 25/25 pass

| Area | Check | Label | Observed |
| --- | --- | --- | --- |
| Launch | Starts one worker and opens the window | REAL | 1 process, window titled “Winston” |
| Launch | Runs as the signed-in user | REAL | Windows user of the session |
| Launch | Demo mode clearly labelled | SIMULATED | Banner and “Simulated ·” prefix |
| Setup | Sample folder created and selected | REAL | `Demo samples\Winston sample - Azores` |
| Window | Closing the window leaves the worker running | REAL | Same PID still answering |
| Window | Reopening shows the existing worker | REAL | Second launch exited 0; PID unchanged |
| Window | Launching while open focuses the window | REAL | Still 1 window |
| Pause | Paused worker takes no new work | REAL worker / SIMULATED queue | Job stayed queued for 5 s |
| Pause | Resume picks the job up | REAL | Job ran |
| Pause | Pause mid-job holds at a safe step | REAL | Held at “Inspect documents” for 4 s |
| Connection | Job finishes locally while the link is down; result held | SIMULATED link | Completed, “result not yet reported” |
| Connection | Shows “Connection lost — retrying” with backoff | SIMULATED link | Delays 4 s, then 9 s (2 s × 2ⁿ, ±20 % jitter) |
| Connection | Link restored: reconnects and reports the held result | SIMULATED link | Reported after reconnect |
| Duplicates | Same request again maps to the same job | SIMULATED Pi | Same job ID |
| Duplicates | Pi re-sending the job creates no second output | REAL store / SIMULATED Pi | Deliveries 2, one `.eml` |
| Duplicates | Reopening the app plus redelivery: still one output | REAL | One `.eml` |
| Folder | Renamed folder: job waits and asks for the folder | REAL | “Folder … is not available … Choose it again in Setup” |
| Folder | No partial draft while waiting | REAL | None |
| Draft | Unit and years verified, decoys rejected | REAL | Unit 5 decoy, Unit 13 and superseded DRAFT rejected |
| Draft | Current owner resolved | REAL | Jane Sample (synthetic); previous owner ignored |
| Draft | PDF order and actual attachment verified | REAL | 5 pages, years 2021, 2021, 2022, 2022, 2022; SHA-256 matches |
| Identity | Changed host key stops and shows the setup message | SIMULATED | “Device identity changed — setup required” |
| Sign-in | Start-at-sign-in writes the per-user Run entry | REAL | `…\Winston.exe --background` |
| Sign-in | Turning it off removes it | REAL | Removed (left off) |
| Quit | Quit stops the worker and closes the window | REAL | No process, no window |

The native folder picker was also checked separately in the packaged exe: it opened, and cancelling it left the selection unchanged.

## B. Windows OpenSSH against a loopback server — 10/10 pass

| Check | Observed |
| --- | --- |
| `ssh-keyscan` reads the host key | Fingerprint shown |
| Device key separate from `~/.ssh` | Own key, comment `winston-device-…` |
| Wrong fingerprint refused | Not enrolled |
| Connects with the device key, `StrictHostKeyChecking=yes` | “Connected (Pi over SSH)” |
| Job delivered via the restricted gate, completed, reported | Result file written by the gate |
| Server stopped: retries with growing delays | 2 s, 4 s, 8 s |
| Server restored | Reconnected (outage about 11 s) |
| Server restarted with a different host key | “Device identity changed — setup required” |
| No further attempts while identity changed | None in 12 s |

## C. Offline job unit test — pass

`tests\test_azores_job.py` covers selection, owner, order, attachment, reuse on rerun, and renamed-then-reselected folder.

## Pending hardware tests (not run)

- Real Pi SSH: enrollment against the Pi's actual host key, forced command in `authorized_keys`, gate under the worker account.
- Ethernet cable removal and reinsertion during a job.
- Pi reboot during and between jobs.
- PC sleep and wake with a pending job.
- Start at sign-in after a real sign-out and sign-in.
