# Given a food name, find real nutrition data for it via USDA FoodData Central.

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import requests
from rapidfuzz import fuzz, utils
from requests.adapters import HTTPAdapter
from typing import List, Optional, Sequence, Tuple
from urllib3.util.retry import Retry

from config import USDA_API_KEY
from models.schemas import NutritionData, Portion
from services.cache import ttl_cache
from services.ai_matcher import select_best_match

BASE_URL = "https://api.nal.usda.gov/fdc/v1"

# One pooled session: reuses TLS connections across lookups (and threads)
# and retries transient USDA failures (rate limits, 5xx) with backoff.
_session = requests.Session()
_session.mount(
    "https://",
    HTTPAdapter(
        pool_maxsize=16,
        max_retries=Retry(
            total=2,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET", "POST"),
        ),
    ),
)

NUTRIENT_NAMES = {
    "calories": ["Energy", "Energy (Atwater General Factors)", "Energy (Atwater Specific Factors)"],
    "protein": ["Protein"],
    "fat": ["Total lipid (fat)"],
    "carbs": ["Carbohydrate, by difference"],
}

# USDA sometimes lists a nutrient more than once with different units
# (e.g. Energy in both KCAL and kJ). Pin the unit we actually want so we
# don't silently grab the wrong one.
NUTRIENT_UNITS = {
    "calories": "KCAL",
    "protein": "G",
    "fat": "G",
    "carbs": "G",
}


# Raise page_size to consider more USDA results per search.
@ttl_cache(maxsize=2048)
def _fetch_search(query: str, page_size: int = 30) -> List[dict]:
    # Raises on any failure, so failures are never cached.
    response = _session.get(
        f"{BASE_URL}/foods/search",
        params={
            "api_key": USDA_API_KEY,
            "query": query,
            "pageSize": page_size,
            "dataType": ["Foundation", "SR Legacy"],
        },
        timeout=10,
    )
    response.raise_for_status()

    content_type = response.headers.get("content-type", "")
    if "application/json" not in content_type:
        raise requests.exceptions.RequestException(
            f"unexpected content-type '{content_type}' (likely an outage)"
        )

    return response.json().get("foods", [])


def _search_usda(query: str, page_size: int = 30) -> List[dict]:
    try:
        return _fetch_search(query, page_size)
    except (requests.exceptions.RequestException, ValueError) as e:
        print(f"    -> USDA search failed, treating as no results: {e}")
        return []


def _portion_label(portion: dict) -> str:
    unit = (portion.get("measureUnit") or {}).get("name") or ""
    if unit.lower() == "undetermined":
        unit = ""
    parts = [p for p in (unit, portion.get("modifier") or "") if p]
    return " ".join(parts) or portion.get("portionDescription") or ""


def _parse_portions(raw_portions: List[dict]) -> List[Portion]:
    portions = []
    for p in raw_portions or []:
        label = _portion_label(p).strip()
        grams = p.get("gramWeight")
        amount = p.get("amount") or 1.0
        # RACC is a labelling reference serving, not a household measure;
        # it was misread as "one item" (10 grapes -> 10 x 140 g), so skip it.
        if label.upper() == "RACC":
            continue
        if label and grams and grams > 0 and amount > 0:
            portions.append(Portion(label=label, amount=amount, grams=grams))
    return portions


@ttl_cache(maxsize=2048)
def _fetch_portions(fdc_id: int) -> List[Portion]:
    # USDA's household measures for one food ("1 large = 50 g"). Search
    # results don't include them, so this is one extra, small request
    # (nutrients=208 keeps the response to a few KB). Raises on failure.
    response = _session.get(
        f"{BASE_URL}/food/{fdc_id}",
        params={"api_key": USDA_API_KEY, "format": "full", "nutrients": "208"},
        timeout=10,
    )
    response.raise_for_status()
    return _parse_portions(response.json().get("foodPortions"))


# Portions are needed right after matching. Fetching them for the top
# candidates in one batch request while the LLM matcher runs hides that
# round trip; the matcher almost always picks a highly ranked candidate.
PREFETCH_PORTIONS_TOP_N = 8
_prefetch_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="portion-prefetch")


def _prefetch_portions(fdc_ids: List[int]) -> None:
    try:
        response = _session.post(
            f"{BASE_URL}/foods",
            params={"api_key": USDA_API_KEY},
            json={"fdcIds": fdc_ids, "format": "full", "nutrients": [208]},
            timeout=10,
        )
        response.raise_for_status()
        for food in response.json():
            _fetch_portions.cache_set((food["fdcId"],), _parse_portions(food.get("foodPortions")))
    except (requests.exceptions.RequestException, ValueError, KeyError, TypeError) as e:
        # Not fatal: get_portions() fetches the chosen food on its own.
        print(f"    -> USDA portion prefetch failed: {e}")


def get_portions(fdc_id: int) -> List[Portion]:
    try:
        return _fetch_portions(fdc_id)
    except (requests.exceptions.RequestException, ValueError) as e:
        print(f"    -> USDA portion lookup failed for {fdc_id}: {e}")
        return []


