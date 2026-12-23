import hmac
import json
from payos.utils import createSignatureFromObj

def verify_webhook(raw_body: bytes, checksum_key: str | None) -> dict:
    """Return the webhook body if PayOS signed its data, otherwise raise ValueError.

    PayOS.verifyPaymentWebhookData is not used here: it accepts an empty checksum key, with which
    anyone can sign, and it fails on correctly signed data as soon as PayOS adds a field.
    """
    if not checksum_key or not checksum_key.strip():
        raise ValueError("PAYOS_CHECKSUM_KEY is not configured")
    try:
        body = json.loads(raw_body)
        data, signature = body["data"], body["signature"]
        expected = createSignatureFromObj(data, checksum_key)
        valid = bool(data) and hmac.compare_digest(expected.encode(), signature.encode())
    except Exception as e:
        # The body comes from an unknown sender: whatever cannot be checked is not from PayOS.
        raise ValueError(f"malformed webhook ({type(e).__name__})") from e
    if not valid:
        raise ValueError("invalid signature")
    return body
