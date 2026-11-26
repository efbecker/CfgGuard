"""Clientes, tipos, plataformas, templates de comando e credenciais."""
from __future__ import annotations

import re
import unicodedata

import asyncpg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import audit, db
from ..auth import require_admin, require_operator, require_viewer
from ..security import crypto
from .util import build_insert, build_update, fk_error, not_found, unique_error

router = APIRouter(prefix="/api", tags=["inventory"])


# ------------------------------------------------------------------ clientes
class CustomerIn(BaseModel):
    code: str | None = Field(None, max_length=32)   # vazio = gerado a partir do nome
    name: str = Field(min_length=1, max_length=200)
    criticality: int = Field(3, ge=1, le=4)
    notes: str | None = None
    is_active: bool = True


CUSTOMER_COLS = {"code", "name", "criticality", "notes", "is_active"}


@router.get("/customers")
async def list_customers(user=Depends(require_viewer)):
    return db.rows(await db.pool().fetch(
        """SELECT c.*,
                  (SELECT count(*) FROM devices d WHERE d.customer_id=c.id) AS device_count,
                  (SELECT count(*) FROM v_target_health h WHERE h.customer_id=c.id AND h.health IN ('failed','stale')) AS alert_count
             FROM customers c ORDER BY c.name"""))


def customer_code(name: str) -> str:
    """'Armazém Cloud S.A.' -> 'ARMAZEM-CLOUD-SA'."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"[^A-Z0-9]+", "-", s.replace(".", "")).strip("-")
    return (s[:24].rstrip("-")) or "CLIENTE"


async def _unique_code(base: str, exclude_id: int | None = None) -> str:
    code, n = base, 2
    while await db.pool().fetchval("SELECT 1 FROM customers WHERE code=$1 AND id IS DISTINCT FROM $2", code,
                                   exclude_id):
        code, n = f"{base[:28]}-{n}", n + 1
    return code


@router.get("/customers/suggest-code")
async def suggest_customer_code(name: str, user=Depends(require_viewer)):
    return {"code": await _unique_code(customer_code(name))}


@router.post("/customers", status_code=201)
async def create_customer(body: CustomerIn, request: Request, user=Depends(require_operator)):
    body.code = (body.code or "").strip().upper() or await _unique_code(customer_code(body.name))
    sql, args = build_insert("customers", body.model_dump(), CUSTOMER_COLS)
    try:
        r = await db.pool().fetchrow(sql, *args)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("customer.create", user=user, request=request, object_type="customer", object_id=r["id"],
                       details={"code": body.code})
    return dict(r)


@router.put("/customers/{cid}")
async def update_customer(cid: int, body: CustomerIn, request: Request, user=Depends(require_operator)):
    body.code = (body.code or "").strip().upper() or await _unique_code(customer_code(body.name), cid)
    sql, args = build_update("customers", body.model_dump(), CUSTOMER_COLS, touch=True)
    try:
        r = await db.pool().fetchrow(sql, cid, *args)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    if r is None:
        raise not_found("Cliente")
    await audit.record("customer.update", user=user, request=request, object_type="customer", object_id=cid)
    return dict(r)


@router.delete("/customers/{cid}")
async def delete_customer(cid: int, request: Request, user=Depends(require_admin)):
    try:
        n = await db.pool().execute("DELETE FROM customers WHERE id=$1", cid)
    except asyncpg.ForeignKeyViolationError as e:
        raise fk_error(e)
    if n.endswith(" 0"):
        raise not_found("Cliente")
    await audit.record("customer.delete", user=user, request=request, object_type="customer", object_id=cid)
    return {"ok": True}


# ------------------------------------------------------------------ catálogo
class DeviceTypeIn(BaseModel):
    code: str
    name: str
    icon: str | None = None
    sort_order: int = 100


@router.get("/device-types")
async def list_device_types(user=Depends(require_viewer)):
    return db.rows(await db.pool().fetch("SELECT * FROM device_types ORDER BY sort_order, name"))


@router.post("/device-types", status_code=201)
async def create_device_type(body: DeviceTypeIn, request: Request, user=Depends(require_admin)):
    sql, args = build_insert("device_types", body.model_dump(), {"code", "name", "icon", "sort_order"})
    try:
        r = await db.pool().fetchrow(sql, *args)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("device_type.create", user=user, request=request, object_type="device_type", object_id=r["id"])
    return dict(r)


@router.put("/device-types/{tid}")
async def update_device_type(tid: int, body: DeviceTypeIn, request: Request, user=Depends(require_admin)):
    sql, args = build_update("device_types", body.model_dump(), {"code", "name", "icon", "sort_order"})
    r = await db.pool().fetchrow(sql, tid, *args)
    if r is None:
        raise not_found("Tipo")
    return dict(r)


@router.delete("/device-types/{tid}")
async def delete_device_type(tid: int, request: Request, user=Depends(require_admin)):
    try:
        await db.pool().execute("DELETE FROM device_types WHERE id=$1", tid)
    except asyncpg.ForeignKeyViolationError as e:
        raise fk_error(e)
    return {"ok": True}


class PlatformIn(BaseModel):
    vendor: str
    name: str
    driver: str
    supports_vdoms: bool = False
    default_template_id: int | None = None


@router.get("/platforms")
async def list_platforms(user=Depends(require_viewer)):
    from ..collectors import REGISTRY

    rows = db.rows(await db.pool().fetch("SELECT * FROM platforms ORDER BY vendor, name"))
    return {"items": rows, "drivers": sorted(REGISTRY)}


@router.post("/platforms", status_code=201)
async def create_platform(body: PlatformIn, request: Request, user=Depends(require_admin)):
    sql, args = build_insert("platforms", body.model_dump(), set(PlatformIn.model_fields))
    try:
        r = await db.pool().fetchrow(sql, *args)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("platform.create", user=user, request=request, object_type="platform", object_id=r["id"])
    return dict(r)


@router.put("/platforms/{pid}")
async def update_platform(pid: int, body: PlatformIn, request: Request, user=Depends(require_admin)):
    sql, args = build_update("platforms", body.model_dump(), set(PlatformIn.model_fields))
    r = await db.pool().fetchrow(sql, pid, *args)
    if r is None:
        raise not_found("Plataforma")
    await audit.record("platform.update", user=user, request=request, object_type="platform", object_id=pid)
    return dict(r)


class TemplateIn(BaseModel):
    name: str
    platform_id: int | None = None
    pre_commands: list[str] = []
    commands: list[str] = []
    prompt_pattern: str | None = None
    pager_pattern: str | None = None
    enable_command: str | None = None
    strip_patterns: list[str] = []
    timeout_seconds: int = Field(120, ge=5, le=3600)
    description: str | None = None


TEMPLATE_COLS = set(TemplateIn.model_fields)


def _validate_regex(body: TemplateIn) -> None:
    import re

    from fastapi import HTTPException

    for label, pats in (("prompt", [body.prompt_pattern]), ("paginador", [body.pager_pattern]),
                        ("limpeza", body.strip_patterns)):
        for p in pats:
            if p:
                try:
                    re.compile(p)
                except re.error as e:
                    raise HTTPException(400, f"Regex de {label} inválida: {p!r} ({e})")


@router.get("/command-templates")
async def list_templates(user=Depends(require_viewer)):
    return db.rows(await db.pool().fetch(
        """SELECT t.*, p.vendor, p.name AS platform_name,
                  (SELECT count(*) FROM devices d WHERE d.command_template_id=t.id) +
                  (SELECT count(*) FROM platforms pp WHERE pp.default_template_id=t.id) AS usage_count
             FROM command_templates t LEFT JOIN platforms p ON p.id=t.platform_id ORDER BY t.name"""))


@router.post("/command-templates", status_code=201)
async def create_template(body: TemplateIn, request: Request, user=Depends(require_admin)):
    _validate_regex(body)
    sql, args = build_insert("command_templates", body.model_dump(), TEMPLATE_COLS)
    try:
        r = await db.pool().fetchrow(sql, *args)
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("template.create", user=user, request=request, object_type="template", object_id=r["id"])
    return dict(r)


@router.put("/command-templates/{tid}")
async def update_template(tid: int, body: TemplateIn, request: Request, user=Depends(require_admin)):
    _validate_regex(body)
    sql, args = build_update("command_templates", body.model_dump(), TEMPLATE_COLS, touch=True)
    r = await db.pool().fetchrow(sql, tid, *args)
    if r is None:
        raise not_found("Template")
    await audit.record("template.update", user=user, request=request, object_type="template", object_id=tid)
    return dict(r)


@router.delete("/command-templates/{tid}")
async def delete_template(tid: int, request: Request, user=Depends(require_admin)):
    try:
        await db.pool().execute("DELETE FROM command_templates WHERE id=$1", tid)
    except asyncpg.ForeignKeyViolationError as e:
        raise fk_error(e)
    await audit.record("template.delete", user=user, request=request, object_type="template", object_id=tid)
    return {"ok": True}


# ------------------------------------------------------------------ credenciais
class CredentialIn(BaseModel):
    name: str
    kind: str = Field(pattern="^(ssh_password|ssh_key|api_token|ldap_bind|provision_ssh)$")
    username: str | None = None
    secret: str | None = None       # obrigatório na criação; omitido = mantém
    extra: str | None = None        # passphrase / enable; "" apaga
    description: str | None = None


CRED_PUBLIC = """SELECT c.id, c.name, c.kind::text AS kind, c.username, c.description, c.key_version,
       c.extra_enc IS NOT NULL AS has_extra, length(c.secret_enc) > 16 AS has_secret, c.secret_changed_at,
       c.created_at, c.updated_at,
       (SELECT count(*) FROM devices d WHERE d.credential_id=c.id) AS usage_count
  FROM credentials c"""


@router.get("/credentials")
async def list_credentials(user=Depends(require_operator)):
    return db.rows(await db.pool().fetch(CRED_PUBLIC + " ORDER BY c.name"))


@router.post("/credentials", status_code=201)
async def create_credential(body: CredentialIn, request: Request, user=Depends(require_admin)):
    from fastapi import HTTPException

    if not body.secret:
        raise HTTPException(400, "Informe a senha, chave privada ou token")
    ct, nonce = crypto.encrypt(body.secret)
    ect = enonce = None
    if body.extra:
        ect, enonce = crypto.encrypt(body.extra)
    try:
        cid = await db.pool().fetchval(
            """INSERT INTO credentials(name, kind, username, secret_enc, secret_nonce, extra_enc, extra_nonce,
                                       key_version, description, created_by, updated_by, secret_changed_at)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$10,now()) RETURNING id""",
            body.name, body.kind, body.username, ct, nonce, ect, enonce, crypto.KEY_VERSION, body.description,
            user["id"])
    except asyncpg.UniqueViolationError as e:
        raise unique_error(e)
    await audit.record("credential.create", user=user, request=request, object_type="credential", object_id=cid,
                       details={"name": body.name, "kind": body.kind})
    return db.row(await db.pool().fetchrow(CRED_PUBLIC + " WHERE c.id=$1", cid))


@router.put("/credentials/{cid}")
async def update_credential(cid: int, body: CredentialIn, request: Request, user=Depends(require_admin)):
    async with db.pool().acquire() as conn, conn.transaction():
        r = await conn.fetchrow(
            "UPDATE credentials SET name=$2, kind=$3, username=$4, description=$5, updated_by=$6, updated_at=now() "
            "WHERE id=$1 RETURNING id", cid, body.name, body.kind, body.username, body.description, user["id"])
        if r is None:
            raise not_found("Credencial")
        changed = ["metadados"]
        if body.secret:
            ct, nonce = crypto.encrypt(body.secret)
            await conn.execute("UPDATE credentials SET secret_enc=$2, secret_nonce=$3, key_version=$4, secret_changed_at=now() "
                               "WHERE id=$1",
                               cid, ct, nonce, crypto.KEY_VERSION)
            changed.append("segredo")
        if body.extra is not None:
            if body.extra == "":
                await conn.execute("UPDATE credentials SET extra_enc=NULL, extra_nonce=NULL WHERE id=$1", cid)
            else:
                ect, enonce = crypto.encrypt(body.extra)
                await conn.execute("UPDATE credentials SET extra_enc=$2, extra_nonce=$3 WHERE id=$1", cid, ect, enonce)
            changed.append("extra")
    await audit.record("credential.update", user=user, request=request, object_type="credential", object_id=cid,
                       details={"changed": changed})
    return db.row(await db.pool().fetchrow(CRED_PUBLIC + " WHERE c.id=$1", cid))


@router.delete("/credentials/{cid}")
async def delete_credential(cid: int, request: Request, user=Depends(require_admin)):
    try:
        await db.pool().execute("DELETE FROM credentials WHERE id=$1", cid)
    except asyncpg.ForeignKeyViolationError as e:
        raise fk_error(e)
    await audit.record("credential.delete", user=user, request=request, object_type="credential", object_id=cid)
    return {"ok": True}
