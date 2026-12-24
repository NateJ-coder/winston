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

`Winston/tests/test_every_tool.py` puts all 19 live tools through the real path (request, his yes, the Pi's gate, the PC, the result) with invented data. It proves that a tool works once something asks for it. WhatsApp can ask for a file search, an email (draft or send), the Azores report and a preference, and Ask Winston on the PC can ask for an email; the rest can so far only be asked for with `pi/winston_jobs.py call`.
