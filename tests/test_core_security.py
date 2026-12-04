"""Pure-logic security tests (no database, no network). Run: python -m pytest tests -q"""
import base64
import time

import pytest

jwt = pytest.importorskip("jwt")
crypto = pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

PROJECT = "nazar-e-aalam-testing-61e32"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    from config import ENV
    monkeypatch.setattr(ENV, "FIREBASE_PROJECT_ID", PROJECT, raising=False)
    yield


@pytest.fixture(scope="module")
def keys():
    good = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    evil = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return good, evil


def _token(priv, **over):
    now = int(time.time())
    claims = {"iss": f"https://securetoken.google.com/{PROJECT}", "aud": PROJECT, "sub": "uid-1", "iat": now - 5,
              "auth_time": now - 5, "exp": now + 3000, "firebase": {"sign_in_provider": "anonymous"}}
    claims.update(over)
    return jwt.encode(claims, priv, algorithm="RS256", headers={"kid": "k1"})


def _verify(priv_good, token):
    from services import firebase_verifier as fv
    fv.set_key_provider(lambda kid: priv_good.public_key())
    try:
        return fv.verify_firebase_id_token(token)
    finally:
        fv.set_key_provider(None)


def test_firebase_accepts_valid_anonymous_token(keys):
    assert _verify(keys[0], _token(keys[0]))["sub"] == "uid-1"


def test_firebase_rejects_forged_signature(keys):
    from services.errors import ApiError
    with pytest.raises(ApiError) as e:
        _verify(keys[0], _token(keys[1]))
    assert e.value.status_code == 401


@pytest.mark.parametrize("over", [{"aud": "other"}, {"iss": "https://evil/x"}, {"exp": int(time.time()) - 600},
                                  {"firebase": {"sign_in_provider": "password"}}, {"auth_time": int(time.time()) + 9999}])
def test_firebase_rejects_bad_claims(keys, over):
    from services.errors import ApiError
    with pytest.raises(ApiError):
        _verify(keys[0], _token(keys[0], **over))


def test_firebase_rejects_alg_none_and_garbage(keys):
    from services.errors import ApiError
    for bad in ["", "abc", "a.b.c", jwt.encode({"sub": "x"}, None, algorithm="none")]:
        with pytest.raises(ApiError):
            _verify(keys[0], bad)


def test_normalize_digest_variants():
    from services.play_integrity import normalize_digest
    raw = bytes(range(32))
    h = raw.hex()
    assert normalize_digest(h) == h
    assert normalize_digest(":".join(h[i:i + 2] for i in range(0, 64, 2)).upper()) == h
    assert normalize_digest(base64.urlsafe_b64encode(raw).decode().rstrip("=")) == h


def _payload(**kw):
    now = int(time.time() * 1000)
    p = {"requestDetails": {"requestHash": "chal", "requestPackageName": "com.fazilshah.nazareaalam", "timestampMillis": str(now)},
         "appIntegrity": {"packageName": "com.fazilshah.nazareaalam", "appRecognitionVerdict": "PLAY_RECOGNIZED", "certificateSha256Digest": [base64.urlsafe_b64encode(bytes(32)).decode().rstrip("=")]},
         "deviceIntegrity": {"deviceRecognitionVerdict": ["MEETS_DEVICE_INTEGRITY"]}, "accountDetails": {"appLicensingVerdict": "LICENSED"}}
    for k, v in kw.items():
        p[k].update(v)
    return p


def _policy():
    from services.play_integrity import Policy
    return Policy("play", "android", {bytes(32).hex()}, require_play_recognized=True, require_licensed=True)


PKG = "com.fazilshah.nazareaalam"


def test_play_payload_accepts_good():
    from services.play_integrity import evaluate_play_payload
    assert evaluate_play_payload(_payload(), _policy(), expected_challenge="chal", package_name=PKG).ok


@pytest.mark.parametrize("patch,reason", [
    ({"requestDetails": {"requestHash": "other"}}, "request_binding_mismatch"),
    ({"appIntegrity": {"appRecognitionVerdict": "UNRECOGNIZED_VERSION"}}, "app_not_play_recognized"),
    ({"appIntegrity": {"certificateSha256Digest": [base64.urlsafe_b64encode(b"x" * 32).decode()]}}, "signing_certificate_mismatch"),
    ({"deviceIntegrity": {"deviceRecognitionVerdict": []}}, "device_integrity_failed"),
    ({"accountDetails": {"appLicensingVerdict": "UNLICENSED"}}, "not_licensed"),
    ({"requestDetails": {"timestampMillis": "1"}}, "token_stale"),
])
def test_play_payload_rejections(patch, reason):
    from services.play_integrity import evaluate_play_payload
    v = evaluate_play_payload(_payload(**patch), _policy(), expected_challenge="chal", package_name=PKG)
    assert not v.ok and any(r.startswith(reason) for r in v.reasons)


