# VS Code assignment

**Completed 6 December 2026.** The result is `core/winston_core/casememory.py`, tested by `core/tests/test_casememory.py`. Kept for reference.

Read `docs/context-building/README.md` in the Winston mk1 repository. Implement and test its first checkpoint on this laptop. Start by inspecting the existing Python worker, search results, fixture builders and test conventions. Reuse what fits. Preserve the two new planning documents and any other worktree changes.

Build a small local case database that can ingest synthetic email and document evidence, record a user's dated correction, and answer two questions for a selected case. What happened, with links back to the evidence? What still needs doing, as of the last covered date? A directly callable Python entry point is sufficient.

Run the same fictional dispute in stages. Start with a request for two statements, one misleading file from another property and an archive cutoff. Show the unknown outcome. Add a later acknowledgment and demonstrate closure. In a separate run, close the request with a phone update from the user. Restart and reimport the older evidence. The correction must survive and the obligation must stay closed. Cover the README's remaining checks for source availability, duplicate events, and one-off versus standing instructions.

Use synthetic fixtures and a temporary database for this checkpoint. Keep originals and live profiles untouched. The archive import, Pi deployment and external accounts are later integration steps. Finish by reporting the files changed, a repeatable test command, actual pass/fail results, and the timeline and current obligations produced for the sample case. Identify anything still unverified.
