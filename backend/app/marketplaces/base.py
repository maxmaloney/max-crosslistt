"""Marketplace adapter contract.

Adding Vinted, Poshmark, Mercari, Grailed or Facebook Marketplace means writing one more
subclass and registering it in `registry.py`; publishing, sync and the app need no changes.
"""
from __future__ import annotations

import asyncio
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx


class MarketplaceError(Exception):
    """A failure the user should see. `retryable` tells the sync loop whether to try again."""

    def __init__(self, message: str, *, retryable: bool = False, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.status = status


class NotConnected(MarketplaceError):
    pass


@dataclass
class PublishResult:
    external_id: str
    url: str | None = None
    offer_id: str | None = None


@dataclass
class Sale:
    order_id: str
    sku: str | None
    external_id: str | None
    amount: float | None
    fees: float | None = None
    shipping: float | None = None
    sold_at: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


_client: httpx.AsyncClient | None = None
_transport: httpx.AsyncBaseTransport | None = None


def set_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    """Tests inject a mock transport here; production uses the real network."""
    global _transport, _client
    _transport, _client = transport, None


def http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0), transport=_transport)
    return _client


async def request(method: str, url: str, *, retries: int = 3, **kwargs: Any) -> httpx.Response:
    """HTTP with rate-limit handling: honours Retry-After on 429 and backs off on 5xx / network errors."""
    last: Exception | None = None
    for attempt in range(retries + 1):
        wait = min(0.5 * 2 ** attempt + random.random() * 0.25, 8.0)
        try:
            resp = await http().request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            last = exc
        else:
            if (resp.status_code != 429 and resp.status_code < 500) or attempt == retries:
                return resp
            if resp.status_code == 429:
                try:
                    wait = min(float(resp.headers.get("retry-after", wait)), 30.0)
                except ValueError:
                    pass
        if attempt < retries:
            await asyncio.sleep(wait if _transport is None else 0)
    raise MarketplaceError(f"Network error talking to the marketplace: {last}", retryable=True)


class Marketplace(ABC):
    key: str
    name: str
    manual_sell_url: str  # where the manual workflow sends the user

    @abstractmethod
    def configured(self) -> bool:
        """True when the server has the API credentials for this marketplace."""

    @abstractmethod
    def connected(self) -> bool:
        """True when a seller account is linked and API calls can be made."""

    @abstractmethod
    def setup_hint(self) -> str:
        """What is missing, in plain words, when not configured or not connected."""

    def connect_url(self, state: str, verifier: str) -> str | None:
        return None

    async def complete_connect(self, code: str, verifier: str | None) -> None:
        raise MarketplaceError(f"{self.name} does not use OAuth.")

    async def disconnect(self) -> None:
        from .. import db
        db.account_delete(self.key)

    @abstractmethod
    async def publish(self, item: dict[str, Any], rendered: dict[str, Any], photo_urls: list[str],
                      settings: dict[str, Any]) -> PublishResult:
        """Create or update the listing for item['sku']. Must be safe to call twice (upsert by SKU)."""

    @abstractmethod
    async def end(self, item: dict[str, Any], listing: dict[str, Any], *, sold_elsewhere: bool,
                  settings: dict[str, Any]) -> None:
        """Take the listing down. Must succeed if it is already gone."""

    @abstractmethod
    async def update_price(self, item: dict[str, Any], listing: dict[str, Any], price: float,
                           settings: dict[str, Any]) -> None: ...

    @abstractmethod
    async def fetch_sales(self, since: str) -> list[Sale]:
        """Orders created since an ISO timestamp."""

    def status(self) -> dict[str, Any]:
        configured, connected = self.configured(), self.connected()
        return {
            "marketplace": self.key, "name": self.name, "configured": configured, "connected": connected,
            "mode": "api" if connected else "manual",
            "detail": "Connected. Listings publish automatically." if connected else self.setup_hint(),
            "manual_sell_url": self.manual_sell_url,
        }