def _extract_nutrient(food: dict, nutrient_key: str) -> Optional[float]:
    names = NUTRIENT_NAMES[nutrient_key]
    expected_unit = NUTRIENT_UNITS[nutrient_key]
    entries = food.get("foodNutrients", [])

    # Preferred: name AND unit match, so e.g. Energy(kJ) doesn't get
    # picked up in place of Energy(KCAL).
    for name in names:
        for entry in entries:
            if entry.get("nutrientName") == name and entry.get("unitName", "").upper() == expected_unit:
                return entry.get("value")

    # Fallback: name matches but unit is missing/unexpected. Rare, but
    # better to return something than nothing.
    for name in names:
        for entry in entries:
            if entry.get("nutrientName") == name:
                return entry.get("value")

    return None


def _to_nutrition_data(food: dict, confidence: float, verbose: bool = False) -> Optional[NutritionData]:
    calories = _extract_nutrient(food, "calories")
    protein = _extract_nutrient(food, "protein")
    fat = _extract_nutrient(food, "fat")
    carbs = _extract_nutrient(food, "carbs")

    missing = [n for n, v in {"calories": calories, "protein": protein, "fat": fat, "carbs": carbs}.items() if v is None]
    if missing:
        if verbose:
            print(f"    -> SKIPPED '{food.get('description')}' [{food.get('dataType')}]: missing {missing}")
        return None

    return NutritionData(
        fdc_id=food["fdcId"],
        matched_description=food.get("description", ""),
        match_confidence=confidence,
        calories_per_100g=max(0.0, calories),
        protein_g_per_100g=max(0.0, protein),
        carbs_g_per_100g=max(0.0, carbs),
        fat_g_per_100g=max(0.0, fat),
    )


def _has_required_nutrients(food: dict) -> bool:
    return all(_extract_nutrient(food, n) is not None
               for n in ("calories", "protein", "fat", "carbs"))


def _pre_filter(query: str, foods: List[dict], limit_num: int) -> List[Tuple[float, dict]]:
    scored = []

    for food in foods:
        description = food.get("description", "")
        score = fuzz.token_sort_ratio(query, description, processor=utils.default_process)
        scored.append((score, food))

    scored.sort(key=lambda pair: pair[0], reverse=True)

    with_nutrients = [(score, food) for score, food in scored if _has_required_nutrients(food)]
    return with_nutrients[:limit_num]


MAX_SEARCH_ATTEMPTS = 3


def search_queries(query: str, alternatives: Sequence[str] = ()) -> List[str]:
    """Queries to try in order: the canonical name, a shorter form, then alternatives.

    USDA's search is keyword-based, so an over-specific canonical name
    ("bread, whole wheat, toasted, buttered") can miss foods a simpler query
    finds ("bread, whole wheat").
    """
    variants = [query]
    segments = [s.strip() for s in query.split(",") if s.strip()]
    if len(segments) > 2:
        variants.append(", ".join(segments[:2]))
    if len(segments) > 1:
        variants.append(segments[0])
    variants.extend(alternatives)

    unique, seen = [], set()
    for v in variants:
        key = v.strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(v.strip())
    return unique[:MAX_SEARCH_ATTEMPTS]


def _lookup_once(search_query: str, food_name: str, verbose: bool) -> Optional[NutritionData]:
    candidates = _search_usda(search_query)
    if not candidates:
        return None

    filtered_candidates = _pre_filter(search_query, candidates, 15)

    if verbose:
        print(f"  search '{search_query}':")
        for score, food in filtered_candidates:
            print(f"{score:5.1f} | {food.get('description','')}")

    if not filtered_candidates:
        return None

    # The matcher always judges against the user's food, not the loosened
    # search query, so a broader search can't lead to a looser match.
    prefetch = _prefetch_executor.submit(
        _prefetch_portions, [food["fdcId"] for _, food in filtered_candidates[:PREFETCH_PORTIONS_TOP_N]]
    )
    selected = select_best_match(food_name, filtered_candidates, verbose=verbose)
    if selected is None:
        return None
    try:
        prefetch.result(timeout=5)  # usually already done
    except FutureTimeout:
        pass

    score, food = selected
    return _to_nutrition_data(food, confidence=score, verbose=verbose)


def lookup_nutrition(query: str, verbose: bool = False, alternatives: Sequence[str] = ()) -> Optional[NutritionData]:
    for search_query in search_queries(query, alternatives):
        result = _lookup_once(search_query, query, verbose)
        if result is not None:
            return result
    return None


if __name__ == "__main__":
    print("Type a food name to look up (or 'quit' to exit):")
    while True:
        query = input("> ").strip()
        if query.lower() in ("quit", "exit"):
            break
        if not query:
            continue

        result = lookup_nutrition(query, verbose=True)

        if result is None:
            print(f"No confident match found for '{query}'.")
        else:
            print(result.model_dump_json(indent=2))