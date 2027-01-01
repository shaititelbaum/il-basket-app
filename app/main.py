"""FastAPI entrypoint for the Israeli Supermarket Basket Comparator."""

from __future__ import annotations

import base64
import os
from functools import lru_cache
from pathlib import Path

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.catalog import (
    DEFAULT_YAVNE_STORES,
    BasketItemRequest,
    CatalogCache,
    CompareResponse,
    StoreRef,
    compare_basket,
)
from app.inventory import (
    AIStockUpdateRequest,
    AIStockUpdateResponse,
    FeatureFlagsResponse,
    get_feature_flags,
    parse_stock_update_with_ai,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="IL Basket Comparator",
    version="0.2.0",
    description="Real-time Israeli supermarket basket comparison via Price Transparency XML feeds.",
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class CompareRequest(BaseModel):
    """Request payload for comparing a barcode basket across stores."""

    items: list[BasketItemRequest] = Field(..., min_length=1)
    stores: list[StoreRef] = Field(
        default_factory=lambda: [StoreRef(**s) for s in DEFAULT_YAVNE_STORES],
        min_length=1,
    )


class FridgeScanResponse(BaseModel):
    """Result from optional Vision AI fridge/shelf photo analysis."""

    ai_enabled: bool
    detected_items: list[str]
    message: str


@lru_cache(maxsize=1)
def get_cache() -> CatalogCache:
    """Return the singleton TTL catalog cache."""
    ttl = int(os.getenv("CATALOG_TTL_SECONDS", "1800"))
    return CatalogCache(ttl_seconds=ttl)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    """Serve the Hebrew/RTL mobile PWA shell."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness and readiness probe endpoint."""
    return {"status": "ok"}


@app.get("/config/features", response_model=FeatureFlagsResponse)
def feature_flags() -> FeatureFlagsResponse:
    """Return server-side feature flags (premium features hidden by default)."""
    return get_feature_flags()


@app.post("/ai/update-stock", response_model=AIStockUpdateResponse)
async def ai_update_stock(payload: AIStockUpdateRequest) -> AIStockUpdateResponse:
    """Parse natural-language stock updates via Gemini or local fallback."""
    return await parse_stock_update_with_ai(payload)


@app.post("/compare", response_model=CompareResponse)
def compare(payload: CompareRequest) -> CompareResponse:
    """Compare basket totals across the requested supermarket branches."""
    return compare_basket(get_cache(), payload.items, payload.stores)


@app.post("/scan-fridge", response_model=FridgeScanResponse)
async def scan_fridge(file: UploadFile = File(...)) -> FridgeScanResponse:
    """Analyze a fridge/shelf photo via Gemini Vision when GEMINI_API_KEY is set."""
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image uploads are supported.")

    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded image is empty.")

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return FridgeScanResponse(
            ai_enabled=False,
            detected_items=[],
            message="התמונה התקבלה. כדי לזהות מוצרים אוטומטית יש להגדיר GEMINI_API_KEY בשרת.",
        )

    encoded = base64.b64encode(image_bytes).decode("ascii")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    body = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "List grocery/household items visible or missing in this fridge photo "
                            "as a short comma-separated Hebrew list."
                        )
                    },
                    {"inline_data": {"mime_type": file.content_type, "data": encoded}},
                ]
            }
        ]
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(url, json=body)
        resp.raise_for_status()
        candidates = resp.json().get("candidates", [])
        text = (
            candidates[0]["content"]["parts"][0]["text"]
            if candidates
            else ""
        )

    items = [part.strip() for part in text.split(",") if part.strip()]
    return FridgeScanResponse(
        ai_enabled=True,
        detected_items=items,
        message=f"זוהו {len(items)} פריטים מהתמונה." if items else "לא זוהו פריטים ברורים בתמונה.",
    )
