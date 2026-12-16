"""Order delivery, Qwiktop status polling, refunds and simple rate limiting."""
import logging
import time
from datetime import datetime, timedelta

from db import Bundle, Order, Session
from providers import deliver_data, get_supplier_order, refund_payment, delivery_state

MAX_RETRIES = 3
_hits: dict[str, list[float]] = {}


def too_many(key: str, limit: int = 10, window: int = 60) -> bool:
    now = time.time()
    recent = [stamp for stamp in _hits.get(key, []) if now - stamp < window]
    if len(recent) >= limit:
        _hits[key] = recent
        return True
    recent.append(now)
    _hits[key] = recent
    return False


def process_delivery(order_id: int, statuses=("paid", "delivery_failed", "processing", "delivery_review")) -> str:
    """Submit once, save Qwiktop's reference, and poll only by that reference."""
    with Session() as db:
        current = db.query(Order.status).filter(Order.id == order_id).scalar()
        if current not in statuses:
            return "skipped"
        claim_status = "submitting" if current in {"paid", "delivery_failed"} else "checking_supplier"
        claimed = db.query(Order).filter(Order.id == order_id, Order.status == current).update(
            {Order.status: claim_status, Order.updated_at: datetime.utcnow()}, synchronize_session=False)
        db.commit()
        if not claimed:
            return "skipped"
        order = db.get(Order, order_id)
        bundle = db.get(Bundle, order.bundle_id)
        # Keep the legacy column names to avoid a destructive database migration.
        supplier_reference = order.datamines_reference
        db.commit()

        # Existing/uncertain orders are never resubmitted. Qwiktop status checks require
        # the reference returned by the original purchase request.
        poll_only = current in {"processing", "delivery_review", "submitting", "checking_supplier"} or bool(supplier_reference)
        try:
            if poll_only:
                if not supplier_reference:
                    result, new_reference, error = "unknown", None, (
                        "The original Qwiktop request has no saved transaction reference. "
                        "Do not retry automatically; reconcile this order with Qwiktop support."
                    )
                else:
                    reply = get_supplier_order(supplier_reference)
                    result, new_reference, error = delivery_state(reply)
            else:
                result, new_reference, error = deliver_data(
                    order.phone, bundle.product_id if bundle else None,
                    bundle.network if bundle else "",
                )
        except Exception as exc:
            result, new_reference, error = "unknown", None, str(exc)

        if new_reference:
            order.datamines_reference = str(new_reference)[:100]
        order.last_error = error[:500] if error else None
        if result == "delivered":
            order.status = "delivered"
        elif result == "processing":
            order.status = "processing"
        elif result == "test_mode":
            order.status = "test_mode"
        elif result == "rejected":
            order.status = "delivery_failed"
            order.retries = MAX_RETRIES
        else:
            # Unknown submission outcomes are held for manual reconciliation, never resent.
            order.retries += 1
            order.status = "delivery_review"
        order.updated_at = datetime.utcnow()
        db.commit()
        status = order.status
        should_refund = status == "delivery_failed"
    if should_refund:
        return auto_refund(order_id)
    return status


def auto_refund(order_id: int) -> str:
    with Session() as db:
        claimed = db.query(Order).filter(Order.id == order_id, Order.status == "delivery_failed").update(
            {Order.status: "refunding", Order.updated_at: datetime.utcnow()}, synchronize_session=False)
        db.commit()
        if not claimed:
            return "skipped"
        order = db.get(Order, order_id)
        try:
            refund_ref = refund_payment(order.transaction_id)
            order.refund_reference = refund_ref
            order.status = "refund_pending"
            order.last_error = None
        except Exception as exc:
            logging.exception("Refund request needs manual review for order %s", order.transaction_id)
            order.status = "refund_review"
            earlier = (order.last_error or "").split(" || ")[-1]
            order.last_error = f"REFUND FAILED: {str(exc)[:200]} || DELIVERY: {earlier}"[:500]
        order.updated_at = datetime.utcnow()
        db.commit()
        return order.status


def reconcile_payments() -> None:
    """Re-verify recent unpaid orders with Paystack. Catches MoMo payments that were
    debited even though the customer was told the payment failed."""
    from providers import verify_payment
    cutoff = datetime.utcnow() - timedelta(hours=48)
    with Session() as db:
        rows = [(o.id, o.transaction_id, o.amount) for o in db.query(Order).filter(
            Order.status.in_(["payment_pending", "payment_failed"]), Order.created_at > cutoff)]
    for order_id, reference, amount in rows:
        try:
            if not verify_payment(reference, amount):
                continue
        except Exception:
            continue
        with Session() as db:
            order = db.query(Order).filter(Order.id == order_id).with_for_update().first()
            if order and order.status in ("payment_pending", "payment_failed"):
                order.status = "paid"
                order.last_error = None
                db.commit()
                moved = True
            else:
                moved = False
        if moved:
            process_delivery(order_id)


def retry_loop() -> None:
    while True:
        time.sleep(180)
        now = datetime.utcnow()
        with Session() as db:
            due = [o.id for o in db.query(Order).filter(Order.status == "paid")]
            poll = [o.id for o in db.query(Order).filter(
                Order.status.in_(["processing", "delivery_review", "submitting", "checking_supplier"]),
                Order.updated_at < now - timedelta(minutes=3))]
            refunds = [o.id for o in db.query(Order).filter(Order.status == "delivery_failed")]
        try:
            reconcile_payments()
        except Exception:
            logging.exception("Payment reconciliation failed")
        for order_id in due:
            process_delivery(order_id, statuses=("paid",))
        for order_id in poll:
            with Session() as db:
                current = db.query(Order.status).filter(Order.id == order_id).scalar()
            if current:
                process_delivery(order_id, statuses=(current,))
        for order_id in refunds:
            auto_refund(order_id)
