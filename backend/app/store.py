"""Inventory: items, their marketplace listings, and derived status."""
from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from typing import Any

from . import db, formatting, images, prefs

JSON_COLS = ("analysis", "template", "measurements", "ebay", "depop", "ai_drafts", "pricing", "scheduled_marketplaces")
STATUSES = ("draft", "ready", "active", "sold", "unlisted", "failed")
MARKETPLACES = ("ebay", "depop")
# Listing states: publishing, active, failed, ended, sold, delist_failed
EDITABLE = ("name", "brand", "size", "kind", "purchase_cost", "storage_location", "notes",
            "sold_price", "sold_platform", "sold_at", "fees", "shipping_cost", "fees_confirmed")


class NotFound(KeyError):
    pass


def new_sku() -> str:
    prefix = (prefs.get()["sku_prefix"] or "MC").upper()[:10]
    while True:
        sku = f"{prefix}-{db.next_counter('sku_counter'):05d}"
        if not db.one("SELECT 1 FROM items WHERE sku=?", (sku,)):
            return sku


def _row(item_id: str) -> dict[str, Any]:
    row = db.one("SELECT * FROM items WHERE id=?", (item_id,))
    if not row:
        raise NotFound(item_id)
    for col in JSON_COLS:
        row[col] = db.loads(row[col])
    return row


def listings(item_id: str) -> list[dict[str, Any]]:
    return db.q("SELECT * FROM listings WHERE item_id=? ORDER BY marketplace", (item_id,))


def listing(item_id: str, marketplace: str) -> dict[str, Any] | None:
    return db.one("SELECT * FROM listings WHERE item_id=? AND marketplace=?", (item_id, marketplace))


def set_listing(item_id: str, marketplace: str, **fields: Any) -> dict[str, Any]:
    existing = listing(item_id, marketplace)
    if existing is None:
        db.x("INSERT INTO listings(item_id,marketplace,state,updated_at) VALUES(?,?,?,?)",
             (item_id, marketplace, fields.get("state", "publishing"), db.now()))
    fields["updated_at"] = db.now()
    cols = ", ".join(f"{k}=?" for k in fields)
    db.x(f"UPDATE listings SET {cols} WHERE item_id=? AND marketplace=?", (*fields.values(), item_id, marketplace))
    recompute_status(item_id)
    return listing(item_id, marketplace)  # type: ignore[return-value]


def claim_listing(item_id: str, marketplace: str) -> bool:
    """Atomically take the right to publish. False means it is already live or in flight.

    This is the duplicate-publish guard: two taps (or a retry racing a slow request) cannot
    both pass, because the state change happens in one SQL statement.
    """
    stamp = db.now()
    inserted = db.x(
        "INSERT OR IGNORE INTO listings(item_id,marketplace,state,updated_at) VALUES(?,?, 'publishing', ?)",
        (item_id, marketplace, stamp))
    if inserted:
        return True
    return db.x(
        "UPDATE listings SET state='publishing', error=NULL, updated_at=? WHERE item_id=? AND marketplace=? "
        "AND (state IN ('failed','ended') OR (state='publishing' AND updated_at < strftime('%Y-%m-%dT%H:%M:%SZ','now','-3 minutes')))",
        (stamp, item_id, marketplace)) > 0


def recompute_status(item_id: str) -> str:
    row = _row(item_id)
    states = {l["state"] for l in listings(item_id)}
    if row["sold_at"]:
        status = "sold"
    elif states & {"active", "publishing", "delist_failed"}:
        status = "active"
    elif "failed" in states:
        status = "failed"
    elif "ended" in states:
        status = "unlisted"
    elif row["ebay"] and row["depop"] and (row["measurements"] is not None or not row["template"]):
        status = "ready"
    else:
        status = "draft"
    if status != row["status"]:
        db.x("UPDATE items SET status=?, updated_at=? WHERE id=?", (status, db.now(), item_id))
    return status


