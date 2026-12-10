# Evaluation report

How accurate, fast and cheap is the meal-logging pipeline (free text → food
items → USDA match → grams → calories), and how much did the improvements on
`feature/pipeline-improvements` change that?

**Summary.** On a held-out set of 48 labelled meals, the improved pipeline:
- cut the median per-meal calorie error from **21.0% to 7.0%**;
- raised the share of meals within ±10% of the reference calories from **35% to 62%**;
- cut latency by about 40% (p50 **8.4 s → 4.9 s**, p95 **12.1 s → 6.9 s**);
- answers repeat meals from cache in about **1 ms**.

It still uses gpt-4o-mini and costs **$0.0004 per meal**.

## Method

Full details are in [backend/eval/README.md](backend/eval/README.md). In brief:

- **Dataset:** 78 hand-labelled meal descriptions with 139 food items. They
  include stated weights, household volumes ("2 dl milk", "a cup of rice"),
  counts ("3 eggs"), vague amounts ("some broccoli"), speech-to-text style
  input, Swedish input, and 4 texts with no food in them.
  - Each item has a reference USDA FoodData Central entry, a reference weight
    in grams, and rules for which USDA matches count as correct.
  - The split is **30 dev meals**, used while building the changes, and
    **48 test meals**, used only for the final comparison below.
- **Harness:** `python -m eval.run_eval` runs the real pipeline against the
  live OpenAI and USDA APIs. It scores each stage and records latency, API
  calls and cost.
  - Every configuration was run 3 times, because LLM output varies. Results
    are shown as mean ± standard deviation.
  - Caches are cleared before each meal, so latency is always the cold,
    first-request case, except in the warm-cache row.
- **Model:** gpt-4o-mini for both baseline and improved runs, unless stated
  otherwise.

## Results on the held-out test set (48 meals × 3 runs)

| Metric | Baseline | Improved | Change |
|---|---|---|---|
| Correct USDA match | 92.3% ± 1.3% | 96.9% ± 0.7% | +4.6 pp |
| Wrong USDA match | 4.2% ± 0.7% | 3.1% ± 0.7% | −1.1 pp |
| Item gram estimate within ±25% | 59.5% ± 1.0% | 78.8% ± 0.6% | +19.3 pp |
| **Meal calories, median abs % error** | **21.0% ± 1.0%** | **7.0% ± 0.9%** | **−67%** |
| Meal calories, mean abs % error | 73.3% ± 12.1% | 26.3% ± 0.4% | −64% |
| **Meals within ±10% of reference kcal** | **34.8% ± 1.3%** | **62.2% ± 0.0%** | **+27 pp** |
| Meals within ±20% of reference kcal | 48.9% ± 4.4% | 77.8% ± 0.0% | +29 pp |
| Parse F1 / quantity+unit accuracy | 99.4% / 100% | 99.2% / 100% | unchanged |
| No-food texts correctly rejected | 100% | 100% | unchanged |
| **Latency p50** | **8.37 s** | **4.93 s** | **−41%** |
| **Latency p95** | **12.12 s** | **6.89 s** | **−43%** |
| Latency, repeat meal (warm cache) | — | 1 ms | |
| LLM calls per meal | 4.24 | 3.88 | −9% |
| USDA requests per meal | 1.81 | 3.34 | +84% (portion lookups) |
| Cost per meal (LLM) | $0.00032 | $0.00040 | +$0.00008 |

### Where the accuracy gain comes from

Breaking the item-level calorie errors down by how the user gave the amount:

| How the amount was given | Items* (baseline / improved) | Baseline median error / within ±20% | Improved median error / within ±20% |
|---|---|---|---|
| Weight ("150 g") | 45 / 45 | 6.7% / 73% | 0.0% / 87% |
| Count or size ("2 large eggs") | 106 / 108 | 17.6% / 52% | 0.3% / 77% |
| Volume ("2 dl", "a cup") | 54 / 60 | 50.0% / 26% | 0.2% / 95% |
| Vague ("some", "a handful") | 32 / 33 | 27.7% / 34% | 15.4% / 55% |

\* Item results pooled over the 3 runs; only items that were matched and have at least 10 reference kcal. The counts differ because the improved pipeline matches more items.

- **Stated weights.** The grams are given here, so the gain measures matching
  alone: the matcher now respects preparation state (cooked vs dry), and
  searches fall back to simpler queries when nothing fits.
- **Volumes.** The baseline asked the LLM for a food's density and sometimes
  got impossible answers, for example 1 tbsp of peanut butter = 133 g because
  it reported "900 g/100 ml". The improved pipeline uses the matched food's
  measured USDA cup or tbsp weight.

## What each change contributed (dev set, 30 meals × 3 runs)

Measured cumulatively, one commit at a time. Raw results are in
`backend/eval/results/dev/`.

