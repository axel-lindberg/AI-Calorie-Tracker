# Convert a matched item's quantity/unit into grams, then scale its
# per-100g nutrition data to the actual amount consumed.
#
# Grams are resolved in order of trustworthiness:
#   1. weight units ("150 g", "8 oz") convert directly;
#   2. USDA's own household measures for the matched food: a volume via the
#      food's measured cup/tbsp weight, a count unit ("large", "slice") via
#      the portion of that name - no LLM call;
#   3. an LLM estimate that is shown USDA's portion list to anchor on;
#   4. with no USDA portions at all, the original unanchored LLM estimate.

import re
from typing import List, Optional

from models.schemas import MatchedItem, CalculatedItem, GramEstimate, DensityEstimate, NutritionData, Portion
from services.llm import parse_structured
from services.nutrition_lookup import get_portions

SYSTEM_PROMPT = """\
You are estimating the weight, in grams, of a quantity of food.

You will be given a food name, a quantity, and a unit (e.g. "2 large" for \
eggs, "1 slice" for bread, "1 cup" for rice). Estimate the total weight in \
grams that this quantity/unit represents for this specific food, using \
typical real-world serving sizes.

Be specific to the food: a "slice" of bread and a "slice" of pizza are not \
the same weight, and a "cup" of leafy greens and a "cup" of rice are not \
the same weight either.
"""

PORTION_SYSTEM_PROMPT = SYSTEM_PROMPT + """
You are also given the USDA database's standard portion weights for this \
exact food. Base your answer on them: pick the portion that matches what \
the user described and multiply by the quantity. For a plain count with no \
size ("2 eggs", "an apple", unit "piece"/"serving"/"whole"), use the \
medium or standard single item; for eggs use "large". For a volume unit, \
scale the listed cup/tbsp weights. Only fall back to general knowledge when \
no listed portion fits.
"""

# Units we can convert without an LLM call.
_DIRECT_GRAMS = {
    "g": 1.0,
    "gram": 1.0,
    "grams": 1.0,
    "kg": 1000.0,
    "kilogram": 1000.0,
    "kilograms": 1000.0,
    "oz": 28.35,
    "ounce": 28.35,
    "ounces": 28.35,
    "lb": 453.6,
    "lbs": 453.6,
    "pound": 453.6,
    "pounds": 453.6,
}

# US customary sizes, matching the measures USDA portion weights use.
_VOLUME_TO_ML = {
    "ml": 1.0,
    "milliliter": 1.0,
    "milliliters": 1.0,
    "cl": 10.0,
    "centiliter": 10.0,
    "centiliters": 10.0,
    "dl": 100.0,
    "deciliter": 100.0,
    "deciliters": 100.0,
    "l": 1000.0,
    "liter": 1000.0,
    "liters": 1000.0,
    "tsp": 4.93,
    "teaspoon": 4.93,
    "teaspoons": 4.93,
    "tbsp": 14.79,
    "tablespoon": 14.79,
    "tablespoons": 14.79,
    "cup": 236.6,
    "cups": 236.6,
    "fl oz": 29.57,
    "fl. oz": 29.57,
    "fluid ounce": 29.57,
    "fluid ounces": 29.57,
}

# Units that name no particular size, so no USDA portion "is" that unit.
_GENERIC_UNITS = {"", "piece", "pieces", "serving", "servings", "whole", "item", "items",
                  "unit", "units", "portion", "portions", "each", "pc", "pcs"}

DENSITY_SYSTEM_PROMPT = """\
You are estimating the density of a food, in grams per 100ml of volume.

Consider whether this food is dry and granular (e.g. rolled oats, flour, \
rice - much lighter than water, often 30-60g per 100ml), a liquid (close \
to 100g per 100ml, like milk or juice), or something denser/chunkier. Do \
not default to water-like density unless the food is actually a liquid.

Real foods fall between about 5 g/100ml (puffed cereal) and 150 g/100ml \
(honey, syrups). For reference: water 100, oil 92, peanut butter ~108, \
cooked rice ~67, granulated sugar ~85, leafy greens ~15-25.
"""

# Anything outside this range is a misread unit, not a real food.
_MIN_DENSITY, _MAX_DENSITY = 3.0, 160.0


def estimate_density_g_per_100ml(canonical_name: str) -> Optional[float]:
    result = parse_structured(DENSITY_SYSTEM_PROMPT, f'Food: "{canonical_name}"', DensityEstimate)
    if result is None or not _MIN_DENSITY <= result.grams_per_100ml <= _MAX_DENSITY:
        return None
    return result.grams_per_100ml


def _first_word(label: str) -> str:
    match = re.match(r"[a-z]+", label.lower())
    return match.group(0) if match else ""


def density_from_portions(portions: List[Portion]) -> Optional[float]:
    """Grams per ml from a plain USDA volume measure ("cup", "tbsp", "cup (8 fl oz)").

    Qualified measures ("cup, chopped", "cup, sliced") are skipped: their
    weight depends on how the food was cut, so the LLM step weighs those up.
    """
    for unit in ("cup", "tbsp", "tablespoon", "tsp", "fl oz"):
        for p in portions:
            label = p.label.lower().strip()
            if label == unit or label.startswith(unit + " ("):
                return p.grams_per_unit / _VOLUME_TO_ML[unit]
    return None


