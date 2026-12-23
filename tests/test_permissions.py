import asyncio
from types import SimpleNamespace

import pytest

from cogs.commands import BotCommands
from fakes import FakeBot, FakeInteraction, make_database


@pytest.fixture
def bot(monkeypatch):
    return FakeBot(make_database(monkeypatch))


def customer():
    interaction = FakeInteraction()
    interaction.user.roles = []
    return interaction


def outsider():
    interaction = FakeInteraction()
    interaction.guild = None
    return interaction


REFUSED = pytest.mark.parametrize("who, answer", [(customer, "không có quyền"), (outsider, "chỉ có thể sử dụng trong server")])


@REFUSED
@pytest.mark.parametrize("command, args", [("payment", (SimpleNamespace(id=2), 2000)), ("cancelpayment", (123456789,))])
def test_refusal_is_shown_after_the_command_was_deferred(bot, who, answer, command, args):
    interaction = who()
    asyncio.run(getattr(BotCommands, command).callback(BotCommands(bot), interaction, *args))
    assert answer in interaction.reply
    assert interaction.followup.send.await_args.kwargs["ephemeral"] is True
    assert bot.db.invoices.rows == {}
    bot.payos.cancelPaymentLink.assert_not_called()


@REFUSED
def test_refusal_is_the_first_response_of_other_commands(bot, who, answer):
    interaction = who()
    asyncio.run(BotCommands.daily.callback(BotCommands(bot), interaction))
    interaction.response.send_message.assert_awaited_once()
    sent = interaction.response.send_message.await_args.kwargs
    assert answer in sent["embed"].title
    assert sent["ephemeral"] is True
    interaction.followup.send.assert_not_awaited()
