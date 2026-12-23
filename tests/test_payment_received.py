import asyncio
from types import SimpleNamespace

import pytest
from pymongo.errors import AutoReconnect

from cogs.commands import BotCommands
from fakes import FakeBot, make_database
from utils import payment_receiver
from utils.payment_receiver import receive_payment

ORDER = 123456789
LEGACY_ORDER = 5555


@pytest.fixture
def bot(monkeypatch):
    """A bot with one pending invoice: member 1 asks user 2 for 2000 in channel 3."""
    bot = FakeBot(make_database(monkeypatch))
    asyncio.run(bot.db.add_invoice(ORDER, 1, 2, 3, 2000))
    asyncio.run(bot.db.set_invoice_message(ORDER, 4))
    return bot


@pytest.fixture
def pastes(monkeypatch):
    """The paste service: records the pages asked for and answers with `response`."""
    service = SimpleNamespace(requested=[], response=SimpleNamespace(status_code=200, text="10 20 30", raise_for_status=lambda: None))

    def get(url, **kwargs):
        service.requested.append(url)
        if isinstance(service.response, Exception): raise service.response
        return service.response

    monkeypatch.setattr(payment_receiver.requests, "get", get)
    return service


def webhook(**changes):
    data = {"orderCode": ORDER, "amount": 2000, "description": f"CS1 {ORDER}", "reference": "TF1", "code": "00", **changes}
    return {"success": True, "desc": "success", "data": data}


def receive(bot, body):
    """Handle a webhook, then let the cog show the result as Discord events would."""
    async def run():
        await receive_payment(bot, body)
        cog = BotCommands(bot)
        while bot.events:
            name, *args = bot.events.pop(0)
            await getattr(cog, f"on_{name}")(*args)

    asyncio.run(run())


def saved(bot):
    return [(row["user_id"], row["amount"]) for row in bot.db.payments.rows.values()]


def test_payment_is_credited_to_the_payer_of_the_matching_invoice(bot, pastes):
    receive(bot, webhook(description="CS1 otherpaste"))
    assert saved(bot) == [(2, 2000)]
    assert bot.db.invoices.rows[ORDER]["status"] == "paid"
    bot.get_channel.assert_called_once_with(3)
    bot.member.add_roles.assert_awaited_once_with(bot.role)
    bot.channel.fetch_message.assert_awaited_once_with(4)
    bot.message.delete.assert_awaited_once()
    assert bot.sent_titles() == [":ringed_planet: Thanh toán thành công"]
    assert pastes.requested == []


def test_repeated_webhook_is_counted_and_shown_once(bot):
    for _ in range(3): receive(bot, webhook())
    assert saved(bot) == [(2, 2000)]
    assert len(bot.sent_titles()) == len(bot.logs) == 1


def test_webhooks_handled_at_the_same_time_are_counted_once(bot):
    async def run():
        await asyncio.gather(*(receive_payment(bot, webhook()) for _ in range(3)))

    asyncio.run(run())
    assert saved(bot) == [(2, 2000)]
    assert [event[0] for event in bot.events] == ["payment_recorded"]


def test_payment_is_not_counted_again_after_its_row_was_reset(bot):
    receive(bot, webhook())
    assert asyncio.run(bot.db.reset_stats("ngày")) == 1
    receive(bot, webhook())
    assert saved(bot) == []


def test_payment_is_kept_when_every_discord_request_fails(bot):
    failure = RuntimeError("Discord is down")
    for request in (bot.fetch_user, bot.member.add_roles, bot.channel.fetch_message, bot.channel.send): request.side_effect = failure
    receive(bot, webhook())
    assert saved(bot) == [(2, 2000)]
    bot.channel.send.assert_awaited_once()
    assert "Đã thêm role" not in bot.logs[0][1]


