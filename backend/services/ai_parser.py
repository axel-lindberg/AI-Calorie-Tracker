# Turn free-text input into structured food items.

import json

from models.schemas import ParsedMeal
from services.llm import parse_structured

SYSTEM_PROMPT = """\
You are a nutrition-logging assistant. The user will describe what they ate \
in free text. Extract every distinct food item mentioned, with:

- raw_name: the food as the user described it
- canonical_name: a generic, brand-free name suitable for searching a \
  nutrition database (e.g. "toast" -> "bread, white, toasted", \
  "a coke" -> "cola, carbonated beverage"). Include the preparation state \
  when it changes the nutrition per gram: grains, pasta, rice and legumes \
  eaten as a dish are cooked ("a cup of rice" -> "rice, white, cooked", \
  "spaghetti" -> "pasta, cooked"), but keep them dry when the user \
  measures the dry product ("1 dl oats" for porridge -> "oats, dry").
- quantity: a numeric quantity (estimate a sensible default if not stated, \
  e.g. "an egg" -> 1)
- unit: the unit for that quantity (e.g. "large", "slice", "cup", "g"). \
  If nothing sensible applies, use "serving". Always write the unit in \
  English, translating non-English unit words without changing the amount \
  (Swedish "kopp" -> "cup", "msk" -> "tbsp", "tsk" -> "tsp", "skiva" -> \
  "slice", "st"/"styck" -> "piece", "glas" -> "glass"). Metric units \
  stay as they are ("dl", "ml", "g").

Do NOT convert or estimate units yourself - preserve the quantity and unit \
exactly as the user stated them, in their original unit. For example, "2dl" \
must stay as quantity=2, unit="dl" - never convert it to grams, milliliters, \
or any other unit. Downstream code handles all unit conversion and weight \
estimation; your only job here is faithful extraction.

Only extract actual food/drink items. Ignore filler words.
"""


def parse_meal_text(text: str) -> ParsedMeal:
    parsed = parse_structured(SYSTEM_PROMPT, text, ParsedMeal)

    if parsed is None:
        # A refusal (e.g. for text that isn't about food) - treat as no items
        # so the API answers 422 rather than crashing with a 500.
        return ParsedMeal(items=[])

    return parsed


if __name__ == "__main__":
    print("Type a meal description (or 'quit' to exit):")
    while True:
        user_input = input("> ").strip()
        if user_input.lower() in ("quit", "exit"):
            break
        if not user_input:
            continue

        result = parse_meal_text(user_input)
        print(json.dumps(result.model_dump(), indent=2))