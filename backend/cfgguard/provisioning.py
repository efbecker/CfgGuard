"""Assistente de provisionamento do PostgreSQL: local, remoto via SSH ou banco existente.

Cada execução tem um log em memória (transmitido por SSE) e em arquivo em
/var/lib/cfgguard/provisioning/. Ao final grava o DSN em /etc/cfgguard/database.env,
aplica migrações e o catálogo inicial.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import shlex
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import asyncpg
import asyncssh

from . import db
from .seeds import apply_seeds
from .settings import load_settings, write_database_url

log = logging.getLogger("cfgguard.provisioning")


@dataclass
class Run:
    id: str
    mode: str
    target_host: str | None
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    status: str = "running"  # running | success | failed
    lines: list[str] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    pg_version: str | None = None
    pg_port: int | None = None

    def parse_ok(self, line: str) -> None:
        if "CFGGUARD_PROVISION_OK" in line:
            import re

            m = re.search(r"pg_port=(\d+)", line)
            self.pg_port = int(m.group(1)) if m else None
            self.pg_version = line.split("pg_version=")[-1].strip()

    def emit(self, line: str) -> None:
        line = line.rstrip("\n")
        stamp = datetime.now().strftime("%H:%M:%S")
        self.lines.append(f"[{stamp}] {line}")
        self.changed.set()
        self.changed = asyncio.Event()
        try:
            d = load_settings().provisioning_dir
            d.mkdir(parents=True, exist_ok=True)
            with open(d / f"{self.id}.log", "a") as f:
                f.write(self.lines[-1] + "\n")
        except OSError:
            pass

    def as_dict(self) -> dict:
        return {"id": self.id, "mode": self.mode, "target_host": self.target_host, "status": self.status,
                "started_at": self.started_at, "finished_at": self.finished_at, "lines": len(self.lines)}


RUNS: dict[str, Run] = {}
_lock = asyncio.Lock()


def script_path() -> Path:
    p = load_settings().install_dir / "deploy" / "scripts" / "provision-pg.sh"
    if not p.exists():  # execução a partir do repositório (desenvolvimento)
        p = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "provision-pg.sh"
    return p


def build_dsn(host: str, port: int, dbname: str, user: str, password: str, sslmode: str | None) -> str:
    dsn = f"postgresql://{quote(user)}:{quote(password, safe='')}@{host}:{port}/{dbname}"
    if sslmode:
        dsn += f"?sslmode={sslmode}"
    return dsn


async def start(mode: str, params: dict, on_ready=None) -> Run:
    if _lock.locked():
        raise RuntimeError("Já existe um provisionamento em andamento")
    run = Run(id=uuid.uuid4().hex, mode=mode, target_host=params.get("host"))
    RUNS[run.id] = run
    asyncio.create_task(_execute(run, params, on_ready))
    return run


async def _execute(run: Run, params: dict, on_ready) -> None:
    async with _lock:
        try:
            if run.mode == "local":
                dsn = await _local(run, params)
            elif run.mode == "remote_ssh":
                dsn = await _remote(run, params)
            elif run.mode == "existing":
                dsn = params["dsn"]
            else:
                raise RuntimeError(f"Modo desconhecido: {run.mode}")
            await _finalize(run, dsn, on_ready, bool(params.get("migrate_data")))
            run.status = "success"
            run.emit("✔ Provisionamento concluído com sucesso")
        except Exception as e:  # noqa: BLE001
            log.exception("Provisionamento falhou")
            run.status = "failed"
            run.emit(f"✖ FALHA: {e}")
        finally:
            run.finished_at = datetime.now(timezone.utc)
            await _persist(run)
            run.changed.set()


async def _local(run: Run, p: dict) -> str:
    password = secrets.token_urlsafe(24)
    script = script_path()
    args = ["sudo", "-n", str(script), "--db", p.get("dbname", "cfgguard"), "--user", p.get("dbuser", "cfgguard")]
    run.emit(f"$ {' '.join(shlex.quote(a) for a in args)}")
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    proc.stdin.write((password + "\n").encode())
    await proc.stdin.drain()
    proc.stdin.close()
    async for raw in proc.stdout:
        line = raw.decode(errors="replace")
        run.parse_ok(line)
        run.emit(line)
    rc = await proc.wait()
    if rc != 0:
        raise RuntimeError(f"script de provisionamento saiu com código {rc}")
    return build_dsn("127.0.0.1", run.pg_port or 5432, p.get("dbname", "cfgguard"), p.get("dbuser", "cfgguard"), password, None)


async def _remote(run: Run, p: dict) -> str:
    host, port = p["host"], int(p.get("ssh_port") or 22)
    dbname, dbuser = p.get("dbname", "cfgguard"), p.get("dbuser", "cfgguard")
    password = secrets.token_urlsafe(24)
    kw: dict = dict(host=host, port=port, username=p["ssh_user"], known_hosts=None, connect_timeout=20)
    if p.get("ssh_key"):
        kw["client_keys"] = [asyncssh.import_private_key(p["ssh_key"], passphrase=p.get("ssh_key_passphrase") or None)]
        kw["password"] = None
    else:
        kw["password"] = p.get("ssh_password")
        kw["client_keys"] = None
    run.emit(f"Conectando via SSH em {p['ssh_user']}@{host}:{port} ...")
    async with asyncssh.connect(**kw) as conn:
        run.emit(f"SSH conectado ({conn.get_extra_info('server_version')})")
        client_ip = (await conn.run("echo ${SSH_CLIENT%% *}", check=False)).stdout.strip()
        allow = p.get("allow_cidr") or (f"{client_ip}/32" if ":" not in client_ip else f"{client_ip}/128")
        run.emit(f"IP da aplicação visto pelo servidor: {client_ip} → liberado no pg_hba: {allow}")
        nopass = (await conn.run("sudo -n true", check=False)).exit_status == 0
        sudo_pw = p.get("sudo_password") or p.get("ssh_password")
        if not nopass and not sudo_pw:
            raise RuntimeError("O usuário exige senha para sudo; informe a senha do sudo")
        body = script_path().read_text()
        remote_script = f"DBPASS='{password}'\n" + body.split("\n", 1)[1]
        args = (f"--db {shlex.quote(dbname)} --user {shlex.quote(dbuser)} --listen '*' "
                f"--allow-cidr {shlex.quote(allow)}")
        if nopass:
            cmd = f"sudo -n bash -s -- {args}"
            stdin = remote_script
        else:
            cmd = f"sudo -S -p '' bash -s -- {args}"
            stdin = sudo_pw + "\n" + remote_script
        run.emit(f"$ {cmd}")
        proc = await conn.create_process(cmd, stderr=asyncssh.STDOUT)
        proc.stdin.write(stdin)
        proc.stdin.write_eof()
        async for line in proc.stdout:
            run.parse_ok(line)
            run.emit(line)
        await proc.wait()
        if proc.exit_status != 0:
            raise RuntimeError(f"script remoto saiu com código {proc.exit_status}")
    db_host = p.get("db_host") or host
    return build_dsn(db_host, int(p.get("db_port") or run.pg_port or 5432), dbname, dbuser, password, "require")


async def _finalize(run: Run, dsn: str, on_ready, migrate_data: bool = False) -> None:
    run.emit("Validando conexão a partir da aplicação ...")
    for attempt in range(5):
        try:
            ver = await db.test_dsn(dsn)
            break
        except (OSError, asyncpg.PostgresError) as e:
            if attempt == 4:
                raise RuntimeError(f"não foi possível conectar no banco: {e}") from e
            await asyncio.sleep(2)
    run.pg_version = run.pg_version or ver
    run.emit(f"Conectado: PostgreSQL {ver}")
    if migrate_data and db.is_connected():
        await _copy_current_database(run, dsn)
    conn = await asyncpg.connect(db.normalize_dsn(dsn))
    try:
        applied = await db.migrate(conn)
        run.emit(f"Migrações aplicadas: {', '.join(applied) or 'nenhuma pendente'}")
        await db._init_conn(conn)
        await apply_seeds(conn)
        run.emit("Catálogo inicial carregado (tipos, plataformas, templates, agendas, retenção)")
    finally:
        await conn.close()
    write_database_url(dsn)
    from .settings import DB_ENV

    run.emit(f"DSN gravado em {DB_ENV} (workers e agendador conectam automaticamente)")
    if on_ready:
        await on_ready(dsn)


async def _copy_current_database(run: Run, new_dsn: str) -> None:
    """Copia os dados do banco atual para o novo (pg_dump | pg_restore)."""
    import os
    import tempfile

    from .services.dbbackup import split_password

    s = load_settings()
    run.emit("Copiando os dados do banco atual para o novo (pg_dump → pg_restore) ...")
    fd, path = tempfile.mkstemp(suffix=".dump", dir=s.data_dir if s.data_dir.exists() else None)
    os.close(fd)
    try:
        for args, src in ((["pg_dump", "--format=custom", "--no-owner", f"--file={path}"], s.database_url),
                          (["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", path], new_dsn)):
            plain, pw = split_password(src)
            env = dict(os.environ)
            if pw:
                env["PGPASSWORD"] = pw
            proc = await asyncio.create_subprocess_exec(
                *args, f"--dbname={plain}", env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            out, _ = await proc.communicate()
            for line in out.decode(errors="replace").splitlines()[-20:]:
                run.emit(line)
            if proc.returncode != 0:
                raise RuntimeError(f"{args[0]} falhou (código {proc.returncode}); o banco atual continua em uso")
        run.emit("Dados copiados")
    finally:
        os.unlink(path)


async def _persist(run: Run) -> None:
    if not db.is_connected():
        return
    try:
        await db.pool().execute(
            """INSERT INTO provisioning_runs(mode, target_host, pg_version, status, started_at, finished_at, log)
               VALUES ($1,$2,$3,$4,$5,$6,$7)""",
            run.mode, run.target_host, run.pg_version, run.status, run.started_at, run.finished_at,
            "\n".join(run.lines))
    except Exception:  # noqa: BLE001
        log.exception("Não foi possível gravar o histórico do provisionamento")
