import base64
import json

import pytest

from app.security import InvalidToken, decode_token, encode_token, hash_password, verify_password


def test_password_roundtrip_and_salting():
    h1, h2 = hash_password("correct horse"), hash_password("correct horse")
    assert h1 != h2  # per-hash random salt
    assert h1.startswith("scrypt$")
    assert verify_password("correct horse", h1) and verify_password("correct horse", h2)
    assert not verify_password("Correct horse", h1)


@pytest.mark.parametrize("stored", ["", "plain", "md5$x$y$z$a$b", "scrypt$notanint$8$1$AA$AA"])
def test_verify_rejects_garbage_hashes(stored):
    assert verify_password("x", stored) is False


def test_token_roundtrip():
    tok = encode_token({"sub": "7", "role": "admin"}, "s3cret", 60, now=1000)
    claims = decode_token(tok, "s3cret", now=1030)
    assert claims["sub"] == "7" and claims["role"] == "admin" and claims["exp"] == 1060


def test_token_expiry_wrong_secret_and_tampering():
    tok = encode_token({"sub": "7", "role": "member"}, "s3cret", 60, now=1000)
    with pytest.raises(InvalidToken, match="expired"):
        decode_token(tok, "s3cret", now=2000)
    with pytest.raises(InvalidToken, match="signature"):
        decode_token(tok, "other", now=1001)
    header, payload, sig = tok.split(".")
    forged = base64.urlsafe_b64encode(json.dumps({"sub": "7", "role": "admin", "exp": 9e9}).encode()).rstrip(b"=").decode()
    with pytest.raises(InvalidToken):
        decode_token(f"{header}.{forged}.{sig}", "s3cret", now=1001)  # privilege escalation attempt


def test_alg_none_is_refused():
    none_header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    tok = encode_token({"sub": "1"}, "k", 60, now=0)
    _, payload, sig = tok.split(".")
    with pytest.raises(InvalidToken):
        decode_token(f"{none_header}.{payload}.{sig}", "k", now=1)
    with pytest.raises(InvalidToken, match="malformed"):
        decode_token("not-a-token", "k")
