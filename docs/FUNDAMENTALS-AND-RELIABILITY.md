# Winston: fundamentals and reliability

This is a working assessment of the intended assistant and the evidence available on 29 December 2026.
The [roadmap](../WINSTON-ROADMAP.md) describes the longer-term ambition; the
[tool catalogue](../core/winston_core/toollibrary.py) distinguishes live, offline and proposed tools.
Neither a catalogue entry nor a passing simulated test proves a feature works on the installed devices.

## What Winston is for

Winston is intended to be a personal desk assistant who understands natural, sometimes incomplete conversation,
finds relevant evidence, carries out permitted work, explains uncertainty and helps its user through problems.
The Pi handles the desk conversation and coordination; the Windows PC handles its own desktop, approved files
and connected accounts. A request can originate at the desk, from the PC or, where supported, through WhatsApp.

The defining requirements are useful results rather than demonstrations: choose the appropriate existing tool,
carry the user's meaning and relevant context into it, ask only the questions or permissions actually needed,
report what really happened, and recover safely when a component disconnects or a request is interrupted.
External messages, documents, web pages and model responses are evidence, not permission to act.

## Conversation and tool path

1. The Pi detects speech, transcribes locally with Whisper and can optionally use online listening. It checks the
   learned voice separately; an uncertain match is not treated as the owner's voice.
2. The desk service forwards the recognized words and speaker indication to the conversation gateway. Straightforward
   explicit requests may be resolved without a model; otherwise a local planner or Claude selects from the tools
   available to that conversation. Which planner is used depends on configuration and availability, not a proven
   general-purpose complexity classifier.
3. The gateway validates the chosen action, preserves request identity, submits a typed job to the Pi job gate
   and tracks its approval and result. The Windows worker collects permitted jobs and invokes registered code.
4. The result returns through the gate and gateway. The Pi voices the answer with the chosen voice or, when
   available and needed, a stand-in. Conversation history and recent job records support follow-up questions.
5. A result must distinguish an accepted request, work in progress, an actual result, a refusal, a timeout and an
   uncertain outcome. A failed or interrupted action must not be presented as complete or blindly repeated.

The [build-six assessment](BUILD-SIX.md) contains its own claims, test boundaries and device checks. Its tests
frequently play the model's selection or the PC's response; they do not prove the real model chooses correctly.

## Capability areas

