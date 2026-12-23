import uvicorn
import asyncio
import discord
import os
from dotenv import load_dotenv
from utils.bot import Bot
from utils.payment_receiver import receive_payment, report
from utils.payos_webhook import verify_webhook
from fastapi import FastAPI, HTTPException, Request
from contextlib import asynccontextmanager

load_dotenv()

discord.utils.setup_logging(root=False)    
app = FastAPI(title="Stella | Callback")
bot = Bot("!", help_command=None, intents=discord.Intents.all())
bot.guild_id = getattr(bot, "guild_id", None)

@asynccontextmanager
async def lifespan(app: FastAPI):
    bot.logger.info("Starting application...")
    asyncio.create_task(bot.start(os.getenv("DISCORD_TOKEN")))
    yield
    bot.logger.info("Shutting down...")
    await bot.close()

app.router.lifespan_context = lifespan  

@app.post("/api/payos")
async def payos_callback(request: Request):
    try:
        data = verify_webhook(await request.body(), os.getenv("PAYOS_CHECKSUM_KEY"))
    except ValueError as e:
        bot.logger.warning(f"Rejected PayOS webhook: {e}")
        raise HTTPException(status_code=400, detail="Invalid webhook")
    try:
        await receive_payment(bot, data)
    except Exception as e:
        # Without a success status PayOS knows that the payment has not been processed.
        bot.logger.error(f"Could not store a payment: {e}")
        report(bot, "❌ Chưa lưu được giao dịch", f"Đơn `{data['data'].get('orderCode')}`, số tiền `{data['data'].get('amount')}`. Vui lòng kiểm tra trên PayOS nếu giao dịch không xuất hiện sau đó. Lỗi: `{type(e).__name__}`")
        raise HTTPException(status_code=503, detail="Payment not stored")
    return {"success": True}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=19131, loop="asyncio")