"""Eventos em tempo real via LISTEN/NOTIFY (canal cfgguard_events)."""
from __future__ import annotations

import json

CHANNEL = "cfgguard_events"


async def notify(conn, event: str, **payload) -> None:
    payload["type"] = event
    await conn.execute("SELECT pg_notify($1, $2)", CHANNEL, json.dumps(payload, default=str))
