from __future__ import annotations

from fastapi import HTTPException


def build_update(table: str, data: dict, allowed: set[str], key: str = "id", touch: bool = False):
    """Monta UPDATE parametrizado só com colunas permitidas."""
    cols = [k for k in data if k in allowed]
    if not cols:
        raise HTTPException(400, "Nenhum campo para atualizar")
    sets = ", ".join(f"{c} = ${i + 2}" for i, c in enumerate(cols))
    if touch:
        sets += ", updated_at = now()"
    sql = f"UPDATE {table} SET {sets} WHERE {key} = $1 RETURNING *"
    return sql, [data[c] for c in cols]


def build_insert(table: str, data: dict, allowed: set[str]):
    cols = [k for k in data if k in allowed and data[k] is not None]
    ph = ", ".join(f"${i + 1}" for i in range(len(cols)))
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({ph}) RETURNING *"
    return sql, [data[c] for c in cols]


def not_found(what: str = "Registro") -> HTTPException:
    return HTTPException(404, f"{what} não encontrado")


def fk_error(e) -> HTTPException:
    return HTTPException(409, "Registro em uso por outros cadastros; remova as dependências primeiro")


def unique_error(e) -> HTTPException:
    return HTTPException(409, f"Já existe um registro com esse valor ({getattr(e, 'constraint_name', '')})")
