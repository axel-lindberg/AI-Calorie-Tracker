"""Pure scoring functions: compare pipeline output for one meal to its labels.

Nothing here calls an API, so it is unit-tested in tests/test_eval_scoring.py.
"""

import statistics
from typing import Dict, List, Optional

from rapidfuzz import fuzz, utils

ALIGN_THRESHOLD = 60  # min fuzzy score to pair a predicted item with a label
QTY_TOLERANCE = 0.02  # relative tolerance when comparing quantities
MIN_MEAL_KCAL = 20  # meals below this (black coffee) are skipped for % errors

_UNIT_ALIASES = {
    "g": ["g", "gram", "grams", "gr"],
    "kg": ["kg", "kilogram", "kilograms"],
    "oz": ["oz", "ounce", "ounces"],
    "lb": ["lb", "lbs", "pound", "pounds"],
    "ml": ["ml", "milliliter", "milliliters", "millilitre", "millilitres"],
    "cl": ["cl", "centiliter", "centiliters"],
    "dl": ["dl", "deciliter", "deciliters", "decilitre", "decilitres"],
    "l": ["l", "liter", "liters", "litre", "litres"],
    "tsp": ["tsp", "teaspoon", "teaspoons"],
    "tbsp": ["tbsp", "tablespoon", "tablespoons"],
    "cup": ["cup", "cups"],
    "fl oz": ["fl oz", "fl. oz", "fluid ounce", "fluid ounces"],
}
_CANONICAL_UNIT = {alias: canon for canon, aliases in _UNIT_ALIASES.items() for alias in aliases}
_MASS = {"g", "kg", "oz", "lb"}
_VOLUME = {"ml", "cl", "dl", "l", "tsp", "tbsp", "cup", "fl oz"}


def normalize_unit(unit: Optional[str]) -> str:
    key = (unit or "").strip().lower()
    return _CANONICAL_UNIT.get(key, key)


def unit_class(unit: Optional[str]) -> str:
    canon = normalize_unit(unit)
    if canon in _MASS:
        return "mass"
    if canon in _VOLUME:
        return "volume"
    return "count"


def quantity_correct(expected: dict, predicted: dict) -> Optional[bool]:
    """None when the label has no scoreable quantity (vague amount)."""
    if expected.get("quantity") is None:
        return None
    pred_qty = predicted.get("quantity")
    if pred_qty is None:
        return False
    exp_qty = expected["quantity"]
    if abs(pred_qty - exp_qty) > QTY_TOLERANCE * max(abs(exp_qty), 1e-9):
        return False
    exp_class, pred_class = unit_class(expected["unit"]), unit_class(predicted.get("unit"))
    if exp_class != pred_class:
        return False
    if exp_class == "count":
        return True  # "large" vs "piece" vs "egg" are all fine for a count
    return normalize_unit(expected["unit"]) == normalize_unit(predicted.get("unit"))


def match_correct(expected: dict, description: Optional[str]) -> bool:
    if not description:
        return False
    desc = description.lower()
    for term in expected["match_include"]:
        if not any(alt in desc for alt in term.split("|")):
            return False
    return not any(term in desc for term in expected["match_exclude"])


def _name_score(expected: dict, predicted: dict) -> float:
    names = [expected["raw"], *expected.get("aliases", [])]
    candidates = [predicted.get("raw_name") or "", predicted.get("canonical_name") or ""]
    return max(
        fuzz.token_set_ratio(n, c, processor=utils.default_process)
        for n in names for c in candidates
    )


def align(expected: List[dict], predicted: List[dict]) -> Dict[int, int]:
    """Greedy one-to-one pairing of label index -> prediction index by name similarity."""
    pairs = sorted(
        ((_name_score(e, p), ei, pi) for ei, e in enumerate(expected) for pi, p in enumerate(predicted)),
        reverse=True,
    )
    used_e, used_p, mapping = set(), set(), {}
    for score, ei, pi in pairs:
        if score < ALIGN_THRESHOLD:
            break
        if ei in used_e or pi in used_p:
            continue
        mapping[ei] = pi
        used_e.add(ei)
        used_p.add(pi)
    return mapping


def _ape(pred: Optional[float], ref: float) -> Optional[float]:
    if pred is None or ref <= 0:
        return None
    return abs(pred - ref) / ref


