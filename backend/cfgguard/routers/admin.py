"""Administração: usuários, LDAP, configurações, agendas, retenção, auditoria, kiosk, backup do banco, HTTPS."""
from __future__ import annotations

import asyncio
import secrets
from pathlib import Path

import asyncpg
from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import audit, db, ldap_auth
from ..auth import SESSION_COOKIE, hash_password, require_admin, require_operator, require_viewer, sha256
from ..scheduler import next_run
from ..security import crypto
from ..security import filecrypt
from ..services import dbbackup, tls
from ..services.backup import enqueue_system_job
from ..settings import load_settings
from .util import build_insert, build_update, fk_error, not_found, unique_error

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ------------------------------------------------------------------ usuários
class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=100)
    display_name: str | None = None
    email: str | None = None
    role: str = Field(pattern="^(admin|operator|viewer)$")
    is_active: bool = True
    password: str | None = None
    role_from_ldap: bool | None = None
    auth_source: str = Field("local", pattern="^(local|ldap)$")


USER_PUBLIC = """SELECT id, username, display_name, email, auth_source::text AS auth_source, role::text AS role,
       role_from_ldap, is_active, last_login_at, created_at FROM users"""


@router.get("/users")
async def list_users(user=Depends(require_admin)):
    return db.rows(await db.pool().fetch(USER_PUBLIC + " ORDER BY username"))


@router.post("/users", status_code=201)
async def create_user(body: UserIn, request: Request, user=Depends(require_admin)):
    if body.auth_source == "ldap":
        return await _create_ldap_user(body, request, user)
    if not body.password or len(body.password) < 10:
        raise HTTPException(400, "Senha obrigatória com pelo menos 10 caracteres")
    try:
        uid = await db.pool().fetchval(
            """INSERT INTO users(username, display_name, email, auth_source, password_hash, role, is_active)
               VALUES ($1,$2,$3,'local',$4,$5,$6) RETURNING id""",
            body.username, body.display_name, body.email, hash_password(body.password), body.role, body.is_active)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("user.create", user=user, request=request, object_type="user", object_id=uid,
                       details={"username": body.username, "role": body.role})
    return db.row(await db.pool().fetchrow(USER_PUBLIC + " WHERE id=$1", uid))


async def _create_ldap_user(body: UserIn, request: Request, user) -> dict:
    cfg, row = await ldap_auth.load_config(db.pool())
    if cfg is None or not row["enabled"] or not cfg.server_uris:
        raise HTTPException(400, "Configure e habilite o Active Directory antes de cadastrar usuários do AD")
    res = await asyncio.to_thread(ldap_auth.lookup, cfg, body.username)
    if not res.ok:
        raise HTTPException(400, res.message)
    try:
        uid = await db.pool().fetchval(
            """INSERT INTO users(username, display_name, email, auth_source, ldap_dn, role, role_from_ldap, is_active)
               VALUES (lower($1),$2,$3,'ldap',$4,$5,$6,$7) RETURNING id""",
            body.username, body.display_name or res.display_name, body.email or res.email, res.user_dn, body.role,
            bool(body.role_from_ldap), body.is_active)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("user.create", user=user, request=request, object_type="user", object_id=uid,
                       details={"username": body.username, "source": "ldap", "role": body.role,
                                "role_from_ldap": bool(body.role_from_ldap)})
    return db.row(await db.pool().fetchrow(USER_PUBLIC + " WHERE id=$1", uid))


@router.put("/users/{uid}")
async def update_user(uid: int, body: UserIn, request: Request, user=Depends(require_admin)):
    if uid == user["id"] and (body.role != "admin" or not body.is_active):
        raise HTTPException(400, "Você não pode remover o próprio perfil de administrador nem se desativar")
    async with db.pool().acquire() as conn, conn.transaction():
        r = await conn.fetchrow(
            """UPDATE users SET display_name=$2, email=$3, role=$4, is_active=$5,
                   role_from_ldap=coalesce($6, role_from_ldap), updated_at=now() WHERE id=$1 RETURNING auth_source::text""",
            uid, body.display_name, body.email, body.role, body.is_active, body.role_from_ldap)
        if r is None:
            raise not_found("Usuário")
        if body.password:
            if r["auth_source"] != "local":
                raise HTTPException(400, "Usuários do AD não têm senha local")
            if len(body.password) < 10:
                raise HTTPException(400, "Senha com pelo menos 10 caracteres")
            await conn.execute("UPDATE users SET password_hash=$2 WHERE id=$1", uid, hash_password(body.password))
        if not body.is_active:
            await conn.execute("DELETE FROM user_sessions WHERE user_id=$1", uid)
    await audit.record("user.update", user=user, request=request, object_type="user", object_id=uid,
                       details={"role": body.role, "active": body.is_active, "password_reset": bool(body.password)})
    return db.row(await db.pool().fetchrow(USER_PUBLIC + " WHERE id=$1", uid))


