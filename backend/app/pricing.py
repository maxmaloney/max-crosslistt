"""Price research. Verified marketplace data and AI estimates are kept strictly apart:
every number in the result says where it came from, and links are only ever ones a marketplace returned.
"""
from __future__ import annotations

import asyncio
import re
import statistics
from typing import Any
from urllib.parse import quote_plus

from . import ai, db, formatting, marketplaces, prefs
from .marketplaces import MarketplaceError

STOP = {"vintage", "mens", "womens", "men", "women", "size", "the", "and", "with", "shirt", "tee", "graphic", "y2k"}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 1}


def classify(query: str, comps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tag each comparable 'exact' (all distinctive query words present) or 'similar'; exact first."""
    key = _tokens(query) - STOP or _tokens(query)
    for c in comps:
        overlap = len(key & _tokens(c.get("title", ""))) / max(len(key), 1)
        c["match"] = "exact" if overlap >= 0.99 else "similar"
        c["relevance"] = round(overlap, 2)
    return sorted([c for c in comps if c["relevance"] >= 0.5], key=lambda c: (c["match"] != "exact", -c["relevance"]))


def _quantiles(prices: list[float]) -> tuple[float, float, float]:
    prices = sorted(prices)
    if len(prices) < 4:
        return min(prices), statistics.median(prices), max(prices)
    q = statistics.quantiles(prices, n=4, method="inclusive")
    return q[0], q[1], q[2]


def _round(value: float, whole: bool) -> float:
    return float(max(round(value), 1)) if whole else round(max(value, 1.0), 2)


def _trend(sold: list[dict[str, Any]]) -> str | None:
    dated = sorted((c for c in sold if c.get("sold_at")), key=lambda c: c["sold_at"])
    if len(dated) < 6:
        return None
    half = len(dated) // 2
    old, new = statistics.median(c["price"] for c in dated[:half]), statistics.median(c["price"] for c in dated[half:])
    change = (new - old) / old * 100 if old else 0
    return "rising" if change > 10 else "falling" if change < -10 else "steady"


async def research(item: dict[str, Any]) -> dict[str, Any]:
    """item is the API-shaped item (needs analysis; drafts improve the result)."""
    settings = prefs.get()
    currency = settings["currency"]
    notes: list[str] = []
    ebay, depop = marketplaces.ebay(), marketplaces.depop()

    estimate: dict[str, Any] | None = None
    try:
        estimate = await ai.estimate_price(item)
    except ai.AIError as exc:
        notes.append(f"AI estimate unavailable: {exc}")
    query = (estimate or {}).get("search_query") or (item.get("ebay") or {}).get("title") or item.get("name") or ""

    async def safe(coro, label: str) -> list[dict[str, Any]]:
        try:
            return await coro
        except MarketplaceError as exc:
            notes.append(f"{label} unavailable: {exc.message}")
            return []

    sold: list[dict[str, Any]] = []
    active: list[dict[str, Any]] = []
    if ebay.configured() and query:
        sold_raw, active_raw = await asyncio.gather(safe(ebay.search_sold(query), "eBay sold data"),
                                                    safe(ebay.search_active(query), "eBay active listings"))
        sold = classify(query, [c for c in sold_raw if c["currency"] == currency])
        active = classify(query, [c for c in active_raw if c["currency"] == currency])
        from .config import get_config
        if not get_config().ebay_insights_enabled:
            notes.append("Verified eBay sold prices need eBay's Marketplace Insights API (approval required). "
                         "Use the sold-search link to check sold listings yourself.")
    else:
        notes.append("eBay comparisons need eBay developer keys on the server.")

    depop_data: dict[str, Any] | None = None
    if depop.connected() and (item.get("depop") or {}).get("product_type_resolved"):
        try:
            raw = await depop.pricing_inspiration(item, formatting.render(item)["depop"], settings)
            pred = raw.get("price_prediction") or {}
            depop_data = {
                "low": float(pred["lower_bound"]), "balanced": float(pred.get("balanced") or pred.get("prediction")),
                "high": float(pred["upper_bound"]),
                "similar_sold": [{"price": float(s["sold_price_amount"]), "currency": s.get("sold_price_currency"),
                                  "brand": s.get("brand_name"), "condition": s.get("condition"),
                                  "image": (s.get("picture") or {}).get("url"), "source": "depop", "kind": "sold"}
                                 for s in raw.get("similar_sold_items", []) if s.get("sold_price_amount")],
            }
        except (MarketplaceError, KeyError, TypeError, ValueError) as exc:
            notes.append(f"Depop pricing data unavailable: {getattr(exc, 'message', exc)}")
    elif not depop.connected():
        notes.append("Depop sold comparisons need Depop API access.")

    exact_sold = [c["price"] for c in sold if c["match"] == "exact"]
    sold_prices = exact_sold if len(exact_sold) >= 3 else [c["price"] for c in sold]
    active_prices = [c["price"] for c in active]

    if len(sold_prices) >= 3:
        basis, (quick, market, top) = "verified_sold", _quantiles(sold_prices)
    elif len(active_prices) >= 3:
        # Asking prices overstate what things sell for, so discount them.
        basis, med = "active_listings", statistics.median(active_prices)
        quick, market, top = med * 0.70, med * 0.85, med
    elif estimate:
        basis, quick, market, top = "ai_estimate", estimate["low"], estimate["typical"], estimate["high"]
    else:
        basis, quick, market, top = "none", 0.0, 0.0, 0.0

    whole = settings["pricing"]["round_to_whole"]
    recommended: dict[str, Any] = {}
    for mp in ("ebay", "depop"):
        q_, m_, t_, mp_basis = quick, market, top, basis
        if mp == "depop" and depop_data:
            q_, m_, t_, mp_basis = depop_data["low"], depop_data["balanced"], depop_data["high"], "depop_prediction"
        if mp_basis == "none":
            recommended[mp] = None
            continue
        adj = 1 + float(settings["pricing"].get(f"{mp}_adjust_pct") or 0) / 100
        tiers = {"quick": _round(q_ * adj, whole), "market": _round(m_ * adj, whole), "max": _round(t_ * adj, whole)}
        cost = item.get("purchase_cost") or 0.0
        recommended[mp] = {
            **tiers, "basis": mp_basis, "verified": mp_basis in ("verified_sold", "depop_prediction"),
            "estimated_fees": {k: prefs.estimate_fees(mp, v, settings) for k, v in tiers.items()},
            "estimated_profit": {k: round(v - prefs.estimate_fees(mp, v, settings) - cost, 2) for k, v in tiers.items()},
        }

    q = quote_plus(query)
    return {
        "query": query, "currency": currency, "basis": basis, "researched_at": db.now(),
        "sold_comps": sold[:15], "active_comps": active[:15], "depop": depop_data,
        "ai_estimate": ({**{k: estimate[k] for k in ("low", "typical", "high", "confidence", "reasoning")},
                         "label": "AI estimate, not verified sales data"} if estimate else None),
        "stats": {
            "sold_count": len(sold), "exact_sold_count": len(exact_sold),
            "sold_average": round(statistics.mean(sold_prices), 2) if sold_prices else None,
            "sold_median": round(statistics.median(sold_prices), 2) if sold_prices else None,
            "active_count": len(active),
            "active_median": round(statistics.median(active_prices), 2) if active_prices else None,
            "trend": _trend(sold),
            "rarity": ((item.get("analysis") or {}).get("attributes", {}).get("rarity") or {}).get("value"),
        },
        "recommended": recommended,
        "links": {
            "ebay_sold_search": f"https://www.ebay.com/sch/i.html?_nkw={q}&LH_Sold=1&LH_Complete=1",
            "ebay_active_search": f"https://www.ebay.com/sch/i.html?_nkw={q}",
            "depop_search": f"https://www.depop.com/search/?q={q}",
        },
        "notes": notes,
    }


def apply_defaults(item: dict[str, Any], pricing: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Prefill each marketplace price from the preferred tier, only where the user has not set one."""
    tier = prefs.get()["pricing"]["default_tier"]
    changes: dict[str, dict[str, Any]] = {}
    for mp in ("ebay", "depop"):
        draft, rec = item.get(mp), pricing["recommended"].get(mp)
        if draft is not None and rec and not draft.get("price"):
            changes[mp] = {**draft, "price": rec.get(tier, rec["market"]), "price_source": rec["basis"]}
    return changes
