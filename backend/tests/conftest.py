"""Test harness: a real app + real SQLite, with the AI and the marketplaces' HTTP APIs simulated.

Nothing here ships in the product. The simulators exist so publishing, duplicate prevention and
sold-item sync can be verified without marketplace credentials.
"""
from __future__ import annotations

import io
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

TOKEN = "test-app-token"


class FakeAI:
    """Deterministic stand-in for Claude, returning the same schema objects the real provider does."""

    def __init__(self):
        self.calls = {"analyze": 0, "generate": 0, "price": 0, "group": 0}
        self.kind = "tops"

    async def analyze(self, photos, settings):
        from app import ai
        self.calls["analyze"] += 1
        hi = lambda v, e="tag": ai.Attr(value=v, confidence="high", evidence=e)  # noqa: E731
        unknown = ai.Attr(value=None, confidence="unknown", evidence="not visible")
        return ai.ItemAnalysis(
            short_name="Harley Davidson Denton TX Long Sleeve", is_clothing=self.kind != "non_clothing",
            measurement_kind=self.kind, suggested_measurement_fields=[],
            item_type=hi("Long Sleeve T-Shirt"), brand=hi("Harley Davidson"), product_name=hi("Denton County Texas"),
            model=unknown, tagged_size=hi("XL"), color=hi("Blue"), material=unknown,
            condition=hi("Faded, no holes"), era=ai.Attr(value="2000s", confidence="low", evidence="tag style"),
            gender=hi("Men"), style=hi("Biker"), rarity=unknown, country_of_manufacture=unknown,
            vintage_characteristics=["faded wash"], graphics=["eagle back graphic"], tag_details=["XL tag"],
            manufacturing_details=[], flaws=[], tape_measurements=[], questions=[], cover_photo_index=0)

    async def generate(self, record, settings, style):
        from app import ai
        self.calls["generate"] += 1
        return ai.ListingDrafts(
            ebay=ai.EbayDraft(
                title="Vintage Y2K Harley Davidson Denton County Texas Eagle Long Sleeve T-Shirt Blue Mens XL Biker Tee",
                description="This Harley Davidson long sleeve features a faded blue wash and a large eagle back graphic.",
                condition="pre_owned_good", condition_note=None, category_query="mens graphic t-shirt",
                aspects=[ai.Aspect(name="Brand", value="Harley Davidson"), ai.Aspect(name="Size", value="XL")]),
            depop=ai.DepopDraft(
                title="Vintage Y2K Harley Davidson Denton County Texas Blue Long Sleeve Shirt XL",
                paragraph="Vintage Harley Davidson long sleeve with a faded blue wash. Tagged XL. \U0001F525",
                hashtags=["HarleyDavidson", "#Vintage", "Y2K", "Biker", "Faded"], department="menswear",
                product_type="T-shirts", condition="used_good", colour=["blue"], style=["biker"], age=["y2k"],
                source=["vintage"]))

    async def estimate_price(self, record, settings):
        from app import ai
        self.calls["price"] += 1
        return ai.PriceEstimate(low=30, typical=45, high=65, confidence="medium", reasoning="Typical for the brand.",
                                search_query="harley davidson denton texas long sleeve")

    async def group(self, photos, settings):
        from app import ai
        self.calls["group"] += 1
        half = max(len(photos) // 2, 1)
        return ai.PhotoGrouping(groups=[ai.PhotoGroup(photo_indexes=list(range(half)), label="Item A"),
                                        ai.PhotoGroup(photo_indexes=list(range(half, len(photos))), label="Item B")],
                                unsure_photo_indexes=[])


class Markets:
    """Simulated eBay and Depop HTTP APIs. Records every request and can be told to fail."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.bodies: dict[str, dict] = {}
        self.ebay_offers: dict[str, dict] = {}
        self.ebay_orders: list[dict] = []
        self.depop_orders: list[dict] = []
        self.fail: dict[str, int] = {}  # path fragment -> HTTP status to return
        self.next_listing = 1100

    def count(self, method: str, fragment: str) -> int:
        return sum(1 for m, p in self.calls if m == method and fragment in p)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.calls.append((method, path))
        if request.content and request.headers.get("content-type", "").startswith("application/json"):
            self.bodies[f"{method} {path}"] = json.loads(request.content)
        for fragment, status in self.fail.items():
            if fragment in path:
                return httpx.Response(status, json={"errors": [{"message": "simulated failure"}]})
        j = lambda data, status=200: httpx.Response(status, json=data)  # noqa: E731
        # ---- eBay
        if path == "/identity/v1/oauth2/token":
            return j({"access_token": "tok", "refresh_token": "ref", "expires_in": 7200})
        if path.endswith("get_default_category_tree_id"):
            return j({"categoryTreeId": "0"})
        if path.endswith("get_category_suggestions"):
            return j({"categorySuggestions": [{"category": {"categoryId": "15687", "categoryName": "T-Shirts"},
                                               "categoryTreeNodeAncestors": [{"categoryName": "Men"}]}]})
        if path.endswith("get_item_aspects_for_category"):
            return j({"aspects": [{"localizedAspectName": "Brand", "aspectConstraint": {"aspectRequired": True}},
                                  {"localizedAspectName": "Theme", "aspectConstraint": {"aspectRequired": False}}]})
        if path.endswith("get_item_condition_policies"):
            return j({"itemConditionPolicies": [{"itemConditions": [{"conditionId": "1000"}, {"conditionId": "3000"}]}]})
        if "/sell/inventory/v1/inventory_item/" in path:
            return httpx.Response(204)
        if path.endswith("_policy"):
            kind = path.rsplit("/", 1)[1].split("_")[0]
            return j({f"{kind}Policies": [{f"{kind}PolicyId": f"{kind}-1", "name": "Default"}]})
        if path == "/sell/inventory/v1/location":
            return j({"locations": [{"merchantLocationKey": "home"}]})
        if path == "/sell/inventory/v1/offer" and method == "GET":
            sku = request.url.params.get("sku")
            return j({"offers": [self.ebay_offers[sku]]}) if sku in self.ebay_offers else j({"errors": []}, 404)
        if path == "/sell/inventory/v1/offer" and method == "POST":
            body = json.loads(request.content)
            offer = {"offerId": f"OFF-{body['sku']}", "status": "UNPUBLISHED"}
            self.ebay_offers[body["sku"]] = offer
            return j({"offerId": offer["offerId"]}, 201)
        if path.endswith("/publish"):
            offer = next(o for o in self.ebay_offers.values() if o["offerId"] in path)
            self.next_listing += 1
            offer.update(status="PUBLISHED", listing={"listingId": str(self.next_listing)})
            return j({"listingId": str(self.next_listing)})
        if path.endswith("/withdraw"):
            return j({})
        if "/sell/inventory/v1/offer/" in path:
            return j({"status": "PUBLISHED"}) if method == "GET" else httpx.Response(204)
        if path == "/sell/fulfillment/v1/order":
            return j({"orders": self.ebay_orders})
        if path.endswith("/item_summary/search"):
            return j({"itemSummaries": [
                {"title": f"Harley Davidson Denton Texas long sleeve {i}", "price": {"value": str(40 + i * 10), "currency": "USD"},
                 "itemWebUrl": f"https://www.ebay.com/itm/{i}"} for i in range(4)]})
        # ---- Depop
        if path.startswith("/api/v1/products/by-sku/") and path.endswith("/mark-as-sold/"):
            return httpx.Response(200)
        if path.startswith("/api/v1/products/by-sku/") and method == "PUT":
            sku = path.split("/")[5]
            return j({"product_id": 55, "slug": f"item-{sku.lower()}", "sku": sku})
        if path.startswith("/api/v1/products/by-sku/"):
            return httpx.Response(204)
        if path == "/api/v1/orders/":
            return j({"meta": {"has_more": False}, "data": self.depop_orders})
        if path == "/api/v1/pricing/inspiration/":
            return j({"price_prediction": {"lower_bound": "28.00", "balanced": "38.00", "upper_bound": "52.00"},
                      "similar_sold_items": [{"sold_price_amount": "40.00", "sold_price_currency": "USD",
                                              "brand_name": "Harley Davidson", "condition": "used_good"}]})
        if path == "/api/v1/webhooks/":
            return j({"webhook_id": "wh-1", "secret": "whsec"}, 201)
        return httpx.Response(404, json={"errors": [{"message": f"unmocked {method} {path}"}]})


TAXONOMY = {
    "department": [{"id": "menswear"}],
    "group": [{"id": "tops", "department": ["menswear"], "product_types": [
        {"id": "tshirts", "status": "active", "name_i18n": {"en-US": "T-shirts"}}]}],
    "category_size_mapping": [{"department": "menswear", "group": "tops", "product_type": "tshirts",
                               "size_set_by_region": {"US": 52, "GB": 53}}],
    "size_sets": [{"id": 52, "sizes": [{"id": 9, "name_i18n": {"en-US": "L"}}, {"id": 10, "name_i18n": {"en-US": "XL"}}]}],
}


def jpeg(color=(30, 60, 200), size=(640, 480), stripe: int | None = None) -> bytes:
    img = Image.new("RGB", size, color)
    if stripe is not None:  # make photos visually distinct so they are not flagged as duplicates
        for x in range(stripe * 40, stripe * 40 + 120):
            for y in range(size[1]):
                img.putpixel((x % size[0], y), (255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def env(tmp_path, monkeypatch):
    for key, value in {
        "APP_API_TOKEN": TOKEN, "DATA_DIR": str(tmp_path), "PUBLIC_BASE_URL": "https://example.test",
        "RUN_BACKGROUND_SYNC": "false", "ANTHROPIC_API_KEY": "unused-in-tests",
        "EBAY_CLIENT_ID": "", "EBAY_CLIENT_SECRET": "", "EBAY_RUNAME": "", "DEPOP_API_KEY": "",
        "DEPOP_CLIENT_ID": "", "DEPOP_CLIENT_SECRET": "", "APNS_KEY_ID": "", "ENCRYPTION_KEY": "",
        "EBAY_INSIGHTS_ENABLED": "false", "EBAY_VERIFICATION_TOKEN": "",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(tmp_path)  # so a developer's real .env is never picked up
    from app import ai, config, db, push
    from app.marketplaces import base
    config.reset_config()
    db.close()
    fake_ai, markets = FakeAI(), Markets()
    ai.set_provider(fake_ai)
    base.set_transport(httpx.MockTransport(markets.handler))
    push.sent_log.clear()
    yield {"ai": fake_ai, "markets": markets, "monkeypatch": monkeypatch}
    ai.set_provider(None)
    base.set_transport(None)
    db.close()
    config.reset_config()


@pytest.fixture
def client(env):
    from app.main import app
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        c.env = env
        yield c


def connect_ebay(env):
    from app import config, db
    for k, v in {"EBAY_CLIENT_ID": "id", "EBAY_CLIENT_SECRET": "secret", "EBAY_RUNAME": "ru"}.items():
        env["monkeypatch"].setenv(k, v)
    config.reset_config()
    db.account_set("ebay", {"access_token": "tok", "refresh_token": "ref", "expires_at": time.time() + 3600})


def connect_depop(env):
    from app import config, marketplaces, prefs
    env["monkeypatch"].setenv("DEPOP_API_KEY", "pak_test")
    config.reset_config()
    marketplaces.depop().set_taxonomy(TAXONOMY)
    prefs.update({"depop": {"address_id": 123, "parcel_size_id": "SMALL"}, "postal_code": "76201", "state": "TX"})


def make_item(client, n_photos=2, measurements=True, generate=True) -> dict:
    files = [("files", (f"p{i}.jpg", jpeg(stripe=i), "image/jpeg")) for i in range(n_photos)]
    photos = client.post("/v1/photos", files=files).json()["photos"]
    item = client.post("/v1/items", json={"photo_ids": [p["id"] for p in photos]}).json()
    item = client.post(f"/v1/items/{item['id']}/analyze").json()
    if measurements:
        item = client.put(f"/v1/items/{item['id']}/measurements", json={
            "values": [{"name": "Pit to Pit", "value": 24}, {"name": "Length", "value": "29.5"}]}).json()
    if generate:
        item = client.post(f"/v1/items/{item['id']}/generate").json()
    return item