@router.delete("/users/{uid}")
async def delete_user(uid: int, request: Request, user=Depends(require_admin)):
    if uid == user["id"]:
        raise HTTPException(400, "Você não pode excluir a própria conta")
    try:
        await db.pool().execute("DELETE FROM users WHERE id=$1", uid)
    except asyncpg.ForeignKeyViolationError:
        await db.pool().execute("UPDATE users SET is_active=false WHERE id=$1", uid)
        await db.pool().execute("DELETE FROM user_sessions WHERE user_id=$1", uid)
        await audit.record("user.deactivate", user=user, request=request, object_type="user", object_id=uid)
        return {"ok": True, "deactivated": True}
    await audit.record("user.delete", user=user, request=request, object_type="user", object_id=uid)
    return {"ok": True}


# ------------------------------------------------------------------ LDAP
class LdapIn(BaseModel):
    enabled: bool = False
    server_uris: list[str] = []
    use_starttls: bool = False
    verify_tls: bool = True
    ca_cert_pem: str | None = None
    bind_dn: str | None = None
    bind_password: str | None = None  # omitido = mantém
    user_base_dn: str | None = None
    user_filter: str = "(&(objectClass=user)(sAMAccountName={username}))"
    group_base_dn: str | None = None
    nested_groups: bool = True
    default_role: str | None = Field(None, pattern="^(admin|operator|viewer)$")
    timeout_seconds: int = Field(5, ge=1, le=60)


async def _ldap_get() -> dict:
    r = await db.pool().fetchrow(
        """SELECT l.*, l.default_role::text AS default_role, c.username AS bind_dn FROM ldap_settings l
             LEFT JOIN credentials c ON c.id=l.bind_credential_id WHERE l.id=1""")
    if r is None:
        return LdapIn().model_dump() | {"has_bind_password": False}
    d = dict(r)
    d["has_bind_password"] = d.get("bind_credential_id") is not None
    return d


@router.get("/ldap")
async def get_ldap(user=Depends(require_admin)):
    out = await _ldap_get()
    out["mappings"] = db.rows(await db.pool().fetch(
        "SELECT id, group_dn, role::text AS role, priority FROM ldap_group_mappings ORDER BY priority, id"))
    return out


async def _save_ldap(conn, body: LdapIn, user) -> None:
    cred_id = await conn.fetchval("SELECT bind_credential_id FROM ldap_settings WHERE id=1")
    if body.bind_dn:
        if cred_id is None:
            if not body.bind_password:
                raise HTTPException(400, "Informe a senha da conta de serviço (bind)")
            ct, nonce = crypto.encrypt(body.bind_password)
            cred_id = await conn.fetchval(
                """INSERT INTO credentials(name, kind, username, secret_enc, secret_nonce, description, created_by)
                   VALUES ('ldap-bind (sistema)', 'ldap_bind', $1, $2, $3, 'Conta de serviço do AD', $4)
                   ON CONFLICT (name) DO UPDATE SET username=EXCLUDED.username, secret_enc=EXCLUDED.secret_enc,
                        secret_nonce=EXCLUDED.secret_nonce, updated_at=now()
                   RETURNING id""", body.bind_dn, ct, nonce, user["id"])
        else:
            await conn.execute("UPDATE credentials SET username=$2, updated_at=now() WHERE id=$1", cred_id, body.bind_dn)
            if body.bind_password:
                ct, nonce = crypto.encrypt(body.bind_password)
                await conn.execute("UPDATE credentials SET secret_enc=$2, secret_nonce=$3 WHERE id=$1", cred_id, ct, nonce)
    await conn.execute(
        """INSERT INTO ldap_settings(id, enabled, server_uris, use_starttls, verify_tls, ca_cert_pem, bind_credential_id,
                user_base_dn, user_filter, group_base_dn, nested_groups, default_role, timeout_seconds, updated_by, updated_at)
           VALUES (1,$1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13, now())
           ON CONFLICT (id) DO UPDATE SET enabled=$1, server_uris=$2, use_starttls=$3, verify_tls=$4, ca_cert_pem=$5,
                bind_credential_id=$6, user_base_dn=$7, user_filter=$8, group_base_dn=$9, nested_groups=$10,
                default_role=$11, timeout_seconds=$12, updated_by=$13, updated_at=now()""",
        body.enabled, body.server_uris, body.use_starttls, body.verify_tls, body.ca_cert_pem or None, cred_id,
        body.user_base_dn, body.user_filter, body.group_base_dn, body.nested_groups, body.default_role,
        body.timeout_seconds, user["id"])


