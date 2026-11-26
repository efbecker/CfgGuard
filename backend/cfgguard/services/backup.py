"""Executa a coleta de um ativo e grava versões com deduplicação."""
from __future__ import annotations

import asyncio
import logging
import time

from .. import db
from ..security import crypto
from ..collectors import CollectionError, get_driver
from ..collectors.base import Credential, DeviceContext, Template
from ..collectors.normalize import digest, normalize
from . import diff
from .events import notify

log = logging.getLogger(__name__)

DEVICE_SQL = """
SELECT d.*, p.driver, p.vendor, p.name AS platform_name, p.supports_vdoms,
       c.kind::text AS cred_kind, c.username AS cred_username, c.secret_enc, c.secret_nonce,
       c.extra_enc, c.extra_nonce,
       t.pre_commands, t.commands, t.prompt_pattern, t.pager_pattern, t.enable_command,
       t.strip_patterns, t.timeout_seconds
  FROM devices d
  JOIN platforms p ON p.id = d.platform_id
  JOIN credentials c ON c.id = d.credential_id
  LEFT JOIN command_templates t ON t.id = coalesce(d.command_template_id, p.default_template_id)
 WHERE d.id = $1
"""


async def build_context(conn, device_id: int) -> tuple[DeviceContext, dict]:
    r = await conn.fetchrow(DEVICE_SQL, device_id)
    if r is None:
        raise CollectionError("Ativo não encontrado")
    d = dict(r)
    secret = crypto.decrypt(d["secret_enc"], d["secret_nonce"])
    extra = crypto.decrypt(d["extra_enc"], d["extra_nonce"]) if d["extra_enc"] else None
    timeout = await db.get_setting("worker.ssh_timeout_s", 30, conn=conn)
    ctx = DeviceContext(
        device_id=d["id"],
        hostname=d["hostname"],
        address=d["mgmt_address"],
        port=d["port"],
        method=d["collection_method"],
        credential=Credential(d["cred_kind"], d["cred_username"], secret, extra),
        template=Template(
            pre_commands=d["pre_commands"] or [],
            commands=d["commands"] or [],
            prompt_pattern=d["prompt_pattern"],
            pager_pattern=d["pager_pattern"],
            enable_command=d["enable_command"],
            strip_patterns=d["strip_patterns"] or [],
            timeout_seconds=d["timeout_seconds"] or 120,
        ),
        verify_tls=d["api_verify_tls"],
        connect_timeout=int(timeout),
        options={"legacy_algorithms": "legacy-ssh" in (d["tags"] or [])},
    )
    return ctx, d


async def test_device(conn, device_id: int):
    ctx, d = await build_context(conn, device_id)
    return await get_driver(d["driver"]).test_connection(ctx)


async def _get_or_create_target(conn, device_id: int, scope: str, vdom: str | None) -> dict:
    r = await conn.fetchrow(
        "SELECT * FROM config_targets WHERE device_id=$1 AND scope=$2 AND coalesce(vdom_name,'')=coalesce($3,'')",
        device_id, scope, vdom,
    )
    if r:
        return dict(r)
    r = await conn.fetchrow(
        "INSERT INTO config_targets(device_id, scope, vdom_name) VALUES ($1,$2,$3) RETURNING *",
        device_id, scope, vdom,
    )
    return dict(r)


