import asyncio
import requests
from urllib.parse import quote
from pymongo.errors import DuplicateKeyError
from utils.utils import vndformat

# Order codes used while invoices were kept in memory and their ids in a paste (see find_legacy_invoice).
LEGACY_ORDER_CODES = range(1000, 1_000_000)
LATE = {"cancelled": "đã bị huỷ", "expired": "đã hết hạn"}

def report(bot, title: str, message: str) -> None:
    """Tell staff about a payment that needs attention, in the console and in the log channel."""
    bot.logger.warning(f"{title}: {message}")
    bot.dispatch("payment_problem", title, message)

async def receive_payment(bot, body: dict) -> None:
    """Store the payment of a verified webhook; everything shown on Discord is dispatched for later.

    Returning means that the webhook may be acknowledged. An exception means that the payment is not
    safely stored and PayOS has to send the webhook again; repeated webhooks are counted only once.
    """
    data = body["data"]
    # PayOS signs only the inner data, so its result code must agree with the unsigned outer fields.
    succeeded = bool(body.get("success", False)) or str(body.get("desc", "")).lower() == "success"
    if not succeeded or data.get("code", "00") != "00":
        return report(bot, "❌ Webhook thất bại", f"Payload: `{body}`")

    order_code, amount, reference = int(data["orderCode"]), int(data["amount"]), data.get("reference")
    invoice = await bot.db.get_invoice(order_code)
    if not invoice and order_code in LEGACY_ORDER_CODES:
        invoice = await find_legacy_invoice(bot.db, order_code, amount, str(data.get("description")))
    if not invoice:
        return report(bot, "⚠️ Không tìm thấy hóa đơn", f"Đơn `{order_code}`: đã nhận `{vndformat(amount)}`, nội dung `{data.get('description')}`, mã giao dịch `{reference}`. Giao dịch chưa được ghi nhận, vui lòng kiểm tra trên PayOS.")

    payer_id = invoice["payer_id"]
    if amount != invoice["amount"]:
        return report(bot, "⚠️ Số tiền không khớp hóa đơn", f"Đơn `{order_code}` của <@{payer_id}>: hóa đơn `{vndformat(invoice['amount'])}`, đã nhận `{vndformat(amount)}`. Giao dịch chưa được ghi nhận, vui lòng kiểm tra trên PayOS.")

    if invoice["status"] != "paid":
        # The payment goes first: if the bot stops in between, the next webhook finds the invoice unpaid and completes it.
        await bot.db.save(payer_id, amount, order_code)
        before = await bot.db.mark_paid(order_code, reference)
        if before:
            if before["status"] in LATE:
                report(bot, "⚠️ Thanh toán muộn", f"Đơn `{order_code}` của <@{payer_id}> {LATE[before['status']]} nhưng vẫn được thanh toán. Đã ghi nhận `{vndformat(amount)}`, vui lòng kiểm tra lại đơn này.")
            bot.dispatch("payment_recorded", before)
            return
        invoice = await bot.db.get_invoice(order_code)

    if invoice.get("reference") != reference:
        report(bot, "⚠️ Đơn được thanh toán nhiều lần", f"Đơn `{order_code}` của <@{payer_id}> đã thanh toán trước đó, nay nhận thêm `{vndformat(amount)}` (mã giao dịch `{reference}`). Khoản này chưa được ghi nhận, vui lòng kiểm tra trên PayOS.")

async def find_legacy_invoice(db, order_code: int, amount: int, description: str) -> dict | None:
    """Store an invoice made before invoices were kept in MongoDB, using the paste its description names.

    Those invoices expired after three hours, so this can be removed one release after the change.
    """
    key = quote((description.split() or [""])[-1], safe="")
    response = await asyncio.to_thread(requests.get, f"https://api.pastes.dev/{key}", headers={"User-Agent": "Stella/1.0"}, timeout=10)
    if response.status_code in (400, 404, 410): return None
    response.raise_for_status()
    try: inuser_id, payer_id, channel_id = (int(part) for part in response.text.split()[:3])
    except ValueError: return None
    try: await db.add_invoice(order_code, inuser_id, payer_id, channel_id, amount)
    except DuplicateKeyError: pass  # stored by another delivery of the same webhook
    return await db.get_invoice(order_code)
