"""Depop adapter: official Selling (Partner) API only.

The API is private: Depop must grant access (business@depop.com) before any of this can run.
Until then `connected()` is False and the app uses the manual copy-and-list workflow.
Auth is either a partner API key (one shop) or OAuth 2.0 with PKCE.
"""
from __future__ import annotations

import base64
import difflib
import hashlib
import hmac
import re
import time
from typing import Any
from urllib.parse import quote, urlencode

from .. import db
from ..config import get_config
from .base import Marketplace, MarketplaceError, NotConnected, PublishResult, Sale, request

OAUTH_SCOPES = ["products_read", "products_write", "orders_read", "shop_read", "offers_write"]
TAXONOMY_URL = "https://api.depop.com/api/v3/attributes/"
REGION = {"US": "US", "GB": "GB"}  # everything else uses the EU ("IT") size sets


def _error(resp) -> str:
    try:
        data = resp.json()
        errs = data.get("errors")
        if isinstance(errs, list) and errs:
            return "; ".join(str(e.get("message") or e.get("detail") or e) for e in errs)[:400]
        return str(data.get("message") or data.get("error_description") or data.get("detail") or data)[:400]
    except Exception:
        return resp.text[:300]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


class Depop(Marketplace):
    key = "depop"
    name = "Depop"
    manual_sell_url = "https://www.depop.com/products/create/"

    # --- configuration / auth -----------------------------------------------------

    def _uses_api_key(self) -> bool:
        return bool(get_config().depop_api_key)

    def configured(self) -> bool:
        c = get_config()
        return self._uses_api_key() or bool(c.depop_client_id and c.depop_client_secret)

    def connected(self) -> bool:
        return self._uses_api_key() or (self.configured() and db.account_get(self.key) is not None)

    def setup_hint(self) -> str:
        if not self.configured():
            return ("Awaiting Depop API approval. Depop's Selling API is private: request access from "
                    "business@depop.com, then add DEPOP_API_KEY (or OAuth client keys) on the server. "
                    "Until then use the manual copy-and-list workflow.")
        return "Depop keys are installed. Tap Connect to link your shop."

    @property
    def _redirect_uri(self) -> str:
        return f"{get_config().public_base_url.rstrip('/')}/oauth/depop/callback"

    def connect_url(self, state: str, verifier: str) -> str | None:
        if self._uses_api_key():
            return None
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        query = urlencode({"response_type": "code", "client_id": get_config().depop_client_id,
                           "redirect_uri": self._redirect_uri, "state": state, "scope": "+".join(OAUTH_SCOPES),
                           "code_challenge": challenge, "code_challenge_method": "S256"}, quote_via=quote)
        return f"https://www.depop.com/settings/oauth/apps/?{query}"

    async def _token_call(self, data: dict[str, str]) -> dict[str, Any]:
        c = get_config()
        resp = await request("POST", f"{c.depop_api}/api/v1/oauth2/access-token/",
                             data={**data, "client_id": c.depop_client_id, "client_secret": c.depop_client_secret})
        if resp.status_code != 200:
            raise MarketplaceError(f"Depop sign-in failed: {_error(resp)}", status=resp.status_code)
        return resp.json()

    def _save_tokens(self, tok: dict[str, Any], extra: dict[str, Any] | None = None) -> None:
        acct = {**(db.account_get(self.key) or {}), **(extra or {}),
                "access_token": tok["access_token"], "refresh_token": tok["refresh_token"],
                "expires_at": time.time() + int(tok.get("expires_in", 3600)) - 120}
        db.account_set(self.key, acct)

    async def complete_connect(self, code: str, verifier: str | None) -> None:
        tok = await self._token_call({"grant_type": "authorization_code", "code": code,
                                      "redirect_uri": self._redirect_uri, "code_verifier": verifier or ""})
        self._save_tokens(tok)

    async def _token(self, force_refresh: bool = False) -> str:
        if self._uses_api_key():
            return get_config().depop_api_key
        acct = db.account_get(self.key)
        if not acct or not self.configured():
            raise NotConnected("Depop is not connected.")
        if acct["expires_at"] > time.time() and not force_refresh:
            return acct["access_token"]
        try:
            # Depop rotates the refresh token on every use, so the new pair is saved immediately.
            tok = await self._token_call({"grant_type": "refresh_token", "refresh_token": acct["refresh_token"]})
        except MarketplaceError as exc:
            if exc.status in (400, 401):
                raise NotConnected("Depop access expired. Reconnect your Depop shop in Settings.") from exc
            raise
        self._save_tokens(tok)
        return tok["access_token"]

    async def _api(self, method: str, path: str, *, ok: tuple[int, ...] = (200, 201, 204), **kwargs: Any):
        url = f"{get_config().depop_api}{path}"
        resp = await request(method, url, headers={"Authorization": f"Bearer {await self._token()}"}, **kwargs)
        if resp.status_code == 401 and not self._uses_api_key():
            resp = await request(method, url, headers={"Authorization": f"Bearer {await self._token(True)}"}, **kwargs)
        if resp.status_code == 401:
            raise NotConnected("Depop rejected the saved credentials. Check the API key or reconnect in Settings.")
        if resp.status_code not in ok:
            raise MarketplaceError(f"Depop: {_error(resp)}", retryable=resp.status_code >= 500 or resp.status_code == 429,
                                   status=resp.status_code)
        return resp

    # --- webhooks --------------------------------------------------------------------

    async def ensure_webhook(self) -> str:
        """Register our endpoint for order events (instant sold detection). Returns a status line."""
        c = get_config()
        acct = db.account_get(self.key) or {}
        if acct.get("webhook_secret"):
            return "Webhook already registered."
        url = f"{c.public_base_url.rstrip('/')}/webhooks/depop"
        if not url.startswith("https://"):
            return "Webhook skipped: PUBLIC_BASE_URL must be HTTPS. Sales are still detected by polling."
        body: dict[str, Any] = {"url": url, "enabled": True, "event_types": ["v1:order.*"]}
        token = c.depop_developer_api_key or await self._token()
        if c.depop_developer_api_key and c.depop_client_id:
            body["client_id"] = c.depop_client_id
        resp = await request("POST", f"{c.depop_api}/api/v1/webhooks/", json=body,
                             headers={"Authorization": f"Bearer {token}"})
        if resp.status_code not in (200, 201):
            return f"Webhook not registered ({_error(resp)}). Sales are still detected by polling."
        data = resp.json()
        acct.update(webhook_id=data["webhook_id"], webhook_secret=data["secret"])
        db.account_set(self.key, acct)
        return "Webhook registered."

    def verify_webhook(self, timestamp: str, body: bytes, signature: str, max_age: int = 600) -> bool:
        secret = (db.account_get(self.key) or {}).get("webhook_secret")
        if not secret or not timestamp or not signature:
            return False
        try:
            if abs(time.time() - int(timestamp)) > max_age:
                return False  # replay protection
        except ValueError:
            return False
        expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    @staticmethod
    def sales_from_order(order: dict[str, Any]) -> list[Sale]:
        if order.get("status") in ("CANCELLED", "FAILED", "REFUNDED"):
            return []
        lines = order.get("line_items", [])
        try:
            fee_total = float(order.get("fee_amount") or 0) or sum(
                float(f.get("amount", 0)) for f in order.get("seller_fee_breakdown", []))
        except (TypeError, ValueError):
            fee_total = 0.0
        return [Sale(order_id=str(order["purchase_id"]), sku=line.get("sku"), external_id=str(line.get("product_id")),
                     amount=float(line.get("sold_price") or 0),
                     fees=round(fee_total / len(lines), 2) if fee_total else None,
                     sold_at=order.get("created_at"), raw={"purchase_id": order["purchase_id"]})
                for line in lines]

    # --- taxonomy ----------------------------------------------------------------------

    def taxonomy(self) -> dict[str, Any] | None:
        return db.kv_get("depop_taxonomy")

    def set_taxonomy(self, data: dict[str, Any]) -> dict[str, int]:
        needed = ("group", "category_size_mapping", "size_sets")
        if not isinstance(data, dict) or any(k not in data for k in needed):
            raise MarketplaceError("That is not Depop's attributes file (expected keys: group, category_size_mapping, size_sets).")
        slim = {k: data[k] for k in (*needed, "department") if k in data}
        db.kv_set("depop_taxonomy", slim)
        return {"groups": len(slim["group"]), "size_sets": len(slim["size_sets"])}

    async def refresh_taxonomy(self) -> dict[str, int]:
        """Depop's taxonomy endpoint has bot protection; if this fails, upload the JSON from a browser."""
        resp = await request("GET", TAXONOMY_URL, headers={"User-Agent": "Partner"})
        if resp.status_code != 200:
            raise MarketplaceError(
                "Depop blocked the automatic taxonomy download. Open " + TAXONOMY_URL +
                " in a browser, save the JSON, and upload it in Settings > Depop.", status=resp.status_code)
        return self.set_taxonomy(resp.json())

    def product_types(self, department: str) -> list[dict[str, str]]:
        tax = self.taxonomy() or {}
        out = []
        for group in tax.get("group", []):
            if department in group.get("department", []):
                for pt in group.get("product_types", []):
                    if pt.get("status", "active") == "active":
                        out.append({"id": pt["id"], "name": pt.get("name_i18n", {}).get("en-US", pt["id"])})
        return out

    def resolve_product_type(self, department: str, guess: str) -> str | None:
        options = self.product_types(department)
        if not options:
            return None
        target = _norm(guess)
        for o in options:
            if target in (_norm(o["id"]), _norm(o["name"])):
                return o["id"]
        lookup = {_norm(o["id"]): o["id"] for o in options} | {_norm(o["name"]): o["id"] for o in options}
        close = difflib.get_close_matches(target, list(lookup), n=1, cutoff=0.82)
        return lookup[close[0]] if close else None

    def sizes(self, department: str, product_type: str, country: str) -> tuple[int | None, list[dict[str, Any]]]:
        """(size_set_id, [{id, name}]) for a category, or (None, []) when the category has no sizes."""
        tax = self.taxonomy() or {}
        mapping = next((m for m in tax.get("category_size_mapping", [])
                        if m.get("department") == department and m.get("product_type") == product_type), None)
        by_region = (mapping or {}).get("size_set_by_region") or {}
        set_id = by_region.get(REGION.get(country, "IT")) or by_region.get("US") or next(iter(by_region.values()), None)
        if set_id is None:
            return None, []
        size_set = next((s for s in tax.get("size_sets", []) if s["id"] == set_id), {"sizes": []})
        return set_id, [{"id": s["id"], "name": s.get("name_i18n", {}).get("en-US", str(s["id"]))} for s in size_set["sizes"]]

    @staticmethod
    def match_size(tagged: str | None, sizes: list[dict[str, Any]]) -> int | None:
        """Exact (normalized) match only. A wrong size is worse than asking the user."""
        if not tagged:
            return None
        aliases = {"extrasmall": "xs", "small": "s", "medium": "m", "large": "l", "extralarge": "xl", "xlarge": "xl",
                   "xxlarge": "xxl", "2xl": "xxl", "3xl": "xxxl", "xxxlarge": "xxxl", "onesize": "onesize", "os": "onesize",
                   "osfa": "onesize"}
        def canon(text: str) -> str:
            n = _norm(text)
            return aliases.get(n, n)
        want = canon(tagged)
        exact = [s["id"] for s in sizes if canon(s["name"]) == want]
        if len(exact) == 1:
            return exact[0]
        suffix = [s["id"] for s in sizes if canon(s["name"].split(" ")[-1]) == want]  # "US 10" vs "10"
        return suffix[0] if len(suffix) == 1 and not exact else None

    # --- listing lifecycle ---------------------------------------------------------------

    def prepare(self, item: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
        """Resolve category and size ids for a draft from the cached taxonomy. Returns fields to merge."""
        draft = item.get("depop") or {}
        out: dict[str, Any] = {}
        if not self.taxonomy():
            return out
        department = draft.get("department") or "everything-else"
        product_type = self.resolve_product_type(department, draft.get("product_type") or "")
        if not product_type:
            return out
        out["product_type"] = product_type
        out["product_type_resolved"] = True
        set_id, sizes = self.sizes(department, product_type, settings["country_code"])
        out["size_set_id"] = set_id
        if set_id is not None and not draft.get("size_id"):
            out["size_id"] = self.match_size(item.get("size"), sizes)
        return out

    async def publish(self, item, rendered, photo_urls, settings) -> PublishResult:
        draft, dp = {**item["depop"]}, settings["depop"]
        draft.update({k: v for k, v in self.prepare({**item, "depop": draft}, settings).items() if v is not None})
        if not self.taxonomy():
            raise MarketplaceError("Depop's category list is not loaded yet. Load it in Settings > Depop.")
        if not draft.get("product_type_resolved"):
            raise MarketplaceError(f"'{draft.get('product_type')}' is not a Depop category in {draft.get('department')}. "
                                   "Pick the category in the listing editor.")
        set_id, _ = self.sizes(draft["department"], draft["product_type"], settings["country_code"])
        if set_id is not None and not draft.get("size_id"):
            raise MarketplaceError("Choose the Depop size in the listing editor (the tag size did not match Depop's size list).")
        price = float(draft["price"])
        body: dict[str, Any] = {
            "address": {"country_code": settings["country_code"], **({"state": settings["state"]} if settings["state"] else {})},
            "description": rendered["description"],
            "price_currency": settings["currency"], "price_amount": f"{price:.2f}", "quantity": 1,
            "pictures": [{"url": u} for u in photo_urls[:8]],
            "department": draft["department"], "product_type": draft["product_type"],
            "condition": draft.get("condition", "used_good"),
            "brand_name": item.get("brand") or "unbranded",
            "attributes": draft.get("attributes") or {},
        }
        for key, limit in (("colour", 2), ("style", 3), ("age", 1), ("source", 2)):
            if draft.get(key):
                body[key] = list(draft[key])[:limit]
        if set_id is not None:
            body["size_set_id"], body["size_id"] = set_id, int(draft["size_id"])
        if dp["shipping_mode"] == "depop":
            if not dp["address_id"] or not dp["parcel_size_id"]:
                raise MarketplaceError("Choose your Depop shipping address and parcel size in Settings > Depop.")
            body["depop_shipping"] = {"address_id": int(dp["address_id"]), "shipping_provider_id": dp["shipping_provider_id"],
                                      "parcel_size_id": dp["parcel_size_id"], "payer": dp["payer"]}
        else:
            cost = dp["national_shipping_cost"] if dp["national_shipping_cost"] != "" else settings["shipping"]["default_cost"]
            body["national_shipping_cost"] = f"{float(cost):.2f}"
        if dp.get("auto_send_offer_pct"):
            pct = min(float(dp["auto_send_offer_pct"]), 95.0)  # Depop requires at least 5% off
            body["auto_send_offer_price"] = f"{price * pct / 100:.2f}"
        resp = await self._api("PUT", f"/api/v1/products/by-sku/{quote(item['sku'], safe='')}/", json=body)
        data = resp.json()
        return PublishResult(str(data["product_id"]), f"https://www.depop.com/products/{data['slug']}/")

    async def end(self, item, listing, *, sold_elsewhere, settings) -> None:
        sku = quote(item["sku"], safe="")
        if sold_elsewhere and settings["depop"]["on_external_sale"] == "mark_sold":
            await self._api("POST", f"/api/v1/products/by-sku/{sku}/mark-as-sold/", ok=(200, 204, 404))
        else:
            await self._api("DELETE", f"/api/v1/products/by-sku/{sku}/", ok=(200, 204, 404))

    async def update_price(self, item, listing, price, settings) -> None:
        await self._api("PATCH", f"/api/v1/products/by-sku/{quote(item['sku'], safe='')}/",
                        json={"price_amount": f"{price:.2f}"})

    async def fetch_sales(self, since: str) -> list[Sale]:
        sales: list[Sale] = []
        params: dict[str, str] = {"limit": "200", "from": since}
        for _ in range(25):
            data = (await self._api("GET", "/api/v1/orders/", params=params)).json()
            for order in data.get("data", []):
                sales += self.sales_from_order(order)
            meta = data.get("meta", {})
            if not meta.get("has_more") or not meta.get("cursor"):
                break
            params["cursor"] = str(meta["cursor"])
        return sales

    # --- settings helpers and pricing ------------------------------------------------------

    async def shipping_options(self) -> list[dict[str, Any]]:
        addresses = (await self._api("GET", "/api/v1/shop/seller-addresses/")).json()
        out = []
        for addr in addresses.get("data", addresses if isinstance(addresses, list) else []):
            providers = (await self._api("GET", f"/api/v1/shop/seller-addresses/{addr['id']}/shipping-providers/")).json()
            plist = providers.get("data", providers) if isinstance(providers, dict) else providers
            out.append({"address_id": addr["id"],
                        "label": f"{addr.get('address', '')}, {addr.get('city', '')} {addr.get('postal_code', '')}".strip(", "),
                        "providers": [{"id": p["id"], "parcel_sizes": [
                            {"id": s["id"], "title": s.get("title", s["id"]), "subtitle": s.get("subtitle", ""),
                             "cost": s.get("cost", {}).get("amount")} for s in p.get("parcel_sizes", [])]}
                            for p in (plist or [])]})
        return out

    async def pricing_inspiration(self, item: dict[str, Any], rendered: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
        draft = item.get("depop") or {}
        body = {"description": rendered["description"], "country": settings["country_code"],
                "currency": settings["currency"], "product_type": draft.get("product_type"),
                "department": draft.get("department"), "condition": draft.get("condition"),
                "brand_name": item.get("brand") or "unbranded"}
        for key in ("colour", "style", "source"):
            if draft.get(key):
                body[key] = draft[key]
        return (await self._api("POST", "/api/v1/pricing/inspiration/", json=body)).json()
