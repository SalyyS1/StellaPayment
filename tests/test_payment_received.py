import asyncio
from types import SimpleNamespace

import pytest

from cogs import commands as cog_module
from cogs.commands import BotCommands, PaymentRecord


class FakeBot:
    guild_id = 1

    def __init__(self, *records):
        self.pending_payments = {record.description: record for record in records}
        self.saved, self.logs, self.errors, self.channels = [], [], [], []
        self.logger = SimpleNamespace(error=self.errors.append)
        self.db = SimpleNamespace(save=self._save)

    async def _save(self, user_id, amount):
        self.saved.append((user_id, amount))

    async def fetch_user(self, user_id):
        return SimpleNamespace(id=user_id, name=str(user_id), mention=f"<@{user_id}>", display_avatar=SimpleNamespace(url="https://example.com/a.png"))

    def get_guild(self, guild_id):
        return None

    def get_channel(self, channel_id):
        self.channels.append(channel_id)

    async def log(self, title, message, user=None):
        self.logs.append((title, message))


def invoice():
    return PaymentRecord("abc123", 5555, 2000, inuser_id=1, payer_id=2, channel_id=3, message_id=4, expires_at=0)


def webhook(**changes):
    data = {"orderCode": 5555, "amount": 2000, "description": "CS1 abc123", "code": "00", **changes}
    return {"success": True, "desc": "success", "data": data}


@pytest.fixture
def pastes(monkeypatch):
    # Anyone can publish a paste, so its content does not prove who an invoice belongs to.
    requested = []

    def get(url, **kwargs):
        requested.append(url)
        return SimpleNamespace(text="10 20 30")

    monkeypatch.setattr(cog_module.requests, "get", get)
    return requested


def receive(bot, body):
    asyncio.run(BotCommands(bot).on_payos(body))
    assert bot.errors == []


def test_payment_is_credited_to_the_payer_of_the_matching_invoice(pastes):
    bot = FakeBot(invoice())
    receive(bot, webhook(description="CS1 otherpaste"))
    assert bot.saved == [(2, 2000)]
    assert bot.channels == [3]
    assert pastes == []


@pytest.mark.parametrize("amount", [1, 1999, 2001])
def test_amount_that_differs_from_the_invoice_is_reported_and_not_credited(pastes, amount):
    bot = FakeBot(invoice())
    receive(bot, webhook(amount=amount))
    assert bot.saved == []
    assert "abc123" in bot.pending_payments
    [(title, message)] = bot.logs
    assert "không khớp" in title
    assert "5555" in message


def test_signed_failure_code_is_not_credited(pastes):
    bot = FakeBot(invoice())
    receive(bot, webhook(code="01"))
    assert bot.saved == []
    assert "thất bại" in bot.logs[0][0]


def test_payment_for_an_invoice_no_longer_in_memory_still_uses_the_paste(pastes):
    bot = FakeBot()
    receive(bot, webhook())
    assert bot.saved == [(20, 2000)]
    assert bot.channels == [30]
    assert pastes == ["https://api.pastes.dev/abc123"]
