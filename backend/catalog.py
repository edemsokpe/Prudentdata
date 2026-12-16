"""Read Qwiktop's data-plan catalogue and re-sync the bundles table with it.

Qwiktop's exact JSON layout was never captured, so the parser accepts several
common shapes (a list, {"data": [...]}, {"data": {"mtn": [...]}} ...)."""
import re
from decimal import Decimal, InvalidOperation

NETWORKS = ("MTN", "Telecel", "AirtelTigo")
ID_KEYS = ("id", "plan_id", "planId")
NAME_KEYS = ("name", "title", "plan_name", "description", "plan")
SIZE_KEYS = ("size_gb", "data_size", "size", "volume", "capacity", "data", "bundle")
PRICE_KEYS = ("price", "cost", "wholesale_price", "selling_price", "amount", "reseller_price")
NET_KEYS = ("network", "network_code", "provider", "operator", "network_name")


def normalise_network(value) -> str | None:
    text = str(value or "").lower().replace(" ", "").replace("-", "").replace("_", "")
    if "mtn" in text:
        return "MTN"
    if "telecel" in text or "vodafone" in text:
        return "Telecel"
    if "airtel" in text or "tigo" in text or text in {"at", "ast", "airteltigo"}:
        return "AirtelTigo"
    return None


def _num(value) -> Decimal | None:
    try:
        if isinstance(value, bool):
            return None
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def parse_size_gb(*candidates) -> Decimal | None:
    """Return the size in GB from values like 5, '5GB', '500 MB', 'MTN 1.5GB'."""
    for value in candidates:
        if value is None:
            continue
        match = re.search(r"(\d+(?:\.\d+)?)\s*(tb|gb|g|mb|m)\b", str(value), re.I)
        if match:
            amount, unit = Decimal(match.group(1)), match.group(2).lower()
            if unit == "tb":
                amount *= 1000
            elif unit in {"mb", "m"}:
                amount /= 1000
            return amount.quantize(Decimal("0.01"))
        if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) and value > 0:
            return Decimal(str(value)).quantize(Decimal("0.01"))
    return None


def _first(plan: dict, keys):
    for key in keys:
        if plan.get(key) not in (None, ""):
            return plan[key]
    return None


def _find_plan_lists(node, hint=None):
    """Yield (network_hint, [plan dicts]) for every list of plan-like dicts."""
    if isinstance(node, list):
        plans = [p for p in node if isinstance(p, dict) and _first(p, ID_KEYS) is not None]
        if plans:
            yield hint, plans
        else:
            for item in node:
                yield from _find_plan_lists(item, hint)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key.startswith("_"):
                continue
            yield from _find_plan_lists(value, normalise_network(key) or hint)


def parse_catalog(body: dict) -> list[dict]:
    plans, seen = [], set()
    for hint, items in _find_plan_lists(body):
        for item in items:
            plan_id = _num(_first(item, ID_KEYS))
            network = normalise_network(_first(item, NET_KEYS)) or hint
            name = str(_first(item, NAME_KEYS) or "")
            size = parse_size_gb(*(item.get(k) for k in SIZE_KEYS), name)
            price = _num(_first(item, PRICE_KEYS))
            if plan_id is None or int(plan_id) in seen or not network or not size:
                continue
            seen.add(int(plan_id))
            plans.append({"plan_id": int(plan_id), "network": network, "size_gb": size,
                          "wholesale": price, "name": name or f"{network} {size}GB"})
    return sorted(plans, key=lambda p: (p["network"], p["size_gb"], p["plan_id"]))


def sync_bundles(db, plans: list[dict], apply: bool, Bundle) -> dict:
    """Point bundles at Qwiktop's real plan IDs without deleting any bundle.

    Orders keep pointing at their bundle, so history stays intact. Existing retail
    prices are kept. Plans not seen before are added switched OFF for review.
    Bundles Qwiktop no longer lists are switched off and lose their (wrong) ID."""
    existing = db.query(Bundle).order_by(Bundle.id).all()
    free = {b.id: b for b in existing}
    report = {"matched": [], "new": [], "switched_off": [], "warnings": []}
    assignments = []  # (bundle or None, plan)
    for plan in plans:
        match = next((b for b in free.values()
                      if b.network == plan["network"] and Decimal(b.size_gb) == plan["size_gb"]), None)
        if match:
            free.pop(match.id)
        assignments.append((match, plan))
    if apply:
        # Clear every guessed ID first so the unique index cannot clash mid-update.
        for bundle in existing:
            bundle.product_id = None
        db.flush()
    for bundle, plan in assignments:
        wholesale = plan["wholesale"]
        label = f"{plan['network']} {plan['size_gb']}GB (plan ID {plan['plan_id']})"
        if bundle:
            if wholesale is not None and Decimal(bundle.price) <= wholesale:
                report["warnings"].append(f"{label}: retail GH₵{bundle.price} is not above cost GH₵{wholesale}")
            report["matched"].append(f"{label}: retail GH₵{bundle.price}, cost "
                                     f"{'GH₵' + str(wholesale) if wholesale is not None else '?'}")
            if apply:
                bundle.product_id = plan["plan_id"]
                if wholesale is not None:
                    bundle.wholesale_price = wholesale
        else:
            retail = (wholesale * Decimal("1.10")).quantize(Decimal("0.01")) if wholesale else Decimal("1.00")
            report["new"].append(f"{label}: cost "
                                 f"{'GH₵' + str(wholesale) if wholesale is not None else '?'}, placeholder retail GH₵{retail}")
            if apply:
                db.add(Bundle(name=plan["name"][:80], network=plan["network"], size_gb=plan["size_gb"],
                              price=retail, wholesale_price=wholesale, product_id=plan["plan_id"], active=0))
    for bundle in free.values():
        report["switched_off"].append(f"{bundle.network} {bundle.name} (old ID {bundle.product_id})")
        if apply:
            bundle.active = 0
    if apply:
        db.commit()
    return report
