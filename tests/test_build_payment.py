import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
import requests
from payos import PayOS

from fakes import make_database
from utils import utils, views_callback

PAYER = SimpleNamespace(id=2, mention="<@2>", name="payer", display_avatar=SimpleNamespace(url="https://example.com/a.png"))


def build(db, create_payment_link):
    bot = SimpleNamespace(db=db, payos=SimpleNamespace(createPaymentLink=create_payment_link))
    return views_callback.build_payment(1, PAYER, 2000, bot, SimpleNamespace(id=3))


def payment_link(paymentData):
    return SimpleNamespace(expiredAt=paymentData.expiredAt, qrCode="QR DATA")


def test_invoice_is_built_with_the_installed_payos_sdk(monkeypatch):
    requested = []

    # The fake below stands in for this method, so it must exist in the real SDK.
    assert callable(PayOS.createPaymentLink)
    db = make_database(monkeypatch)

    def create_payment_link(paymentData):
        assert paymentData.orderCode in db.invoices.rows, "the invoice must be stored before it can be paid"
        requested.append(paymentData)
        return payment_link(paymentData)

    built = asyncio.run(build(db, create_payment_link))

    assert (requested[0].amount, requested[0].orderCode, requested[0].description) == (2000, built.ordercode, str(built.ordercode))
    assert len(built.description) <= 9, "PayOS allows 9 characters for some banks"
    assert built.expiresat == requested[0].expiredAt
    assert "QR%20DATA" in built.embed.image.url
    assert "> Thành chữ: `Hai nghìn đồng`" in built.embed.description
    assert db.invoices.rows[built.ordercode] == {
        "_id": built.ordercode, "inuser_id": 1, "payer_id": 2, "channel_id": 3, "message_id": None,
        "amount": 2000, "expires_at": built.expiresat, "status": "pending",
    }


def test_order_code_that_is_taken_is_not_used_again(monkeypatch):
    db, codes = make_database(monkeypatch), iter([500_000_000, 500_000_000, 600_000_000])
    monkeypatch.setattr(views_callback.random, "randint", lambda low, high: next(codes))

    async def run():
        return [await views_callback.create_invoice(SimpleNamespace(db=db), 1, payer, 3, 2000) for payer in (20, 30)]

    assert asyncio.run(run()) == [500_000_000, 600_000_000]
    assert [row["payer_id"] for row in db.invoices.rows.values()] == [20, 30]


def test_bot_keeps_running_while_an_invoice_is_built_on_a_slow_network(monkeypatch):
    def slow_request(*args, **kwargs):
        time.sleep(0.5)
        return SimpleNamespace(status_code=503)

    def slow_payos(paymentData):
        time.sleep(0.5)
        return payment_link(paymentData)

    monkeypatch.setattr(requests.Session, "request", slow_request)
    pauses = []

    async def heartbeat():
        while True:
            before = time.monotonic()
            await asyncio.sleep(0.01)
            pauses.append(time.monotonic() - before)

    async def run():
        beating = asyncio.create_task(heartbeat())
        await asyncio.sleep(0)
        built = await build(make_database(monkeypatch), slow_payos)
        await asyncio.sleep(0.05)
        beating.cancel()
        return built

    assert asyncio.run(run()).embed
    assert len(pauses) > 5
    assert max(pauses) < 0.4


def test_building_an_invoice_ends_when_payos_does_not_answer(monkeypatch):
    released = threading.Event()
    monkeypatch.setattr(utils, "PAYOS_TIMEOUT", 0.05, raising=False)

    async def run():
        # The thread is released at the end, otherwise it would keep the test process alive.
        try: await asyncio.wait_for(build(make_database(monkeypatch), lambda paymentData: released.wait(5)), 2)
        finally: released.set()

    with pytest.raises(TimeoutError, match="PayOS"): asyncio.run(run())
