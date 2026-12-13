"""Background synchronisation: sold-item detection, cross-marketplace delisting, retries, schedules.

Runs inside the server process, so it keeps working while the iPhone app is closed.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from . import chatgpt_auth, db, marketplaces, prefs, publish, push, store
from .config import get_config
from .marketplaces import MarketplaceError, Sale

_run_lock = asyncio.Lock()
RETRY_MINUTES = [1, 2, 5, 10, 30, 60]


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _money(amount: float | None) -> str:
    return f"${amount:,.2f}" if amount is not None else "an unknown price"


async def delist_elsewhere(item_id: str, sold_on: str) -> None:
    """The item sold on one marketplace: take it down everywhere else, and shout if that fails."""
    row, settings = store.raw(item_id), prefs.get()
    name = row["name"] or row["sku"]
    for listing in store.listings(item_id):
        mp_key = listing["marketplace"]
        if mp_key == sold_on or listing["state"] not in ("active", "publishing", "delist_failed"):
            continue
        adapter = marketplaces.get(mp_key)
        if listing["mode"] == "manual":
            if listing["state"] != "delist_failed":
                store.set_listing(item_id, mp_key, state="delist_failed",
                                  error=f"Listed manually: remove it in the {adapter.name} app, then mark it removed.")
                await push.notify(f"Remove from {adapter.name} now",
                                  f"{name} sold on {marketplaces.get(sold_on).name}. Its {adapter.name} listing was "
                                  "created manually, so you need to remove it yourself.", item_id=item_id, urgent=True)
            continue
        try:
            await adapter.end(row, listing, sold_elsewhere=True, settings=settings)
        except MarketplaceError as exc:
            attempts = listing["attempts"] + 1
            wait = RETRY_MINUTES[min(attempts - 1, len(RETRY_MINUTES) - 1)]
            store.set_listing(item_id, mp_key, state="delist_failed", error=exc.message, attempts=attempts,
                              next_retry_at=_iso(datetime.now(timezone.utc) + timedelta(minutes=wait)))
            db.log("sync", f"Could not remove {row['sku']} from {adapter.name}: {exc.message}", level="error", item_id=item_id)
            if attempts == 1 or attempts % 5 == 0:
                await push.notify(f"Could not remove {adapter.name} listing",
                                  f"{name} sold on {marketplaces.get(sold_on).name} but is still live on {adapter.name}. "
                                  f"Remove it manually to avoid a double sale. ({exc.message})", item_id=item_id, urgent=True)
            continue
        store.set_listing(item_id, mp_key, state="ended", error=None, next_retry_at=None)
        db.log("sync", f"Removed {row['sku']} from {adapter.name} after sale on {sold_on}", item_id=item_id)
        await push.notify(f"Removed from {adapter.name}", f"{name} was taken down from {adapter.name}.", item_id=item_id)


async def record_sale(mp_key: str, sale: Sale, *, confirmed_fees: bool = True) -> bool:
    """Process one sold line item exactly once. Returns True if it was new and matched an item."""
    row = (store.by_sku(sale.sku) if sale.sku else None) or \
          (store.by_external(mp_key, sale.external_id) if sale.external_id else None)
    sku = sale.sku or (row["sku"] if row else f"ext-{sale.external_id}")
    inserted = db.x(
        "INSERT OR IGNORE INTO orders(marketplace,external_order_id,sku,item_id,amount,fees,shipping,sold_at,raw) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (mp_key, sale.order_id, sku, row["id"] if row else None, sale.amount, sale.fees, sale.shipping,
         sale.sold_at or db.now(), db.dumps(sale.raw)))
    if not inserted or not row:
        return False  # already handled, or a sale of something this app does not manage
    adapter, item_id, name = marketplaces.get(mp_key), row["id"], row["name"] or row["sku"]
    if row["sold_at"] and row["sold_platform"] and row["sold_platform"] != mp_key:
        store.set_listing(item_id, mp_key, state="sold")
        await push.notify("Double sale: action needed",
                          f"{name} sold on {adapter.name} after already selling on "
                          f"{marketplaces.get(row['sold_platform']).name}. Cancel one of the orders.", item_id=item_id, urgent=True)
        return True
    store.save(item_id, sold_at=sale.sold_at or db.now(), sold_price=sale.amount, sold_platform=mp_key,
               fees=sale.fees, shipping_cost=sale.shipping if sale.shipping is not None else row["shipping_cost"],
               fees_confirmed=1 if (confirmed_fees and sale.fees is not None) else 0)
    existing = store.listing(item_id, mp_key)
    store.set_listing(item_id, mp_key, state="sold", error=None, **({} if existing else {"mode": "manual"}))
    db.log("sale", f"{row['sku']} sold on {adapter.name} for {_money(sale.amount)}", item_id=item_id)
    await push.notify(f"Sold on {adapter.name}", f"{name} sold for {_money(sale.amount)}.", item_id=item_id)
    await delist_elsewhere(item_id, mp_key)
    return True


async def poll_sales() -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for adapter in marketplaces.all_marketplaces():
        if not adapter.connected():
            continue
        started = datetime.now(timezone.utc)
        cursor = db.kv_get(f"sales_cursor:{adapter.key}") or _iso(started - timedelta(days=3))
        since = _iso(datetime.strptime(cursor, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) - timedelta(minutes=15))
        try:
            sales = await adapter.fetch_sales(since)
        except MarketplaceError as exc:
            summary[adapter.key] = f"error: {exc.message}"
            db.log("sync", f"{adapter.name} order check failed: {exc.message}", level="error")
            failures = db.next_counter(f"sync_failures:{adapter.key}")
            if failures == 5:  # persistent outage: the double-sale safety net is down, so tell the user
                await push.notify(f"{adapter.name} sync is failing",
                                  f"Sold-item detection for {adapter.name} has failed 5 times in a row: {exc.message}", urgent=True)
            continue
        db.kv_set(f"sync_failures:{adapter.key}", 0)
        new = 0
        for sale in sales:
            new += 1 if await record_sale(adapter.key, sale) else 0
        db.kv_set(f"sales_cursor:{adapter.key}", _iso(started))
        summary[adapter.key] = f"{new} new sale(s)"
    return summary


async def retry_delists() -> int:
    rows = db.q("SELECT item_id, marketplace FROM listings WHERE state='delist_failed' AND mode='api' "
                "AND (next_retry_at IS NULL OR next_retry_at <= ?)", (db.now(),))
    for r in rows:
        sold_on = store.raw(r["item_id"])["sold_platform"] or ""
        await delist_elsewhere(r["item_id"], sold_on)
    return len(rows)


async def run_scheduled() -> int:
    rows = db.q("SELECT id, scheduled_marketplaces FROM items WHERE scheduled_at IS NOT NULL AND scheduled_at <= ? "
                "AND sold_at IS NULL", (db.now(),))
    for r in rows:
        targets = db.loads(r["scheduled_marketplaces"]) or list(store.MARKETPLACES)
        db.x("UPDATE items SET scheduled_at=NULL WHERE id=?", (r["id"],))  # cleared first so it cannot fire twice
        results = await publish.publish_item(r["id"], targets)
        name = store.raw(r["id"])["name"] or "Item"
        failed = [x for x in results if not x["ok"]]
        if failed:
            await push.notify("Scheduled listing needs attention",
                              f"{name}: " + "; ".join(f"{x['marketplace']}: {x['error']}" for x in failed),
                              item_id=r["id"], urgent=True)
        else:
            await push.notify("Scheduled listing published", f"{name} is now live.", item_id=r["id"])
    return len(rows)


async def run_once() -> dict[str, Any]:
    async with _run_lock:
        summary = await poll_sales()
        summary["delist_retries"] = await retry_delists()
        summary["scheduled_published"] = await run_scheduled()
        await chatgpt_auth.keep_alive()
        db.kv_set("last_sync", {"at": db.now(), "summary": summary})
        return summary


async def loop() -> None:
    interval = max(get_config().sync_interval_seconds, 30)
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the loop must survive anything
            db.log("sync", f"Sync loop error: {exc!r}", level="error")
        await asyncio.sleep(interval)
