"""Pool asyncpg compartilhado + migrações SQL numeradas."""
from __future__ import annotations

import json
import logging
from importlib import resources

import asyncpg

log = logging.getLogger(__name__)
_pool: asyncpg.Pool | None = None


async def _init_conn(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
    await conn.set_type_codec("json", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def normalize_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


async def connect(url: str, min_size: int = 1, max_size: int = 10) -> asyncpg.Pool:
    global _pool
    if _pool is not None:
        await _pool.close()
    _pool = await asyncpg.create_pool(
        normalize_dsn(url), min_size=min_size, max_size=max_size, init=_init_conn, command_timeout=60
    )
    return _pool


async def close() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("Banco de dados não configurado")
    return _pool


def is_connected() -> bool:
    return _pool is not None


async def test_dsn(url: str) -> str:
    conn = await asyncpg.connect(normalize_dsn(url), timeout=10)
    try:
        return await conn.fetchval("SHOW server_version")
    finally:
        await conn.close()


async def migrate(conn: asyncpg.Connection) -> list[str]:
    """Aplica migrações pendentes de cfgguard/migrations/NNNN_*.sql em transação."""
    await conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    await conn.execute("SELECT pg_advisory_lock(727001)")
    try:
        done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
        files = sorted(
            (f for f in resources.files("cfgguard.migrations").iterdir() if f.name.endswith(".sql")),
            key=lambda f: f.name,
        )
        applied = []
        for f in files:
            version = f.name.split("_", 1)[0]
            if version in done:
                continue
            log.info("Aplicando migração %s", f.name)
            async with conn.transaction():
                await conn.execute(f.read_text())
                await conn.execute("INSERT INTO schema_migrations(version) VALUES ($1)", version)
            applied.append(f.name)
        return applied
    finally:
        await conn.execute("SELECT pg_advisory_unlock(727001)")


async def get_setting(key: str, default=None, conn=None):
    c = conn or pool()
    v = await c.fetchval("SELECT value FROM app_settings WHERE key=$1", key)
    return default if v is None else v


async def set_setting(key: str, value, user_id: int | None = None, conn=None) -> None:
    c = conn or pool()
    await c.execute(
        """INSERT INTO app_settings(key, value, updated_by) VALUES ($1, $2, $3)
           ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_by=EXCLUDED.updated_by, updated_at=now()""",
        key, value, user_id,
    )


def row(r) -> dict | None:
    return dict(r) if r is not None else None


def rows(rs) -> list[dict]:
    return [dict(r) for r in rs]