async def _store_artifact(conn, job_id: int, target: dict, content: str, strip, mask_enc: bool,
                          os_version: str | None) -> tuple[str, int | None, bool]:
    normalized = normalize(content, strip, mask_enc)
    h = digest(normalized)
    raw = content if content.endswith("\n") else content + "\n"
    last = await conn.fetchrow(
        """SELECT v.id, v.blob_sha256, b.content FROM config_versions v JOIN config_blobs b ON b.sha256=v.blob_sha256
            WHERE v.target_id=$1 ORDER BY v.captured_at DESC, v.id DESC LIMIT 1""",
        target["id"],
    )
    if last and bytes(last["blob_sha256"]) == h:
        await conn.execute("UPDATE config_versions SET last_seen_at=now() WHERE id=$1", last["id"])
        return "unchanged", last["id"], False
    await conn.execute(
        """INSERT INTO config_blobs(sha256, content, size_bytes, line_count) VALUES ($1,$2,$3,$4)
           ON CONFLICT (sha256) DO NOTHING""",
        h, raw, len(raw.encode()), raw.count("\n"),
    )
    added = removed = None
    if last:
        added, removed = await asyncio.to_thread(diff.stats, last["content"], raw)
    else:
        added, removed = raw.count("\n"), 0
    vid = await conn.fetchval(
        """INSERT INTO config_versions(target_id, blob_sha256, raw_sha256, job_id, previous_id,
                                       lines_added, lines_removed, os_version)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8) RETURNING id""",
        target["id"], h, digest(raw), job_id, last["id"] if last else None, added, removed, os_version,
    )
    return "success", vid, True


async def _mark_target(conn, target_id: int, ok: bool, changed: bool, error: str | None) -> None:
    if ok:
        await conn.execute(
            """UPDATE config_targets SET health=$2, last_attempt_at=now(), last_success_at=now(),
                   last_change_at=CASE WHEN $3 THEN now() ELSE last_change_at END,
                   last_error=NULL, consecutive_failures=0, missing_since=NULL WHERE id=$1""",
            target_id, "changed" if changed else "ok", changed,
        )
    else:
        await conn.execute(
            """UPDATE config_targets SET health='failed', last_attempt_at=now(), last_error=$2,
                   consecutive_failures=consecutive_failures+1 WHERE id=$1""",
            target_id, (error or "")[:2000],
        )


