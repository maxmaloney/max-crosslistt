"""eBay adapter: official REST APIs only (Sell Inventory, Account, Fulfillment, Taxonomy, Metadata, Browse).

Publishing is inventory_item (keyed by SKU) -> offer -> publish. Every step is an upsert keyed
on our SKU, so retrying after a partial failure never creates a second listing.
"""
from __future__ import annotations

import base64
import time
from typing import Any
from urllib.parse import quote, urlencode

from .. import db
from ..config import get_config
from .base import Marketplace, MarketplaceError, NotConnected, PublishResult, Sale, request

SCOPES = [
    "https://api.ebay.com/oauth/api_scope",
    "https://api.ebay.com/oauth/api_scope/sell.inventory",
    "https://api.ebay.com/oauth/api_scope/sell.account",
    "https://api.ebay.com/oauth/api_scope/sell.fulfillment",
]
# Our condition -> eBay ConditionEnum candidates, best first. The first one the category allows wins.
CONDITIONS = {
    "new_with_tags": ["NEW"],
    "new_without_tags": ["NEW_OTHER", "NEW"],
    "new_with_defects": ["NEW_WITH_DEFECTS", "NEW_OTHER"],
    "pre_owned_excellent": ["PRE_OWNED_EXCELLENT", "USED_EXCELLENT"],
    "pre_owned_good": ["USED_EXCELLENT", "USED_VERY_GOOD", "USED_GOOD"],
    "pre_owned_fair": ["PRE_OWNED_FAIR", "USED_GOOD", "USED_ACCEPTABLE", "USED_EXCELLENT"],
}
CONDITION_IDS = {"NEW": "1000", "NEW_OTHER": "1500", "NEW_WITH_DEFECTS": "1750", "PRE_OWNED_EXCELLENT": "2990",
                 "USED_EXCELLENT": "3000", "PRE_OWNED_FAIR": "3010", "USED_VERY_GOOD": "4000", "USED_GOOD": "5000",
                 "USED_ACCEPTABLE": "6000"}
CURRENCY = {"EBAY_US": "USD", "EBAY_GB": "GBP", "EBAY_CA": "CAD", "EBAY_AU": "AUD", "EBAY_DE": "EUR"}


def _errors(resp) -> str:
    try:
        errs = resp.json().get("errors") or []
        parts = []
        for e in errs:
            msg = e.get("longMessage") or e.get("message") or ""
            params = ", ".join(str(p.get("value")) for p in e.get("parameters", []) if p.get("value"))
            parts.append(f"{msg}{' (' + params + ')' if params and params not in msg else ''}".strip())
        text = " ".join(p for p in parts if p)
        return text or resp.text[:300]
    except Exception:
        return resp.text[:300]


