# Dev-set runs from developing the pipeline improvements

Each file is `python -m eval.run_eval --split dev` (30 meals) at one commit
of `feature/pipeline-improvements`, so every change has its own measured
effect. Compare any of them with `../baseline-dev.json`:

    python -m eval.compare eval/results/baseline-dev.json eval/results/dev/s3-portions-dev.json

| File | Commit | Change measured |
|---|---|---|
| s1-hardening | Harden LLM and USDA calls | temperature 0, timeouts/retries |
| s2-parallel | Process a meal's food items concurrently | + parallel items |
| s3-portions | Ground gram estimates in USDA portion weights | + USDA portions |
| s4-fallback | Retry USDA search with simpler queries | + fallback search |
| s5-matcher | Make the matcher respect preparation state | + matcher prompt (caching has no effect on cold runs) |
| s7-fixes | Prefetch USDA portions (later reverted) | + dev-set outlier fixes + prefetch |
| s9-final | Parser writes units in English | final pipeline, gpt-4o-mini |
| m-gpt41mini, m-gpt54nano, m-gpt54mini | same as s9-final | model comparison (2 runs each; GPT-5.4 with reasoning effort "none") |

The model was chosen on these dev runs (gpt-4o-mini kept as default); the
held-out test set was only used for the final before/after report.
