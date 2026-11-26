"""Agendador: enfileira backups conforme agendas cron, expurgo e backup do banco.

Um único agendador ativo (advisory lock). Uso: python -m cfgguard.scheduler
"""
from __future__ import annotations

import asyncio
import logging
import random
import signal
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from croniter import croniter

from . import db
from .services.backup import enqueue_device_backup, enqueue_system_job
from .worker import setup_logging
from .settings import db_env_mtime, load_settings

log = logging.getLogger("cfgguard.scheduler")
LOCK_ID = 727002
TICK_S = 20


def next_run(expr: str, tz: str = "America/Sao_Paulo", base: datetime | None = None) -> datetime:
    zone = ZoneInfo(tz)
    base = (base or datetime.now(timezone.utc)).astimezone(zone)
    return croniter(expr, base).get_next(datetime).astimezone(timezone.utc)


async def tick(conn) -> None:
    now = datetime.now(timezone.utc)
    default_sched = await db.get_setting("backup.default_schedule_id", None, conn=conn)

    # 1) agendas de backup
    for s in await conn.fetch("SELECT * FROM schedules WHERE enabled"):
        if s["next_run_at"] is None:
            await conn.execute("UPDATE schedules SET next_run_at=$2 WHERE id=$1", s["id"],
                               next_run(s["cron_expr"], s["timezone"]))
            continue
        if s["next_run_at"] > now:
            continue
        devices = await conn.fetch(
            "SELECT id FROM devices WHERE enabled AND coalesce(schedule_id, $2) = $1", s["id"], default_sched)
        n = 0
        for d in devices:
            jitter = random.randint(0, max(0, s["jitter_seconds"]))
            if await enqueue_device_backup(conn, d["id"], "schedule", delay_s=jitter, schedule_id=s["id"]):
                n += 1
        await conn.execute("UPDATE schedules SET last_run_at=now(), next_run_at=$2 WHERE id=$1",
                           s["id"], next_run(s["cron_expr"], s["timezone"]))
        log.info("Agenda %r: %d backups enfileirados", s["name"], n)

    # 2) rotinas do sistema
    await _system_cron(conn, "retention_purge", await db.get_setting("retention.purge_cron", "30 4 * * *", conn=conn))
    if await db.get_setting("dbbackup.enabled", True, conn=conn):
        await _system_cron(conn, "db_backup", await db.get_setting("dbbackup.cron", "15 1 * * *", conn=conn))

    # 3) recupera jobs de workers mortos (sem heartbeat há 3 min)
    rows = await conn.fetch(
        """UPDATE jobs SET status = CASE WHEN attempt < max_attempts THEN 'queued'::job_status ELSE 'failed'::job_status END,
                  worker_id=NULL, error_message='Worker interrompido durante a execução',
                  finished_at = CASE WHEN attempt < max_attempts THEN NULL ELSE now() END
            WHERE status='running' AND heartbeat_at < now() - interval '3 minutes' RETURNING id""")
    if rows:
        log.warning("Recuperados %d jobs órfãos", len(rows))
        await conn.execute("SELECT pg_notify('cfgguard_jobs', 'reaped')")
        await conn.execute(
            """UPDATE config_targets t SET health='failed', last_error='Worker interrompido'
                WHERE health='running' AND NOT EXISTS (
                  SELECT 1 FROM jobs j WHERE j.device_id=t.device_id AND j.status IN ('queued','running'))""")


async def _system_cron(conn, kind: str, expr: str) -> None:
    key = f"scheduler.next.{kind}"
    nxt = await db.get_setting(key, None, conn=conn)
    now = datetime.now(timezone.utc)
    if nxt is None or not croniter.is_valid(expr):
        if croniter.is_valid(expr):
            await db.set_setting(key, next_run(expr).isoformat(), conn=conn)
        return
    if datetime.fromisoformat(nxt) > now:
        return
    await enqueue_system_job(conn, kind, "schedule")
    await db.set_setting(key, next_run(expr).isoformat(), conn=conn)
    log.info("Rotina %s enfileirada", kind)


async def main() -> None:
    setup_logging()
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopping.set)

    while not stopping.is_set():
        s = load_settings()
        if not s.db_configured:
            log.info("Banco ainda não configurado; aguardando...")
            await _sleep(stopping, 10)
            continue
        try:
            mtime = db_env_mtime()
            await db.connect(s.database_url, max_size=3)
            async with db.pool().acquire() as lock_conn:
                while not stopping.is_set():
                    if await lock_conn.fetchval("SELECT pg_try_advisory_lock($1)", LOCK_ID):
                        break
                    await _sleep(stopping, TICK_S)
                log.info("Agendador ativo")
                while not stopping.is_set():
                    try:
                        async with db.pool().acquire() as conn:
                            await tick(conn)
                    except Exception:  # noqa: BLE001
                        log.exception("Erro no ciclo do agendador")
                    await _sleep(stopping, TICK_S)
                    if db_env_mtime() != mtime:
                        log.warning("Configuração do banco alterada; reconectando")
                        break
        except Exception as e:  # noqa: BLE001
            log.warning("Banco indisponível (%s); nova tentativa em 10s", e)
            await _sleep(stopping, 10)
        finally:
            await db.close()


async def _sleep(ev: asyncio.Event, s: float) -> None:
    try:
        await asyncio.wait_for(ev.wait(), timeout=s)
    except asyncio.TimeoutError:
        pass


if __name__ == "__main__":
    asyncio.run(main())
