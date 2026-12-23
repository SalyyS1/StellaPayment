import asyncio
from types import SimpleNamespace

from cogs.commands import BotCommands, roles

GUILD_ID = 1

# One donor in the server, one known only from the user cache, one unknown.
DONORS = [{"_id": 10, "total_amount": 5000}, {"_id": 20, "total_amount": 3000}, {"_id": 30, "total_amount": 2000}]


class FakeInteraction:
    def __init__(self):
        members = {10: SimpleNamespace(mention="<@10>", display_name="Member")}
        self.guild = SimpleNamespace(id=GUILD_ID, get_member=members.get)
        self.user = SimpleNamespace(roles=[SimpleNamespace(id=roles[0])])
        self.embeds = []
        self.response = SimpleNamespace(defer=self._defer, is_done=lambda: True)
        self.followup = SimpleNamespace(send=self._send)

    async def _defer(self, **kwargs):
        pass

    async def _send(self, embed, **kwargs):
        self.embeds.append(embed)


def make_cog():
    async def donors(*args):
        return DONORS

    return BotCommands(SimpleNamespace(
        guild_id=GUILD_ID,
        get_user={20: SimpleNamespace(name="cached")}.get,
        db=SimpleNamespace(list_customers=donors, top_donors=donors),
    ))


def test_list_shows_member_cached_and_unknown_customers():
    interaction = FakeInteraction()
    asyncio.run(BotCommands.list_customers.callback(make_cog(), interaction))
    assert interaction.embeds[0].description == (
        "**#1** <@10>\n> :bust_in_silhouette: `Member` `<10>`\n> :coin: `5.000vnđ`\n\n"
        "**#2** <@20>\n> :bust_in_silhouette: `cached` `<20>`\n> :coin: `3.000vnđ`\n\n"
        "**#3** <@30>\n> :bust_in_silhouette: `ID: 30` `<30>`\n> :coin: `2.000vnđ`\n"
    )


def test_top_shows_members_and_unknown_donors():
    interaction = FakeInteraction()
    asyncio.run(BotCommands.top.callback(make_cog(), interaction, "tháng", 5))
    assert interaction.embeds[0].description == "🥇 <@10> — `5.000vnđ`\n🥈 <@20> — `3.000vnđ`\n🥉 <@30> — `2.000vnđ`"
