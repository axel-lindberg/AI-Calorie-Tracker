"""Print a markdown before/after table for two result files.

    python -m eval.compare eval/results/baseline-test.json eval/results/improved-test.json
"""

import json
import sys

from eval.run_eval import HEADLINE, fmt


def load(path):
    with open(path) as f:
        return json.load(f)


def main(paths):
    results = [load(p) for p in paths]
    header = "| Metric | " + " | ".join(f"{r['label']} ({r['split']}, n={r['n_meals']}×{r['n_runs']})" for r in results)
    if len(results) == 2:
        header += " | Change"
    print(header + " |")
    print("|---" * (len(results) + 1 + (len(results) == 2)) + "|")
    for key, name, kind in HEADLINE:
        cells = []
        for r in results:
            a = r["aggregate"].get(key)
            cells.append("-" if a is None else f"{fmt(a['mean'], kind)} ± {fmt(a['std'], kind)}")
        row = f"| {name} | " + " | ".join(cells)
        if len(results) == 2:
            a, b = (r["aggregate"].get(key) for r in results)
            if a and b and a["mean"]:
                rel = (b["mean"] - a["mean"]) / abs(a["mean"])
                row += f" | {rel:+.0%}"
            else:
                row += " | -"
        print(row + " |")


if __name__ == "__main__":
    main(sys.argv[1:])
