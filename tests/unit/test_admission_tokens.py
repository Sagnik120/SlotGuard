from app.services.admission import WaitingRoom


class _NoRedis:  # tokens are stateless; no Redis needed
    pass


def room(secret="s3cret", ttl=60):
    return WaitingRoom(_NoRedis(), admit_per_s=10, secret=secret, token_ttl_s=ttl)  # type: ignore[arg-type]


def test_token_roundtrip():
    w = room()
    tok = w.issue_token("exam-2030", 42, 7, now=1000)
    assert w.verify_token(tok, 42, now=1001)


def test_token_bound_to_user():
    w = room()
    tok = w.issue_token("e", 42, 7, now=1000)
    assert not w.verify_token(tok, 43, now=1001)


def test_token_expires():
    w = room(ttl=60)
    tok = w.issue_token("e", 42, 7, now=1000)
    assert not w.verify_token(tok, 42, now=1061)


def test_tampered_token_rejected():
    w = room()
    tok = w.issue_token("e", 42, 7, now=1000)
    event, uid, ticket, exp, sig = tok.rsplit(".", 4)
    forged = f"{event}.{uid}.1.{int(exp) + 9999}.{sig}"
    assert not w.verify_token(forged, 42, now=1001)


def test_token_from_other_secret_rejected():
    tok = room("a").issue_token("e", 42, 7, now=1000)
    assert not room("b").verify_token(tok, 42, now=1001)


def test_garbage_rejected():
    w = room()
    assert not w.verify_token(None, 1)
    assert not w.verify_token("nope", 1)
