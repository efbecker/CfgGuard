"""cfgguard-admin: utilitários de linha de comando."""
from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

import asyncpg

from . import db
from .auth import hash_password
from .seeds import apply_seeds
from .settings import load_settings


async def _conn():
    s = load_settings()
    if not s.db_configured:
        print("Banco não configurado (CFGGUARD_DATABASE_URL vazio). Use o assistente web ou --with-local-db.",
              file=sys.stderr)
        sys.exit(2)
    conn = await asyncpg.connect(db.normalize_dsn(s.database_url))
    await db._init_conn(conn)
    return conn


async def cmd_migrate(_):
    conn = await _conn()
    try:
        applied = await db.migrate(conn)
        await apply_seeds(conn)
        print("Migrações aplicadas:", ", ".join(applied) or "nenhuma pendente")
    finally:
        await conn.close()


async def cmd_create_admin(a):
    pw = a.password or getpass.getpass("Senha (mín. 10): ")
    if len(pw) < 10:
        sys.exit("Senha muito curta")
    conn = await _conn()
    try:
        await conn.execute(
            """INSERT INTO users(username, auth_source, password_hash, role) VALUES ($1,'local',$2,'admin')
               ON CONFLICT (username) DO UPDATE SET password_hash=EXCLUDED.password_hash, role='admin',
                    is_active=true, auth_source='local'""", a.username, hash_password(pw))
        print(f"Administrador {a.username} criado/atualizado")
    finally:
        await conn.close()


async def cmd_check(_):
    s = load_settings()
    print("Banco configurado:", s.db_configured)
    if s.db_configured:
        print("PostgreSQL", await db.test_dsn(s.database_url))
    print("Chave mestra:", s.master_key_file, "OK" if s.master_key_file.exists() else "AUSENTE")


def main() -> None:
    p = argparse.ArgumentParser(prog="cfgguard-admin")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="aplica migrações e catálogo inicial")
    ca = sub.add_parser("create-admin", help="cria ou redefine um administrador local")
    ca.add_argument("username")
    ca.add_argument("--password")
    sub.add_parser("check", help="verifica configuração e conexão")
    a = p.parse_args()
    asyncio.run({"migrate": cmd_migrate, "create-admin": cmd_create_admin, "check": cmd_check}[a.cmd](a))


if __name__ == "__main__":
    main()
