import pytest

from eval.scoring import align, match_correct, quantity_correct, score_meal, summarize, unit_class


def _label(raw, qty=1, unit="piece", grams=100, kcal=100, include=("egg",), exclude=(), vague=False, aliases=()):
    return dict(raw=raw, quantity=qty, unit=unit, grams=grams, calories=kcal, protein_g=0, carbs_g=0, fat_g=0,
                match_include=list(include), match_exclude=list(exclude), vague=vague, aliases=list(aliases))


def _pred(raw, qty=1, unit="piece", grams=100, kcal=100, desc="Egg, whole, raw"):
    nutrition = {"matched_description": desc} if desc else None
    return dict(raw_name=raw, canonical_name=raw, quantity=qty, unit=unit, grams=grams if desc else None,
                calories=kcal if desc else None, protein_g=0, carbs_g=0, fat_g=0, nutrition=nutrition)


@pytest.mark.parametrize("unit, cls", [("g", "mass"), ("Ounces", "mass"), ("dl", "volume"),
                                       ("tablespoon", "volume"), ("large", "count"), (None, "count")])
def test_unit_class(unit, cls):
    assert unit_class(unit) == cls


def test_quantity_correct_rules():
    assert quantity_correct(_label("x", 2, "large"), _pred("x", 2, "piece")) is True
    assert quantity_correct(_label("x", 2, "dl"), _pred("x", 2, "deciliters")) is True
    assert quantity_correct(_label("x", 2, "dl"), _pred("x", 200, "ml")) is False  # converted
    assert quantity_correct(_label("x", 2, "g"), _pred("x", 3, "g")) is False
    assert quantity_correct(_label("x", None, None, vague=True), _pred("x", 1, "serving")) is None


def test_match_correct_include_alternatives_and_exclude():
    label = _label("egg", include=["egg"], exclude=["duck"])
    assert match_correct(label, "Egg, whole, raw")
    assert not match_correct(label, "Egg, duck, whole")
    assert not match_correct(label, None)
    assert match_correct(_label("oj", include=["orange juice|juice, orange"]), "Orange juice, raw")


def test_align_pairs_by_name_and_respects_aliases():
    labels = [_label("eggs"), _label("banan", aliases=["banana"])]
    preds = [_pred("banana"), _pred("large eggs"), _pred("coffee")]
    assert align(labels, preds) == {0: 1, 1: 0}


def test_score_meal_counts_missed_items_as_zero_calories():
    meal = {"id": "m", "items": [_label("eggs", kcal=150), _label("toast", kcal=50, include=["bread"])]}
    preds = [_pred("eggs", kcal=150)]
    result = score_meal(meal, preds)
    assert result["n_aligned"] == 1
    assert result["calorie_ape"] == pytest.approx(0.25)
    assert result["items"][1]["found"] is False


def test_summarize_parse_and_match_rates():
    meal = {"id": "m", "items": [_label("eggs"), _label("toast", include=["bread"])]}
    preds = [_pred("eggs"), _pred("toast", desc="Crackers, rye"), _pred("extra")]
    negative = {"id": "n", "items": []}
    summary = summarize([score_meal(meal, preds), score_meal(negative, [])], [1.0, 2.0])
    assert summary["parse"]["precision"] == pytest.approx(2 / 3)
    assert summary["parse"]["recall"] == 1.0
    assert summary["parse"]["negative_accuracy"] == 1.0
    assert summary["match"]["correct_match_rate"] == 0.5
    assert summary["match"]["wrong_match_rate"] == 0.5
