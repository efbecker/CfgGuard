"""Integração com Active Directory / LDAP via ldap3 (executada em thread)."""
from __future__ import annotations

import ssl
import tempfile
from dataclasses import dataclass, field

from ldap3 import NONE, SUBTREE, Connection, Server, ServerPool, Tls, FIRST
from ldap3.utils.conv import escape_filter_chars

from .auth import ROLE_LEVEL

IN_CHAIN = "1.2.840.113556.1.4.1941"  # LDAP_MATCHING_RULE_IN_CHAIN (grupos aninhados no AD)


@dataclass
class LdapConfig:
    server_uris: list[str]
    use_starttls: bool = False
    verify_tls: bool = True
    ca_cert_pem: str | None = None
    bind_dn: str | None = None
    bind_password: str | None = None
    user_base_dn: str = ""
    user_filter: str = "(&(objectClass=user)(sAMAccountName={username}))"
    group_base_dn: str | None = None
    nested_groups: bool = True
    timeout_seconds: int = 5


@dataclass
class LdapResult:
    ok: bool
    message: str
    user_dn: str | None = None
    display_name: str | None = None
    email: str | None = None
    groups: list[str] = field(default_factory=list)


def _server_pool(cfg: LdapConfig) -> ServerPool:
    tls = None
    ca_file = None
    if cfg.ca_cert_pem:
        f = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False)
        f.write(cfg.ca_cert_pem)
        f.close()
        ca_file = f.name
    tls = Tls(
        validate=ssl.CERT_REQUIRED if cfg.verify_tls else ssl.CERT_NONE,
        ca_certs_file=ca_file,
        version=ssl.PROTOCOL_TLS_CLIENT,
    )
    servers = [
        Server(uri, use_ssl=uri.lower().startswith("ldaps://"), tls=tls, get_info=NONE,
               connect_timeout=cfg.timeout_seconds)
        for uri in cfg.server_uris
    ]
    # active=1: tenta cada servidor uma vez (active=True repetiria para sempre com o AD fora do ar)
    return ServerPool(servers, FIRST, active=1, exhaust=True)


def _connect(cfg: LdapConfig, user: str | None, password: str | None) -> Connection:
    conn = Connection(_server_pool(cfg), user=user, password=password, auto_bind=False,
                      receive_timeout=cfg.timeout_seconds, raise_exceptions=False)
    conn.open()
    if cfg.use_starttls:
        conn.start_tls()
    if not conn.bind():
        raise PermissionError(f"Bind recusado para {user or 'anônimo'}: {conn.result.get('description')}")
    return conn


def _err(e: Exception) -> str:
    if "no active server" in str(e):
        return ("nenhum servidor do AD respondeu. Confira nome/IP, porta (ldaps 636, ldap 389) e firewall "
                "entre o CfgGuard e o controlador de domínio")
    return str(e)


def test_connection(cfg: LdapConfig) -> LdapResult:
    try:
        conn = _connect(cfg, cfg.bind_dn, cfg.bind_password)
        who = conn.extend.standard.who_am_i()
        conn.unbind()
        return LdapResult(True, f"Conexão e bind OK ({who or cfg.bind_dn})")
    except Exception as e:  # noqa: BLE001
        return LdapResult(False, f"Falha: {_err(e)}")


def _find_user(conn: Connection, cfg: LdapConfig, username: str):
    flt = cfg.user_filter.replace("{username}", escape_filter_chars(username))
    conn.search(cfg.user_base_dn, flt, SUBTREE, attributes=["displayName", "mail", "memberOf", "cn"], size_limit=2)
    if len(conn.entries) != 1:
        return None
    return conn.entries[0]