def test_client_ip_ignores_spoofed_xff_from_untrusted_peer(monkeypatch):
    from config import ENV
    from services import netutil
    monkeypatch.setattr(ENV, "TRUSTED_PROXIES", "10.0.0.0/8", raising=False)
    monkeypatch.setattr(netutil, "_networks", lambda: [__import__("ipaddress").ip_network("10.0.0.0/8")])
    assert netutil.resolve_client_ip("203.0.113.9", "1.1.1.1") == "203.0.113.9"
    assert netutil.resolve_client_ip("10.1.1.1", "9.9.9.9, 10.2.2.2") == "9.9.9.9"
    assert netutil.resolve_client_ip("10.1.1.1", "evil, 10.2.2.2") == "10.1.1.1"


def test_audit_sanitize_redacts_secrets():
    pytest.importorskip("sqlalchemy")
    from services.audit import sanitize
    out = sanitize({"password": "hunter2", "fcm_token": "A" * 40, "note": "ok", "tok": "eyJabc.def.ghi", "nested": {"api_key": "k"}})
    assert out["password"] == "[redacted]" and out["nested"]["api_key"] == "[redacted]"
    assert out["note"] == "ok" and "A" * 40 not in str(out) and out["tok"] == "[redacted-jwt]"


def test_mysql_guard_rules():
    from services.mysql_guard import FilterError, csv_safe, is_hidden_column, parse_filters, protection
    assert protection("refresh_tokens")[0] == "blocked"
    assert protection("users")[0] == "readonly" and protection("dhikrs")[0] == "none"
    assert protection("dhikrs", has_pk=False)[0] == "readonly"
    assert is_hidden_column("password_hash") and is_hidden_column("fcm_token_encrypted") and not is_hidden_column("title")
    assert parse_filters(["title:eq:x"], {"title"}) == [("title", "eq", "x")]
    for bad in (["title; DROP TABLE x:eq:1"], ["title:xx:1"], ["secret:eq:1"], ["title:eq"]):
        with pytest.raises(FilterError):
            parse_filters(bad, {"title"})
    assert csv_safe("=1+1") == "'=1+1" and csv_safe("ok") == "ok"


def test_backup_crypto_roundtrip_and_tamper(tmp_path):
    pytest.importorskip("sqlalchemy")
    from services import backup_service as bs
    from services.errors import ApiError
    key = b"k" * 32
    src, enc, dec = tmp_path / "a", tmp_path / "a.enc", tmp_path / "a.dec"
    src.write_bytes(b"hello" * 500_000)
    bs.encrypt_file(src, enc, key)
    bs.decrypt_file(enc, dec, key)
    assert dec.read_bytes() == src.read_bytes()
    data = bytearray(enc.read_bytes()); data[-5] ^= 1; enc.write_bytes(bytes(data))
    with pytest.raises(ApiError):
        bs.decrypt_file(enc, tmp_path / "x", key)
    with pytest.raises(ApiError):
        bs.decrypt_file(enc, tmp_path / "x", b"z" * 32)


def test_backup_filename_validation():
    pytest.importorskip("sqlalchemy")
    from services import backup_service as bs
    from services.errors import ApiError
    assert bs.check_name("nea-manual-20261202T030000Z-abc123.tar.gz")
    for bad in ("../etc/passwd", "nea-manual-x.tar.gz", "nea-manual-20261202T030000Z-abc123.tar.gz/../x", "a/b"):
        with pytest.raises(ApiError):
            bs.check_name(bad)


def test_backup_archive_rejects_traversal_and_links(tmp_path):
    pytest.importorskip("sqlalchemy")
    import io, tarfile
    from services import backup_service as bs
    from services.errors import ApiError
    for name, kind in (("../evil", "file"), ("tables/users.jsonl", "symlink"), ("tables/not_a_table.jsonl", "file")):
        p = tmp_path / f"{abs(hash(name))}.tar.gz"
        with tarfile.open(p, "w:gz") as t:
            ti = tarfile.TarInfo(name)
            if kind == "symlink":
                ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/passwd"; t.addfile(ti)
            else:
                ti.size = 1; t.addfile(ti, io.BytesIO(b"x"))
        with pytest.raises(ApiError):
            bs.read_archive(p)
