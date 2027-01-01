"""Home supply inventory models, natural-language stock updates, and feature flags."""

from __future__ import annotations

import json
import os
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field


class SupplyItem(BaseModel):
    """A household supply item tracked in the family inventory."""

    id: str
    name: str
    category: str = "כללי"
    barcode: str = ""
    stock: int = Field(default=0, ge=0, le=999)
    min_stock: int = Field(default=1, ge=0, le=999)


class StockUpdateAction(BaseModel):
    """A single inventory delta produced by AI or rule-based parsing."""

    item_id: str
    name: str
    delta: int | None = None
    set_stock: int | None = None


class AIStockUpdateRequest(BaseModel):
    """Natural-language request to update home supply stock."""

    text: str = Field(..., min_length=1, max_length=500)
    items: list[SupplyItem] = Field(default_factory=list)
    user_api_key: str | None = Field(default=None, max_length=200)


class AIStockUpdateResponse(BaseModel):
    """Result of parsing a natural-language stock update."""

    mode: Literal["gemini", "local_fallback"]
    updates: list[StockUpdateAction]
    message: str


class FeatureFlagsResponse(BaseModel):
    """Feature toggles for hidden-by-default premium capabilities."""

    premium_enabled: bool
    flags: dict[str, bool]


def get_feature_flags() -> FeatureFlagsResponse:
    """Read feature flags from environment variables (all disabled by default)."""
    premium = os.getenv("ENABLE_PREMIUM_FEATURES", "false").lower() == "true"
    return FeatureFlagsResponse(
        premium_enabled=premium,
        flags={
            "family_sync": premium and os.getenv("FLAG_FAMILY_SYNC", "true").lower() == "true",
            "unlimited_ai": premium and os.getenv("FLAG_UNLIMITED_AI", "true").lower() == "true",
            "receipt_ocr": premium and os.getenv("FLAG_RECEIPT_OCR", "true").lower() == "true",
            "auth_sso": os.getenv("FLAG_AUTH_SSO", "false").lower() == "true",
            "billing": os.getenv("FLAG_BILLING", "false").lower() == "true",
            "deliveries": os.getenv("FLAG_DELIVERIES", "false").lower() == "true",
            "sponsors": os.getenv("FLAG_SPONSORS", "false").lower() == "true",
        },
    )


def _extract_qty(text: str, default: int = 1) -> int:
    match = re.search(r"\d+", text)
    return max(1, min(99, int(match.group()))) if match else default


def parse_stock_update_fallback(text: str, items: list[SupplyItem]) -> list[StockUpdateAction]:
    """Deterministic Hebrew/English fallback parser when no Gemini API key is set."""
    updates: list[StockUpdateAction] = []
    lowered = text.lower()
    clauses = re.split(r"[,.\n]+|\s+ו(?=[א-ת])", lowered)

    for clause in clauses:
        clause = clause.strip()
        if not clause:
            continue
        for item in items:
            if item.name.lower() not in clause:
                continue
            if any(k in clause for k in ("נגמר", "אזל", "אין", "out of", "empty")):
                updates.append(StockUpdateAction(item_id=item.id, name=item.name, set_stock=0))
            elif any(k in clause for k in ("קניתי", "הוספתי", "הבאתי", "bought", "added", "+")):
                qty = _extract_qty(clause, 1)
                updates.append(StockUpdateAction(item_id=item.id, name=item.name, delta=qty))
            else:
                qty = _extract_qty(clause, 1)
                updates.append(StockUpdateAction(item_id=item.id, name=item.name, delta=-qty))
    return updates


async def parse_stock_update_with_ai(payload: AIStockUpdateRequest) -> AIStockUpdateResponse:
    """Use Gemini Flash when an API key is provided, otherwise fall back locally."""
    api_key = (payload.user_api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    if not api_key:
        updates = parse_stock_update_fallback(payload.text, payload.items)
        msg = (
            f"עודכנו {len(updates)} פריטים במלאי (מצב מקומי)."
            if updates
            else "לא זוהה שם מוצר תואם. נסה לכתוב למשל: 'נגמר החלב' או 'קניתי 2 טבסקו'."
        )
        return AIStockUpdateResponse(mode="local_fallback", updates=updates, message=msg)

    catalog_summary = [
        {"id": i.id, "name": i.name, "stock": i.stock, "min_stock": i.min_stock}
        for i in payload.items
    ]
    prompt = (
        "You update a household inventory from natural language (Hebrew or English). "
        "Given the JSON items list and user message, return ONLY a JSON array of objects "
        'with {"item_id": str, "name": str, "delta": int|null, "set_stock": int|null}. '
        f"Items: {json.dumps(catalog_summary, ensure_ascii=False)}\n"
        f"User message: {payload.text}"
    )
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, json=body)
        resp.raise_for_status()
        raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]

    parsed = json.loads(raw_text)
    updates = [StockUpdateAction(**entry) for entry in parsed if isinstance(entry, dict)]
    return AIStockUpdateResponse(
        mode="gemini",
        updates=updates,
        message=f"AI עדכן {len(updates)} פריטים במלאי." if updates else "ה-AI לא מצא שינויי מלאי.",
    )
