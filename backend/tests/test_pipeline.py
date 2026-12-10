import time

import pytest

import pipeline
from models.schemas import FoodItem, ParsedMeal


def _parsed(*names):
    return ParsedMeal(items=[FoodItem(raw_name=n, canonical_name=n, quantity=1, unit="piece") for n in names])


@pytest.fixture
def fake_services(monkeypatch):
    def slow_lookup(name, verbose=False, alternatives=()):
        time.sleep(0.2 if name != "b" else 0.3)  # "b" finishes last
        return None

    monkeypatch.setattr(pipeline, "lookup_nutrition", slow_lookup)
    monkeypatch.setattr(pipeline, "parse_meal_text", lambda text: _parsed(*text.split()))


def test_analyze_meal_runs_items_concurrently_and_keeps_order(fake_services):
    start = time.perf_counter()
    result = pipeline.analyze_meal("a b c d")
    elapsed = time.perf_counter() - start

    assert [i.raw_name for i in result] == ["a", "b", "c", "d"]
    assert elapsed < 0.6  # sequential would take ~0.9 s


def test_analyze_meal_no_items(fake_services):
    assert pipeline.analyze_meal("") == []


def test_analyze_meal_propagates_item_errors(monkeypatch):
    monkeypatch.setattr(pipeline, "parse_meal_text", lambda text: _parsed("x"))

    def boom(name, verbose=False, alternatives=()):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(pipeline, "lookup_nutrition", boom)
    with pytest.raises(RuntimeError):
        pipeline.analyze_meal("x")
