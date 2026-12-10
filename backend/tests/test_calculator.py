import pytest

from models.schemas import MatchedItem, NutritionData
from services import calculator


def _nutrition(**overrides):
    values = dict(
        fdc_id=1,
        matched_description="Test food",
        match_confidence=90.0,
        calories_per_100g=200.0,
        protein_g_per_100g=10.0,
        carbs_g_per_100g=20.0,
        fat_g_per_100g=5.0,
    )
    values.update(overrides)
    return NutritionData(**values)


@pytest.mark.parametrize(
    "quantity, unit, expected",
    [
        (150, "g", 150.0),
        (2, "grams", 2.0),
        (1.5, "kg", 1500.0),
        (2, " OZ ", 56.7),
        (1, "lb", 453.6),
    ],
)
def test_estimate_grams_direct_units(quantity, unit, expected):
    assert calculator.estimate_grams("rice", quantity, unit) == pytest.approx(expected)


def test_estimate_grams_volume_uses_density(monkeypatch):
    monkeypatch.setattr(calculator, "estimate_density_g_per_100ml", lambda name: 50.0)
    # 2 dl = 200 ml at 50 g/100 ml
    assert calculator.estimate_grams("rolled oats", 2, "dl") == pytest.approx(100.0)


def test_estimate_grams_volume_without_density_estimates_grams_directly(monkeypatch):
    from models.schemas import GramEstimate

    monkeypatch.setattr(calculator, "estimate_density_g_per_100ml", lambda name: None)
    monkeypatch.setattr(calculator, "parse_structured", lambda s, u, schema: GramEstimate(grams=80, reasoning="x"))
    assert calculator.estimate_grams("rolled oats", 1, "cup") == 80


def test_calculate_item_scales_per_100g_values(monkeypatch):
    monkeypatch.setattr(calculator, "estimate_grams", lambda *args, **kwargs: 150.0)
    item = MatchedItem(
        raw_name="rice", canonical_name="rice, cooked", quantity=1, unit="cup",
        nutrition=_nutrition(),
    )

    result = calculator.calculate_item(item)

    assert result.grams == 150.0
    assert result.calories == pytest.approx(300.0)
    assert result.protein_g == pytest.approx(15.0)
    assert result.carbs_g == pytest.approx(30.0)
    assert result.fat_g == pytest.approx(7.5)


def test_calculate_item_without_nutrition_has_no_values():
    item = MatchedItem(raw_name="mystery", canonical_name="mystery", quantity=1, unit="serving")

    result = calculator.calculate_item(item)

    assert result.calories is None
    assert result.grams is None


# --- USDA portion handling -------------------------------------------------

from models.schemas import Portion  # noqa: E402

EGG_PORTIONS = [
    Portion(label="cup (4.86 large eggs)", amount=1, grams=243),
    Portion(label="medium", amount=1, grams=44),
    Portion(label="extra large", amount=1, grams=56),
    Portion(label="large", amount=1, grams=50),
]
BREAD_PORTIONS = [
    Portion(label="slice, thin", amount=1, grams=20),
    Portion(label="slice", amount=1, grams=29),
    Portion(label="cup, cubes", amount=1, grams=35),
]


def test_portion_for_unit_matches_named_size():
    assert calculator.portion_for_unit("large", EGG_PORTIONS).grams == 50
    assert calculator.portion_for_unit("Slices", BREAD_PORTIONS).grams == 29


def test_portion_for_unit_ignores_generic_and_unknown_units():
    assert calculator.portion_for_unit("piece", EGG_PORTIONS) is None
    assert calculator.portion_for_unit("jumbo", EGG_PORTIONS) is None


def test_density_from_portions_uses_plain_volume_measures_only():
    rice = [Portion(label="cup", amount=1, grams=158)]
    assert calculator.density_from_portions(rice) == pytest.approx(158 / 236.6)
    assert calculator.density_from_portions(BREAD_PORTIONS) is None  # "cup, cubes" is qualified
    oats = [Portion(label="cup", amount=0.33, grams=27)]
    assert calculator.density_from_portions(oats) == pytest.approx(27 / 0.33 / 236.6)


def _stub_llm(monkeypatch, grams=None):
    calls = []

    def fake(system, user, schema):
        calls.append(user)
        return None if grams is None else schema(grams=grams, reasoning="stub")

    monkeypatch.setattr(calculator, "parse_structured", fake)
    return calls


def test_estimate_grams_count_unit_uses_usda_portion_without_llm(monkeypatch):
    monkeypatch.setattr(calculator, "get_portions", lambda fdc_id: EGG_PORTIONS)
    calls = _stub_llm(monkeypatch)
    grams = calculator.estimate_grams("egg", 2, "large", nutrition=_nutrition())
    assert grams == 100
    assert calls == []


def test_estimate_grams_volume_uses_usda_cup_weight(monkeypatch):
    monkeypatch.setattr(calculator, "get_portions", lambda fdc_id: [Portion(label="cup", amount=1, grams=244)])
    calls = _stub_llm(monkeypatch)
    assert calculator.estimate_grams("milk", 1, "cup", nutrition=_nutrition()) == pytest.approx(244)
    assert calculator.estimate_grams("milk", 2, "dl", nutrition=_nutrition()) == pytest.approx(200 * 244 / 236.6)
    assert calls == []


def test_estimate_grams_generic_unit_asks_llm_with_portion_list(monkeypatch):
    monkeypatch.setattr(calculator, "get_portions", lambda fdc_id: EGG_PORTIONS)
    calls = _stub_llm(monkeypatch, grams=150)
    assert calculator.estimate_grams("egg", 3, "piece", nutrition=_nutrition()) == 150
    assert "1 large = 50 g" in calls[0]


def test_estimate_grams_without_portions_falls_back_to_plain_llm(monkeypatch):
    monkeypatch.setattr(calculator, "get_portions", lambda fdc_id: [])
    calls = _stub_llm(monkeypatch, grams=80)
    assert calculator.estimate_grams("mystery", 1, "piece", nutrition=_nutrition()) == 80
    assert "USDA standard portions" not in calls[0]


def test_implausible_density_falls_back_to_direct_gram_estimate(monkeypatch):
    from models.schemas import DensityEstimate, GramEstimate

    monkeypatch.setattr(calculator, "get_portions", lambda fdc_id: [])

    def fake(system, user, schema):
        if schema is DensityEstimate:
            return DensityEstimate(grams_per_100ml=900, reasoning="misread")
        return GramEstimate(grams=16, reasoning="1 tbsp")

    monkeypatch.setattr(calculator, "parse_structured", fake)
    assert calculator.estimate_grams("peanut butter", 1, "tbsp", nutrition=_nutrition()) == 16
