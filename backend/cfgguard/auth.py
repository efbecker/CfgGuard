"""Sessões, senhas locais (argon2id), RBAC e CSRF."""
from __future__ import annotations

import hashlib
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response

from . import db
from .settings import load_settings

SESSION_COOKIE = "cfgguard_session"
CSRF_COOKIE = "cfgguard_csrf"
ABSOLUTE_SESSION_HOURS = 24

ROLE_LEVEL = {"viewer": 1, "operator": 2, "admin": 3}
ROLE_LABEL = {"viewer": "Somente Leitura", "operator": "Analista NOC", "admin": "Administrador"}

_ph = PasswordHasher()


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(hash_: str | None, pw: str) -> bool:
    if not hash_:
        return False
    try:
        return _ph.verify(hash_, pw)
    except (VerificationError, InvalidHashError):
        return False


def sha256(s: str) -> bytes:
    return hashlib.sha256(s.encode()).digest()


# ---------------------------------------------------------------- rate limit de login
_failures: dict[str, list[float]] = defaultdict(list)
MAX_FAILURES, WINDOW_S = 8, 300


def check_rate_limit(key: str) -> None:
    now = time.monotonic()
    _failures[key] = [t for t in _failures[key] if now - t < WINDOW_S]
    if len(_failures[key]) >= MAX_FAILURES:
        raise HTTPException(429, "Muitas tentativas de login. Aguarde alguns minutos.")


def register_failure(key: str) -> None:
    _failures[key].append(time.monotonic())


def clear_failures(key: str) -> None:
    _failures.pop(key, None)


# ---------------------------------------------------------------- sessões
async def create_session(user_id: int, request: Request, response: Response) -> str:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    s = load_settings()
    await db.pool().execute(
        """INSERT INTO user_sessions(token_hash, user_id, csrf_token_hash, expires_at, client_ip, user_agent)
           VALUES ($1,$2,$3,$4,$5::inet,$6)""",
        sha256(token), user_id, sha256(csrf),
        datetime.now(timezone.utc) + timedelta(hours=ABSOLUTE_SESSION_HOURS),
        request.client.host if request.client else None,
        (request.headers.get("user-agent") or "")[:300],
    )
    response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=s.secure_cookies, samesite="strict",
                        path="/", max_age=ABSOLUTE_SESSION_HOURS * 3600)
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, secure=s.secure_cookies, samesite="strict",
                        path="/", max_age=ABSOLUTE_SESSION_HOURS * 3600)
    await db.pool().execute("UPDATE users SET last_login_at=now() WHERE id=$1", user_id)
    return csrf


async def destroy_session(request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        await db.pool().execute("DELETE FROM user_sessions WHERE token_hash=$1", sha256(token))
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


async def _session_user(request: Request) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    idle = load_settings().session_idle_minutes
    r = await db.pool().fetchrow(
        """UPDATE user_sessions s SET last_seen_at=now()
             FROM users u
            WHERE s.token_hash=$1 AND u.id=s.user_id AND u.is_active
              AND s.expires_at > now() AND s.last_seen_at > now() - make_interval(mins => $2)
        RETURNING u.id, u.username, u.display_name, u.email, u.role::text AS role, u.auth_source::text AS auth_source,
                  s.csrf_token_hash""",
        sha256(token), idle,
    )
    if r is None:
        return None
    user = dict(r)
    if request.method not in SAFE_METHODS:
        header = request.headers.get("x-csrf-token", "")
        if not header or sha256(header) != bytes(user["csrf_token_hash"]):
            raise HTTPException(403, {"code": "csrf", "message": "Token CSRF inválido. Recarregue a página."})
    user.pop("csrf_token_hash", None)
    return user


async def current_user(request: Request) -> dict:
    if not db.is_connected():
        raise HTTPException(503, {"code": "setup_required", "message": "Banco de dados não configurado"})
    user = await _session_user(request)
    if user is None:
        raise HTTPException(401, {"code": "unauthenticated", "message": "Sessão expirada ou inexistente"})
    request.state.user = user
    return user


def forbidden(role: str) -> HTTPException:
    return HTTPException(
        403,
        {
            "code": "forbidden",
            "required_role": role,
            "message": f"Esta ação requer o perfil {ROLE_LABEL[role]} ou superior.",
        },
    )


def require(role: str):
    async def dep(user: dict = Depends(current_user)) -> dict:
        if ROLE_LEVEL[user["role"]] < ROLE_LEVEL[role]:
            raise forbidden(role)
        return user

    return dep


require_viewer = require("viewer")
require_operator = require("operator")
require_admin = require("admin")


async def viewer_or_kiosk(request: Request) -> dict:
    """Painel NOC: aceita sessão normal ou token de kiosk (header X-Kiosk-Token ou ?kiosk=)."""
    if not db.is_connected():
        raise HTTPException(503, {"code": "setup_required", "message": "Banco de dados não configurado"})
    token = request.headers.get("x-kiosk-token") or request.query_params.get("kiosk")
    if token:
        r = await db.pool().fetchrow(
            """SELECT id, name, allowed_cidrs FROM kiosk_tokens
                WHERE token_hash=$1 AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())""",
            sha256(token),
        )
        if r is None:
            raise HTTPException(401, {"code": "kiosk_invalid", "message": "Token de painel inválido ou revogado"})
        if r["allowed_cidrs"]:
            ip = request.client.host if request.client else ""
            ok = await db.pool().fetchval("SELECT $1::inet <<= ANY($2::cidr[])", ip, r["allowed_cidrs"])
            if not ok:
                raise HTTPException(403, {"code": "kiosk_network", "message": "Rede não autorizada para este token"})
        return {"id": None, "username": f"kiosk:{r['name']}", "role": "viewer", "kiosk": True}
    return await current_user(request)
