# Finish Winston’s Pi voice and personality integration

Work in the Winston mk1 checkout. Use the existing Winston maintenance alias, restricted worker channel, capability catalogue, approval rules and Welcome UI. Start by reading the active launchers, actual touch publisher version, Welcome runtime capabilities, `pi/winston_voices.py`, `pi/setup_provider_credentials.py` and `docs/WINSTON-AI-ARCHITECTURE.md`. Capture which revision and device actually handle a tap. Preserve the signed-in profile, camera choices, mailbox binding and the previous launcher. Use one owner for each gesture and microphone.

## Voice casting

Create a collection of **12 original English butler voices** for Craige. Use the existing twelve slot names. Give each a distinct delivery, varying pace, register, regional colour, warmth and degree of gravel. Include a quietly amused London steward, a measured formal valet, a warm fireside reader and a weathered northern voice. Use descriptive direction without copying an actor’s voice. Offer a separate manner selector for discreet and formal, warm and dry, or concise and direct. Voice and manner must be independently selectable, persisted and honoured in Welcome, live replies and briefings.

Use ElevenLabs’ documented Voice Design and create-from-preview flow where the account permits. Check voice slots, permitted models, remaining credits and agreed limits first. Reuse verified saved IDs and previews on reruns. Preserve other account voices. If a limit prevents creating twelve, present the actual playable count and the specific limit. A catalogue slot, provider label or two names for the same ID cannot count as another voice. Validate every preview by decoding it and comparing duration, SHA-256 and unique provider ID. Use one short original comparison line. Let Craige replay the clips locally without a fresh synthesis charge. Keep the provider key on the Pi in its existing encrypted systemd credential. Perform privileged activation via the operator’s private sudo prompt.

## Runtime

Use these casting directions for the twelve slots. Use the same neutral sentence when auditioning so Craige hears the difference in delivery.

| Voice | Direction |
|---|---|
| Quiet Valet | Mature southern English baritone, soft onset, light grain and deliberate pauses. Easy to hear at low volume. |
| Fireside | Warm mid-low register with rounded vowels. Unhurried, reassuring cadence for the evening. |
| Dry Wit | Light London inflection, textured midrange, quick timing and a restrained smile on the final word. |
| London Steward | Older Londoner, forward resonance and clipped consonants. Direct and amiable. |
| Measured Counsel | Low, steady southern English voice. Give names, dates and figures space to register. |
| Old Library | Airy upper baritone with a weathered edge. Reflective, articulate delivery for longer passages. |
| Night Porter | Close, quiet bass with a little rasp. Gentle attacks and clear word endings. |
| Kindly Butler | Mature Midlands warmth, easy rhythm and a slight lift when offering help. |
| Crisp Morning | Brisk, bright English baritone. Short pauses and clean articulation for the day's first briefing. |
| Weathered Oak | Broad low register, the most gravel in the collection. Patient phrasing without a growl. |
| Understated Northern | Soft Yorkshire inflection, level pitch, economical phrasing and a dry sense of humour. |
| Formal Evening | Polished English diction, smooth lower-middle register, stately pauses and a discreet downward finish. |

Wire the existing Welcome client for prepare, preview, speak and stop to the real Pi voice service. Populate the chooser from its validated catalogue and report current capabilities truthfully. Keep captions and the Windows pilot’s limited local desk commands available during provider outages. Make the fallback explicit. Restore the selected voice and manner after restarting the worker and Pi service.

Bind the live input to the agreed microphone, honour follow-default and pinned choices, and send playback to Winston’s selected output. Check the actual Bluetooth sink and routing on each reconnect. Reuse the existing dispatcher for authenticated tool proposals and deterministic approvals. Maintain simultaneous capture and playback only during an authorised conversation. Follow the architecture document’s retention checks before a real private conversation. One tap controls availability, first contact interrupts active speech, two taps open the desk, three select the screen, and hold asks about a meeting. A successful wake after absence should activate the desk voice without launching Windows Setup. Honour the saved camera-consent gate and meeting/quiet rules. Stop the local fallback before the provider takes ownership of input. Keep microphone audio and client data out of ordinary logs.

## Acceptance on the actual workstation and Pi

Run synthetic tests first. Then use the desktop shortcut and interactive sign-in worker on Craige’s PC. Play each preview, save a non-default voice and manner, restart and recheck both. Verify a physical tap, a synthetic spoken question, an interrupt, a harmless read-only tool result, Bluetooth reconnect, provider outage and recovery. Check audio on the intended speaker. Record machine-observed stream routing separately from Nathan’s listening check. Verify denied camera access opens no camera, resting presence failures stay quiet when that gate is enabled, and meeting mode never opens an extra microphone. Report what actually ran, counts, versions, fallback behaviour and any remaining operator inputs. Preserve the previous working release for rollback.