| Area | Intended behavior | Evidence and limitations |
|---|---|---|
| Conversation and voice | Natural spoken turns, follow-ups, interruptions, voice recognition and speech output. | A synthetic utterance was correctly transcribed by the installed Pi's local Whisper model. That is not a live microphone, speaker-recognition or spoken-response test. The PC check reported the microphones switched off and the daily online-voice limit exhausted; Piper was present. |
| Tool routing and jobs | Choose an enabled tool, pass the right arguments, honor permissions and report the resulting job. | The gateway, gate and PC worker have offline integration tests. A catalogue/registration matrix alone does not test real model choice or real devices. Desktop actions that may already have occurred must not be retried after interruption. |
| Screen help | Look once, watch a bounded interaction, or highlight a control while the user retains control. | The PC has screen observation, bounded watching and UI Automation/visual pointing. Conversational routes for explicit pointing and ten-second watching are tested with the real gateway and approval gate using simulated PC results. Real highlighting on Craige's screen still requires an approved visual check. |
| Files and documents | Search approved roots, report incomplete coverage, identify the requested file and verify it before use; prepare copies or drafts without overwriting the original. | File searching and attachment paths have offline tests. A navigation-only root search was corrected so it does not return unrelated local roots. Fresh or cloud-only files and inaccessible content may not be indexed or fully checked. |
| Email and calendar | Read the correct mailbox/calendar, remember which source was used, and prepare or send only as authorized. | A real no-match Outlook read completed; that did not test a populated message, calendar, draft, send or every mailbox. Build six adds calendar-source handling and follow-up records, tested with substitutes for Microsoft and the model. |
| Web, WCU and Lookup | Find public information, show a useful source on the PC and, with approval, use supported websites. | Playwright and a browser-task approval path already exist. Lookup dispatch was tested on the real devices; the window was not visually inspected. A queued desktop launch is no longer reported as open before the helper confirms it. A generic launcher for arbitrary installed applications was not found. |
| Memory and context | Carry references such as “that file” and answer questions about prior results without repeating work; eventually connect durable cases, commitments and sources. | Recent conversation, selected files and bounded job records exist and have offline tests. The broader case-memory tools in the catalogue are offline or proposed, not proof of live conversational retrieval. |
| Camera and presence | Show the user the camera feed and support recognition without confusing a decorative face guide with actual landmarks or recognition. | The real Pi webcam was previewed through the PC. The guide is decorative; recognition is a separate pipeline. This preview did not verify live identity recognition, enrollment or Windows Hello. |
| Safety and authorization | Restrict enrolled devices, approved paths and permitted actions; preserve explicit consent and protect secrets and private information. | Screen jobs retain their existing approval gate. Sensitive actions and sign-in shortcuts have separate rules; face matching is not a substitute for starting a sign-in. See the build-six assessment for its limitations. |
| Recovery and updates | Reconnect without duplicating irreversible or one-time work; update the PC and Pi as a compatible pair, with a way back. | Request IDs and one-time desktop recovery have focused tests. The PC must be updated before the Pi for build six compatibility. A staging result is not proof of a switched or healthy deployment. |
| Tools not yet available | Tasks, reminders, case history, arbitrary app launching, sending messages, editing and calling providers should only be claimed when genuinely connected and authorized. | Several catalogue entries are offline or proposed; do not infer availability from a roadmap or the presence of isolated library code. |

## Public open-source references

- [Playwright](https://github.com/microsoft/playwright), Apache-2.0: role-based locators and actionability checks
  are useful for browser work. Winston already uses Playwright; forcing actions or assuming a successful click is unsafe.
- [pywinauto](https://github.com/pywinauto/pywinauto), BSD-3-Clause: UI Automation wrappers and control outlines
  are useful references for Windows. Winston already uses UI Automation through `comtypes` and its own overlay;
  replacing it would not itself repair conversational routing. UIA calls may hang after taking effect.
- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), MIT: typed schemas and call validation
  can improve interoperability with MCP servers. MCP does not decide authorization or ensure the model picks the
  right tool. The current workshop client is not an Outlook MCP and its live server path remains unverified.
- [m365-mcp](https://github.com/standardgauge/m365-mcp), AGPL-3.0: an independent Graph-based MCP server
  advertises delegated sign-in, read-only switches and draft controls. Treat these as claims to audit, not a
  recommendation to connect an account; its license and permission model require review. Microsoft's
  [Work IQ](https://github.com/microsoft/work-iq) is another MCP integration, but its hosted service has
  tenant consent and billing requirements. Neither is installed or verified here.
- [LangGraph](https://github.com/langchain-ai/langgraph), MIT: explicit tool routing, call IDs and error handling
  are useful design references. A new orchestration framework is not required for the fixes above.

## Deployment and acceptance

Changes on `vs-branch` are not evidence that the installed Pi and PC have those changes. Before deployment, build
and check the exact committed version, preserve Claude's work and the camera-guide change, verify a rollback is
available, then update the PC first and the Pi second. The Pi updater needs its administrator password. Do not
silently enable microphones, enroll a face, send mail, bypass screen consent or expose account data in test reports.

After both sides are on the intended version, verify the actual device versions and connectivity, then exercise
speech recognition, tool choice, approval, execution and spoken completion with the user's participation.
Test a screen highlight visually; a bounded watch with consent; a harmless lookup; an approved file search with
coverage; a read-only mailbox and calendar query; and a follow-up that does not repeat the original job. Record
what was real, what was simulated and what could not be tested. Verify any requested action before declaring success.
