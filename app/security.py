"""Password hashing and bearer tokens, stdlib only.

* Passwords: scrypt (memory-hard, in `hashlib`), per-user random salt, parameters stored
  next to the hash so they can be raised later without invalidating old hashes.
* Tokens: compact JWS (JWT) with HS256. Claims: sub (user id), role, name, iat, exp.
  The role travels in the token, so a demotion takes effect at the next login (tokens are
  short-lived, 12 h by default). That is the usual stateless-token trade-off.

Small enough to audit line by line, and no new dependencies.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1


class InvalidToken(Exception):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


# ----------------------------------------------------------------------------- passwords
def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=len(_unb64(digest)))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, _unb64(digest))


# -------------------------------------------------------------------------------- tokens
_HEADER = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())


def encode_token(claims: dict[str, Any], secret: str, ttl_s: int, *, now: float | None = None) -> str:
    iat = int(now if now is not None else time.time())
    body = claims | {"iat": iat, "exp": iat + ttl_s}
    payload = _b64(json.dumps(body, separators=(",", ":")).encode())
    signing_input = f"{_HEADER}.{payload}".encode()
    sig = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    return f"{_HEADER}.{payload}.{_b64(sig)}"


def decode_token(token: str, secret: str, *, now: float | None = None) -> dict[str, Any]:
    try:
        header, payload, sig = token.split(".")
    except ValueError:
        raise InvalidToken("malformed token") from None
    expected = hmac.new(secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    try:
        if not hmac.compare_digest(expected, _unb64(sig)):
            raise InvalidToken("bad signature")
        if json.loads(_unb64(header)).get("alg") != "HS256":  # refuse alg=none and friends
            raise InvalidToken("unsupported alg")
        claims = json.loads(_unb64(payload))
    except (ValueError, TypeError) as exc:
        raise InvalidToken("malformed token") from exc
    if int(claims.get("exp", 0)) < int(now if now is not None else time.time()):
        raise InvalidToken("token expired")
    return claims
