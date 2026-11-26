"""Backup do próprio PostgreSQL (pg_dump formato custom), cifragem opcional, rotação e restauração."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

import asyncpg

from .. import db
from ..security import crypto, filecrypt
from ..settings import DB_ENV, load_settings

log = logging.getLogger(__name__)

# Tabelas mostradas na tela "Conteúdo do banco" e gravadas junto de cada backup
STAT_TABLES = {
    "customers": "Clientes", "devices": "Ativos", "credentials": "Credenciais", "config_targets": "Alvos",
    "config_versions": "Versões", "config_blobs": "Arquivos únicos", "schedules": "Agendas",
    "users": "Usuários", "jobs": "Execuções", "audit_log": "Auditoria",
}


def split_password(dsn: str) -> tuple[str, str | None]:
    u = urlsplit(db.normalize_dsn(dsn))
    pw = unquote(u.password) if u.password else None
    netloc = u.hostname or ""
    if u.username:
        netloc = f"{u.username}@{netloc}"
    if u.port:
        netloc += f":{u.port}"
    return urlunsplit((u.scheme, netloc, u.path, u.query, u.fragment)), pw


def _pg_env() -> tuple[str, dict]:
    dsn, pw = split_password(load_settings().database_url)
    env = dict(os.environ)
    if pw:
        env["PGPASSWORD"] = pw
    return dsn, env


def backup_dir() -> Path:
    d = load_settings().db_backup_dir
    d.mkdir(parents=True, exist_ok=True)
    return d


# ------------------------------------------------------------------ senha do backup (cifrada com a chave mestra)
async def get_password(conn) -> str | None:
    v = await db.get_setting("dbbackup.password", None, conn=conn)
    if not v:
        return None
    return crypto.decrypt(base64.b64decode(v["ct"]), base64.b64decode(v["nonce"]), aad=b"dbbackup")


async def set_password(conn, password: str | None, user_id: int | None) -> None:
    if not password:
        await conn.execute("DELETE FROM app_settings WHERE key='dbbackup.password'")
        return
    ct, nonce = crypto.encrypt(password, aad=b"dbbackup")
    await db.set_setting("dbbackup.password", {"ct": base64.b64encode(ct).decode(),
                                               "nonce": base64.b64encode(nonce).decode()}, user_id, conn=conn)


# ------------------------------------------------------------------ estatísticas
async def collect_stats(conn) -> dict:
    counts = {}
    for t in STAT_TABLES:
        counts[t] = await conn.fetchval(f"SELECT count(*) FROM {t}")  # nomes fixos acima
    return {
        "counts": counts,
        "db_size": await conn.fetchval("SELECT pg_database_size(current_database())"),
        "last_version_at": await conn.fetchval("SELECT max(captured_at) FROM config_versions"),
        "last_audit_at": await conn.fetchval("SELECT max(ts) FROM audit_log"),
        "server_version": await conn.fetchval("SHOW server_version"),
        "database": await conn.fetchval("SELECT current_database()"),
    }


def _json_stats(st: dict) -> dict:
    return {"counts": st["counts"], "db_size": st["db_size"]}


# ------------------------------------------------------------------ utilitários de arquivo
async def _run(*args: str, env: dict | None = None) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(*args, env=env, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate()
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace").strip()


async def verify_dump(plain: Path) -> int:
    """Lê o índice do dump com pg_restore --list; devolve o nº de objetos ou levanta ValueError."""
    rc, out, err = await _run("pg_restore", "--list", str(plain))
    if rc != 0:
        raise ValueError("O arquivo não é um backup válido do pg_dump (formato custom): " + err[-300:])
    return sum(1 for ln in out.splitlines() if ln and not ln.startswith(";"))


async def plain_copy(path: Path, password: str | None) -> tuple[Path, bool]:
    """Devolve (arquivo em claro, é_temporário). Decifra para um temporário se o arquivo for cifrado."""
    if not filecrypt.is_encrypted(path):
        return path, False
    if not password:
        raise filecrypt.BadPassword("Este backup é cifrado: informe a senha do backup")
    tmp = path.with_name(path.name + ".plain.tmp")
    await asyncio.to_thread(filecrypt.decrypt_file, path, tmp, password)
    return tmp, True


def _sha256_file(p: Path) -> bytes:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.digest()


# ------------------------------------------------------------------ backup
async def run_backup(conn, job_id: int | None, trigger: str, user_id: int | None, origin: str | None = None) -> dict:
    origin = origin or ("manual" if trigger == "manual" else "scheduled")
    d = backup_dir()
    stamp = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    prefix = "cfgguard-seguranca" if origin == "safety" else "cfgguard"
    password = await get_password(conn)
    name = f"{prefix}-{stamp}.dump" + (".enc" if password else "")
    path, tmp = d / name, d / f"{prefix}-{stamp}.partial"
    bid = await conn.fetchval(
        """INSERT INTO db_backups(job_id, status, trigger, requested_by, file_name, origin, encrypted)
           VALUES ($1,'running',$2,$3,$4,$5,$6) RETURNING id""",
        job_id, trigger, user_id, name, origin, bool(password),
    )
    try:
        stats = _json_stats(await collect_stats(conn))
        dsn, env = _pg_env()
        rc, _, err = await _run("pg_dump", "--format=custom", "--compress=6", "--no-owner", f"--file={tmp}",
                                f"--dbname={dsn}", env=env)
        if rc != 0:
            raise ValueError(err[-2000:] or f"pg_dump saiu com código {rc}")
        os.chmod(tmp, 0o600)
        objects = await verify_dump(tmp)
        if password:
            await asyncio.to_thread(filecrypt.encrypt_file, tmp, path, password)
            tmp.unlink()
        else:
            tmp.rename(path)
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        await conn.execute(
            "UPDATE db_backups SET status='failed', finished_at=now(), error_message=$2 WHERE id=$1", bid, str(e))
        return {"id": bid, "status": "failed", "error": str(e)}
    h = await asyncio.to_thread(_sha256_file, path)
    size = path.stat().st_size
    msg = f"Verificado: {objects} objetos" + (", cifrado AES-256" if password else "")
    await conn.execute(
        """UPDATE db_backups SET status='success', finished_at=now(), size_bytes=$2, sha256=$3, contents=$4, message=$5
            WHERE id=$1""", bid, size, h, stats, msg)
    rotated = await rotate(conn)
    return {"id": bid, "status": "success", "file": name, "size": size, "rotated": rotated}


async def rotate(conn) -> int:
    """Mantém os N backups mais recentes (agendados, manuais e de segurança). Enviados não entram na conta."""
    keep = int(await db.get_setting("dbbackup.keep_count", 14, conn=conn))
    await conn.execute("""UPDATE db_backups SET status='failed', finished_at=now(), error_message='Interrompido'
                           WHERE status='running' AND started_at < now() - interval '6 hours'""")
    old = await conn.fetch(
        """SELECT id, file_name FROM db_backups
            WHERE deleted_at IS NULL AND status='success' AND origin <> 'upload'
            ORDER BY started_at DESC, id DESC OFFSET $1""", max(keep, 1))
    for r in old:
        remove_file(r["file_name"])
        await conn.execute("UPDATE db_backups SET deleted_at=now(), message=coalesce(message,'') || ' · rotacionado' "
                           "WHERE id=$1", r["id"])
    return len(old)


def remove_file(file_name: str | None) -> None:
    if file_name:
        (load_settings().db_backup_dir / Path(file_name).name).unlink(missing_ok=True)


# ------------------------------------------------------------------ upload
SAFE = re.compile(r"[^A-Za-z0-9._-]+")


async def store_upload(conn, chunks, original_name: str, password: str | None, user_id: int) -> dict:
    d = backup_dir()
    stamp = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    base = SAFE.sub("_", Path(original_name or "backup.dump").name)[:80] or "backup.dump"
    path = d / f"enviado-{stamp}-{base}"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    size = 0
    try:
        with os.fdopen(fd, "wb") as f:
            async for c in chunks:
                f.write(c)
                size += len(c)
        if size == 0:
            raise ValueError("Arquivo vazio")
        encrypted = filecrypt.is_encrypted(path)
        plain, temp = await plain_copy(path, password or await get_password(conn))
        try:
            objects = await verify_dump(plain)
        finally:
            if temp:
                plain.unlink(missing_ok=True)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    h = await asyncio.to_thread(_sha256_file, path)
    bid = await conn.fetchval(
        """INSERT INTO db_backups(status, trigger, requested_by, file_name, size_bytes, sha256, finished_at,
                                  origin, encrypted, message)
           VALUES ('success','manual',$1,$2,$3,$4,now(),'upload',$5,$6) RETURNING id""",
        user_id, path.name, size, h, encrypted,
        f"Enviado: {original_name} · verificado: {objects} objetos" + (", cifrado" if encrypted else ""))
    return {"id": bid, "file": path.name, "size": size, "objects": objects, "encrypted": encrypted}


# ------------------------------------------------------------------ restauração
class RestoreState:
    def __init__(self) -> None:
        self.running = False
        self.status: str | None = None   # running | success | failed
        self.backup_id: int | None = None
        self.log: list[str] = []
        self.started_at: datetime | None = None
        self.finished_at: datetime | None = None

    def note(self, msg: str) -> None:
        log.info("restauração: %s", msg)
        self.log.append(f"{datetime.now():%H:%M:%S} {msg}")

    def public(self) -> dict:
        return {"running": self.running, "status": self.status, "backup_id": self.backup_id, "log": self.log,
                "started_at": self.started_at, "finished_at": self.finished_at}


RESTORE = RestoreState()


async def restore(backup_id: int, password: str | None, user: dict, session_hash: bytes | None) -> None:
    """Restaura um backup sobre o banco atual. Executa em segundo plano no processo web."""
    st = RESTORE
    st.running, st.status, st.backup_id, st.log = True, "running", backup_id, []
    st.started_at, st.finished_at = datetime.now(timezone.utc), None
    plain = None
    temp = False
    try:
        async with db.pool().acquire() as conn:
            r = await conn.fetchrow("SELECT * FROM db_backups WHERE id=$1", backup_id)
            if r is None or r["deleted_at"] or r["status"] != "success":
                raise ValueError("Backup não encontrado ou já removido")
            path = load_settings().db_backup_dir / Path(r["file_name"]).name
            if not path.exists():
                raise ValueError("O arquivo do backup não está mais no disco")
            st.note(f"Arquivo {r['file_name']}")
            plain, temp = await plain_copy(path, password or await get_password(conn))
            st.note(f"Arquivo íntegro: {await verify_dump(plain)} objetos")

            st.note("Gerando backup de segurança do estado atual…")
            safety = await run_backup(conn, None, "manual", user["id"], origin="safety")
            if safety["status"] != "success":
                raise ValueError(f"Backup de segurança falhou, restauração cancelada: {safety.get('error')}")
            st.note(f"Backup de segurança OK: {safety['file']}")

            # o histórico de backups e a sessão de quem restaura sobrevivem à restauração
            history = [dict(x) for x in await conn.fetch("SELECT * FROM db_backups ORDER BY id")]
            session = None
            if session_hash is not None:
                session = await conn.fetchrow(
                    "SELECT s.*, u.username FROM user_sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=$1",
                    session_hash)

        st.note("Restaurando (pg_restore em transação única; se falhar nada é alterado)…")
        dsn, env = _pg_env()
        env["PGOPTIONS"] = "-c lock_timeout=120000"
        rc, _, err = await _run("pg_restore", "--clean", "--if-exists", "--single-transaction", "--no-owner",
                                "--no-privileges", f"--dbname={dsn}", str(plain), env=env)
        if rc != 0:
            raise ValueError("pg_restore falhou, o banco não foi alterado: " + err[-1500:])
        st.note("Dados restaurados")

        await db.pool().expire_connections()
        async with db.pool().acquire() as conn:
            applied = await db.migrate(conn)
            if applied:
                st.note(f"Esquema atualizado: {', '.join(applied)}")
            async with conn.transaction():
                await _reconcile(conn, history, session, backup_id)
            st.note("Histórico de backups preservado; execuções pendentes do backup canceladas")
            from .. import audit
            await audit.record("dbbackup.restore", user=user, conn=conn, object_type="db_backup",
                               object_id=backup_id, details={"file": r["file_name"], "safety": safety["file"]})
            await conn.execute("SELECT pg_notify('cfgguard_events', $1)", '{"event":"db_restored"}')
        try:
            os.utime(DB_ENV)  # workers e scheduler reiniciam e reconectam
            st.note("Workers e agendador sendo reiniciados")
        except OSError:
            pass
        st.status = "success"
        st.note("Restauração concluída")
    except Exception as e:  # noqa: BLE001
        st.status = "failed"
        st.note(f"ERRO: {e}")
        log.exception("Falha na restauração")
    finally:
        if temp and plain is not None:
            plain.unlink(missing_ok=True)
        st.running = False
        st.finished_at = datetime.now(timezone.utc)


async def _reconcile(conn, history: list[dict], session, backup_id: int) -> None:
    users = {r["id"]: r["username"] for r in await conn.fetch("SELECT id, username FROM users")}
    await conn.execute("DELETE FROM db_backups")
    cols = [c for c in history[0].keys()] if history else []
    for h in history:
        h["job_id"] = None
        if h.get("requested_by") not in users:
            h["requested_by"] = None
        if h["id"] == backup_id:
            h["restored_at"] = datetime.now(timezone.utc)
        await conn.execute(
            f"INSERT INTO db_backups({', '.join(cols)}) OVERRIDING SYSTEM VALUE "
            f"VALUES ({', '.join(f'${i + 1}' for i in range(len(cols)))})", *[h[c] for c in cols])
    await conn.execute("SELECT setval(pg_get_serial_sequence('db_backups','id'), "
                       "greatest((SELECT max(id) FROM db_backups), 1))")
    await conn.execute(
        """UPDATE jobs SET status='cancelled', finished_at=now(),
                  error_message='Cancelado: banco restaurado a partir de backup'
            WHERE status IN ('queued','running')""")
    await conn.execute("UPDATE config_targets SET health='unknown' WHERE health='running'")
    if session is not None and users.get(session["user_id"]) == session["username"]:
        s = dict(session)
        s.pop("username")
        scols = list(s.keys())
        try:
            await conn.execute(
                f"INSERT INTO user_sessions({', '.join(scols)}) VALUES "
                f"({', '.join(f'${i + 1}' for i in range(len(scols)))}) ON CONFLICT DO NOTHING",
                *[s[c] for c in scols])
        except asyncpg.PostgresError:
            pass
