"""Normal filepath_search plus company navigation leads and verified draft bytes."""
from __future__ import annotations

import email
import email.policy
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "core"))

from winston import fileindex, navindex  # noqa: E402
from winston.jobs import files  # noqa: E402
from winston.outlook import Microsoft365  # noqa: E402
from winston_core.mail import Drafts  # noqa: E402


RESULTS = []


def check(name, value):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}")


class Context:
    def step(self, _name):
        pass


def main():
    base = Path(tempfile.mkdtemp(prefix="winston-nav-search-"))
    home = base / "home"
    (home / "indexes").mkdir(parents=True)
    local_root = base / "local"
    nav_root = base / "sharepoint"
    local_root.mkdir()
    (nav_root / "Azores" / "2022").mkdir(parents=True)
    (nav_root / "Archive" / "2021").mkdir(parents=True)
    (local_root / "ordinary.pdf").write_bytes(b"local")
    (nav_root / "Azores" / "2022" / "Unit 3 report.pdf").write_bytes(
        b"not read by metadata index"
    )
    (nav_root / "Archive" / "2021" / "Unit 3 report.pdf").write_bytes(
        b"different duplicate"
    )
    db = home / "indexes" / "nav-index.sqlite"
    navindex.approve_root(
        "sts-filing-cabinet", str(nav_root), label="STS Filing Cabinet",
        db_path=db, discovered=[{
            "key": "Business1", "path": str(nav_root),
            "library_url": "https://example.invalid/sites/sts/Docs",
            "library_type": "teamsite", "personal": False,
        }],
    )
    with patch.object(navindex, "index_path", return_value=db):
        navindex.refresh(db_path=db, attr_reader=lambda path: 0x1000 | 0x400000)
    fileindex.register_roots(
        {"work-documents": str(local_root)},
        path=home / "indexes" / "file-catalog.sqlite",
    )
    with patch.dict(os.environ, {
        "WINSTON_HOME": str(home), "WINSTON_NAV_INDEX": str(db),
    }):
        fileindex.refresh("win-test", db_path=home / "indexes" / "file-catalog.sqlite")
        found = files.run_search(
            "nav-job",
            {
                "query": "Azores 2022 Unit 3 report",
                "folder": "sts-filing-cabinet",
                "limit": 10,
            },
            Context(),
        )
    leads = found["summary"]["candidates"]
    intended = next(x for x in leads if x["parent"] == "Azores/2022")
    check("normal search returns duplicate-name navigation leads",
          len(leads) == 1 and intended["same_name_elsewhere"]
          and intended["availability"] == "cloud_only")
    navindex.record_graph_ids(
        "sts-filing-cabinet", intended["rel"], "drive-1", "item-1", db_path=db
    )
    expected = (nav_root / intended["rel"]).read_bytes()
    m365 = Microsoft365(base / "m365")
    account_id = hashlib.sha256("craig@sectionalts.co".encode()).hexdigest()[:16]
    m365.registry[account_id] = {
        "id": account_id, "mailbox": "craig@sectionalts.co",
        "state": "signed_in", "identity": {}, "capabilities": {},
    }
    with patch.object(m365, "_token", return_value="synthetic-token"), \
         patch("winston.outlook.graph", return_value={
             "id": "item-1", "name": intended["name"],
             "size": len(expected), "eTag": "etag-1",
         }), \
         patch("winston.outlook.requests.get", return_value=type(
             "Response", (), {
                 "status_code": 200, "content": expected,
             }
         )()):
        resolved = m365.resolve_navigation(
            "craig@sectionalts.co", intended["ref"], navindex, db_path=db
        )
    check("online-only item resolves through Graph stand-in and verifies bytes",
          resolved["sha256"] == hashlib.sha256(expected).hexdigest()
          and resolved["drive_id"] == "drive-1")
    draft_root = base / "drafts"
    attachment = draft_root / resolved["name"]
    attachment.parent.mkdir(parents=True)
    attachment.write_bytes(resolved["bytes"])
    drafts = Drafts(draft_root)
    draft = drafts.create(
        "nav-draft-1",
        sender={"name": "Winston", "address": "craig@sectionalts.co"},
        to=[{"name": "Synthetic owner", "address": "owner@example.invalid"}],
        subject="Verified attachment",
        body="The selected synthetic report is attached.",
        attachments=[{"path": attachment, "sha256": resolved["sha256"]}],
    )
    parsed = email.message_from_bytes(Path(draft["file"]).read_bytes(), policy=email.policy.default)
    attached = next(parsed.iter_attachments()).get_payload(decode=True)
    check("unsent draft contains exactly the verified Graph bytes",
          attached == expected and draft["sent"] is False)
    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
