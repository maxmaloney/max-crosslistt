"""Marketplace registry. Register a new adapter here and the rest of the system picks it up."""
from __future__ import annotations

from .base import Marketplace, MarketplaceError, NotConnected, PublishResult, Sale
from .depop import Depop
from .ebay import Ebay

_registry: dict[str, Marketplace] = {"ebay": Ebay(), "depop": Depop()}


def get(key: str) -> Marketplace:
    if key not in _registry:
        raise MarketplaceError(f"Unknown marketplace '{key}'.")
    return _registry[key]


def all_marketplaces() -> list[Marketplace]:
    return list(_registry.values())


def ebay() -> Ebay:
    return _registry["ebay"]  # type: ignore[return-value]


def depop() -> Depop:
    return _registry["depop"]  # type: ignore[return-value]


__all__ = ["Marketplace", "MarketplaceError", "NotConnected", "PublishResult", "Sale", "get", "all_marketplaces",
           "ebay", "depop"]
