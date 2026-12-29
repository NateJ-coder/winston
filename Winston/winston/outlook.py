"""Microsoft 365 connections owned by the signed-in Windows companion."""
from __future__ import annotations

import hashlib
import base64
import email
import email.policy
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, unquote, parse_qs, urlparse

import msal
import requests
import win32crypt

CLIENT = "19a3dcf9-3bd4-4318-b682-e6c6a0ad982f"
TENANT = "ce2722f6-b028-4242-93d5-9733b4ddf971"
MAILBOX = "craig@sectionalts.co"
SECOND_MAILBOX = "craig@stsec.co"
FRIENDLY = {MAILBOX: "Section Alts", SECOND_MAILBOX: "stsec"}          # said aloud; the address itself is only for reading
GRAPH = "https://graph.microsoft.com/v1.0"
NEEDS_ADMIN = {"AADSTS90094", "AADSTS90095", "AADSTS900941"}           # Microsoft's words for "an administrator must approve this first"

CAPABILITIES = {
    "outlook_index": {"label": "Basic Outlook indexing", "scopes": ["Mail.ReadBasic"]},
    "outlook_read": {"label": "Read messages", "scopes": ["Mail.Read"]},
    "outlook_draft": {"label": "Prepare drafts with attachments", "scopes": ["Mail.ReadWrite"]},
    "outlook_send": {"label": "Send approved mail", "scopes": ["Mail.Send"]},
    "calendar_read": {"label": "Read availability", "scopes": ["Calendars.ReadBasic"]},
    "calendar_write": {"label": "Arrange meetings and issue invitations", "scopes": ["Calendars.ReadWrite"]},
    # Its own tick, off until he sets it: other people's calendars. Reading only, whatever he may do in his own.
    "calendar_shared": {"label": "Shared calendars", "scopes": ["Calendars.Read.Shared"]},
    "onedrive": {"label": "Read selected OneDrive folders", "scopes": ["Files.Read"]},
    "sharepoint": {"label": "Read selected SharePoint folders", "scopes": ["Sites.Read.All"]},
    "teams_chat": {"label": "Read selected Teams chats", "scopes": ["Chat.Read"]},
    "teams_channel": {"label": "Read selected Teams channels", "scopes": ["ChannelMessage.Read.All"]},
}


class ConnectionProblem(Exception):
    """Safe diagnostic that may be displayed in Welcome or Setup."""


class SignInRequired(ConnectionProblem):
    pass


class TemporaryConnectionProblem(ConnectionProblem):
    pass


def graph(token, path, params=None, method="GET", payload=None, prefer_text=False):
    url = GRAPH + path
    try:
        response = requests.request(
            method, url, params=params, json=payload, timeout=20,
            allow_redirects=False,
            headers={
                "Authorization": "Bearer " + token,
                "Prefer": 'IdType="ImmutableId"' + (', outlook.body-content-type="text"' if prefer_text else ""),
            },
        )
    except requests.RequestException:
        raise TemporaryConnectionProblem("Microsoft Graph could not be reached. Try again when online.") from None
    if response.status_code >= 400:
        detail = ""
        try:
            code = (response.json().get("error") or {}).get("code", "")
            detail = f" ({code})" if code else ""
        except ValueError:
            pass
        if response.status_code == 401:
            raise SignInRequired("Microsoft sign-in expired. Reconnect this account.")
        if response.status_code in (408, 502, 503, 504):
            raise TemporaryConnectionProblem("Microsoft is temporarily unavailable. Please retry.")
        if response.status_code in (403, 404):
            raise ConnectionProblem(
                "Microsoft did not allow this selected resource. Check consent, sharing, or administrator approval."
                + detail
            )
        raise ConnectionProblem(f"Microsoft Graph returned HTTP {response.status_code}{detail}.")
    return response.json() if response.content else {}


def every_page(token, path, params=None, most=10):
    """All of a list, following Microsoft's own link to the next page. The sign-in goes nowhere but to Microsoft Graph."""
    rows = []
    for _ in range(most):
        found = graph(token, path, params)
        rows += found.get("value", [])
        more = str(found.get("@odata.nextLink") or "")
        if not more.startswith(GRAPH + "/"):
            break
        path, params = more[len(GRAPH):], None
    return rows


def _same_text(one, other) -> bool:
    """The same words on the same lines. Outlook gives text back with its own line endings."""
    def lines(text):
        return [line.rstrip() for line in str(text or "").strip().splitlines()]
    return lines(one) == lines(other)


