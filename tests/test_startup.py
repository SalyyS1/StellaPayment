import asyncio

import main
from cogs.commands import BotCommands


def test_app_starts_bot_and_closes_it_on_shutdown(monkeypatch):
    calls = []

    async def fake_start(token):
        calls.append(("start", token))

    async def fake_close():
        calls.append(("close",))

    monkeypatch.setattr(main.bot, "start", fake_start)
    monkeypatch.setattr(main.bot, "close", fake_close)

    async def run():
        incoming, sent = asyncio.Queue(), asyncio.Queue()
        server = asyncio.create_task(main.app({"type": "lifespan"}, incoming.get, sent.put))
        await incoming.put({"type": "lifespan.startup"})
        started = await asyncio.wait_for(sent.get(), 5)
        await asyncio.sleep(0)
        await incoming.put({"type": "lifespan.shutdown"})
        stopped = await asyncio.wait_for(sent.get(), 5)
        await server
        return started["type"], stopped["type"]

    assert asyncio.run(run()) == ("lifespan.startup.complete", "lifespan.shutdown.complete")
    assert calls == [("start", "test-token"), ("close",)]


def test_payos_webhook_route_is_registered():
    assert main.app.url_path_for("payos_callback") == "/api/payos"


def test_slash_commands_are_registered():
    names = {command.name for command in BotCommands(main.bot).get_app_commands()}
    assert {"payment", "cancelpayment", "list", "top", "export"} <= names
