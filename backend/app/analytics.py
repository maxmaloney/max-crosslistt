"""Dashboard and sales analytics, computed from inventory. Confirmed and estimated profit stay separate."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from . import db, prefs, store


def _rows() -> list[dict[str, Any]]:
    return [store.raw(r["id"]) for r in db.q("SELECT id FROM items")]


def dashboard(date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
    """date_from/date_to are ISO timestamps bounding the sale date (inclusive start, exclusive end)."""
    settings, rows = prefs.get(), _rows()
    sold = [r for r in rows if r["sold_at"] and r["sold_price"] is not None
            and (not date_from or r["sold_at"] >= date_from) and (not date_to or r["sold_at"] < date_to)]
    unsold = [r for r in rows if not r["sold_at"]]

    revenue = fees = shipping = cogs = 0.0
    profit_confirmed = profit_estimated = 0.0
    monthly: dict[str, dict[str, float]] = defaultdict(lambda: {"sales": 0, "revenue": 0.0, "profit": 0.0})
    platform: dict[str, dict[str, float]] = defaultdict(lambda: {"sales": 0, "revenue": 0.0})
    brands: dict[str, dict[str, float]] = defaultdict(lambda: {"sales": 0, "revenue": 0.0})
    days: list[int] = []
    for r in sold:
        p = store.profit(r, settings) or {"amount": 0.0, "estimated": True, "fees": 0.0, "shipping": 0.0, "cost": 0.0}
        revenue += r["sold_price"]
        fees += p["fees"]
        shipping += p["shipping"]
        cogs += p["cost"]
        if p["estimated"]:
            profit_estimated += p["amount"]
        else:
            profit_confirmed += p["amount"]
        month = monthly[r["sold_at"][:7]]
        month["sales"] += 1
        month["revenue"] += r["sold_price"]
        month["profit"] += p["amount"]
        plat = platform[r["sold_platform"] or "other"]
        plat["sales"] += 1
        plat["revenue"] += r["sold_price"]
        brand = brands[(r["brand"] or "Unbranded").strip() or "Unbranded"]
        brand["sales"] += 1
        brand["revenue"] += r["sold_price"]
        listed = store._days_between(r["listed_at"], r["sold_at"])
        if listed is not None:
            days.append(listed)

    def list_price(r: dict[str, Any]) -> float:
        prices = [(r[mp] or {}).get("price") for mp in store.MARKETPLACES]
        prices = [float(p) for p in prices if isinstance(p, (int, float)) and p > 0]
        return max(prices) if prices else 0.0

    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r["status"]] += 1
    r2 = lambda v: round(v, 2)  # noqa: E731
    return {
        "range": {"from": date_from, "to": date_to},
        "currency": settings["currency"],
        "revenue": r2(revenue),
        "net_profit": r2(profit_confirmed + profit_estimated),
        "net_profit_confirmed": r2(profit_confirmed),
        "net_profit_estimated": r2(profit_estimated),
        "sold_count": len(sold),
        "active_count": counts["active"],
        "average_sale_price": r2(revenue / len(sold)) if sold else 0.0,
        "average_days_to_sell": round(sum(days) / len(days), 1) if days else None,
        "marketplace_fees": r2(fees),
        "shipping_expenses": r2(shipping),
        "cost_of_goods": r2(cogs),
        "inventory_value": r2(sum(list_price(r) for r in unsold)),
        "inventory_cost": r2(sum(r["purchase_cost"] or 0.0 for r in unsold)),
        "status_counts": {s: counts[s] for s in store.STATUSES},
        "monthly": [{"month": m, "sales": int(v["sales"]), "revenue": r2(v["revenue"]), "profit": r2(v["profit"])}
                    for m, v in sorted(monthly.items())],
        "by_platform": [{"marketplace": k, "sales": int(v["sales"]), "revenue": r2(v["revenue"])}
                        for k, v in sorted(platform.items(), key=lambda kv: -kv[1]["revenue"])],
        "top_brands": [{"brand": k, "sales": int(v["sales"]), "revenue": r2(v["revenue"])}
                       for k, v in sorted(brands.items(), key=lambda kv: (-kv[1]["sales"], -kv[1]["revenue"]))[:10]],
    }
