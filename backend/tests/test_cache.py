import pytest

from services import cache


def _counter():
    calls = []

    @cache.ttl_cache(maxsize=2, ttl_seconds=60)
    def double(x):
        calls.append(x)
        return x * 2

    return double, calls


def test_repeated_calls_are_served_from_cache():
    double, calls = _counter()
    assert double(2) == 4
    assert double(2) == 4
    assert calls == [2]
    assert double.cache_stats()["hits"] == 1


def test_least_recently_used_entry_is_evicted():
    double, calls = _counter()
    double(1), double(2), double(1), double(3)  # 2 is now least recent and gets evicted
    double(1)
    double(2)
    assert calls == [1, 2, 3, 2]


def test_entries_expire(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(cache.time, "monotonic", lambda: now[0])
    double, calls = _counter()
    double(5)
    now[0] += 61
    double(5)
    assert calls == [5, 5]


def test_exceptions_are_not_cached():
    attempts = []

    @cache.ttl_cache()
    def flaky(x):
        attempts.append(x)
        if len(attempts) == 1:
            raise ConnectionError("down")
        return x

    with pytest.raises(ConnectionError):
        flaky(1)
    assert flaky(1) == 1
    assert len(attempts) == 2


def test_clear_all_empties_every_cache():
    double, calls = _counter()
    double(7)
    cache.clear_all()
    double(7)
    assert calls == [7, 7]
