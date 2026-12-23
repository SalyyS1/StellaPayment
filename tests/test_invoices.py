import asyncio
import threading
from types import SimpleNamespace

import pytest
from payos import PayOS
from pymongo.errors import AutoReconnect

from cogs import commands as cog_module
from cogs.commands import BotCommands
from fakes import FakeBot, FakeInteraction, make_database
from utils import utils

ORDER = 123456789


@pytest.fixture
def bot(monkeypatch):
    return FakeBot(make_database(monkeypatch))


def add_invoice(bot, order_code=ORDER, **options):
    async def run():
        await bot.db.add_invoice(order_code, 1, 2, 3, 2000, **options)
        await bot.db.set_invoice_message(order_code, 4)

    asyncio.run(run())


def status(bot, order_code=ORDER):
    return bot.db.invoices.rows[order_code]["status"]


def cancel(bot):
    interaction = FakeInteraction()
    asyncio.run(BotCommands.cancelpayment.callback(BotCommands(bot), interaction, ORDER))
    return interaction.reply


def test_cancelling_also_cancels_the_order_at_payos(bot):
    # The fake stands in for this method, so it must exist in the real SDK.
    assert callable(PayOS.cancelPaymentLink)
    add_invoice(bot)
    assert "Đã huỷ" in cancel(bot)
    bot.payos.cancelPaymentLink.assert_called_once_with(ORDER)
    assert status(bot) == "cancelled"
    assert bot.sent_titles() == ["🛑 Hóa đơn đã bị huỷ"]
    bot.message.delete.assert_awaited_once()


def test_failed_cancellation_at_payos_is_shown_and_keeps_the_invoice(bot):
    add_invoice(bot)
    bot.payos.cancelPaymentLink.side_effect = RuntimeError("PayOS is down")
    assert "Chưa huỷ được" in cancel(bot)
    assert status(bot) == "pending"
    bot.message.delete.assert_not_awaited()


def test_invoice_paid_while_it_is_being_cancelled_stays_paid(bot):
    add_invoice(bot)
    bot.payos.cancelPaymentLink.side_effect = lambda order_code: asyncio.run(bot.db.mark_paid(order_code, "TF1"))
    assert "vừa được thanh toán" in cancel(bot)
    assert status(bot) == "paid"


@pytest.mark.parametrize("state, answer", [("paid", "đã thanh toán"), ("cancelled", "Không tìm thấy"), ("expired", "Không tìm thấy"), (None, "Không tìm thấy")])
def test_only_a_pending_invoice_can_be_cancelled(bot, state, answer):
    if state:
        add_invoice(bot)
        bot.db.invoices.rows[ORDER]["status"] = state
    assert answer in cancel(bot)
    bot.payos.cancelPaymentLink.assert_not_called()


def test_overdue_invoices_from_before_a_restart_expire(bot):
    add_invoice(bot, ORDER, expires_at=1)
    add_invoice(bot, ORDER + 1)
    add_invoice(bot, ORDER + 2, expires_at=1)
    asyncio.run(bot.db.mark_paid(ORDER + 2, "TF1"))
    cog = BotCommands(bot)  # a new cog, as after a restart
    for _ in range(2): asyncio.run(cog.expire_invoices())
    assert [status(bot, ORDER + i) for i in range(3)] == ["expired", "pending", "paid"]
    bot.message.delete.assert_awaited_once()
    assert bot.sent_titles() == ["⌛ Hóa đơn đã hết hạn"]


def test_expiry_continues_after_the_database_was_unavailable(bot):
    add_invoice(bot, expires_at=1)
    cog = BotCommands(bot)
    bot.db.invoices.failure = AutoReconnect()
    asyncio.run(cog.expire_invoices())
    bot.db.invoices.failure = None
    asyncio.run(cog.expire_invoices())
    assert status(bot) == "expired"


def test_expiry_runs_while_the_cog_is_loaded(bot):
    add_invoice(bot, expires_at=1)

    async def run():
        cog = BotCommands(bot)
        await cog.cog_load()
        await asyncio.sleep(0.05)
        running = cog.expire_invoices.is_running()
        await cog.cog_unload()
        await asyncio.sleep(0.05)
        return running, cog.expire_invoices.is_running()

    assert asyncio.run(run()) == (True, False)
    bot.wait_until_ready.assert_awaited_once()
    assert status(bot) == "expired"


def request_payment(bot, monkeypatch, build_payment):
    monkeypatch.setattr(cog_module, "build_payment", build_payment)
    interaction = FakeInteraction(channel=bot.channel)
    asyncio.run(BotCommands.payment.callback(BotCommands(bot), interaction, SimpleNamespace(id=2), 2000))
    return interaction.reply


def test_payment_command_stores_the_message_of_the_invoice(bot, monkeypatch):
    async def build_payment(**kwargs):
        await bot.db.add_invoice(ORDER, 1, 2, 3, 2000)
        return SimpleNamespace(ordercode=ORDER, embed=SimpleNamespace(title="QR"), view=None)

    bot.channel.send.return_value = SimpleNamespace(id=77)
    assert "Đã tạo QR" in request_payment(bot, monkeypatch, build_payment)
    assert bot.db.invoices.rows[ORDER]["message_id"] == 77


def test_payment_command_answers_when_payos_refuses_the_order(bot, monkeypatch):
    async def build_payment(**kwargs):
        raise RuntimeError("order exists")

    assert "Không tạo được" in request_payment(bot, monkeypatch, build_payment)
    bot.channel.send.assert_not_awaited()


@pytest.mark.parametrize("payos_error, state", [(None, "cancelled"), (RuntimeError("PayOS is down"), "pending")])
def test_order_is_cancelled_when_its_qr_cannot_be_posted(bot, monkeypatch, payos_error, state):
    async def build_payment(**kwargs):
        await bot.db.add_invoice(ORDER, 1, 2, 3, 2000)
        return SimpleNamespace(ordercode=ORDER, embed=SimpleNamespace(title="QR"), view=None)

    bot.channel.send.side_effect = RuntimeError("missing access")
    bot.payos.cancelPaymentLink.side_effect = payos_error
    assert "Không tạo được" in request_payment(bot, monkeypatch, build_payment)
    bot.payos.cancelPaymentLink.assert_called_once_with(ORDER)
    # An order that may still be payable stays pending until it expires.
    assert status(bot) == state


def test_cancelling_ends_when_payos_does_not_answer(bot, monkeypatch):
    add_invoice(bot)
    released = threading.Event()
    monkeypatch.setattr(utils, "PAYOS_TIMEOUT", 0.05, raising=False)
    bot.payos.cancelPaymentLink.side_effect = lambda order_code: released.wait(5)
    interaction = FakeInteraction()

    async def run():
        # The thread is released at the end, otherwise it would keep the test process alive.
        try: await asyncio.wait_for(BotCommands.cancelpayment.callback(BotCommands(bot), interaction, ORDER), 2)
        finally: released.set()

    asyncio.run(run())
    assert "Chưa huỷ được" in interaction.reply
    assert status(bot) == "pending"
