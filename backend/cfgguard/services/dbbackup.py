"""Backup do próprio PostgreSQL via pg_dump (formato custom, compactado) e rotação."""
from __future__ import annotations

import asyncio
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

from .. import db
from ..settings import load_settings


def split_password(dsn: str) -> tuple[str, str | None]:
    u = urlsplit(db.normalize_dsn(dsn))
    pw = unquote(u.password) if u.password else None
    netloc = u.hostname or ""
    if u.username:
        netloc = f"{u.username}@{netloc}"
    if u.port:
        netloc += f":{u.port}"
    return urlunsplit((u.scheme, netloc, u.path, u.query, u.fragment)), pw


async def run_backup(conn, job_id: int | None, trigger: str, user_id: int | None) -> dict:
    s = load_settings()
    s.db_backup_dir.mkdir(parents=True, exist_ok=True)
    name = f"cfgguard-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.dump"
    path = s.db_backup_dir / name
    bid = await conn.fetchval(
        """INSERT INTO db_backups(job_id, status, trigger, requested_by, file_name)
           VALUES ($1,'running',$2,$3,$4) RETURNING id""",
        job_id, trigger, user_id, name,
    )
    dsn, pw = split_password(s.database_url)
    env = dict(os.environ)
    if pw:
        env["PGPASSWORD"] = pw
    proc = await asyncio.create_subprocess_exec(
        "pg_dump", "--format=custom", "--compress=6", "--no-owner", f"--file={path}", f"--dbname={dsn}",
        env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    if proc.returncode != 0:
        msg = err.decode(errors="replace").strip()[-2000:] or f"pg_dump saiu com código {proc.returncode}"
        path.unlink(missing_ok=True)
        await conn.execute(
            "UPDATE db_backups SET status='failed', finished_at=now(), error_message=$2 WHERE id=$1", bid, msg)
        return {"id": bid, "status": "failed", "error": msg}
    os.chmod(path, 0o600)
    h = await asyncio.to_thread(_sha256_file, path)
    size = path.stat().st_size
    await conn.execute(
        "UPDATE db_backups SET status='success', finished_at=now(), size_bytes=$2, sha256=$3 WHERE id=$1",
        bid, size, h)
    rotated = await rotate(conn)
    return {"id": bid, "status": "success", "file": name, "size": size, "rotated": rotated}


async def rotate(conn) -> int:
    s = load_settings()
    keep_days = int(await db.get_setting("dbbackup.keep_days", 14, conn=conn))
    old = await conn.fetch(
        """SELECT id, file_name FROM db_backups WHERE deleted_at IS NULL AND status='success'
              AND started_at < now() - make_interval(days => $1)""", keep_days)
    for r in old:
        if r["file_name"]:
            (s.db_backup_dir / Path(r["file_name"]).name).unlink(missing_ok=True)
        await conn.execute("UPDATE db_backups SET deleted_at=now() WHERE id=$1", r["id"])
    return len(old)


def _sha256_file(p: Path) -> bytes:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.digest()
