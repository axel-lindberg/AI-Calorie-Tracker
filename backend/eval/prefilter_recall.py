"""Compare fuzzy pre-filter scorers / USDA page sizes without any LLM calls.

For every labelled item, take the canonical name the parser produced in an
earlier eval run, search USDA, and check whether a *correct* candidate
(per the label's match rules) survives into the top-K the LLM matcher sees.

    python -m eval.prefilter_recall eval/results/baseline-dev.json
"""

import json
import sys

from rapidfuzz import fuzz, utils

from eval.scoring import align, match_correct
from services.nutrition_lookup import _has_required_nutrients, _search_usda

SCORERS = {
    "token_sort_ratio": fuzz.token_sort_ratio,
    "token_set_ratio": fuzz.token_set_ratio,
    "WRatio": fuzz.WRatio,
    "partial_token_sort_ratio": fuzz.partial_token_sort_ratio,
}
TOP_K = 15


def main(path):
    result = json.load(open(path))
    dataset = {m["id"]: m for m in json.load(open("eval/dataset.json"))["meals"]}
    queries = []  # (canonical query, label)
    for meal in result["runs"][0]["meals"]:
        labels = dataset[meal["id"]]["items"]
        for li, pi in align(labels, meal["predicted"]).items():
            queries.append((meal["predicted"][pi]["canonical_name"], labels[li]))

    print(f"{len(queries)} queries from {path}")
    for page_size in (30, 50):
        searched = [(q, label, _search_usda(q, page_size)) for q, label in queries]
        ceiling = sum(any(match_correct(label, f.get("description")) for f in foods)
                      for _, label, foods in searched)
        print(f"\npageSize={page_size}: correct food anywhere in results for {ceiling}/{len(queries)}")
        for name, scorer in SCORERS.items():
            hits = 0
            for q, label, foods in searched:
                scored = sorted(((scorer(q, f.get("description", ""), processor=utils.default_process), f)
                                 for f in foods), key=lambda p: p[0], reverse=True)
                top = [f for _, f in scored if _has_required_nutrients(f)][:TOP_K]
                hits += any(match_correct(label, f.get("description")) for f in top)
            print(f"  {name:26} recall@{TOP_K} = {hits}/{len(queries)} ({hits / len(queries):.1%})")


if __name__ == "__main__":
    main(sys.argv[1])