class Ebay(Marketplace):
    key = "ebay"
    name = "eBay"
    manual_sell_url = "https://www.ebay.com/sl/sell"

    def __init__(self) -> None:
        self._app_token: tuple[str, float] | None = None

    # --- configuration / auth ---------------------------------------------------

    def configured(self) -> bool:
        c = get_config()
        return bool(c.ebay_client_id and c.ebay_client_secret and c.ebay_runame)

    def connected(self) -> bool:
        return self.configured() and db.account_get(self.key) is not None

    def setup_hint(self) -> str:
        if not self.configured():
            return ("Awaiting eBay developer keys. Add EBAY_CLIENT_ID, EBAY_CLIENT_SECRET and EBAY_RUNAME on the "
                    "server, then connect your account. Until then use the manual copy-and-list workflow.")
        return "eBay keys are installed. Tap Connect to link your seller account."

    def _basic(self) -> str:
        c = get_config()
        return "Basic " + base64.b64encode(f"{c.ebay_client_id}:{c.ebay_client_secret}".encode()).decode()

    def connect_url(self, state: str, verifier: str) -> str | None:
        c = get_config()
        query = urlencode({"client_id": c.ebay_client_id, "redirect_uri": c.ebay_runame, "response_type": "code",
                           "scope": " ".join(SCOPES), "state": state}, quote_via=quote)
        return f"{c.ebay_auth}/oauth2/authorize?{query}"

    async def _token_call(self, data: dict[str, str]) -> dict[str, Any]:
        resp = await request("POST", f"{get_config().ebay_api}/identity/v1/oauth2/token", data=data,
                             headers={"Authorization": self._basic(), "Content-Type": "application/x-www-form-urlencoded"})
        if resp.status_code != 200:
            raise MarketplaceError(f"eBay sign-in failed: {resp.text[:200]}", status=resp.status_code)
        return resp.json()

    async def complete_connect(self, code: str, verifier: str | None) -> None:
        tok = await self._token_call({"grant_type": "authorization_code", "code": code,
                                      "redirect_uri": get_config().ebay_runame})
        db.account_set(self.key, {"access_token": tok["access_token"], "refresh_token": tok["refresh_token"],
                                  "expires_at": time.time() + int(tok.get("expires_in", 7200)) - 120})

    async def _user_token(self) -> str:
        acct = db.account_get(self.key)
        if not acct or not self.configured():
            raise NotConnected("eBay is not connected.")
        if acct["expires_at"] > time.time():
            return acct["access_token"]
        try:
            tok = await self._token_call({"grant_type": "refresh_token", "refresh_token": acct["refresh_token"],
                                          "scope": " ".join(SCOPES)})
        except MarketplaceError as exc:
            if exc.status in (400, 401):
                raise NotConnected("eBay access expired. Reconnect your eBay account in Settings.") from exc
            raise
        acct.update(access_token=tok["access_token"], expires_at=time.time() + int(tok.get("expires_in", 7200)) - 120)
        db.account_set(self.key, acct)
        return acct["access_token"]

    async def app_token(self, scope: str = "https://api.ebay.com/oauth/api_scope") -> str:
        """Application token (no seller account needed) for Browse, Taxonomy and Metadata."""
        if not (get_config().ebay_client_id and get_config().ebay_client_secret):
            raise NotConnected("eBay developer keys are not installed.")
        if self._app_token and self._app_token[1] > time.time() and scope == "https://api.ebay.com/oauth/api_scope":
            return self._app_token[0]
        tok = await self._token_call({"grant_type": "client_credentials", "scope": scope})
        if scope == "https://api.ebay.com/oauth/api_scope":
            self._app_token = (tok["access_token"], time.time() + int(tok.get("expires_in", 7200)) - 120)
        return tok["access_token"]

    async def _api(self, method: str, path: str, *, app: bool = False, ok: tuple[int, ...] = (200, 201, 204),
                   **kwargs: Any):
        c = get_config()
        token = await (self.app_token() if app else self._user_token())
        headers = {"Authorization": f"Bearer {token}", "Content-Language": "en-US", "Accept": "application/json",
                   "X-EBAY-C-MARKETPLACE-ID": c.ebay_marketplace_id, **kwargs.pop("headers", {})}
        resp = await request(method, f"{c.ebay_api}{path}", headers=headers, **kwargs)
        if resp.status_code == 401 and not app:
            raise NotConnected("eBay rejected the saved sign-in. Reconnect your eBay account in Settings.")
        if resp.status_code not in ok:
            raise MarketplaceError(f"eBay: {_errors(resp)}", retryable=resp.status_code >= 500 or resp.status_code == 429,
                                   status=resp.status_code)
        return resp

    # --- account setup helpers ----------------------------------------------------

    async def policies(self) -> dict[str, list[dict[str, str]]]:
        """Business policies the user can choose between in Settings."""
        mp = get_config().ebay_marketplace_id
        out: dict[str, list[dict[str, str]]] = {}
        for kind, list_key, id_key in (("fulfillment", "fulfillmentPolicies", "fulfillmentPolicyId"),
                                       ("payment", "paymentPolicies", "paymentPolicyId"),
                                       ("return", "returnPolicies", "returnPolicyId")):
            resp = await self._api("GET", f"/sell/account/v1/{kind}_policy", params={"marketplace_id": mp})
            out[kind] = [{"id": p[id_key], "name": p.get("name", p[id_key])} for p in resp.json().get(list_key, [])]
        return out

    async def _policy_ids(self, settings: dict[str, Any]) -> dict[str, str]:
        eb = settings["ebay"]
        chosen = {"fulfillmentPolicyId": eb["fulfillment_policy_id"], "paymentPolicyId": eb["payment_policy_id"],
                  "returnPolicyId": eb["return_policy_id"]}
        if all(chosen.values()):
            return chosen
        available = await self.policies()
        for kind, key in (("fulfillment", "fulfillmentPolicyId"), ("payment", "paymentPolicyId"), ("return", "returnPolicyId")):
            if not chosen[key]:
                if not available[kind]:
                    raise MarketplaceError(
                        f"Your eBay account has no {kind} business policy. Create one at "
                        "ebay.com/bp/manage (Account > Business policies), then retry.")
                chosen[key] = available[kind][0]["id"]
        return chosen

    async def _location_key(self, settings: dict[str, Any]) -> str:
        if settings["ebay"]["merchant_location_key"]:
            return settings["ebay"]["merchant_location_key"]
        resp = await self._api("GET", "/sell/inventory/v1/location")
        locations = resp.json().get("locations", [])
        if locations:
            return locations[0]["merchantLocationKey"]
        if not settings["postal_code"]:
            raise MarketplaceError("Add your ZIP / postal code in Settings so eBay knows where the item ships from.")
        key = "maxcrosslist-default"
        await self._api("POST", f"/sell/inventory/v1/location/{key}", json={
            "location": {"address": {"postalCode": settings["postal_code"], "country": settings["country_code"],
                                     **({"stateOrProvince": settings["state"]} if settings["state"] else {})}},
            "name": "Default", "merchantLocationStatus": "ENABLED", "locationTypes": ["WAREHOUSE"]})
        return key

    # --- taxonomy -------------------------------------------------------------------

    async def _tree_id(self) -> str:
        cached = db.kv_get("ebay_tree_id")
        if cached:
            return cached
        resp = await self._api("GET", "/commerce/taxonomy/v1/get_default_category_tree_id", app=True,
                               params={"marketplace_id": get_config().ebay_marketplace_id})
        tree = resp.json()["categoryTreeId"]
        db.kv_set("ebay_tree_id", tree)
        return tree

    async def suggest_categories(self, query: str) -> list[dict[str, str]]:
        tree = await self._tree_id()
        resp = await self._api("GET", f"/commerce/taxonomy/v1/category_tree/{tree}/get_category_suggestions",
                               app=True, params={"q": query[:100]})
        out = []
        for s in resp.json().get("categorySuggestions", []):
            path = [a["categoryName"] for a in reversed(s.get("categoryTreeNodeAncestors", []))]
            out.append({"id": s["category"]["categoryId"], "name": " > ".join([*path, s["category"]["categoryName"]])})
        return out

    async def required_aspects(self, category_id: str) -> list[str]:
        cache_key = f"ebay_required_aspects:{category_id}"
        cached = db.kv_get(cache_key)
        if cached is not None:
            return cached
        tree = await self._tree_id()
        resp = await self._api("GET", f"/commerce/taxonomy/v1/category_tree/{tree}/get_item_aspects_for_category",
                               app=True, params={"category_id": category_id})
        required = [a["localizedAspectName"] for a in resp.json().get("aspects", [])
                    if a.get("aspectConstraint", {}).get("aspectRequired")]
        db.kv_set(cache_key, required)
        return required

    async def _condition(self, category_id: str, ours: str) -> str:
        candidates = CONDITIONS.get(ours, ["USED_EXCELLENT"])
        cache_key = f"ebay_conditions:{category_id}"
        allowed = db.kv_get(cache_key)
        if allowed is None:
            try:
                mp = get_config().ebay_marketplace_id
                resp = await self._api("GET", f"/sell/metadata/v1/marketplace/{mp}/get_item_condition_policies",
                                       app=True, params={"filter": f"categoryIds:{{{category_id}}}"})
                pols = resp.json().get("itemConditionPolicies", [])
                allowed = [c["conditionId"] for c in pols[0].get("itemConditions", [])] if pols else []
                db.kv_set(cache_key, allowed)
            except MarketplaceError:
                allowed = []
        for cand in candidates:
            if not allowed or CONDITION_IDS[cand] in allowed:
                return cand
        return candidates[0]

    # --- listing lifecycle ------------------------------------------------------------

    async def prepare(self, item: dict[str, Any]) -> dict[str, Any]:
        """Fill in category for a draft (needs only app keys). Returns fields to merge into item['ebay']."""
        draft = item.get("ebay") or {}
        if draft.get("category_id"):
            return {}
        suggestions = await self.suggest_categories(draft.get("category_query") or draft.get("title") or "")
        if not suggestions:
            return {}
        return {"category_id": suggestions[0]["id"], "category_name": suggestions[0]["name"]}

    async def publish(self, item, rendered, photo_urls, settings) -> PublishResult:
        c = get_config()
        draft, sku = item["ebay"], item["sku"]
        currency = CURRENCY.get(c.ebay_marketplace_id, settings["currency"])
        if not draft.get("category_id"):
            draft = {**draft, **(await self.prepare(item))}
            if not draft.get("category_id"):
                raise MarketplaceError("eBay could not suggest a category. Pick one in the listing editor.")
        category_id = str(draft["category_id"])

        aspects = {k: [str(v)[:65]] for k, v in (draft.get("aspects") or {}).items() if str(v).strip()}
        missing = [a for a in await self.required_aspects(category_id) if a not in aspects]
        if missing:
            raise MarketplaceError("eBay requires these item specifics for this category: " + ", ".join(missing) +
                                   ". Add them in the listing editor.")

        product: dict[str, Any] = {"title": rendered["title"], "description": rendered["description_html"],
                                   "aspects": aspects, "imageUrls": photo_urls[:24]}
        if aspects.get("Brand"):
            product["brand"] = aspects["Brand"][0]
        weight = settings["shipping"].get("package_weight_oz")
        inventory: dict[str, Any] = {
            "availability": {"shipToLocationAvailability": {"quantity": 1}},
            "condition": await self._condition(category_id, draft.get("condition", "pre_owned_good")),
            "product": product,
        }
        if draft.get("condition_note") and not inventory["condition"].startswith("NEW"):
            inventory["conditionDescription"] = draft["condition_note"][:1000]
        if weight:
            inventory["packageWeightAndSize"] = {"weight": {"value": float(weight), "unit": "OUNCE"}}
        await self._api("PUT", f"/sell/inventory/v1/inventory_item/{quote(sku, safe='')}", json=inventory)

        price = f"{float(draft['price']):.2f}"
        policies: dict[str, Any] = await self._policy_ids(settings)
        if settings["ebay"]["best_offer_enabled"]:
            terms: dict[str, Any] = {"bestOfferEnabled": True}
            for pct_key, field in (("auto_accept_pct", "autoAcceptPrice"), ("auto_decline_pct", "autoDeclinePrice")):
                pct = settings["ebay"].get(pct_key)
                if pct:
                    terms[field] = {"value": f"{float(draft['price']) * float(pct) / 100:.2f}", "currency": currency}
            policies["bestOfferTerms"] = terms
        offer = {
            "sku": sku, "marketplaceId": c.ebay_marketplace_id, "format": "FIXED_PRICE", "availableQuantity": 1,
            "categoryId": category_id, "listingDescription": rendered["description_html"],
            "listingPolicies": policies, "pricingSummary": {"price": {"value": price, "currency": currency}},
            "merchantLocationKey": await self._location_key(settings),
        }
        # Reuse an existing offer for this SKU instead of creating a second one.
        existing = await self._api("GET", "/sell/inventory/v1/offer", ok=(200, 404),
                                   params={"sku": sku, "marketplace_id": c.ebay_marketplace_id})
        offers = existing.json().get("offers", []) if existing.status_code == 200 else []
        if offers:
            offer_id = offers[0]["offerId"]
            if offers[0].get("status") == "PUBLISHED" and offers[0].get("listing", {}).get("listingId"):
                listing_id = offers[0]["listing"]["listingId"]
                await self._api("PUT", f"/sell/inventory/v1/offer/{offer_id}", json=offer)
                return PublishResult(listing_id, f"{c.ebay_web}/itm/{listing_id}", offer_id)
            await self._api("PUT", f"/sell/inventory/v1/offer/{offer_id}", json=offer)
        else:
            created = await self._api("POST", "/sell/inventory/v1/offer", json=offer)
            offer_id = created.json()["offerId"]
        published = await self._api("POST", f"/sell/inventory/v1/offer/{offer_id}/publish")
        listing_id = published.json()["listingId"]
        return PublishResult(listing_id, f"{c.ebay_web}/itm/{listing_id}", offer_id)

    async def end(self, item, listing, *, sold_elsewhere, settings) -> None:
        offer_id = listing.get("offer_id")
        if not offer_id:
            raise MarketplaceError("This eBay listing was created manually. End it in the eBay app.")
        resp = await self._api("POST", f"/sell/inventory/v1/offer/{offer_id}/withdraw", ok=(200, 204, 400, 404, 409))
        if resp.status_code in (400, 409):
            # Withdrawing an offer that is no longer published is fine; anything else is a real error.
            state = await self._api("GET", f"/sell/inventory/v1/offer/{offer_id}", ok=(200, 404))
            if state.status_code == 200 and state.json().get("status") == "PUBLISHED":
                raise MarketplaceError(f"eBay: {_errors(resp)}", retryable=True, status=resp.status_code)

    async def update_price(self, item, listing, price, settings) -> None:
        currency = CURRENCY.get(get_config().ebay_marketplace_id, settings["currency"])
        await self._api("POST", "/sell/inventory/v1/bulk_update_price_quantity", json={"requests": [{
            "sku": item["sku"], "offers": [{"offerId": listing["offer_id"], "availableQuantity": 1,
                                             "price": {"value": f"{price:.2f}", "currency": currency}}]}]})

    async def fetch_sales(self, since: str) -> list[Sale]:
        sales: list[Sale] = []
        since_ms = since.replace("Z", ".000Z") if "." not in since else since
        path, params = "/sell/fulfillment/v1/order", {"filter": f"creationdate:[{since_ms}..]", "limit": "200"}
        while path:
            resp = await self._api("GET", path, params=params)
            data = resp.json()
            for order in data.get("orders", []):
                if order.get("cancelStatus", {}).get("cancelState") == "CANCELED":
                    continue
                lines = order.get("lineItems", [])
                fee_total = float(order.get("totalMarketplaceFee", {}).get("value", 0) or 0)
                for line in lines:
                    sales.append(Sale(
                        order_id=order["orderId"], sku=line.get("sku"), external_id=line.get("legacyItemId"),
                        amount=float(line.get("lineItemCost", {}).get("value", 0) or 0),
                        fees=round(fee_total / len(lines), 2) if fee_total else None,
                        sold_at=(order.get("creationDate") or "")[:19] + "Z" if order.get("creationDate") else None,
                        raw={"orderId": order["orderId"], "lineItemId": line.get("lineItemId")}))
            nxt = data.get("next")
            path, params = (nxt.replace(get_config().ebay_api, ""), None) if nxt else (None, None)
        return sales

    # --- market research (app token only) -----------------------------------------------

    async def search_active(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        resp = await self._api("GET", "/buy/browse/v1/item_summary/search", app=True,
                               params={"q": query[:100], "limit": str(limit), "filter": "buyingOptions:{FIXED_PRICE}"})
        return [{"title": i.get("title"), "price": float(i["price"]["value"]), "currency": i["price"]["currency"],
                 "url": i.get("itemWebUrl"), "condition": i.get("condition"), "source": "ebay", "kind": "active"}
                for i in resp.json().get("itemSummaries", []) if i.get("price", {}).get("value")]

    async def search_sold(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Verified sold items. Requires eBay's limited-release Marketplace Insights API."""
        if not get_config().ebay_insights_enabled:
            return []
        c = get_config()
        token = await self.app_token("https://api.ebay.com/oauth/api_scope/buy.marketplace.insights")
        resp = await request("GET", f"{c.ebay_api}/buy/marketplace_insights/v1_beta/item_sales/search",
                             params={"q": query[:100], "limit": str(limit)},
                             headers={"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": c.ebay_marketplace_id})
        if resp.status_code != 200:
            raise MarketplaceError(f"eBay sold-data lookup failed: {_errors(resp)}", status=resp.status_code)
        return [{"title": i.get("title"), "price": float(i["lastSoldPrice"]["value"]),
                 "currency": i["lastSoldPrice"]["currency"], "url": i.get("itemWebUrl"), "condition": i.get("condition"),
                 "sold_at": i.get("lastSoldDate"), "source": "ebay", "kind": "sold"}
                for i in resp.json().get("itemSales", []) if i.get("lastSoldPrice", {}).get("value")]
