"""
payment_utils.py — thin wrapper around the real Razorpay Orders API.

Every paid action in the app (customer checkout, vendor Pro subscription,
featured-listing boosts) goes through the same two-step flow:

  1. create_order(amount_paise, receipt)  -> ask Razorpay to open an order,
     return its id + the *public* key_id to the browser.
  2. verify_payment_signature(...)        -> after Razorpay's checkout modal
     hands back a payment_id/order_id/signature, recompute the HMAC-SHA256
     signature server-side with the *secret* key and compare. Only a match
     proves the payment actually happened; nothing is trusted from the client.

The secret key never leaves the server — it's read from the environment via
current_app.config, never sent to a template or exposed in a script tag.
"""
import hmac
import hashlib

import razorpay
from flask import current_app


def _client():
    key_id = current_app.config.get("RAZORPAY_KEY_ID")
    key_secret = current_app.config.get("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret:
        raise RuntimeError("Razorpay keys are not configured (set RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET in .env).")
    return razorpay.Client(auth=(key_id, key_secret))


def create_order(amount_paise: int, receipt: str, notes: dict | None = None) -> dict:
    """Creates a real Razorpay order and returns what the frontend needs to
    open the checkout modal (order_id + the public key_id)."""
    client = _client()
    order = client.order.create({
        "amount": amount_paise,
        "currency": "INR",
        "receipt": receipt,
        "notes": notes or {},
        "payment_capture": 1,
    })
    return {
        "order_id": order["id"],
        "amount": order["amount"],
        "currency": order["currency"],
        "key_id": current_app.config.get("RAZORPAY_KEY_ID"),
    }


def verify_payment_signature(razorpay_order_id: str, razorpay_payment_id: str, razorpay_signature: str) -> bool:
    """Recomputes the HMAC signature Razorpay says it will send back and
    compares it to what the client submitted. Returns False on any mismatch,
    missing field, or SDK-level verification error — never raises to the caller."""
    if not (razorpay_order_id and razorpay_payment_id and razorpay_signature):
        return False
    try:
        client = _client()
        client.utility.verify_payment_signature({
            "razorpay_order_id": razorpay_order_id,
            "razorpay_payment_id": razorpay_payment_id,
            "razorpay_signature": razorpay_signature,
        })
        return True
    except razorpay.errors.SignatureVerificationError:
        return False
    except Exception:
        current_app.logger.exception("Unexpected error verifying Razorpay signature")
        return False