| Configuration | Correct match | Grams within ±25% | Meal kcal median error | Meals within ±10% | Meals within ±20% | p50 | p95 |
|---|---|---|---|---|---|---|---|
| Baseline | 88.2% | 62.7% | 14.7% | 45.2% | 54.8% | 7.5 s | 12.0 s |
| + temperature 0, timeouts, retries | 93.5% | 63.4% | 15.2% | 41.7% | 60.7% | 6.6 s | 10.4 s |
| + parallel item processing | 92.8% | 64.9% | 14.4% | 42.9% | 63.1% | 4.5 s | 5.2 s |
| + USDA portion weights | 92.2% | 80.4% | 9.0% | 57.1% | 67.9% | 4.8 s | 8.3 s |
| + fallback search | 92.8% | 79.1% | 8.4% | 58.3% | 66.7% | 4.6 s | 7.2 s |
| + matcher prompt, caching | 95.4% | 73.9% | 7.2% | 58.3% | 59.5% | 4.8 s | 9.5 s |
| + dev-set outlier fixes | 94.1% | 84.0% | 5.8% | 64.3% | 78.6% | 5.2 s | 8.6 s |
| Final | 94.1% | 84.0% | 5.6% | 63.1% | 81.0% | 5.0 s | 9.4 s |

- **Parallel item processing is the latency win.** p95 dropped from 10.4 s to
  5.2 s.
- **USDA portion weights and the outlier fixes are the accuracy win.**
  - The outlier fixes: ignore USDA's "RACC" reference serving, which the LLM
    had read as the weight of one grape; enforce realistic density bounds;
    have the parser put the cooking state in the search name; and translate
    Swedish unit words ("styck" had been matched to a *stick* of butter, 113 g).
  - The portion lookup adds one USDA request after matching, which costs some
    of the latency gain at p95.
- **Tried and rejected, based on measurements:**
  - *Prefetching USDA portions while the matcher LLM runs:* no improvement
    beyond run-to-run noise, plus extra USDA load. Reverted.
  - *A different fuzzy pre-filter scorer or larger USDA page size:* the
    current scorer already keeps a correct candidate for 96% of items
    (`eval/prefilter_recall.py`), and the alternatives differ by one item.
    Kept unchanged.

### Model comparison

The model was chosen on the dev set and kept as gpt-4o-mini. GPT-5.4 models
used reasoning effort "none".

| Model | Dev kcal median error | Dev meals within ±20% | Dev p95 | Cost / meal |
|---|---|---|---|---|
| **gpt-4o-mini (default)** | **5.6%** | **81.0%** | 9.4 s | **$0.0004** |
| gpt-4.1-mini | 6.8% | 73.2% | 8.0 s | $0.0010 |
| gpt-5.4-mini | 6.7% | 78.6% | 6.4 s | $0.0023 |
| gpt-5.4-nano | 21.4% | 46.4% | 8.0 s | $0.0006 |

For reference only (it did not change the decision), gpt-5.4-mini on the
test set: median calorie error 3.5%, 72% of meals within ±10%, p95 6.6 s, at
6× the cost. It is a reasonable switch (`OPENAI_MODEL=gpt-5.4-mini`) if
accuracy matters more than cost.

## Limitations — read before quoting numbers

1. **Reference grams come from USDA portion tables, and so does the improved
   pipeline.**
   - So for count and volume items, a low gram error means "agrees with
     USDA's standard portion", not "agrees with a weighed meal". The 0.0%
     median gram error reflects this.
   - The stated-weight row above has no such overlap; prefer it when you
     need a number that is independent of the labels.
2. **The labels are one reasonable reading of each description.** "Toast",
   "a bowl" or "a handful" have no single right weight. Labels were drafted
   from USDA data and spot-checked, but not weighed.
3. **The dataset is small (48 test meals).** Differences of a few percentage
   points are within noise; the headline changes are much larger than the
   run-to-run spread.
4. **The mean calorie error is driven by a few outliers.**
   - "A small bag of potato chips" matched USDA's 8 oz bag (227 g).
   - A "large coke" was estimated at a can (370 g) instead of a 32 oz cup
     (984 g).
   - The bread in "a tuna sandwich" was not extracted.
   - The median and the ±10%/±20% shares are the more robust metrics.
5. **Latency depends on the OpenAI and USDA APIs** and varied by a second or
   more between sessions. Baseline and improved runs were made the same day,
   on the same machine.

## Reproduce

```bash
cd backend
python -m eval.run_eval --split test --runs 3 --label improved          # cold
python -m eval.run_eval --split test --runs 3 --label improved-warm --warm
python -m eval.compare eval/results/baseline-test.json eval/results/improved-test.json
```

The baseline numbers come from the `feature/eval-harness` branch (the
original pipeline plus the harness).

## Resume-ready summary

- Built an offline evaluation harness and a 78-meal labelled dataset for an
  LLM + USDA nutrition pipeline, measuring parsing, food matching, portion and
  calorie accuracy, latency and cost against a held-out test set.
- Cut median calorie-estimation error from 21% to 7% and doubled the share of
  meals within ±10% (35% → 62%). Did this by grounding portion sizes in USDA
  reference data, making food matching respect preparation state, and fixing
  failure modes found through error analysis.
- Cut p50/p95 latency by about 40% (8.4 s → 4.9 s, 12.1 s → 6.9 s) through
  concurrent item processing, and to about 1 ms for repeat meals with an
  LRU/TTL cache over USDA and LLM calls, at $0.0004 per meal.
- Added retries, timeouts and graceful API errors, grew the test suite from
  15 to 59 tests, and set up GitHub Actions CI. Ran an LLM model comparison
  (gpt-4o-mini vs gpt-4.1-mini, gpt-5.4-mini and gpt-5.4-nano) on accuracy,
  latency and cost.
