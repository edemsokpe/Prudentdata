"""PrudentData FastAPI application."""
import hashlib
import hmac
import os
import secrets
import threading
from decimal import Decimal
from datetime import datetime

from dotenv import load_dotenv
load_dotenv()  # Load backend/.env for local development; Render uses dashboard variables.

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field, field_validator
from starlette.concurrency import run_in_threadpool

import admin
from db import Base, Bundle, Order, Session, engine, migrate_schema
from providers import PAYSTACK_SECRET, verify_payment
from service import process_delivery, retry_loop, too_many

app = FastAPI(title="PrudentData API", version="1.0.0")
allowed_origin = os.getenv("ALLOWED_ORIGIN", "https://prudentdata.onrender.com")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in allowed_origin.split(",") if origin.strip()],
    allow_methods=["GET", "POST", "PUT", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Qwiktop-Signature"],
)
app.include_router(admin.router)


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(engine)
    migrate_schema()
    # Do not seed fictitious/example bundles. Admin must import real supplier products.
    threading.Thread(target=retry_loop, daemon=True, name="prudentdata-retry").start()


class OrderIn(BaseModel):
    phone: str = Field(min_length=10, max_length=10)
    email: EmailStr
    bundle_id: int

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        if not (value.isdigit() and len(value) == 10 and value.startswith("0")):
            raise ValueError("Enter a 10-digit Ghana number starting with 0")
        return value


@app.get("/health")
def health():
    return {"ok": True, "service": "prudentdata-api"}


@app.get("/api/bundles")
def list_bundles():
    with Session() as db:
        bundles = db.query(Bundle).filter(Bundle.active == 1).order_by(Bundle.network, Bundle.size_gb).all()
        return [{"id": b.id, "name": b.name, "network": b.network,
                 "size_gb": float(b.size_gb), "price": float(b.price)} for b in bundles]


@app.post("/api/orders")
def create_order(data: OrderIn, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    if too_many("order:" + client_ip, limit=8):
        raise HTTPException(429, "Too many orders. Please wait and try again.")
    with Session() as db:
        bundle = db.get(Bundle, data.bundle_id)
        if not bundle or bundle.active != 1 or not bundle.product_id:
            raise HTTPException(404, "This bundle is currently unavailable")
        order = Order(
            transaction_id="PD" + secrets.token_hex(8).upper(),
            order_code=secrets.token_hex(4).upper(), phone=data.phone,
            email=str(data.email), bundle_id=bundle.id, amount=bundle.price,
            status="payment_pending",
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        try:
            from providers import start_payment
            payment_url = start_payment(order.transaction_id, order.email, Decimal(order.amount))
        except Exception as exc:
            order.status = "payment_failed"
            order.last_error = str(exc)[:500]
            db.commit()
            raise HTTPException(502, "Payment could not be started. Please try again.") from exc
        return {"transaction_id": order.transaction_id, "order_code": order.order_code,
                "status": order.status, "payment_url": payment_url}


def _confirm_paystack_order(reference: str) -> dict | None:
    """Verify a Paystack transaction and safely advance its matching pending order."""
    with Session() as db:
        order = db.query(Order).filter_by(transaction_id=reference).first()
        if not order:
            return None
        # payment_failed can be wrong: MoMo sometimes reports a failure/timeout and
        # the debit still goes through. Always re-check these with Paystack.
        if order.status not in ("payment_pending", "payment_failed"):
            return {"transaction_id": order.transaction_id, "order_code": order.order_code,
                    "status": order.status}
        expected_amount = Decimal(order.amount)

    # Never trust the browser return query or webhook payload as proof of payment.
    if not verify_payment(reference, expected_amount):
        raise ValueError("Payment verification did not match this order")

    order_id = None
    with Session() as db:
        order = db.query(Order).filter_by(transaction_id=reference).with_for_update().first()
        if not order:
            return None
        if order.status in ("payment_pending", "payment_failed"):
            order.status = "paid"
            order.last_error = None
            db.commit()
            order_id = order.id
        result = {"transaction_id": order.transaction_id, "order_code": order.order_code,
                  "status": order.status}

    # Only the request that changes pending -> paid starts fulfilment.
    if order_id is not None:
        process_delivery(order_id)
        with Session() as db:
            order = db.query(Order).filter_by(id=order_id).first()
            if order:
                result["status"] = order.status
    return result


@app.get("/api/paystack/confirm")
async def confirm_payment_return(reference: str):
    """Customer return fallback: verify with Paystack before updating the order."""
    reference = reference.strip()
    if not reference or len(reference) > 100:
        raise HTTPException(400, "Invalid payment reference")
    try:
        result = await run_in_threadpool(_confirm_paystack_order, reference)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "Could not verify payment with Paystack. Please refresh shortly.") from exc
    if result is None:
        raise HTTPException(404, "Payment order not found")
    return {"ok": True, **result}


@app.post("/api/paystack/webhook")
async def payment_webhook(request: Request):
    body = await request.body()
    signature = request.headers.get("x-paystack-signature", "")
    if not PAYSTACK_SECRET:
        raise HTTPException(503, "Payment service is not configured")
    expected = hmac.new(PAYSTACK_SECRET.encode(), body, hashlib.sha512).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(401, "Invalid Paystack signature")
    try:
        event = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "Invalid webhook JSON") from exc
    kind, data = event.get("event"), event.get("data") or {}
    reference = str(data.get("reference") or "").strip()
    if not reference:
        return {"ok": True}
    if kind == "charge.failed":
        with Session() as db:
            order = db.query(Order).filter_by(transaction_id=reference).with_for_update().first()
            if order and order.status == "payment_pending":
                order.status = "payment_failed"
                db.commit()
        return {"ok": True}
    if kind != "charge.success":
        return {"ok": True}
    try:
        result = await run_in_threadpool(_confirm_paystack_order, reference)
    except ValueError:
        raise HTTPException(400, "Payment verification did not match this order")
    except Exception:
        # Non-2xx tells Paystack to retry temporary verification failures.
        raise HTTPException(503, "Could not verify payment with Paystack")
    # Unknown references are acknowledged; they cannot be mapped to an order safely.
    return {"ok": True, "matched": result is not None}


