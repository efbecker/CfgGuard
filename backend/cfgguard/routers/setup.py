"""Assistente de primeira execução e (re)provisionamento do banco."""
from __future__ import annotations

import asyncio
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import __version__, audit, db, provisioning
from ..auth import create_session, hash_password, require_admin
from ..settings import load_settings

router = APIRouter(prefix="/api", tags=["setup"])


async def _needs_admin() -> bool:
    if not db.is_connected():
        return True
    try:
        return not await db.pool().fetchval("SELECT EXISTS (SELECT 1 FROM users WHERE role='admin' AND is_active)")
    except Exception:  # noqa: BLE001
        return True


def _check_token(token: str | None) -> None:
    s = load_settings()
    try:
        expected = s.setup_token_file.read_text().strip()
    except OSError:
        raise HTTPException(403, "Token de setup indisponível. Rode novamente o install.sh para gerar um novo.")
    if not token or not secrets.compare_digest(token.strip(), expected):
        raise HTTPException(403, "Token de setup inválido")


async def _setup_allowed(token: str | None) -> None:
    if not await _needs_admin():
        raise HTTPException(409, "O setup já foi concluído. Use Administração → Banco de dados.")
    _check_token(token)


@router.get("/setup/status")
async def status():
    s = load_settings()
    return {"version": __version__, "db_configured": s.db_configured, "db_connected": db.is_connected(),
            "needs_admin": await _needs_admin()}


class TokenIn(BaseModel):
    token: str


@router.post("/setup/verify-token")
async def verify_token(body: TokenIn):
    await _setup_allowed(body.token)
    return {"ok": True}


class ProvisionIn(BaseModel):
    mode: str = Field(pattern="^(local|remote_ssh|existing)$")
    token: str | None = None
    dbname: str = Field("cfgguard", pattern="^[a-z_][a-z0-9_]{0,62}$")
    dbuser: str = Field("cfgguard", pattern="^[a-z_][a-z0-9_]{0,62}$")
    # remoto
    host: str | None = None
    ssh_port: int | None = 22
    ssh_user: str | None = None
    ssh_password: str | None = None
    ssh_key: str | None = None
    ssh_key_passphrase: str | None = None
    sudo_password: str | None = None
    allow_cidr: str | None = None
    db_host: str | None = None
    db_port: int | None = None
    migrate_data: bool = False
    # existente
    dsn: str | None = None


async def _on_ready(app, dsn: str) -> None:
    from ..main import connect_database

    await connect_database(app, dsn)


async def _start(body: ProvisionIn, request: Request):
    if body.mode == "remote_ssh" and not (body.host and body.ssh_user and (body.ssh_password or body.ssh_key)):
        raise HTTPException(400, "Informe host, usuário SSH e senha ou chave privada")
    if body.mode == "existing" and not body.dsn:
        raise HTTPException(400, "Informe a string de conexão (postgresql://usuario:senha@host:5432/banco)")
    if body.mode == "existing":
        try:
            await db.test_dsn(body.dsn)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"Falha ao conectar: {e}")
    try:
        run = await provisioning.start(body.mode, body.model_dump(),
                                       on_ready=lambda dsn: _on_ready(request.app, dsn))
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return run.as_dict()


@router.post("/setup/provision")
async def setup_provision(body: ProvisionIn, request: Request):
    await _setup_allowed(body.token)
    return await _start(body, request)


@router.post("/admin/database/provision")
async def admin_provision(body: ProvisionIn, request: Request, user=Depends(require_admin)):
    res = await _start(body, request)
    await audit.record("database.provision", user=user, request=request,
                       details={"mode": body.mode, "host": body.host})
    return res


@router.get("/admin/database")
async def admin_database(user=Depends(require_admin)):
    info = await db.pool().fetchrow(
        """SELECT current_database() AS database, current_user AS "user", inet_server_addr()::text AS server_addr,
                  inet_server_port() AS server_port, version() AS version,
                  pg_size_pretty(pg_database_size(current_database())) AS size,
                  (SELECT pg_size_pretty(pg_total_relation_size('config_blobs'))) AS blobs_size,
                  (SELECT count(*) FROM config_versions) AS versions,
                  (SELECT count(*) FROM config_blobs) AS blobs""")
    runs = db.rows(await db.pool().fetch(
        "SELECT id, mode, target_host, pg_version, status, started_at, finished_at FROM provisioning_runs ORDER BY id DESC LIMIT 20"))
    return {"info": dict(info), "runs": runs}


@router.get("/setup/provision/{run_id}/stream")
async def stream(run_id: str, request: Request, token: str | None = Query(None)):
    run = provisioning.RUNS.get(run_id)
    if run is None:
        raise HTTPException(404, "Execução não encontrada")
    if await _needs_admin():
        _check_token(token)
    else:
        from ..auth import ROLE_LEVEL, current_user

        u = await current_user(request)
        if ROLE_LEVEL[u["role"]] < ROLE_LEVEL["admin"]:
            raise HTTPException(403, "Requer perfil Administrador")

    async def gen():
        import json

        sent = 0
        while True:
            while sent < len(run.lines):
                yield f"data: {json.dumps({'line': run.lines[sent]})}\n\n"
                sent += 1
            if run.status != "running":
                yield f"event: done\ndata: {json.dumps({'status': run.status})}\n\n"
                return
            if await request.is_disconnected():
                return
            ev = run.changed
            try:
                await asyncio.wait_for(ev.wait(), timeout=15)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class AdminIn(BaseModel):
    token: str
    username: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=10)
    display_name: str | None = None


@router.post("/setup/admin")
async def create_admin(body: AdminIn, request: Request, response: Response):
    await _setup_allowed(body.token)
    if not db.is_connected():
        raise HTTPException(400, "Configure o banco de dados primeiro")
    uid = await db.pool().fetchval(
        """INSERT INTO users(username, display_name, auth_source, password_hash, role)
           VALUES ($1,$2,'local',$3,'admin')
           ON CONFLICT (username) DO UPDATE SET password_hash=EXCLUDED.password_hash, role='admin', is_active=true
           RETURNING id""", body.username, body.display_name, hash_password(body.password))
    await create_session(uid, request, response)
    await audit.record("setup.admin_created", request=request, username=body.username, object_type="user", object_id=uid)
    return {"ok": True}
