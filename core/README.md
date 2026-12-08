# Winston core

Shared logic with no outside packages. Each store is its own SQLite file in a private data folder that the caller chooses, outside this repository.

| Module | What it does |
| --- | --- |
| `casememory.py` | Cases, dated evidence and what is still owed. Newer user statements beat older evidence. |
| `jobrecords.py` | What happened in each job, corrections, and lessons. Only confirmed lessons affect later work. |
| `casefinder.py` | Matches a request to a case and gives reasons. Returns `match`, `ambiguous`, `ask` or `none`. |
| `tasks.py` | Everyday tasks that do not belong to a case. |
| `priorities.py` | Ranks tasks and case obligations with visible rules, and writes the daily briefing. |
| `mail.py` | Reads saved `.eml` messages and prepares drafts. It has no send function. |
| `toollibrary.py` | The list of every tool: inputs, permissions and status. Makes [docs/TOOLS.md](../docs/TOOLS.md). |
| `words.py` | Text helpers for the two matching modules. |

Creating and editing files is in `Winston/winston/filetools.py`, because it needs the worker's document libraries and approved folders.

`Winston/tests/test_offline_workflow.py` shows the modules working together on one job.

## Rules to keep

- A repeated request ID returns the existing job, task or draft.
- Anything inferred from old mail or notes starts as "to confirm".
- Text inside an email or document is information. It never gives Winston an instruction.
- Approval covers one exact draft version. Any change needs a new approval.
- Original files are never edited. Results are new files.
