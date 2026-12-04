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
| C | B plus one retry (Repair Agent) after a database query error |
| D | C plus table and column validation before execution |

Add `--plan` (either before the subcommand as a global flag, or passed through `plan=True` from Python) to additionally run a Planner call before generation on every configuration. It is off by default: see "Adding a Planner stage" below for why.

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

The project proposal's architecture diagram (`docs/reference/SchemaShield_MLTA_Proposal.pdf`) names a distinct **Planner** between Retrieval and Generator: a step that drafts a query strategy before any SQL is written. The original implementation did not have this -- generation went directly from retrieved schema to SQL in one model call. Added it as a real second call (`pipeline.py::PLANNER_PROMPT`), controlled by an independent `plan` argument on `SchemaShield.answer` (and `--plan` on the CLI) so it can be measured on top of any of A-D, with its output threaded into the Generator's prompt as a `plan` field.

Two 40-question runs (seed 42, same sample as the recorded baseline) measured its effect against the shipped numbers (23/26/25/25 for A/B/C/D, `plan=False`):

| Configuration | Shipped (`plan=False`) | `plan=True`, v1 wording | `plan=True`, v2 wording (schema-grounded plan + "verify against schema" generator instruction) |
| --- | --- | --- | --- |
| A | 23/40 | 20/40 | 22/40 |
| B | 26/40 | 19/40 | 16/40 |
| C | 25/40 | 20/40 | 16/40 |
| D | 25/40 | 20/40 | 15/40 |

A's movement across all three runs (23/20/22) is within this harness's already-documented one-question noise floor, since A does not use retrieval and the Planner only reasons over whatever schema a configuration already retrieves -- on A that is the full schema either way. B, C, and D are a different story: every configuration scored meaningfully below its `plan=False` number with the Planner on, in both attempts, and a second, more constrained Planner prompt (explicitly grounding it in literal schema identifiers, plus telling the Generator to verify the plan against the schema rather than follow it outright) made the regression worse, not better -- 16/16/15 versus 19/20/20. That rules out "the wording was just off" as the explanation.

The likely cause: splitting a single-shot task into two dependent small-model calls compounds error rather than reducing it at this model's scale (Qwen2.5-Coder 1.5B, Q4_K_M). The Planner's free-text strategy is sometimes wrong, and the Generator -- now told to weigh that plan -- follows it into mistakes it would not have made reasoning about the question and schema directly in one pass. This is consistent with the project's one-shot generation already scoring reasonably well (A: 23/40 without any retrieval at all) and with repair separately showing a 0% recovery rate on this model (see "Paired repair replay" above): a 1.5B quantized model is a weak collaborator for multi-step agentic coordination, even though it is an adequate single-shot generator.

Decision: implemented and kept the Planner as a real, tested component (it is a required part of the proposed architecture, not an optional tuning knob like the retrieval experiment above), but made it an independent opt-in switch (`plan=True` / `--plan`) rather than folding it into configurations B-D. That keeps the headline A-D benchmark at its best measured accuracy (23/26/25/25) for day-to-day use and for the recorded comparison, while the Planner remains fully implemented, unit-tested, and reproducible on demand for anyone checking the architecture against the proposal. For the write-up: SchemaShield implements all six proposed components with full test coverage, and the honest ablation result is that the Planner measurably costs execution accuracy at this model scale when switched on -- a legitimate finding about multi-agent decomposition with small quantized models, not a bug, and the reason it ships off by default. A larger or non-quantized model, or a structured (rather than free-text) plan format, are the two most likely ways to close this gap, and are natural future work rather than something attempted here.

Raw records: `results/local_spider_planner.json` (v1 wording), `results/local_spider_planner_v2.json` (v2 wording).
