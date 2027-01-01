# IL Basket App

FastAPI service that compares Israeli supermarket baskets by barcode (`ItemCode`) using Israel's Price Transparency Law XML feeds via [`israeli-prices`](https://pypi.org/project/israeli-prices/).

Part of the 3-repo GitOps architecture:
1. **`il-basket-app`** (this repo): FastAPI API, offline `pytest` suite, and multi-stage `Dockerfile`.
2. **`il-basket-infra`** *(Slice 2)*: Terraform with a 1-switch `localstack` / `aws` toggle.
3. **`il-basket-gitops`** *(Slice 3)*: Helm umbrella chart + ArgoCD (`test`, `staging`, `prod`).

## Endpoints

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/` | Hebrew/RTL mobile PWA + camera barcode scanner |
| `GET` | `/health` | Liveness/readiness probe (`{"status": "ok"}`) |
| `POST` | `/compare` | Compare barcode quantities across target stores (defaults to Yavne: `shufersal:122`, `rami-levy:040`, `victory:056`) |
| `GET` | `/search?q=...` | Search products by Hebrew/English name across Yavne store catalogs |
| `GET` | `/metrics` | Prometheus metrics endpoint (`prometheus-fastapi-instrumentator`) |
| `POST` | `/ai/update-stock` | Natural-language stock update (Gemini Vision/Flash when `GEMINI_API_KEY` or user key is provided; deterministic Hebrew/English fallback otherwise) |
| `GET` | `/config/features` | Feature toggles (`ENABLE_PREMIUM_FEATURES=false` by default) |
| `POST` | `/scan-fridge` | Optional Vision AI fridge/shelf photo upload (uses `GEMINI_API_KEY` if set; returns safe stub otherwise) |

### Example Request

```bash
curl -s -X POST http://localhost:8000/compare \
  -H "Content-Type: application/json" \
  -d '{"items":[{"barcode":"11210000094","quantity":2},{"barcode":"16000548404","quantity":1}]}'
```

## Local Development

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# Run offline tests
pytest -v

# Start local API
uvicorn app.main:app --reload --port 8000
```

### Configuration

- `CATALOG_TTL_SECONDS` (default: `1800` / 30 minutes) — controls how long downloaded store price/promo catalogs stay cached in memory before refreshing from supermarket portals.

## Container Build

```bash
docker build -t il-basket-app:local .
docker run --rm -p 8000:8000 il-basket-app:local
```
