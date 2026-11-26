"""Carga idempotente do catálogo inicial (tipos, plataformas, templates, agendas, retenção, settings)."""
from __future__ import annotations

from importlib import resources

import yaml


async def apply_seeds(conn) -> None:
    data = yaml.safe_load(resources.files("cfgguard.seeds").joinpath("catalog.yaml").read_text())
    async with conn.transaction():
        for dt in data["device_types"]:
            await conn.execute(
                """INSERT INTO device_types(code, name, icon, sort_order) VALUES ($1,$2,$3,$4)
                   ON CONFLICT (code) DO NOTHING""",
                dt["code"], dt["name"], dt.get("icon"), dt.get("sort_order", 100),
            )
        for p in data["platforms"]:
            await conn.execute(
                """INSERT INTO platforms(vendor, name, driver, supports_vdoms) VALUES ($1,$2,$3,$4)
                   ON CONFLICT (vendor, name) DO NOTHING""",
                p["vendor"], p["name"], p["driver"], p.get("supports_vdoms", False),
            )
        for t in data["command_templates"]:
            vendor, pname = t["platform"]
            pid = await conn.fetchval("SELECT id FROM platforms WHERE vendor=$1 AND name=$2", vendor, pname)
            tid = await conn.fetchval(
                """INSERT INTO command_templates(name, platform_id, pre_commands, commands, prompt_pattern,
                       pager_pattern, enable_command, strip_patterns, description, is_builtin)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,true)
                   ON CONFLICT (name) DO NOTHING RETURNING id""",
                t["name"], pid, t.get("pre_commands", []), t.get("commands", []), t.get("prompt_pattern"),
                t.get("pager_pattern"), t.get("enable_command"), t.get("strip_patterns", []),
                t.get("description"),
            )
            if tid:
                await conn.execute(
                    "UPDATE platforms SET default_template_id=$1 WHERE id=$2 AND default_template_id IS NULL", tid, pid
                )
        for s in data["schedules"]:
            await conn.execute(
                "INSERT INTO schedules(name, cron_expr) VALUES ($1,$2) ON CONFLICT (name) DO NOTHING",
                s["name"], s["cron_expr"],
            )
        for r in data["retention_policies"]:
            await conn.execute(
                """INSERT INTO retention_policies(name, keep_days, keep_versions, min_versions)
                   VALUES ($1,$2,$3,$4) ON CONFLICT (name) DO NOTHING""",
                r["name"], r.get("keep_days"), r.get("keep_versions"), r.get("min_versions", 1),
            )
        settings = dict(data["settings"])
        sched = settings.pop("backup.default_schedule")
        pol = settings.pop("retention.default_policy")
        settings["backup.default_schedule_id"] = await conn.fetchval("SELECT id FROM schedules WHERE name=$1", sched)
        settings["retention.default_policy_id"] = await conn.fetchval(
            "SELECT id FROM retention_policies WHERE name=$1", pol
        )
        for k, v in settings.items():
            await conn.execute(
                "INSERT INTO app_settings(key, value) VALUES ($1,$2) ON CONFLICT (key) DO NOTHING", k, v
            )
