"""Authenticated administration routes for orders, bundles and supplier checks."""
import hashlib
import hmac
import os
import time
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func

from db import Bundle, Order, Session
from catalog import parse_catalog, sync_bundles
from providers import get_supplier_balance, list_products
from service import auto_refund, process_delivery, too_many

ADMIN_USER = os.getenv("ADMIN_USER", "").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
SECRET_KEY = os.getenv("SECRET_KEY", "")
router = APIRouter(prefix="/api/admin")


def _sign(expires: str) -> str:
    return hmac.new(SECRET_KEY.encode(), expires.encode(), hashlib.sha256).hexdigest()


def require_admin(authorization: str = Header("")) -> None:
    try:
        scheme, token = authorization.split(" ", 1)
        expires, signature = token.split(".", 1)
        valid = scheme.lower() == "bearer" and hmac.compare_digest(signature, _sign(expires)) and int(expires) > time.time()
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise HTTPException(401, "Please log in")


class Login(BaseModel):
    username: str
    password: str


class BundleIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    network: str = Field(pattern="^(MTN|Telecel|AirtelTigo)$")
    size_gb: Decimal = Field(gt=0, le=1000)
    price: Decimal = Field(gt=0, le=100000)
    wholesale_price: Decimal | None = Field(default=None, ge=0, le=100000)
    product_id: int = Field(gt=0)
    active: int = Field(default=1, ge=0, le=1)


@router.post("/login")
def login(data: Login, request: Request):
    ip = request.client.host if request.client else "unknown"
    if too_many("admin-login:" + ip, limit=5):
        raise HTTPException(429, "Too many attempts. Wait a minute.")
    if not ADMIN_USER or not ADMIN_PASSWORD or not SECRET_KEY:
        raise HTTPException(503, "Admin credentials are not configured")
    valid = hmac.compare_digest(data.username, ADMIN_USER) and hmac.compare_digest(data.password, ADMIN_PASSWORD)
    if not valid:
        raise HTTPException(401, "Wrong username or password")
    expires = str(int(time.time()) + 8 * 3600)
    return {"token": f"{expires}.{_sign(expires)}"}


@router.get("/stats", dependencies=[Depends(require_admin)])
def stats():
    with Session() as db:
        delivered = db.query(func.count(Order.id)).filter(Order.status == "delivered").scalar() or 0
        revenue = db.query(func.coalesce(func.sum(Order.amount), 0)).filter(Order.status == "delivered").scalar()
        failed = db.query(func.count(Order.id)).filter(Order.status.in_(["delivery_failed", "payment_failed", "delivery_review", "refund_review"])).scalar() or 0
        return {"orders": db.query(Order).count(), "delivered": delivered,
                "failed": failed, "revenue": float(revenue)}


@router.get("/orders", dependencies=[Depends(require_admin)])
def orders(q: str = ""):
    with Session() as db:
        query = db.query(Order).order_by(Order.id.desc())
        if q:
            query = query.filter((Order.transaction_id == q.upper()) | (Order.phone == q))
        return [{"id": o.id, "transaction_id": o.transaction_id, "phone": o.phone,
                 "amount": float(o.amount), "status": o.status, "retries": o.retries,
                 "last_error": o.last_error, "supplier_reference": o.datamines_reference,
                 "created_at": o.created_at.isoformat()} for o in query.limit(200)]


@router.post("/orders/{order_id}/retry", dependencies=[Depends(require_admin)])
def retry(order_id: int):
    with Session() as db:
        current = db.query(Order.status).filter(Order.id == order_id).scalar()
    if not current:
        raise HTTPException(404, "Order not found")
    return {"status": process_delivery(order_id, statuses=(current,))}


@router.post("/orders/{order_id}/refund", dependencies=[Depends(require_admin)])
def refund(order_id: int):
    status = auto_refund(order_id)
    if status not in {"refund_pending", "refunded"}:
        raise HTTPException(502, "Refund request could not be submitted. Check the order.")
    return {"status": status}


@router.get("/bundles", dependencies=[Depends(require_admin)])
def list_bundles():
    with Session() as db:
        return [{"id": b.id, "name": b.name, "network": b.network,
                 "size_gb": float(b.size_gb), "price": float(b.price),
                 "wholesale_price": float(b.wholesale_price) if b.wholesale_price is not None else None,
                 "product_id": b.product_id, "active": b.active}
                for b in db.query(Bundle).order_by(Bundle.network, Bundle.size_gb)]


@router.post("/bundles", dependencies=[Depends(require_admin)])
def add_bundle(data: BundleIn):
    with Session() as db:
        if db.query(Bundle).filter_by(product_id=data.product_id).first():
            raise HTTPException(409, "That Qwiktop plan ID is already assigned")
        db.add(Bundle(**data.model_dump()))
        db.commit()
    return {"ok": True}


@router.put("/bundles/{bundle_id}", dependencies=[Depends(require_admin)])
def update_bundle(bundle_id: int, data: BundleIn):
    with Session() as db:
        bundle = db.get(Bundle, bundle_id)
        if not bundle:
            raise HTTPException(404, "Bundle not found")
        duplicate = db.query(Bundle).filter(Bundle.product_id == data.product_id, Bundle.id != bundle_id).first()
        if duplicate:
            raise HTTPException(409, "That Qwiktop plan ID is already assigned")
        for key, value in data.model_dump().items():
            setattr(bundle, key, value)
        db.commit()
    return {"ok": True}


@router.get("/qwiktop/products", dependencies=[Depends(require_admin)])
def qwiktop_products(network: str | None = None):
    try:
        return list_products(network)
    except Exception as exc:
        raise HTTPException(502, "Could not load Qwiktop data plans. Check the API key and base URL.") from exc


@router.get("/qwiktop/balance", dependencies=[Depends(require_admin)])
def qwiktop_balance():
    try:
        return get_supplier_balance()
    except Exception as exc:
        raise HTTPException(502, "Could not load Qwiktop wallet balance.") from exc


@router.post("/qwiktop/reload-bundles", dependencies=[Depends(require_admin)])
def reload_bundles(apply: bool = False):
    """Preview (apply=false) or perform (apply=true) a re-sync of bundle plan IDs with Qwiktop."""
    try:
        body = list_products(None)
    except Exception as exc:
        raise HTTPException(502, "Could not load Qwiktop data plans. Check the API key and base URL.") from exc
    if body.get("_provider_error"):
        raise HTTPException(502, "Qwiktop refused the request: " + str(body.get("message") or body.get("code") or body.get("_http_status")))
    plans = parse_catalog(body)
    if not plans:
        top = list(body.keys())[:10]
        raise HTTPException(422, "Could not read any plans from Qwiktop's reply (top-level keys: "
                                 f"{top}). Send this to the developer. Nothing was changed.")
    with Session() as db:
        report = sync_bundles(db, plans, apply, Bundle)
    return {"applied": apply, "plans_found": len(plans), **report}