def portion_for_unit(unit: str, portions: List[Portion]) -> Optional[Portion]:
    """The USDA portion named by a size/count unit ("large", "slice", "can")."""
    key = unit.strip().lower()
    if key in _GENERIC_UNITS:
        return None
    candidates = {key, key[:-1] if key.endswith("s") else key}
    hits = [p for p in portions if _first_word(p.label) in candidates]
    if not hits:
        return None
    exact = [p for p in hits if p.label.lower() in candidates]
    # Prefer the bare "slice" over "slice, thin"; ties keep USDA's order.
    return (exact or sorted(hits, key=lambda p: len(p.label)))[0]


def _format_portions(portions: List[Portion]) -> str:
    return "\n".join(f"- {p.amount:g} {p.label} = {p.grams:g} g" for p in portions)


def _llm_grams(canonical_name, quantity, unit, portions, matched_description, verbose) -> Optional[float]:
    if portions:
        prompt = (
            f'Food: "{canonical_name}" (USDA: "{matched_description}")\n'
            f'Quantity: {quantity}\nUnit: "{unit}"\n\n'
            f"USDA standard portions for this food:\n{_format_portions(portions)}"
        )
        result = parse_structured(PORTION_SYSTEM_PROMPT, prompt, GramEstimate)
    else:
        result = parse_structured(
            SYSTEM_PROMPT,
            f'Food: "{canonical_name}"\nQuantity: {quantity}\nUnit: "{unit}"',
            GramEstimate,
        )

    if result is None or result.grams <= 0:
        if verbose:
            print(f"    -> LLM gave no usable gram estimate for '{canonical_name}' ({quantity} {unit})")
        return None

    if verbose:
        print(f"    -> estimated {result.grams:.1f}g for '{canonical_name}' ({quantity} {unit}): {result.reasoning}")
    return result.grams


def estimate_grams(
    canonical_name: str,
    quantity: float,
    unit: str,
    verbose: bool = False,
    nutrition: Optional[NutritionData] = None,
) -> Optional[float]:
    unit_key = unit.strip().lower()

    direct_factor = _DIRECT_GRAMS.get(unit_key)
    if direct_factor is not None:
        return quantity * direct_factor

    portions = get_portions(nutrition.fdc_id) if nutrition is not None else []
    matched_description = nutrition.matched_description if nutrition is not None else canonical_name

    volume_factor = _VOLUME_TO_ML.get(unit_key)
    if volume_factor is not None:
        total_ml = quantity * volume_factor
        density = density_from_portions(portions)
        if density is not None:
            grams = total_ml * density
            if verbose:
                print(f"    -> {total_ml:.0f}ml @ USDA {density * 100:.0f}g/100ml = {grams:.1f}g")
            return grams
        if portions:
            return _llm_grams(canonical_name, quantity, unit, portions, matched_description, verbose)

        density = estimate_density_g_per_100ml(canonical_name)
        if density is None:
            if verbose:
                print(f"    -> no plausible density for '{canonical_name}', estimating grams directly")
            return _llm_grams(canonical_name, quantity, unit, [], matched_description, verbose)
        grams = total_ml * (density / 100.0)
        if verbose:
            print(f"    -> {total_ml:.0f}ml @ {density:.0f}g/100ml = {grams:.1f}g for '{canonical_name}'")
        return grams

    portion = portion_for_unit(unit, portions)
    if portion is not None:
        grams = quantity * portion.grams_per_unit
        if verbose:
            print(f"    -> {quantity:g} x USDA '{portion.label}' ({portion.grams_per_unit:g} g) = {grams:.1f}g")
        return grams

    return _llm_grams(canonical_name, quantity, unit, portions, matched_description, verbose)


def calculate_item(item: MatchedItem, verbose: bool = False) -> CalculatedItem:
    base = dict(
        raw_name=item.raw_name,
        canonical_name=item.canonical_name,
        quantity=item.quantity,
        unit=item.unit,
    )

    if item.nutrition is None:
        return CalculatedItem(**base)

    grams = estimate_grams(
        item.canonical_name, item.quantity, item.unit, verbose=verbose, nutrition=item.nutrition
    )
    if grams is None:
        return CalculatedItem(**base, nutrition=item.nutrition)

    factor = grams / 100.0
    n = item.nutrition

    return CalculatedItem(
        **base,
        grams=grams,
        calories=n.calories_per_100g * factor,
        protein_g=n.protein_g_per_100g * factor,
        carbs_g=n.carbs_g_per_100g * factor,
        fat_g=n.fat_g_per_100g * factor,
        nutrition=n,
    )


if __name__ == "__main__":
    from models.schemas import NutritionData

    print("Type: <canonical_name>, <quantity>, <unit> (or 'quit' to exit):")
    while True:
        line = input("> ").strip()
        if line.lower() in ("quit", "exit"):
            break
        if not line:
            continue

        try:
            name, qty, unit = [p.strip() for p in line.split(",")]
            grams = estimate_grams(name, float(qty), unit, verbose=True)
            print(f"-> {grams}g" if grams else "-> could not estimate")
        except ValueError:
            print("format: canonical_name, quantity, unit")