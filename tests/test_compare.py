"""Offline tests for basket comparison and FastAPI endpoints."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi.testclient import TestClient

from app.catalog import BasketItemRequest, CatalogCache, StoreRef, compare_basket
from app.main import app, get_cache


@dataclass
class FakePriceItem:
    item_code: str
    name: str
    price: float


@dataclass
class FakePriceFile:
    items: list[FakePriceItem]


@dataclass
class FakePromoItem:
    item_code: str


@dataclass
class FakePromotion:
    description: str
    items: list[FakePromoItem]


@dataclass
class FakePromoFile:
    promotions: list[FakePromotion]


def _make_fake_cache(clock_fn=None) -> tuple[CatalogCache, dict[str, int]]:
    calls = {"prices": 0, "promos": 0}
    catalogs = {
        ("shufersal", "122"): FakePriceFile(
            items=[
                FakePriceItem("111", "Tabasco 60ml", 12.90),
                FakePriceItem("222", "Nature Valley", 21.90),
            ]
        ),
        ("rami-levy", "040"): FakePriceFile(
            items=[
                FakePriceItem("111", "Tabasco 60ml", 10.90),
                FakePriceItem("222", "Nature Valley", 14.90),
            ]
        ),
        ("victory", "056"): FakePriceFile(
            items=[
                FakePriceItem("111", "Tabasco 60ml", 13.90),
            ]
        ),
    }
    promos = {
        ("rami-levy", "040"): FakePromoFile(
            promotions=[FakePromotion("2 ב-25 ₪", [FakePromoItem("222")])]
        )
    }

    def fetch_prices(chain: str, store_id: str) -> FakePriceFile:
        calls["prices"] += 1
        return catalogs[(chain, store_id)]

    def fetch_promos(chain: str, store_id: str) -> FakePromoFile:
        calls["promos"] += 1
        if (chain, store_id) not in promos:
            raise RuntimeError("promo feed unavailable")
        return promos[(chain, store_id)]

    cache = CatalogCache(
        ttl_seconds=60,
        price_fetcher=fetch_prices,
        promo_fetcher=fetch_promos,
        clock=clock_fn or (lambda: 100.0),
    )
    return cache, calls


def test_compare_picks_cheapest_complete_store_and_attaches_promos() -> None:
    cache, _ = _make_fake_cache()
    result = compare_basket(
        cache=cache,
        items=[
            BasketItemRequest(barcode="111", quantity=2),
            BasketItemRequest(barcode="222", quantity=1),
        ],
        stores=[
            StoreRef(chain="shufersal", store_id="122"),
            StoreRef(chain="rami-levy", store_id="040"),
            StoreRef(chain="victory", store_id="056"),
        ],
    )

    assert result.cheapest_complete_store == StoreRef(chain="rami-levy", store_id="040")
    by_chain = {s.chain: s for s in result.stores}
    assert by_chain["rami-levy"].total_ils == 36.70
    assert by_chain["rami-levy"].items[1].promo_hints == ["2 ב-25 ₪"]
    assert by_chain["shufersal"].total_ils == 47.70
    assert by_chain["victory"].missing_barcodes == ["222"]


def test_cache_reuses_entries_within_ttl_and_expires_after() -> None:
    now = [100.0]
    cache, calls = _make_fake_cache(clock_fn=lambda: now[0])

    cache.get_store_catalog("rami-levy", "040")
    cache.get_store_catalog("rami-levy", "040")
    assert calls["prices"] == 1

    now[0] = 161.0  # past 60s TTL
    cache.get_store_catalog("rami-levy", "040")
    assert calls["prices"] == 2


def test_api_health_and_compare_endpoints() -> None:
    fake_cache, _ = _make_fake_cache()
    app.dependency_overrides = {}
    # Override singleton cache for deterministic offline API test
    original_get_cache = get_cache
    import app.main as main_mod

    main_mod.get_cache = lambda: fake_cache
    try:
        client = TestClient(app)
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json() == {"status": "ok"}

        compare_resp = client.post(
            "/compare",
            json={"items": [{"barcode": "111", "quantity": 1}]},
        )
        assert compare_resp.status_code == 200
        body = compare_resp.json()
        assert body["cheapest_complete_store"] == {"chain": "rami-levy", "store_id": "040"}
    finally:
        main_mod.get_cache = original_get_cache


def test_pwa_shell_and_fridge_scan_endpoints(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    client = TestClient(app)

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert 'dir="rtl"' in root_resp.text

    manifest_resp = client.get("/static/manifest.webmanifest")
    assert manifest_resp.status_code == 200

    bad_upload = client.post(
        "/scan-fridge",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert bad_upload.status_code == 400

    img_upload = client.post(
        "/scan-fridge",
        files={"file": ("fridge.jpg", b"\xff\xd8\xff\xe0", "image/jpeg")},
    )
    assert img_upload.status_code == 200
    assert img_upload.json()["ai_enabled"] is False


def test_feature_flags_and_ai_stock_fallback(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ENABLE_PREMIUM_FEATURES", raising=False)
    client = TestClient(app)

    flags_off = client.get("/config/features")
    assert flags_off.status_code == 200
    assert flags_off.json()["premium_enabled"] is False

    monkeypatch.setenv("ENABLE_PREMIUM_FEATURES", "true")
    flags_on = client.get("/config/features")
    assert flags_on.json()["premium_enabled"] is True
    assert flags_on.json()["flags"]["family_sync"] is True

    ai_resp = client.post(
        "/ai/update-stock",
        json={
            "text": "נגמר חלב וקניתי 2 רוטב טבסקו",
            "items": [
                {"id": "milk", "name": "חלב", "category": "מוצרי חלב וביצים", "stock": 1, "min_stock": 2},
                {"id": "tabasco", "name": "רוטב טבסקו", "category": "מזווה ויבשים", "stock": 0, "min_stock": 1},
            ],
        },
    )
    assert ai_resp.status_code == 200
    body = ai_resp.json()
    assert body["mode"] == "local_fallback"
    by_id = {u["item_id"]: u for u in body["updates"]}
    assert by_id["milk"]["set_stock"] == 0
    assert by_id["tabasco"]["delta"] == 2


def test_search_and_prometheus_metrics() -> None:
    fake_cache, _ = _make_fake_cache()
    import app.main as main_mod

    original_get_cache = main_mod.get_cache
    main_mod.get_cache = lambda: fake_cache
    try:
        client = TestClient(app)
        search_resp = client.get("/search", params={"q": "Tabasco"})
        assert search_resp.status_code == 200
        hits = search_resp.json()
        assert len(hits) == 1
        assert hits[0]["barcode"] == "111"

        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        assert "http_requests_total" in metrics_resp.text or "python_info" in metrics_resp.text
    finally:
        main_mod.get_cache = original_get_cache


def test_security_headers_and_slack_notifier(monkeypatch) -> None:
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    monkeypatch.setenv("ENABLE_HSTS", "true")
    client = TestClient(app)

    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert "max-age=31536000" in resp.headers["strict-transport-security"]

    slack_resp = client.post("/admin/test-slack")
    assert slack_resp.status_code == 200
    assert slack_resp.json()["sent"] is False


def test_hidden_sso_billing_and_delivery_flags(monkeypatch) -> None:
    for var in ("FLAG_AUTH_SSO", "FLAG_BILLING", "FLAG_DELIVERIES", "FLAG_SPONSORS"):
        monkeypatch.delenv(var, raising=False)
    client = TestClient(app)

    assert client.get("/auth/providers").status_code == 404
    assert client.post("/billing/checkout").status_code == 404
    assert client.get("/deliveries/links").status_code == 404

    monkeypatch.setenv("FLAG_AUTH_SSO", "true")
    monkeypatch.setenv("FLAG_BILLING", "true")
    monkeypatch.setenv("FLAG_DELIVERIES", "true")

    assert client.get("/auth/providers").json()["providers"] == ["google", "apple"]
    assert client.post("/billing/checkout").json()["provider"] == "unconfigured"
    assert "shufersal" in client.get("/deliveries/links").json()["stores"]
