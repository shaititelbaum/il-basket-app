"""Management notifications via Slack incoming webhook (opt-in via env var)."""

from __future__ import annotations

import os

import httpx


async def notify_slack(message: str) -> dict[str, object]:
    """Send a management alert to Slack when SLACK_WEBHOOK_URL is configured."""
    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return {"sent": False, "reason": "SLACK_WEBHOOK_URL not configured"}

    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.post(webhook_url, json={"text": message})
        resp.raise_for_status()
    return {"sent": True, "reason": "ok"}
