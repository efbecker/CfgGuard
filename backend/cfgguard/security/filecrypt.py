"""Cifragem de arquivos de backup com senha (AES-256-GCM em blocos, chave derivada por scrypt).

Formato: MAGIC | salt(16) | prefixo do nonce(8) | verificador(20) | blocos [tamanho(4, BE) | cifrado+tag].
O nonce de cada bloco é prefixo + contador; o AAD marca o índice e o último bloco, o que impede
reordenar ou truncar o arquivo sem que a decifragem falhe.
"""
from __future__ import annotations

import hashlib
import os
import struct
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"CFGGBK1\n"
CHUNK = 1 << 20
CHECK_NONCE = b"\xff\xff\xff\xff"


class BadPassword(Exception):
    pass


def _key(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=1 << 15, r=8, p=1, maxmem=64 << 20, dklen=32)


def is_encrypted(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(len(MAGIC)) == MAGIC


def encrypt_file(src: Path, dst: Path, password: str) -> None:
    salt, prefix = os.urandom(16), os.urandom(8)
    aes = AESGCM(_key(password, salt))
    size = src.stat().st_size
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(src, "rb") as fi, os.fdopen(fd, "wb") as fo:
        fo.write(MAGIC + salt + prefix + aes.encrypt(prefix + CHECK_NONCE, b"CFGG", b"check"))
        i, done = 0, 0
        while True:
            block = fi.read(CHUNK)
            done += len(block)
            last = done >= size
            ct = aes.encrypt(prefix + struct.pack(">I", i), block, struct.pack(">I?", i, last))
            fo.write(struct.pack(">I", len(ct)) + ct)
            i += 1
            if last:
                break


def decrypt_file(src: Path, dst: Path, password: str) -> None:
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with open(src, "rb") as fi, os.fdopen(fd, "wb") as fo:
            if fi.read(len(MAGIC)) != MAGIC:
                raise ValueError("Arquivo não está cifrado pelo CfgGuard")
            salt, prefix = fi.read(16), fi.read(8)
            aes = AESGCM(_key(password, salt))
            try:
                aes.decrypt(prefix + CHECK_NONCE, fi.read(20), b"check")
            except InvalidTag:
                raise BadPassword("Senha do backup incorreta") from None
            i = 0
            while True:
                hdr = fi.read(4)
                if len(hdr) < 4:
                    raise ValueError("Arquivo cifrado incompleto (truncado)")
                (n,) = struct.unpack(">I", hdr)
                ct = fi.read(n)
                nonce = prefix + struct.pack(">I", i)
                try:
                    last = fi.peek(1)[:1] == b""   # o último bloco é o único com last=True no AAD
                    fo.write(aes.decrypt(nonce, ct, struct.pack(">I?", i, last)))
                except InvalidTag:
                    raise ValueError("Arquivo cifrado corrompido ou truncado") from None
                i += 1
                if last:
                    break
    except BaseException:
        dst.unlink(missing_ok=True)
        raise
