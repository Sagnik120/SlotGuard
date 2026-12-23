from app.services.redis_client import CircuitBreaker


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_opens_after_threshold_then_half_opens_and_recovers():
    clock = Clock()
    cb = CircuitBreaker(failure_threshold=3, cooldown_s=5, clock=clock)
    for _ in range(2):
        cb.record_failure()
    assert cb.state == "closed" and cb.allow()
    cb.record_failure()
    assert cb.state == "open" and not cb.allow()
    clock.t = 5.1
    assert cb.state == "half_open" and cb.allow()
    cb.record_success()
    assert cb.state == "closed" and cb.failures == 0


def test_half_open_failure_reopens_immediately():
    clock = Clock()
    cb = CircuitBreaker(failure_threshold=1, cooldown_s=5, clock=clock)
    cb.record_failure()
    clock.t = 6
    assert cb.state == "half_open"
    cb.record_failure()
    assert cb.state == "open"
