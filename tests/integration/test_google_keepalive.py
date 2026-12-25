"""Google keep-alive: refresh outcomes, alert de-duplication, recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from api.integrations import google_oauth
from api.services import google_keepalive as ka


class _FakeDb:
    def commit(self):
        pass

    def rollback(self):
        pass


@pytest.fixture
def harness(monkeypatch):
    ka._state.clear()
    sent: list[str] = []
    outcome: dict = {}

    def fake_refresh(_db, _aid):
        if "raise" in outcome:
            raise outcome["raise"]
        return google_oauth.RefreshResult(
            access_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            refresh_token_expires_at=outcome.get("rt_expires"),
            email="avi@example.com",
            scopes=(),
        )

    monkeypatch.setattr(google_oauth, "force_refresh", fake_refresh)
    monkeypatch.setattr(ka, "_alert_parents", lambda _db, _aid, text: sent.append(text) or True)
    monkeypatch.setattr(ka, "_reconnect_url", lambda _db, _aid: "http://x/assistant")
    row = SimpleNamespace(assistant_id=7, granted_email="avi@example.com")
    yield SimpleNamespace(
        run=lambda: ka._check_assistant(_FakeDb(), row),
        sent=sent,
        outcome=outcome,
        state=lambda: ka._state[7],
    )
    ka._state.clear()


def test_healthy_grant_records_ok_and_sends_nothing(harness):
    harness.run()
    assert harness.state().last_ok_at is not None
    assert harness.state().last_error is None
    assert harness.sent == []


def test_revoked_grant_alerts_once_then_again_after_recovery(harness):
    harness.outcome["raise"] = google_oauth.GoogleRefreshRevoked("invalid_grant: Token has been expired or revoked.")
    harness.run()
    harness.run()
    assert len(harness.sent) == 1
    assert "Reconnect here" in harness.sent[0]
    assert harness.state().revoked

    harness.outcome.clear()
    harness.run()
    assert not harness.state().revoked

    harness.outcome["raise"] = google_oauth.GoogleRefreshRevoked("invalid_grant")
    harness.run()
    assert len(harness.sent) == 2


def test_transient_failure_is_logged_not_alerted(harness):
    harness.outcome["raise"] = google_oauth.GoogleOAuthError("Token endpoint unreachable")
    harness.run()
    assert harness.sent == []
    assert "unreachable" in harness.state().last_error
    assert not harness.state().revoked


def test_fixed_lifetime_grant_warns_once_when_close(harness):
    harness.outcome["rt_expires"] = datetime.now(timezone.utc) + timedelta(days=6)
    harness.run()
    assert harness.sent == []
    assert harness.state().refresh_token_expires_at is not None

    harness.outcome["rt_expires"] = datetime.now(timezone.utc) + timedelta(hours=20)
    harness.run()
    harness.run()
    assert len(harness.sent) == 1
    assert "Testing mode" in harness.sent[0]


# ---------------------------------------------------------------------------
# Each person's Google Contacts connection is kept alive too.
# ---------------------------------------------------------------------------

import json  # noqa: E402
import uuid  # noqa: E402

import httpx  # noqa: E402
from google.oauth2.credentials import Credentials  # noqa: E402
from sqlalchemy import select  # noqa: E402

from api import models  # noqa: E402
from api.config import get_settings  # noqa: E402
from api.crypto import decrypt_str  # noqa: E402
from api.db import SessionLocal  # noqa: E402
from api.integrations import telegram, twilio_sms  # noqa: E402
from api.integrations.contacts import connections  # noqa: E402
from api.integrations.contacts.base import ContactsAuthExpired  # noqa: E402
from api.integrations.contacts.google import CONTACTS_SCOPE  # noqa: E402


class _Resp:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.headers = {"content-type": "application/json"}
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


_HEALTHY = {"access_token": "fresh-access-token", "expires_in": 3599}
_REVOKED = _Resp(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})


def _grant(refresh_token: str) -> Credentials:
    return Credentials(
        token="old-access-token",
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id="client-id",
        client_secret="client-secret",
        scopes=[CONTACTS_SCOPE],
        expiry=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=3),
    )


@pytest.fixture
def google(monkeypatch):
    """A stand-in for Google's token endpoint, Telegram and Twilio.

    ``answers`` maps a refresh token to what Google says about it; any
    other grant (left in the test database by another test) is healthy.
    Nothing here can reach a real service.
    """
    answers: dict = {}
    asked: list[str] = []
    sent: list[SimpleNamespace] = []

    def token_endpoint(url, data=None, **_kw):
        assert url == "https://oauth2.googleapis.com/token"
        assert data["grant_type"] == "refresh_token"
        asked.append(data["refresh_token"])
        answer = answers.get(data["refresh_token"], _HEALTHY)
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, _Resp) else _Resp(200, answer)

    def blocked(*_a, **_kw):
        raise AssertionError("test tried to reach a real service")

    monkeypatch.setattr(google_oauth.httpx, "post", token_endpoint)
    monkeypatch.setattr(google_oauth.httpx, "get", blocked)
    monkeypatch.setattr(Credentials, "refresh", blocked)
    monkeypatch.setattr(
        telegram, "send_message",
        lambda *, bot_token, chat_id, text, **_kw: sent.append(
            SimpleNamespace(via="telegram", to=chat_id, text=text)
        ) or 1,
    )
    monkeypatch.setattr(
        twilio_sms, "send_sms",
        lambda *, to_phone, body, **_kw: sent.append(
            SimpleNamespace(via="sms", to=to_phone, text=body)
        ) or "SM-test",
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "test-bot-token")
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", "AC-test")
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "test-auth")
    monkeypatch.setattr(settings, "TWILIO_PRIMARY_PHONE", "+15550000000")
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://avi.example.com")
    ka._contacts_state.clear()
    yield SimpleNamespace(answers=answers, asked=asked, sent=sent)
    ka._contacts_state.clear()


@pytest.fixture
def members(db, test_family):
    """Two parents: Ben is on Telegram, Sarah is reachable by SMS only."""
    tag = uuid.uuid4().hex[:6]
    rows = {
        "ben": models.Person(
            family_id=test_family["family_id"], first_name=f"KaBen{tag}", last_name="Keepalive",
            primary_family_relationship="parent", email_address=f"ben.{tag}@example.com",
            telegram_user_id=int(uuid.uuid4().int % 10**9) + 10**9,
        ),
        "sarah": models.Person(
            family_id=test_family["family_id"], first_name=f"KaSarah{tag}", last_name="Keepalive",
            primary_family_relationship="parent", email_address=f"sarah.{tag}@example.com",
            mobile_phone_number="+15550001111",
        ),
    }
    db.add_all(rows.values())
    db.commit()
    yield rows
    db.rollback()
    ids = [p.person_id for p in rows.values()]
    for row in db.execute(
        select(models.ContactProviderConnection).where(
            models.ContactProviderConnection.person_id.in_(ids)
        )
    ).scalars():
        db.delete(row)
    db.commit()
    for person in db.execute(select(models.Person).where(models.Person.person_id.in_(ids))).scalars():
        db.delete(person)
    db.commit()


def _connect(db, person, refresh_token=None):
    refresh_token = refresh_token or f"refresh-{uuid.uuid4().hex}"
    row = connections.save_google_connection(
        db, person_id=person.person_id, account_identifier=person.email_address,
        creds=_grant(refresh_token), scopes=[CONTACTS_SCOPE],
    )
    db.commit()
    return row.contact_provider_connection_id, refresh_token


def _stored(db, connection_id):
    db.expire_all()
    row = db.get(models.ContactProviderConnection, connection_id)
    return row, json.loads(decrypt_str(row.credentials_encrypted))


def test_contacts_grant_is_refreshed_every_run_even_when_nobody_uses_it(db, members, google):
    cid, refresh_token = _connect(db, members["ben"])

    ka._check_contacts_connections(db)
    ka._check_contacts_connections(db)

    assert google.asked.count(refresh_token) == 2
    row, grant = _stored(db, cid)
    assert grant["token"] == "fresh-access-token"
    assert grant["refresh_token"] == refresh_token
    assert row.token_expires_at > datetime.now(timezone.utc) + timedelta(minutes=50)
    assert row.needs_reconnect is False
    state = ka._contacts_state[cid]
    assert state.last_ok_at is not None and state.last_error is None
    assert state.refresh_token_expires_at is None
    assert google.sent == []


def test_dead_contacts_grant_is_flagged_and_its_owner_told_once(db, members, google):
    ben, sarah = members["ben"], members["sarah"]
    cid, refresh_token = _connect(db, ben)
    _connect(db, sarah)
    google.answers[refresh_token] = _REVOKED

    ka._check_contacts_connections(db)
    ka._check_contacts_connections(db)

    row, _ = _stored(db, cid)
    assert row.needs_reconnect is True
    # Told once, on the channel they use, with their own reconnect link.
    assert [(m.via, m.to) for m in google.sent] == [("telegram", ben.telegram_user_id)]
    text = google.sent[0].text
    assert ben.email_address in text and "invalid_grant" in text
    assert f"https://avi.example.com/api/contacts/google/oauth/start?person_id={ben.person_id}" in text
    # A flagged connection is not sent to Google again.
    assert google.asked.count(refresh_token) == 1
    with pytest.raises(ContactsAuthExpired):
        connections.adapter_for_person(db, ben.person_id)


def test_contacts_grant_with_an_end_date_warns_its_owner_once_when_close(db, members, google):
    sarah = members["sarah"]
    cid, refresh_token = _connect(db, sarah)

    google.answers[refresh_token] = {**_HEALTHY, "refresh_token_expires_in": 6 * 86400}
    ka._check_contacts_connections(db)
    assert google.sent == []
    expires = ka._contacts_state[cid].refresh_token_expires_at
    assert timedelta(days=5, hours=23) < expires - datetime.now(timezone.utc) <= timedelta(days=6)

    google.answers[refresh_token] = {**_HEALTHY, "refresh_token_expires_in": 20 * 3600}
    ka._check_contacts_connections(db)
    ka._check_contacts_connections(db)
    assert [(m.via, m.to) for m in google.sent] == [("sms", "+15550001111")]
    assert "Testing mode" in google.sent[0].text
    assert f"person_id={sarah.person_id}" in google.sent[0].text
    assert _stored(db, cid)[0].needs_reconnect is False


@pytest.mark.parametrize(
    "answer",
    [httpx.ConnectError("no route to host"), _Resp(503, {"error": "backend_error"})],
    ids=["offline", "google-5xx"],
)
def test_a_blip_at_google_neither_flags_nor_alerts(db, members, google, answer):
    cid, refresh_token = _connect(db, members["ben"])
    google.answers[refresh_token] = answer

    ka._check_contacts_connections(db)

    row, grant = _stored(db, cid)
    assert row.needs_reconnect is False
    assert grant["token"] == "old-access-token"
    assert ka._contacts_state[cid].last_error
    assert not ka._contacts_state[cid].revoked
    assert google.sent == []


def test_reconnecting_while_google_is_being_asked_keeps_the_new_grant(db, members, google):
    ben = members["ben"]
    cid, old_token = _connect(db, ben)

    def reconnect_then_refuse_the_old_grant():
        with SessionLocal() as other:
            connections.save_google_connection(
                other, person_id=ben.person_id, account_identifier=ben.email_address,
                creds=_grant("brand-new-refresh-token"), scopes=[CONTACTS_SCOPE],
            )
            other.commit()
        return _REVOKED

    google.answers[old_token] = reconnect_then_refuse_the_old_grant
    ka._check_contacts_connections(db)

    row, grant = _stored(db, cid)
    assert grant["refresh_token"] == "brand-new-refresh-token"
    assert row.needs_reconnect is False
    assert google.sent == []


def test_one_broken_connection_does_not_stop_the_rest(db, members, google, monkeypatch):
    first, _ = _connect(db, members["ben"])
    second, _ = _connect(db, members["sarah"])
    seen: list[int] = []

    def check(_db, row):
        seen.append(row.contact_provider_connection_id)
        if row.contact_provider_connection_id == first:
            raise RuntimeError("corrupt blob")

    monkeypatch.setattr(ka, "_check_contacts_connection", check)
    ka._check_contacts_connections(db)
    assert first in seen and second in seen


def test_run_once_checks_contacts_even_when_there_is_nothing_else(monkeypatch, google):
    checked: list[str] = []
    monkeypatch.setattr(ka, "_check_assistant", lambda _db, _row: checked.append("assistant"))
    monkeypatch.setattr(ka, "_check_contacts_connections", lambda _db: checked.append("contacts"))
    ka.run_once()
    assert checked[-1] == "contacts"

    def crash(_db):
        raise RuntimeError("database went away")

    monkeypatch.setattr(ka, "_check_contacts_connections", crash)
    ka.run_once()  # never raises


def test_alerts_go_by_telegram_then_sms_and_respect_an_sms_opt_out(google):
    def person(**fields):
        base = dict(telegram_user_id=None, mobile_phone_number=None, sms_opted_out=False)
        return SimpleNamespace(**{**base, **fields})

    assert ka._send_to_person(person(telegram_user_id=42, mobile_phone_number="+15550002222"), "hi")
    assert ka._send_to_person(person(mobile_phone_number="+15550002222"), "hi")
    assert not ka._send_to_person(person(mobile_phone_number="+15550003333", sms_opted_out=True), "hi")
    assert not ka._send_to_person(person(), "hi")
    assert [(m.via, m.to) for m in google.sent] == [("telegram", 42), ("sms", "+15550002222")]


def test_token_endpoint_answers_are_read_correctly(google):
    creds = _grant("rt-1")
    google.answers["rt-1"] = {**_HEALTHY, "refresh_token_expires_in": 604799}
    result = google_oauth.refresh_access_token(creds)
    assert creds.token == "fresh-access-token" and not creds.expired
    left = result.refresh_token_expires_at - datetime.now(timezone.utc)
    assert timedelta(days=6, hours=23) < left <= timedelta(days=7)

    google.answers["rt-1"] = _HEALTHY
    assert google_oauth.refresh_access_token(creds).refresh_token_expires_at is None

    google.answers["rt-1"] = _REVOKED
    with pytest.raises(google_oauth.GoogleRefreshRevoked, match="invalid_grant"):
        google_oauth.refresh_access_token(creds)

    google.answers["rt-1"] = _Resp(500, {"error": "internal_failure"})
    with pytest.raises(google_oauth.GoogleOAuthError) as caught:
        google_oauth.refresh_access_token(creds)
    assert not isinstance(caught.value, google_oauth.GoogleRefreshRevoked)

    # No refresh token at all: a reconnect is needed, and Google isn't asked.
    asked_before = len(google.asked)
    with pytest.raises(google_oauth.GoogleRefreshRevoked):
        google_oauth.refresh_access_token(
            Credentials(token="t", refresh_token=None, client_id="c", client_secret="s")
        )
    assert len(google.asked) == asked_before
