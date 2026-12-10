# The full parse -> lookup -> calculate pipeline. Used by the API, the
# evaluation harness, and (run directly) as an interactive CLI that skips
# the API and database, handy for manually checking matches.

import json
from concurrent.futures import ThreadPoolExecutor
from typing import List

from services.ai_parser import parse_meal_text
from services.nutrition_lookup import lookup_nutrition
from services.calculator import calculate_item
from models.schemas import FoodItem, MatchedItem, CalculatedItem
from services import cache

# Items are independent, and each one is a chain of network calls (USDA
# search -> LLM match -> grams), so they run concurrently. Shared by all
# requests to cap the total number of outbound calls in flight.
MAX_PARALLEL_ITEMS = 8
_executor = ThreadPoolExecutor(max_workers=MAX_PARALLEL_ITEMS, thread_name_prefix="meal-item")


def _process_item(item: FoodItem, verbose: bool = False) -> CalculatedItem:
    nutrition = lookup_nutrition(item.canonical_name, verbose=verbose, alternatives=[item.raw_name])

    matched = MatchedItem(
        raw_name=item.raw_name,
        canonical_name=item.canonical_name,
        quantity=item.quantity,
        unit=item.unit,
        nutrition=nutrition,
    )

    return calculate_item(matched, verbose=verbose)


def clear_caches() -> None:
    """Forget cached USDA and LLM results (used by the evaluation harness)."""
    cache.clear_all()


def analyze_meal(text: str, verbose: bool = False) -> List[CalculatedItem]:
    parsed = parse_meal_text(text)

    # map() keeps the parser's item order and re-raises the first error.
    return list(_executor.map(lambda item: _process_item(item, verbose), parsed.items))


if __name__ == "__main__":
    print("Describe a meal (or 'quit' to exit):")
    while True:
        text = input("> ").strip()
        if text.lower() in ("quit", "exit"):
            break
        if not text:
            continue

        results = analyze_meal(text, verbose=True)
        print(json.dumps([r.model_dump() for r in results], indent=2))

        for r in results:
            if r.nutrition is not None:
                n = r.nutrition
                print(
                    f"  per 100g [{n.matched_description}]: "
                    f"{n.calories_per_100g:.1f} kcal, "
                    f"{n.protein_g_per_100g:.1f}g protein, "
                    f"{n.carbs_g_per_100g:.1f}g carbs, "
                    f"{n.fat_g_per_100g:.1f}g fat"
                )
            if r.calories is None:
                print(f"could not calculate nutrition for '{r.raw_name}' ({r.canonical_name})")