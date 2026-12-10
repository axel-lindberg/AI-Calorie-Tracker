from services.nutrition_lookup import _extract_nutrient, _pre_filter, _to_nutrition_data


def _food(nutrients, description="Egg, whole, raw", fdc_id=1):
    return {
        "fdcId": fdc_id,
        "description": description,
        "foodNutrients": [
            {"nutrientName": name, "unitName": unit, "value": value}
            for name, unit, value in nutrients
        ],
    }


COMPLETE = [
    ("Energy", "KCAL", 143),
    ("Protein", "G", 12.6),
    ("Total lipid (fat)", "G", 9.5),
    ("Carbohydrate, by difference", "G", 0.7),
]


def test_extract_nutrient_prefers_kcal_over_kj():
    food = _food([("Energy", "kJ", 598), ("Energy", "KCAL", 143)])
    assert _extract_nutrient(food, "calories") == 143


def test_extract_nutrient_falls_back_when_unit_differs():
    food = _food([("Protein", "MG", 12.6)])
    assert _extract_nutrient(food, "protein") == 12.6


def test_extract_nutrient_missing_returns_none():
    assert _extract_nutrient(_food([]), "fat") is None


def test_to_nutrition_data_clamps_negative_values():
    nutrients = COMPLETE[:-1] + [("Carbohydrate, by difference", "G", -0.3)]
    data = _to_nutrition_data(_food(nutrients), confidence=80.0)
    assert data.carbs_g_per_100g == 0.0
    assert data.calories_per_100g == 143


def test_to_nutrition_data_rejects_incomplete_food():
    assert _to_nutrition_data(_food(COMPLETE[:2]), confidence=80.0) is None


def test_pre_filter_ranks_by_similarity_and_drops_incomplete():
    foods = [
        _food(COMPLETE, description="Eggnog", fdc_id=1),
        _food(COMPLETE, description="Egg, whole, raw", fdc_id=2),
        _food(COMPLETE[:1], description="Egg, whole", fdc_id=3),
    ]

    result = _pre_filter("egg whole raw", foods, limit_num=5)

    assert [food["fdcId"] for _, food in result] == [2, 1]


# --- fallback searches -----------------------------------------------------

import pytest  # noqa: E402

from services import nutrition_lookup  # noqa: E402
from services.nutrition_lookup import search_queries  # noqa: E402


@pytest.fixture(autouse=True)
def no_network_prefetch(monkeypatch):
    monkeypatch.setattr(nutrition_lookup, "_prefetch_portions", lambda ids: None)


def test_prefetch_fills_portion_cache_without_racc(monkeypatch):
    monkeypatch.undo()  # use the real prefetch, with a fake HTTP response

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"fdcId": 5, "foodPortions": [
                {"amount": 1, "modifier": "large", "measureUnit": {"name": "undetermined"}, "gramWeight": 50},
                {"amount": 1, "measureUnit": {"name": "RACC"}, "gramWeight": 140},
            ]}]

    monkeypatch.setattr(nutrition_lookup._session, "post", lambda *a, **kw: FakeResponse())
    nutrition_lookup._fetch_portions.cache_clear()
    nutrition_lookup._prefetch_portions([5])

    def no_request(*a, **kw):
        raise AssertionError("portions should come from the cache")

    monkeypatch.setattr(nutrition_lookup._session, "get", no_request)
    portions = nutrition_lookup.get_portions(5)
    assert [(p.label, p.grams) for p in portions] == [("large", 50)]


def test_search_queries_simplifies_and_dedupes():
    assert search_queries("bread, whole wheat, toasted", ["Toast"]) == [
        "bread, whole wheat, toasted", "bread, whole wheat", "bread"]
    assert search_queries("banana", ["Banana", "a banana"]) == ["banana", "a banana"]


def test_lookup_nutrition_retries_with_simpler_query_but_matches_original_name(monkeypatch):
    searched, judged = [], []

    def fake_search(q):
        searched.append(q)
        return [_food(COMPLETE, description="Egg, whole, raw", fdc_id=7)] if q == "egg" else []

    def fake_select(name, candidates, verbose=False):
        judged.append(name)
        return candidates[0]

    monkeypatch.setattr(nutrition_lookup, "_search_usda", fake_search)
    monkeypatch.setattr(nutrition_lookup, "select_best_match", fake_select)

    result = nutrition_lookup.lookup_nutrition("egg, whole, boiled")

    assert result.fdc_id == 7
    assert searched == ["egg, whole, boiled", "egg, whole", "egg"]
    assert judged == ["egg, whole, boiled"]


def test_lookup_nutrition_gives_up_after_all_attempts(monkeypatch):
    monkeypatch.setattr(nutrition_lookup, "_search_usda", lambda q: [])
    assert nutrition_lookup.lookup_nutrition("unobtainium, raw", alternatives=["x"]) is None
