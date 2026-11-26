from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .. import audit, db, ldap_auth
from ..auth import (ROLE_LABEL, check_rate_limit, clear_failures, create_session, current_user, destroy_session,
                    hash_password, register_failure, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


def _user_out(u: dict) -> dict:
    return {k: u.get(k) for k in ("id", "username", "display_name", "email", "role", "auth_source")} | {
        "role_label": ROLE_LABEL.get(u.get("role"), u.get("role"))}


async def _ldap_login(username: str, password: str) -> tuple[dict | None, str]:
    cfg, row = await ldap_auth.load_config(db.pool())
    if cfg is None or not row["enabled"] or not cfg.server_uris:
        return None, "LDAP desabilitado"
    res = await asyncio.to_thread(ldap_auth.authenticate, cfg, username, password)
    if not res.ok:
        return None, res.message
    mappings = [dict(m) for m in await db.pool().fetch("SELECT group_dn, role::text AS role, priority FROM ldap_group_mappings")]
    role = ldap_auth.resolve_role(res.groups, mappings, row["default_role"])
    pre = await db.pool().fetchrow(
        "SELECT role::text AS role, role_from_ldap FROM users WHERE username=$1 AND auth_source='ldap'", username)
    if pre is not None and not pre["role_from_ldap"]:
        role = pre["role"]  # usuário do AD cadastrado com perfil fixo: dispensa mapeamento de grupo
    if role is None:
        return None, ("Usuário autenticado no AD, mas sem perfil no CfgGuard: nenhum grupo dele está mapeado e o "
                      "padrão é negar acesso. Mapeie um grupo ou cadastre o usuário em Usuários com perfil fixo.")
    u = await db.pool().fetchrow(
        """INSERT INTO users(username, display_name, email, auth_source, ldap_dn, role, role_from_ldap)
           VALUES ($1,$2,$3,'ldap',$4,$5,true)
           ON CONFLICT (username) DO UPDATE SET
               display_name=coalesce(EXCLUDED.display_name, users.display_name),
               email=coalesce(EXCLUDED.email, users.email), ldap_dn=EXCLUDED.ldap_dn,
               role=CASE WHEN users.role_from_ldap THEN EXCLUDED.role ELSE users.role END, updated_at=now()
           WHERE users.auth_source='ldap'
           RETURNING id, username, display_name, email, role::text AS role, auth_source::text AS auth_source, is_active""",
        username.lower(), res.display_name, res.email, res.user_dn, role)
    if u is None or not u["is_active"]:
        return None, "Conta desativada no CfgGuard"
    return dict(u), "ok"


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    if not db.is_connected():
        raise HTTPException(503, {"code": "setup_required", "message": "Banco de dados não configurado"})
    ip = request.client.host if request.client else "?"
    key = f"{ip}:{body.username.lower()}"
    check_rate_limit(key)
    u = await db.pool().fetchrow(
        """SELECT id, username, display_name, email, role::text AS role, auth_source::text AS auth_source,
                  password_hash, is_active FROM users WHERE username=$1""", body.username)
    user, reason = None, "Usuário ou senha inválidos"
    if u is not None and u["auth_source"] == "local":
        if u["is_active"] and verify_password(u["password_hash"], body.password):
            user = dict(u)
        elif not u["is_active"]:
            reason = "Conta desativada"
    else:
        user, why = await _ldap_login(body.username, body.password)
        if user is None and why not in ("LDAP desabilitado",):
            reason = why
    if user is None:
        register_failure(key)
        await audit.record("auth.login", request=request, username=body.username, success=False,
                           details={"reason": reason})
        raise HTTPException(401, {"code": "invalid_credentials", "message": reason})
    clear_failures(key)
    await create_session(user["id"], request, response)
    await audit.record("auth.login", user=user, request=request, details={"source": user["auth_source"]})
    return _user_out(user)


@router.post("/logout")
async def logout(request: Request, response: Response, user: dict = Depends(current_user)):
    await destroy_session(request, response)
    await audit.record("auth.logout", user=user, request=request)
    return {"ok": True}


@router.get("/me")
async def me(user: dict = Depends(current_user)):
    return _user_out(user)


@router.post("/password")
async def change_password(body: PasswordIn, request: Request, user: dict = Depends(current_user)):
    if user["auth_source"] != "local":
        raise HTTPException(400, "Usuários do AD alteram a senha no Active Directory")
    h = await db.pool().fetchval("SELECT password_hash FROM users WHERE id=$1", user["id"])
    if not verify_password(h, body.current_password):
        raise HTTPException(400, "Senha atual incorreta")
    if len(body.new_password) < 10:
        raise HTTPException(400, "A nova senha precisa ter pelo menos 10 caracteres")
    await db.pool().execute("UPDATE users SET password_hash=$2, updated_at=now() WHERE id=$1",
                            user["id"], hash_password(body.new_password))
    await audit.record("user.password_change", user=user, request=request, object_type="user", object_id=user["id"])
    return {"ok": True}