@router.put("/ldap")
async def put_ldap(body: LdapIn, request: Request, user=Depends(require_admin)):
    if "{username}" not in body.user_filter:
        raise HTTPException(400, "O filtro de usuário precisa conter {username}")
    async with db.pool().acquire() as conn, conn.transaction():
        await _save_ldap(conn, body, user)
    await audit.record("ldap.update", user=user, request=request, object_type="ldap",
                       details={"enabled": body.enabled, "servers": body.server_uris,
                                "bind_password_changed": bool(body.bind_password)})
    return await get_ldap(user)


def _cfg_from(body: LdapIn, stored_pw: str | None) -> ldap_auth.LdapConfig:
    return ldap_auth.LdapConfig(
        server_uris=body.server_uris, use_starttls=body.use_starttls, verify_tls=body.verify_tls,
        ca_cert_pem=body.ca_cert_pem, bind_dn=body.bind_dn, bind_password=body.bind_password or stored_pw,
        user_base_dn=body.user_base_dn or "", user_filter=body.user_filter, group_base_dn=body.group_base_dn,
        nested_groups=body.nested_groups, timeout_seconds=body.timeout_seconds)


async def _stored_bind_pw() -> str | None:
    cfg, _ = await ldap_auth.load_config(db.pool())
    return cfg.bind_password if cfg else None


@router.post("/ldap/test")
async def test_ldap(body: LdapIn, request: Request, user=Depends(require_admin)):
    if not body.server_uris:
        raise HTTPException(400, "Informe ao menos um servidor (ldaps://dc01.empresa.local:636)")
    res = await asyncio.to_thread(ldap_auth.test_connection, _cfg_from(body, await _stored_bind_pw()))
    await audit.record("ldap.test", user=user, request=request, success=res.ok, details={"message": res.message})
    return {"ok": res.ok, "message": res.message}


class LdapLoginTest(LdapIn):
    test_username: str
    test_password: str


@router.post("/ldap/test-login")
async def test_ldap_login(body: LdapLoginTest, request: Request, user=Depends(require_admin)):
    cfg = _cfg_from(body, await _stored_bind_pw())
    res = await asyncio.to_thread(ldap_auth.authenticate, cfg, body.test_username, body.test_password)
    mappings = [dict(m) for m in await db.pool().fetch("SELECT group_dn, role::text AS role, priority FROM ldap_group_mappings")]
    role = ldap_auth.resolve_role(res.groups, mappings, body.default_role) if res.ok else None
    note = None
    pre = await db.pool().fetchrow("SELECT role::text AS role, role_from_ldap FROM users WHERE username=$1 "
                                   "AND auth_source='ldap'", body.test_username)
    if res.ok and pre is not None and not pre["role_from_ldap"]:
        role, note = pre["role"], "perfil fixo do cadastro em Usuários"
    await audit.record("ldap.test_login", user=user, request=request, success=res.ok,
                       details={"username": body.test_username, "role": role})
    return {"ok": res.ok, "message": res.message, "user_dn": res.user_dn, "display_name": res.display_name,
            "groups": res.groups, "resolved_role": role, "role_note": note,
            "mapped": {m["group_dn"].lower(): m["role"] for m in mappings}}


@router.get("/ldap/lookup")
async def ldap_lookup(username: str, user=Depends(require_admin)):
    """Busca um usuário no AD com a configuração salva (sem a senha dele) e mostra o perfil que os grupos dariam."""
    cfg, row = await ldap_auth.load_config(db.pool())
    if cfg is None or not cfg.server_uris:
        raise HTTPException(400, "Active Directory ainda não configurado")
    res = await asyncio.to_thread(ldap_auth.lookup, cfg, username)
    mappings = [dict(m) for m in await db.pool().fetch("SELECT group_dn, role::text AS role, priority FROM ldap_group_mappings")]
    mapped = {m["group_dn"].lower(): m["role"] for m in mappings}
    return {"ok": res.ok, "message": res.message, "user_dn": res.user_dn, "display_name": res.display_name,
            "email": res.email, "enabled": row["enabled"],
            "groups": [{"dn": g, "role": mapped.get(g.lower())} for g in res.groups],
            "resolved_role": ldap_auth.resolve_role(res.groups, mappings, row["default_role"]) if res.ok else None}


class MappingIn(BaseModel):
    group_dn: str
    role: str = Field(pattern="^(admin|operator|viewer)$")
    priority: int = 100


@router.post("/ldap/mappings", status_code=201)
async def add_mapping(body: MappingIn, request: Request, user=Depends(require_admin)):
    try:
        r = await db.pool().fetchrow(
            "INSERT INTO ldap_group_mappings(group_dn, role, priority) VALUES ($1,$2,$3) RETURNING id",
            body.group_dn, body.role, body.priority)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("ldap.mapping_create", user=user, request=request, details=body.model_dump())
    return {"id": r["id"]}


