# Winston Microsoft Graph connector

## Current checkpoint

The isolated Pi connector is implemented and tested, but **not signed in**.
There is no existing Winston Entra application/client ID or reusable MSAL token
cache in the repository or Pi sandbox, so Winston will not borrow another
Microsoft application's identity.

Protected account bindings:

| Label | Intended mailbox | Signed-in operation |
| --- | --- | --- |
| `craig-sectionalts` | `craig@sectionalts.co` | pending registration/sign-in |
| `craig-stsec` | `craig@stsec.co` | pending registration/sign-in |

The staged connector hash is
`76c06608b989201b9316b29fc0429b6c6da5ec6a7612a0958d4928ccd56afa59`.
Installed MSAL 1.39.0 receives only resource scopes. A staged regression
reported `["User.Read", "Mail.ReadBasic"]`; MSAL supplies `openid`, `profile`
and `offline_access` itself.

Account metadata is in the Pi-only `private/accounts` directory at mode 0600.
The encrypted token cache and encryption key are also Pi-only at mode 0600.
No token, client secret, message body, subject or private filename is logged.

## Registration required

Create or identify one **Microsoft Entra public client** registration:

1. Choose the tenant containing the intended accounts.
2. Enable public-client/device-code flow.
3. Add delegated Microsoft Graph permissions incrementally.
4. Give Winston the Application (client) ID:

```bash
/home/winstonadmin/winston-acceptance-20261207/graph/.venv/bin/python \
  /home/winstonadmin/winston-acceptance-20261207/graph/graph_connector.py \
  --root /home/winstonadmin/winston-acceptance-20261207/graph/private \
  init --client-id <GUID>
```

No client secret is required. A tenant GUID/domain can replace `common` in an
account record if Microsoft sign-in must be restricted to one tenant.

## Incremental delegated scopes

| Feature | First scopes | Expected admin consent |
| --- | --- | --- |
| Identity | `User.Read` plus `offline_access`, `openid`, `profile` | Usually no |
| Mailbox read | `Mail.ReadBasic` | Usually no; shared mailbox access is still required |
| Mail draft | `Mail.ReadWrite` | Usually no; tenant policy may restrict consent |
| Calendar read | `Calendars.ReadBasic` | Usually no |
| Calendar create | `Calendars.ReadWrite` | Usually no; only for the explicit scheduling workflow |
| OneDrive | `Files.Read` | Usually no for the signed-in user's accessible files |
| SharePoint | `Sites.Read.All` plus selected Drive access | Often tenant-admin consent and site policy |
| Teams chat | `Chat.Read` | Often tenant-admin consent |
| Teams channel | `ChannelMessage.Read.All` | Admin consent expected |

The connector deliberately does not request `Mail.Send`. Ordinary drafts stay
drafts. A later prospect-scheduling workflow uses a separate event-creation
operation, and Microsoft Graph itself sends the invitation when an event with
attendees is created.

## Device-code sign-in

Once the client ID exists:

```bash
PY=/home/winstonadmin/winston-acceptance-20261207/graph/.venv/bin/python
G=/home/winstonadmin/winston-acceptance-20261207/graph
R=$G/private

$PY $G/graph_connector.py --root $R auth craig-sectionalts --feature identity
$PY $G/graph_connector.py --root $R auth craig-stsec --feature identity
```

The command prints Microsoft's own device code and verification URL. Nathan
signs in and completes MFA/consent there. The connector then stores an
encrypted MSAL cache in `$R/cache`; process restart uses `acquire_token_silent`
first.

Repeat `auth --feature` for only the source being tested. A failed renewal
returns `requires_sign_in` for that account; other account/source checks remain
independent.

## Verification

```bash
$PY $G/graph_connector.py --root $R check craig-sectionalts --source identity
$PY $G/graph_connector.py --root $R check craig-sectionalts --source mailbox
$PY $G/graph_connector.py --root $R status craig-sectionalts --feature identity
```

Identity verification reports only object-ID hashes and whether `/me` is the
same Graph object as the requested mailbox. It does not disclose names,
subjects, content or filenames.

Minimal mailbox verification reads one folder row only. Signing in never
authorizes a whole mailbox/history scan.

Selected-source configuration:

```bash
$PY $G/graph_connector.py --root $R source-add LABEL calendar --mailbox ADDRESS
$PY $G/graph_connector.py --root $R source-add LABEL onedrive --drive-id DRIVE_ID
$PY $G/graph_connector.py --root $R source-add LABEL sharepoint \
  --site-id SITE_ID --drive-id DRIVE_ID
$PY $G/graph_connector.py --root $R source-add LABEL chat --chat-id CHAT_ID
$PY $G/graph_connector.py --root $R source-add LABEL channel \
  --team-id TEAM_ID --channel-id CHANNEL_ID
```

Each `check` reads one known/selected item and records only an opaque hash or
opaque `graph:` reference.

## Stable file-reference contract

Claude's future OneDrive/SharePoint indexer and this connector use:

```text
graph:drive:<url-encoded-drive-id>:<url-encoded-item-id>#etag=<url-encoded-etag>&size=<bytes>
```

This reference identifies a remote Graph object and version; it does not claim
that bytes were downloaded. Local file references remain
`<approved-root>:<relative-path>#sha256=<digest>`. The indexer may store either
reference in its source-id field, but may not replace or reinterpret the other
format.

## Forget and recovery

```bash
$PY $G/graph_connector.py --root $R forget craig-sectionalts
```

This removes that account's encrypted token cache and clears its verified
scopes. The other account continues independently.
