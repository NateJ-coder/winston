"""MSAL/Graph connector boundaries without Microsoft credentials."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "graph_connector", ROOT / "pi" / "graph_connector.py"
)
graph = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = graph
spec.loader.exec_module(graph)
RESULTS = []


def check(name, value):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}")


class FakeCache:
    has_state_changed = True

    def deserialize(self, _value):
        pass

    def serialize(self):
        return '{"cache":"synthetic"}'


class FakeMsalApp:
    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    def get_accounts(self):
        return [{"username": "test@example.invalid"}]

    def acquire_token_silent(self, scopes, account):
        return {"access_token": "synthetic-token", "expires_in": 3600}


class FakeResponse:
    status_code = 200
    content = b"{}"

    def json(self):
        return {
            "id": "opaque-mailbox-id",
            "displayName": "Synthetic",
            "userPrincipalName": "craig@example.invalid",
            "mail": "craig@example.invalid",
            "value": [{"id": "opaque-folder"}],
        }


def main():
    root = Path(tempfile.mkdtemp(prefix="winston-graph-"))
    try:
        graph.GraphConnector(root)
        missing = False
    except graph.GraphConnectorError:
        missing = True
    check("a Microsoft client ID is required; no silent public client is assumed", missing)

    connector = graph.GraphConnector(root, "00000000-0000-0000-0000-000000000001")
    account = connector.add_account("craig-work", "craig@sectionalts.co")
    check("account calls are bound to an explicit mailbox",
          account["mailbox"] == "craig@sectionalts.co"
          and not account["scopes"])
    check("incremental mail scope does not include send or calendar write",
          set(connector.scopes_for("mail_read")).isdisjoint(
              {"Mail.Send", "Calendars.ReadWrite"}
          )
          and "Mail.ReadBasic" in connector.scopes_for("mail_read"))
    check("MSAL receives resource scopes only",
          {"offline_access", "openid", "profile"}.isdisjoint(
              connector.scopes_for("mail_read")
          )
          and connector.scopes_for("identity") == ["User.Read"])
    check("Graph references are opaque and hash-free",
          graph.graph_reference(
              "drive", "opaque-drive", "opaque-item", etag="W/\"abc\"", size=42
          ).startswith("graph:drive:opaque-drive:opaque-item#etag="))

    with patch.dict(
        sys.modules,
        {"msal": type("MSAL", (), {
            "SerializableTokenCache": FakeCache,
            "PublicClientApplication": FakeMsalApp,
        })},
    ):
        status = connector.authenticate("craig-work", "identity")
        again = connector.silent_status("craig-work", "identity")
    check("silent token renewal works after recreating the connector process",
          status["renewed_silently"] and again["silent"])
    cache_files = list((root / "cache").glob("*"))
    check("token cache and key are encrypted (and private on POSIX)",
          cache_files
          and (os.name == "nt" or all((p.stat().st_mode & 0o777) == 0o600 for p in cache_files))
          and not any(b"synthetic-token" in p.read_bytes() for p in cache_files))

    connector.token = lambda *_args: "synthetic-token"
    requests = type("Requests", (), {"request": lambda *_args, **_kwargs: FakeResponse()})
    with patch.dict(sys.modules, {"requests": requests}):
        identity = connector.verify_identity("craig-work")
        mailbox = connector.verify_mailbox("craig-work")
    check("mailbox identity and one minimal folder read are distinct verifications",
          identity["signed_in"] and mailbox["folder_read"]
          and identity["requested_mailbox"] == mailbox["mailbox"]
          and mailbox["items_disclosed"] == 0)
    check("verification records contain hashes, not account content",
          len(identity["signed_in_identity_sha256"]) == 16
          and "userPrincipalName" not in identity)

    forgotten = connector.forget("craig-work")
    check("forget removes the cache and clears verified scopes",
          forgotten["deleted"]
          and not list((root / "cache").glob("craig-work.token-cache"))
          and connector.account("craig-work")["scopes"] == [])

    created = []
    connector.graph = lambda label, feature, method, path, **kwargs: (
        created.append((label, feature, method, path, kwargs))
        or (
            {"id": "draft-1"}
            if "/messages" in path
            else {"value": []}
        )
    )
    draft = connector.create_draft(
        "craig-work",
        to=["prospect@example.invalid"],
        subject="Synthetic introduction",
        body="Would you be available for an introductory meeting?",
        request_id="draft-1",
    )
    draft_again = connector.create_draft(
        "craig-work",
        to=["prospect@example.invalid"],
        subject="Synthetic introduction",
        body="Would you be available for an introductory meeting?",
        request_id="draft-1",
    )
    check("ordinary email creates one unsent draft and no send operation",
          draft["is_draft"] and not draft["sent"] and draft_again["existing"]
          and all(call[2] == "POST" and "/sendMail" not in call[3] for call in created))
    connector.enable_prospective_scheduling(
        "craig-work",
        policy_id="prospect-policy-v1",
        mailbox="craig@sectionalts.co",
        duration_minutes=30,
        timezone="UTC",
        work_start="09:00",
        work_end="17:00",
    )
    created.clear()

    def calendar_graph(label, feature, method, path, **kwargs):
        created.append((label, feature, method, path, kwargs))
        return {"value": []} if method == "GET" else {"id": "event-1"}

    connector.graph = calendar_graph
    booked = connector.book_prospective_slot(
        "craig-work",
        policy_id="prospect-policy-v1",
        thread_id="thread-1",
        attendee="prospect@example.invalid",
        subject="Introductory meeting",
        offered_start="2026-12-10T10:00:00+00:00",
        accepted_start="2026-12-10T10:00:00+00:00",
    )
    check("exact offered slot creates one calendar event and invitation",
          booked["status"] == "booked"
          and booked["invitation_count"] == 1
          and [call[2] for call in created] == ["GET", "POST"])
    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
