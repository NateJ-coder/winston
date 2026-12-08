# Navigation index (synced OneDrive / SharePoint folders)

`Winston/winston/navindex.py` lists approved synced company folders. It records **metadata only** and is **read-only**: it never opens, hashes, downloads, moves or renames a file. Online-only placeholders are listed from folder metadata without fetching their contents.

The index is stored at `%LOCALAPPDATA%\Winston\Companion\indexes\nav-index.sqlite` (or `$WINSTON_HOME\indexes\` when that variable is set). It is never stored in the repository. Only the code, this schema and the synthetic example `navindex-example.jsonl` are kept in Git.

## Conventions (same as `fileindex.py` and `docsearch/catalog.py`)

- A root has a stable name. The name must not contain `: / \ #`. Each root also has a display label.
- An item is identified as `root:rel`. `rel` is the POSIX path relative to the root.
- A match is a **navigation lead**, not evidence. Before quoting or attaching a document, Winston retrieves the selected version and verifies it.

## Rules

| Case | Behaviour |
|---|---|
| Consumer (personal) OneDrive | `approve` refuses it. A personal mount nested inside a root is skipped and reported as a boundary. |
| A library mounted inside another root (an OneDrive shortcut to SharePoint) | It is not walked through the outer root. If it is approved, it is listed once under its own root. If not, it is reported as a gap. |
| The same library synced twice (same sync URL) | The second root is marked `duplicate_of` and is not listed again. |
| Rename or move | Detected by NTFS file ID. If that is unavailable, by a unique name+size+mtime match, then by a same-folder size+mtime match. The old ref resolves to `moved_to`. Graph IDs move with the item, but `graph_verified` is reset to false. |
| Same name in different folders | Every match is returned. `same_name_elsewhere` lists the other refs. |
| Unreadable folder, missing root, `--max-items` stop | Recorded in `gaps`, and the root is marked incomplete. Earlier records are kept, so they do not silently disappear. |
| Graph `drive_id` / `item_id` | Empty until `record_graph_ids()` is called after Graph has confirmed the item. They stay verified only while the item is unchanged in place. |

## Item record (`find` lead, `lookup`, JSONL export)

`ref, root, root_label, rel, name, parent, kind (file|folder), extension, size (null for folders), modified (ISO UTC), mtime_ns, availability (local|cloud_only|unknown), pinned, drive_id, item_id, graph_verified, last_seen`

`find` leads also include `same_name_elsewhere[]`, `match_basis` and `verification_required: true`.

## Interface

Python (in-process):

```python
from winston import navindex
navindex.find("AGM minutes 2025", root=None, kind="file", limit=25)  # -> {leads[], caveat, coverage}
navindex.lookup(root, rel)            # record, or {"moved_to": ...}, or None
navindex.check_lead("root:rel")       # as_indexed | changed_since_index | moved | missing | inaccessible
navindex.coverage()                   # per-root counts and gaps
navindex.record_graph_ids(root, rel, drive_id, item_id)   # only after Graph verification
navindex.refresh(roots=None)          # re-list approved roots
```

Command line (every command prints JSON):

```
python -m winston.navindex discover | roots | approve NAME PATH --label TEXT | remove NAME
python -m winston.navindex refresh [--root NAME]
python -m winston.navindex find "QUERY" [--root NAME] [--kind file|folder] [--limit N]
python -m winston.navindex lookup REF | check REF | coverage | export-jsonl DEST
```

Tests: `Winston/tests/test_navindex.py` (synthetic folders; it is included in `run_tests.py`).
