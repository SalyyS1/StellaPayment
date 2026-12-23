import asyncio
from types import SimpleNamespace

from payos import PayOS

from utils import views_callback


def test_invoice_is_built_with_the_installed_payos_sdk(monkeypatch):
    requested = []

    # The fake below stands in for this method, so it must exist in the real SDK.
    assert callable(PayOS.createPaymentLink)

    def create_payment_link(paymentData):
        requested.append(paymentData)
        return SimpleNamespace(expiredAt=paymentData.expiredAt, qrCode="QR DATA")

    async def amount_in_words(amount):
        return "hai nghìn"

    monkeypatch.setattr(views_callback.requests, "post", lambda *args, **kwargs: SimpleNamespace(json=lambda: {"key": "abc123"}))
    monkeypatch.setattr(views_callback, "vnd2text", amount_in_words)
    bot = SimpleNamespace(payos=SimpleNamespace(createPaymentLink=create_payment_link))
    payer = SimpleNamespace(id=2, mention="<@2>", name="payer", display_avatar=SimpleNamespace(url="https://example.com/a.png"))

    async def run():
        return await views_callback.build_payment(1, payer, 2000, bot, SimpleNamespace(id=3))

    built = asyncio.run(run())

    assert (requested[0].amount, requested[0].orderCode, requested[0].description) == (2000, built.ordercode, "abc123")
    assert built.expiresat == requested[0].expiredAt
    assert "QR%20DATA" in built.embed.image.url
