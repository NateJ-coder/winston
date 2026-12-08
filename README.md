# Winston

A desk companion and personal assistant. Start with [docs/ROADMAP.md](docs/ROADMAP.md) for what works and what is next.

| Folder | What belongs there |
| --- | --- |
| `core/` | Shared logic: cases, job records, tasks, priorities, email reading and drafts. Standard library only. |
| `Winston/` | The Windows worker: tray app, file search, file creation and editing. |
| `pi/` | The job gate and operator tool that run on the Raspberry Pi. |
| `desk/` | The desk screen and its 3D model. |
| `docs/` | The roadmap, plans and design notes. [TOOLS.md](docs/TOOLS.md) lists every tool; `tool-proposals/` holds draft scripts that are not built yet. |

Keep private data out of this folder: mail, the knowledge base, case databases, keys and customer documents. On the PC they live under `%LOCALAPPDATA%\Winston`. The tests use invented data in temporary folders.

Run the offline tests with the worker's Python. They do not touch a running Winston:

```powershell
.\Winston\.venv\Scripts\python.exe run_tests.py
```
