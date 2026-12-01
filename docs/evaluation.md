# Evaluation guide

Install SchemaShield and configure the inference endpoint using the [operations guide](operations.md). The original experiments used Qwen2.5-Coder 1.5B Instruct Q4_K_M, llama.cpp build b12728, temperature 0, and a 256-token output cap.

## Spider

The development data is staged at `data/spider` in the prepared workspace. To reproduce on another machine, download [Spider 1.0](https://yale-lily.github.io/spider) and extract it so the directory contains `dev.json` and `database/<db_id>/<db_id>.sqlite`.

```powershell
python -m schemashield --repair-mode legacy spider data/spider --limit 40 --seed 42 --output results/local_spider.json
```

| Configuration | Behavior |
| --- | --- |
| A | Full schema and direct generation |
| B | Retrieved schema and generation |
| C | B plus one retry after a database query error |
| D | C plus table and column validation before execution |

Use `--embedding-model sentence-transformers/all-MiniLM-L6-v2` before the subcommand to select embedding retrieval after installing the embeddings extra. The recorded benchmark uses token overlap and foreign-key neighbors.

The evaluator compares the predicted and reference result rows, preserves duplicates and selected column order, and checks row order when the reference specifies a top-level `ORDER BY`. This single-database comparison is the project's execution accuracy metric. The [official Spider evaluator](https://github.com/taoyds/test-suite-sql-eval) describes test-suite accuracy.

## Paired repair replay

```powershell
python -m schemashield repair --baseline results/spider.json --heldout-size 24 --seed 43 --output results/local_repair.json
```

The replay takes baseline execution errors and additional sampled questions. Each strategy receives the same initial SQL for a case. Add `--replay-heldout results/repair_first_pass.json` to reuse the initial SQL from the recorded follow-up.

See the [Word report](reports/SchemaShield_Benchmark_Results.docx) and [recorded data](../results/README.md) for results, model settings, and limitations.

## Retrieval tuning attempt (2026-12)

Reproduced the recorded run on this machine first: 23/26/25/25 out of 40 for A/B/C/D, an exact match. Then tried raising `SchemaRetriever`'s default `top_k` from 3 to 4, to see whether retrieving one more table per question helped on multi-join Spider questions.

Result: no measurable change. B, C, and D scored identically (26/25/25) with `top_k=4` as with `top_k=3`. Configuration A, which does not use retrieval at all, moved from 23 to 22 between the two runs with no code change behind it — llama.cpp's multi-threaded CPU inference is not bit-identical run to run even at temperature 0, so this harness has roughly a one-question (2.5%) noise floor on a 40-question sample. Against that floor, `top_k=4` showed no evidenced benefit, so the change was reverted and `top_k` stays at 3.