@router.delete("/ldap/mappings/{mid}")
async def del_mapping(mid: int, request: Request, user=Depends(require_admin)):
    await db.pool().execute("DELETE FROM ldap_group_mappings WHERE id=$1", mid)
    await audit.record("ldap.mapping_delete", user=user, request=request, object_id=mid)
    return {"ok": True}


# ------------------------------------------------------------------ configurações globais
SETTINGS_SCHEMA = {
    "backup.stale_after_hours": int, "backup.default_schedule_id": int, "retention.default_policy_id": int,
    "retention.purge_cron": str, "dbbackup.enabled": bool, "dbbackup.cron": str,
    "jobs.keep_days": int, "audit.keep_days": int, "normalize.fortios_enc": bool, "worker.ssh_timeout_s": int,
    "ui.wall_refresh_s": int,
}


@router.get("/settings")
async def get_settings(user=Depends(require_operator)):
    rows = await db.pool().fetch("SELECT key, value FROM app_settings WHERE key = ANY($1::text[])",
                                 list(SETTINGS_SCHEMA))
    return {r["key"]: r["value"] for r in rows}


@router.put("/settings")
async def put_settings(body: dict, request: Request, user=Depends(require_admin)):
    clean = {}
    for k, v in body.items():
        t = SETTINGS_SCHEMA.get(k)
        if t is None:
            raise HTTPException(400, f"Configuração desconhecida: {k}")
        try:
            v = t(v) if t is not bool else bool(v)
        except (TypeError, ValueError):
            raise HTTPException(400, f"Valor inválido para {k}")
        if k.endswith("_cron") or k.endswith(".cron"):
            if not croniter.is_valid(v):
                raise HTTPException(400, f"Expressão cron inválida em {k}: {v}")
        if t is int and v < 0:
            raise HTTPException(400, f"Valor inválido para {k}")
        clean[k] = v
    async with db.pool().acquire() as conn, conn.transaction():
        for k, v in clean.items():
            await db.set_setting(k, v, user["id"], conn=conn)
            if k in ("retention.purge_cron", "dbbackup.cron"):
                kind = "retention_purge" if k.startswith("retention") else "db_backup"
                await conn.execute("DELETE FROM app_settings WHERE key=$1", f"scheduler.next.{kind}")
    await audit.record("settings.update", user=user, request=request, details=clean)
    return await get_settings(user)


# ------------------------------------------------------------------ agendas
class ScheduleIn(BaseModel):
    name: str
    cron_expr: str
    timezone: str = "America/Sao_Paulo"
    jitter_seconds: int = Field(300, ge=0, le=21600)
    enabled: bool = True


def _check_cron(body: ScheduleIn) -> None:
    if not croniter.is_valid(body.cron_expr):
        raise HTTPException(400, f"Expressão cron inválida: {body.cron_expr}")
    try:
        next_run(body.cron_expr, body.timezone)
    except Exception:  # noqa: BLE001
        raise HTTPException(400, f"Fuso horário inválido: {body.timezone}")


@router.get("/schedules")
async def list_schedules(user=Depends(require_viewer)):
    default = await db.get_setting("backup.default_schedule_id")
    rows = db.rows(await db.pool().fetch(
        """SELECT s.*, (SELECT count(*) FROM devices d WHERE d.enabled AND coalesce(d.schedule_id, $1)=s.id) AS device_count
             FROM schedules s ORDER BY s.name""", default))
    for r in rows:
        r["is_default"] = r["id"] == default
    return rows


@router.post("/schedules", status_code=201)
async def create_schedule(body: ScheduleIn, request: Request, user=Depends(require_admin)):
    _check_cron(body)
    data = body.model_dump() | {"next_run_at": next_run(body.cron_expr, body.timezone)}
    sql, args = build_insert("schedules", data, set(data))
    try:
        r = await db.pool().fetchrow(sql, *args)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("schedule.create", user=user, request=request, object_type="schedule", object_id=r["id"],
                       details=body.model_dump())
    return dict(r)


@router.put("/schedules/{sid}")
async def update_schedule(sid: int, body: ScheduleIn, request: Request, user=Depends(require_admin)):
    _check_cron(body)
    data = body.model_dump() | {"next_run_at": next_run(body.cron_expr, body.timezone)}
    sql, args = build_update("schedules", data, set(data))
    r = await db.pool().fetchrow(sql, sid, *args)
    if r is None:
        raise not_found("Agenda")
    await audit.record("schedule.update", user=user, request=request, object_type="schedule", object_id=sid,
                       details=body.model_dump())
    return dict(r)


