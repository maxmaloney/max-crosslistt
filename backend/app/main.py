"""Max Crosslist API server."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import ai, analytics, chatgpt_auth, db, formatting, images, marketplaces, measurements, prefs, pricing, publish, push, store, sync
from .config import get_config
from .marketplaces import MarketplaceError, Sale


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.conn()
    task = asyncio.create_task(sync.loop()) if get_config().run_background_sync else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Max Crosslist", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)


def require_auth(request: Request) -> None:
    expected = get_config().app_api_token
    if not expected:
        raise HTTPException(503, "Server is not configured: set APP_API_TOKEN.")
    header = request.headers.get("authorization", "")
    supplied = header[7:] if header.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(401, "Invalid app token.")


api = Depends(require_auth)


@app.exception_handler(store.NotFound)
async def _not_found(_: Request, exc: store.NotFound):
    return JSONResponse({"detail": "Not found."}, status_code=404)


@app.exception_handler(ai.AIError)
async def _ai_error(_: Request, exc: ai.AIError):
    return JSONResponse({"detail": str(exc)}, status_code=502)


@app.exception_handler(MarketplaceError)
async def _mp_error(_: Request, exc: MarketplaceError):
    return JSONResponse({"detail": exc.message}, status_code=502 if exc.retryable else 400)


@app.exception_handler(ValueError)
async def _value_error(_: Request, exc: ValueError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


# --- health / public ----------------------------------------------------------------

@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/public/img/{name}")
async def public_image(name: str):
    """Unguessable per-photo URLs so eBay and Depop can fetch listing images."""
    photo = db.one("SELECT * FROM photos WHERE token=?", (name.removesuffix(".jpg"),))
    if not photo:
        raise HTTPException(404)
    return FileResponse(photo["path"], media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


# --- photos ---------------------------------------------------------------------------

@app.post("/v1/photos", dependencies=[api])
async def upload_photos(files: list[UploadFile] = File(...), item_id: str | None = Query(None)):
    if len(files) > 200:
        raise HTTPException(400, "Upload at most 200 photos at a time.")
    if item_id:
        store.raw(item_id)
    out = []
    for f in files:
        out.append(images.to_api(images.store(await f.read(), item_id)))
    return {"photos": out, "duplicates": images.duplicate_groups([images.get(p["id"]) for p in out])}


@app.put("/v1/photos/{photo_id}", dependencies=[api])
async def replace_photo(photo_id: str, file: UploadFile = File(...)):
    if not images.get(photo_id):
        raise HTTPException(404, "Photo not found.")
    return images.to_api(images.replace(photo_id, await file.read()))


@app.delete("/v1/photos/{photo_id}", dependencies=[api])
async def delete_photo(photo_id: str):
    images.delete(photo_id)
    return {"ok": True}


# --- items ------------------------------------------------------------------------------

class CreateItem(BaseModel):
    photo_ids: list[str] = Field(min_length=1)


class PhotoOrder(BaseModel):
    photo_ids: list[str]


class MeasurementBody(BaseModel):
    skipped: bool = False
    unit: str | None = None
    values: list[dict[str, Any]] = []


class GenerateBody(BaseModel):
    force: bool = False


class PublishBody(BaseModel):
    marketplaces: list[str] = Field(min_length=1)


class ManualListed(BaseModel):
    marketplace: str
    url: str | None = None


class MarkSold(BaseModel):
    marketplace: str
    price: float = Field(gt=0)
    fees: float | None = None
    shipping: float | None = None


@app.post("/v1/items", dependencies=[api])
async def create_item(body: CreateItem):
    return store.create(body.photo_ids)


@app.get("/v1/items", dependencies=[api])
async def list_items(status: str | None = None, q: str | None = None, sort: str = "newest",
                     limit: int = Query(200, le=500), offset: int = 0):
    if status and status not in store.STATUSES:
        raise HTTPException(400, "Unknown status.")
    return {"items": store.search(status, q, sort, limit, offset)}


@app.get("/v1/items/{item_id}", dependencies=[api])
async def get_item(item_id: str):
    return store.get(item_id)


@app.patch("/v1/items/{item_id}", dependencies=[api])
async def patch_item(item_id: str, body: dict[str, Any]):
    item = store.patch(item_id, body)
    item["price_sync_errors"] = await publish.push_price_changes(item_id)
    return item


@app.delete("/v1/items/{item_id}", dependencies=[api])
async def delete_item(item_id: str):
    store.delete(item_id)
    return {"ok": True}


@app.put("/v1/items/{item_id}/photos", dependencies=[api])
async def order_photos(item_id: str, body: PhotoOrder):
    """Set which photos belong to the item and their order (first = cover)."""
    store.set_photos(item_id, body.photo_ids)
    return store.get(item_id)


@app.post("/v1/items/{item_id}/analyze", dependencies=[api])
async def analyze(item_id: str, body: GenerateBody = GenerateBody()):
    row = store.raw(item_id)
    result = await ai.analyze_item(row, images.for_item(item_id), force=body.force)
    store.save(item_id, analysis=result["analysis"], template=result["template"], kind=result["kind"],
               name=row["name"] or result["name"], brand=row["brand"] or result["brand"], size=row["size"] or result["size"])
    return store.get(item_id)


@app.put("/v1/items/{item_id}/measurements", dependencies=[api])
async def set_measurements(item_id: str, body: MeasurementBody):
    store.raw(item_id)
    payload = body.model_dump()
    payload["unit"] = payload["unit"] or prefs.get()["measurement_unit"]
    store.save(item_id, measurements=measurements.normalize(payload))
    return store.get(item_id)


async def _generate(item_id: str, force: bool) -> dict[str, Any]:
    item = store.get(item_id)
    row = store.raw(item_id)
    drafts, _ = await asyncio.gather(ai.generate_listings(row, force=force), _quiet(ai.estimate_price(row)))
    settings = prefs.get()
    merged: dict[str, Any] = {}
    for mp in store.MARKETPLACES:
        previous = row[mp] or {}
        keep = {k: previous[k] for k in ("price", "price_source") if k in previous}
        if mp == "ebay":
            keep |= {k: previous[k] for k in ("category_id", "category_name") if k in previous and not force}
        if mp == "depop":
            keep |= {k: previous[k] for k in ("size_id", "attributes") if k in previous}
        merged[mp] = {**drafts[mp], **keep}
    try:
        merged["ebay"] |= await marketplaces.ebay().prepare({**row, "ebay": merged["ebay"]})
    except MarketplaceError:
        pass  # category lookup needs eBay keys; publishing reports it if still missing
    merged["depop"] |= marketplaces.depop().prepare({**row, "depop": merged["depop"]}, settings)
    store.save(item_id, ebay=merged["ebay"], depop=merged["depop"], ai_drafts=drafts)
    item = store.get(item_id)
    research = await pricing.research(item)
    store.save(item_id, pricing=research, **pricing.apply_defaults(item, research))
    return store.get(item_id)


async def _quiet(coro):
    try:
        return await coro
    except ai.AIError:
        return None


@app.post("/v1/items/{item_id}/generate", dependencies=[api])
async def generate(item_id: str, body: GenerateBody = GenerateBody()):
    """Write both listings and research prices. `force` regenerates instead of using the cache."""
    return await _generate(item_id, body.force)


@app.post("/v1/items/{item_id}/pricing", dependencies=[api])
async def refresh_pricing(item_id: str):
    item = store.get(item_id)
    research = await pricing.research(item)
    store.save(item_id, pricing=research, **pricing.apply_defaults(item, research))
    return store.get(item_id)


@app.post("/v1/items/{item_id}/publish", dependencies=[api])
async def publish_item(item_id: str, body: PublishBody):
    store.raw(item_id)
    results = await publish.publish_item(item_id, body.marketplaces)
    return {"results": results, "item": store.get(item_id)}


@app.post("/v1/items/{item_id}/unlist", dependencies=[api])
async def unlist_item(item_id: str, body: PublishBody):
    results = await publish.unlist(item_id, body.marketplaces)
    return {"results": results, "item": store.get(item_id)}


@app.post("/v1/items/{item_id}/manual-listed", dependencies=[api])
async def manual_listed(item_id: str, body: ManualListed):
    return publish.mark_listed_manually(item_id, body.marketplace, body.url)


@app.post("/v1/items/{item_id}/mark-sold", dependencies=[api])
async def mark_sold(item_id: str, body: MarkSold):
    """Record a sale the server could not see (for example a manually listed item)."""
    row = store.raw(item_id)
    marketplaces.get(body.marketplace)
    if row["sold_at"]:
        raise HTTPException(400, "This item is already marked sold.")
    await sync.record_sale(body.marketplace, Sale(order_id=f"manual-{item_id}", sku=row["sku"], external_id=None,
                                                  amount=body.price, fees=body.fees, shipping=body.shipping),
                           confirmed_fees=body.fees is not None)
    return store.get(item_id)


@app.post("/v1/items/{item_id}/duplicate", dependencies=[api])
async def duplicate_item(item_id: str):
    return store.duplicate(item_id)


@app.get("/v1/items/{item_id}/ebay-categories", dependencies=[api])
async def ebay_categories(item_id: str, q: str | None = None):
    draft = store.raw(item_id)["ebay"] or {}
    return {"categories": await marketplaces.ebay().suggest_categories(q or draft.get("category_query") or draft.get("title") or "")}


@app.get("/v1/items/{item_id}/depop-options", dependencies=[api])
async def depop_options(item_id: str, department: str | None = None, product_type: str | None = None):
    """Category and size choices for the Depop editor (from the cached taxonomy)."""
    dp, draft = marketplaces.depop(), store.raw(item_id)["depop"] or {}
    dept = department or draft.get("department") or "menswear"
    ptype = product_type or draft.get("product_type") or ""
    set_id, sizes = dp.sizes(dept, ptype, prefs.get()["country_code"])
    return {"taxonomy_loaded": dp.taxonomy() is not None, "product_types": dp.product_types(dept),
            "size_set_id": set_id, "sizes": sizes}


# --- bulk -------------------------------------------------------------------------------

class BulkGroup(BaseModel):
    photo_ids: list[str] = Field(min_length=1)


class BulkCreate(BaseModel):
    groups: list[list[str]] = Field(min_length=1)


class BulkPublish(BaseModel):
    item_ids: list[str] = Field(min_length=1)
    marketplaces: list[str] = Field(min_length=1)


@app.post("/v1/bulk/group", dependencies=[api])
async def bulk_group(body: BulkGroup):
    photos = [images.get(pid) for pid in body.photo_ids]
    if any(p is None for p in photos):
        raise HTTPException(404, "One or more photos were not found.")
    return await ai.group_photos(photos)  # type: ignore[arg-type]


@app.post("/v1/bulk/items", dependencies=[api])
async def bulk_create(body: BulkCreate):
    """Create one item per photo group and analyze them (4 at a time to respect AI rate limits)."""
    gate = asyncio.Semaphore(4)

    async def make(photo_ids: list[str]) -> dict[str, Any]:
        item = store.create(photo_ids)
        async with gate:
            try:
                row = store.raw(item["id"])
                result = await ai.analyze_item(row, images.for_item(item["id"]))
                store.save(item["id"], analysis=result["analysis"], template=result["template"], kind=result["kind"],
                           name=result["name"], brand=result["brand"], size=result["size"])
            except ai.AIError as exc:
                db.log("ai", f"Bulk analysis failed for {item['sku']}: {exc}", level="error", item_id=item["id"])
        return store.get(item["id"])

    return {"items": await asyncio.gather(*(make(g) for g in body.groups if g))}


@app.post("/v1/bulk/generate", dependencies=[api])
async def bulk_generate(body: BulkPublish):
    gate = asyncio.Semaphore(4)

    async def one(item_id: str) -> dict[str, Any]:
        async with gate:
            try:
                return await _generate(item_id, False)
            except (ai.AIError, store.NotFound) as exc:
                return {"id": item_id, "error": str(exc)}

    return {"items": await asyncio.gather(*(one(i) for i in body.item_ids))}


@app.post("/v1/bulk/publish", dependencies=[api])
async def bulk_publish(body: BulkPublish):
    gate = asyncio.Semaphore(5)  # well inside eBay and Depop rate limits

    async def one(item_id: str) -> dict[str, Any]:
        async with gate:
            try:
                store.raw(item_id)
                return {"item_id": item_id, "results": await publish.publish_item(item_id, body.marketplaces)}
            except store.NotFound:
                return {"item_id": item_id, "results": [], "error": "Item not found."}

    return {"results": await asyncio.gather(*(one(i) for i in body.item_ids))}


# --- dashboard / sales --------------------------------------------------------------------

@app.get("/v1/dashboard", dependencies=[api])
async def dashboard(date_from: str | None = Query(None, alias="from"), date_to: str | None = Query(None, alias="to")):
    data = analytics.dashboard(date_from, date_to)
    data["last_sync"] = db.kv_get("last_sync")
    data["needs_attention"] = [
        {"item_id": l["item_id"], "marketplace": l["marketplace"], "state": l["state"], "error": l["error"]}
        for l in db.q("SELECT * FROM listings WHERE state IN ('delist_failed','failed') ORDER BY updated_at DESC LIMIT 50")]
    return data


@app.get("/v1/events", dependencies=[api])
async def events(limit: int = Query(100, le=500)):
    return {"events": db.q("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))}


@app.post("/v1/sync", dependencies=[api])
async def sync_now():
    return await sync.run_once()


# --- settings / devices / integrations -------------------------------------------------------

@app.get("/v1/settings", dependencies=[api])
async def get_settings():
    return {"settings": prefs.get(), "ai_models": prefs.AI_MODELS, "push_configured": push.configured()}


@app.put("/v1/settings", dependencies=[api])
async def put_settings(body: dict[str, Any]):
    return {"settings": prefs.update(body), "ai_models": prefs.AI_MODELS, "push_configured": push.configured()}


class Device(BaseModel):
    token: str = Field(min_length=32, max_length=200, pattern=r"^[0-9a-fA-F]+$")


@app.post("/v1/devices", dependencies=[api])
async def register_device(body: Device):
    db.x("INSERT OR IGNORE INTO devices(token,created_at) VALUES(?,?)", (body.token.lower(), db.now()))
    return {"ok": True, "push_configured": push.configured()}


@app.get("/v1/integrations", dependencies=[api])
async def integrations():
    plan = chatgpt_auth.status()
    mode = "chatgpt_plan" if chatgpt_auth.session() else ("api_key" if get_config().openai_api_key else "none")
    return {"ai": {**plan, "mode": mode, "model": prefs.get()["ai_model"]},
            "integrations": [m.status() for m in marketplaces.all_marketplaces()],
            "depop_taxonomy_loaded": marketplaces.depop().taxonomy() is not None,
            "ebay_sold_data": get_config().ebay_insights_enabled}


@app.post("/v1/ai/chatgpt-session", dependencies=[api])
async def chatgpt_sign_in(body: dict[str, Any]):
    """Receives the credentials created by tools/chatgpt_signin.py (sent once, over HTTPS, with the app token)."""
    result = chatgpt_auth.import_session(body)
    ai.set_provider(None)
    return result


@app.delete("/v1/ai/chatgpt-session", dependencies=[api])
async def chatgpt_sign_out():
    await chatgpt_auth.sign_out()
    ai.set_provider(None)
    return {"ok": True}


@app.post("/v1/integrations/{mp}/connect", dependencies=[api])
async def connect(mp: str):
    adapter = marketplaces.get(mp)
    if not adapter.configured():
        raise HTTPException(400, adapter.setup_hint())
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
    url = adapter.connect_url(state, verifier)
    if url is None:  # API-key integrations have nothing to authorize
        return {"url": None, "connected": adapter.connected(), "webhook": await _after_connect(mp)}
    db.x("DELETE FROM oauth_states WHERE created_at < strftime('%Y-%m-%dT%H:%M:%SZ','now','-15 minutes')")
    db.x("INSERT INTO oauth_states(state,marketplace,verifier,created_at) VALUES(?,?,?,?)", (state, mp, verifier, db.now()))
    return {"url": url, "connected": False}


async def _after_connect(mp: str) -> str | None:
    if mp != "depop":
        return None
    dp = marketplaces.depop()
    if dp.taxonomy() is None:
        try:
            await dp.refresh_taxonomy()
        except MarketplaceError:
            pass
    return await dp.ensure_webhook()


@app.get("/oauth/{mp}/callback")
async def oauth_callback(mp: str, code: str | None = None, state: str | None = None, error: str | None = None,
                         error_description: str | None = None):
    """Marketplace redirects the browser here; we finish the exchange and bounce back into the app."""
    scheme = get_config().app_url_scheme

    def back(status: str, message: str = "") -> RedirectResponse:
        from urllib.parse import quote
        return RedirectResponse(f"{scheme}://oauth?marketplace={quote(mp)}&status={status}&message={quote(message)}", 302)

    row = db.one("SELECT * FROM oauth_states WHERE state=? AND marketplace=? "
                 "AND created_at >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-15 minutes')", (state or "", mp))
    if not row:
        return back("error", "This sign-in link expired. Start again from Settings.")
    db.x("DELETE FROM oauth_states WHERE state=?", (state,))
    if error or not code:
        return back("error", error_description or error or "Sign-in was cancelled.")
    try:
        await marketplaces.get(mp).complete_connect(code, row["verifier"])
        await _after_connect(mp)
    except MarketplaceError as exc:
        return back("error", exc.message)
    db.log("integration", f"Connected {mp}")
    return back("ok")


@app.delete("/v1/integrations/{mp}", dependencies=[api])
async def disconnect(mp: str):
    await marketplaces.get(mp).disconnect()
    db.log("integration", f"Disconnected {mp}")
    return {"ok": True}


@app.get("/v1/integrations/ebay/policies", dependencies=[api])
async def ebay_policies():
    return await marketplaces.ebay().policies()


@app.get("/v1/integrations/depop/shipping", dependencies=[api])
async def depop_shipping():
    return {"addresses": await marketplaces.depop().shipping_options()}


@app.post("/v1/integrations/depop/taxonomy", dependencies=[api])
async def depop_taxonomy(request: Request):
    """Empty body: try the automatic download. JSON body: Depop's attributes file saved from a browser."""
    raw = await request.body()
    dp = marketplaces.depop()
    if raw.strip():
        try:
            return dp.set_taxonomy(json.loads(raw))
        except json.JSONDecodeError as exc:
            raise HTTPException(400, "That file is not valid JSON.") from exc
    return await dp.refresh_taxonomy()