def score_meal(meal: dict, predicted: List[dict]) -> dict:
    """Score one meal. ``predicted`` is a list of CalculatedItem dicts."""
    expected = meal["items"]
    mapping = align(expected, predicted)

    items = []
    for ei, exp in enumerate(expected):
        pi = mapping.get(ei)
        pred = predicted[pi] if pi is not None else None
        nutrition = (pred or {}).get("nutrition") or {}
        matched = bool(nutrition)
        items.append({
            "raw": exp["raw"],
            "vague": exp["vague"],
            "unit_class": unit_class(exp["unit"]) if exp["quantity"] is not None else "vague",
            "found": pred is not None,
            "quantity_correct": quantity_correct(exp, pred) if pred else (None if exp["quantity"] is None else False),
            "matched": matched,
            "match_correct": match_correct(exp, nutrition.get("matched_description")) if matched else False,
            "matched_description": nutrition.get("matched_description"),
            "ref_grams": exp["grams"],
            "pred_grams": (pred or {}).get("grams"),
            "grams_ape": _ape((pred or {}).get("grams"), exp["grams"]),
            "ref_calories": exp["calories"],
            "pred_calories": (pred or {}).get("calories"),
        })

    def total(rows, key):
        return sum(r.get(key) or 0.0 for r in rows)

    ref_kcal = total(expected, "calories")
    pred_kcal = total(predicted, "calories")
    return {
        "id": meal["id"],
        "negative": not expected,
        "n_expected": len(expected),
        "n_predicted": len(predicted),
        "n_aligned": len(mapping),
        "items": items,
        "ref": {k: total(expected, k) for k in ("calories", "protein_g", "carbs_g", "fat_g")},
        "pred": {k: total(predicted, k) for k in ("calories", "protein_g", "carbs_g", "fat_g")},
        "calorie_ape": _ape(pred_kcal, ref_kcal) if ref_kcal >= MIN_MEAL_KCAL else None,
    }


def _pct(values, q):
    if not values:
        return None
    values = sorted(values)
    k = (len(values) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def _rate(flags):
    flags = [f for f in flags if f is not None]
    return sum(flags) / len(flags) if flags else None


def summarize(scored: List[dict], latencies: List[float]) -> dict:
    """Aggregate metrics for one run over many meals."""
    positives = [m for m in scored if not m["negative"]]
    negatives = [m for m in scored if m["negative"]]
    items = [i for m in positives for i in m["items"]]
    found = [i for i in items if i["found"]]

    tp = sum(m["n_aligned"] for m in positives)
    fp = sum(m["n_predicted"] - m["n_aligned"] for m in positives)
    fn = sum(m["n_expected"] - m["n_aligned"] for m in positives)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0

    grams_apes = [i["grams_ape"] for i in found if i["grams_ape"] is not None]
    grams_apes_specific = [i["grams_ape"] for i in found if i["grams_ape"] is not None and not i["vague"]]
    by_class = {}
    for cls in ("mass", "volume", "count", "vague"):
        vals = [i["grams_ape"] for i in found if i["unit_class"] == cls and i["grams_ape"] is not None]
        by_class[cls] = {"n": len(vals), "median_ape": _pct(vals, 0.5)}

    meal_apes = [m["calorie_ape"] for m in positives if m["calorie_ape"] is not None]
    macro_mae = {
        k: statistics.mean(abs(m["pred"][k] - m["ref"][k]) for m in positives)
        for k in ("protein_g", "carbs_g", "fat_g")
    } if positives else {}

    return {
        "meals": len(scored),
        "items": len(items),
        "parse": {
            "precision": precision,
            "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
            "quantity_accuracy": _rate(i["quantity_correct"] for i in found),
            "negative_accuracy": _rate(m["n_predicted"] == 0 for m in negatives),
        },
        "match": {
            # of labelled items the parser found:
            "match_rate": _rate(i["matched"] for i in found),
            "correct_match_rate": _rate(i["match_correct"] for i in found),
            "wrong_match_rate": _rate(i["matched"] and not i["match_correct"] for i in found),
        },
        "grams": {
            "n": len(grams_apes),
            "median_ape": _pct(grams_apes, 0.5),
            "mean_ape": statistics.mean(grams_apes) if grams_apes else None,
            "median_ape_specific": _pct(grams_apes_specific, 0.5),
            "within_25pct": _rate(a <= 0.25 for a in grams_apes),
            "by_unit_class": by_class,
        },
        "calories": {
            "n_meals": len(meal_apes),
            "median_ape": _pct(meal_apes, 0.5),
            "mean_ape": statistics.mean(meal_apes) if meal_apes else None,
            "within_10pct": _rate(a <= 0.10 for a in meal_apes),
            "within_20pct": _rate(a <= 0.20 for a in meal_apes),
            "macro_mae_g": macro_mae,
        },
        "latency_s": {
            "mean": statistics.mean(latencies) if latencies else None,
            "p50": _pct(latencies, 0.5),
            "p95": _pct(latencies, 0.95),
        },
    }
