# Context building for Winston

## Purpose

Give the desk companion enough sourced history to answer two different questions on its first morning. “What happened on this case?” asks for a timeline. “What do I owe someone today?” asks for current obligations. A message can belong in the timeline for years while its request has already been fulfilled.

This brief covers read-only discovery, a separate working database, and a proposed briefing. [Future projects](../PROSPECTIVE-PROJECTS.md) covers tools that act on that information.

## Starting materials

- The private roadmap records an external mail archive, a backup, and a staged work-only SQLite search index. Verify their identity, scope and coverage locally before use. Manifest counts describe the inventory and do not establish that every message body, attachment or recent reply is available.
- Begin with the approved work index and the archived work messages it can be linked to. Inspect the existing archive notes about style, procedures and open items. Preserve the original notes and identify their source and date. Treat model-written notes as interpretations. Record observable preferences, such as a short greeting or a preference for a summary before attachments, as provisional until supported or confirmed. Give the user a way to correct or retire them.
- Reuse the Windows worker for approved document roots. Its tested physical retrieval path returns verification metadata. Reading additional content requires a supported reader and permission for the selected source. Record partial coverage, offline folders, unreadable scans and changed versions explicitly.
- Treat the raw archive as read-only. Keep the derived case database at a configurable writable data location outside Git. The Pi can host it while the archive drive is mounted read-only. Keep personal exclusions intact. Live accounts and cloud model access are separate integrations.

## Primary sources for context discovery

| Source | Question it can help answer |
| --- | --- |
| WeConnectU | Which property, unit, owner or tenant was involved at the relevant date? Verify the available reports, historical coverage and permitted read access. |
| Outlook | Who requested, acknowledged or followed up on the work? Track coverage per mailbox, starting with the existing work archive. |
| Teams | Did an authorized conversation record a decision, a correction or a link to supporting material? Keep the message date and thread reference. |
| OneDrive | Which working documents and versions were available to the user? |
| SharePoint | Where is the shared report, invoice or set of minutes, and which version supports the answer? |
| Local PC files and folders | What additional working papers exist in approved folders, and which are copies of material already found? |

Track which sources were searched and which were unavailable. A shared file linked from Teams, synced to the PC and attached to email may be one document with several references. Preserve the references and compare versions before counting independent evidence.

After the fixture checkpoint, study both a narrow request and a broad property-year question using available approved sources. Record how each supporting fact was discovered and what remained ambiguous before turning that method into a reusable tool. WhatsApp Business chat-history ingestion is deferred. These six source roles define the discovery scope; the fixture checkpoint runs offline.

## What the database remembers

| Record | Contents |
| --- | --- |
| Source and coverage | Mailbox or approved folder, stable source ID, original date, version or hash where available, evidence location, last successful scan, how far the source itself is current, and gaps |
| Case | A continuing matter linked to a property or unit, participants with their roles, relevant threads, document versions, and dated events |
| Evidence and interpretation | The specific message or document passage that supports a claim, who supplied it, and whether it is observed, inferred, disputed or user-confirmed |
| Action | The request, responsible person, due date if known, related case, status and evidence for the latest change. Distinguish candidate, open, waiting, completed and cancelled |
| Conversation and preferences | Link each outstanding question to its case and action so a later reply can resume it. Store one-message instructions separately from standing preferences |

## How a review works

1. Read the newest available work correspondence first. Follow replies and references backward when they explain an active matter. Use thread IDs, participants, property and unit identifiers, dates and document contents as evidence. Keep ambiguous matches separate for review.
2. Save dated events and their source links before building a summary. Match a request with later replies, attachments, acknowledgements and corrections. An old unanswered request is a candidate with unknown status. Archive text by itself cannot authorize a send or change.
3. Support reruns and interrupted scans. Reuse stable source IDs, checkpoint progress and update changed records without duplicating cases or reopening completed actions. Preserve the reason for a correction, including an offline conversation reported by the user.
4. Produce a short briefing ordered by urgency and strength of evidence. For each suggestion show what changed, why it matters, the proposed action, and how current the sources are. Reminders require an active obligation and a due or follow-up rule. Missing evidence alone does not generate a reminder.

## First checkpoint for VS Code

Use a synthetic dispute with a request for two statements, an unrelated document for a similarly named property, a later acknowledgment and a user correction. Exercise the tools directly before adding conversational tool selection. Show that:

- The timeline cites the original request and acknowledgment. The wrong property stays out.
- With the acknowledgment withheld, the briefing reports an uncertain outcome and the archive cutoff. With it present, the request is closed.
- “I handled it by phone” closes a pending task and survives restart and re-indexing. A duplicate scan adds no duplicate event or reminder.
- An instruction to copy someone on one reply has no effect on future recipients. A deliberately standing preference can be updated.
- A disconnected source reports its last known coverage. The briefing can run on fixtures without account credentials, external messages or edits to source files.

Completion means the same case produces a sourced historical answer and a defensible current-action list. Report which sources were actually exercised and which still need a live check.