@app.get("/api/track")
def track_order(request: Request, transaction_id: str, phone: str):
    client_ip = request.client.host if request.client else "unknown"
    if too_many("track:" + client_ip, limit=20):
        raise HTTPException(429, "Too many attempts. Please wait.")
    with Session() as db:
        order = db.query(Order).filter_by(transaction_id=transaction_id.strip().upper(),
                                          phone=phone.strip()).first()
        if not order:
            raise HTTPException(404, "Order not found")
        bundle = db.get(Bundle, order.bundle_id)
        return {"transaction_id": order.transaction_id, "order_code": order.order_code,
                "bundle": bundle.name if bundle else "Data bundle", "network": bundle.network if bundle else "",
                "amount": float(order.amount), "phone": order.phone[:3] + "****" + order.phone[-3:],
                "status": order.status, "created_at": order.created_at.isoformat()}


@app.post("/api/qwiktop/webhook")
async def qwiktop_webhook(request: Request):
    """Verify Qwiktop's signed transaction.updated event and reconcile the order."""
    signing_secret = os.getenv("QWIKTOP_WEBHOOK_SECRET", "").strip()
    if not signing_secret:
        raise HTTPException(503, "Qwiktop webhook secret is not configured")
    body = await request.body()
    supplied = request.headers.get("x-qwiktop-signature", "")
    digest = hmac.new(signing_secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(supplied.removeprefix("sha256="), digest):
        raise HTTPException(401, "Invalid Qwiktop signature")
    try:
        event = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "Invalid webhook JSON") from exc
    if event.get("event") != "transaction.updated":
        return {"ok": True}
    payload = event.get("data") or {}
    reference = str(payload.get("reference") or "").strip()
    status = str(payload.get("status") or "").lower()
    if not reference:
        return {"ok": True}
    with Session() as db:
        order = db.query(Order).filter_by(datamines_reference=reference).first()
        if not order:
            # The webhook may arrive before the purchase response is committed. Do not
            # guess which order it belongs to; Qwiktop status polling will reconcile it.
            return {"ok": True}
        if order.status not in {"refunding", "refund_pending", "refund_review", "refunded"}:
            if status in {"success", "delivered", "completed"}:
                order.status = "delivered"
                order.last_error = None
            elif status in {"failed", "refunded", "cancelled", "error"}:
                order.status = "delivery_failed"
                order.last_error = f"Qwiktop transaction status: {status}"[:500]
            elif status in {"pending", "processing", "queued"}:
                order.status = "processing"
        order.updated_at = datetime.utcnow()
        db.commit()
        order_id, failed = order.id, order.status == "delivery_failed"
    if failed:
        await run_in_threadpool(__import__("service").auto_refund, order_id)
    return {"ok": True}


# Serve the customer website from this same Render Web Service.
# Keep this mount after API routes so /api/* and /health remain available.
frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