@pytest.mark.parametrize("collection", ["payments", "invoices", "meta"])
def test_database_failure_is_raised_and_the_next_webhook_completes_the_payment(bot, collection):
    getattr(bot.db, collection).failure = AutoReconnect()
    with pytest.raises(AutoReconnect): asyncio.run(receive_payment(bot, webhook()))
    assert bot.events == []
    getattr(bot.db, collection).failure = None
    receive(bot, webhook())
    assert saved(bot) == [(2, 2000)]
    assert len(bot.sent_titles()) == 1


def test_stop_between_payment_and_invoice_update_is_repaired(bot):
    asyncio.run(bot.db.save(2, 2000, ORDER))
    receive(bot, webhook())
    assert saved(bot) == [(2, 2000)]
    assert bot.db.invoices.rows[ORDER]["status"] == "paid"
    assert len(bot.sent_titles()) == 1


def test_second_transfer_for_a_paid_invoice_is_reported(bot):
    receive(bot, webhook())
    receive(bot, webhook(reference="TF2"))
    assert saved(bot) == [(2, 2000)]
    title, message = bot.logs[-1]
    assert "nhiều lần" in title
    assert "TF2" in message


@pytest.mark.parametrize("status", ["cancelled", "expired"])
def test_payment_after_the_invoice_was_closed_is_recorded_and_reported(bot, status):
    assert asyncio.run(bot.db.close_invoice(ORDER, status))
    receive(bot, webhook())
    assert saved(bot) == [(2, 2000)]
    assert "Thanh toán muộn" in bot.logs[0][0]
    assert len(bot.sent_titles()) == 1


@pytest.mark.parametrize("amount", [1, 1999, 2001])
def test_amount_that_differs_from_the_invoice_is_reported_and_not_credited(bot, amount):
    receive(bot, webhook(amount=amount))
    assert saved(bot) == []
    assert bot.db.invoices.rows[ORDER]["status"] == "pending"
    [(title, message)] = bot.logs
    assert "không khớp" in title
    assert str(ORDER) in message


def test_signed_failure_code_is_not_credited(bot):
    receive(bot, webhook(code="01"))
    assert saved(bot) == []
    assert "thất bại" in bot.logs[0][0]


def test_payment_for_an_unknown_order_is_reported_without_reading_a_paste(bot, pastes):
    receive(bot, webhook(orderCode=987654321, description="CS1 abc123"))
    assert saved(bot) == []
    [(title, message)] = bot.logs
    assert "Không tìm thấy" in title
    assert "987654321" in message
    assert pastes.requested == []


def test_payment_for_an_invoice_made_before_the_upgrade_still_uses_the_paste(bot, pastes):
    for _ in range(2): receive(bot, webhook(orderCode=LEGACY_ORDER, description="CS1 abc123"))
    assert saved(bot) == [(20, 2000)]
    bot.get_channel.assert_called_once_with(30)
    assert pastes.requested == ["https://api.pastes.dev/abc123"]


def test_unreachable_paste_service_is_raised_so_that_payos_sends_the_payment_again(bot, pastes):
    pastes.response = payment_receiver.requests.ConnectionError()
    with pytest.raises(payment_receiver.requests.ConnectionError):
        asyncio.run(receive_payment(bot, webhook(orderCode=LEGACY_ORDER, description="CS1 abc123")))


@pytest.mark.parametrize("status, text", [(404, "Not Found"), (200, "no ids here"), (200, "")])
def test_payment_without_a_usable_paste_is_reported(bot, pastes, status, text):
    pastes.response = SimpleNamespace(status_code=status, text=text, raise_for_status=lambda: None)
    receive(bot, webhook(orderCode=LEGACY_ORDER, description="CS1 abc123"))
    assert saved(bot) == []
    assert "Không tìm thấy" in bot.logs[0][0]


def test_payments_stored_without_an_order_code_stay_valid(bot):
    async def run():
        for amount in (1000, 5000): await bot.db.payments.insert_one({"user_id": 2, "amount": amount})
        await receive_payment(bot, webhook())

    asyncio.run(run())
    assert saved(bot) == [(2, 1000), (2, 5000), (2, 2000)]
