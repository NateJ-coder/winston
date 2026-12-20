#!/usr/bin/env python3
"""Incremental delegated Microsoft Graph connector for the Pi.

No client secret is used. Authentication is device-code MSAL and the serialised
token cache is encrypted at rest with a machine-local key (mode 0600). Every
operation is bound to an account label and one configured mailbox/drive root.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone as dt_timezone
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse


DEFAULT_ROOT = Path("/home/winstonadmin/winston-acceptance-20261207/graph")
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPE_SETS = {
    "identity": ["User.Read"],
    "mail_read": ["Mail.ReadBasic"],
    "mail_readwrite": ["Mail.ReadWrite"],
    "calendar_read": ["Calendars.ReadBasic"],
    "calendar_write": ["Calendars.ReadWrite"],
    "files_read": ["Files.Read"],
    "sites_read": ["Sites.Read.All"],
    "chat_read": ["Chat.Read"],
    "channel_read": ["ChannelMessage.Read.All"],
}


class GraphConnectorError(RuntimeError):
    pass


def _atomic_json(path: Path, value: dict, mode=0o600):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.part")
    tmp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def graph_reference(source: str, owner: str, item_id: str, *, etag="", size=None) -> str:
    """Opaque Graph identity; intentionally independent of file-index storage."""
    base = (
        "graph:"
        + ":".join(
            quote(str(part), safe="-._~")
            for part in (source, owner, item_id)
        )
    )
    parts = []
    if etag:
        parts.append("etag=" + quote(str(etag), safe=""))
    if size is not None:
        parts.append("size=" + str(int(size)))
    return base + (("#" + "&".join(parts)) if parts else "")


@dataclass
class Account:
    label: str
    mailbox: str
    tenant: str
    scopes: list[str]


class GraphConnector:
    def __init__(
        self, root: Path, client_id: str | None = None, *,
        require_client: bool = True,
    ):
        self.root = Path(root)
        self.config_path = self.root / "config.json"
        self.accounts_dir = self.root / "accounts"
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        self.config = _load_json(self.config_path)
        if client_id:
            self.config = {
                **self.config,
                "client_id": client_id,
                "authority": (
                    self.config.get("authority")
                    or "https://login.microsoftonline.com/common"
                ),
                "updated_at": time.time(),
            }
            _atomic_json(self.config_path, self.config)
        if require_client and not self.config.get("client_id"):
            raise GraphConnectorError(
                "Missing WINSTON_GRAPH_CLIENT_ID. Register the Winston public "
                "client app before Microsoft sign-in."
            )
        self.client_id = self.config.get("client_id")
        self.authority = self.config.get(
            "authority", "https://login.microsoftonline.com/common"
        )

    def add_account(self, label: str, mailbox: str, *, tenant="common") -> dict:
        if not label or any(c in label for c in "/\\:#"):
            raise GraphConnectorError("Invalid account label")
        if not mailbox or "@" not in mailbox:
            raise GraphConnectorError("Give the intended mailbox address")
        account = {
            "label": label,
            "mailbox": mailbox.casefold(),
            "tenant": tenant,
            "scopes": [],
            "created_at": time.time(),
            "verified": {},
        }
        path = self.accounts_dir / f"{label}.json"
        if path.exists():
            stored = _load_json(path)
            if stored["mailbox"] != account["mailbox"]:
                raise GraphConnectorError(
                    f"Account {label!r} is already bound to another mailbox"
                )
            return stored
        _atomic_json(path, account)
        return account

    def account(self, label: str) -> dict:
        path = self.accounts_dir / f"{label}.json"
        value = _load_json(path)
        if not value:
            raise GraphConnectorError(f"Unknown account {label!r}")
        return value

    def scopes_for(self, feature: str) -> list[str]:
        if feature not in SCOPE_SETS:
            raise GraphConnectorError(f"Unknown scope set: {feature}")
        scopes = list(dict.fromkeys([
            *SCOPE_SETS["identity"],
            *SCOPE_SETS[feature],
        ]))
        reserved = {"offline_access", "openid", "profile"}
        return [scope for scope in scopes if scope not in reserved]

    def _protected_cache(self, label: str):
        from cryptography.fernet import Fernet

        cache_dir = self.root / "cache"
        cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(cache_dir, 0o700)
        key_path = cache_dir / f"{label}.key"
        cache_path = cache_dir / f"{label}.token-cache"
        if not key_path.exists():
            key_path.write_bytes(Fernet.generate_key())
            os.chmod(key_path, 0o600)
        return Fernet(key_path.read_bytes()), cache_path

    def _msal_app(self, label: str):
        import msal

        account = self.account(label)
        cache = msal.SerializableTokenCache()
        cipher, cache_path = self._protected_cache(label)
        if cache_path.exists():
            try:
                cache.deserialize(cipher.decrypt(cache_path.read_bytes()).decode("utf-8"))
            except Exception as exc:
                raise GraphConnectorError(
                    f"Protected token cache for {label!r} cannot be read"
                ) from exc
        app = msal.PublicClientApplication(
            self.client_id,
            authority=(
                "https://login.microsoftonline.com/" + account.get("tenant", "common")
            ),
            token_cache=cache,
        )
        return app, cache, cipher, cache_path

    def _save_cache(self, cache, cipher, path):
        if cache.has_state_changed:
            path.write_bytes(cipher.encrypt(cache.serialize().encode("utf-8")))
            os.chmod(path, 0o600)

    def authenticate(self, label: str, feature: str, callback=print) -> dict:
        app, cache, cipher, cache_path = self._msal_app(label)
        scopes = self.scopes_for(feature)
        accounts = app.get_accounts()
        result = (
            app.acquire_token_silent(scopes, account=accounts[0])
            if accounts else None
        )
        renewed_silently = result is not None and "access_token" in result
        if not renewed_silently:
            flow = app.initiate_device_flow(scopes=scopes)
            if "user_code" not in flow:
                raise GraphConnectorError(
                    "Microsoft did not return a device-code sign-in flow"
                )
            callback(flow["message"])
            result = app.acquire_token_by_device_flow(flow)
        self._save_cache(cache, cipher, cache_path)
        if "access_token" not in result:
            raise GraphConnectorError(
                result.get("error_description")
                or result.get("error")
                or "Microsoft sign-in did not complete"
            )
        account = self.account(label)
        account["scopes"] = sorted(set(account.get("scopes") or []) | set(scopes))
        account["last_sign_in"] = time.time()
        _atomic_json(self.accounts_dir / f"{label}.json", account)
        return {
            "account": label,
            "mailbox": account["mailbox"],
            "renewed_silently": renewed_silently,
            "expires_in": result.get("expires_in"),
            "scopes": scopes,
        }

    def silent_status(self, label: str, feature: str) -> dict:
        started = time.monotonic()
        app, cache, cipher, cache_path = self._msal_app(label)
        accounts = app.get_accounts()
        result = app.acquire_token_silent(
            self.scopes_for(feature), account=accounts[0]
        ) if accounts else None
        self._save_cache(cache, cipher, cache_path)
        return {
            "account": label,
            "silent": bool(result and "access_token" in result),
            "requires_sign_in": not bool(result and "access_token" in result),
            "duration_ms": round((time.monotonic() - started) * 1000),
        }

    def token(self, label: str, feature: str) -> str:
        app, cache, cipher, cache_path = self._msal_app(label)
        accounts = app.get_accounts()
        result = (
            app.acquire_token_silent(self.scopes_for(feature), account=accounts[0])
            if accounts else None
        )
        self._save_cache(cache, cipher, cache_path)
        if not result or "access_token" not in result:
            raise GraphConnectorError(
                f"{label}: Microsoft sign-in or consent is required for {feature}"
            )
        return result["access_token"]

    def graph(self, label: str, feature: str, method: str, path: str, **kwargs):
        import requests

        account = self.account(label)
        url = path if path.startswith("https://graph.microsoft.com/") else GRAPH + path
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com":
            raise GraphConnectorError("Graph request must stay on graph.microsoft.com")
        response = requests.request(
            method,
            url,
            headers={"Authorization": "Bearer " + self.token(label, feature)},
            timeout=30,
            **kwargs,
        )
        if response.status_code >= 400:
            # A proxy or gateway can answer with HTML; report the status rather than crash on it.
            try:
                body = response.json() if response.content else {}
            except ValueError:
                body = {}
            error = body.get("error") if isinstance(body, dict) else None
            code = (error if isinstance(error, dict) else {}).get("code", str(response.status_code))
            raise GraphConnectorError(
                f"{label} {feature}: Microsoft Graph returned {code}"
            )
        if response.status_code == 204:
            return {}
        return response.json()

    def verify_identity(self, label: str) -> dict:
        me = self.graph(
            label, "identity", "GET",
            "/me?$select=id,displayName,userPrincipalName,mail"
        )
        account = self.account(label)
        target = quote(account["mailbox"], safe="@.")
        mailbox = self.graph(
            label, "identity", "GET",
            f"/users/{target}?$select=id,displayName,userPrincipalName,mail"
        )
        topology = "same mailbox" if me["id"] == mailbox["id"] else "separate mailbox or delegation"
        result = {
            "account": label,
            "signed_in": True,
            "requested_mailbox": account["mailbox"],
            "signed_in_identity_sha256": hashlib.sha256(
                str(me.get("userPrincipalName") or me["id"]).casefold().encode()
            ).hexdigest()[:16],
            "mailbox_identity_sha256": hashlib.sha256(
                str(mailbox.get("userPrincipalName") or mailbox["id"]).casefold().encode()
            ).hexdigest()[:16],
            "same_object": me["id"] == mailbox["id"],
            "topology": topology,
        }
        self._save_verification(label, "identity", result)
        return result

    def verify_mailbox(self, label: str) -> dict:
        account = self.account(label)
        mailbox = quote(account["mailbox"], safe="@.")
        data = self.graph(
            label, "mail_read", "GET",
            f"/users/{mailbox}/mailFolders?$select=id,displayName,totalItemCount&$top=1"
        )
        result = {
            "account": label,
            "mailbox": account["mailbox"],
            "operation": "selected mailbox minimal folder read",
            "folder_read": bool(data.get("value")),
            "items_disclosed": 0,
            "coverage": "one folder row only",
        }
        self._save_verification(label, "mail", result)
        return result

    def set_source(self, label: str, kind: str, **identity) -> dict:
        allowed = {
            "calendar": {"mailbox"},
            "onedrive": {"drive_id"},
            "sharepoint": {"site_id", "drive_id"},
            "chat": {"chat_id"},
            "channel": {"team_id", "channel_id"},
            "prospective_scheduling": {
                "policy_id", "mailbox", "enabled", "duration_minutes", "timezone",
                "work_start", "work_end", "buffer_minutes",
            },
        }
        if kind not in allowed or set(identity) != allowed[kind]:
            raise GraphConnectorError(
                f"{kind} needs exactly: {', '.join(sorted(allowed.get(kind, ())))}"
            )
        account = self.account(label)
        account.setdefault("sources", {})[kind] = dict(identity)
        _atomic_json(self.accounts_dir / f"{label}.json", account)
        return account["sources"][kind]

    def verify_calendar(self, label: str) -> dict:
        account = self.account(label)
        mailbox = (account.get("sources", {}).get("calendar") or {}).get("mailbox")
        if not mailbox:
            raise GraphConnectorError("Configure the approved scheduling mailbox")
        start = time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime())
        end = time.strftime(
            "%Y-%m-%dT00:00:00Z",
            time.gmtime(time.time() + 24 * 60 * 60),
        )
        query = urlencode({
            "startDateTime": start, "endDateTime": end, "$top": 1,
            "$select": "id,start,end,showAs",
        })
        data = self.graph(
            label, "calendar_read", "GET",
            f"/users/{quote(mailbox, safe='@.')}/calendarView?{query}",
        )
        result = {
            "account": label, "mailbox": mailbox,
            "operation": "24-hour free/busy minimal read",
            "read_worked": True,
            "events_disclosed": 0,
        }
        self._save_verification(label, "calendar", result)
        return result

    def verify_file_source(self, label: str, kind: str) -> dict:
        source = (self.account(label).get("sources", {}) or {}).get(kind)
        if not source:
            raise GraphConnectorError(f"Configure the selected {kind} source")
        if kind == "onedrive":
            path = f"/drives/{quote(source['drive_id'], safe='')}/root/children"
        elif kind == "sharepoint":
            path = (
                f"/sites/{quote(source['site_id'], safe='')}/drives/"
                f"{quote(source['drive_id'], safe='')}/root/children"
            )
        else:
            raise GraphConnectorError("File source must be onedrive or sharepoint")
        data = self.graph(
            label, "files_read", "GET",
            path + "?$top=1&$select=id,name,etag,size,file,folder,parentReference",
        )
        item = (data.get("value") or [{}])[0]
        result = {
            "account": label, "source": kind,
            "drive_id_sha256": hashlib.sha256(
                source["drive_id"].encode()
            ).hexdigest()[:16],
            "known_item_read": bool(item),
            "reference": graph_reference(
                "drive", source["drive_id"], item.get("id", "unknown"),
                etag=item.get("etag"), size=item.get("size"),
            ) if item else None,
            "content_disclosed": 0,
        }
        self._save_verification(label, kind, result)
        return result

    def verify_teams_source(self, label: str, kind: str) -> dict:
        source = (self.account(label).get("sources", {}) or {}).get(kind)
        if not source:
            raise GraphConnectorError(f"Configure the selected Teams {kind}")
        if kind == "chat":
            feature = "chat_read"
            path = f"/chats/{quote(source['chat_id'], safe='')}/messages?$top=1&$select=id,createdDateTime"
        elif kind == "channel":
            feature = "channel_read"
            path = (
                f"/teams/{quote(source['team_id'], safe='')}/channels/"
                f"{quote(source['channel_id'], safe='')}/messages"
                "?$top=1&$select=id,createdDateTime"
            )
        else:
            raise GraphConnectorError("Teams source must be chat or channel")
        data = self.graph(label, feature, "GET", path)
        item = (data.get("value") or [{}])[0]
        result = {
            "account": label, "source": kind,
            "known_item_read": bool(item),
            "message_id_sha256": hashlib.sha256(
                str(item.get("id", "")).encode()
            ).hexdigest()[:16] if item else None,
            "content_disclosed": 0,
            "admin_consent_possible": kind == "channel",
        }
        self._save_verification(label, kind, result)
        return result

    def create_draft(
        self, label: str, *, to: list[str], subject: str, body: str,
        request_id: str, source_message_id: str | None = None,
    ) -> dict:
        """Create one ordinary unsent draft in the account-bound mailbox."""
        account = self.account(label)
        if not to or len(to) != len({address.casefold() for address in to}):
            raise GraphConnectorError("Give at least one unique draft recipient")
        if not subject.strip() or not body.strip():
            raise GraphConnectorError("A draft needs a subject and body")
        ledger = self.root / "ledgers" / label / f"{request_id}.json"
        if ledger.exists():
            prior = _load_json(ledger)
            return prior | {"existing": True}
        payload = {
            "subject": subject.strip(),
            "body": {"contentType": "Text", "content": body.strip()},
            "toRecipients": [
                {"emailAddress": {"address": address}}
                for address in to
            ],
            "isDraft": True,
            "internetMessageHeaders": [{
                "name": "X-Winston-Request-Id",
                "value": request_id,
            }],
        }
        mailbox = quote(account["mailbox"], safe="@.")
        path = (
            f"/users/{mailbox}/messages/{quote(source_message_id, safe='')}/createReply"
            if source_message_id
            else f"/users/{mailbox}/messages"
        )
        if source_message_id:
            payload = {"message": payload, "comment": body.strip()}
        saved = self.graph(label, "mail_readwrite", "POST", path, json=payload)
        record = {
            "request_id": request_id,
            "mailbox": account["mailbox"],
            "draft_id": saved.get("id"),
            "is_draft": True,
            "sent": False,
        }
        _atomic_json(ledger, record)
        return record | {"existing": False}

    def enable_prospective_scheduling(
        self, label: str, *, policy_id: str, mailbox: str, duration_minutes: int,
        timezone: str, work_start: str, work_end: str, buffer_minutes: int = 15,
    ) -> dict:
        if not 15 <= duration_minutes <= 180:
            raise GraphConnectorError("Meeting duration must be 15-180 minutes")
        policy = {
            "policy_id": policy_id,
            "mailbox": mailbox.casefold(),
            "enabled": True,
            "duration_minutes": duration_minutes,
            "timezone": timezone,
            "work_start": work_start,
            "work_end": work_end,
            "buffer_minutes": buffer_minutes,
        }
        return self.set_source(
            label, "prospective_scheduling", **policy
        )

    def book_prospective_slot(
        self, label: str, *, policy_id: str, thread_id: str, attendee: str,
        subject: str, offered_start: str, accepted_start: str,
    ) -> dict:
        """Recheck and create one prospect introduction meeting, if authorized."""
        account = self.account(label)
        policy = (account.get("sources") or {}).get("prospective_scheduling") or {}
        if not policy.get("enabled") or policy.get("policy_id") != policy_id:
            raise GraphConnectorError(
                "Prospective-client scheduling permission is not active"
            )
        if offered_start != accepted_start:
            raise GraphConnectorError(
                "Only an exact slot previously offered can be booked"
            )
        if "@" not in attendee or "?" in subject:
            raise GraphConnectorError("The attendee or meeting subject is ambiguous")
        start = datetime.fromisoformat(accepted_start.replace("Z", "+00:00"))
        if start.utcoffset() != timedelta(0):
            start = start.astimezone(dt_timezone.utc)
        minutes = int(policy["duration_minutes"])
        end = start + timedelta(minutes=minutes)
        request_id = hashlib.sha256(
            f"{thread_id}:{accepted_start}:{attendee.casefold()}".encode()
        ).hexdigest()[:32]
        ledger = self.root / "ledgers" / label / f"booking-{request_id}.json"
        if ledger.exists():
            return _load_json(ledger) | {"existing": True}
        mailbox = quote(policy["mailbox"], safe="@.")
        query = urlencode({
            "startDateTime": start.isoformat(),
            "endDateTime": end.isoformat(),
            "$select": "id,start,end,showAs",
        })
        busy = self.graph(
            label, "calendar_write", "GET",
            f"/users/{mailbox}/calendarView?{query}",
        ).get("value", [])
        if any(item.get("showAs") != "free" for item in busy):
            return {
                "status": "slot_conflict", "request_id": request_id,
                "offered_again": False, "sent": False,
            }
        event = self.graph(
            label, "calendar_write", "POST",
            f"/users/{mailbox}/events",
            json={
                "subject": subject.strip(),
                "transactionId": request_id,
                "start": {
                    "dateTime": start.replace(tzinfo=None).isoformat(),
                    "timeZone": "UTC",
                },
                "end": {
                    "dateTime": end.replace(tzinfo=None).isoformat(),
                    "timeZone": "UTC",
                },
                "attendees": [{
                    "type": "required",
                    "emailAddress": {"address": attendee},
                }],
            },
        )
        record = {
            "status": "booked", "request_id": request_id,
            "event_id": event.get("id"), "mailbox": policy["mailbox"],
            "attendee": attendee.casefold(), "start": accepted_start,
            "sent": True, "invitation_count": 1,
        }
        _atomic_json(ledger, record)
        return record | {"existing": False}

    def _save_verification(self, label: str, source: str, result: dict):
        path = self.accounts_dir / f"{label}.json"
        account = self.account(label)
        account.setdefault("verified", {})[source] = {
            **result, "checked_at": time.time(),
        }
        _atomic_json(path, account)

    def forget(self, label: str) -> dict:
        cipher, cache = self._protected_cache(label)
        cache.unlink(missing_ok=True)
        path = self.accounts_dir / f"{label}.json"
        account = self.account(label)
        account["scopes"] = []
        account["verified"] = {}
        _atomic_json(path, account)
        return {"account": label, "deleted": True, "cache_removed": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--client-id", required=True)
    add = sub.add_parser("account-add")
    add.add_argument("label")
    add.add_argument("mailbox")
    add.add_argument("--tenant", default="common")
    auth = sub.add_parser("auth")
    auth.add_argument("label")
    auth.add_argument("--feature", choices=sorted(SCOPE_SETS), required=True)
    status = sub.add_parser("status")
    status.add_argument("label")
    status.add_argument("--feature", choices=sorted(SCOPE_SETS), default="identity")
    check = sub.add_parser("check")
    check.add_argument("label")
    check.add_argument(
        "--source",
        choices=("identity", "mailbox", "calendar", "onedrive", "sharepoint", "chat", "channel"),
        required=True,
    )
    source = sub.add_parser("source-add")
    source.add_argument("label")
    source.add_argument("kind", choices=("calendar", "onedrive", "sharepoint", "chat", "channel"))
    source.add_argument("--mailbox", default=None)
    source.add_argument("--drive-id", default=None)
    source.add_argument("--site-id", default=None)
    source.add_argument("--chat-id", default=None)
    source.add_argument("--team-id", default=None)
    source.add_argument("--channel-id", default=None)
    forget = sub.add_parser("forget")
    forget.add_argument("label")
    scope_check = sub.add_parser("scopes")
    scope_check.add_argument("--feature", choices=sorted(SCOPE_SETS), required=True)
    args = parser.parse_args(argv)
    if args.command == "init":
        connector = GraphConnector(args.root, args.client_id)
        print(json.dumps({"client_id_configured": True, "root": str(args.root)}))
        return 0
    connector = GraphConnector(
        args.root, require_client=args.command not in ("account-add", "scopes")
    )
    if args.command == "scopes":
        out = {"feature": args.feature, "scopes": connector.scopes_for(args.feature)}
    elif args.command == "account-add":
        out = connector.add_account(args.label, args.mailbox, tenant=args.tenant)
    elif args.command == "auth":
        out = connector.authenticate(args.label, args.feature)
    elif args.command == "status":
        account = connector.account(args.label)
        out = connector.silent_status(args.label, args.feature) | {
            "mailbox": account["mailbox"],
            "configured_scopes": account.get("scopes", []),
            "verified": list((account.get("verified") or {}).keys()),
        }
    elif args.command == "check":
        checks = {
            "identity": connector.verify_identity,
            "mailbox": connector.verify_mailbox,
            "calendar": connector.verify_calendar,
            "onedrive": lambda label: connector.verify_file_source(label, "onedrive"),
            "sharepoint": lambda label: connector.verify_file_source(label, "sharepoint"),
            "chat": lambda label: connector.verify_teams_source(label, "chat"),
            "channel": lambda label: connector.verify_teams_source(label, "channel"),
        }
        out = checks[args.source](args.label)
    elif args.command == "source-add":
        values = {
            key: value
            for key, value in {
                "mailbox": args.mailbox, "drive_id": args.drive_id,
                "site_id": args.site_id, "chat_id": args.chat_id,
                "team_id": args.team_id, "channel_id": args.channel_id,
            }.items()
            if value
        }
        out = connector.set_source(args.label, args.kind, **values)
    else:
        out = connector.forget(args.label)
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except GraphConnectorError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        raise SystemExit(2)
