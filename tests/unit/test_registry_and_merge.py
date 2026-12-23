from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings
from app.errors import ValidationFailed
from app.services.availability import clip_and_merge
from app.strategies.registry import build_strategies, pick

T = datetime(2030, 1, 1, tzinfo=UTC)
h = lambda n: T + timedelta(hours=n)  # noqa: E731


def test_registry_contains_all_strategies():
    s = build_strategies(Settings())
    assert {"naive", "pessimistic", "pessimistic_advisory", "optimistic", "constraint", "serializable", "temporal_pk"} == set(s)
    assert [n for n, v in s.items() if not v.correct] == ["naive"]


def test_registry_without_pg18():
    assert "temporal_pk" not in build_strategies(Settings(), temporal_available=False)


def test_pick_unknown_strategy():
    with pytest.raises(ValidationFailed):
        pick(build_strategies(Settings()), "yolo")


def test_clip_and_merge_joins_day_boundaries_and_clips():
    day1 = [(h(0), h(3)), (h(20), h(24))]
    day2 = [(h(24), h(26)), (h(30), h(48))]
    assert clip_and_merge(day1 + day2, h(1), h(40)) == [(h(1), h(3)), (h(20), h(26)), (h(30), h(40))]


def test_clip_and_merge_drops_outside():
    assert clip_and_merge([(h(0), h(1))], h(5), h(6)) == []
