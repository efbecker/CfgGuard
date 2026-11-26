"""Ativos, alvos (device/global/VDOM), versões, diff, download e jobs."""
from __future__ import annotations

import asyncio
import re

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import audit, db
from ..auth import require_operator, require_viewer
from ..services import backup, diff
from .util import build_insert, build_update, not_found, unique_error

router = APIRouter(prefix="/api", tags=["devices"])


class DeviceIn(BaseModel):
    customer_id: int
    device_type_id: int
    platform_id: int
    hostname: str = Field(min_length=1, max_length=200)
    mgmt_address: str = Field(min_length=1, max_length=255)
    port: int | None = Field(None, ge=1, le=65535)
    collection_method: str = Field(pattern="^(api|ssh)$")
    credential_id: int
    command_template_id: int | None = None
    api_verify_tls: bool = False
    schedule_id: int | None = None
    retention_policy_id: int | None = None
    criticality: int | None = Field(None, ge=1, le=4)
    site: str | None = None
    tags: list[str] = []
    enabled: bool = True
    notes: str | None = None


DEVICE_COLS = set(DeviceIn.model_fields)

DEVICE_LIST_SQL = """
SELECT d.id, d.hostname, d.mgmt_address, d.port, d.collection_method::text AS collection_method, d.enabled,
       d.customer_id, c.code AS customer_code, c.name AS customer_name,
       d.device_type_id, dt.name AS device_type, dt.icon AS device_type_icon,
       d.platform_id, p.vendor, p.name AS platform_name, d.os_version, d.serial_number, d.site, d.tags,
       coalesce(d.criticality, c.criticality) AS criticality,
       agg.targets, agg.health, agg.last_success_at, agg.last_attempt_at, agg.last_error
  FROM devices d
  JOIN customers c ON c.id=d.customer_id
  JOIN device_types dt ON dt.id=d.device_type_id
  JOIN platforms p ON p.id=d.platform_id
  LEFT JOIN LATERAL (
      SELECT count(*) AS targets,
             CASE WHEN bool_or(h.health='running') THEN 'running'
                  WHEN bool_or(h.health='failed') THEN 'failed'
                  WHEN bool_or(h.health='stale') THEN 'stale'
                  WHEN bool_or(h.health='unknown') THEN 'unknown'
                  WHEN bool_or(h.health='changed') THEN 'changed'
                  WHEN bool_and(h.health='disabled') THEN 'disabled'
                  ELSE 'ok' END AS health,
             min(h.last_success_at) AS last_success_at, max(h.last_attempt_at) AS last_attempt_at,
             max(h.last_error) AS last_error
        FROM v_target_health h WHERE h.device_id=d.id
  ) agg ON true
"""


@router.get("/devices")
async def list_devices(user=Depends(require_viewer), customer_id: int | None = None,
                       device_type_id: int | None = None, q: str | None = None, health: str | None = None):
    where, args = [], []
    if customer_id:
        args.append(customer_id)
        where.append(f"(d.customer_id=${len(args)} OR EXISTS (SELECT 1 FROM config_targets t WHERE t.device_id=d.id AND t.customer_id=${len(args)}))")
    if device_type_id:
        args.append(device_type_id)
        where.append(f"d.device_type_id=${len(args)}")
    if q:
        args.append(f"%{q}%")
        where.append(f"(d.hostname ILIKE ${len(args)} OR d.mgmt_address ILIKE ${len(args)} OR array_to_string(d.tags,' ') ILIKE ${len(args)})")
    sql = DEVICE_LIST_SQL + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY c.name, d.hostname"
    rows = db.rows(await db.pool().fetch(sql, *args))
    if health:
        rows = [r for r in rows if r["health"] == health]
    return rows


async def _device_detail(device_id: int) -> dict:
    r = await db.pool().fetchrow(DEVICE_LIST_SQL + " WHERE d.id=$1", device_id)
    if r is None:
        raise not_found("Ativo")
    d = dict(r)
    full = await db.pool().fetchrow("SELECT * FROM devices WHERE id=$1", device_id)
    d.update({k: full[k] for k in DEVICE_COLS})
    d["collection_method"] = full["collection_method"]
    d["targets"] = db.rows(await db.pool().fetch(
        """SELECT t.*, h.health AS effective_health, c.code AS customer_code, c.name AS customer_name,
                  (SELECT count(*) FROM config_versions v WHERE v.target_id=t.id) AS version_count
             FROM config_targets t JOIN v_target_health h ON h.target_id=t.id
             LEFT JOIN customers c ON c.id=t.customer_id
            WHERE t.device_id=$1 ORDER BY t.scope, t.vdom_name""", device_id))
    return d


