"""Expurgo de versões antigas conforme política e limpeza de histórico."""
from __future__ import annotations

from .. import db

PURGE_SQL = """
WITH ranked AS (
    SELECT v.id, v.is_pinned, v.captured_at, p.keep_days, p.keep_versions, p.min_versions,
           row_number() OVER (PARTITION BY v.target_id ORDER BY v.captured_at DESC, v.id DESC) AS rn
      FROM config_versions v
      JOIN config_targets t ON t.id = v.target_id
      JOIN devices d ON d.id = t.device_id
      JOIN retention_policies p ON p.id = coalesce(t.retention_policy_id, d.retention_policy_id, $1)
)
DELETE FROM config_versions v USING ranked r
 WHERE v.id = r.id
   AND NOT r.is_pinned
   AND r.rn > r.min_versions
   AND ((r.keep_days IS NOT NULL AND r.captured_at < now() - make_interval(days => r.keep_days))
     OR (r.keep_versions IS NOT NULL AND r.rn > r.keep_versions))
"""


async def purge(conn) -> dict:
    default_policy = await db.get_setting("retention.default_policy_id", None, conn=conn)
    jobs_days = int(await db.get_setting("jobs.keep_days", 90, conn=conn))
    audit_days = int(await db.get_setting("audit.keep_days", 730, conn=conn))
    async with conn.transaction():
        versions = int((await conn.execute(PURGE_SQL, default_policy)).split()[-1])
        blobs = int((await conn.execute(
            """DELETE FROM config_blobs b WHERE NOT EXISTS
                   (SELECT 1 FROM config_versions v WHERE v.blob_sha256 = b.sha256)""")).split()[-1])
        jobs = int((await conn.execute(
            """DELETE FROM jobs WHERE status NOT IN ('queued','running')
                  AND finished_at < now() - make_interval(days => $1)
                  AND NOT EXISTS (SELECT 1 FROM config_versions v WHERE v.job_id = jobs.id)
                  AND NOT EXISTS (SELECT 1 FROM db_backups b WHERE b.job_id = jobs.id AND b.deleted_at IS NULL)""",
            jobs_days)).split()[-1])
        audit = int((await conn.execute(
            "DELETE FROM audit_log WHERE ts < now() - make_interval(days => $1)", audit_days)).split()[-1])
        sessions = int((await conn.execute(
            "DELETE FROM user_sessions WHERE expires_at < now()")).split()[-1])
    return {"versions": versions, "blobs": blobs, "jobs": jobs, "audit": audit, "sessions": sessions}