@router.delete("/schedules/{sid}")
async def delete_schedule(sid: int, request: Request, user=Depends(require_admin)):
    if sid == await db.get_setting("backup.default_schedule_id"):
        raise HTTPException(400, "Esta é a agenda padrão; escolha outra padrão antes de excluir")
    try:
        await db.pool().execute("DELETE FROM schedules WHERE id=$1", sid)
    except asyncpg.ForeignKeyViolationError as e:
        raise fk_error(e)
    await audit.record("schedule.delete", user=user, request=request, object_type="schedule", object_id=sid)
    return {"ok": True}


@router.post("/schedules/{sid}/run")
async def run_schedule(sid: int, request: Request, user=Depends(require_operator)):
    from ..services.backup import enqueue_device_backup

    default = await db.get_setting("backup.default_schedule_id")
    n = 0
    async with db.pool().acquire() as conn:
        for d in await conn.fetch("SELECT id FROM devices WHERE enabled AND coalesce(schedule_id,$2)=$1", sid, default):
            if await enqueue_device_backup(conn, d["id"], "manual", user["id"], priority=30, max_attempts=2):
                n += 1
    await audit.record("job.manual_backup", user=user, request=request, object_type="schedule", object_id=sid,
                       details={"queued": n})
    return {"queued": n}


# ------------------------------------------------------------------ retenção
class RetentionIn(BaseModel):
    name: str
    keep_days: int | None = Field(None, ge=1)
    keep_versions: int | None = Field(None, ge=1)
    min_versions: int = Field(1, ge=1)


@router.get("/retention-policies")
async def list_policies(user=Depends(require_viewer)):
    default = await db.get_setting("retention.default_policy_id")
    rows = db.rows(await db.pool().fetch(
        """SELECT p.*, (SELECT count(*) FROM devices d WHERE d.retention_policy_id=p.id) AS device_count
             FROM retention_policies p ORDER BY p.name"""))
    for r in rows:
        r["is_default"] = r["id"] == default
    return rows


@router.post("/retention-policies", status_code=201)
async def create_policy(body: RetentionIn, request: Request, user=Depends(require_admin)):
    if body.keep_days is None and body.keep_versions is None:
        raise HTTPException(400, "Defina dias e/ou número de versões")
    sql, args = build_insert("retention_policies", body.model_dump(), set(RetentionIn.model_fields))
    try:
        r = await db.pool().fetchrow(sql, *args)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("retention.create", user=user, request=request, object_id=r["id"], details=body.model_dump())
    return dict(r)


@router.put("/retention-policies/{pid}")
async def update_policy(pid: int, body: RetentionIn, request: Request, user=Depends(require_admin)):
    if body.keep_days is None and body.keep_versions is None:
        raise HTTPException(400, "Defina dias e/ou número de versões")
    r = await db.pool().fetchrow(
        "UPDATE retention_policies SET name=$2, keep_days=$3, keep_versions=$4, min_versions=$5 WHERE id=$1 RETURNING *",
        pid, body.name, body.keep_days, body.keep_versions, body.min_versions)
    if r is None:
        raise not_found("Política")
    await audit.record("retention.update", user=user, request=request, object_id=pid, details=body.model_dump())
    return dict(r)


@router.delete("/retention-policies/{pid}")
async def delete_policy(pid: int, request: Request, user=Depends(require_admin)):
    if pid == await db.get_setting("retention.default_policy_id"):
        raise HTTPException(400, "Esta é a política padrão; escolha outra padrão antes de excluir")
    try:
        await db.pool().execute("DELETE FROM retention_policies WHERE id=$1", pid)
    except asyncpg.ForeignKeyViolationError as e:
        raise fk_error(e)
    await audit.record("retention.delete", user=user, request=request, object_id=pid)
    return {"ok": True}


@router.post("/retention/run")
async def run_purge(request: Request, user=Depends(require_admin)):
    async with db.pool().acquire() as conn:
        jid = await enqueue_system_job(conn, "retention_purge", "manual", user["id"])
    await audit.record("retention.manual_purge", user=user, request=request, details={"job_id": jid})
    return {"job_id": jid}


# ------------------------------------------------------------------ auditoria
@router.get("/audit")
async def list_audit(user=Depends(require_admin), action: str | None = None, username: str | None = None,
                     q: str | None = None, limit: int = Query(300, le=5000)):
    where, args = [], []
    if action:
        args.append(action + "%")
        where.append(f"action LIKE ${len(args)}")
    if username:
        args.append(username)
        where.append(f"username ILIKE ${len(args)}")
    if q:
        args.append(f"%{q}%")
        where.append(f"(details::text ILIKE ${len(args)} OR object_id ILIKE ${len(args)})")
    args.append(limit)
    return db.rows(await db.pool().fetch(
        f"""SELECT id, ts, username, action, object_type, object_id, success, host(client_ip) AS client_ip, details
              FROM audit_log {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY id DESC LIMIT ${len(args)}""",
        *args))


