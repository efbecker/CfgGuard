"""Cifra de segredos com AES-256-GCM. A chave mestra fica fora do banco."""
from __future__ import annotations

import base64
import os
from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_VERSION = 1


@lru_cache(maxsize=4)
def _load_key(path: str) -> bytes:
    raw = Path(path).read_bytes().strip()
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception:
        key = raw
    if len(key) != 32:
        raise RuntimeError(f"Chave mestra inválida em {path}: esperado 32 bytes (base64)")
    return key


def _key() -> bytes:
    from ..settings import load_settings

    return _load_key(str(load_settings().master_key_file))


def encrypt(plaintext: str, aad: bytes = b"cfgguard") -> tuple[bytes, bytes]:
    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, plaintext.encode(), aad)
    return ct, nonce


def decrypt(ciphertext: bytes, nonce: bytes, aad: bytes = b"cfgguard") -> str:
    return AESGCM(_key()).decrypt(bytes(nonce), bytes(ciphertext), aad).decode()


def generate_key_b64() -> str:
    return base64.b64encode(os.urandom(32)).decode()
