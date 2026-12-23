import pytest
from sqlalchemy.exc import IntegrityError

from app.db.sql import constraint_name, sqlstate
from app.domain import Outcome
from app.errors import SlotTaken, TooBusy, envelope
from app.strategies.base import BookingStrategy, IdempotencyRace


class FakePgError(Exception):
    def __init__(self, code, constraint=None):
        super().__init__(code)
        self.sqlstate = code
        self.constraint_name = constraint


def integrity(code, constraint=None) -> IntegrityError:
    return IntegrityError("INSERT ...", {}, FakePgError(code, constraint))


def test_sqlstate_walks_the_exception_chain():
    exc = integrity("23P01", "no_overlap")
    assert sqlstate(exc) == "23P01"
    assert constraint_name(exc) == "no_overlap"


def test_exclusion_violation_maps_to_conflict():
    res = BookingStrategy._map_integrity(integrity("23P01", "no_overlap"))
    assert res.outcome is Outcome.CONFLICT


def test_temporal_pk_violation_maps_to_conflict():
    res = BookingStrategy._map_integrity(integrity("23505", "bookings_temporal_pk"))
    assert res.outcome is Outcome.CONFLICT


def test_idempotency_unique_violation_raises_race():
    with pytest.raises(IdempotencyRace):
        BookingStrategy._map_integrity(integrity("23505", "bookings_user_idem_key"))


def test_unrelated_integrity_error_propagates():
    exc = integrity("23503", "fk")
    with pytest.raises(IntegrityError):
        BookingStrategy._map_integrity(exc)


def test_envelope_shape():
    body = envelope("SLOT_TAKEN", "taken", "rid-1", {"a": 1})
    assert body == {"error": {"code": "SLOT_TAKEN", "message": "taken", "request_id": "rid-1", "details": {"a": 1}}}


def test_too_busy_sets_retry_after():
    e = TooBusy(retry_after_s=3)
    assert e.status_code == 429 and e.headers["Retry-After"] == "3"
    assert SlotTaken("x").status_code == 409
