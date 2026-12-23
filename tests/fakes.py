"""In-memory stand-ins for MongoDB and Discord. Nothing here opens a connection."""
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from pymongo.errors import DuplicateKeyError

from cogs.commands import roles
from utils import database

COMPARE = {"$ne": lambda value, other: value != other, "$lte": lambda value, other: value <= other, "$gte": lambda value, other: value >= other}


def matches(row, query):
    return all(
        all(COMPARE[name](row.get(field), other) for name, other in wanted.items()) if isinstance(wanted, dict) else row.get(field) == wanted
        for field, wanted in query.items()
    )


class FakeCollection:
    """The part of a Motor collection that the bot uses to write payments and invoices, with a unique _id."""

    def __init__(self):
        self.rows = {}
        self.failure = None  # raised by every request while it is set

    def _find(self, query):
        if self.failure: raise self.failure
        return [row for row in self.rows.values() if matches(row, query)]

    async def insert_one(self, row):
        self._find({})
        row = dict(row)
        row.setdefault("_id", f"generated-{len(self.rows)}")
        if row["_id"] in self.rows: raise DuplicateKeyError("E11000 duplicate key error")
        self.rows[row["_id"]] = row

    async def find_one(self, query, projection=None):
        return next((dict(row) for row in self._find(query)), None)

    async def find(self, query):
        for row in self._find(query): yield dict(row)

    async def update_one(self, query, update, upsert=False):
        found = self._find(query)[:1]
        for row in found: row.update(update.get("$set", {}))
        return SimpleNamespace(modified_count=len(found))

    async def find_one_and_update(self, query, update):
        before = await self.find_one(query)
        if before: await self.update_one({"_id": before["_id"]}, update)
        return before

    async def delete_many(self, query):
        found = self._find(query)
        for row in found: del self.rows[row["_id"]]
        return SimpleNamespace(deleted_count=len(found))


def make_database(monkeypatch):
    """The real DataBase class on top of empty fake collections."""
    monkeypatch.setattr(database, "AsyncIOMotorClient", lambda *args, **kwargs: defaultdict(lambda: defaultdict(FakeCollection)))
    return database.DataBase(SimpleNamespace(logger=Mock()))


class FakeBot:
    """Records what the bot shows. Every payment event is kept in `events` until a test delivers it."""
    guild_id = 1

    def __init__(self, db):
        self.db = db
        self.events, self.logs = [], []
        self.logger = Mock()
        self.message = Mock(spec=discord.Message)
        self.channel = Mock(spec=discord.TextChannel)
        self.channel.fetch_message.return_value = self.message
        self.member = Mock(spec=discord.Member, roles=[])
        self.role = Mock(spec=discord.Role)
        self.guild = Mock(spec=discord.Guild)
        self.guild.get_member.return_value = self.member
        self.guild.get_role.return_value = self.role
        self.get_guild = Mock(return_value=self.guild)
        self.get_channel = Mock(return_value=self.channel)
        self.fetch_user = AsyncMock(return_value=SimpleNamespace(name="payer", display_avatar=SimpleNamespace(url="https://example.com/a.png")))
        self.wait_until_ready = AsyncMock()
        self.payos = SimpleNamespace(cancelPaymentLink=Mock())

    def dispatch(self, *event):
        self.events.append(event)

    async def log(self, title, message, user=None):
        self.logs.append((title, message))

    def sent_titles(self):
        return [call.kwargs["embed"].title for call in self.channel.send.await_args_list]


class FakeInteraction:
    """A slash command used by staff in the right server."""

    def __init__(self, channel=None):
        self.guild = SimpleNamespace(id=FakeBot.guild_id)
        self.user = SimpleNamespace(id=1, roles=[SimpleNamespace(id=roles[0])])
        self.channel = channel
        # Discord accepts one first response to a command; everything after it has to be a followup.
        self.responded = False
        self.response = Mock(is_done=lambda: self.responded, defer=AsyncMock(side_effect=self._respond), send_message=AsyncMock(side_effect=self._respond))
        self.followup = AsyncMock()

    async def _respond(self, *args, **kwargs):
        if self.responded: raise discord.InteractionResponded(SimpleNamespace())
        self.responded = True

    @property
    def reply(self):
        self.followup.send.assert_awaited_once()
        return self.followup.send.await_args.kwargs["embed"].title
