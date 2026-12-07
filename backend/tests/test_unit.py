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


def test_customer_code():
    from cfgguard.routers.inventory import customer_code

    assert customer_code("ARMAZEM CLOUD") == "ARMAZEM-CLOUD"
    assert customer_code("Armazém Cloud S.A.") == "ARMAZEM-CLOUD-SA"
    assert customer_code("  ") == "CLIENTE"


def test_dbbackup_cron():
    from croniter import croniter

    from cfgguard.routers.admin import dbbackup_cron

    assert dbbackup_cron("daily", "01:15", 0) == "15 1 * * *"
    assert dbbackup_cron("weekly", "23:05", 6) == "5 23 * * 6"
    for f in ("hourly", "6h", "12h"):
        assert croniter.is_valid(dbbackup_cron(f, "14:30", 0))


def test_filecrypt_roundtrip(tmp_path):
    import os

    import pytest

    from cfgguard.security import filecrypt

    src = tmp_path / "a"
    src.write_bytes(os.urandom(filecrypt.CHUNK * 2 + 7))
    filecrypt.encrypt_file(src, tmp_path / "b", "senha-forte")
    assert filecrypt.is_encrypted(tmp_path / "b")
    filecrypt.decrypt_file(tmp_path / "b", tmp_path / "c", "senha-forte")
    assert (tmp_path / "c").read_bytes() == src.read_bytes()
    with pytest.raises(filecrypt.BadPassword):
        filecrypt.decrypt_file(tmp_path / "b", tmp_path / "c", "errada")
    raw = (tmp_path / "b").read_bytes()
    (tmp_path / "t").write_bytes(raw[: len(raw) - 100])
    with pytest.raises(ValueError):
        filecrypt.decrypt_file(tmp_path / "t", tmp_path / "c", "senha-forte")


def test_ldap_lookup_mock(monkeypatch):
    from ldap3 import MOCK_SYNC, Connection, Server

    from cfgguard import ldap_auth

    srv = Server("fake")
    conn = Connection(srv, user="cn=svc,dc=x", password="p", client_strategy=MOCK_SYNC)
    conn.strategy.add_entry("cn=svc,dc=x", {"userPassword": "p", "objectClass": "person"})
    conn.strategy.add_entry("CN=Eduardo,OU=U,DC=x", {
        "objectClass": "user", "sAMAccountName": "eduardo", "displayName": "Eduardo B",
        "memberOf": ["CN=NOC,OU=G,DC=x"]})
    conn.bind()
    monkeypatch.setattr(ldap_auth, "_connect", lambda cfg, u, p: conn)
    monkeypatch.setattr(conn, "unbind", lambda: None)
    cfg = ldap_auth.LdapConfig(server_uris=["ldaps://fake"], user_base_dn="DC=x", nested_groups=False)
    r = ldap_auth.lookup(cfg, "eduardo")
    assert r.ok and r.display_name == "Eduardo B" and r.groups == ["CN=NOC,OU=G,DC=x"]
    assert not ldap_auth.lookup(cfg, "ninguem").ok


# ------------------------------------------------------------------ certificado HTTPS
def _tls_pki():
    from datetime import datetime, timedelta, timezone

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.now(timezone.utc)

    def make(cn, issuer=None, issuer_key=None, ca=False, sans=None, days=90, start=-1):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
        b = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer.subject if issuer else name)
             .public_key(key.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(now + timedelta(days=start)).not_valid_after(now + timedelta(days=days))
             .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
        if sans:
            b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(s) for s in sans]), critical=False)
        return b.sign(issuer_key or key, hashes.SHA256()), key

    root, root_key = make("Root CA", ca=True, days=3650)
    inter, inter_key = make("Inter CA", root, root_key, ca=True, days=1000)
    leaf, leaf_key = make("app.armazem.cloud", inter, inter_key, sans=["*.armazem.cloud", "armazem.cloud"])
    return locals()


def _pem(*objs):
    from cryptography.hazmat.primitives import serialization

    out = b""
    for o in objs:
        if hasattr(o, "private_bytes"):
            out += o.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                   serialization.NoEncryption())
        else:
            out += o.public_bytes(serialization.Encoding.PEM)
    return base64.b64encode(out).decode()


def test_tls_bundle_orders_chain_and_drops_root():
    from cryptography.x509 import load_pem_x509_certificates

    from cfgguard.services import tls

    p = _tls_pki()
    b = tls.build_bundle("OpenFlow.armazem.cloud", _pem(p["root"], p["inter"], p["leaf"]), _pem(p["leaf_key"]))
    assert b.domain == "openflow.armazem.cloud" and b.chain_count == 2
    chain = load_pem_x509_certificates(b.fullchain_pem.encode())
    assert [c.subject for c in chain] == [p["leaf"].subject, p["inter"].subject]
    assert b.sans == ["*.armazem.cloud", "armazem.cloud"] and b.issuer_cn == "Inter CA"
    assert b.fingerprint.count(":") == 31 and not b.warnings
    assert "BEGIN PRIVATE KEY" in b.key_pem
    # cadeia num arquivo separado e domínio raiz
    b2 = tls.build_bundle("armazem.cloud", _pem(p["leaf"]), _pem(p["leaf_key"]), _pem(p["inter"]))
    assert b2.chain_count == 2
    # sem intermediária: aceita, mas avisa
    b3 = tls.build_bundle("x.armazem.cloud", _pem(p["leaf"]), _pem(p["leaf_key"]))
    assert b3.chain_count == 1 and any("intermediário" in w for w in b3.warnings)


def test_tls_bundle_der_certificate():
    from cryptography.hazmat.primitives import serialization

    from cfgguard.services import tls

    p = _tls_pki()
    der = base64.b64encode(p["leaf"].public_bytes(serialization.Encoding.DER)).decode()
    assert tls.build_bundle("a.armazem.cloud", der, _pem(p["leaf_key"]), _pem(p["inter"])).chain_count == 2


def test_tls_bundle_rejections():
    import pytest
    from cryptography.hazmat.primitives import serialization

    from cfgguard.services import tls

    p = _tls_pki()
    cert, key = _pem(p["inter"], p["leaf"]), _pem(p["leaf_key"])
    cases = [
        (("a.b.armazem.cloud", cert, key), "não cobre"),          # wildcard só cobre um nível
        (("outro.com.br", cert, key), "não cobre"),
        (("armazem.cloud", _pem(p["leaf"]), _pem(p["inter_key"])), "não corresponde"),
        (("not a domain", cert, key), "domínio completo"),
        (("a.armazem.cloud", base64.b64encode(b"lixo").decode(), key), "não é um certificado"),
    ]
    for args, msg in cases:
        with pytest.raises(tls.TlsError, match=msg):
            tls.build_bundle(*args)
    enc = p["leaf_key"].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.BestAvailableEncryption(b"segredo123"))
    with pytest.raises(tls.TlsError, match="senha"):
        tls.build_bundle("a.armazem.cloud", cert, base64.b64encode(enc).decode())
    from datetime import datetime, timedelta, timezone

    with pytest.raises(tls.TlsError, match="venceu"):
        tls.build_bundle("a.armazem.cloud", cert, key, now=datetime.now(timezone.utc) + timedelta(days=200))


def test_tls_name_matches():
    from cfgguard.services.tls import name_matches

    assert name_matches("*.armazem.cloud", "openflow.armazem.cloud")
    assert not name_matches("*.armazem.cloud", "armazem.cloud")
    assert not name_matches("*.armazem.cloud", "a.b.armazem.cloud")
    assert name_matches("Armazem.Cloud", "armazem.cloud.")
