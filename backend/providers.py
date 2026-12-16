"""Paystack and Qwiktop HTTP clients. Secrets are read only from environment."""
import os
from decimal import Decimal
from typing import Any

import httpx

PAYSTACK_SECRET = os.getenv("PAYSTACK_SECRET", "").strip()
SITE_URL = os.getenv("SITE_URL", "https://prudentdata.onrender.com").rstrip("/")
QWIKTOP_BASE_URL = os.getenv("QWIKTOP_BASE_URL", "https://qwiktop.com/api/v1").rstrip("/")
QWIKTOP_API_KEY = os.getenv("QWIKTOP_API_KEY", "").strip()
DELIVERY_LIVE = os.getenv("DELIVERY_LIVE", "false").lower() == "true"


class ProviderError(RuntimeError):
    """An upstream provider returned an unusable response."""


def _paystack(method: str, path: str, payload: dict | None = None) -> dict:
    if not PAYSTACK_SECRET:
        raise ProviderError("PAYSTACK_SECRET is not configured")
    try:
        response = httpx.request(
            method, "https://api.paystack.co" + path, json=payload, timeout=25,
            headers={"Authorization": f"Bearer {PAYSTACK_SECRET}"},
        )
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.is_error:
            msg = body.get("message") if isinstance(body, dict) else None
            raise ProviderError(f"Paystack HTTP {response.status_code}: {msg or 'no message'}")
    except httpx.HTTPError as exc:
        raise ProviderError(f"Paystack network error: {type(exc).__name__}") from exc
    if not isinstance(body, dict) or body.get("status") is not True:
        message = body.get("message", "Paystack rejected the request") if isinstance(body, dict) else "Invalid Paystack response"
        raise ProviderError(str(message))
    return body


def start_payment(reference: str, email: str, amount: Decimal) -> str:
    body = _paystack("POST", "/transaction/initialize", {
        "reference": reference, "email": email, "amount": int(amount * 100),
        "currency": "GHS", "channels": ["mobile_money"],
        "callback_url": f"{SITE_URL}/track.html",
        "metadata": {"custom_fields": [{"display_name": "PrudentData order", "variable_name": "order_reference", "value": reference}]},
    })
    return body["data"]["authorization_url"]


def verify_payment(reference: str, expected_amount: Decimal) -> bool:
    body = _paystack("GET", f"/transaction/verify/{reference}")
    data = body.get("data") or {}
    return (data.get("status") == "success" and data.get("currency") == "GHS"
            and data.get("reference") == reference
            and int(data.get("amount", -1)) == int(expected_amount * 100))


def refund_payment(reference: str) -> str | None:
    body = _paystack("POST", "/refund", {"transaction": reference})
    data = body.get("data") or {}
    return str(data.get("id") or data.get("reference") or "") or None


def _qwiktop_request(method: str, path: str, *, params: dict | None = None,
                     payload: dict | None = None) -> dict:
    if not QWIKTOP_API_KEY:
        raise ProviderError("QWIKTOP_API_KEY is not configured")
    try:
        response = httpx.request(
            method, f"{QWIKTOP_BASE_URL}/{path.lstrip('/')}", params=params,
            json=payload, timeout=30,
            headers={"X-API-Key": QWIKTOP_API_KEY, "Accept": "application/json",
                     "Content-Type": "application/json"},
        )
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        # A timeout after POST /buy-data is ambiguous: the supplier may have accepted
        # the order. Callers must not blindly submit it a second time.
        raise ProviderError("Qwiktop request failed or returned invalid JSON") from exc
    if not isinstance(body, dict):
        raise ProviderError("Qwiktop returned an unexpected response")
    if response.is_error or body.get("status") == "error":
        body["_http_status"] = response.status_code
        body["_provider_error"] = True
    return body


def list_products(network: str | None = None) -> dict:
    """Return Qwiktop's live data-plan catalogue; optional network filter."""
    params = {"network": network.lower()} if network else None
    return _qwiktop_request("GET", "/data-plans", params=params)


def get_supplier_balance() -> dict:
    return _qwiktop_request("GET", "/balance")


def get_supplier_order(reference: str) -> dict:
    if not reference:
        raise ProviderError("No Qwiktop transaction reference is saved for this order")
    return _qwiktop_request("GET", f"/transactions/{reference}")


def submit_data(phone: str, plan_id: int, network: str) -> dict:
    if not plan_id:
        raise ProviderError("This bundle has no Qwiktop plan ID configured")
    network_code = {"mtn": "mtn", "telecel": "telecel", "airteltigo": "airteltigo"}.get(network.strip().lower())
    if not network_code:
        raise ProviderError(f"Unsupported Qwiktop network: {network}")
    return _qwiktop_request("POST", "/buy-data", payload={
        "network": network_code, "plan_id": int(plan_id), "phone": phone,
    })


def _data(reply: dict) -> dict:
    value = reply.get("data")
    return value if isinstance(value, dict) else {}


def delivery_state(reply: dict) -> tuple[str, str | None, str | None]:
    """Return (delivered|processing|rejected|unknown, supplier reference, message)."""
    data = _data(reply)
    reference = data.get("reference") or reply.get("reference")
    if reply.get("_provider_error") or reply.get("status") == "error":
        code = str(reply.get("code") or data.get("code") or "supplier_error").upper()
        message = (f"Qwiktop HTTP {reply.get('_http_status')} {code}: "
                   + str(reply.get("message") or "Qwiktop rejected the request"))
        # These responses explicitly mean the requested order was not accepted.
        definite = {"INSUFFICIENT_BALANCE", "VALIDATION_ERROR", "INVALID_PHONE", "INVALID_PLAN",
                    "UNAUTHORIZED", "FORBIDDEN", "SERVICE_UNAVAILABLE"}
        http_status = int(reply.get("_http_status") or 0)
        if http_status in {400, 401, 402, 403, 422}:
            return "rejected", reference, message
        return ("rejected" if code in definite else "unknown"), reference, message

    status = str(data.get("status") or reply.get("status") or "").lower()
    if status in {"success", "delivered", "completed"}:
        return "delivered", reference, None
    if status in {"pending", "processing", "queued"}:
        return "processing", reference, str(data.get("message") or "") or None
    if status in {"failed", "refunded", "cancelled", "error"}:
        return "rejected", reference, str(data.get("message") or f"Qwiktop order status: {status}")
    return "unknown", reference, "Qwiktop returned an unrecognised order status"


def deliver_data(phone: str, plan_id: int | None, network: str) -> tuple[str, str | None, str | None]:
    if not DELIVERY_LIVE:
        return "test_mode", None, "Live delivery is disabled; no data was sent."
    reply = submit_data(phone, plan_id, network)
    return delivery_state(reply)