def _groups(conn: Connection, cfg: LdapConfig, entry) -> list[str]:
    dn = entry.entry_dn
    if cfg.nested_groups and cfg.group_base_dn:
        conn.search(cfg.group_base_dn, f"(member:{IN_CHAIN}:={escape_filter_chars(dn)})", SUBTREE,
                    attributes=["cn"])
        return [e.entry_dn for e in conn.entries]
    return [str(g) for g in (entry.memberOf.values if "memberOf" in entry else [])]


def authenticate(cfg: LdapConfig, username: str, password: str) -> LdapResult:
    if not password:
        return LdapResult(False, "Senha vazia")
    try:
        svc = _connect(cfg, cfg.bind_dn, cfg.bind_password)
    except Exception as e:  # noqa: BLE001
        return LdapResult(False, f"Falha ao conectar no AD: {_err(e)}")
    try:
        entry = _find_user(svc, cfg, username)
        if entry is None:
            return LdapResult(False, "Usuário não encontrado no diretório")
        user_dn = entry.entry_dn
        try:
            uc = _connect(cfg, user_dn, password)
            uc.unbind()
        except PermissionError:
            return LdapResult(False, "Usuário ou senha inválidos", user_dn=user_dn)
        groups = _groups(svc, cfg, entry)
        return LdapResult(
            True, "Autenticado",
            user_dn=user_dn,
            display_name=str(entry.displayName) if "displayName" in entry and entry.displayName else None,
            email=str(entry.mail) if "mail" in entry and entry.mail else None,
            groups=groups,
        )
    finally:
        svc.unbind()


def lookup(cfg: LdapConfig, username: str) -> LdapResult:
    """Busca o usuário com a conta de serviço (sem a senha dele), para cadastrar e mostrar os grupos."""
    try:
        svc = _connect(cfg, cfg.bind_dn, cfg.bind_password)
    except Exception as e:  # noqa: BLE001
        return LdapResult(False, f"Falha ao conectar no AD: {_err(e)}")
    try:
        entry = _find_user(svc, cfg, username)
        if entry is None:
            return LdapResult(False, f"Usuário '{username}' não encontrado em {cfg.user_base_dn or '(base vazia)'}")
        return LdapResult(
            True, "Encontrado no AD",
            user_dn=entry.entry_dn,
            display_name=str(entry.displayName) if "displayName" in entry and entry.displayName else None,
            email=str(entry.mail) if "mail" in entry and entry.mail else None,
            groups=_groups(svc, cfg, entry),
        )
    finally:
        svc.unbind()


def resolve_role(groups: list[str], mappings: list[dict], default_role: str | None) -> str | None:
    lower = {g.lower() for g in groups}
    best = None
    for m in sorted(mappings, key=lambda m: m["priority"]):
        if m["group_dn"].lower() in lower:
            if best is None or ROLE_LEVEL[m["role"]] > ROLE_LEVEL[best]:
                best = m["role"]
    return best or default_role


async def load_config(conn) -> tuple[LdapConfig | None, dict | None]:
    from .security import crypto

    r = await conn.fetchrow("SELECT * FROM ldap_settings WHERE id=1")
    if r is None:
        return None, None
    r = dict(r)
    bind_dn = bind_pw = None
    if r["bind_credential_id"]:
        c = await conn.fetchrow("SELECT username, secret_enc, secret_nonce FROM credentials WHERE id=$1",
                                r["bind_credential_id"])
        if c:
            bind_dn = c["username"]
            bind_pw = crypto.decrypt(c["secret_enc"], c["secret_nonce"])
    cfg = LdapConfig(
        server_uris=r["server_uris"] or [],
        use_starttls=r["use_starttls"],
        verify_tls=r["verify_tls"],
        ca_cert_pem=r["ca_cert_pem"],
        bind_dn=bind_dn,
        bind_password=bind_pw,
        user_base_dn=r["user_base_dn"] or "",
        user_filter=r["user_filter"],
        group_base_dn=r["group_base_dn"],
        nested_groups=r["nested_groups"],
        timeout_seconds=r["timeout_seconds"],
    )
    return cfg, r