Provider references: [Design a voice](https://elevenlabs.io/docs/api-reference/text-to-voice/design) and [save a generated voice](https://elevenlabs.io/docs/api-reference/text-to-voice/create).

## Integration checkpoint

- Checkout base: `d3ba542fabbfb899d98c6e5c213af845d08b71e3`; the working tree
  contains substantial pre-existing uncommitted changes. This is not a release.
- Live Pi `winston-touch.service`: active, GPIO17, target `win-bddc37674d8e`.
  Publisher SHA-256:
  `4c557786cc7bba5191de6742ea3e34b346f1ddf262b156eb1d2fa18e81d0932e`.
  It differs from the checked-out candidate
  `4acdc0f4df519305e0b41db08e0eac5e26101b65a0ce471c0b3712e940e4c03d`.
  The live publisher does not have
  the candidate's first-contact interrupt or presence wake code.
- CRAIGETP's current **Winston** desktop shortcut and background worker use
  `Desk-Pilot-D84DD480`; executable SHA-256
  `d84dd480ebfaf37f7d591906f039f32a53daa12963c6e96f8b8bc3e6521c2e00`.
  This differs from the older v4 shortcut described in the morning handoff.
  Neither the shortcut nor the worker was changed.
- Pi PipeWire reported Bluetooth `CH-3432` as the default sink, the webcam as
  the default source, and no active audio streams. This is a routing snapshot,
  not a playback or listening test. No input or output was opened.
- The maintenance account cannot read the encrypted provider credential or
  confirm whether its directory exists; no installed Winston voice service was
  listed. No provider account, credits, slots, entitlement, budget or
  retention settings were verified. No synthesis or account change was made.
- Original Voice Design and create-from-preview requests, verified cached
  preview reuse, budget reservation and ambiguous-response recovery are now
  implemented in source and tested with synthetic provider responses only.
  Casting requires explicit entitlement, a confirmed request-cost ceiling,
  an approved credit budget, free slots and voice-add/edit allowance, and
  provider overage disabled. No account or spending limit has been verified;
  no billable request has been made. The old stock-voice synthesis CLI stays
  disabled. The comparison sentence is repeated to meet the provider's
  100-character minimum.
- An uninstalled Pi candidate is staged under
  `/home/winstonadmin/voice-integration-synthetic-20261208-e/pi`. Its hashes
  match the local source: `winston_voices.py`
  `12cfe7adc55e254e44b5abc29e3824c10bd5f3c169afd5ed73dff6675598a125`;
  `winston_voice_casting.py`
  `50185ac735e99429d772fc085e90551d28be47d3fe91186b752a1c2a5ee8e960`;
  `winston_voice_service.py`
  `1e4c94f544a575e2b827818ec80e678fd6a9b032f93ad3c3e1b7e93eccf73042`;
  `winston_job_gate.py`
  `685a2a1fac4ad064c9b20d8c8cc1cb3b7361e6c47b91bbe0c1fa9f16ea7a32fb`;
  `winston_touch.py`
  `4acdc0f4df519305e0b41db08e0eac5e26101b65a0ce471c0b3712e940e4c03d`;
  `winston_voice_broker.py`
  `689958328a08635727e1e590381c2097c832ace9bd608bc86041a914b32d89fd`;
  `winston_voice_tools.py`
  `5dd5bf61300c712150d74189a98b99133a093dd0d51d0d17071ba80d24ef1c95`;
  `winston_jobs.py`
  `9ba47dd62f9eb53c5b3d850f8301461682c9ec6a89c5697bdb8c29e7b9b62940`.
- The candidate provides cached preview, prepare, stop and catalogue through
  an explicitly configured, single-device restricted gate and Unix socket.
  First contact can stop the Pi preview directly without waiting for a worker
  poll. It opens no microphone and does not provide narration or conversation.
  Its output check requires the configured PipeWire node to be the default
  and targets the inspected node serial. No live service was activated.
- The uninstalled broker uses discovery and the existing dispatcher for
  read-only report searches, stores revisions and call IDs in a private,
  device-bound database, and suppresses superseded results. Its Unix socket
  checks the voice process UID and its client checks the broker process UID.
  The synthetic tests ran both under one Pi account; separate production
  service users and socket permissions still require operator setup and
  cross-user verification. Cancellation stops reporting but does not cancel
  a queued or running search. No approval operation is exposed.
- Client-tool handlers register only search, result and cancellation and have
  been exercised through the socket with a synthetic registry. No real SDK
  session, notice delivery or result display is connected. In the inspected
  ElevenLabs Python SDK revision `b16b782776e905fa84db6f6d785a1ff8d3843a00`,
  model-supplied parameters are expanded after `tool_call_id`, so an input
  field of that name can overwrite the provider's actual ID. The handlers
  therefore cannot yet rely on that ID as an authenticated replay identity.
  Pin and verify a corrected SDK or preserve the envelope ID at the client
  event boundary before connecting a real conversation.
- Welcome now saves speaking voice independently of manner, retains the saved
  selection during an outage, and only displays distinct catalogue entries
  marked playable. The current server reports an empty catalogue and captions
  fallback; the simulated fixture is not provider evidence. A legacy Personalise
  placeholder cannot replace a saved provider voice.
- The Windows microphone meter and local desk listener use a shared admission
  lock. Meeting confirmation blocks the meter, and a timed-out stop retains
  ownership. The local fallback now releases its recognizer before speaking
  and reopens it afterward; a synthetic C# lifecycle test checks that playback
  never overlaps microphone capture, including on recognition failure. This
  does not yet include a Pi provider microphone owner or a physical test.
- Synthetic checks: voice verifier 25/25, casting 9/9, preview service and
  gate 8/8 on Pi including entrypoint restart, broker 9/9 on Pi with a
  synthetic worker and real dispatcher, client-tool handlers 3/3,
  Windows bridge 3/3,
  microphone safety 11/11, fallback lifecycle 1/1, touch 22/22,
  camera consent 10/10, Welcome persistence 11/11, transport correlation 6/6,
  release dispatcher 22/22, Pi jobs 37/37, and Welcome/briefing JavaScript
  26/26. The laptop also reached an isolated Pi gate and empty preview
  service over maintenance SSH; this was a synthetic device, **not** the live
  restricted worker key. Fixture UI saved and restored independent voice and
  manner selections. None of these are physical acceptance.
- An isolated Windows package was built at
  `C:\Users\natha\.copilot\session-state\ed4dba19-f32a-4860-ad50-3a217fd386ae\files\Voice-UI-Candidate-5\dist\Winston\Winston.exe`;
  executable SHA-256:
  `71548bc3181f15a09b79f4e9691bfbf26d63481c92f1f0d77f7c0517ded52c75`.
  The included `DeskVoice.exe` matches the freshly compiled isolated helper:
  `e11f0d9807aa33f0276d865986bdb35ffe373cdd06c677ea632f1fab09470579`.
  Candidate-5 was not launched or deployed, so this is not packaged runtime
  acceptance. Candidate-4 remains available as an earlier isolated build.
- **Still missing:** original provider voices and validated playable count
  (0 verified), service installation and live restricted-channel validation,
  narration, briefing and conversation integration, cross-device microphone
  ownership, privacy retention readback, and all supervised live/physical
  acceptance. Do not promote the staged touch publisher or use private
  conversation until those are complete.
- The Pi PipeWire session is owned by `winstonadmin`, and its runtime directory
  `/run/user/1000` is mode `0700`. A dedicated voice service account cannot
  access that session as currently configured. Service ownership and narrowly
  scoped audio/socket access need coordinated operator setup; do not broaden the
  live runtime directory or replace the active touch service as a shortcut.

## Operator preflight and resume

The local UI safety policy blocked launching a private terminal for the sudo
prompt. From a private terminal on Nathan's laptop, the operator can run this
read-only preflight; enter the sudo password only in the terminal:

```powershell
ssh -t winston-admin 'sudo systemd-run --quiet --wait --pipe --collect --property=LoadCredentialEncrypted=ELEVENLABS_API_KEY:/etc/winston/credentials.encrypted/ELEVENLABS_API_KEY /usr/bin/python3 /home/winstonadmin/voice-integration-synthetic-20261208-e/pi/winston_voices.py --preflight'
```

This transient service does not install or activate Winston and does not
synthesize audio. A missing credential, insufficient permission, or provider
error must be reported as a blocker; do not copy the key into chat. Confirm the
agreed spending limit and provider-confirmed maximum per-design credit charge
separately. Verify zero-day retention and audio saving off before any private
conversation; `--agent-privacy AGENT_ID` performs only the readback. A listed
model does not prove entitlement. Provider documentation says zero days is
scheduled deletion, not proof of Enterprise Zero Retention Mode.

Resume by confirming the provider account, cost ceiling and budget; then
validate actual casting and reconcile any uncertain provider request without
repeating it. Finish the Pi service's narration and conversation, restricted
transport deployment, playback/capture ownership and authenticated proposal
and approval routing. Only after those pass should an operator activate the
service and perform the requested CRAIGETP and physical speaker, microphone,
touch, reconnect and outage checks. Preserve the existing launcher, profile,
mailbox binding, camera settings and rollback throughout.
