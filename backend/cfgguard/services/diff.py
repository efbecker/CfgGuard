"""Diff lado a lado calculado no servidor (difflib), com recolhimento de trechos iguais."""
from __future__ import annotations

import difflib


def stats(old: str, new: str) -> tuple[int, int]:
    added = removed = 0
    sm = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            removed += i2 - i1
        if tag in ("replace", "insert"):
            added += j2 - j1
    return added, removed


def side_by_side(old: str, new: str, context: int | None = 5) -> dict:
    a, b = old.splitlines(), new.splitlines()
    sm = difflib.SequenceMatcher(None, a, b, autojunk=len(a) > 20000)
    rows: list[dict] = []
    added = removed = 0
    ops = sm.get_opcodes()
    for idx, (tag, i1, i2, j1, j2) in enumerate(ops):
        if tag == "equal":
            n = i2 - i1
            if context is None or n <= context * 2 + 1:
                keep = range(n)
                for k in keep:
                    rows.append({"t": "eq", "l": i1 + k + 1, "lt": a[i1 + k], "r": j1 + k + 1, "rt": b[j1 + k]})
                continue
            head = context if idx > 0 else 0
            tail = context if idx < len(ops) - 1 else 0
            for k in range(head):
                rows.append({"t": "eq", "l": i1 + k + 1, "lt": a[i1 + k], "r": j1 + k + 1, "rt": b[j1 + k]})
            skipped = n - head - tail
            if skipped > 0:
                rows.append({"t": "skip", "n": skipped, "l": i1 + head + 1, "r": j1 + head + 1})
            for k in range(n - tail, n):
                rows.append({"t": "eq", "l": i1 + k + 1, "lt": a[i1 + k], "r": j1 + k + 1, "rt": b[j1 + k]})
        else:
            left = list(range(i1, i2))
            right = list(range(j1, j2))
            removed += len(left)
            added += len(right)
            for k in range(max(len(left), len(right))):
                li = left[k] if k < len(left) else None
                ri = right[k] if k < len(right) else None
                t = "chg" if li is not None and ri is not None else ("del" if li is not None else "add")
                rows.append({
                    "t": t,
                    "l": li + 1 if li is not None else None, "lt": a[li] if li is not None else None,
                    "r": ri + 1 if ri is not None else None, "rt": b[ri] if ri is not None else None,
                })
    return {"rows": rows, "added": added, "removed": removed, "identical": added == removed == 0}
