"""Registro de auditoria (append-only)."""
from __future__ import annotations

import logging

from fastapi import Request

from . import db

log = logging.getLogger("cfgguard.audit")


def client_ip(request: Request | None) -> str | None:
    if request is None or request.client is None:
        return None
    return request.client.host


async def record(
    action: str,
    *,
    user: dict | None = None,
    request: Request | None = None,
    object_type: str | None = None,
    object_id=None,
    success: bool = True,
    details: dict | None = None,
    username: str | None = None,
    conn=None,
) -> None:
    c = conn or db.pool()
    ip = client_ip(request)
    try:
        await c.execute(
            """INSERT INTO audit_log(user_id, username, action, object_type, object_id, success, client_ip, details)
               VALUES ($1,$2,$3,$4,$5,$6,$7::inet,$8)""",
            user["id"] if user else None,
            username or (user["username"] if user else None),
            action, object_type, None if object_id is None else str(object_id), success, ip, details or {},
        )
    except Exception:  # auditoria nunca derruba a requisição, mas fica no journal
        log.exception("Falha ao gravar auditoria %s", action)
