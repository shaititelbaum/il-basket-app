"""FastAPI entrypoint for the Israeli Supermarket Basket Comparator."""

from __future__ import annotations

import base64
import os
import time
from functools import lru_cache
from pathlib import Path

import httpx
from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from app.alerts import notify_slack

from app.catalog import (
    DEFAULT_YAVNE_STORES,
    BasketItemRequest,
    CatalogCache,
    CompareResponse,
    SearchHit,
    StoreRef,
    compare_basket,
    search_products,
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
    version="0.3.0",
    description="Real-time Israeli supermarket basket comparison via Price Transparency XML feeds.",
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

REQUEST_COUNT = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["method", "path", "status"],
)
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
)


@app.middleware("http")
async def prometheus_middleware(request: Request, call_next) -> Response:
    """Record Prometheus request count and latency."""
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    path = request.url.path
    REQUEST_COUNT.labels(request.method, path, str(response.status_code)).inc()
    REQUEST_LATENCY.labels(request.method, path).observe(elapsed)
    return response


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    """Expose Prometheus metrics."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next) -> Response:
    """Attach baseline HTTPS/browser security headers to every response."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if os.getenv("ENABLE_HSTS", "false").lower() == "true":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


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


@app.post("/admin/test-slack")
async def test_slack() -> dict[str, object]:
    """Trigger a test Slack alert for operator/management verification."""
    return await notify_slack("IL Basket: Slack management alert test OK.")


@app.get("/config/features", response_model=FeatureFlagsResponse)
def feature_flags() -> FeatureFlagsResponse:
    """Return server-side feature flags (premium/SSO/billing/delivery hidden by default)."""
    return get_feature_flags()


def _require_flag(flag_name: str) -> None:
    if not get_feature_flags().flags.get(flag_name, False):
        raise HTTPException(status_code=404, detail=f"Feature '{flag_name}' is disabled.")


@app.get("/auth/providers")
def auth_providers() -> dict[str, list[str]]:
    """List enabled SSO providers when FLAG_AUTH_SSO=true."""
    _require_flag("auth_sso")
    return {"providers": ["google", "apple"]}


@app.post("/billing/checkout")
def billing_checkout() -> dict[str, object]:
    """Placeholder checkout session hook when FLAG_BILLING=true (pricing TBD)."""
    _require_flag("billing")
    return {"checkout_ready": False, "provider": os.getenv("BILLING_PROVIDER", "unconfigured")}


@app.get("/deliveries/links")
def delivery_links() -> dict[str, dict[str, str]]:
    """Store delivery deep-links when FLAG_DELIVERIES=true."""
    _require_flag("deliveries")
    return {
        "stores": {
            "shufersal": "https://www.shufersal.co.il/online/",
            "rami-levy": "https://www.rami-levy.co.il/",
            "victory": "https://www.victoryonline.co.il/",
        }
    }


@app.post("/ai/update-stock", response_model=AIStockUpdateResponse)
async def ai_update_stock(payload: AIStockUpdateRequest) -> AIStockUpdateResponse:
    """Parse natural-language stock updates via Gemini or local fallback."""
    return await parse_stock_update_with_ai(payload)


@app.post("/compare", response_model=CompareResponse)
def compare(payload: CompareRequest) -> CompareResponse:
    """Compare basket totals across the requested supermarket branches."""
    return compare_basket(get_cache(), payload.items, payload.stores)


@app.get("/search", response_model=list[SearchHit])
def search(
    q: str = Query(..., min_length=2, max_length=60),
    limit: int = Query(default=12, ge=1, le=30),
) -> list[SearchHit]:
    """Search products by Hebrew/English name across default Yavne stores."""
    stores = [StoreRef(**s) for s in DEFAULT_YAVNE_STORES]
    return search_products(get_cache(), q, stores, limit=limit)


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
