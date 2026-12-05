"""Offline checks of the Unit 3 Azores job against the synthetic fixture."""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston.fixtures import create_sample_folder  # noqa: E402
from winston.jobs import azores  # noqa: E402


class Ctx:
    simulated = True

    def __init__(self, root, drafts):
        self.root, self.drafts_dir = root, drafts
        self.sender = {"name": "Winston demo sender", "address": "demo.sender@example.invalid"}
        self.steps = []

    def log(self, t): print("  log:", t)
    def step(self, n): self.steps.append(n)
    def today(self): return dt.date(2026, 12, 4)
    def now_iso(self): return "2026-12-04T00:00:00"
    def root_label(self, r): return "sample"

    def root_path(self, r):
        if not self.root.is_dir():
            raise azores.FolderUnavailable("folder missing")
        return self.root


PARAMS = {"building": "Azores", "unit": "3", "years": [2022, 2021], "root_id": "sample"}


def main():
    tmp = Path(tempfile.mkdtemp(prefix="winston-test-"))
    root = create_sample_folder(tmp)
    ctx = Ctx(root, tmp / "drafts")
    r = azores.run("job-test-1", PARAMS, ctx)
    acc = [d["file"] for d in r["documents_considered"] if d["accepted"]]
    rej = {d["file"]: d["reason"] for d in r["documents_considered"] if not d["accepted"]}
    assert [s["year"] for s in r["sources_in_order"]] == [2021, 2022], r["sources_in_order"]
    assert len(acc) == 2, acc
    assert any("mislabelled decoy" in v for v in rej.values()), rej
    assert any("superseded" in v for v in rej.values()), rej
    assert any("Unit 13" in v for v in rej.values()), rej
    assert r["owner"]["email"] == "jane.sample@example.com"
    assert r["attachment"]["pages"] == 5 and r["attachment"]["page_years"] == [2021, 2021, 2022, 2022, 2022]
    assert Path(r["draft_file"]).exists()
    print("PASS selection, owner, order, attachment:", json.dumps(rej, indent=1))

    # rerun with same job id: no new output
    before = sorted(p.name for p in (tmp / "drafts").iterdir())
    r2 = azores.run("job-test-1", PARAMS, ctx)
    after = sorted(p.name for p in (tmp / "drafts").iterdir())
    assert r2.get("reused_existing_output") and before == after
    print("PASS rerun reuses output:", after)

    # folder renamed -> waiting for folder
    moved = root.with_name(root.name + " (renamed)")
    root.rename(moved)
    try:
        azores.run("job-test-2", PARAMS, ctx)
        raise AssertionError("expected FolderUnavailable")
    except azores.FolderUnavailable:
        print("PASS renamed folder -> FolderUnavailable")
    ctx.root = moved
    r3 = azores.run("job-test-2", PARAMS, ctx)
    assert r3["attachment"]["pages"] == 5
    print("PASS reselected folder completes:", r3["draft_file"])


if __name__ == "__main__":
    main()
