import base64
import os

from cfgguard.collectors.fortios_api import _version_tuple
from cfgguard.collectors.normalize import clean_terminal, digest, normalize
from cfgguard.ldap_auth import resolve_role
from cfgguard.security import redact
from cfgguard.services.diff import side_by_side, stats


def test_normalize_strips_volatile_and_masks_enc():
    a = "#conf_file_ver=1\nconfig system admin\n set password ENC AAA\nend\n"
    b = "#conf_file_ver=2\nconfig system admin\n set password ENC BBB\nend\n"
    na = normalize(a, ["^#conf_file_ver="], mask_forti_enc=True)
    nb = normalize(b, ["^#conf_file_ver="], mask_forti_enc=True)
    assert na == nb and digest(na) == digest(nb)
    assert normalize(a, [], False) != normalize(b, [], False)


def test_clean_terminal_backspaces_and_ansi():
    assert clean_terminal("ab\x08c\x1b[0m\r\n") == "ac\n"
    assert clean_terminal("\x08\x08Z", "xyz") == "xZ"
    assert clean_terminal("\x08", "line\n") == "line\n"  # não apaga através de quebra de linha


def test_diff_side_by_side_and_stats():
    old = "\n".join(f"l{i}" for i in range(100))
    new = old.replace("l50", "L50") + "\nextra"
    d = side_by_side(old, new, context=2)
    assert d["added"] == 2 and d["removed"] == 1
    kinds = [r["t"] for r in d["rows"]]
    assert "skip" in kinds and "chg" in kinds and "add" in kinds
    assert stats(old, new) == (2, 1)
    assert side_by_side(old, old)["identical"]


def test_resolve_role_highest_wins():
    maps = [{"group_dn": "CN=ro", "role": "viewer", "priority": 100},
            {"group_dn": "CN=noc", "role": "operator", "priority": 100}]
    assert resolve_role(["cn=RO", "CN=noc"], maps, None) == "operator"
    assert resolve_role(["CN=x"], maps, None) is None
    assert resolve_role(["CN=x"], maps, "viewer") == "viewer"


def test_version_tuple():
    assert _version_tuple("v7.4.3") == (7, 4, 3)
    assert _version_tuple(None) == (0, 0, 0)


def test_redact():
    assert "s3cr3t" not in redact("password s3cr3t token=abc Authorization: Bearer xyz")


def test_crypto_roundtrip(tmp_path, monkeypatch):
    key = tmp_path / "k"
    key.write_text(base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("CFGGUARD_MASTER_KEY_FILE", str(key))
    from cfgguard.security import crypto

    crypto._load_key.cache_clear()
    ct, nonce = crypto.encrypt("segredo")
    assert b"segredo" not in ct
    assert crypto.decrypt(ct, nonce) == "segredo"