@router.get("/devices/{device_id}")
async def get_device(device_id: int, user=Depends(require_viewer)):
    return await _device_detail(device_id)


async def _check_refs(conn, body: DeviceIn) -> None:
    drv = await conn.fetchval("SELECT driver FROM platforms WHERE id=$1", body.platform_id)
    if drv is None:
        raise HTTPException(400, "Plataforma inválida")
    kind = await conn.fetchval("SELECT kind::text FROM credentials WHERE id=$1", body.credential_id)
    if kind is None:
        raise HTTPException(400, "Credencial inválida")
    if body.collection_method == "api" and kind != "api_token":
        raise HTTPException(400, "Coleta via API exige uma credencial do tipo token de API")
    if body.collection_method == "ssh" and kind not in ("ssh_password", "ssh_key"):
        raise HTTPException(400, "Coleta via SSH exige credencial de senha SSH ou chave privada")
    if drv == "fortios_api" and body.collection_method != "api":
        raise HTTPException(400, "A plataforma FortiOS (API) usa o método de coleta API")
    if drv != "fortios_api" and body.collection_method == "api":
        raise HTTPException(400, "Esta plataforma coleta via SSH")


@router.post("/devices", status_code=201)
async def create_device(body: DeviceIn, request: Request, user=Depends(require_operator)):
    async with db.pool().acquire() as conn, conn.transaction():
        await _check_refs(conn, body)
        sql, args = build_insert("devices", body.model_dump(), DEVICE_COLS)
        try:
            r = await conn.fetchrow(sql, *args)
        except asyncpg.UniqueViolationError as e:
            raise HTTPException(409, "Já existe um ativo com esse hostname neste cliente") from e
        await conn.execute("INSERT INTO config_targets(device_id, scope) VALUES ($1, 'device')", r["id"])
    await audit.record("device.create", user=user, request=request, object_type="device", object_id=r["id"],
                       details={"hostname": body.hostname})
    return await _device_detail(r["id"])


@router.put("/devices/{device_id}")
async def update_device(device_id: int, body: DeviceIn, request: Request, user=Depends(require_operator)):
    async with db.pool().acquire() as conn, conn.transaction():
        await _check_refs(conn, body)
        sql, args = build_update("devices", body.model_dump(), DEVICE_COLS, touch=True)
        try:
            r = await conn.fetchrow(sql, device_id, *args)
        except asyncpg.UniqueViolationError as e:
            raise unique_error(e)
        if r is None:
            raise not_found("Ativo")
    await audit.record("device.update", user=user, request=request, object_type="device", object_id=device_id)
    return await _device_detail(device_id)


@router.delete("/devices/{device_id}")
async def delete_device(device_id: int, request: Request, user=Depends(require_operator)):
    from ..auth import ROLE_LEVEL, forbidden

    if ROLE_LEVEL[user["role"]] < ROLE_LEVEL["admin"]:
        raise forbidden("admin")
    async with db.pool().acquire() as conn, conn.transaction():
        await conn.execute("DELETE FROM jobs WHERE device_id=$1", device_id)
        n = await conn.execute("DELETE FROM devices WHERE id=$1", device_id)
    if n.endswith(" 0"):
        raise not_found("Ativo")
    await audit.record("device.delete", user=user, request=request, object_type="device", object_id=device_id)
    return {"ok": True}


