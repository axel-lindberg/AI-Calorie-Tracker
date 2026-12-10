# Let the LLM pick which USDA candidate (if any) is truly the user's food.

from typing import List, Optional, Tuple

from models.schemas import FoodMatchSelection
from services.llm import parse_structured

SYSTEM_PROMPT = """\
You are matching a user's food description to an entry in a nutrition \
database. You will be given the food the user mentioned and a list of \
candidate database entries, each identified by its fdcId.

Select the candidate that is genuinely the same food as what the user \
described. Differences in cut, brand-free variety, or minor descriptive \
detail are acceptable. A different food entirely - for example a \
sausage/processed product when the user meant a plain cut of meat, or an \
unrelated ingredient that just has a similar name - must NOT be selected.

Preparation state matters when it changes calories per gram a lot:
- Grains, pasta, rice, oats, legumes and cereals absorb water when cooked. \
If the user means them cooked or eaten as a dish ("a cup of rice", \
"spaghetti", "lentils"), choose a cooked entry; choose dry/uncooked only \
when the user clearly means the dry product ("1 dl oats" for porridge, \
"dry pasta"). Never pick flour, bran or a mix for the plain food.
- Prefer a candidate in the same state as the user's food (cooked vs raw, \
fresh vs dried, prepared vs dough/mix). Among equally good candidates, \
prefer the plain, generic entry over branded, fortified or reduced-fat ones \
unless the user asked for that.

If none of the candidates are genuinely the same food, return null for \
selected_fdc_id.
"""


def select_best_match(query: str, candidates: List[Tuple[float, dict]], verbose: bool = False) -> Optional[Tuple[float, dict]]:
    if not candidates:
        return None

    listed_candidates = "\n".join(f"{food['fdcId']}: {food.get('description', '')}" for _, food in candidates)

    result = parse_structured(
        SYSTEM_PROMPT,
        f'User\'s food: "{query}"\n\nCandidates:\n{listed_candidates}',
        FoodMatchSelection,
    )

    if result is None or result.selected_fdc_id is None:
        if verbose:
            reason = result.reasoning if result else "no response"
            print(f"    -> LLM found no confident match: {reason}")
        return None

    for score, food in candidates:
        if food["fdcId"] == result.selected_fdc_id:
            if verbose:
                print(f"    -> LLM selected fdc_id={result.selected_fdc_id}: {result.reasoning}")
            return score, food

    # LLM returned an id we didn't offer it
    if verbose:
        print(f"    -> LLM returned unknown fdc_id {result.selected_fdc_id}, ignoring")
    return None