"""Painel NOC: contadores, saúde por alvo e eventos em tempo real (SSE)."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from .. import db
from ..auth import viewer_or_kiosk
from ..services.events import CHANNEL

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard/summary")
async def summary(user=Depends(viewer_or_kiosk)):
    p = db.pool()
    counts = await p.fetchrow(
        """SELECT count(DISTINCT device_id) FILTER (WHERE health <> 'disabled') AS devices,
                  count(*) FILTER (WHERE health <> 'disabled') AS targets,
                  count(*) FILTER (WHERE health IN ('ok','changed')) AS ok,
                  count(*) FILTER (WHERE health = 'changed') AS changed,
                  count(*) FILTER (WHERE health = 'failed') AS failed,
                  count(*) FILTER (WHERE health = 'stale') AS stale,
                  count(*) FILTER (WHERE health = 'running') AS running,
                  count(*) FILTER (WHERE health = 'unknown') AS unknown,
                  count(*) FILTER (WHERE health = 'disabled') AS disabled
             FROM v_target_health""")
    queue = await p.fetchrow(
        """SELECT count(*) FILTER (WHERE status='queued') AS queued,
                  count(*) FILTER (WHERE status='running') AS running,
                  count(*) FILTER (WHERE status IN ('failed','timeout','partial') AND finished_at > now() - interval '24 hours') AS failed_24h,
                  count(*) FILTER (WHERE status IN ('success','unchanged') AND finished_at > now() - interval '24 hours') AS ok_24h
             FROM jobs WHERE kind='device_backup'""")
    customers = db.rows(await p.fetch(
        """SELECT customer_id, customer_code, count(*) AS targets,
                  count(*) FILTER (WHERE health IN ('failed','stale')) AS alerts
             FROM v_target_health WHERE health <> 'disabled' GROUP BY 1,2 ORDER BY alerts DESC, customer_code"""))
    changes = db.rows(await p.fetch(
        """SELECT v.id, v.captured_at, v.lines_added, v.lines_removed, d.id AS device_id, d.hostname,
                  t.scope::text AS scope, t.vdom_name
             FROM config_versions v JOIN config_targets t ON t.id=v.target_id JOIN devices d ON d.id=t.device_id
            WHERE v.previous_id IS NOT NULL ORDER BY v.captured_at DESC LIMIT 15"""))
    stale_h = await db.get_setting("backup.stale_after_hours", 26)
    refresh = await db.get_setting("ui.wall_refresh_s", 30)
    return {"counts": dict(counts), "queue": dict(queue), "customers": customers, "recent_changes": changes,
            "stale_after_hours": stale_h, "wall_refresh_s": refresh}


@router.get("/dashboard/targets")
async def targets(user=Depends(viewer_or_kiosk)):
    rows = db.rows(await db.pool().fetch(
        """SELECT h.target_id, h.device_id, h.hostname, h.scope::text AS scope, h.vdom_name, h.customer_id,
                  h.customer_code, h.device_type, h.criticality, h.health::text AS health,
                  h.last_attempt_at, h.last_success_at, h.last_change_at, left(h.last_error, 200) AS last_error,
                  h.consecutive_failures
             FROM v_target_health h WHERE h.health <> 'disabled'
            ORDER BY CASE h.health WHEN 'failed' THEN 0 WHEN 'stale' THEN 1 WHEN 'running' THEN 2
                                   WHEN 'unknown' THEN 3 ELSE 4 END,
                     h.criticality, h.customer_code, h.hostname, h.vdom_name NULLS FIRST"""))
    return rows


@router.get("/events")
async def events(request: Request, user=Depends(viewer_or_kiosk)):
    """Server-Sent Events: repassa NOTIFY do PostgreSQL ao navegador."""
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=1000)

    def on_notify(_conn, _pid, _channel, payload):
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass

    async def gen():
        conn = await db.pool().acquire()
        try:
            await conn.add_listener(CHANNEL, on_notify)
            yield "retry: 5000\n\n"
            yield f"event: hello\ndata: {json.dumps({'user': user['username']})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"data: {payload}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            try:
                await conn.remove_listener(CHANNEL, on_notify)
            finally:
                await db.pool().release(conn)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
