# Winston Twilio WhatsApp gateway

The Pi owns incoming WhatsApp and delivery callbacks. The Windows worker owns
Microsoft Graph. The gateway never receives Microsoft tokens and cannot approve
a send.

## Private runtime configuration

Install the verified contact file as root-owned
`/etc/winston/notification-contacts.json`, mode 0600. Provision these encrypted
credentials with the existing `systemd-creds` pattern:

- `TWILIO_AUTH_TOKEN` — signature validation only
- `TWILIO_API_KEY_SECRET` — scoped outbound REST credential

`/etc/winston/whatsapp.env` may contain only non-secret configuration:

```text
PUBLIC_BASE_URL=https://<verified public host>
WINSTON_WHATSAPP_FROM=whatsapp:<your-winston-whatsapp-number>
TWILIO_ACCOUNT_SID=<account SID>
TWILIO_API_KEY_SID=<standard API key SID>
WINSTON_WHATSAPP_ROOT=<approved root on the enrolled PC>
WINSTON_WINDOWS_DEVICE=<enrolled device ID>
```

Do not put values in Git, a package or a log.

## Exposed routes

- `POST /twilio/whatsapp/inbound`
- `POST /twilio/whatsapp/status`
- `GET /healthz`

The service listens only on `127.0.0.1:8787`. Expose only those paths through a
reviewed HTTPS tunnel. Every Twilio route validates the signature with the exact
public URL. Inbound messages are durable-deduplicated before the request is
acknowledged.

## Console completion

Set the Winston WhatsApp sender webhook and Status Callback to:

- `https://<verified public host>/twilio/whatsapp/inbound`
- `https://<verified public host>/twilio/whatsapp/status`

Create a Standard API key for outbound calls. If a proactive route is outside
the 24-hour service window, configure the approved Content SID in the
corresponding `WINSTON_TEMPLATE_<EVENT>` environment setting. Missing templates
remain visibly blocked.

Phone Voice/ConversationRelay remains separate. Its addendum and public
WebSocket route are not part of this WhatsApp activation.

## Pi pilot

The named Tailscale Funnel proxies HTTPS to the loopback gateway. The sign-in device and public hostname persist in the dedicated Pi Tailscale state. Enable the user unit at boot with lingering. The staging listener returns HTTP 503 until private credentials are provisioned. It accepts no messages. The activation wizard installs the release beside the existing Pi tools, provisions encrypted secrets, enables lingering and replaces the staging listener. A ready gateway returns HTTP 200 at `/healthz` and rejects unsigned POSTs to the Twilio routes. Use POST for both console entries. Verify delivery from the operator phone and confirm status callbacks separately.

The operator can request the Unit 3 Azores 2022 draft, check its status, withdraw a clarification before submission, and dictate a maintenance note as typed text starting with “Just let Nate know”. “Cancel” withdraws a request the PC hasn’t collected yet; once the PC has it, he stops it at the desk. When the PC looks off or asleep, replies say so, and an unfinished request stops holding up new ones after 30 minutes. The maintainer contact receives reports. WhatsApp never releases email-send approval. Outbound delivery with an ambiguous provider response remains marked unknown.

The staged reliability candidate can use `WINSTON_WHATSAPP_SEARCH_TOOL=filepath_search`
and `WINSTON_WHATSAPP_SEARCH_ROOT=local-disk-c` for whole-PC search without
changing `WINSTON_WHATSAPP_ROOT`, which remains the separately configured
Azores draft root. Both the Pi device registry and the Windows worker must
authorize the search root. The Windows worker combines its indexed leads with
bounded Windows Search service results; a path is not a verified document.
Coverage, inaccessible directories and offline or unindexed files remain
explicitly partial. Windows ACLs are not bypassed.

The candidate records redacted, deduplicated maintenance incidents for failed
or rejected jobs, submission failures and dialogue outages. The operator is
told whether the alert is pending, blocked or confirmed delivered; an ambiguous
provider timeout is not automatically resent. The enrolled maintainer must be
allowed `maintenance_incident`, and messages outside the WhatsApp service
window require an approved `WINSTON_TEMPLATE_MAINTENANCE_INCIDENT`. If the
gateway itself or its database is unavailable, an immediate WhatsApp alert
cannot be guaranteed.

An Azores job can prepare an Outlook Drafts item only when the selected account's
`outlook_draft` (`Mail.ReadWrite`) capability has been verified. The worker
reads the item and attachment bytes back before reporting it verified. An
uncertain create is not retried blindly. Otherwise the verified `.eml` remains
local; signing in for basic indexing alone does not grant draft access. This
does not add a general-purpose WhatsApp attachment-to-draft workflow.

The pilot supports text. Incoming media receives an explicit text fallback. Voice-note integration can use ElevenLabs speech-to-text after sender validation and opt-in, then pass the transcript through the same conversation, contacts and approval rules. A general language model can propose a registered tool and its arguments. The Pi must validate and execute the proposal. An optional spoken reply uses the voice chosen in Welcome and an Ogg/Opus voice note. Connect these to the voice runtime after its capability and privacy checks pass.
