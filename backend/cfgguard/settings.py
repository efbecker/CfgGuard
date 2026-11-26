"""Configuração lida de /etc/cfgguard/*.env (formato KEY=VALUE) e do ambiente."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("CFGGUARD_CONFIG_DIR", "/etc/cfgguard"))
MAIN_ENV = CONFIG_DIR / "cfgguard.env"
DB_ENV = CONFIG_DIR / "database.env"


def _parse_env(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        text = path.read_text()
    except (FileNotFoundError, PermissionError):
        return data
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        data[k.strip()] = v
    return data


@dataclass
class Settings:
    database_url: str = ""
    master_key_file: Path = CONFIG_DIR / "master.key"
    setup_token_file: Path = CONFIG_DIR / "setup.token"
    data_dir: Path = Path("/var/lib/cfgguard")
    install_dir: Path = Path("/opt/cfgguard")
    secure_cookies: bool = True
    worker_concurrency: int = 50
    session_idle_minutes: int = 480
    log_level: str = "INFO"
    raw: dict[str, str] = field(default_factory=dict)

    @property
    def db_configured(self) -> bool:
        return bool(self.database_url)

    @property
    def db_backup_dir(self) -> Path:
        return self.data_dir / "db-backups"

    @property
    def provisioning_dir(self) -> Path:
        return self.data_dir / "provisioning"


def load_settings() -> Settings:
    env: dict[str, str] = {}
    env.update(_parse_env(MAIN_ENV))
    env.update(_parse_env(DB_ENV))
    env.update({k: v for k, v in os.environ.items() if k.startswith("CFGGUARD_")})
    g = env.get
    return Settings(
        database_url=g("CFGGUARD_DATABASE_URL", ""),
        master_key_file=Path(g("CFGGUARD_MASTER_KEY_FILE", str(CONFIG_DIR / "master.key"))),
        setup_token_file=Path(g("CFGGUARD_SETUP_TOKEN_FILE", str(CONFIG_DIR / "setup.token"))),
        data_dir=Path(g("CFGGUARD_DATA_DIR", "/var/lib/cfgguard")),
        install_dir=Path(g("CFGGUARD_INSTALL_DIR", "/opt/cfgguard")),
        secure_cookies=g("CFGGUARD_SECURE_COOKIES", "true").lower() in ("1", "true", "yes"),
        worker_concurrency=int(g("CFGGUARD_WORKER_CONCURRENCY", "50")),
        session_idle_minutes=int(g("CFGGUARD_SESSION_IDLE_MINUTES", "480")),
        log_level=g("CFGGUARD_LOG_LEVEL", "INFO"),
        raw=env,
    )


def db_env_mtime() -> float:
    try:
        return DB_ENV.stat().st_mtime
    except OSError:
        return 0.0


def write_database_url(url: str) -> None:
    """Grava o DSN em database.env (arquivo do usuário cfgguard, 0600; o diretório pertence ao root)."""
    fd = os.open(DB_ENV, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"# Gerado pelo CfgGuard\nCFGGUARD_DATABASE_URL={url}\n")