# --- marketplace webhooks ---------------------------------------------------------------------

@app.post("/webhooks/depop")
async def depop_webhook(request: Request):
    body = await request.body()
    dp = marketplaces.depop()
    if not dp.verify_webhook(request.headers.get("x-depop-timestamp", ""), body, request.headers.get("x-depop-signature", "")):
        raise HTTPException(401, "Bad signature.")
    try:
        event = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(400, "Bad payload.")
    if event.get("event_type") == "v1:order.new":
        # Acknowledge fast; do the delisting in the background as Depop recommends.
        async def handle() -> None:
            try:
                for sale in dp.sales_from_order(event.get("data") or {}):
                    await sync.record_sale("depop", sale)
            except Exception as exc:
                db.log("sync", f"Depop webhook handling failed: {exc!r}", level="error")
        asyncio.create_task(handle())
    return {"ok": True}


def _ebay_deletion_endpoint() -> str:
    return f"{get_config().public_base_url.rstrip('/')}/webhooks/ebay/account-deletion"


@app.get("/webhooks/ebay/account-deletion")
async def ebay_deletion_challenge(challenge_code: str):
    """eBay verifies this endpoint before issuing production keys."""
    token = get_config().ebay_verification_token
    if not token:
        raise HTTPException(503, "EBAY_VERIFICATION_TOKEN is not set.")
    digest = hashlib.sha256((challenge_code + token + _ebay_deletion_endpoint()).encode()).hexdigest()
    return {"challengeResponse": digest}


@app.post("/webhooks/ebay/account-deletion")
async def ebay_deletion_notice():
    # This app stores no data about other eBay users, so there is nothing to erase; eBay only needs the 2xx.
    return Response(status_code=204)