@router.post("/devices/{device_id}/test")
async def test_device(device_id: int, request: Request, user=Depends(require_operator)):
    async with db.pool().acquire() as conn:
        try:
            res = await asyncio.wait_for(backup.test_device(conn, device_id), timeout=90)
        except asyncio.TimeoutError:
            return {"ok": False, "message": "Tempo esgotado no teste de conexão"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": str(e)}
    await audit.record("device.test_connection", user=user, request=request, object_type="device",
                       object_id=device_id, success=res.ok, details={"message": res.message})
    return {"ok": res.ok, "message": res.message, "details": res.details}


class BulkIn(BaseModel):
    device_ids: list[int]


@router.post("/devices/{device_id}/backup")
async def backup_now(device_id: int, request: Request, user=Depends(require_operator)):
    async with db.pool().acquire() as conn:
        if not await conn.fetchval("SELECT 1 FROM devices WHERE id=$1", device_id):
            raise not_found("Ativo")
        jid = await backup.enqueue_device_backup(conn, device_id, "manual", user["id"], priority=10, max_attempts=1)
        if jid is None:
            jid = await conn.fetchval(
                "SELECT id FROM jobs WHERE device_id=$1 AND status IN ('queued','running') ORDER BY id DESC LIMIT 1",
                device_id)
            # se estava aguardando na fila, antecipa
            await conn.execute("UPDATE jobs SET priority=10, run_after=now() WHERE id=$1 AND status='queued'", jid)
            await conn.execute("SELECT pg_notify('cfgguard_jobs', $1)", str(jid))
    await audit.record("job.manual_backup", user=user, request=request, object_type="device", object_id=device_id,
                       details={"job_id": jid})
    return {"job_id": jid}


@router.post("/devices/backup")
async def backup_bulk(body: BulkIn, request: Request, user=Depends(require_operator)):
    ids = []
    async with db.pool().acquire() as conn:
        for did in body.device_ids[:2000]:
            jid = await backup.enqueue_device_backup(conn, did, "manual", user["id"], priority=20, max_attempts=1)
            if jid:
                ids.append(jid)
    await audit.record("job.manual_backup", user=user, request=request, object_type="device",
                       details={"devices": len(body.device_ids), "queued": len(ids)})
    return {"queued": len(ids), "skipped": len(body.device_ids) - len(ids)}


# ------------------------------------------------------------------ alvos
class TargetPatch(BaseModel):
    customer_id: int | None = None
    retention_policy_id: int | None = None
    enabled: bool | None = None


@router.patch("/targets/{target_id}")
async def patch_target(target_id: int, body: TargetPatch, request: Request, user=Depends(require_operator)):
    data = body.model_dump(exclude_unset=True)
    sql, args = build_update("config_targets", data, {"customer_id", "retention_policy_id", "enabled"})
    r = await db.pool().fetchrow(sql, target_id, *args)
    if r is None:
        raise not_found("Alvo")
    await audit.record("target.update", user=user, request=request, object_type="target", object_id=target_id,
                       details={k: v for k, v in data.items()})
    return dict(r)


@router.delete("/targets/{target_id}")
async def delete_target(target_id: int, request: Request, user=Depends(require_operator)):
    r = await db.pool().fetchrow("SELECT scope::text AS scope, missing_since FROM config_targets WHERE id=$1", target_id)
    if r is None:
        raise not_found("Alvo")
    if r["scope"] != "vdom" or r["missing_since"] is None:
        raise HTTPException(400, "Só é possível remover VDOMs que não existem mais no equipamento")
    await db.pool().execute("DELETE FROM config_targets WHERE id=$1", target_id)
    await audit.record("target.delete", user=user, request=request, object_type="target", object_id=target_id)
    return {"ok": True}


# ------------------------------------------------------------------ versões
@router.get("/targets/{target_id}/versions")
async def list_versions(target_id: int, user=Depends(require_viewer), limit: int = Query(200, le=2000)):
    return db.rows(await db.pool().fetch(
        """SELECT v.id, v.target_id, encode(v.blob_sha256,'hex') AS sha256, v.captured_at, v.last_seen_at,
                  v.lines_added, v.lines_removed, v.os_version, v.is_pinned, v.comment, v.job_id,
                  b.size_bytes, b.line_count
             FROM config_versions v JOIN config_blobs b ON b.sha256=v.blob_sha256
            WHERE v.target_id=$1 ORDER BY v.captured_at DESC, v.id DESC LIMIT $2""", target_id, limit))


VERSION_SQL = """SELECT v.*, encode(v.blob_sha256,'hex') AS sha256, b.content, b.size_bytes, b.line_count,
       t.scope::text AS scope, t.vdom_name, t.device_id, d.hostname
  FROM config_versions v JOIN config_blobs b ON b.sha256=v.blob_sha256
  JOIN config_targets t ON t.id=v.target_id JOIN devices d ON d.id=t.device_id WHERE v.id=$1"""


async def _version(vid: int) -> dict:
    r = await db.pool().fetchrow(VERSION_SQL, vid)
    if r is None:
        raise not_found("Versão")
    d = dict(r)
    d.pop("blob_sha256", None)
    d.pop("raw_sha256", None)
    return d


@router.get("/versions/{vid}")
async def get_version(vid: int, request: Request, user=Depends(require_viewer)):
    v = await _version(vid)
    await audit.record("config.view", user=user, request=request, object_type="version", object_id=vid,
                       details={"device": v["hostname"], "scope": v["scope"], "vdom": v["vdom_name"]})
    return v


def _filename(v: dict) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", v["hostname"])
    if v["vdom_name"]:
        base += f"_vdom-{re.sub(r'[^A-Za-z0-9._-]+', '_', v['vdom_name'])}"
    elif v["scope"] == "global":
        base += "_global"
    return f"{base}_{v['captured_at']:%Y%m%d-%H%M%S}.conf"


@router.get("/versions/{vid}/download")
async def download_version(vid: int, request: Request, user=Depends(require_viewer)):
    v = await _version(vid)
    await audit.record("config.download", user=user, request=request, object_type="version", object_id=vid,
                       details={"device": v["hostname"], "scope": v["scope"], "vdom": v["vdom_name"]})
    return Response(v["content"], media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{_filename(v)}"'})


class VersionPatch(BaseModel):
    is_pinned: bool | None = None
    comment: str | None = None


@router.patch("/versions/{vid}")
async def patch_version(vid: int, body: VersionPatch, request: Request, user=Depends(require_operator)):
    data = body.model_dump(exclude_unset=True)
    sql, args = build_update("config_versions", data, {"is_pinned", "comment"})
    r = await db.pool().fetchrow(sql, vid, *args)
    if r is None:
        raise not_found("Versão")
    await audit.record("version.update", user=user, request=request, object_type="version", object_id=vid,
                       details=data)
    return {"ok": True}


@router.get("/diff")
async def get_diff(request: Request, user=Depends(require_viewer), left: int = Query(...), right: int = Query(...),
                   context: int | None = Query(5, ge=0, le=1000), full: bool = False):
    a, b = await _version(left), await _version(right)
    if a["target_id"] != b["target_id"]:
        # permitido (ex.: comparar VDOMs), mas sinalizado
        pass
    res = await asyncio.to_thread(diff.side_by_side, a["content"], b["content"], None if full else context)
    await audit.record("config.diff", user=user, request=request, object_type="version", object_id=f"{left}..{right}")
    meta = lambda v: {k: v[k] for k in ("id", "target_id", "captured_at", "hostname", "scope", "vdom_name",
                                          "sha256", "line_count", "os_version")}
    return {"left": meta(a), "right": meta(b), **res}


# ------------------------------------------------------------------ jobs
@router.get("/jobs")
async def list_jobs(user=Depends(require_viewer), device_id: int | None = None, status: str | None = None,
                    kind: str | None = None, limit: int = Query(200, le=1000)):
    where, args = [], []
    for col, val in (("j.device_id", device_id), ("j.status::text", status), ("j.kind::text", kind)):
        if val is not None:
            args.append(val)
            where.append(f"{col}=${len(args)}")
    args.append(limit)
    sql = f"""SELECT j.id, j.kind::text AS kind, j.status::text AS status, j.trigger::text AS trigger, j.device_id,
                     d.hostname, c.code AS customer_code, u.username AS requested_by, j.attempt, j.max_attempts,
                     j.queued_at, j.started_at, j.finished_at, j.duration_ms, j.error_message, j.run_after
                FROM jobs j LEFT JOIN devices d ON d.id=j.device_id LEFT JOIN customers c ON c.id=d.customer_id
                LEFT JOIN users u ON u.id=j.requested_by
               {'WHERE ' + ' AND '.join(where) if where else ''}
               ORDER BY j.id DESC LIMIT ${len(args)}"""
    return db.rows(await db.pool().fetch(sql, *args))


@router.get("/jobs/{jid}")
async def get_job(jid: int, user=Depends(require_viewer)):
    r = await db.pool().fetchrow(
        """SELECT j.*, j.kind::text AS kind, j.status::text AS status, j.trigger::text AS trigger,
                  d.hostname, u.username AS requested_by_name
             FROM jobs j LEFT JOIN devices d ON d.id=j.device_id LEFT JOIN users u ON u.id=j.requested_by
            WHERE j.id=$1""", jid)
    if r is None:
        raise not_found("Job")
    out = dict(r)
    out["targets"] = db.rows(await db.pool().fetch(
        """SELECT r.*, r.status::text AS status, t.scope::text AS scope, t.vdom_name FROM job_target_results r
             JOIN config_targets t ON t.id=r.target_id WHERE r.job_id=$1 ORDER BY t.scope, t.vdom_name""", jid))
    return out


@router.post("/jobs/{jid}/cancel")
async def cancel_job(jid: int, request: Request, user=Depends(require_operator)):
    n = await db.pool().execute(
        "UPDATE jobs SET status='cancelled', finished_at=now() WHERE id=$1 AND status='queued'", jid)
    if n.endswith(" 0"):
        raise HTTPException(400, "Só é possível cancelar jobs que ainda estão na fila")
    await audit.record("job.cancel", user=user, request=request, object_type="job", object_id=jid)
    return {"ok": True}
