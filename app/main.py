"""FastAPI entrypoint for the Israeli Supermarket Basket Comparator."""

from __future__ import annotations

import os
from functools import lru_cache

from fastapi import FastAPI
from pydantic import BaseModel, Field

from app.catalog import (
    DEFAULT_YAVNE_STORES,
    BasketItemRequest,
    CatalogCache,
    CompareResponse,
    StoreRef,
    compare_basket,
)

app = FastAPI(
    title="IL Basket Comparator",
    version="0.1.0",
    description="Real-time Israeli supermarket basket comparison via Price Transparency XML feeds.",
)


class CompareRequest(BaseModel):
    """Request payload for comparing a barcode basket across stores."""

    items: list[BasketItemRequest] = Field(..., min_length=1)
    stores: list[StoreRef] = Field(
        default_factory=lambda: [StoreRef(**s) for s in DEFAULT_YAVNE_STORES],
        min_length=1,
    )


@lru_cache(maxsize=1)
def get_cache() -> CatalogCache:
    """Return the singleton TTL catalog cache."""
    ttl = int(os.getenv("CATALOG_TTL_SECONDS", "1800"))
    return CatalogCache(ttl_seconds=ttl)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness and readiness probe endpoint."""
    return {"status": "ok"}


@app.post("/compare", response_model=CompareResponse)
def compare(payload: CompareRequest) -> CompareResponse:
    """Compare basket totals across the requested supermarket branches."""
    return compare_basket(get_cache(), payload.items, payload.stores)