def _days_between(start: str | None, end: str | None) -> int | None:
    if not start:
        return None
    a = datetime.strptime(start, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    b = datetime.strptime(end, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) if end else datetime.now(timezone.utc)
    return max((b - a).days, 0)


def profit(row: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any] | None:
    """Net profit. 'estimated' is True until the marketplace has confirmed fees and shipping."""
    cost = row["purchase_cost"] or 0.0
    if row["sold_at"] and row["sold_price"] is not None:
        confirmed = bool(row["fees_confirmed"])
        fees = row["fees"] if row["fees"] is not None else prefs.estimate_fees(row["sold_platform"] or "ebay", row["sold_price"], settings)
        ship = row["shipping_cost"] or 0.0
        return {"amount": round(row["sold_price"] - fees - ship - cost, 2), "estimated": not confirmed,
                "fees": round(fees, 2), "shipping": round(ship, 2), "cost": round(cost, 2)}
    for mp in MARKETPLACES:
        price = (row[mp] or {}).get("price")
        if isinstance(price, (int, float)) and price > 0:
            fees = prefs.estimate_fees(mp, price, settings)
            return {"amount": round(price - fees - cost, 2), "estimated": True, "fees": fees, "shipping": 0.0,
                    "cost": round(cost, 2)}
    return None


def to_api(row: dict[str, Any], settings: dict[str, Any] | None = None) -> dict[str, Any]:
    settings = settings or prefs.get()
    item = dict(row)
    item["fees_confirmed"] = bool(row["fees_confirmed"])
    item["photos"] = [images.to_api(p) for p in images.for_item(row["id"])]
    item["listings"] = [
        {k: l[k] for k in ("marketplace", "state", "mode", "external_id", "url", "error", "price", "updated_at")}
        for l in listings(row["id"])
    ]
    item["rendered"] = formatting.render(item)
    item["problems"] = {mp: formatting.problems(item, mp) for mp in MARKETPLACES}
    item["days_listed"] = _days_between(row["listed_at"], row["sold_at"])
    item["profit"] = profit(row, settings)
    item.pop("ai_drafts", None)
    return item


def get(item_id: str) -> dict[str, Any]:
    return to_api(_row(item_id))


def raw(item_id: str) -> dict[str, Any]:
    return _row(item_id)


def create(photo_ids: list[str]) -> dict[str, Any]:
    item_id = uuid.uuid4().hex
    stamp = db.now()
    db.x("INSERT INTO items(id,sku,status,created_at,updated_at) VALUES(?,?,?,?,?)",
         (item_id, new_sku(), "draft", stamp, stamp))
    set_photos(item_id, photo_ids)
    return get(item_id)


def set_photos(item_id: str, photo_ids: list[str]) -> None:
    """Assign and order photos. Photos no longer listed are detached and deleted."""
    _row(item_id)
    keep = list(dict.fromkeys(photo_ids))
    for p in images.for_item(item_id):
        if p["id"] not in keep:
            images.delete(p["id"])
    for pos, pid in enumerate(keep):
        if not images.get(pid):
            raise NotFound(f"photo {pid}")
        db.x("UPDATE photos SET item_id=?, position=? WHERE id=?", (item_id, pos, pid))
    db.x("UPDATE items SET updated_at=? WHERE id=?", (db.now(), item_id))


def save(item_id: str, **cols: Any) -> None:
    if not cols:
        return
    for col in JSON_COLS:
        if col in cols:
            cols[col] = db.dumps(cols[col])
    cols["updated_at"] = db.now()
    sets = ", ".join(f"{k}=?" for k in cols)
    db.x(f"UPDATE items SET {sets} WHERE id=?", (*cols.values(), item_id))
    recompute_status(item_id)


def patch(item_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Apply user edits. Marketplace drafts are merged; analysis corrections are marked confirmed."""
    row = _row(item_id)
    cols: dict[str, Any] = {k: body[k] for k in EDITABLE if k in body}
    if "fees_confirmed" in cols:
        cols["fees_confirmed"] = 1 if cols["fees_confirmed"] else 0
    for mp in MARKETPLACES:
        if isinstance(body.get(mp), dict):
            draft = copy.deepcopy(row[mp] or {})
            draft.update(body[mp])
            if mp == "ebay" and "title" in body[mp]:
                draft["title"] = formatting.clean_title(draft["title"])
            if mp == "depop" and "hashtags" in body[mp]:
                draft["hashtags"] = formatting.normalize_hashtags(draft["hashtags"])
            cols[mp] = draft
    corrections = body.get("attributes")
    if isinstance(corrections, dict) and row["analysis"]:
        analysis = copy.deepcopy(row["analysis"])
        for name, value in corrections.items():
            text = (str(value).strip() or None) if value is not None else None
            analysis.setdefault("attributes", {})[name] = {
                "value": text, "confidence": "confirmed", "evidence": "Entered by you"}
        analysis["questions"] = [q for q in analysis.get("questions", []) if q.get("field") not in corrections]
        cols["analysis"] = analysis
        attrs = analysis["attributes"]
        for col, key in (("brand", "brand"), ("size", "tagged_size")):
            if key in corrections:
                cols[col] = attrs[key]["value"]
    if "scheduled_at" in body:
        cols["scheduled_at"] = body["scheduled_at"]
        cols["scheduled_marketplaces"] = body.get("scheduled_marketplaces") or list(MARKETPLACES)
    save(item_id, **cols)
    return get(item_id)


def delete(item_id: str) -> None:
    _row(item_id)
    live = [l for l in listings(item_id) if l["state"] in ("active", "publishing", "delist_failed")]
    if live:
        raise ValueError("Unlist this item from " + ", ".join(l["marketplace"] for l in live) + " before deleting it.")
    for p in images.for_item(item_id):
        images.delete(p["id"])
    db.x("DELETE FROM listings WHERE item_id=?", (item_id,))
    db.x("DELETE FROM items WHERE id=?", (item_id,))


def duplicate(item_id: str) -> dict[str, Any]:
    """Copy an item (photos, measurements, drafts) as a fresh draft with its own SKU and no listings."""
    src = _row(item_id)
    new_ids = [images.store(images.read(p))["id"] for p in images.for_item(item_id)]
    clone = create(new_ids)
    save(clone["id"], **{k: src[k] for k in ("name", "brand", "size", "kind", "analysis", "template", "measurements",
                                              "ebay", "depop", "ai_drafts", "pricing", "purchase_cost", "storage_location", "notes")})
    return get(clone["id"])


def search(status: str | None = None, text: str | None = None, sort: str = "newest",
           limit: int = 200, offset: int = 0) -> list[dict[str, Any]]:
    where, params = [], []
    if status:
        where.append("status=?")
        params.append(status)
    if text:
        like = f"%{text.strip()}%"
        where.append("(name LIKE ? OR brand LIKE ? OR sku LIKE ? OR size LIKE ? OR storage_location LIKE ? OR notes LIKE ?)")
        params += [like] * 6
    order = {
        "newest": "created_at DESC", "oldest": "created_at ASC", "name": "name COLLATE NOCASE ASC",
        "brand": "brand COLLATE NOCASE ASC", "listed": "listed_at DESC", "sold": "sold_at DESC",
        "price_high": "COALESCE(sold_price, json_extract(ebay,'$.price'), json_extract(depop,'$.price')) DESC",
        "price_low": "COALESCE(sold_price, json_extract(ebay,'$.price'), json_extract(depop,'$.price')) ASC",
    }.get(sort, "created_at DESC")
    sql = "SELECT id FROM items" + (" WHERE " + " AND ".join(where) if where else "") + f" ORDER BY {order} LIMIT ? OFFSET ?"
    settings = prefs.get()
    return [to_api(_row(r["id"]), settings) for r in db.q(sql, (*params, limit, offset))]


def by_sku(sku: str) -> dict[str, Any] | None:
    row = db.one("SELECT id FROM items WHERE sku=?", (sku,))
    return _row(row["id"]) if row else None


def by_external(marketplace: str, external_id: str) -> dict[str, Any] | None:
    row = db.one("SELECT item_id FROM listings WHERE marketplace=? AND external_id=?", (marketplace, str(external_id)))
    return _row(row["item_id"]) if row else None
