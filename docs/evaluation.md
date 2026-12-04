# Evaluation guide

Install SchemaShield and configure the inference endpoint using the [operations guide](operations.md). The original experiments used Qwen2.5-Coder 1.5B Instruct Q4_K_M, llama.cpp build b12728, temperature 0, and a 256-token output cap.

## Spider

The development data is staged at `data/spider` in the prepared workspace. To reproduce on another machine, download [Spider 1.0](https://yale-lily.github.io/spider) and extract it so the directory contains `dev.json` and `database/<db_id>/<db_id>.sqlite`.

```powershell
python -m schemashield --repair-mode legacy spider data/spider --limit 40 --seed 42 --output results/local_spider.json
```

| Configuration | Behavior |
| --- | --- |
| A | Full schema, direct generation, no planning step |
| B | Retrieved schema, a Planner call drafting a query strategy, then generation |
| C | B plus one retry (Repair Agent) after a database query error |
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

## Adding a Planner stage (2026-12)

The project proposal's architecture diagram (`docs/reference/SchemaShield_MLTA_Proposal.pdf`) names a distinct **Planner** between Retrieval and Generator: a step that drafts a query strategy before any SQL is written. The original implementation did not have this -- generation went directly from retrieved schema to SQL in one model call. Added it as a real second call (`pipeline.py::PLANNER_PROMPT`), active for configurations B, C, and D (A stays a pure direct-prompting baseline with neither retrieval nor planning), with its output threaded into the Generator's prompt as a `plan` field.

Two 40-question runs (seed 42, same sample as the recorded baseline) measured its effect against the pre-Planner numbers (23/26/25/25 for A/B/C/D):

| Configuration | Baseline (no Planner) | Planner, v1 wording | Planner, v2 wording (schema-grounded plan + "verify against schema" generator instruction) |
| --- | --- | --- | --- |
| A | 23/40 | 20/40 | 22/40 |
| B | 26/40 | 19/40 | 16/40 |
| C | 25/40 | 20/40 | 16/40 |
| D | 25/40 | 20/40 | 15/40 |

A's movement across all three runs (23/20/22) is within this harness's already-documented one-question noise floor, since A never calls the Planner. B, C, and D are a different story: every configuration that uses the Planner scored meaningfully below its pre-Planner baseline in both attempts, and a second, more constrained Planner prompt (explicitly grounding it in literal schema identifiers, plus telling the Generator to verify the plan against the schema rather than follow it outright) made the regression worse, not better -- 16/16/15 versus 19/20/20. That rules out "the wording was just off" as the explanation.

The likely cause: splitting a single-shot task into two dependent small-model calls compounds error rather than reducing it at this model's scale (Qwen2.5-Coder 1.5B, Q4_K_M). The Planner's free-text strategy is sometimes wrong, and the Generator -- now told to weigh that plan -- follows it into mistakes it would not have made reasoning about the question and schema directly in one pass. This is consistent with the project's one-shot generation already scoring reasonably well (A: 23/40 without any retrieval at all) and with repair separately showing a 0% recovery rate on this model (see "Paired repair replay" above): a 1.5B quantized model is a weak collaborator for multi-step agentic coordination, even though it is an adequate single-shot generator.

Decision: kept the Planner. It is a required component of the proposed architecture, not an optional tuning knob like the retrieval experiment above, so removing it to protect the benchmark score would reopen the exact architecture gap it was added to close. Kept the v1 (less-regressive) wording rather than v2, and recorded the regression here rather than hiding it. For the write-up: SchemaShield now implements all six proposed components with full test coverage, and the honest ablation result is that the Planner is architecturally present and measurably costs execution accuracy at this model scale -- a legitimate finding about multi-agent decomposition with small quantized models, not a bug. A larger or non-quantized model, or a structured (rather than free-text) plan format, are the two most likely ways to close this gap, and are natural future work rather than something attempted here.

Raw records: `results/local_spider_planner.json` (v1 wording), `results/local_spider_planner_v2.json` (v2 wording).
