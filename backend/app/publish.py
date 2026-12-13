"""Crosslisting: publish an item to one or more marketplaces without ever double-listing."""
from __future__ import annotations

import asyncio
from typing import Any

from . import db, formatting, images, marketplaces, prefs, store
from .marketplaces import MarketplaceError, NotConnected


def _result(mp: str, ok: bool, state: str, **extra: Any) -> dict[str, Any]:
    return {"marketplace": mp, "ok": ok, "state": state, "url": None, "error": None, "manual": False,
            "already_listed": False, **extra}


def _remember_style(row: dict[str, Any], mp: str) -> None:
    """Keep listings the user edited before publishing as voice examples for future generations."""
    ai_draft, final = (row.get("ai_drafts") or {}).get(mp) or {}, row.get(mp) or {}
    field = "description" if mp == "ebay" else "body"
    if final.get(field) and final.get(field) != ai_draft.get(field):
        text = f"{final.get('title', '')}\n{final[field]}"
        db.x("INSERT INTO style_examples(marketplace,text,created_at) VALUES(?,?,?)", (mp, text[:1500], db.now()))
        db.x("DELETE FROM style_examples WHERE marketplace=? AND id NOT IN "
             "(SELECT id FROM style_examples WHERE marketplace=? ORDER BY id DESC LIMIT 20)", (mp, mp))


async def publish_one(item_id: str, mp_key: str) -> dict[str, Any]:
    adapter = marketplaces.get(mp_key)
    existing = store.listing(item_id, mp_key)
    if existing and existing["state"] in ("active", "sold", "delist_failed"):
        return _result(mp_key, True, existing["state"], url=existing["url"], already_listed=True)
    if store.raw(item_id)["sold_at"]:
        return _result(mp_key, False, "failed", error="This item is already sold.")
    if not adapter.connected():
        # Not an error: the app switches this marketplace to the manual copy-and-list flow.
        return _result(mp_key, False, "manual", manual=True, error=adapter.setup_hint())
    item = store.get(item_id)
    issues = formatting.problems(item, mp_key)
    if issues:
        return _result(mp_key, False, "invalid", error=" ".join(issues))
    if not store.claim_listing(item_id, mp_key):
        return _result(mp_key, False, "publishing", error="This listing is already being published.")

    row = store.raw(item_id)
    settings = prefs.get()
    photo_urls = [images.public_url(p) for p in images.for_item(item_id)]
    try:
        result = await adapter.publish({**row, "photos": item["photos"]}, item["rendered"][mp_key], photo_urls, settings)
    except MarketplaceError as exc:
        store.set_listing(item_id, mp_key, state="failed", error=exc.message)
        db.log("publish", f"{adapter.name} publish failed for {row['sku']}: {exc.message}", level="error", item_id=item_id)
        return _result(mp_key, False, "failed", error=exc.message, reconnect=isinstance(exc, NotConnected))
    except Exception as exc:  # never leave a listing stuck in 'publishing'
        store.set_listing(item_id, mp_key, state="failed", error=f"Unexpected error: {exc}")
        db.log("publish", f"{adapter.name} publish crashed for {row['sku']}: {exc!r}", level="error", item_id=item_id)
        return _result(mp_key, False, "failed", error="Something went wrong on the server. It is safe to retry.")
    store.set_listing(item_id, mp_key, state="active", mode="api", external_id=result.external_id, url=result.url,
                      offer_id=result.offer_id, price=float(row[mp_key]["price"]), error=None, attempts=0,
                      next_retry_at=None)
    if not row["listed_at"]:
        store.save(item_id, listed_at=db.now())
    _remember_style(row, mp_key)
    db.log("publish", f"Published {row['sku']} to {adapter.name}: {result.url}", item_id=item_id)
    return _result(mp_key, True, "active", url=result.url)


async def publish_item(item_id: str, mp_keys: list[str]) -> list[dict[str, Any]]:
    """Publish to several marketplaces at once. One failing never blocks or duplicates another."""
    keys = list(dict.fromkeys(mp_keys))
    return list(await asyncio.gather(*(publish_one(item_id, k) for k in keys)))


def mark_listed_manually(item_id: str, mp_key: str, url: str | None) -> dict[str, Any]:
    """The user listed it by hand (manual workflow). Tracked so it shows as active and gets sold alerts."""
    marketplaces.get(mp_key)
    row = store.raw(item_id)
    existing = store.listing(item_id, mp_key)
    if existing and existing["state"] == "active" and existing["mode"] == "api":
        raise ValueError("This item is already listed through the API.")
    price = (row[mp_key] or {}).get("price")
    store.set_listing(item_id, mp_key, state="active", mode="manual", url=(url or None), error=None,
                      price=float(price) if price else None)
    if not row["listed_at"]:
        store.save(item_id, listed_at=db.now())
    _remember_style(row, mp_key)
    return store.get(item_id)


async def unlist(item_id: str, mp_keys: list[str]) -> list[dict[str, Any]]:
    """Take live listings down at the user's request."""
    row, settings, out = store.raw(item_id), prefs.get(), []
    for mp_key in mp_keys:
        listing = store.listing(item_id, mp_key)
        if not listing or listing["state"] not in ("active", "delist_failed", "failed"):
            out.append(_result(mp_key, True, listing["state"] if listing else "none"))
            continue
        if listing["mode"] == "manual" or listing["state"] == "failed":
            store.set_listing(item_id, mp_key, state="ended", error=None)
            out.append(_result(mp_key, True, "ended"))
            continue
        try:
            await marketplaces.get(mp_key).end(row, listing, sold_elsewhere=bool(row["sold_at"]), settings=settings)
        except MarketplaceError as exc:
            out.append(_result(mp_key, False, listing["state"], error=exc.message))
            continue
        store.set_listing(item_id, mp_key, state="ended", error=None)
        out.append(_result(mp_key, True, "ended"))
    return out


async def push_price_changes(item_id: str) -> list[str]:
    """When price sync is on, send edited prices to live API listings. Returns error messages."""
    settings, errors = prefs.get(), []
    if not settings["sync"]["sync_prices"]:
        return errors
    row = store.raw(item_id)
    for listing in store.listings(item_id):
        mp_key = listing["marketplace"]
        price = (row[mp_key] or {}).get("price")
        if listing["state"] != "active" or listing["mode"] != "api" or not price or float(price) == listing["price"]:
            continue
        try:
            await marketplaces.get(mp_key).update_price(row, listing, float(price), settings)
            store.set_listing(item_id, mp_key, price=float(price))
        except MarketplaceError as exc:
            errors.append(f"{marketplaces.get(mp_key).name}: {exc.message}")
    return errors
