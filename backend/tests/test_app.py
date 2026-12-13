from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time

import pytest

from conftest import TOKEN, connect_depop, connect_ebay, jpeg, make_item


# --- formatting and measurements ---------------------------------------------------------

def test_measurement_number_formatting():
    from app import measurements as m
    assert m.format_value(24) == '24"'
    assert m.format_value(22.5) == '22.5"'
    assert m.format_value(21.25) == '21.25"'
    assert m.format_value(57.0, "cm") == "57 cm"
    assert m.lines({"skipped": False, "unit": "in", "values": [{"name": "Pit to Pit", "value": 24.0}]}) == ['Pit to Pit: 24"']
    assert m.lines({"skipped": True, "unit": "in", "values": []}) == []


def test_measurement_validation():
    from app import measurements as m
    ok = m.normalize({"values": [{"name": "Waist", "value": "32,5"}, {"name": "Rise", "value": ""}]})
    assert ok == {"skipped": False, "unit": "in", "values": [{"name": "Waist", "value": 32.5}]}
    assert m.normalize({"skipped": True})["skipped"] is True
    for bad in ("abc", -1, 0, 9999, "nan"):
        with pytest.raises(m.MeasurementError):
            m.normalize({"values": [{"name": "Waist", "value": bad}]})


def test_templates_match_item_type():
    from app import measurements as m
    assert [f["name"] for f in m.template_for("tops")] == ["Pit to Pit", "Length", "Sleeve Length"]
    assert [f["name"] for f in m.template_for("bottoms") if f["required"]] == ["Waist", "Inseam", "Leg Opening"]
    assert m.template_for("non_clothing") == []
    assert [f["name"] for f in m.template_for("other_clothing", ["Shoulder", "shoulder", "Hem"])] == ["Shoulder", "Hem"]


def test_depop_layout_matches_spec_example():
    from app import formatting as f
    meas = {"skipped": False, "unit": "in", "values": [{"name": "Pit to Pit", "value": 24}, {"name": "Length", "value": 29}]}
    text = f.depop_description(
        "Vintage Y2K Harley Davidson Denton County Texas Blue Long Sleeve Shirt XL",
        "Vintage Harley Davidson long sleeve featuring a faded blue wash. Tagged XL with a perfectly worn vintage look.",
        ["HarleyDavidson", "Vintage", "Y2K", "Biker", "Faded"], meas)
    assert text == (
        "Vintage Y2K Harley Davidson Denton County Texas Blue Long Sleeve Shirt XL\n"
        'Pit to Pit: 24"\nLength: 29"\n\n'
        "Vintage Harley Davidson long sleeve featuring a faded blue wash. Tagged XL with a perfectly worn vintage look.\n\n"
        "#HarleyDavidson #Vintage #Y2K #Biker #Faded")
    skipped = f.depop_description("Title", "Body.", ["a", "b", "c", "d", "e"], {"skipped": True, "values": []})
    assert skipped == "Title\n\nBody.\n\n#a #b #c #d #e"


def test_depop_limits_and_cleanup():
    from app import formatting as f
    text = f.depop_description("Title", "Great tee \U0001F525 email me at a@b.com #extra. " + "Long sentence here. " * 80,
                               ["one", "#one", "two", "three", "four", "five", "six"], None)
    assert len(text) <= 1000
    assert "\U0001F525" not in text and "a@b.com" not in text and "#extra" not in text
    assert text.endswith("#one #two #three #four #five")


def test_ebay_title_and_description():
    from app import formatting as f
    long = "Vintage 90s Harley Davidson Motorcycles Eagle Graphic Long Sleeve T-Shirt Faded Blue Mens Extra Large Biker"
    title = f.ebay_title(long)
    assert len(title) <= 80 and long.startswith(title) and not title.endswith(" ")
    assert f.ebay_title("Short title") == "Short title"
    meas = {"skipped": False, "unit": "in", "values": [{"name": "Pit to Pit", "value": 21}, {"name": "Length", "value": 27}]}
    desc = f.ebay_description("Nice shirt.\n\nMeasurements:\nPit to Pit: 99\"", meas)
    assert desc == 'Nice shirt.\n\nMeasurements:\nPit to Pit: 21"\nLength: 27"'  # model-written numbers are discarded
    assert f.ebay_description("Nice shirt.", {"skipped": True, "values": []}) == "Nice shirt."
    assert "<br>" in f.ebay_description_html(desc)


