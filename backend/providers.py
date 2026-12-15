"""Paystack and Data Mines HTTP clients. Secrets are read only from environment."""
import os
from decimal import Decimal
from typing import Any

import httpx

PAYSTACK_SECRET = os.getenv("PAYSTACK_SECRET", "").strip()
SITE_URL = os.getenv("SITE_URL", "https://prudentdata.onrender.com").rstrip("/")
RESELLER_URL = os.getenv("RESELLER_URL", "https://www.dataminesgh.com/api/reseller/v1").rstrip("/")
RESELLER_KEY = os.getenv("RESELLER_KEY", "").strip()
DELIVERY_LIVE = os.getenv("DELIVERY_LIVE", "false").lower() == "true"


class ProviderError(RuntimeError):
    pass


def _paystack(method: str, path: str, payload: dict | None = None) -> dict:
    if not PAYSTACK_SECRET:
        raise ProviderError("PAYSTACK_SECRET is not configured")
    try:
        response = httpx.request(
            method, "https://api.paystack.co" + path, json=payload, timeout=25,
            headers={"Authorization": f"Bearer {PAYSTACK_SECRET}"},
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError("Paystack request failed") from exc
    if not isinstance(body, dict) or body.get("status") is not True:
        raise ProviderError(str(body.get("message", "Paystack rejected the request")) if isinstance(body, dict) else "Invalid Paystack response")
    return body


def start_payment(reference: str, email: str, amount: Decimal) -> str:
    body = _paystack("POST", "/transaction/initialize", {
        "reference": reference,
        "email": email,
        "amount": int(amount * 100),
        "currency": "GHS",
        "channels": ["mobile_money"],
        "callback_url": f"{SITE_URL}/track.html",
        "metadata": {"custom_fields": [{"display_name": "PrudentData order", "variable_name": "order_reference", "value": reference}]},
    })
    return body["data"]["authorization_url"]


def verify_payment(reference: str, expected_amount: Decimal) -> bool:
    body = _paystack("GET", f"/transaction/verify/{reference}")
    data = body.get("data") or {}
    return (
        data.get("status") == "success"
        and data.get("currency") == "GHS"
        and data.get("reference") == reference
        and int(data.get("amount", -1)) == int(expected_amount * 100)
    )


def refund_payment(reference: str) -> str | None:
    body = _paystack("POST", "/refund", {"transaction": reference})
    data = body.get("data") or {}
    return str(data.get("id") or data.get("reference") or "") or None


def _datamines_request(method: str, path: str, *, params: dict | None = None, payload: dict | None = None) -> dict:
    if not RESELLER_KEY:
        raise ProviderError("RESELLER_KEY is not configured")
    try:
        response = httpx.request(
            method, f"{RESELLER_URL}/{path}", params=params, json=payload, timeout=30,
            headers={"Authorization": f"Bearer {RESELLER_KEY}", "Accept": "application/json"},
        )
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError("Data Mines request failed or returned invalid JSON") from exc
    if not isinstance(body, dict):
        raise ProviderError("Unexpected Data Mines response")
    if response.is_error and body.get("ok") is not False:
        raise ProviderError(f"Data Mines returned HTTP {response.status_code}")
    return body


def list_products() -> dict:
    return _datamines_request("GET", "products.php")


def get_supplier_balance() -> dict:
    return _datamines_request("GET", "balance.php")


def get_supplier_order(client_ref: str | None = None, reference: str | None = None) -> dict:
    params = {"client_ref": client_ref} if client_ref else {"reference": reference}
    return _datamines_request("GET", "order.php", params=params)


def submit_data(phone: str, product_id: int, client_ref: str) -> dict:
    return _datamines_request("POST", "orders.php", payload={
        "product_id": product_id, "phone": phone, "client_ref": client_ref,
    })


def delivery_state(reply: dict) -> tuple[str, str | None, str | None]:
    """Return (delivered|processing|rejected|unknown, supplier reference, message)."""
    if reply.get("ok") is False:
        error = reply.get("error") or {}
        code = str(error.get("code", "supplier_error"))
        # Explicit product/phone/account/balance errors are definite rejection.
        definite = {"invalid_phone", "invalid_product", "invalid_network", "invalid_amount",
                    "insufficient_balance", "suspended", "account_on_hold", "number_on_hold",
                    "sales_paused", "network_paused", "forbidden", "unauthorized",
                    "invalid_client_ref", "method_not_allowed"}
        return ("rejected" if code in definite else "unknown", None, str(error.get("message", code)))
    order = reply.get("order") or {}
    status = str(order.get("status", "")).lower()
    supplier_ref = order.get("reference")
    if status in {"success", "delivered"}:
        return "delivered", supplier_ref, None
    if status in {"pending", "processing"}:
        return "processing", supplier_ref, None
    if status in {"failed", "refunded", "cancelled", "error"}:
        return "rejected", supplier_ref, f"Data Mines order status: {status}"
    return "unknown", supplier_ref, "Data Mines returned an unrecognised order status"


def deliver_data(phone: str, product_id: int | None, client_ref: str) -> tuple[str, str | None, str | None]:
    if not DELIVERY_LIVE:
        return "test_mode", None, "Live delivery is disabled; no data was sent."
    if not product_id:
        return "rejected", None, "This bundle has no Data Mines product ID configured."
    reply = submit_data(phone, product_id, client_ref)
    return delivery_state(reply)
