"""Certificado HTTPS do domínio: validação, armazenamento no banco e aplicação no Apache.

O certificado (com a cadeia) e a chave privada cifrada ficam na tabela tls_certificate. A aplicação no
Apache é feita por deploy/scripts/apply-tls.sh, como root via sudo restrito. Ao conectar no banco, a
aplicação compara o certificado guardado com o aplicado (/etc/cfgguard/tls/active.env) e reaplica
sozinha se forem diferentes, o que traz o HTTPS de volta numa reinstalação que use o mesmo banco.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed448, ed25519, rsa
from cryptography.x509.oid import ExtensionOID, NameOID

from .. import db
from ..security import crypto
from ..settings import CONFIG_DIR, load_settings

log = logging.getLogger("cfgguard.tls")

KEY_AAD = b"cfgguard:tls-key"
ACTIVE_ENV = CONFIG_DIR / "tls" / "active.env"
MAX_FILE_BYTES = 256 * 1024
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$")
_lock = asyncio.Lock()


class TlsError(ValueError):
    """Problema no certificado/chave enviados, com mensagem para o usuário."""


@dataclass
class Bundle:
    domain: str
    fullchain_pem: str
    key_pem: str
    subject_cn: str | None
    issuer_cn: str | None
    sans: list[str]
    not_before: datetime
    not_after: datetime
    fingerprint: str
    chain_count: int
    warnings: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ leitura dos arquivos
def _decode_upload(data: str | bytes | None) -> bytes:
    """Aceita o conteúdo em texto (PEM) ou em base64 (qualquer formato, inclusive DER)."""
    if data is None:
        return b""
    raw = data.encode() if isinstance(data, str) else data
    if b"-----BEGIN" not in raw:
        try:
            raw = base64.b64decode(raw, validate=False)
        except ValueError:
            pass
    if len(raw) > MAX_FILE_BYTES:
        raise TlsError("Arquivo grande demais para um certificado")
    return raw


def parse_certs(raw: bytes, what: str = "certificado") -> list[x509.Certificate]:
    if not raw.strip():
        return []
    if b"-----BEGIN" in raw:
        try:
            certs = x509.load_pem_x509_certificates(raw)
        except ValueError:
            certs = []
        if not certs:
            raise TlsError(f"O arquivo de {what} não tem nenhum certificado PEM válido")
        return certs
    try:
        return [x509.load_der_x509_certificate(raw)]
    except ValueError:
        raise TlsError(f"O arquivo de {what} não é um certificado PEM, CRT ou DER válido")


def parse_key(raw: bytes):
    if not raw.strip():
        raise TlsError("Envie a chave privada")
    loader = serialization.load_pem_private_key if b"-----BEGIN" in raw else serialization.load_der_private_key
    try:
        key = loader(raw, password=None)
    except TypeError:
        raise TlsError("A chave privada está protegida por senha. Envie a chave sem senha "
                       "(openssl pkey -in chave.key -out chave-sem-senha.key)")
    except (ValueError, Exception):  # noqa: BLE001 - formatos inválidos geram exceções variadas
        raise TlsError("A chave privada não é um arquivo PEM/KEY válido")
    if not isinstance(key, (rsa.RSAPrivateKey, ec.EllipticCurvePrivateKey, ed25519.Ed25519PrivateKey,
                            ed448.Ed448PrivateKey)):
        raise TlsError("Tipo de chave privada não suportado (use RSA ou ECDSA)")
    return key


# ------------------------------------------------------------------ metadados
def _cn(name: x509.Name) -> str | None:
    attrs = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    if attrs:
        return str(attrs[0].value)
    attrs = name.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
    return str(attrs[0].value) if attrs else None


def dns_names(cert: x509.Certificate) -> list[str]:
    try:
        ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
        return [n.lower() for n in ext.value.get_values_for_type(x509.DNSName)]
    except x509.ExtensionNotFound:
        cn = _cn(cert.subject)
        return [cn.lower()] if cn else []


def name_matches(pattern: str, domain: str) -> bool:
    pattern, domain = pattern.lower().rstrip("."), domain.lower().rstrip(".")
    if pattern.startswith("*."):
        head, _, rest = domain.partition(".")
        return bool(head) and rest == pattern[2:]
    return pattern == domain


def fingerprint(cert: x509.Certificate) -> str:
    return cert.fingerprint(hashes.SHA256()).hex(":").upper()


def _pub_der(obj) -> bytes:
    return obj.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _issued_by(child: x509.Certificate, parent: x509.Certificate) -> bool:
    if child.issuer != parent.subject:
        return False
    try:
        child.verify_directly_issued_by(parent)
        return True
    except Exception:  # noqa: BLE001
        return False


def _self_signed(cert: x509.Certificate) -> bool:
    return cert.issuer == cert.subject and _issued_by(cert, cert)


# ------------------------------------------------------------------ validação completa
def build_bundle(domain: str, cert_data, key_data, chain_data=None, now: datetime | None = None) -> Bundle:
    """Valida domínio, certificado, chave e cadeia; devolve o fullchain ordenado e os metadados."""
    now = now or datetime.now(timezone.utc)
    domain = (domain or "").strip().lower().rstrip(".")
    if domain.startswith("https://") or domain.startswith("http://"):
        domain = domain.split("://", 1)[1].split("/", 1)[0]
    if not DOMAIN_RE.match(domain):
        raise TlsError("Informe o domínio completo, por exemplo cfgguard.empresa.com.br")

    certs = parse_certs(_decode_upload(cert_data), "certificado")
    if not certs:
        raise TlsError("Envie o certificado")
    extra = parse_certs(_decode_upload(chain_data), "cadeia intermediária")
    key = parse_key(_decode_upload(key_data))

    key_pub = _pub_der(key)
    leaf = next((c for c in certs + extra if _pub_der(c) == key_pub), None)
    if leaf is None:
        raise TlsError("A chave privada não corresponde ao certificado enviado")

    names = dns_names(leaf)
    if not any(name_matches(n, domain) for n in names):
        raise TlsError(f"O certificado não cobre o domínio {domain}. Nomes cobertos: {', '.join(names) or 'nenhum'}")
    nb, na = leaf.not_valid_before_utc, leaf.not_valid_after_utc
    if na <= now:
        raise TlsError(f"O certificado venceu em {na:%d/%m/%Y}")
    if nb > now:
        raise TlsError(f"O certificado só passa a valer em {nb:%d/%m/%Y %H:%M} UTC")

    # monta a cadeia na ordem: servidor -> intermediários (a raiz fica de fora, como recomenda o TLS)
    pool = [c for c in certs + extra if c is not leaf]
    chain = [leaf]
    warnings: list[str] = []
    cur = leaf
    while not _self_signed(cur):
        parent = next((c for c in pool if _issued_by(cur, c)), None)
        if parent is None:
            break
        pool.remove(parent)
        if _self_signed(parent):
            break
        chain.append(parent)
        cur = parent
        if len(chain) > 8:
            raise TlsError("Cadeia de certificados longa demais")
    if _self_signed(leaf):
        warnings.append("Certificado autoassinado: os navegadores vão mostrar alerta de segurança")
    elif not _self_signed(cur) and not any(_issued_by(cur, c) for c in certs + extra):
        if len(chain) == 1:
            warnings.append("Nenhum certificado intermediário foi enviado. Se a CA usa intermediária, envie o "
                            "fullchain ou a cadeia, senão alguns clientes vão recusar a conexão.")
    if (na - now).days < 30:
        warnings.append(f"O certificado vence em {(na - now).days} dias")

    fullchain = "".join(c.public_bytes(serialization.Encoding.PEM).decode() for c in chain)
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    return Bundle(domain=domain, fullchain_pem=fullchain, key_pem=key_pem, subject_cn=_cn(leaf.subject),
                  issuer_cn=_cn(leaf.issuer), sans=names, not_before=nb, not_after=na,
                  fingerprint=fingerprint(leaf), chain_count=len(chain), warnings=warnings)


# ------------------------------------------------------------------ estado aplicado no servidor
def read_active() -> dict:
    """Lê /etc/cfgguard/tls/active.env (gravado pelo apply-tls.sh)."""
    data: dict[str, str] = {}
    try:
        for line in ACTIVE_ENV.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                data[k.strip().lower()] = v.strip()
    except OSError:
        pass
    return data


def script_path() -> Path:
    p = load_settings().install_dir / "deploy" / "scripts" / "apply-tls.sh"
    if not p.exists():  # execução a partir do repositório (desenvolvimento)
        p = Path(__file__).resolve().parents[3] / "deploy" / "scripts" / "apply-tls.sh"
    return p


def staging_dir() -> Path:
    return load_settings().data_dir / "tls-staging"


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


async def _run_script(args: list[str]) -> tuple[bool, str]:
    script = script_path()
    if not script.exists():
        return False, f"Script não encontrado: {script}"
    try:
        proc = await asyncio.create_subprocess_exec(
            "sudo", "-n", str(script), *args, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
    except (OSError, asyncio.TimeoutError) as e:
        return False, f"Falha ao executar o script de HTTPS: {e}"
    text = out.decode(errors="replace").strip()
    if proc.returncode != 0:
        errs = [ln[len("ERRO: "):] for ln in text.splitlines() if ln.startswith("ERRO: ")]
        if "a password is required" in text or "may not run sudo" in text or "not allowed to execute" in text:
            errs = ["Sem permissão para aplicar o certificado. Rode o install.sh de novo para atualizar "
                    "/etc/sudoers.d/cfgguard."]
        return False, (errs[-1] if errs else text[-500:] or f"Saída {proc.returncode}")
    return True, text


async def apply_bundle(domain: str, fullchain_pem: str, key_pem: str) -> tuple[bool, str]:
    async with _lock:
        d = staging_dir()
        try:
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
            _write_private(d / "fullchain.pem", fullchain_pem)
            _write_private(d / "privkey.pem", key_pem)
        except OSError as e:
            return False, f"Não foi possível preparar os arquivos em {d}: {e}"
        try:
            return await _run_script(["--staged", "--domain", domain])
        finally:
            for n in ("fullchain.pem", "privkey.pem"):
                try:
                    (d / n).unlink()
                except OSError:
                    pass


async def apply_self_signed() -> tuple[bool, str]:
    async with _lock:
        return await _run_script(["--self-signed"])


# ------------------------------------------------------------------ banco
async def load_row(conn=None):
    return await (conn or db.pool()).fetchrow("SELECT * FROM tls_certificate WHERE id = 1")


async def save_bundle(b: Bundle, username: str | None, conn=None) -> None:
    ct, nonce = crypto.encrypt(b.key_pem, KEY_AAD)
    await (conn or db.pool()).execute(
        """INSERT INTO tls_certificate(id, domain, cert_pem, key_enc, key_nonce, subject_cn, issuer_cn, sans,
               not_before, not_after, fingerprint, chain_count, uploaded_by, uploaded_at, applied_at, apply_status,
               apply_message)
           VALUES (1,$1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,now(),NULL,'pending',NULL)
           ON CONFLICT (id) DO UPDATE SET domain=EXCLUDED.domain, cert_pem=EXCLUDED.cert_pem,
               key_enc=EXCLUDED.key_enc, key_nonce=EXCLUDED.key_nonce, subject_cn=EXCLUDED.subject_cn,
               issuer_cn=EXCLUDED.issuer_cn, sans=EXCLUDED.sans, not_before=EXCLUDED.not_before,
               not_after=EXCLUDED.not_after, fingerprint=EXCLUDED.fingerprint, chain_count=EXCLUDED.chain_count,
               uploaded_by=EXCLUDED.uploaded_by, uploaded_at=now(), applied_at=NULL, apply_status='pending',
               apply_message=NULL""",
        b.domain, b.fullchain_pem, ct, nonce, b.subject_cn, b.issuer_cn, b.sans, b.not_before, b.not_after,
        b.fingerprint, b.chain_count, username)


async def mark_applied(ok: bool, message: str, conn=None) -> None:
    await (conn or db.pool()).execute(
        "UPDATE tls_certificate SET apply_status=$1, apply_message=$2, applied_at=CASE WHEN $3 THEN now() "
        "ELSE applied_at END WHERE id=1", "active" if ok else "failed", message[-1000:], ok)


async def apply_stored(conn=None) -> tuple[bool, str]:
    r = await load_row(conn)
    if r is None:
        return False, "Nenhum certificado guardado"
    try:
        key_pem = crypto.decrypt(r["key_enc"], r["key_nonce"], KEY_AAD)
    except Exception:  # noqa: BLE001
        msg = ("Não foi possível decifrar a chave privada guardada. Este servidor usa outra chave mestra "
               "(/etc/cfgguard/master.key); envie o certificado e a chave de novo.")
        await mark_applied(False, msg, conn)
        return False, msg
    ok, out = await apply_bundle(r["domain"], r["cert_pem"], key_pem)
    await mark_applied(ok, out if not ok else f"Aplicado: https://{r['domain']}/", conn)
    return ok, out


async def ensure_applied_on_startup() -> None:
    """Reaplica o certificado do banco se o servidor estiver com outro (ex.: reinstalação com o mesmo banco)."""
    try:
        r = await load_row()
        if r is None:
            return
        active = read_active()
        if active.get("mode") == "custom" and active.get("fingerprint", "").upper() == r["fingerprint"]:
            if r["apply_status"] != "active":
                await mark_applied(True, f"Aplicado: https://{r['domain']}/")
            return
        if not script_path().exists():
            return
        log.info("Certificado do domínio %s guardado no banco não está aplicado; aplicando", r["domain"])
        ok, out = await apply_stored()
        (log.info if ok else log.warning)("Reaplicação do certificado HTTPS: %s", out.splitlines()[-1] if out else "")
    except Exception:  # noqa: BLE001 - nunca impede a aplicação de subir
        log.exception("Falha ao verificar o certificado HTTPS na inicialização")


def describe(r, active: dict | None = None) -> dict:
    active = read_active() if active is None else active
    now = datetime.now(timezone.utc)
    out: dict = {"server": {"mode": active.get("mode") or None, "domain": active.get("domain") or None,
                            "fingerprint": active.get("fingerprint") or None,
                            "applied_at": active.get("applied_at") or None}}
    if r is None:
        out["certificate"] = None
        return out
    out["certificate"] = {
        "domain": r["domain"], "subject_cn": r["subject_cn"], "issuer_cn": r["issuer_cn"], "sans": list(r["sans"]),
        "not_before": r["not_before"], "not_after": r["not_after"],
        "days_left": (r["not_after"] - now).days, "expired": r["not_after"] <= now,
        "fingerprint": r["fingerprint"], "chain_count": r["chain_count"], "uploaded_by": r["uploaded_by"],
        "uploaded_at": r["uploaded_at"], "applied_at": r["applied_at"], "apply_status": r["apply_status"],
        "apply_message": r["apply_message"],
        "in_use": active.get("mode") == "custom" and active.get("fingerprint", "").upper() == r["fingerprint"],
    }
    return out