async def run_device_backup(job: dict) -> tuple[str, str | None, list[str]]:
    """Retorna (status, erro, linhas de log)."""
    pool = db.pool()
    device_id = job["device_id"]
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE config_targets SET health='running' WHERE device_id=$1 AND enabled", device_id
        )
        await notify(conn, "device", device_id=device_id, health="running")
        try:
            ctx, d = await build_context(conn, device_id)
        except Exception as e:  # noqa: BLE001
            await _fail_all(conn, device_id, str(e))
            return "failed", str(e), []
        mask_enc = bool(await db.get_setting("normalize.fortios_enc", True, conn=conn)) and d["vendor"] == "Fortinet"

    driver = get_driver(d["driver"])
    t0 = time.monotonic()
    try:
        result = await asyncio.wait_for(driver.collect(ctx), timeout=max(ctx.template.timeout_seconds * 3, 180))
    except asyncio.TimeoutError:
        err = "Tempo total da coleta esgotado"
        async with pool.acquire() as conn:
            await _fail_all(conn, device_id, err)
        return "timeout", err, ctx.log
    except CollectionError as e:
        async with pool.acquire() as conn:
            await _fail_all(conn, device_id, str(e))
        return "failed", str(e), ctx.log
    except Exception as e:  # noqa: BLE001
        log.exception("Erro inesperado coletando ativo %s", device_id)
        err = f"Erro interno: {type(e).__name__}: {e}"
        async with pool.acquire() as conn:
            await _fail_all(conn, device_id, err)
        return "failed", err, ctx.log
    ctx.note(f"Coleta concluída em {time.monotonic() - t0:.1f}s")

    statuses = []
    async with pool.acquire() as conn, conn.transaction():
        if result.discovered_vdoms is not None:
            # equipamento multi-VDOM: o alvo 'device' vira 'global' preservando o histórico
            has_global = await conn.fetchval(
                "SELECT 1 FROM config_targets WHERE device_id=$1 AND scope='global'", device_id)
            if not has_global:
                await conn.execute(
                    "UPDATE config_targets SET scope='global' WHERE device_id=$1 AND scope='device'", device_id)
            await conn.execute(
                """UPDATE config_targets SET missing_since=coalesce(missing_since, now())
                    WHERE device_id=$1 AND scope='vdom' AND NOT (vdom_name = ANY($2::text[]))""",
                device_id, result.discovered_vdoms,
            )
        for art in result.artifacts:
            target = await _get_or_create_target(conn, device_id, art.scope, art.vdom_name)
            if not target["enabled"]:
                continue
            if not art.content.strip():
                err = "Coleta deste VDOM falhou" if art.vdom_name else "Saída vazia"
                await _mark_target(conn, target["id"], False, False, err)
                await conn.execute(
                    "INSERT INTO job_target_results(job_id, target_id, status, error_message) VALUES ($1,$2,'failed',$3)",
                    job["id"], target["id"], err)
                statuses.append("failed")
                continue
            st, vid, changed = await _store_artifact(conn, job["id"], target, art.content,
                                                     ctx.template.strip_patterns, mask_enc, art.os_version)
            await _mark_target(conn, target["id"], True, changed, None)
            await conn.execute(
                """INSERT INTO job_target_results(job_id, target_id, status, version_id, changed)
                   VALUES ($1,$2,$3,$4,$5)""",
                job["id"], target["id"], st, vid, changed)
            statuses.append("changed" if changed else "unchanged")
            label = art.scope + (f" {art.vdom_name}" if art.vdom_name else "")
            ctx.note(f"{label}: {'nova versão' if changed else 'sem alteração'}")
        await conn.execute(
            "UPDATE devices SET os_version=coalesce($2, os_version), serial_number=coalesce($3, serial_number) WHERE id=$1",
            device_id, result.os_version, result.serial_number,
        )
        await notify(conn, "device", device_id=device_id)
    if not statuses:
        return "failed", "Nenhum alvo coletado", ctx.log
    if all(s == "failed" for s in statuses):
        return "failed", "Todos os alvos falharam", ctx.log
    if "failed" in statuses:
        return "partial", "Alguns alvos falharam", ctx.log
    return ("success" if "changed" in statuses else "unchanged"), None, ctx.log


async def _fail_all(conn, device_id: int, error: str) -> None:
    await conn.execute(
        """UPDATE config_targets SET health='failed', last_attempt_at=now(), last_error=$2,
               consecutive_failures=consecutive_failures+1 WHERE device_id=$1 AND enabled""",
        device_id, error[:2000],
    )
    await notify(conn, "device", device_id=device_id, health="failed")


async def enqueue_device_backup(conn, device_id: int, trigger: str, user_id: int | None = None,
                                priority: int = 100, max_attempts: int = 3, delay_s: int = 0,
                                schedule_id: int | None = None) -> int | None:
    jid = await conn.fetchval(
        """INSERT INTO jobs(kind, trigger, device_id, requested_by, priority, max_attempts, run_after, schedule_id)
           VALUES ('device_backup', $1, $2, $3, $4, $5, now() + make_interval(secs => $6), $7)
           ON CONFLICT (device_id, kind) WHERE status IN ('queued','running') DO NOTHING
           RETURNING id""",
        trigger, device_id, user_id, priority, max_attempts, float(delay_s), schedule_id,
    )
    if jid:
        await conn.execute("SELECT pg_notify('cfgguard_jobs', $1)", str(jid))
    return jid


async def enqueue_system_job(conn, kind: str, trigger: str, user_id: int | None = None, params=None) -> int:
    jid = await conn.fetchval(
        """INSERT INTO jobs(kind, trigger, requested_by, priority, max_attempts, params)
           VALUES ($1, $2, $3, 50, 1, $4) RETURNING id""",
        kind, trigger, user_id, params or {},
    )
    await conn.execute("SELECT pg_notify('cfgguard_jobs', $1)", str(jid))
    return jid