def _stored_attachments(token, message_path) -> list[dict]:
    """What Outlook really holds, measured from the bytes: the size it reports includes its own overhead."""
    # No $select: Microsoft refuses one that names contentBytes, because not every kind of attachment has it.
    out = []
    for item in graph(token, message_path + "/attachments").get("value", []):
        data = base64.b64decode(item.get("contentBytes") or "")
        out.append({"name": str(item.get("name") or ""), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
    return out


def _account_key(value: str) -> str:
    return hashlib.sha256(value.casefold().encode()).hexdigest()[:16]


class Microsoft365:
    """Durable account/capability registry backed by one DPAPI cache per account."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.registry_file = self.directory / "registry.json"
        self.wanted_file = self.directory / "wanted.json"
        self.calendars_file = self.directory / "calendars.json"
        self.lock = threading.RLock()
        self._draft_lock = threading.Lock()
        self.work = {}
        self.readiness = {}
        self._warming = {}
        self._cache_locks = {}
        self.registry = self._load()
        self.cache_file = self._cache_file(_account_key(MAILBOX))
        self._migrate_legacy()

    def _load(self):
        try:
            data = json.loads(self.registry_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            data = {}
        return data if isinstance(data, dict) else {}

    def _save(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        temp = self.registry_file.with_suffix(".new")
        temp.write_text(json.dumps(self.registry, indent=2), encoding="utf-8")
        os.replace(temp, self.registry_file)

    def _migrate_legacy(self):
        legacy = self.directory / "outlook.dpapi"
        if not legacy.exists():
            return
        account_id = _account_key(MAILBOX)
        if account_id in self.registry:
            return
        new = self._cache_file(account_id)
        new.write_bytes(legacy.read_bytes())
        self.registry[account_id] = {
            "id": account_id, "mailbox": MAILBOX, "state": "signed_in",
            "identity": {}, "capabilities": {
                "outlook_index": {
                    "state": "needs_verification", "resource": MAILBOX,
                    "scopes": CAPABILITIES["outlook_index"]["scopes"],
                    "last_verified": None,
                }
            },
            "message": "Existing Outlook sign-in found. Verification is still required.",
        }
        self._save()

    def _cache_file(self, account_id):
        return self.directory / f"{account_id}.dpapi"

    @staticmethod
    def scopes_for(capability):
        if capability not in CAPABILITIES:
            raise ConnectionProblem("That Microsoft 365 capability is not available.")
        return CAPABILITIES[capability]["scopes"]

    @staticmethod
    def catalog():
        return {
            "client_id": CLIENT,
            "tenant_id": TENANT,
            "accounts": [
                {"label": MAILBOX, "kind": "primary"},
                {"label": SECOND_MAILBOX, "kind": "secondary"},
            ],
            "capabilities": {
                key: {
                    "label": value["label"],
                    "scopes": value["scopes"],
                    "execution": "windows_worker",
                    "separate_from_consent": key in {
                        "outlook_send", "calendar_write", "outlook_draft"
                    },
                }
                for key, value in CAPABILITIES.items()
            },
        }

    def status(self):
        with self.lock:
            accounts = []
            for account_id, item in sorted(self.registry.items()):
                state = dict(item)
                state["id"] = account_id
                state["waiting"] = account_id in self.work
                state["readiness"] = self.readiness.get(account_id, "unchecked")
                state.setdefault("capabilities", {})
                accounts.append(state)
            primary = next(
                (item for item in accounts if item["mailbox"] == MAILBOX), None
            )
            return {
                "accounts": accounts,
                "catalog": self.catalog(),
                "working": bool(self.work),
                "browser_pending": "waiting" in self.work.values(),
                "state": (
                    "waiting" if primary and primary.get("waiting")
                    else "saved" if primary and primary.get("state") == "signed_in"
                    else "disconnected"
                ),
                "mailbox": MAILBOX,
                "message": (primary or {}).get("message", ""),
            }

    def start(self, mailbox=MAILBOX, capabilities=None, resource=""):
        mailbox = (mailbox or MAILBOX).strip().casefold()
        capabilities = list(dict.fromkeys(["outlook_index"] if capabilities is None else capabilities))
        if not capabilities:
            raise ConnectionProblem("Select at least one Microsoft 365 capability to connect.")
        invalid = [item for item in capabilities if item not in CAPABILITIES]
        if invalid:
            raise ConnectionProblem("Unknown Microsoft 365 capability.")
        if mailbox not in {MAILBOX, SECOND_MAILBOX}:
            raise ConnectionProblem("Choose one of the approved work addresses.")
        account_id = _account_key(mailbox)
        with self.lock:
            existing = self.registry.get(account_id, {})
            if account_id in self.work:
                return existing | {"id": account_id, "waiting": True}
            self._cancel_warmup(account_id)
            account = {
                **existing,
                "id": account_id,
                "mailbox": mailbox,
                "state": existing.get("state", "disconnected"),
                "identity": existing.get("identity", {}),
                "capabilities": existing.get("capabilities", {}),
                "message": "Checking your saved Microsoft connection.",
            }
            requested_scopes = set()
            for capability in capabilities:
                requested_scopes.update(CAPABILITIES[capability]["scopes"])
                previous = account["capabilities"].get(capability, {})
                account["capabilities"][capability] = {
                    **previous, "requested": True,
                    "resource": resource.strip() or previous.get("resource") or mailbox,
                    "state": ("needs_verification" if resource.strip() and previous.get("resource") != resource.strip()
                              else previous.get("state", "needs_consent")),
                    "scopes": CAPABILITIES[capability]["scopes"],
                }
            self.registry[account_id] = account
            self._save()
            self.work[account_id] = "checking"
            scopes = sorted(set(["User.Read"]) | requested_scopes)
            threading.Thread(
                target=self._sign_in,
                args=(account_id, scopes, account),
                daemon=True,
                name=f"m365-login-{account_id}",
            ).start()
            return account | {"waiting": True}

    def disconnect(self, mailbox):
        account_id = _account_key(mailbox.casefold())
        with self.lock:
            self._cancel_warmup(account_id)
            self._cache_file(account_id).unlink(missing_ok=True)
            self.registry.pop(account_id, None)
            self.work.pop(account_id, None)
            self._save()
            chosen = self._chosen()
            if chosen.pop(mailbox.casefold(), None) is not None:
                self._keep_chosen(chosen)
        return {"disconnected": True, "mailbox": mailbox}

    def _cancel_warmup(self, account_id):
        stop = self._warming.pop(account_id, None)
        if stop is not None:
            stop.set()
        self.readiness.pop(account_id, None)

    def warm_connections(self):
        """Schedule silent checks of previously connected accounts. Never open a browser."""
        with self.lock:
            for account_id, account in self.registry.items():
                if account.get("state") != "signed_in" or account_id in self.work or account_id in self._warming:
                    continue
                stop = threading.Event()
                self._warming[account_id] = stop
                self.readiness[account_id] = "checking"
                threading.Thread(target=self._warm_account, args=(account_id, stop),
                                 name="m365-warmup", daemon=True).start()

    def stop_warmup(self):
        with self.lock:
            for account_id in list(self._warming):
                self._cancel_warmup(account_id)

    def _warm_account(self, account_id, stop):
        delay = 5
        try:
            while not stop.is_set():
                try:
                    self._token(account_id, ["User.Read"])
                    self._finish_sample_check(account_id, stop)
                    state = "ready"
                except TemporaryConnectionProblem:
                    state = "retrying"
                except SignInRequired:
                    state = "needs_sign_in"
                except Exception:
                    state = "check_setup"
                with self.lock:
                    if stop.is_set():
                        return
                    self.readiness[account_id] = state
                if state != "retrying" or stop.wait(delay):
                    return
                delay = min(300, delay * 2)
        finally:
            with self.lock:
                if self._warming.get(account_id) is stop:
                    del self._warming[account_id]

    def _finish_sample_check(self, account_id, stop):
        with self.lock:
            account = self.registry.get(account_id)
            if stop.is_set() or not account or account.get("sample_check") != "pending":
                return
            mailbox = account["mailbox"]
        first = self.check_one(mailbox)
        if stop.is_set():
            return
        if first["indexed"]:
            if self.check_one(mailbox)["result"] != "rechecked":
                raise ConnectionProblem("The pinned inbox item could not be verified.")
            result = "passed"
        else:
            result = "empty"
        with self.lock:
            if not stop.is_set() and self.registry.get(account_id) is account:
                account["sample_check"] = result
                self._save()

    def _application(self, cache):
        return msal.PublicClientApplication(
            CLIENT,
            authority="https://login.microsoftonline.com/" + TENANT,
            token_cache=cache,
            timeout=20,
        )

    def _save_cache(self, account_id, cache):
        encrypted = win32crypt.CryptProtectData(
            cache.serialize().encode(), "Winston Microsoft 365", None, None, None, 1
        )
        temp = self._cache_file(account_id).with_suffix(".new")
        temp.write_bytes(encrypted)
        os.replace(temp, self._cache_file(account_id))

    def _load_cache(self, account_id):
        cache = msal.SerializableTokenCache()
        path = self._cache_file(account_id)
        if not path.exists():
            raise SignInRequired("Connect this Microsoft 365 account in Winston first.")
        try:
            cache.deserialize(
                win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1]
                .decode()
            )
        except Exception:
            raise SignInRequired("Reconnect this Microsoft 365 account to renew the saved sign-in.") from None
        return cache

    def _token(self, account_id, scopes):
        with self.lock:
            cache_lock = self._cache_locks.setdefault(account_id, threading.Lock())
            owner = self.registry.get(account_id)
        with cache_lock:
            cache = self._load_cache(account_id)
            try:
                app = self._application(cache)
                accounts = app.get_accounts()
                if len(accounts) != 1:
                    raise SignInRequired("Reconnect the intended Microsoft account in Winston.")
                result = app.acquire_token_silent_with_error(sorted(scopes), account=accounts[0]) or {}
            except requests.RequestException:
                raise TemporaryConnectionProblem("Microsoft is temporarily unavailable. Try again when online.") from None
            if not result.get("access_token"):
                error = result.get("error")
                if error in ("temporarily_unavailable", "server_error", "service_not_available", "too_many_requests", "gateway_timeout"):
                    raise TemporaryConnectionProblem("Microsoft is temporarily unavailable. Please retry.")
                if error in (None, "invalid_grant", "interaction_required", "login_required", "consent_required"):
                    raise SignInRequired("Microsoft requires sign-in or consent for this capability.")
                raise ConnectionProblem("Microsoft could not renew access. Check the app configuration in Settings.")
            with self.lock:
                if not owner or self.registry.get(account_id) is not owner:
                    raise ConnectionProblem("The Microsoft connection changed. Please retry.")
                if cache.has_state_changed:
                    self._save_cache(account_id, cache)
            return result["access_token"]

    def _identity_for(self, token, mailbox):
        me = graph(
            token, "/me",
            {"$select": "id,mail,userPrincipalName,proxyAddresses"},
        )
        aliases = {
            str(me.get("mail") or "").casefold(),
            str(me.get("userPrincipalName") or "").casefold(),
            *[
                str(item).split(":", 1)[-1].casefold()
                for item in (me.get("proxyAddresses") or [])
            ],
        }
        same = mailbox.casefold() in aliases
        topology = (
            "primary" if same and (
                mailbox == str(me.get("mail") or "").casefold()
                or mailbox == str(me.get("userPrincipalName") or "").casefold()
            )
            else "alias" if same
            else "shared_or_separate_needs_target_check"
        )
        return {
            "signed_in_id": hashlib.sha256(str(me["id"]).encode()).hexdigest()[:16],
            "target_id": hashlib.sha256(mailbox.casefold().encode()).hexdigest()[:16],
            "same_object": same,
            "target_mailbox": mailbox,
            "topology": topology,
        }

    def _sign_in(self, account_id=None, scopes=None, expected=None):
        account_id = account_id or _account_key(MAILBOX)
        scopes = scopes or CAPABILITIES["outlook_index"]["scopes"]
        if expected is not None and self.registry.get(account_id) is not expected:
            return
        if expected is None and account_id not in self.registry:
            self.registry[account_id] = {
                "id": account_id,
                "mailbox": MAILBOX,
                "state": "disconnected",
                "identity": {},
                "capabilities": {
                    "outlook_index": {
                        "requested": True,
                        "resource": MAILBOX,
                        "state": "needs_consent",
                        "scopes": CAPABILITIES["outlook_index"]["scopes"],
                    }
                },
                "message": "",
            }
        account = expected if expected is not None else self.registry[account_id]
        retry_after = False
        sample_pending = False
        try:
            cache = None
            try:
                token = self._token(account_id, scopes)
            except SignInRequired:
                with self.lock:
                    if self.registry.get(account_id) is not account:
                        return
                    self.work[account_id] = "waiting"
                cache = msal.SerializableTokenCache()
                app = self._application(cache)
                result = app.acquire_token_interactive(
                    scopes, prompt="select_account", timeout=240, port=0,
                )
                if not result.get("access_token"):
                    codes = re.findall(r"AADSTS[0-9]+", result.get("error_description", ""))
                    detail = f" ({codes[0]})" if codes else ""
                    if NEEDS_ADMIN & set(codes):
                        raise ConnectionProblem("Microsoft wants the administrator of your Microsoft 365 to approve this first. Please ask Nate." + detail
                                                + " What you had connected before still works.")
                    raise ConnectionProblem("Microsoft sign-in did not finish" + detail + ". You can retry or skip.")
                token = result["access_token"]
            identity = self._identity_for(token, account["mailbox"])
            with self.lock:
                cache_lock = self._cache_locks.setdefault(account_id, threading.Lock())
            with cache_lock, self.lock:
                if self.registry.get(account_id) is not account:
                    return
                if cache is not None:
                    self._save_cache(account_id, cache)
                previous_identity = account.get("identity", {}).get("signed_in_id")
                self.readiness[account_id] = "ready"
                account["state"] = "signed_in"
                account["identity"] = identity
                account["message"] = (
                    "Signed in. "
                    + (
                        "Target mailbox matches this identity."
                        if identity["same_object"]
                        else "Target mailbox access still needs its own check; if it fails, sign in with another account."
                    )
                )
                message = account["message"]
                for capability, item in account["capabilities"].items():
                    if item.get("requested") and (cache is not None or item.get("state") != "verified"):
                        item["state"] = "needs_verification"
                duplicate = next((
                    other for other_id, other in self.registry.items()
                    if other_id != account_id
                    and other.get("identity", {}).get("target_id") == identity["target_id"]
                ), None)
                if duplicate:
                    raise ConnectionProblem(
                        "That address resolves to the mailbox already connected as "
                        + duplicate["mailbox"] + ". It will not be indexed twice."
                    )
                # Welcome and Setup both use start(). Only arm the one-email proof
                # for an explicitly selected primary inbox bound to its own identity.
                if expected is not None and account["mailbox"] == MAILBOX and identity["same_object"] and "Mail.ReadBasic" in scopes:
                    if previous_identity != identity["signed_in_id"] or account.get("sample_check") not in {"passed", "empty"}:
                        account["sample_check"] = "pending"
                elif not identity["same_object"] or previous_identity != identity["signed_in_id"]:
                    account.pop("sample_check", None)
                self._save()
                sample_pending = account.get("sample_check") == "pending"
        except TemporaryConnectionProblem as exc:
            message = str(exc)
            retry_after = True
        except ConnectionProblem as exc:
            message = str(exc)
        except Exception:
            message = "Couldn’t finish sign-in. Retry, use another account, or continue without Microsoft 365."
        with self.lock:
            if self.registry.get(account_id) is not account:
                return
            self.work.pop(account_id, None)
            self.registry.setdefault(account_id, account)["message"] = message
            if account.get("state") != "signed_in":
                account["state"] = "disconnected"
            self._save()
        if retry_after or sample_pending:
            self.warm_connections()

    def verify(self, mailbox, capability, resource=None):
        account_id = _account_key(mailbox.casefold())
        with self.lock:
            account = self.registry.get(account_id)
            if not account or account.get("state") != "signed_in":
                raise ConnectionProblem("Sign in to this Microsoft 365 account first.")
            selected = account.get("capabilities", {}).get(capability)
            if not selected:
                raise ConnectionProblem("Enable this Microsoft 365 capability first.")
        token = self._token(account_id, CAPABILITIES[capability]["scopes"])
        result = {}
        if capability.startswith("outlook_"):
            path = (
                "/users/" + quote(account["mailbox"], safe="@.")
                + "/mailFolders?$select=id&$top=1"
            )
            result = {"verified": True, "kind": "mailbox", "items": bool(graph(token, path).get("value"))}
            identity = account.setdefault("identity", {})
            identity["mailbox_access_verified"] = True
            if not identity.get("same_object"):
                identity["topology"] = "shared_or_delegated"
        elif capability.startswith("calendar_"):
            path = (
                "/users/" + quote(account["mailbox"], safe="@.")
                + "/calendarView?$top=1&$select=id"
                "&startDateTime=2026-01-01T00:00:00Z&endDateTime=2026-01-02T00:00:00Z"
            )
            result = {"verified": True, "kind": "calendar", "items": len(graph(token, path).get("value", []))}
        elif capability == "onedrive":
            drive_item = _resolve_shared_link(token, resource, "OneDrive")
            children = graph(
                token,
                f"/drives/{quote(drive_item['parentReference']['driveId'], safe='')}"
                f"/items/{quote(drive_item['id'], safe='')}/children"
                "?$top=1&$select=id,name,file,folder",
            )
            result = {
                "verified": True, "kind": "onedrive",
                "items": len(children.get("value", [])),
                "drive_id": drive_item["parentReference"]["driveId"],
                "item_id": drive_item["id"],
            }
        elif capability == "sharepoint":
            drive_item = _resolve_shared_link(token, resource, "SharePoint")
            children = graph(
                token,
                f"/drives/{quote(drive_item['parentReference']['driveId'], safe='')}"
                f"/items/{quote(drive_item['id'], safe='')}/children"
                "?$top=1&$select=id,name,file,folder",
            )
            result = {
                "verified": True, "kind": "sharepoint",
                "items": len(children.get("value", [])),
                "drive_id": drive_item["parentReference"]["driveId"],
                "item_id": drive_item["id"],
            }
        elif capability.startswith("teams_"):
            parsed = _microsoft_resource(resource)
            expected = "chat" if capability == "teams_chat" else "channel"
            if not parsed or parsed["kind"] != expected:
                raise ConnectionProblem(f"Paste a Teams {expected} link.")
            result = {
                "verified": True,
                "kind": expected,
                "items": len(graph(token, parsed["path"] + "?$top=1&$select=id,createdDateTime").get("value", [])),
            }
        if not result.get("verified"):
            raise ConnectionProblem(result.get("reason") or "That Microsoft resource could not be verified.")
        with self.lock:
            selected["state"] = "verified"
            selected["resource"] = resource or selected.get("resource") or mailbox
            selected["last_verified"] = __import__("time").time()
            account["message"] = f"{CAPABILITIES[capability]['label']} is verified."
            self._save()
        return {
            "account": account["mailbox"],
            "capability": capability,
            "state": "verified",
            "result": result,
        }

    def calendar_account(self):
        """The first signed-in mailbox whose calendar he agreed to share, or None."""
        with self.lock:
            return next((item["mailbox"] for _, item in sorted(self.registry.items())
                         if item.get("state") == "signed_in"
                         and {"calendar_read", "calendar_write"} & set(item.get("capabilities") or {})), None)

    def appointments(self, mailbox, start, end):
        """For the Today page: his appointments and those of the shared calendars he switched on. Nothing is saved.
        One he can't be shown is named in `missing`, so a day never looks clear when a calendar couldn't be read."""
        from . import calendars
        rows = calendars.listed(self)
        if not rows:
            raise SignInRequired("Microsoft hasn't been asked about his calendar yet.")
        found = calendars.gather(self, [row for row in rows if row["on"]], start, end)
        if found.events is None:
            raise found.problem
        self.missing = [calendars.called(row) for row in found.failed]
        return found.events

    def calendar_accounts(self):
        """Every signed-in mailbox whose calendar he let me see, the main one first."""
        with self.lock:
            return sorted((item["mailbox"] for item in self.registry.values() if item.get("state") == "signed_in"
                           and any(self._granted(item, c) for c in ("calendar_read", "calendar_write"))), key=lambda box: (box != MAILBOX, box))

    def may_read_shared(self, mailbox):
        with self.lock:
            item = self.registry.get(_account_key(mailbox.casefold())) or {}
            return item.get("state") == "signed_in" and self._granted(item, "calendar_shared")

    def _chosen(self):
        """His own switches, for each mailbox: {"on": {calendar: true or false}, "added": [{"address", "name"}]}."""
        try:
            data = json.loads(self.calendars_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        return data if isinstance(data, dict) else {}

    def _keep_chosen(self, data):
        temp = self.calendars_file.with_suffix(".new")
        temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(temp, self.calendars_file)

    def calendar_choice(self, mailbox):
        with self.lock:
            mine = self._chosen().get(mailbox.casefold()) or {}
        return {"on": dict(mine.get("on") or {}), "added": list(mine.get("added") or [])}

    def switch_calendar(self, mailbox, key, on):
        self._change_chosen(mailbox, lambda mine: mine["on"].__setitem__(str(key)[:600], on is True))

    def forget_calendar(self, mailbox, address):
        def out(mine):
            mine["added"] = [row for row in mine["added"] if row["address"] != address]
            mine["on"].pop("owner:" + address, None)
        self._change_chosen(mailbox, out)

    def add_calendar(self, mailbox, address):
        """A shared calendar Microsoft doesn't list, by its owner's address. Kept only when he may really read it."""
        address = str(address or "").strip().casefold()
        if not re.fullmatch(r"[a-z0-9._%+'-]{1,64}@[a-z0-9.-]{1,190}\.[a-z]{2,24}", address):
            raise ConnectionProblem("Type the email address of the person or room whose calendar it is.")
        if address == mailbox.casefold():
            raise ConnectionProblem("That's your own calendar. I read it already.")
        if not self.may_read_shared(mailbox):
            raise ConnectionProblem("Tick “Shared calendars” first and let Microsoft ask you.")
        try:
            row = graph(self._token(_account_key(mailbox.casefold()), CAPABILITIES["calendar_shared"]["scopes"]),
                        "/users/" + quote(address, safe="@.") + "/calendar", {"$select": "id,name,owner"})
        except (TemporaryConnectionProblem, SignInRequired):
            raise
        except ConnectionProblem:
            raise ConnectionProblem(f"Microsoft won't show me the calendar of {address}. Ask them to share it with {mailbox}, then try again.") from None
        name = " ".join(str((row.get("owner") or {}).get("name") or "").split())[:60]

        def put(mine):
            mine["added"] = [r for r in mine["added"] if r["address"] != address] + [{"address": address, "name": name}]
            mine["on"]["owner:" + address] = True
        self._change_chosen(mailbox, put)
        return name or address

    def _change_chosen(self, mailbox, change):
        with self.lock:
            data, mine = self._chosen(), self.calendar_choice(mailbox)
            change(mine)
            data[mailbox.casefold()] = mine
            self._keep_chosen(data)

    def list_calendars(self, mailbox):
        """Every calendar in his Outlook, his own and the ones others shared with him: name and owner only."""
        token = self._token(_account_key(mailbox.casefold()), CAPABILITIES[self._calendar_tick(mailbox)]["scopes"])
        return every_page(token, "/users/" + quote(mailbox, safe="@.") + "/calendars", {"$top": "50", "$select": "id,name,owner,isDefaultCalendar"})

    def _calendar_tick(self, mailbox):
        with self.lock:
            asked = set((self.registry.get(_account_key(mailbox.casefold())) or {}).get("capabilities") or {})
        return "calendar_read" if "calendar_read" in asked else "calendar_write"

    def account_for(self, *capabilities):
        """The first signed-in mailbox he ticked one of these for and Microsoft agreed to, or None. A tick is his; Winston never adds one."""
        with self.lock:
            return next((item["mailbox"] for _, item in sorted(self.registry.items())
                         if item.get("state") == "signed_in"
                         and any(self._granted(item, c) for c in capabilities)), None)

    @staticmethod
    def _granted(item, capability):
        # "needs_consent" is a tick whose Microsoft page was never finished: asked for, not given.
        held = (item.get("capabilities") or {}).get(capability, {})
        return bool(held.get("requested")) and held.get("state") != "needs_consent"

    def want(self, mailbox, capabilities):
        """Remember what he has ticked before he presses Connect. It grants nothing: only start() and Microsoft do."""
        mailbox = str(mailbox or MAILBOX).strip().casefold()
        if mailbox not in {MAILBOX, SECOND_MAILBOX}:
            raise ConnectionProblem("Choose one of the approved work addresses.")
        keys = [key for key in dict.fromkeys(capabilities or []) if key in CAPABILITIES]
        with self.lock:
            wanted = self._wanted()
            wanted[mailbox] = keys
            temp = self.wanted_file.with_suffix(".new")
            temp.write_text(json.dumps(wanted), encoding="utf-8")
            os.replace(temp, self.wanted_file)
        return {"mailbox": mailbox, "wanted": keys}

    def _wanted(self):
        try:
            data = json.loads(self.wanted_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        return data if isinstance(data, dict) else {}

    def standing(self, *capabilities):
        """Where a choice stands: "ready", "asking" (Microsoft page open), "refused" (asked, Microsoft did not agree),
        "ticked" (ticked, Connect never pressed) or "none"."""
        with self.lock:
            best = "none"
            order = ("none", "ticked", "refused", "asking", "ready")
            wanted = self._wanted()
            for account_id, item in sorted(self.registry.items()):
                for capability in capabilities:
                    held = (item.get("capabilities") or {}).get(capability, {})
                    if item.get("state") == "signed_in" and self._granted(item, capability):
                        return "ready"
                    if held.get("requested"):
                        now = "asking" if account_id in self.work else "refused"
                        best = max(best, now, key=order.index)
            if any(capability in (keys or []) for keys in wanted.values() for capability in capabilities):
                best = max(best, "ticked", key=order.index)
            return best

    def signed_in(self):
        with self.lock:
            return next((item["mailbox"] for _, item in sorted(self.registry.items()) if item.get("state") == "signed_in"), None)

    def read_mail(self, mailbox, *, since=None, until=None, unread=False, sender="", subject="", most=5, thread=False):
        """Emails in his inbox, newest first: who, when, about what, their words and the names of what is attached.
        Reading leaves an unread email unread. Nothing is saved here, and an attachment's content is never fetched."""
        from . import mailtext

        token = self._token(_account_key(mailbox.casefold()), CAPABILITIES["outlook_read"]["scopes"])
        base = "/users/" + quote(mailbox.casefold(), safe="@.")
        fields = "id,subject,from,receivedDateTime,isRead,hasAttachments,conversationId"
        stamp = lambda moment: moment.astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        who = lambda row: mailtext.clean("{name} <{address}>".format(**{"name": "", "address": "", **((row.get("from") or {}).get("emailAddress") or {})}))
        fits = lambda row: mailtext.fits({"from": who(row), "subject": row.get("subject")}, sender, subject)
        # Graph sorts by a field only when the filter starts with it.
        wanted = ["receivedDateTime ge " + (stamp(since) if since else "2000-01-01T00:00:00Z")]
        if until:
            wanted.append("receivedDateTime lt " + stamp(until))
        if unread:
            wanted.append("isRead eq false")
        rows = [row for row in graph(token, base + "/mailFolders/inbox/messages", {
            "$select": fields, "$top": "50", "$orderby": "receivedDateTime desc", "$filter": " and ".join(wanted)}).get("value", []) if fits(row)]
        if not rows and (sender or subject) and not (since or until or unread):       # further back than the newest fifty
            words = " ".join(f"{field}:{word}" for field, text in (("from", sender), ("subject", subject))
                             for word in re.findall(r"[\w@.'-]+", text))
            rows = sorted((row for row in graph(token, base + "/messages", {"$select": fields, "$top": "25", "$search": f'"{words}"'}).get("value", [])
                           if fits(row)), key=lambda row: str(row.get("receivedDateTime")), reverse=True)
        if thread and rows and rows[0].get("conversationId"):
            talk = str(rows[0]["conversationId"]).replace("'", "''")
            rows = sorted(graph(token, base + "/messages", {"$select": fields, "$top": "25", "$filter": f"conversationId eq '{talk}'"}).get("value", []),
                          key=lambda row: str(row.get("receivedDateTime")), reverse=True)
        out = []
        for row in rows[:most]:
            path = base + "/messages/" + quote(row["id"], safe="")
            body = graph(token, path, {"$select": "body"}, prefer_text=True).get("body") or {}
            text = body.get("content") or ""
            names = [str(item.get("name") or "") for item in graph(token, path + "/attachments", {"$select": "name"}).get("value", [])] if row.get("hasAttachments") else []
            out.append({"from": who(row), "at": str(row.get("receivedDateTime") or ""), "subject": row.get("subject") or "(no subject)",
                        "unread": row.get("isRead") is False, "attachments": [n for n in names if n],
                        "text": mailtext.plain(text) if str(body.get("contentType")).casefold() == "html" else text})
        return out

    def agenda(self, mailbox, start, end, calendar="", owner="", shared=False):
        """The appointments of one calendar, with where they are and the link to join. The invitation's text is never read.
        `calendar` is one from the list of his calendars, `owner` a person whose own calendar he may read; without either, his own."""
        account_id = _account_key(mailbox.casefold())
        token = self._token(account_id, CAPABILITIES["calendar_shared" if shared else self._calendar_tick(mailbox)]["scopes"])
        ask = {"startDateTime": start.isoformat(), "endDateTime": end.isoformat(), "$top": "50", "$orderby": "start/dateTime"}
        basic = "subject,start,end,location,isAllDay,isCancelled,iCalUId,sensitivity"
        path = "/users/" + quote(owner or mailbox, safe="@.") + (f"/calendars/{quote(calendar, safe='')}" if calendar else "") + "/calendarView"
        try:
            return every_page(token, path, ask | {"$select": basic + ",onlineMeeting,onlineMeetingUrl,organizer"})
        except TemporaryConnectionProblem:
            raise
        except ConnectionProblem:                      # the plainest permission doesn't show every field
            return every_page(token, path, ask | {"$select": basic})

    def check_one(self, mailbox=MAILBOX):
        """Pin one mailbox item per account. Repeated checks reuse its ID."""
        account_id = _account_key(mailbox.casefold())
        with self.lock:
            account = self.registry.get(account_id)
            if not account or account.get("state") != "signed_in":
                raise ConnectionProblem("Connect and verify this Microsoft 365 account first.")
            scopes = CAPABILITIES["outlook_index"]["scopes"]
        token = self._token(account_id, scopes)
        identity = self._identity_for(token, mailbox)
        with closing(sqlite3.connect(self.directory / "outlook-sample.sqlite")) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS sample "
                "(owner TEXT PRIMARY KEY, mailbox TEXT, message_id TEXT)"
            )
            owner = identity["target_id"]
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT message_id FROM sample WHERE owner=?", (owner,)
            ).fetchone()
            fields = {"$select": "id,receivedDateTime"}
            base = "/users/" + quote(mailbox.casefold(), safe="@.")
            if prior:
                graph(token, base + "/messages/" + quote(prior[0], safe=""), fields)
                return {
                    "mailbox": mailbox, "indexed": 1, "result": "rechecked",
                }
            page = graph(
                token,
                base + "/mailFolders/inbox/messages",
                dict(fields, **{"$top": "1", "$orderby": "receivedDateTime desc"}),
            )
            rows = page.get("value", [])
            if not rows:
                return {
                    "mailbox": mailbox, "indexed": 0, "result": "Inbox is empty",
                }
            db.execute(
                "INSERT OR REPLACE INTO sample VALUES (?,?,?)",
                (owner, mailbox, rows[0]["id"]),
            )
            return {
                "mailbox": mailbox, "indexed": 1, "result": "indexed",
            }

    def _send_outbox(self):
        with closing(sqlite3.connect(self.directory / "send-outbox.sqlite")) as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS sends (
                    job_id TEXT PRIMARY KEY, input_sha256 TEXT NOT NULL, mailbox TEXT NOT NULL,
                    state TEXT NOT NULL, draft_id TEXT, internet_message_id TEXT,
                    created REAL NOT NULL, updated REAL NOT NULL, last_error TEXT
                )"""
            )
            db.commit()
        return self.directory / "send-outbox.sqlite"

    @staticmethod
    def _message_preview(message: email.message.EmailMessage):
        to = list(message.get_all("To", []))
        cc = list(message.get_all("Cc", []))
        bcc = list(message.get_all("Bcc", []))
        body = ""
        for part in message.walk():
            if part.get_content_type() == "text/plain" and part.get_content_disposition() != "attachment":
                body = part.get_content()
                break
        attachments = []
        for part in message.iter_attachments():
            payload = part.get_payload(decode=True) or b""
            attachments.append({
                "name": str(part.get_filename() or "attachment"),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            })
        return {
            "to": to, "cc": cc, "bcc": bcc,
            "subject": str(message.get("Subject") or ""),
            "body": body,
            "attachments": attachments,
        }

    @staticmethod
    def _graph_recipient(value):
        parsed = email.utils.getaddresses([value])
        return [
            {"emailAddress": {"name": name, "address": address}}
            for name, address in parsed if address
        ]

    def _outbox_row(self, job_id):
        with closing(sqlite3.connect(self._send_outbox())) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM sends WHERE job_id=?", (job_id,)).fetchone()
            return dict(row) if row else None

    def _outbox_upsert(self, job_id, **values):
        with closing(sqlite3.connect(self._send_outbox())) as db:
            existing = db.execute("SELECT 1 FROM sends WHERE job_id=?", (job_id,)).fetchone()
            if existing:
                fields = [key for key in values]
                db.execute(
                    f"UPDATE sends SET {', '.join(f'{key}=?' for key in fields)}, updated=? WHERE job_id=?",
                    (*[values[key] for key in fields], time.time(), job_id),
                )
            else:
                db.execute(
                    "INSERT INTO sends (job_id,input_sha256,mailbox,state,draft_id,internet_message_id,"
                    "created,updated,last_error) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        job_id, values["input_sha256"], values["mailbox"], values["state"],
                        values.get("draft_id"), values.get("internet_message_id"),
                        values.get("created", time.time()),
                        time.time(), values.get("last_error"),
                    ),
                )
            db.commit()

    def selected_draft_mailbox(self):
        """Return the sole explicitly verified draft account, never guess between accounts."""
        with self.lock:
            selected = [
                account["mailbox"] for account in self.registry.values()
                if account.get("state") == "signed_in"
                and account.get("capabilities", {}).get("outlook_draft", {}).get("state") == "verified"
            ]
        return selected[0] if len(selected) == 1 else None

    def prepare_unsent_draft(self, *, job_id, mailbox, eml_path, input_sha256):
        """Create at most one Outlook draft and verify its content without sending it."""
        mailbox = str(mailbox or "").casefold()
        if mailbox not in {MAILBOX, SECOND_MAILBOX}:
            raise ConnectionProblem("Choose the explicit approved Microsoft sender.")
        raw = Path(eml_path).read_bytes()
        if hashlib.sha256(raw).hexdigest() != input_sha256:
            raise ConnectionProblem("The local draft changed before it could be saved to Outlook.")
        message = email.message_from_bytes(raw, policy=email.policy.default)
        preview = self._message_preview(message)
        if not preview["to"] or any(a["bytes"] > 3 * 1024 * 1024 for a in preview["attachments"]):
            raise ConnectionProblem("The draft needs a recipient and attachments under the Graph upload limit.")
        account_id = _account_key(mailbox)
        with self.lock:
            account = self.registry.get(account_id)
            capability = (account or {}).get("capabilities", {}).get("outlook_draft", {})
            if not account or account.get("state") != "signed_in" or capability.get("state") != "verified":
                raise ConnectionProblem("Connect this account and verify Outlook draft permission first.")
        token = self._token(account_id, CAPABILITIES["outlook_draft"]["scopes"])
        fingerprint = hashlib.sha256((mailbox + ":" + input_sha256).encode()).hexdigest()
        with self._draft_lock, closing(sqlite3.connect(self.directory / "draft-outbox.sqlite")) as db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS drafts (
                job_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, state TEXT NOT NULL, draft_id TEXT)""")
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM drafts WHERE job_id=?", (job_id,)).fetchone()
            if row and row["fingerprint"] != fingerprint:
                raise ConnectionProblem("This job already belongs to a different Outlook draft.")
            if row and row["state"] == "creating":
                return {"state": "unknown", "message": "Outlook may have created the draft; check Drafts before retrying."}
            if not row:
                db.execute("INSERT INTO drafts VALUES(?,?,'creating',NULL)", (job_id, fingerprint))
                db.commit()
                recipients = lambda field: [
                    recipient for value in preview[field] for recipient in self._graph_recipient(value)
                ]
                payload = {
                    "subject": preview["subject"],
                    "body": {"contentType": "Text", "content": preview["body"]},
                    "toRecipients": recipients("to"), "ccRecipients": recipients("cc"),
                    "bccRecipients": recipients("bcc"),
                    "attachments": [{
                        "@odata.type": "#microsoft.graph.fileAttachment",
                        "name": item["name"],
                        "contentBytes": base64.b64encode(part.get_payload(decode=True) or b"").decode(),
                    } for item, part in zip(preview["attachments"], message.iter_attachments())],
                }
                try:
                    created = graph(token, f"/users/{quote(mailbox)}/messages", method="POST", payload=payload)
                except ConnectionProblem:
                    return {"state": "unknown", "message": "Outlook may have created the draft; check Drafts before retrying."}
                draft_id = str(created.get("id") or "")
                if not draft_id:
                    return {"state": "unknown", "message": "Outlook did not confirm the draft identity; check Drafts before retrying."}
                db.execute("UPDATE drafts SET state='saved',draft_id=? WHERE job_id=?", (draft_id, job_id))
                db.commit()
            else:
                draft_id = row["draft_id"]
            readback = graph(token, f"/users/{quote(mailbox)}/messages/{quote(draft_id, safe='')}",
                             params={"$select": "id,isDraft,parentFolderId,subject,body,toRecipients,ccRecipients,bccRecipients"},
                             prefer_text=True)
            folder = graph(token, f"/users/{quote(mailbox)}/mailFolders/drafts", params={"$select": "id"})
            actual_attachments = _stored_attachments(token, f"/users/{quote(mailbox)}/messages/{quote(draft_id, safe='')}")
            if (readback.get("id") != draft_id or readback.get("isDraft") is not True
                    or not folder.get("id") or readback.get("parentFolderId") != folder["id"]):
                raise ConnectionProblem("The Outlook item could not be verified in the Drafts folder.")
            if (str(readback.get("subject") or "").strip() != preview["subject"].strip()
                    or str((readback.get("body") or {}).get("contentType") or "").casefold() != "text"
                    or not _same_text((readback.get("body") or {}).get("content"), preview["body"])):
                raise ConnectionProblem("The Outlook draft subject or body does not match the local draft.")
            for field, graph_field in (("to", "toRecipients"), ("cc", "ccRecipients"), ("bcc", "bccRecipients")):
                expected = [address.casefold() for _, address in email.utils.getaddresses(preview[field])]
                actual = [str((item.get("emailAddress") or {}).get("address") or "").casefold()
                          for item in readback.get(graph_field, [])]
                if actual != expected:
                    raise ConnectionProblem("The Outlook draft recipients do not match the local draft.")
            if actual_attachments != preview["attachments"]:
                raise ConnectionProblem("The Outlook draft attachment bytes do not match the local draft.")
            return {"state": "verified_unsent", "draft_id": draft_id, "mailbox": mailbox}

    def confirmed_send(self, *, job_id, mailbox, eml_path, input_sha256, approved_preview,
                       existing_draft_id=None):
        """Create/read back one Outlook draft, then submit only the frozen approved bytes."""
        mailbox = str(mailbox or "").casefold()
        if mailbox not in {MAILBOX, SECOND_MAILBOX}:
            raise ConnectionProblem("Choose the explicit approved Microsoft sender.")
        path = Path(eml_path)
        if not path.is_file():
            raise ConnectionProblem("The approved draft file is unavailable. Rebuild it before sending.")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != str(input_sha256):
            raise ConnectionProblem("The approved draft bytes changed. Review and confirm the new version.")
        message = email.message_from_bytes(raw, policy=email.policy.default)
        preview = self._message_preview(message)
        if preview != approved_preview:
            raise ConnectionProblem("The draft recipients, body or attachments changed after approval.")
        if not preview["to"]:
            raise ConnectionProblem("The approved draft has no To recipient.")
        if any(item["bytes"] > 3 * 1024 * 1024 for item in preview["attachments"]):
            raise ConnectionProblem("An attachment exceeds this Graph draft upload limit. No mail was sent.")

        account_id = _account_key(mailbox)
        row = self._outbox_row(job_id)
        fingerprint = hashlib.sha256(json.dumps(
            {"mailbox": mailbox, "input": input_sha256, "preview": preview},
            sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        if row and row["input_sha256"] != fingerprint:
            raise ConnectionProblem("This job was already used for a different approved send.")
        if row and existing_draft_id and row["draft_id"] and row["draft_id"] != existing_draft_id:
            raise ConnectionProblem("This send job is already bound to another Outlook draft.")
        if row and row["state"] in ("accepted", "sent_observed"):
            return {
                "ok": True, "state": row["state"], "job_id": job_id, "reused": True,
                "draft_id": row["draft_id"], "mailbox": mailbox,
            }
        if row and row["state"] == "submitting":
            return {
                "ok": False, "state": "unknown", "job_id": job_id, "mailbox": mailbox,
                "message": "Microsoft may have accepted this send. Do not resend; reconcile Sent Items first.",
                "draft_id": row.get("draft_id"),
            }

        token = self._token(
            account_id, CAPABILITIES["outlook_draft"]["scopes"] + CAPABILITIES["outlook_send"]["scopes"]
        )
        if not row:
            self._outbox_upsert(
                job_id, input_sha256=fingerprint, mailbox=mailbox, state="preparing",
                draft_id=existing_draft_id,
            )
            row = self._outbox_row(job_id)

        draft_id = row.get("draft_id")
        internet_id = row.get("internet_message_id")
        if not draft_id:
            attachments = []
            for item, part in zip(preview["attachments"], message.iter_attachments()):
                payload = part.get_payload(decode=True) or b""
                attachments.append({
                    "@odata.type": "#microsoft.graph.fileAttachment",
                    "name": item["name"],
                    "contentBytes": base64.b64encode(payload).decode(),
                })
            payload = {
                "subject": preview["subject"],
                "body": {"contentType": "Text", "content": preview["body"]},
                "toRecipients": [
                    recipient for value in preview["to"]
                    for recipient in self._graph_recipient(value)
                ],
                "ccRecipients": [
                    recipient for value in preview["cc"]
                    for recipient in self._graph_recipient(value)
                ],
                "bccRecipients": [
                    recipient for value in preview["bcc"]
                    for recipient in self._graph_recipient(value)
                ],
                "attachments": attachments,
            }
            created = graph(token, f"/users/{quote(mailbox)}/messages", method="POST", payload=payload)
            draft_id = str(created.get("id") or "")
            internet_id = str(created.get("internetMessageId") or "")
            if not draft_id:
                raise ConnectionProblem("Microsoft did not return the created draft identity.")
            self._outbox_upsert(
                job_id, state="draft_saved", draft_id=draft_id,
                internet_message_id=internet_id,
            )

        readback = graph(
            token,
            f"/users/{quote(mailbox)}/messages/{quote(draft_id)}",
            params={"$select": "id,isDraft,subject,body,toRecipients,ccRecipients,bccRecipients,internetMessageId"},
            prefer_text=True,
        )
        stored_attachments = _stored_attachments(token, f"/users/{quote(mailbox)}/messages/{quote(draft_id)}")
        actual = {
            "to": [
                (x.get("emailAddress") or {}).get("address", "")
                for x in readback.get("toRecipients", [])
            ],
            "subject": str(readback.get("subject") or ""),
            "body": str((readback.get("body") or {}).get("content") or ""),
            "attachments": stored_attachments,
        }
        expected_addresses = [
            address for _, address in email.utils.getaddresses(preview["to"])
        ]
        if readback.get("id") != draft_id or readback.get("isDraft") is not True:
            raise ConnectionProblem("Microsoft's item is not the expected unsent draft. Nothing was sent.")
        if actual["subject"].strip() != preview["subject"].strip():
            raise ConnectionProblem("Microsoft's draft subject changed. Nothing was sent.")
        if (str((readback.get("body") or {}).get("contentType") or "").casefold() != "text"
                or not _same_text(actual["body"], preview["body"])):
            raise ConnectionProblem("Microsoft's draft body changed. Nothing was sent.")
        if actual["attachments"] != preview["attachments"]:
            raise ConnectionProblem("Microsoft's draft attachment bytes changed. Nothing was sent.")
        if [x.casefold() for x in actual["to"]] != [x.casefold() for x in expected_addresses]:
            raise ConnectionProblem("Microsoft's draft recipient list changed. Nothing was sent.")
        for field, graph_field in (("cc", "ccRecipients"), ("bcc", "bccRecipients")):
            expected = [address.casefold() for _, address in email.utils.getaddresses(preview[field])]
            actual_recipients = [str((item.get("emailAddress") or {}).get("address") or "").casefold()
                                 for item in readback.get(graph_field, [])]
            if actual_recipients != expected:
                raise ConnectionProblem("Microsoft's draft recipient list changed. Nothing was sent.")

        self._outbox_upsert(job_id, state="submitting")
        try:
            graph(token, f"/users/{quote(mailbox)}/messages/{quote(draft_id)}/send", method="POST")
        except TemporaryConnectionProblem:
            # The line dropped after the request left, so it may have gone. Never call that a failure: he'd send it twice.
            return {
                "ok": False, "state": "unknown", "job_id": job_id, "mailbox": mailbox, "draft_id": draft_id,
                "message": "Microsoft may have accepted this send. Do not resend; reconcile Sent Items first.",
            }
        except ConnectionProblem:
            self._outbox_upsert(job_id, state="draft_saved")         # refused outright: nothing went
            raise
        self._outbox_upsert(job_id, state="accepted")
        return {
            "ok": True, "state": "accepted_by_microsoft", "job_id": job_id,
            "mailbox": mailbox, "draft_id": draft_id,
            "internet_message_id": str(readback.get("internetMessageId") or internet_id or ""),
            "preview": preview, "sent_item_observed": False,
        }

    def resolve_navigation(self, mailbox, ref: str, nav, *, db_path=None):
        """Resolve an indexed OneDrive/SharePoint item and download exact bytes."""
        account_id = _account_key(mailbox.casefold())
        token = self._token(account_id, CAPABILITIES["onedrive"]["scopes"])
        root, _, rel = ref.partition(":")
        record = nav.lookup(root, rel, db_path=db_path)
        if not record or "moved_to" in record:
            raise ConnectionProblem("The navigation lead is no longer current.")
        drive_id = record.get("drive_id")
        item_id = record.get("item_id")
        if not drive_id or not item_id:
            raise ConnectionProblem(
                "This online-only item has no verified Graph identity yet. "
                "Select it from Microsoft or refresh its approved library."
            )
        metadata = graph(
            token, f"/drives/{quote(drive_id, safe='')}/items/{quote(item_id, safe='')}",
            {
                "$select": "id,name,size,eTag,file,webUrl,parentReference",
            },
        )
        if metadata.get("size") != record.get("size") or metadata.get("name") != record.get("name"):
            raise ConnectionProblem("The Microsoft item changed since the navigation index.")
        data = requests.get(
            "https://graph.microsoft.com/v1.0"
            + f"/drives/{quote(drive_id, safe='')}/items/{quote(item_id, safe='')}/content",
            headers={"Authorization": "Bearer " + token},
            timeout=30,
            allow_redirects=True,
        )
        if data.status_code >= 400:
            raise ConnectionProblem(f"Microsoft file download returned HTTP {data.status_code}.")
        body = data.content
        if len(body) != metadata.get("size"):
            raise ConnectionProblem("Downloaded bytes do not match the verified Microsoft item size.")
        nav.record_graph_ids(root, rel, drive_id, item_id, db_path=db_path)
        return {
            "root": root, "rel": rel, "drive_id": drive_id, "item_id": item_id,
            "size": len(body), "sha256": hashlib.sha256(body).hexdigest(),
            "bytes": body,
            "name": metadata.get("name"),
        }


def _microsoft_resource(value):
    if not value:
        return None
    parsed = urlparse(value)
    host = (parsed.hostname or "").casefold()
    if "sharepoint.com" not in host and "teams.microsoft.com" not in host and "onedrive" not in host:
        return None
    if "/l/chat/" in parsed.path or "/chats/" in parsed.path:
        marker = "/l/chat/" if "/l/chat/" in parsed.path else "/chats/"
        item_id = unquote(parsed.path.split(marker, 1)[1].split("/", 1)[0])
        return {
            "kind": "chat",
            "path": f"/chats/{quote(item_id, safe='')}/messages",
        }
    if "/l/message/" in parsed.path:
        channel_id = unquote(parsed.path.split("/l/message/", 1)[1].split("/", 1)[0])
        team_id = parse_qs(parsed.query).get("groupId", [""])[0]
        if not team_id:
            return None
        return {
            "kind": "channel",
            "path": (
                f"/teams/{quote(team_id, safe='')}/channels/"
                f"{quote(channel_id, safe='')}/messages"
            ),
        }
    if "sharepoint.com" in host:
        return {"kind": "sharepoint", "path": None}
    return {"kind": "onedrive", "path": parsed.path or "/me/drive/root/children"}


def _resolve_shared_link(token, value, source):
    parsed = urlparse(value or "")
    if parsed.scheme != "https" or not parsed.hostname:
        raise ConnectionProblem(f"Paste a familiar Microsoft {source} link.")
    encoded = base64.urlsafe_b64encode(value.encode("utf-8")).decode().rstrip("=")
    return graph(
        token,
        "/shares/u!" + encoded + "/driveItem",
        {"$select": "id,name,file,folder,parentReference"},
    )


# Compatibility with the existing API and tests.
Outlook = Microsoft365