# ------------------------------------------------------------------ tokens de kiosk (TV do NOC)
class KioskIn(BaseModel):
    name: str
    allowed_cidrs: list[str] = []
    expires_days: int | None = Field(None, ge=1, le=3650)


@router.get("/kiosk-tokens")
async def list_kiosk(user=Depends(require_admin)):
    return db.rows(await db.pool().fetch(
        """SELECT id, name, allowed_cidrs::text[] AS allowed_cidrs, expires_at, created_at, revoked_at
             FROM kiosk_tokens ORDER BY id DESC"""))


@router.post("/kiosk-tokens", status_code=201)
async def create_kiosk(body: KioskIn, request: Request, user=Depends(require_admin)):
    token = secrets.token_urlsafe(32)
    try:
        kid = await db.pool().fetchval(
            """INSERT INTO kiosk_tokens(name, token_hash, allowed_cidrs, expires_at, created_by)
               VALUES ($1,$2,$3::cidr[], CASE WHEN $4::int IS NULL THEN NULL ELSE now() + make_interval(days => $4::int) END, $5)
               RETURNING id""", body.name, sha256(token), body.allowed_cidrs or None, body.expires_days, user["id"])
    except asyncpg.DataError as e:
        raise HTTPException(400, f"CIDR inválido: {e}")
    await audit.record("kiosk.create", user=user, request=request, object_id=kid, details={"name": body.name})
    return {"id": kid, "token": token, "url_path": f"/wall?kiosk={token}"}


@router.delete("/kiosk-tokens/{kid}")
async def revoke_kiosk(kid: int, request: Request, user=Depends(require_admin)):
    await db.pool().execute("UPDATE kiosk_tokens SET revoked_at=now() WHERE id=$1", kid)
    await audit.record("kiosk.revoke", user=user, request=request, object_id=kid)
    return {"ok": True}


# ------------------------------------------------------------------ backup do banco
DB_FREQ = {"hourly": "A cada hora", "6h": "A cada 6 horas", "12h": "A cada 12 horas", "daily": "Diário",
           "weekly": "Semanal"}


def dbbackup_cron(freq: str, hhmm: str, weekday: int) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    return {
        "hourly": f"{m} * * * *",
        "6h": f"{m} {h % 6}-23/6 * * *",
        "12h": f"{m} {h % 12}-23/12 * * *",
        "daily": f"{m} {h} * * *",
        "weekly": f"{m} {h} * * {weekday}",
    }[freq]


async def _db_backup_settings(conn) -> dict:
    keys = ("dbbackup.enabled", "dbbackup.frequency", "dbbackup.time", "dbbackup.weekday", "dbbackup.keep_count",
            "dbbackup.cron")
    v = {k.split(".", 1)[1]: await db.get_setting(k, None, conn=conn) for k in keys}
    v["has_password"] = await db.get_setting("dbbackup.password", None, conn=conn) is not None
    v["timezone"] = "America/Sao_Paulo"
    return v


@router.get("/db-backups")
async def list_db_backups(user=Depends(require_admin)):
    async with db.pool().acquire() as conn:
        rows = db.rows(await conn.fetch(
            """SELECT b.id, b.status::text AS status, b.trigger::text AS trigger, b.origin, u.username AS requested_by,
                      b.file_name, b.size_bytes, encode(b.sha256,'hex') AS sha256, b.started_at, b.finished_at,
                      b.deleted_at, b.error_message, b.encrypted, b.contents, b.message, b.restored_at
                 FROM db_backups b LEFT JOIN users u ON u.id=b.requested_by ORDER BY b.id DESC LIMIT 500"""))
        settings = await _db_backup_settings(conn)
        stats = await dbbackup.collect_stats(conn)
    s = load_settings()
    d = s.db_backup_dir
    total = sum(f.stat().st_size for f in d.iterdir() if f.is_file()) if d.exists() else 0
    nxt = None
    if settings["enabled"] and settings["cron"] and croniter.is_valid(settings["cron"]):
        nxt = next_run(settings["cron"])
    return {"items": rows, "total_bytes": total, "directory": str(d), "settings": settings, "next_run_at": nxt,
            "frequencies": DB_FREQ, "stats": stats, "stat_labels": dbbackup.STAT_TABLES,
            "restore": dbbackup.RESTORE.public()}


class DbBackupSchedule(BaseModel):
    enabled: bool
    frequency: str = Field(pattern="^(hourly|6h|12h|daily|weekly)$")
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekday: int = Field(0, ge=0, le=6)
    keep_count: int = Field(14, ge=1, le=1000)
    password: str | None = None        # None = mantém; "" = remove; texto = nova senha
    clear_password: bool = False


