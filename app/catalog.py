"""Store catalog caching and basket price comparison logic."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import israeli_prices as ilp
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

DEFAULT_YAVNE_STORES: list[dict[str, str]] = [
    {"chain": "shufersal", "store_id": "122"},
    {"chain": "rami-levy", "store_id": "040"},
    {"chain": "victory", "store_id": "056"},
]


class StoreRef(BaseModel):
    """Identifies a specific supermarket branch."""

    chain: str = Field(..., min_length=1, examples=["shufersal"])
    store_id: str = Field(..., min_length=1, examples=["122"])


class BasketItemRequest(BaseModel):
    """A single barcode and quantity requested by the user."""

    barcode: str = Field(..., min_length=1, examples=["11210000094"])
    quantity: int = Field(default=1, ge=1, le=99)


class MatchedItem(BaseModel):
    """A basket item found in a store's price catalog."""

    barcode: str
    name: str
    quantity: int
    unit_price: float
    line_total: float
    promo_hints: list[str] = Field(default_factory=list)


class StoreQuote(BaseModel):
    """Basket pricing breakdown for a single store."""

    chain: str
    store_id: str
    total_ils: float
    matched_count: int
    missing_barcodes: list[str]
    items: list[MatchedItem]
    error: str | None = None


class CompareResponse(BaseModel):
    """Comparison result across all requested stores."""

    cheapest_complete_store: StoreRef | None
    stores: list[StoreQuote]


@dataclass
class StoreCatalog:
    """In-memory snapshot of one store's prices and active promo descriptions."""

    prices: dict[str, Any]
    promos_by_code: dict[str, list[str]]
    fetched_at: float


class CatalogCache:
    """TTL-backed in-memory cache for supermarket store catalogs."""

    def __init__(
        self,
        ttl_seconds: int = 1800,
        price_fetcher: Callable[[str, str], Any] | None = None,
        promo_fetcher: Callable[[str, str], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self._price_fetcher = price_fetcher or (lambda c, s: ilp.get_prices(c, store_id=s))
        self._promo_fetcher = promo_fetcher or (lambda c, s: ilp.get_promos(c, store_id=s))
        self._clock = clock
        self._entries: dict[tuple[str, str], StoreCatalog] = {}

    def get_store_catalog(self, chain: str, store_id: str) -> StoreCatalog:
        """Return a fresh or cached catalog for the given store."""
        key = (chain, store_id)
        now = self._clock()
        cached = self._entries.get(key)
        if cached is not None and (now - cached.fetched_at) < self.ttl_seconds:
            return cached

        price_file = self._price_fetcher(chain, store_id)
        prices = {item.item_code: item for item in price_file.items}

        promos_by_code: dict[str, list[str]] = defaultdict(list)
        try:
            promo_file = self._promo_fetcher(chain, store_id)
            for promo in promo_file.promotions:
                desc = (promo.description or "").strip()
                if not desc:
                    continue
                for promo_item in promo.items:
                    hints = promos_by_code[promo_item.item_code]
                    if desc not in hints and len(hints) < 3:
                        hints.append(desc)
        except Exception as exc:  # Promo feed issues should not block base pricing
            logger.warning("Failed to fetch promos for %s:%s: %s", chain, store_id, exc)

        catalog = StoreCatalog(
            prices=prices,
            promos_by_code=dict(promos_by_code),
            fetched_at=now,
        )
        self._entries[key] = catalog
        return catalog


def compare_basket(
    cache: CatalogCache,
    items: list[BasketItemRequest],
    stores: list[StoreRef],
) -> CompareResponse:
    """Compare a basket of barcodes across multiple stores."""
    quotes: list[StoreQuote] = []

    for store in stores:
        try:
            catalog = cache.get_store_catalog(store.chain, store.store_id)
        except Exception as exc:
            quotes.append(
                StoreQuote(
                    chain=store.chain,
                    store_id=store.store_id,
                    total_ils=0.0,
                    matched_count=0,
                    missing_barcodes=[req.barcode for req in items],
                    items=[],
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
            continue

        matched: list[MatchedItem] = []
        missing: list[str] = []
        total = 0.0

        for req in items:
            price_item = catalog.prices.get(req.barcode)
            if price_item is None:
                missing.append(req.barcode)
                continue
            unit_price = float(price_item.price)
            line_total = round(unit_price * req.quantity, 2)
            total += line_total
            matched.append(
                MatchedItem(
                    barcode=req.barcode,
                    name=price_item.name,
                    quantity=req.quantity,
                    unit_price=unit_price,
                    line_total=line_total,
                    promo_hints=catalog.promos_by_code.get(req.barcode, []),
                )
            )

        quotes.append(
            StoreQuote(
                chain=store.chain,
                store_id=store.store_id,
                total_ils=round(total, 2),
                matched_count=len(matched),
                missing_barcodes=missing,
                items=matched,
            )
        )

    complete = [q for q in quotes if q.error is None and not q.missing_barcodes and q.matched_count > 0]
    cheapest: StoreRef | None = None
    if complete:
        winner = min(complete, key=lambda q: q.total_ils)
        cheapest = StoreRef(chain=winner.chain, store_id=winner.store_id)

    return CompareResponse(cheapest_complete_store=cheapest, stores=quotes)


class SearchHit(BaseModel):
    """A matching product from cached supermarket catalogs."""

    barcode: str
    name: str
    sample_price: float
    chain: str


def search_products(
    cache: CatalogCache,
    query: str,
    stores: list[StoreRef],
    limit: int = 15,
) -> list[SearchHit]:
    """Search cached store catalogs by product name substring."""
    needle = query.strip().lower()
    if not needle:
        return []

    hits: list[SearchHit] = []
    seen_codes: set[str] = set()

    for store in stores:
        try:
            catalog = cache.get_store_catalog(store.chain, store.store_id)
        except Exception as exc:
            logger.warning("Search skipped %s:%s: %s", store.chain, store.store_id, exc)
            continue

        for code, item in catalog.prices.items():
            if code in seen_codes:
                continue
            if needle in (item.name or "").lower():
                seen_codes.add(code)
                hits.append(
                    SearchHit(
                        barcode=code,
                        name=item.name,
                        sample_price=float(item.price),
                        chain=store.chain,
                    )
                )
                if len(hits) >= limit:
                    return hits
    return hits
