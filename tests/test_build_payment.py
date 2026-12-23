import asyncio
from types import SimpleNamespace

from payos import PayOS

from fakes import make_database
from utils import views_callback


def test_invoice_is_built_with_the_installed_payos_sdk(monkeypatch):
    requested = []

    # The fake below stands in for this method, so it must exist in the real SDK.
    assert callable(PayOS.createPaymentLink)
    db = make_database(monkeypatch)

    def create_payment_link(paymentData):
        assert paymentData.orderCode in db.invoices.rows, "the invoice must be stored before it can be paid"
        requested.append(paymentData)
        return SimpleNamespace(expiredAt=paymentData.expiredAt, qrCode="QR DATA")

    async def amount_in_words(amount):
        return "hai nghìn"

    monkeypatch.setattr(views_callback, "vnd2text", amount_in_words)
    bot = SimpleNamespace(db=db, payos=SimpleNamespace(createPaymentLink=create_payment_link))
    payer = SimpleNamespace(id=2, mention="<@2>", name="payer", display_avatar=SimpleNamespace(url="https://example.com/a.png"))

    async def run():
        return await views_callback.build_payment(1, payer, 2000, bot, SimpleNamespace(id=3))

    built = asyncio.run(run())

    assert (requested[0].amount, requested[0].orderCode, requested[0].description) == (2000, built.ordercode, str(built.ordercode))
    assert len(built.description) <= 9, "PayOS allows 9 characters for some banks"
    assert built.expiresat == requested[0].expiredAt
    assert "QR%20DATA" in built.embed.image.url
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