@router.put("/db-backups/schedule")
async def save_db_backup_schedule(body: DbBackupSchedule, request: Request, user=Depends(require_admin)):
    cron = dbbackup_cron(body.frequency, body.time, body.weekday)
    async with db.pool().acquire() as conn, conn.transaction():
        for k, v in (("enabled", body.enabled), ("frequency", body.frequency), ("time", body.time),
                     ("weekday", body.weekday), ("keep_count", body.keep_count), ("cron", cron)):
            await db.set_setting(f"dbbackup.{k}", v, user["id"], conn=conn)
        await conn.execute("DELETE FROM app_settings WHERE key='scheduler.next.db_backup'")
        pw = "changed" if body.password else ("removed" if body.clear_password else "kept")
        if body.password:
            if len(body.password) < 8:
                raise HTTPException(400, "A senha do backup precisa ter ao menos 8 caracteres")
            await dbbackup.set_password(conn, body.password, user["id"])
        elif body.clear_password:
            await dbbackup.set_password(conn, None, user["id"])
        rotated = await dbbackup.rotate(conn)
    await audit.record("dbbackup.schedule", user=user, request=request,
                       details={"enabled": body.enabled, "cron": cron, "keep_count": body.keep_count, "password": pw})
    return {"ok": True, "cron": cron, "rotated": rotated}


@router.post("/db-backups/run")
async def run_db_backup(request: Request, user=Depends(require_admin)):
    async with db.pool().acquire() as conn:
        running = await conn.fetchval("SELECT id FROM jobs WHERE kind='db_backup' AND status IN ('queued','running')")
        if running:
            raise HTTPException(409, "Já existe um backup do banco em andamento")
        jid = await enqueue_system_job(conn, "db_backup", "manual", user["id"])
    await audit.record("dbbackup.manual", user=user, request=request, details={"job_id": jid})
    return {"job_id": jid}


