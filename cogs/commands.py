from __future__ import annotations
import time
import discord
import psutil
import io
from typing import Optional
from discord.ui import Button, View
from discord import app_commands
from discord.ext import commands, tasks
from datetime import datetime
from utils.utils import call_payos, vndformat, EmbedX
from utils.views import PaginatedView
from utils.views_callback import build_payment

roles = [1195351303182889031, 1204404049210769418, 1280481283713273969, 894579088843485244, 1275479502050426901]

class BotCommands(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.expire_invoices.start()

    async def cog_unload(self):
        self.expire_invoices.cancel()

    async def attempt(self, action):
        """Await a Discord request whose failure must not stop the steps after it."""
        try: return await action
        except Exception as e: self.bot.logger.error(f"Discord request failed: {e}")

    async def find_message(self, invoice: dict):
        """Return the channel of an invoice and its QR message, None for what is not available."""
        channel = self.bot.get_channel(invoice["channel_id"])
        if not isinstance(channel, (discord.TextChannel, discord.Thread)): return None, None
        if not invoice["message_id"]: return channel, None
        return channel, await self.attempt(channel.fetch_message(invoice["message_id"]))

    async def withdraw_invoice(self, order_code: int):
        """Cancel an invoice that staff are told was not created. If PayOS does not confirm it, the invoice expires by itself."""
        try:
            await call_payos(self.bot.payos.cancelPaymentLink, order_code)
            await self.bot.db.close_invoice(order_code, "cancelled")
        except Exception as e: self.bot.logger.error(f"Could not cancel invoice {order_code}: {e}")

    async def hasperm(self, interaction: discord.Interaction) -> bool:
        # Discord accepts only one first response, and a deferred command has already given it.
        reply = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        if not interaction.guild or interaction.guild.id != self.bot.guild_id:
            view = View().add_item(Button(label="Click to join Stella Studio", url="https://discord.gg/4EBvf37MkU", style=discord.ButtonStyle.link))
            await reply(embed=EmbedX("❌ Lệnh này chỉ có thể sử dụng trong server Stella Studio", color=discord.Color.red()), view=view, ephemeral=True)
            return False
        if not any(role.id in roles for role in interaction.user.roles):
            await reply(embed=EmbedX("❌ Bạn không có quyền sử dụng lệnh này!", color=discord.Color.red()), ephemeral=True)
            return False
        return True

    @app_commands.command(name="payment", description="Định dạng <user> <số tiền> [ghi chú]")
    @app_commands.describe(user="Vui lòng chọn khách hàng", amount="Định dạng tiền VNĐ", note="Ghi chú ngắn sẽ hiển thị trong hoá đơn")
    async def payment(self, interaction: discord.Interaction, user: discord.User, amount: int, note: Optional[str] = None):
        await interaction.response.defer(ephemeral=True)
        if not await self.hasperm(interaction): return
        if amount < 2000:
            await interaction.followup.send(embed=EmbedX("❌ Số tiền tối thiểu là 2,000 VND", color=discord.Color.red()), ephemeral=True)
            return

        pay = None
        try:
            pay = await build_payment(inuser=interaction.user.id, payer=user, amount=amount, bot=self.bot, channel=interaction.channel, note=note)
            sent: discord.Message = await interaction.channel.send(embed=pay.embed, view=pay.view)
        except Exception as e:
            self.bot.logger.error(f"Could not create an invoice: {e}")
            if pay: await self.withdraw_invoice(pay.ordercode)
            await interaction.followup.send(embed=EmbedX("❌ Không tạo được hóa đơn", "Vui lòng thử lại sau.", discord.Color.red()), ephemeral=True)
            return
        # The QR is already usable: without its message id it only cannot be deleted later.
        try: await self.bot.db.set_invoice_message(pay.ordercode, sent.id)
        except Exception as e: self.bot.logger.error(f"Could not store the message of invoice {pay.ordercode}: {e}")

        await interaction.followup.send(embed=EmbedX("✅ Đã tạo QR trong kênh", color=discord.Color.green()), ephemeral=True)

    @tasks.loop(minutes=1)
    async def expire_invoices(self):
        """Close overdue invoices. They are read from the database, so a restart does not lose any."""
        try:
            for invoice in await self.bot.db.due_invoices():
                if not await self.bot.db.close_invoice(invoice["_id"], "expired"): continue
                channel, msg = await self.find_message(invoice)
                if not msg: continue
                await self.attempt(msg.delete())
                await self.attempt(channel.send(embed=EmbedX("⌛ Hóa đơn đã hết hạn", f"Đơn `{invoice['_id']}` cho <@{invoice['payer_id']}> đã hết hạn.", discord.Color.orange())))
        except Exception as e: self.bot.logger.error(f"Auto-expire error: {e}")

    @expire_invoices.before_loop
    async def before_expire_invoices(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="cancelpayment", description="Huỷ một hóa đơn đang chờ (theo mã đơn)")
    @app_commands.describe(order_code="Mã đơn (orderCode) đã tạo")
    async def cancelpayment(self, interaction: discord.Interaction, order_code: int):
        await interaction.response.defer(ephemeral=True)
        if not await self.hasperm(interaction): return
        invoice = await self.bot.db.get_invoice(order_code)
        if invoice and invoice["status"] == "paid":
            await interaction.followup.send(embed=EmbedX("ℹ️ Hóa đơn này đã thanh toán trước đó", color=discord.Color.blue()), ephemeral=True)
            return
        if not invoice or invoice["status"] != "pending":
            await interaction.followup.send(embed=EmbedX("❌ Không tìm thấy hóa đơn đang chờ với mã này", color=discord.Color.red()), ephemeral=True)
            return
        try:
            # A saved QR stays payable until PayOS itself has cancelled the order.
            await call_payos(self.bot.payos.cancelPaymentLink, order_code)
            closed = await self.bot.db.close_invoice(order_code, "cancelled")
        except Exception as e:
            self.bot.logger.error(f"Could not cancel invoice {order_code}: {e}")
            await interaction.followup.send(embed=EmbedX("❌ Chưa huỷ được hóa đơn", f"Mã đơn `{order_code}` có thể vẫn thanh toán được. Vui lòng thử lại hoặc kiểm tra trên PayOS.", discord.Color.red()), ephemeral=True)
            return
        if not closed:
            await interaction.followup.send(embed=EmbedX("ℹ️ Hóa đơn này vừa được thanh toán hoặc hết hạn", color=discord.Color.blue()), ephemeral=True)
            return
        channel, msg = await self.find_message(invoice)
        if msg:
            await self.attempt(channel.send(reference=msg, mention_author=False,
                embed=EmbedX("🛑 Hóa đơn đã bị huỷ", f"Đơn `{order_code}` đã bị huỷ bởi <@{interaction.user.id}>.", discord.Color.red())))
            await self.attempt(msg.delete())

        await interaction.followup.send(embed=EmbedX("✅ Đã huỷ hóa đơn", f"Mã đơn: `{order_code}` cho <@{invoice['payer_id']}> đã được huỷ thành công.", discord.Color.green()), ephemeral=True)

    @app_commands.command(name="status", description="Show bot status")
    async def status(self, interaction: discord.Interaction):
        if not await self.hasperm(interaction): return
        ram = psutil.virtual_memory()
        desc = (
            f"📡 **Ping:** `{round(self.bot.latency * 1000, 1)}ms`\n"
            f"💾 **RAM:** `{ram.used // (1024 * 1024):,} MB / {ram.total // (1024 * 1024):,} MB ({ram.percent}%)`\n"
            f"🕒 **Uptime:** `{str(datetime.now() - self.bot.start_time).split('.')[0]}`"
        )
        await interaction.response.send_message(embed=EmbedX("📊 Bot Status", desc, discord.Color.green()))

    @app_commands.command(name="list", description="Liệt kê danh sách khách hàng")
    async def list_customers(self, interaction: discord.Interaction):
        if not await self.hasperm(interaction): return
        await interaction.response.defer()
        customers = await self.bot.db.list_customers()
        if not customers: return await interaction.followup.send(embed=EmbedX(":x: Danh sách trống", "Chưa có giao dịch nào.", discord.Color.orange()))

        guilds = interaction.guild
        lines = []
        for idx, c in enumerate(customers, start=1):
            uid, total = int(c["_id"]), c.get("total_amount", 0)
            member, cached = guilds.get_member(uid) if guilds else None, self.bot.get_user(uid)
            mention = member.mention if member else f"<@{uid}>"
            name = member.display_name if member else cached.name if cached else f"ID: {uid}"
            lines.append(f"**#{idx}** {mention}\n> :bust_in_silhouette: `{name}` `<{uid}>`\n> :coin: `{vndformat(total)}`\n")

        await PaginatedView(lines, 5, ":notepad_spiral: Danh sách khách hàng").send_message(interaction)

    @app_commands.command(name="top", description="Top đóng góp theo khoảng thời gian")
    @app_commands.describe(period="ngày | tuần | tháng", limit="Số lượng hiển thị (5-10)")
    async def top(self, interaction: discord.Interaction, period: str, limit: Optional[int] = 5):
        if not await self.hasperm(interaction): return
        await interaction.response.defer()
        lim = max(1, min(int(limit or 5), 10))
        docs = await self.bot.db.top_donors(period, lim)
        if not docs:
            return await interaction.followup.send(embed=EmbedX(":x: Không có dữ liệu", "Chưa có giao dịch trong khoảng thời gian này.", discord.Color.orange()))
        guild = interaction.guild
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = []
        for idx, d in enumerate(docs, start=1):
            uid, total = int(d["_id"]), int(d.get("total_amount", 0))
            member, cached = guild.get_member(uid) if guild else None, self.bot.get_user(uid)
            prefix = medals.get(idx, f"#{idx}")
            mention = member.mention if member else f"<@{uid}>"
            lines.append(f"{prefix} {mention} — `{vndformat(total)}`")
        await interaction.followup.send(embed=EmbedX(f"📊 Top {lim} — {period}", "\n".join(lines), discord.Color.blue()))

    @app_commands.command(name="history", description="Lịch sử giao dịch của bạn theo khoảng thời gian")
    @app_commands.describe(period="ngày | tuần | tháng")
    async def history(self, interaction: discord.Interaction, period: str):
        if not await self.hasperm(interaction): return
        await interaction.response.defer(ephemeral=True)
        total, records = await self.bot.db.user_history(interaction.user.id, period)
        if not records:
            return await interaction.followup.send(embed=EmbedX(":x: Không có giao dịch", "Bạn chưa có giao dịch trong khoảng thời gian này.", discord.Color.orange()), ephemeral=True)
        lines = []
        for r in records[:20]:
            ts = r.get("timestamp")
            ts_unix = int(ts.timestamp()) if hasattr(ts, "timestamp") else 0
            amt = int(r.get("amount", 0))
            lines.append(f"• `{vndformat(amt)}` — <t:{ts_unix}:f>")
        desc = f"Tổng: `{vndformat(total)}`\n\n" + "\n".join(lines)
        await interaction.followup.send(embed=EmbedX("🧾 Lịch sử giao dịch", desc, discord.Color.blurple()), ephemeral=True)

    @app_commands.command(name="myrank", description="Xem thứ hạng donate tháng này")
    async def myrank(self, interaction: discord.Interaction):
        if not await self.hasperm(interaction): return
        rank, total, population = await self.bot.db.rank_in_month(interaction.user.id)
        if not rank:
            return await interaction.response.send_message(embed=EmbedX("🏅 Xếp hạng","Bạn chưa có đóng góp trong tháng này.",discord.Color.orange()), ephemeral=True)
        await interaction.response.send_message(embed=EmbedX("🏅 Xếp hạng", f"Bạn đang đứng hạng **#{rank}/{population}** với tổng `{vndformat(total)}`", discord.Color.gold()), ephemeral=True)

    @app_commands.command(name="daily", description="Thống kê donate hôm nay")
    async def daily(self, interaction: discord.Interaction):
        if not await self.hasperm(interaction): return
        total, count = await self.bot.db.server_totals("day")
        await interaction.response.send_message(embed=EmbedX("📈 Hôm nay", f"Giao dịch: `{count}`\nTổng: `{vndformat(total)}`", discord.Color.green()))

    @app_commands.command(name="serverstats", description="Tổng doanh thu hôm nay/tuần/tháng")
    @app_commands.describe(period="ngày | tuần | tháng")
    async def serverstats(self, interaction: discord.Interaction, period: str):
        if not await self.hasperm(interaction): return
        total, count = await self.bot.db.server_totals(period)
        await interaction.response.send_message(embed=EmbedX("🏦 Doanh thu", f"Kỳ: `{period}`\nGiao dịch: `{count}`\nTổng: `{vndformat(total)}`", discord.Color.purple()))

    @app_commands.command(name="compare", description="So sánh donate giữa bạn và người khác")
    @app_commands.describe(user="Người để so sánh", period="ngày | tuần | tháng")
    async def compare(self, interaction: discord.Interaction, user: discord.User, period: str):
        if not await self.hasperm(interaction): return
        a, b = await self.bot.db.compare_users(interaction.user.id, user.id, period)
        more = interaction.user if a >= b else user
        await interaction.response.send_message(embed=EmbedX("⚖️ So sánh", f"{interaction.user.mention}: `{vndformat(a)}`\n{user.mention}: `{vndformat(b)}`\n\nNgười đóng góp nhiều hơn: **{more.mention}**", discord.Color.teal()))

    @app_commands.command(name="resetstats", description="[Admin] Reset thống kê theo khoảng thời gian")
    @app_commands.describe(period="ngày | tuần | tháng")
    async def resetstats(self, interaction: discord.Interaction, period: str):
        if not await self.hasperm(interaction): return
        await interaction.response.defer(ephemeral=True)
        deleted = await self.bot.db.reset_stats(period)
        await interaction.followup.send(embed=EmbedX("🧹 Đã reset", f"Đã xoá `{deleted}` giao dịch trong kỳ `{period}`.", discord.Color.red()), ephemeral=True)

    @app_commands.command(name="check", description="[Admin] Xem tổng và lịch sử của một user")
    @app_commands.describe(user="Người dùng cần kiểm tra")
    async def check(self, interaction: discord.Interaction, user: discord.User):
        if not await self.hasperm(interaction): return
        await interaction.response.defer(ephemeral=True)
        total, count, recent = await self.bot.db.check_user(user.id)
        if not count:
            return await interaction.followup.send(embed=EmbedX(":x: Không có dữ liệu", f"{user.mention} chưa có giao dịch.", discord.Color.orange()), ephemeral=True)
        lines = []
        for r in recent:
            ts = r.get("timestamp")
            ts_unix = int(ts.timestamp()) if hasattr(ts, "timestamp") else 0
            amt = int(r.get("amount", 0))
            lines.append(f"• `{vndformat(amt)}` — <t:{ts_unix}:f>")
        desc = f"Người dùng: {user.mention}\nTổng: `{vndformat(total)}` — Giao dịch: `{count}`\n\n" + "\n".join(lines)
        await interaction.followup.send(embed=EmbedX("🔎 Kiểm tra người dùng", desc, discord.Color.blurple()), ephemeral=True)

    @app_commands.command(name="export", description="[Admin] Xuất CSV lịch sử giao dịch một tháng")
    @app_commands.describe(month="Tháng (1-12)", year="Năm (mặc định: năm hiện tại)")
    async def export(self, interaction: discord.Interaction, month: int, year: Optional[int] = None):
        if not await self.hasperm(interaction): return
        await interaction.response.defer(ephemeral=True)
        filename, content = await self.bot.db.export_month_csv(month, year)
        buf = io.BytesIO(content.encode('utf-8'))
        await interaction.followup.send(content="CSV xuất thành công", file=discord.File(buf, filename=filename), ephemeral=True)

    @commands.Cog.listener()
    async def on_payment_problem(self, title: str, message: str) -> None:
        await self.bot.wait_until_ready()
        await self.attempt(self.bot.log(title, message))

    @commands.Cog.listener()
    async def on_payment_recorded(self, invoice: dict) -> None:
        """Thank the customer. The payment is already stored, so every step here is best effort."""
        await self.bot.wait_until_ready()
        payer_id = invoice["payer_id"]
        payer = await self.attempt(self.bot.fetch_user(payer_id))
        guild = self.bot.get_guild(self.bot.guild_id)
        member = guild.get_member(payer_id) if guild else None
        role = guild.get_role(894580615146508289) if guild else None

        embed = EmbedX(
            ":ringed_planet: Thanh toán thành công",
            (
                "Cảm ơn bạn đã sử dụng dịch vụ của chúng tôi\n\n"
                ":bank: **|** **Thông tin**:\n"
                f"> Người thụ hưởng: <@{invoice['inuser_id']}>\n"
                f"> Số tiền đã thanh toán: `{invoice['amount']:,}vnđ`\n"
                f"> Thanh toán bởi: <@{payer_id}>\n"
                f"> Mã đơn: `{invoice['_id']}`\n\n"
                f":hourglass: Thời gian thanh toán: **<t:{int(time.time())}:F>**\n"
            ),
            discord.Color.blue()
        )
        if payer: embed.set_author(name=payer.name, icon_url=payer.display_avatar.url)
        if member and role and role not in member.roles:
            try:
                await member.add_roles(role)
                embed.description += f"\n> Đã thêm role `Customer` cho `{member.name}`!"
            except Exception as e: self.bot.logger.error(f"Could not give the customer role to {payer_id}: {e}")

        channel, msg = await self.find_message(invoice)
        if channel:
            reference = msg.to_reference(fail_if_not_exists=False) if msg else None
            await self.attempt(channel.send(reference=reference, mention_author=False, embed=embed))
        if msg: await self.attempt(msg.delete())
        await self.attempt(self.bot.log(embed.title, embed.description, payer))
