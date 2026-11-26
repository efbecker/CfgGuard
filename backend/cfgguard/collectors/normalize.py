"""Normalização de configurações antes do hash, para não gerar versões falsas."""
from __future__ import annotations

import hashlib
import re

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]|\x1b[=>]")
FORTI_ENC_RE = re.compile(r"(\bENC\s+)\S+")


def clean_terminal(text: str, prefix: str = "") -> str:
    """Remove sequências ANSI e \\r; aplica backspaces (inclusive sobre o texto já recebido em `prefix`).

    Retorna o texto completo (prefix + chunk) já limpo.
    """
    text = ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "")
    if "\x08" not in text:
        return prefix + text
    out = list(prefix)
    for ch in text:
        if ch == "\x08":
            if out and out[-1] != "\n":
                out.pop()
        else:
            out.append(ch)
    return "".join(out)


def normalize(content: str, strip_patterns: list[str] | None = None, mask_forti_enc: bool = False) -> str:
    regexes = [re.compile(p) for p in (strip_patterns or []) if p]
    out = []
    for line in content.replace("\r\n", "\n").split("\n"):
        line = line.rstrip()
        if any(r.search(line) for r in regexes):
            continue
        if mask_forti_enc:
            line = FORTI_ENC_RE.sub(r"\1***", line)
        out.append(line)
    while out and not out[-1]:
        out.pop()
    while out and not out[0]:
        out.pop(0)
    return "\n".join(out) + "\n"


def digest(text: str) -> bytes:
    return hashlib.sha256(text.encode()).digest()