@router.put("/db-backups/upload")
async def upload_db_backup(request: Request, user=Depends(require_admin)):
    """Recebe o arquivo no corpo (application/octet-stream). Nome e senha vão nos cabeçalhos."""
    from urllib.parse import unquote

    name = unquote(request.headers.get("x-filename", "backup.dump"))
    password = unquote(request.headers.get("x-backup-password", "")) or None
    async with db.pool().acquire() as conn:
        try:
            res = await dbbackup.store_upload(conn, request.stream(), name, password, user["id"])
        except filecrypt.BadPassword as e:
            raise HTTPException(400, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
    await audit.record("dbbackup.upload", user=user, request=request, object_id=res["id"],
                       details={"file": name, "size": res["size"]})
    return res


class RestoreIn(BaseModel):
    confirm: str
    password: str | None = None


@router.post("/db-backups/{bid}/restore", status_code=202)
async def restore_db_backup(bid: int, body: RestoreIn, request: Request, user=Depends(require_admin)):
    if body.confirm.strip().upper() != "RESTAURAR":
        raise HTTPException(400, "Digite RESTAURAR para confirmar")
    if dbbackup.RESTORE.running:
        raise HTTPException(409, "Já existe uma restauração em andamento")
    async with db.pool().acquire() as conn:
        busy = await conn.fetchval("SELECT id FROM jobs WHERE kind='db_backup' AND status IN ('queued','running')")
        if busy:
            raise HTTPException(409, "Aguarde o backup do banco em andamento terminar")
        r = await conn.fetchrow("SELECT file_name, encrypted, deleted_at, status::text AS status FROM db_backups "
                                "WHERE id=$1", bid)
        if r is None or r["deleted_at"] or r["status"] != "success":
            raise not_found("Backup")
        if r["encrypted"]:
            path = load_settings().db_backup_dir / Path(r["file_name"]).name
            try:
                plain, temp = await dbbackup.plain_copy(path, body.password or await dbbackup.get_password(conn))
                if temp:
                    plain.unlink(missing_ok=True)
            except filecrypt.BadPassword as e:
                raise HTTPException(400, str(e))
    await audit.record("dbbackup.restore_start", user=user, request=request, object_id=bid,
                       details={"file": r["file_name"]})
    token = request.cookies.get(SESSION_COOKIE)
    dbbackup.RESTORE.running = True
    dbbackup.RESTORE.task = asyncio.create_task(
        dbbackup.restore(bid, body.password, user, sha256(token) if token else None))
    return {"ok": True}


@router.get("/db-backups/restore-status")
async def restore_status(user=Depends(require_admin)):
    return dbbackup.RESTORE.public()


@router.delete("/db-backups/{bid}")
async def delete_db_backup(bid: int, request: Request, user=Depends(require_admin)):
    r = await db.pool().fetchrow("SELECT file_name, deleted_at FROM db_backups WHERE id=$1", bid)
    if r is None:
        raise not_found("Backup")
    dbbackup.remove_file(r["file_name"])
    if r["deleted_at"]:
        await db.pool().execute("DELETE FROM db_backups WHERE id=$1", bid)
    else:
        await db.pool().execute("UPDATE db_backups SET deleted_at=now(), message=coalesce(message,'') || $2 "
                                "WHERE id=$1", bid, f" · excluído por {user['username']}")
    await audit.record("dbbackup.delete", user=user, request=request, object_id=bid, details={"file": r["file_name"]})
    return {"ok": True}


@router.get("/db-backups/{bid}/download")
async def download_db_backup(bid: int, request: Request, user=Depends(require_admin)):
    r = await db.pool().fetchrow("SELECT file_name, deleted_at, status::text AS status FROM db_backups WHERE id=$1", bid)
    if r is None or r["deleted_at"] or r["status"] != "success":
        raise not_found("Backup")
    path = load_settings().db_backup_dir / Path(r["file_name"]).name
    if not path.exists():
        raise HTTPException(410, "Arquivo não está mais no disco")
    await audit.record("dbbackup.download", user=user, request=request, object_id=bid, details={"file": r["file_name"]})
    return FileResponse(path, media_type="application/octet-stream", filename=r["file_name"])


# ------------------------------------------------------------------ domínio & HTTPS
class TlsIn(BaseModel):
    domain: str = Field(min_length=3, max_length=253)
    certificate: str = Field(min_length=1, max_length=400_000)   # conteúdo em base64 (PEM, CRT ou DER)
    private_key: str = Field(min_length=1, max_length=400_000)
    chain: str | None = Field(None, max_length=400_000)


@router.get("/tls")
async def get_tls(user=Depends(require_admin)):
    return tls.describe(await tls.load_row())


@router.post("/tls/validate")
async def validate_tls(body: TlsIn, user=Depends(require_admin)):
    """Só valida (não aplica): mostra o que seria instalado."""
    try:
        b = tls.build_bundle(body.domain, body.certificate, body.private_key, body.chain)
    except tls.TlsError as e:
        raise HTTPException(400, str(e))
    return {"domain": b.domain, "subject_cn": b.subject_cn, "issuer_cn": b.issuer_cn, "sans": b.sans,
            "not_before": b.not_before, "not_after": b.not_after, "fingerprint": b.fingerprint,
            "chain_count": b.chain_count, "warnings": b.warnings}


@router.post("/tls")
async def upload_tls(body: TlsIn, request: Request, user=Depends(require_admin)):
    try:
        b = tls.build_bundle(body.domain, body.certificate, body.private_key, body.chain)
    except tls.TlsError as e:
        await audit.record("tls.upload", user=user, request=request, object_type="tls", success=False,
                           details={"domain": body.domain, "error": str(e)})
        raise HTTPException(400, str(e))
    ok, out = await tls.apply_bundle(b.domain, b.fullchain_pem, b.key_pem)
    details = {"domain": b.domain, "fingerprint": b.fingerprint, "issuer": b.issuer_cn,
               "not_after": b.not_after.isoformat()}
    if not ok:
        await audit.record("tls.upload", user=user, request=request, object_type="tls", success=False,
                           details={**details, "error": out})
        raise HTTPException(400, f"O certificado é válido, mas não foi possível ativá-lo: {out}")
    await tls.save_bundle(b, user["username"])
    await tls.mark_applied(True, f"Aplicado: https://{b.domain}/")
    await audit.record("tls.upload", user=user, request=request, object_type="tls", details=details)
    return {**tls.describe(await tls.load_row()), "warnings": b.warnings, "url": f"https://{b.domain}/"}


@router.post("/tls/reapply")
async def reapply_tls(request: Request, user=Depends(require_admin)):
    if await tls.load_row() is None:
        raise not_found("Certificado")
    ok, out = await tls.apply_stored()
    await audit.record("tls.reapply", user=user, request=request, object_type="tls", success=ok,
                       details=None if ok else {"error": out})
    if not ok:
        raise HTTPException(400, out)
    return tls.describe(await tls.load_row())


@router.delete("/tls")
async def remove_tls(request: Request, user=Depends(require_admin)):
    r = await tls.load_row()
    if r is None:
        raise not_found("Certificado")
    ok, out = await tls.apply_self_signed()
    if not ok:
        await audit.record("tls.remove", user=user, request=request, object_type="tls", success=False,
                           details={"domain": r["domain"], "error": out})
        raise HTTPException(400, f"Não foi possível voltar ao certificado autoassinado: {out}")
    await db.pool().execute("DELETE FROM tls_certificate WHERE id = 1")
    await audit.record("tls.remove", user=user, request=request, object_type="tls", details={"domain": r["domain"]})
    return tls.describe(None)
