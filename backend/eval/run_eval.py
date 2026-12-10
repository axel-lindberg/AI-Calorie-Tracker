"""Run the real pipeline over the labelled dataset and score it.

    cd backend
    python -m eval.run_eval --split dev --runs 3 --label baseline

Calls OpenAI and USDA for real. Writes eval/results/<label>-<split>.json
with per-meal detail plus a summary (mean and std over runs).
"""

import argparse
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import pipeline
from config import OPENAI_MODEL
from eval import instrument
from eval.scoring import summarize, score_meal

HERE = Path(__file__).parent


def _git_commit():
    import subprocess
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, text=True).strip()
    except Exception:
        return None


def run_once(meals, verbose=False, warm=False):
    scored, latencies = [], []
    if warm:
        # Prime the caches with one unscored pass, then measure repeats.
        getattr(pipeline, "clear_caches", lambda: None)()
        for meal in meals:
            try:
                pipeline.analyze_meal(meal["text"])
            except Exception:
                pass
    with instrument.counting() as total:
        for meal in meals:
            if not warm:
                # Measure each meal cold: drop any caches the pipeline keeps.
                getattr(pipeline, "clear_caches", lambda: None)()
            error = None
            with instrument.counting() as c:
                start = time.perf_counter()
                try:
                    predicted = [i.model_dump() for i in pipeline.analyze_meal(meal["text"])]
                except Exception as e:  # a failed meal scores as "nothing logged"
                    predicted, error = [], f"{type(e).__name__}: {e}"
                elapsed = time.perf_counter() - start
            result = score_meal(meal, predicted)
            result.update(latency_s=elapsed, llm_calls=c.llm_calls, usda_requests=c.usda_requests,
                          tokens=c.prompt_tokens + c.completion_tokens, cost_usd=c.cost_usd,
                          error=error, predicted=predicted)
            scored.append(result)
            latencies.append(elapsed)
            if verbose:
                ape = result["calorie_ape"]
                print(f"  {meal['id']}: {elapsed:5.1f}s  llm={c.llm_calls} usda={c.usda_requests}  "
                      f"kcal {result['pred']['calories']:.0f}/{result['ref']['calories']:.0f}"
                      f"{'' if ape is None else f'  ({ape:.0%})'}{'  ERROR ' + error if error else ''}")

    summary = summarize(scored, latencies)
    n = len(meals)
    summary["cost"] = {
        "llm_calls_per_meal": total.llm_calls / n,
        "usda_requests_per_meal": total.usda_requests / n,
        "tokens_per_meal": (total.prompt_tokens + total.completion_tokens) / n,
        "usd_per_meal": total.cost_usd / n,
        "usd_total": total.cost_usd,
        "models": total.by_model,
    }
    summary["errors"] = sum(1 for s in scored if s["error"])
    return summary, scored


def _flatten(d, prefix=""):
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = v
    return out


def aggregate(summaries):
    flat = [_flatten(s) for s in summaries]
    keys = [k for k in flat[0] if all(k in f and f[k] is not None for f in flat)]
    return {
        k: {"mean": statistics.mean(f[k] for f in flat),
            "std": statistics.stdev(f[k] for f in flat) if len(flat) > 1 else 0.0}
        for k in keys
    }


HEADLINE = [
    ("parse.f1", "Parse F1", "pct"),
    ("parse.quantity_accuracy", "Quantity+unit accuracy", "pct"),
    ("parse.negative_accuracy", "No-food texts rejected", "pct"),
    ("match.correct_match_rate", "Correct USDA match", "pct"),
    ("match.wrong_match_rate", "Wrong USDA match", "pct"),
    ("match.match_rate", "Any match found", "pct"),
    ("grams.median_ape", "Grams median abs % error", "pct"),
    ("grams.within_25pct", "Grams within ±25%", "pct"),
    ("calories.median_ape", "Meal kcal median abs % error", "pct"),
    ("calories.mean_ape", "Meal kcal mean abs % error", "pct"),
    ("calories.within_10pct", "Meals within ±10% kcal", "pct"),
    ("calories.within_20pct", "Meals within ±20% kcal", "pct"),
    ("latency_s.p50", "Latency p50 (s)", "sec"),
    ("latency_s.p95", "Latency p95 (s)", "sec"),
    ("cost.llm_calls_per_meal", "LLM calls / meal", "num"),
    ("cost.usda_requests_per_meal", "USDA requests / meal", "num"),
    ("cost.usd_per_meal", "Cost / meal (USD)", "usd"),
]


def fmt(value, kind):
    if value is None:
        return "-"
    if kind == "pct":
        return f"{value * 100:.1f}%"
    if kind == "usd":
        return f"${value:.5f}"
    if kind == "sec":
        return f"{value:.2f}" if value >= 0.1 else f"{value * 1000:.0f} ms"
    return f"{value:.2f}"


def print_table(agg):
    for key, name, kind in HEADLINE:
        if key in agg:
            m, s = agg[key]["mean"], agg[key]["std"]
            print(f"  {name:32} {fmt(m, kind):>10}  ± {fmt(s, kind)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--label", default="run")
    ap.add_argument("--limit", type=int, help="only the first N meals (smoke test)")
    ap.add_argument("--only", help="comma-separated meal ids")
    ap.add_argument("--warm", action="store_true",
                    help="measure repeat meals: prime caches with one unscored pass first")
    ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args()

    meals = json.loads((HERE / "dataset.json").read_text())["meals"]
    if args.split != "all":
        meals = [m for m in meals if m["split"] == args.split]
    if args.only:
        wanted = set(args.only.split(","))
        meals = [m for m in meals if m["id"] in wanted]
    if args.limit:
        meals = meals[: args.limit]

    print(f"{args.label}: {len(meals)} meals ({args.split}), {args.runs} run(s), model {OPENAI_MODEL}")
    runs = []
    for r in range(args.runs):
        print(f"run {r + 1}/{args.runs}")
        summary, scored = run_once(meals, verbose=args.verbose, warm=args.warm)
        runs.append({"summary": summary, "meals": scored})

    agg = aggregate([r["summary"] for r in runs])
    print_table(agg)

    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{args.label}-{args.split}.json"
    out.write_text(json.dumps({
        "label": args.label,
        "split": args.split,
        "commit": _git_commit(),
        "model": OPENAI_MODEL,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_meals": len(meals),
        "n_runs": args.runs,
        "warm_cache": args.warm,
        "aggregate": agg,
        "runs": runs,
    }, indent=1, default=str) + "\n")
    print(f"saved {out}")


if __name__ == "__main__":
    main()
