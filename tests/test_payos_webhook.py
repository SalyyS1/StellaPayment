import asyncio
import hashlib
import hmac
import json

import pytest
from pymongo.errors import AutoReconnect

import main
from fakes import make_database

CHECKSUM_KEY = "test-checksum-key"  # same value as in conftest.py


def signed_body(key=CHECKSUM_KEY, **changes):
    data = {
        "orderCode": 123, "amount": 3000, "description": "VQRIO123", "accountNumber": "12345678",
        "reference": "TF230204212323", "transactionDateTime": "2023-02-04 18:25:00", "currency": "VND",
        "paymentLinkId": "124c33293c43417ab7879e14c8d9eb18", "code": "00", "desc": "Thành công",
        "counterAccountBankId": "", "counterAccountBankName": None, "counterAccountName": None,
        "counterAccountNumber": None, "virtualAccountName": None, "virtualAccountNumber": None,
        **changes,
    }
    # Written out here instead of calling the SDK, so that the tests pin the PayOS format.
    text = "&".join(f"{name}={'' if data[name] is None else data[name]}" for name in sorted(data))
    signature = hmac.new(key.encode(), text.encode(), hashlib.sha256).hexdigest()
    return {"code": "00", "desc": "success", "success": True, "data": data, "signature": signature}


@pytest.fixture
def received(monkeypatch):
    bodies = []

    async def receive_payment(bot, body):
        bodies.append(body)

    monkeypatch.setattr(main, "receive_payment", receive_payment)
    return bodies


def post(body):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    sent = []

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": "/api/payos", "raw_path": b"/api/payos", "query_string": b"", "root_path": "",
        "headers": [(b"content-type", b"application/json")], "client": ("127.0.0.1", 1), "server": ("test", 80),
    }
    asyncio.run(main.app(scope, receive, send))
    return next(message["status"] for message in sent if message["type"] == "http.response.start")


def test_signed_webhook_is_accepted_and_received_once(received):
    body = signed_body()
    assert post(body) == 200
    assert received == [body]


def test_signed_webhook_is_accepted_when_payos_adds_a_field(received):
    body = signed_body(newField="x")
    assert post(body) == 200
    assert received == [body]


@pytest.mark.parametrize("body", [
    pytest.param({"success": True, "data": {"description": "abc123", "amount": 999999999}}, id="unsigned payment"),
    pytest.param({"success": False, "desc": "spam"}, id="unsigned failure"),
    pytest.param({**signed_body(), "signature": None}, id="null signature"),
    pytest.param({**signed_body(), "signature": ""}, id="empty signature"),
    pytest.param({**signed_body(), "signature": 123}, id="numeric signature"),
    pytest.param({**signed_body(), "signature": "chữ ký"}, id="non-ascii signature"),
    pytest.param({**signed_body(), "data": None}, id="null data"),
    pytest.param({**signed_body(), "data": []}, id="list data"),
    pytest.param({**signed_body(), "data": {}}, id="empty data"),
    pytest.param({**signed_body(), "data": {**signed_body()["data"], "amount": 999999999}}, id="amount changed"),
    pytest.param({**signed_body(), "data": {**signed_body()["data"], "items": [1]}}, id="unexpected list"),
    pytest.param(signed_body(key="another-key"), id="wrong key"),
    pytest.param([], id="not an object"),
    pytest.param(b"", id="empty request"),
    pytest.param(b"not json", id="not json"),
    pytest.param(b"\xff\xfe\xfd", id="not text"),
    pytest.param(b"[" * 100_000, id="deeply nested"),
])
def test_unverified_webhook_is_rejected_and_not_received(received, body):
    assert post(body) == 400
    assert received == []


@pytest.mark.parametrize("key", ["", "  ", None])
def test_webhook_is_rejected_when_no_checksum_key_is_configured(received, monkeypatch, key):
    # An empty key would otherwise let anyone compute a valid signature.
    if key is None: monkeypatch.delenv("PAYOS_CHECKSUM_KEY")
    else: monkeypatch.setenv("PAYOS_CHECKSUM_KEY", key)
    assert post(signed_body(key=key or "")) == 400
    assert received == []


def test_payment_is_acknowledged_only_once_it_is_stored(monkeypatch):
    db, events = make_database(monkeypatch), []
    monkeypatch.setattr(main.bot, "db", db)
    monkeypatch.setattr(main.bot, "dispatch", lambda *args: events.append(args))
    asyncio.run(db.add_invoice(123, 1, 2, 3, 3000))

    db.payments.failure = AutoReconnect("no database at db.example.com")
    assert post(signed_body()) == 503
    [(event, title, message)] = events
    assert (event, title) == ("payment_problem", "❌ Chưa lưu được giao dịch")
    assert "`123`" in message and "db.example.com" not in message

    db.payments.failure = None
    assert [post(signed_body()), post(signed_body())] == [200, 200]
    assert [(row["user_id"], row["amount"]) for row in db.payments.rows.values()] == [(2, 3000)]
    assert [event[0] for event in events[1:]] == ["payment_recorded"]
