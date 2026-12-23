import asyncio
import discord

PAYOS_TIMEOUT = 30  # seconds
DIGITS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")

def vndformat(amount: int) -> str:
    return f"{amount:,}vnđ".replace(",", ".")

def group2words(group: int, leading: bool) -> list[str]:
    """Read three digits. Only the leading group of a number leaves out its zero hundreds."""
    hundreds, tens, ones = group // 100, group // 10 % 10, group % 10
    words = [] if leading and not hundreds else [DIGITS[hundreds], "trăm"]
    if tens > 1: words += [DIGITS[tens], "mươi"]
    elif tens: words.append("mười")
    elif ones and words: words.append("lẻ")
    if ones == 1 and tens > 1: words.append("mốt")
    elif ones == 5 and tens: words.append("lăm")
    elif ones: words.append(DIGITS[ones])
    return words

def number2words(number: int) -> list[str]:
    """Read a positive number in Vietnamese."""
    billions, rest = divmod(number, 1_000_000_000)
    words = number2words(billions) + ["tỷ"] if billions else []
    for unit, name in ((1_000_000, ["triệu"]), (1000, ["nghìn"]), (1, [])):
        group = rest // unit % 1000
        if group: words += group2words(group, leading=not words) + name
    return words

def vnd2text(amount: int) -> str:
    return f"{' '.join(number2words(amount) or ['không'])} đồng".capitalize()

async def call_payos(method, *args, **kwargs):
    """Call the PayOS SDK, which blocks and has no timeout of its own, without stopping the bot.

    After a TimeoutError the request may still reach PayOS.
    """
    try: return await asyncio.wait_for(asyncio.to_thread(method, *args, **kwargs), PAYOS_TIMEOUT)
    except asyncio.TimeoutError: raise TimeoutError(f"PayOS did not answer within {PAYOS_TIMEOUT} seconds") from None

def EmbedX(title: str, desc: str = "", color: int | discord.Color = discord.Color.blurple()) -> discord.Embed:
    return discord.Embed(title=title, description=desc, color=color, timestamp=discord.utils.utcnow())