# --- auth and photos ----------------------------------------------------------------------------

def test_auth_required(client):
    from fastapi.testclient import TestClient
    from app.main import app
    anon = TestClient(app)
    assert anon.get("/v1/items").status_code == 401
    assert anon.get("/v1/items", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert anon.get("/health").status_code == 200
    assert client.get("/v1/items").status_code == 200


def test_upload_rejects_non_images_and_flags_duplicates(client):
    same = jpeg(stripe=1)
    r = client.post("/v1/photos", files=[("files", ("a.jpg", same, "image/jpeg")), ("files", ("b.jpg", same, "image/jpeg")),
                                         ("files", ("c.jpg", jpeg(stripe=5), "image/jpeg"))])
    data = r.json()
    assert len(data["photos"]) == 3 and len(data["duplicates"]) == 1 and len(data["duplicates"][0]) == 2
    assert client.post("/v1/photos", files=[("files", ("x.jpg", b"not an image", "image/jpeg"))]).status_code == 400
    # Marketplaces fetch photos through an unguessable public URL.
    path = data["photos"][0]["url"].replace("https://example.test", "")
    assert client.get(path).headers["content-type"] == "image/jpeg"
    assert client.get("/public/img/guess.jpg").status_code == 404


# --- main workflow -------------------------------------------------------------------------------

def test_full_listing_workflow(client):
    item = make_item(client, generate=False, measurements=False)
    assert item["status"] == "draft" and item["kind"] == "tops" and item["brand"] == "Harley Davidson"
    assert [f["name"] for f in item["template"]] == ["Pit to Pit", "Length", "Sleeve Length"]
    assert item["analysis"]["attributes"]["material"]["value"] is None  # unknown stays unknown
    assert any(q["field"] == "era" for q in item["analysis"]["questions"])  # low confidence becomes a question

    item = client.put(f"/v1/items/{item['id']}/measurements",
                      json={"values": [{"name": "Pit to Pit", "value": 24}, {"name": "Length", "value": 29.5}]}).json()
    item = client.post(f"/v1/items/{item['id']}/generate").json()
    assert item["status"] == "ready"
    eb, dp = item["rendered"]["ebay"], item["rendered"]["depop"]
    assert len(eb["title"]) <= 80
    assert eb["description"].endswith('Measurements:\nPit to Pit: 24"\nLength: 29.5"')
    assert dp["description"].split("\n")[1:3] == ['Pit to Pit: 24"', 'Length: 29.5"']
    assert dp["description"].endswith("#HarleyDavidson #Vintage #Y2K #Biker #Faded")
    assert "\U0001F525" not in dp["description"]
    assert item["problems"] == {"ebay": [], "depop": []}
    # No marketplace keys: price falls back to the AI estimate and says so.
    assert item["pricing"]["basis"] == "ai_estimate" and item["pricing"]["recommended"]["ebay"]["verified"] is False
    assert item["ebay"]["price"] == 45 and item["pricing"]["sold_comps"] == []

    # Skipping measurements removes the block from both listings.
    item = client.put(f"/v1/items/{item['id']}/measurements", json={"skipped": True}).json()
    assert "Measurements" not in item["rendered"]["ebay"]["description"]
    assert item["rendered"]["depop"]["description"].split("\n")[1] == ""


def test_ai_results_are_cached(client):
    item = make_item(client)
    calls = dict(client.env["ai"].calls)
    client.post(f"/v1/items/{item['id']}/analyze")
    client.post(f"/v1/items/{item['id']}/generate")
    assert client.env["ai"].calls == calls  # no repeat AI spend
    client.post(f"/v1/items/{item['id']}/generate", json={"force": True})
    assert client.env["ai"].calls["generate"] == calls["generate"] + 1


def test_edits_corrections_and_validation(client):
    item = make_item(client)
    r = client.patch(f"/v1/items/{item['id']}", json={
        "ebay": {"title": "X" * 90, "price": 60}, "depop": {"hashtags": ["a", "b"]},
        "attributes": {"era": "1990s", "material": "Cotton"}, "purchase_cost": 5, "storage_location": "Bin 3"}).json()
    assert any("80" in p for p in r["problems"]["ebay"])
    assert any("exactly 5" in p for p in r["problems"]["depop"])
    assert r["analysis"]["attributes"]["era"] == {"value": "1990s", "confidence": "confirmed", "evidence": "Entered by you"}
    assert not any(q["field"] == "era" for q in r["analysis"]["questions"])
    assert r["storage_location"] == "Bin 3" and r["profit"]["estimated"] is True
    assert client.get("/v1/items", params={"q": "Bin 3"}).json()["items"][0]["id"] == item["id"]
    assert client.get("/v1/items", params={"status": "sold"}).json()["items"] == []


def test_manual_workflow_when_api_not_approved(client):
    item = make_item(client)
    res = client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay", "depop"]}).json()
    assert all(r["manual"] and not r["ok"] for r in res["results"])
    assert "business@depop.com" in res["results"][1]["error"]
    assert res["item"]["listings"] == []  # nothing is recorded as listed
    after = client.post(f"/v1/items/{item['id']}/manual-listed", json={"marketplace": "depop", "url": "https://depop.com/p/1"}).json()
    assert after["status"] == "active" and after["listings"][0]["mode"] == "manual"
    status = {i["marketplace"]: i for i in client.get("/v1/integrations").json()["integrations"]}
    assert status["depop"]["mode"] == "manual" and status["ebay"]["connected"] is False


# --- publishing ------------------------------------------------------------------------------------

def test_crosslist_publishes_once_per_marketplace(client):
    connect_ebay(client.env)
    connect_depop(client.env)
    m = client.env["markets"]
    item = make_item(client)
    assert item["ebay"]["category_id"] == "15687" and item["depop"]["size_id"] == 10
    assert item["pricing"]["recommended"]["depop"]["basis"] == "depop_prediction"
    assert all(c["url"].startswith("https://www.ebay.com/itm/") for c in item["pricing"]["active_comps"])

    res = client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay", "depop"]}).json()
    assert [r["ok"] for r in res["results"]] == [True, True]
    assert res["item"]["status"] == "active" and res["item"]["listed_at"]
    sku = item["sku"]
    body = m.bodies[f"PUT /api/v1/products/by-sku/{sku}/"]
    assert body["size_set_id"] == 52 and body["size_id"] == 10 and body["brand_name"] == "Harley Davidson"
    assert body["description"].count("#") == 5 and len(body["pictures"]) == 2
    assert body["depop_shipping"]["address_id"] == 123
    inv = m.bodies[f"PUT /sell/inventory/v1/inventory_item/{sku}"]
    assert len(inv["product"]["title"]) <= 80 and inv["condition"] == "USED_EXCELLENT"
    assert inv["product"]["imageUrls"][0].startswith("https://example.test/public/img/")

    # Tapping Crosslist again must not create second listings.
    again = client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay", "depop"]}).json()
    assert all(r["already_listed"] for r in again["results"])
    assert m.count("POST", "/publish") == 1 and m.count("PUT", "/api/v1/products/by-sku/") == 1


def test_concurrent_publish_is_single_flight(client):
    connect_ebay(client.env)
    item = make_item(client)
    from app import publish

    async def race():
        return await asyncio.gather(*(publish.publish_one(item["id"], "ebay") for _ in range(5)))

    results = asyncio.run(race())
    assert sum(1 for r in results if r["ok"] and not r["already_listed"]) == 1
    assert client.env["markets"].calls.count(("POST", "/sell/inventory/v1/offer")) == 1
    assert client.env["markets"].count("POST", "/publish") == 1


def test_partial_failure_then_retry_does_not_duplicate(client):
    connect_ebay(client.env)
    connect_depop(client.env)
    m = client.env["markets"]
    item = make_item(client)
    m.fail["/api/v1/products/by-sku/"] = 422
    res = client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay", "depop"]}).json()
    by = {r["marketplace"]: r for r in res["results"]}
    assert by["ebay"]["ok"] and not by["depop"]["ok"] and "simulated failure" in by["depop"]["error"]
    assert res["item"]["status"] == "active"
    m.fail.clear()
    retry = client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay", "depop"]}).json()
    by = {r["marketplace"]: r for r in retry["results"]}
    assert by["ebay"]["already_listed"] and by["depop"]["ok"]
    assert m.count("POST", "/publish") == 1  # eBay was not published a second time


def test_ebay_missing_required_aspect_is_explained(client):
    connect_ebay(client.env)
    item = make_item(client)
    client.patch(f"/v1/items/{item['id']}", json={"ebay": {"aspects": {"Size": "XL"}}})
    res = client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay"]}).json()
    assert not res["results"][0]["ok"] and "Brand" in res["results"][0]["error"]
    assert res["item"]["status"] == "failed"


# --- sold detection -----------------------------------------------------------------------------------

def _listed_item(client):
    connect_ebay(client.env)
    connect_depop(client.env)
    item = make_item(client)
    client.patch(f"/v1/items/{item['id']}", json={"purchase_cost": 8})
    client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay", "depop"]})
    return item


def _ebay_order(item, order_id="ORD-1"):
    return {"orderId": order_id, "creationDate": "2026-12-10T10:00:00.000Z", "totalMarketplaceFee": {"value": "6.50"},
            "lineItems": [{"sku": item["sku"], "legacyItemId": "1101", "lineItemCost": {"value": "48.00"}}]}


def test_ebay_sale_removes_depop_listing(client):
    from app import push
    item = _listed_item(client)
    m = client.env["markets"]
    m.ebay_orders.append(_ebay_order(item))
    client.post("/v1/sync")
    client.post("/v1/sync")  # the same order seen again must be a no-op
    after = client.get(f"/v1/items/{item['id']}").json()
    states = {l["marketplace"]: l["state"] for l in after["listings"]}
    assert after["status"] == "sold" and states == {"ebay": "sold", "depop": "ended"}
    assert m.count("POST", "/mark-as-sold/") == 1
    assert after["sold_price"] == 48 and after["fees"] == 6.5 and after["fees_confirmed"] is True
    assert after["profit"] == {"amount": 33.5, "estimated": False, "fees": 6.5, "shipping": 0.0, "cost": 8.0}
    titles = [n["title"] for n in push.sent_log]
    assert titles == ["Sold on eBay", "Removed from Depop"]


def test_depop_sale_via_webhook_withdraws_ebay_offer(client):
    from app import db
    item = _listed_item(client)
    acct = {"webhook_secret": "whsec"}
    db.account_set("depop", acct)
    body = json.dumps({"id": "e1", "event_type": "v1:order.new", "created_at": "2026-12-10T00:00:00Z", "data": {
        "purchase_id": "P-9", "status": "SHIPPING_PENDING", "fee_amount": "2.00", "created_at": "2026-12-10T00:00:00Z",
        "line_items": [{"sku": item["sku"], "product_id": 55, "sold_price": "40.00"}]}}).encode()
    ts = str(int(time.time()))
    sig = hmac.new(b"whsec", ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    bad = client.post("/webhooks/depop", content=body, headers={"X-Depop-Timestamp": ts, "X-Depop-Signature": "0" * 64})
    assert bad.status_code == 401
    old = str(int(time.time()) - 3600)
    old_sig = hmac.new(b"whsec", old.encode() + b"." + body, hashlib.sha256).hexdigest()
    assert client.post("/webhooks/depop", content=body, headers={"X-Depop-Timestamp": old, "X-Depop-Signature": old_sig}).status_code == 401
    ok = client.post("/webhooks/depop", content=body, headers={"X-Depop-Timestamp": ts, "X-Depop-Signature": sig})
    assert ok.status_code == 200
    after = client.get(f"/v1/items/{item['id']}").json()
    states = {l["marketplace"]: l["state"] for l in after["listings"]}
    assert states == {"ebay": "ended", "depop": "sold"} and after["sold_platform"] == "depop"
    assert client.env["markets"].count("POST", "/withdraw") == 1


def test_failed_removal_alerts_and_retries(client):
    from app import db, push
    item = _listed_item(client)
    m = client.env["markets"]
    m.fail["/mark-as-sold/"] = 500
    m.ebay_orders.append(_ebay_order(item))
    client.post("/v1/sync")
    after = client.get(f"/v1/items/{item['id']}").json()
    depop = next(l for l in after["listings"] if l["marketplace"] == "depop")
    assert depop["state"] == "delist_failed" and after["status"] == "sold"
    alert = next(n for n in push.sent_log if n["urgent"])
    assert "still live on Depop" in alert["body"]
    assert client.get("/v1/dashboard").json()["needs_attention"][0]["marketplace"] == "depop"
    # Marketplace recovers; the next sync pass (after the backoff) finishes the job.
    m.fail.clear()
    db.x("UPDATE listings SET next_retry_at=? WHERE state='delist_failed'", ("2000-01-01T00:00:00Z",))
    client.post("/v1/sync")
    after = client.get(f"/v1/items/{item['id']}").json()
    assert next(l for l in after["listings"] if l["marketplace"] == "depop")["state"] == "ended"


def test_manual_listing_gets_removal_alert(client):
    from app import push
    connect_ebay(client.env)
    item = make_item(client)
    client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay"]})
    client.post(f"/v1/items/{item['id']}/manual-listed", json={"marketplace": "depop"})
    client.env["markets"].ebay_orders.append(_ebay_order(item))
    client.post("/v1/sync")
    assert any(n["urgent"] and n["title"] == "Remove from Depop now" for n in push.sent_log)
    done = client.post(f"/v1/items/{item['id']}/unlist", json={"marketplaces": ["depop"]}).json()
    assert done["results"][0]["state"] == "ended"


def test_scheduled_listing_publishes_once(client):
    connect_ebay(client.env)
    item = make_item(client)
    client.patch(f"/v1/items/{item['id']}", json={"scheduled_at": "2020-01-01T00:00:00Z", "scheduled_marketplaces": ["ebay"]})
    client.post("/v1/sync")
    client.post("/v1/sync")
    after = client.get(f"/v1/items/{item['id']}").json()
    assert after["status"] == "active" and after["scheduled_at"] is None
    assert client.env["markets"].count("POST", "/publish") == 1


# --- inventory, bulk, dashboard, settings ------------------------------------------------------------------

def test_duplicate_delete_and_bulk(client):
    connect_ebay(client.env)
    item = make_item(client)
    copy = client.post(f"/v1/items/{item['id']}/duplicate").json()
    assert copy["sku"] != item["sku"] and copy["listings"] == [] and len(copy["photos"]) == 2
    assert copy["rendered"]["ebay"]["title"] == item["rendered"]["ebay"]["title"]
    client.post(f"/v1/items/{item['id']}/publish", json={"marketplaces": ["ebay"]})
    assert client.delete(f"/v1/items/{item['id']}").status_code == 400  # live listings block deletion
    assert client.delete(f"/v1/items/{copy['id']}").status_code == 200

    files = [("files", (f"b{i}.jpg", jpeg(color=(i * 40, 90, 20), stripe=i), "image/jpeg")) for i in range(4)]
    photos = client.post("/v1/photos", files=files).json()["photos"]
    groups = client.post("/v1/bulk/group", json={"photo_ids": [p["id"] for p in photos]}).json()
    assert [len(g["photo_ids"]) for g in groups["groups"]] == [2, 2]
    created = client.post("/v1/bulk/items", json={"groups": [g["photo_ids"] for g in groups["groups"]]}).json()["items"]
    ids = [i["id"] for i in created]
    assert len(set(i["sku"] for i in created)) == 2 and all(i["analysis"] for i in created)
    for i in ids:
        client.put(f"/v1/items/{i}/measurements", json={"skipped": True})
    client.post("/v1/bulk/generate", json={"item_ids": ids, "marketplaces": ["ebay"]})
    out = client.post("/v1/bulk/publish", json={"item_ids": ids, "marketplaces": ["ebay"]}).json()["results"]
    assert all(r["results"][0]["ok"] for r in out)


def test_dashboard_separates_confirmed_and_estimated_profit(client):
    a, b = make_item(client), make_item(client)
    client.patch(f"/v1/items/{a['id']}", json={"purchase_cost": 10})
    client.post(f"/v1/items/{a['id']}/mark-sold", json={"marketplace": "ebay", "price": 50, "fees": 7, "shipping": 5})
    client.post(f"/v1/items/{b['id']}/mark-sold", json={"marketplace": "depop", "price": 40})
    d = client.get("/v1/dashboard").json()
    assert d["revenue"] == 90 and d["sold_count"] == 2 and d["average_sale_price"] == 45
    assert d["net_profit_confirmed"] == 28.0  # 50 - 7 - 5 - 10
    assert d["net_profit_estimated"] == round(40 - (40 * 0.033 + 0.45), 2)
    assert {p["marketplace"] for p in d["by_platform"]} == {"ebay", "depop"}
    assert d["top_brands"][0] == {"brand": "Harley Davidson", "sales": 2, "revenue": 90.0}
    assert client.get("/v1/dashboard", params={"from": "2099-01-01T00:00:00Z"}).json()["sold_count"] == 0


def test_settings_roundtrip_and_validation(client):
    s = client.put("/v1/settings", json={"measurement_unit": "cm", "ebay": {"best_offer_enabled": True},
                                         "not_a_setting": 1}).json()["settings"]
    assert s["measurement_unit"] == "cm" and s["ebay"]["best_offer_enabled"] and "not_a_setting" not in s
    assert s["depop"]["shipping_provider_id"] == "USPS"  # untouched defaults survive a partial update
    assert client.put("/v1/settings", json={"ai_model": "gpt-9"}).status_code == 400


def test_tokens_are_encrypted_at_rest(client):
    from app import db
    db.account_set("ebay", {"access_token": "super-secret-token", "refresh_token": "r", "expires_at": 0})
    raw = db.one("SELECT data FROM accounts WHERE marketplace='ebay'")["data"]
    assert b"super-secret-token" not in bytes(raw)
    assert db.account_get("ebay")["access_token"] == "super-secret-token"


def test_ebay_account_deletion_challenge(client):
    client.env["monkeypatch"].setenv("EBAY_VERIFICATION_TOKEN", "v" * 40)
    from app import config
    config.reset_config()
    r = client.get("/webhooks/ebay/account-deletion", params={"challenge_code": "abc"}).json()
    expected = hashlib.sha256(("abc" + "v" * 40 + "https://example.test/webhooks/ebay/account-deletion").encode()).hexdigest()
    assert r["challengeResponse"] == expected


# --- AI provider selection and the ChatGPT request shape ---------------------------------------------------

def test_chatgpt_is_default_and_claude_is_selectable(env):
    from app import ai, config, prefs
    ai.set_provider(None)
    assert prefs.get()["ai_model"] == "gpt-6.2-sol"
    with pytest.raises(ai.AIError, match="OPENAI_API_KEY"):
        ai.provider()
    env["monkeypatch"].setenv("OPENAI_API_KEY", "sk-test")
    config.reset_config()
    assert isinstance(ai.provider(), ai.OpenAIProvider)
    prefs.update({"ai_model": "claude-sonnet-5-5"})
    assert isinstance(ai.provider(), ai.ClaudeProvider)


def test_chatgpt_request_and_structured_schema(env, client):
    """Run a real analysis through the OpenAI SDK against a local stand-in for the API."""
    import httpx
    import openai
    from openai.lib._pydantic import to_strict_json_schema
    from app import ai, config, images, prefs

    for model in (ai.ItemAnalysis, ai.ListingDrafts, ai.PriceEstimate, ai.PhotoGrouping):
        to_strict_json_schema(model)  # raises if a schema is not valid for strict structured outputs

    seen = {}
    answer = asyncio.run(env["ai"].analyze([], {})).model_dump_json()

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"], seen["body"] = request.url.path, json.loads(request.content)
        return httpx.Response(200, json={
            "id": "resp_1", "object": "response", "created_at": 0, "status": "completed", "model": "gpt-6.2-sol",
            "output": [{"id": "msg_1", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": answer, "annotations": []}]}],
            "parallel_tool_calls": True, "tool_choice": "auto", "tools": []})

    env["monkeypatch"].setenv("OPENAI_API_KEY", "sk-test")
    config.reset_config()
    provider = ai.OpenAIProvider()
    provider.client = openai.AsyncOpenAI(api_key="sk-test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    photo = images.store(jpeg(stripe=2))
    result = asyncio.run(provider.analyze([photo], prefs.get()))
    assert result.brand.value == "Harley Davidson" and result.material.value is None
    body = seen["body"]
    assert seen["path"].endswith("/responses") and body["model"] == "gpt-6.2-sol" and body["store"] is False
    kinds = [p["type"] for p in body["input"][0]["content"]]
    assert kinds == ["input_text", "input_image", "input_text"]
    assert body["input"][0]["content"][1]["image_url"].startswith("data:image/jpeg;base64,")
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["strict"] is True
    assert body["reasoning"] == {"effort": "medium"} and "never estimate measurements" in body["instructions"]


# --- Sign in with ChatGPT (plan usage) ------------------------------------------------------------------------

def _sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def _plan_stream(text):
    base = {"id": "resp_1", "object": "response", "created_at": 0, "model": "gpt-6.2-sol", "output": [],
            "parallel_tool_calls": True, "tool_choice": "auto", "tools": []}
    part = {"type": "output_text", "text": text, "annotations": []}
    msg = {"id": "msg_1", "type": "message", "role": "assistant", "status": "completed", "content": [part]}
    return _sse([
        {"type": "response.created", "sequence_number": 0, "response": {**base, "status": "in_progress"}},
        {"type": "response.output_item.added", "sequence_number": 1, "output_index": 0,
         "item": {**msg, "status": "in_progress", "content": []}},
        {"type": "response.content_part.added", "sequence_number": 2, "output_index": 0, "content_index": 0,
         "item_id": "msg_1", "part": {**part, "text": ""}},
        {"type": "response.output_text.delta", "sequence_number": 3, "output_index": 0, "content_index": 0,
         "item_id": "msg_1", "delta": text, "logprobs": []},
        {"type": "response.output_text.done", "sequence_number": 4, "output_index": 0, "content_index": 0,
         "item_id": "msg_1", "text": text, "logprobs": []},
        {"type": "response.content_part.done", "sequence_number": 5, "output_index": 0, "content_index": 0,
         "item_id": "msg_1", "part": part},
        {"type": "response.output_item.done", "sequence_number": 6, "output_index": 0, "item": msg},
        {"type": "response.completed", "sequence_number": 7, "response": {**base, "status": "completed", "output": [msg]}},
    ])


SESSION = {"client_id": "oaiapp_123", "access_token": "at-old", "refresh_token": "rt-1", "id_token": "idt",
           "email": "me@example.com", "subject": "sub", "expires_in": 3600,
           "scopes": ["chatgpt.tokens.use.direct", "email", "offline_access", "openid", "profile", "resource.invoke"]}


def _plan_provider(env, reject=()):
    """Real OpenAIProvider talking to a stand-in for auth.openai.com and api.openai.com."""
    import httpx
    import openai
    from urllib.parse import parse_qs
    from app import ai
    from app.marketplaces import base
    log = {"requests": [], "refreshes": []}
    answer = asyncio.run(env["ai"].analyze([], {})).model_dump_json()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.openai.com":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            log["refreshes"].append(form)
            if form["refresh_token"] != f"rt-{len(log['refreshes'])}":
                return httpx.Response(400, json={"error": "refresh_token_reused"})
            n = len(log["refreshes"]) + 1
            return httpx.Response(200, json={"access_token": f"at-{n}", "refresh_token": f"rt-{n}", "expires_in": 3600,
                                             "scope": " ".join(SESSION["scopes"])})
        body = json.loads(request.content)
        log["requests"].append({"auth": request.headers["authorization"], "body": body})
        for field in reject:
            present = body.get("text", {}).get("format", {}).get("type") == "json_schema" if field == "text.format" else field in body
            if present:
                return httpx.Response(400, json={"error": {"code": "subscription_sharing_unsupported_capability",
                                                           "param": field, "message": "unsupported"}})
        return httpx.Response(200, content=_plan_stream(answer), headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handler)
    base.set_transport(transport)
    ai.set_provider(None)
    provider = ai.OpenAIProvider()
    provider.plan_client = openai.AsyncOpenAI(api_key="x", base_url="https://api.openai.com/v1", max_retries=0,
                                              http_client=httpx.AsyncClient(transport=transport))
    return provider, log


def test_chatgpt_plan_sign_in_and_request_shape(client):
    from app import db, images, prefs
    bad = client.post("/v1/ai/chatgpt-session", json={**SESSION, "scopes": ["openid", "email"]})
    assert bad.status_code == 400 and "plan usage was not granted" in bad.json()["detail"]
    assert client.post("/v1/ai/chatgpt-session", json={**SESSION, "client_id": "dynamic_agent_client"}).status_code == 400
    assert client.post("/v1/ai/chatgpt-session", json=SESSION).json()["signed_in"] is True
    ai_status = client.get("/v1/integrations").json()["ai"]
    assert ai_status["mode"] == "chatgpt_plan" and ai_status["email"] == "me@example.com"
    raw = bytes(db.one("SELECT data FROM accounts WHERE marketplace='chatgpt'")["data"])
    assert b"rt-1" not in raw and b"at-old" not in raw  # encrypted at rest

    provider, log = _plan_provider(client.env)
    photo = images.store(jpeg(stripe=3))
    result = asyncio.run(provider.analyze([photo], prefs.get()))
    assert result.brand.value == "Harley Davidson"
    sent = log["requests"][0]
    assert sent["auth"] == "Bearer at-old" and log["refreshes"] == []
    body = sent["body"]
    assert body["stream"] is True and body["store"] is False and isinstance(body["input"], list)
    for forbidden in ("max_output_tokens", "temperature", "top_p", "metadata", "user", "previous_response_id"):
        assert forbidden not in body
    assert [p["type"] for p in body["input"][0]["content"]] == ["input_text", "input_image", "input_text"]
    assert all(m.get("role") != "system" for m in body["input"])


def test_chatgpt_plan_token_refresh_rotates_and_expiry_is_reported(client):
    from app import ai, chatgpt_auth, db, prefs
    client.post("/v1/ai/chatgpt-session", json=SESSION)
    provider, log = _plan_provider(client.env)
    s = db.account_get("chatgpt")
    s["expires_at"] = 0
    db.account_set("chatgpt", s)
    asyncio.run(provider.analyze([], prefs.get()))
    assert log["refreshes"][0] == {"grant_type": "refresh_token", "client_id": "oaiapp_123", "refresh_token": "rt-1",
                                   "resource": "https://api.openai.com/v1"}
    assert log["requests"][0]["auth"] == "Bearer at-2" and db.account_get("chatgpt")["refresh_token"] == "rt-2"
    # A dead refresh token asks the user to sign in again instead of failing mysteriously.
    s = db.account_get("chatgpt")
    s.update(expires_at=0, refresh_token="stale")
    db.account_set("chatgpt", s)
    with pytest.raises(ai.AIError, match="sign-in has expired"):
        asyncio.run(provider.analyze([], prefs.get()))
    assert chatgpt_auth.status()["needs_sign_in"] is True
    assert client.delete("/v1/ai/chatgpt-session").status_code == 200
    assert client.get("/v1/integrations").json()["ai"]["mode"] == "none"


def test_chatgpt_plan_falls_back_when_schema_or_reasoning_is_rejected(client):
    from app import prefs
    client.post("/v1/ai/chatgpt-session", json=SESSION)
    provider, log = _plan_provider(client.env, reject=("text.format", "reasoning"))
    result = asyncio.run(provider.analyze([], prefs.get()))
    assert result.tagged_size.value == "XL"
    final = log["requests"][-1]["body"]
    assert "reasoning" not in final and "JSON Schema" in final["instructions"]
    assert final.get("text", {}).get("format", {}).get("type") != "json_schema"


def test_signin_helper_builds_the_documented_authorize_request():
    import importlib.util
    import pathlib
    from urllib.parse import parse_qs, urlparse
    spec = importlib.util.spec_from_file_location("signin", pathlib.Path(__file__).parents[1] / "tools" / "chatgpt_signin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    verifier, challenge = mod.pkce()
    first = urlparse(mod.build_authorize_url(client_id=None, host_id="urn:uuid:h", redirect_uri="http://127.0.0.1:1455/auth/callback",
                                             state="s", nonce="n", challenge=challenge, login_hint=None))
    q = {k: v[0] for k, v in parse_qs(first.query).items()}
    assert first.geturl().startswith("https://auth.openai.com/api/accounts/authorize?")
    assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Max Crosslist"
    assert q["scope"] == "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
    assert q["resource"] == "https://api.openai.com/v1" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == "http://127.0.0.1:1455/auth/callback" and q["ext_agent_host_id"] == "urn:uuid:h"
    again = parse_qs(urlparse(mod.build_authorize_url(client_id="oaiapp_1", host_id="urn:uuid:h", redirect_uri="http://127.0.0.1:9/auth/callback",
                                                      state="s", nonce="n", challenge=challenge, login_hint="me@example.com")).query)
    assert again["client_id"] == ["oaiapp_1"] and "agent_name_hint" not in again and again["login_hint"] == ["me@example.com"]
