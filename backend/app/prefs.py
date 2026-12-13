"""User preferences (default listing settings). Stored as one JSON document."""
from __future__ import annotations

import copy
from typing import Any

from . import db
from .config import get_config

AI_MODELS = {
    "gpt-6.2-sol": "ChatGPT GPT-6.2 Sol – everyday (default)",
    "gpt-6.3-astra": "ChatGPT GPT-6.3 Astra – most capable",
    "gpt-6.1-terra": "ChatGPT GPT-6.1 Terra – fast, lower cost",
    "gpt-6-luna": "ChatGPT GPT-6 Luna – cheapest",
    "claude-opus-5-5": "Claude Opus 5.5",
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "claude-haiku-5-5": "Claude Haiku 5.5",
}


def defaults() -> dict[str, Any]:
    return {
        "preferred_marketplaces": ["ebay", "depop"],
        "measurement_unit": "in",
        "ai_model": get_config().ai_model,
        "ai_effort": "medium",
        "description_preferences": "",
        "sku_prefix": "MC",
        "storage_locations": [],
        "currency": "USD",
        "country_code": "US",
        "state": "",
        "postal_code": "",
        "pricing": {"default_tier": "market", "ebay_adjust_pct": 0.0, "depop_adjust_pct": 0.0, "round_to_whole": True},
        # Estimates only. Confirmed fees come from the marketplace order once an item sells.
        "fees": {"ebay_pct": 13.6, "ebay_fixed": 0.40, "depop_pct": 3.3, "depop_fixed": 0.45},
        "shipping": {"default_cost": 0.0, "package_weight_oz": 12.0, "handling_days": 1},
        "ebay": {
            "fulfillment_policy_id": "", "payment_policy_id": "", "return_policy_id": "",
            "merchant_location_key": "", "best_offer_enabled": False,
            "auto_accept_pct": None, "auto_decline_pct": None,
        },
        "depop": {
            "shipping_mode": "depop",  # "depop" (managed label) or "manual"
            "address_id": None, "shipping_provider_id": "USPS", "parcel_size_id": "", "payer": "buyer",
            "national_shipping_cost": "", "auto_send_offer_pct": None,
            "on_external_sale": "mark_sold",  # or "delete"
        },
        "sync": {"sync_prices": False},
    }


def _merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    for key, value in patch.items():
        if key not in base:
            continue  # unknown keys are ignored rather than stored
        if isinstance(base[key], dict) and isinstance(value, dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def get() -> dict[str, Any]:
    return _merge(defaults(), db.kv_get("prefs", {}))


def update(patch: dict[str, Any]) -> dict[str, Any]:
    current = get()
    merged = _merge(copy.deepcopy(current), patch)
    if merged["ai_model"] not in AI_MODELS:
        raise ValueError(f"Unknown AI model '{merged['ai_model']}'.")
    if merged["measurement_unit"] not in ("in", "cm"):
        raise ValueError("Measurement unit must be 'in' or 'cm'.")
    if merged["ai_effort"] not in ("low", "medium", "high"):
        raise ValueError("AI effort must be low, medium or high.")
    db.kv_set("prefs", merged)
    return merged


def estimate_fees(marketplace: str, price: float, prefs: dict[str, Any] | None = None) -> float:
    fees = (prefs or get())["fees"]
    pct, fixed = fees.get(f"{marketplace}_pct", 0.0), fees.get(f"{marketplace}_fixed", 0.0)
    return round(price * pct / 100 + fixed, 2)
