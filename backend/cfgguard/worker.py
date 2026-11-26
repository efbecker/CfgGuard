"""Worker assíncrono: consome a fila `jobs` com SKIP LOCKED e executa coletas em paralelo.

Uso: python -m cfgguard.worker   (systemd: cfgguard-worker@N.service)
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket

from . import db
from .security import redact
from .services import backup, dbbackup, retention
from .services.events import notify
from .settings import db_env_mtime, load_settings

log = logging.getLogger("cfgguard.worker")

DEQUEUE_SQL = """
UPDATE jobs SET status='running', started_at=now(), heartbeat_at=now(), worker_id=$1, attempt=attempt+1
 WHERE id = (SELECT id FROM jobs WHERE status='queued' AND run_after <= now()
              ORDER BY priority, run_after, id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING *
"""


class Worker:
    def __init__(self) -> None:
        self.id = f"{socket.gethostname()}:{os.getpid()}"
        self.settings = load_settings()
        self.sem = asyncio.Semaphore(self.settings.worker_concurrency)
        self.wake = asyncio.Event()
        self.stopping = False
        self.running: set[int] = set()
        self.tasks: set[asyncio.Task] = set()

    async def wait_for_database(self) -> None:
        while not self.stopping:
            self.settings = load_settings()
            if self.settings.db_configured:
                try:
                    await db.connect(self.settings.database_url, max_size=max(4, self.settings.worker_concurrency // 4))
                    return
                except Exception as e:  # noqa: BLE001
                    log.warning("Banco indisponível (%s); nova tentativa em 10s", e)
            else:
                log.info("Banco ainda não configurado (assistente de setup); aguardando...")
            await asyncio.sleep(10)

    async def listen(self) -> None:
        conn = await db.pool().acquire()
        try:
            await conn.add_listener("cfgguard_jobs", lambda *_: self.wake.set())
            while not self.stopping:
                await asyncio.sleep(3600)
        finally:
            await db.pool().release(conn)

    async def heartbeat(self) -> None:
        while not self.stopping:
            await asyncio.sleep(30)
            if self.running:
                try:
                    await db.pool().execute(
                        "UPDATE jobs SET heartbeat_at=now() WHERE id = ANY($1::bigint[])", list(self.running))
                except Exception:  # noqa: BLE001
                    log.exception("Falha no heartbeat")

    async def watch_config(self) -> None:
        """Se o DSN mudar (novo banco provisionado), encerra; o systemd reinicia com a nova configuração."""
        start = db_env_mtime()
        while not self.stopping:
            await asyncio.sleep(10)
            if db_env_mtime() != start:
                log.warning("Configuração do banco alterada; reiniciando o worker")
                self.stopping = True
                self.wake.set()

    async def run(self) -> None:
        await self.wait_for_database()
        if self.stopping:
            return
        log.info("Worker %s iniciado (concorrência %d)", self.id, self.settings.worker_concurrency)
        aux = [asyncio.create_task(self.listen()), asyncio.create_task(self.heartbeat()),
               asyncio.create_task(self.watch_config())]
        try:
            while not self.stopping:
                await self.sem.acquire()
                job = None
                try:
                    job = await db.pool().fetchrow(DEQUEUE_SQL, self.id)
                except Exception:  # noqa: BLE001
                    log.exception("Erro ao buscar job")
                if job is None:
                    self.sem.release()
                    self.wake.clear()
                    try:
                        await asyncio.wait_for(self.wake.wait(), timeout=5)
                    except asyncio.TimeoutError:
                        pass
                    continue
                job = dict(job)
                self.running.add(job["id"])
                t = asyncio.create_task(self.execute(job))
                self.tasks.add(t)
                t.add_done_callback(self.tasks.discard)
        finally:
            for t in aux:
                t.cancel()
            if self.tasks:
                log.info("Aguardando %d jobs em execução...", len(self.tasks))
                await asyncio.wait(self.tasks, timeout=120)

    async def execute(self, job: dict) -> None:
        status, error, lines, params = "failed", None, [], None
        try:
            await notify(db.pool(), "job", id=job["id"], kind=job["kind"], device_id=job["device_id"], status="running")
            if job["kind"] == "device_backup":
                status, error, lines = await backup.run_device_backup(job)
            elif job["kind"] == "retention_purge":
                async with db.pool().acquire() as conn:
                    res = await retention.purge(conn)
                status, lines, params = "success", [f"Expurgo: {res}"], res
            elif job["kind"] == "db_backup":
                async with db.pool().acquire() as conn:
                    res = await dbbackup.run_backup(conn, job["id"], job["trigger"], job["requested_by"])
                status = res["status"]
                error = res.get("error")
                lines = [f"Backup do banco: {res}"]
            else:
                error = f"Tipo de job não suportado: {job['kind']}"
        except Exception as e:  # noqa: BLE001
            log.exception("Job %s falhou", job["id"])
            error = f"{type(e).__name__}: {e}"
        finally:
            try:
                await self.finish(job, status, error, lines, params)
            finally:
                self.running.discard(job["id"])
                self.sem.release()

    async def finish(self, job: dict, status: str, error: str | None, lines: list[str], params) -> None:
        text = redact("\n".join(lines))
        retry = status in ("failed", "timeout") and job["attempt"] < job["max_attempts"] and job["kind"] == "device_backup"
        if retry:
            delay = 60 * (2 ** (job["attempt"] - 1))
            await db.pool().execute(
                """UPDATE jobs SET status='queued', run_after=now() + make_interval(secs => $2), worker_id=NULL,
                       error_message=$3, log=coalesce(log || E'\\n', '') || $4 WHERE id=$1""",
                job["id"], float(delay), error, f"[tentativa {job['attempt']}] {error}\n{text}")
            log.info("Job %s (%s) falhou, nova tentativa em %ss: %s", job["id"], job["kind"], delay, error)
        else:
            await db.pool().execute(
                """UPDATE jobs SET status=$2, finished_at=now(), error_message=$3,
                       duration_ms = (extract(epoch FROM now() - started_at) * 1000)::int,
                       log=coalesce(log || E'\\n', '') || $4,
                       params = CASE WHEN $5::jsonb IS NULL THEN params ELSE params || $5::jsonb END
                 WHERE id=$1""",
                job["id"], status, error, text, params)
            log.info("Job %s (%s) → %s %s", job["id"], job["kind"], status, error or "")
        await notify(db.pool(), "job", id=job["id"], kind=job["kind"], device_id=job["device_id"],
                     status="queued" if retry else status)


def setup_logging() -> None:
    logging.basicConfig(level=load_settings().log_level,
                        format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("asyncssh").setLevel(logging.WARNING)


async def main() -> None:
    setup_logging()
    w = Worker()
    loop = asyncio.get_running_loop()

    def stop() -> None:
        w.stopping = True
        w.wake.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop)
    await w.run()
    await db.close()


if __name__ == "__main__":
    asyncio.run(main())
