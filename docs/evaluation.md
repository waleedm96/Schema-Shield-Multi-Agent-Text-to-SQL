# Evaluation guide

Install SchemaShield and configure the inference endpoint using the [operations guide](operations.md). The original experiments used Qwen2.5-Coder 1.5B Instruct Q4_K_M, llama.cpp build b12728, temperature 0, and a 256-token output cap. The shipped default was later upgraded to Qwen2.5-Coder 3B Instruct Q4_K_M -- see "Upgrading to a 3B model" below.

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

## Upgrading to a 3B model (2026-12)

Reproduced the recorded 1.5B baseline on this machine first: 23/26/25/25 out of 40 for A/B/C/D, an exact match. Then ran the identical harness (same 40 questions, seed 42, `--repair-mode legacy`, `plan=False`) against Qwen2.5-Coder-3B-Instruct (Q4_K_M), swapped in through the same OpenAI-compatible llama.cpp endpoint with no pipeline code changes.

| Configuration | 1.5B (shipped baseline) | 3B |
| --- | --- | --- |
| A | 23/40 (57.5%) | 24/40 (60.0%) |
| B | 26/40 (65.0%) | 26/40 (65.0%) |
| C | 25/40 (62.5%) | 26/40 (65.0%) |
| D | 25/40 (62.5%) | 27/40 (67.5%) |

Every configuration tied or improved; none regressed. D -- the configuration that ships -- gained 2 questions (+5.0 points). The cost is latency: mean per-call time roughly doubled on this machine (for example configuration D went from a few seconds to a mean of 3.95s per call, and A/B's mean latency rose to 7.6-8.6s), since the 3B model is twice the parameter count on the same CPU.

The 3B run's own in-harness repair stats for configuration C (4 questions triggered a repair attempt, 0 recovered -- a 0% repair success rate) are consistent with the "Paired repair replay" finding above, though that dedicated replay itself has not been re-run against the 3B model. Likewise, the "Adding a Planner stage" ablation above was measured specifically against the 1.5B model and has not been re-measured against this 3B default; the Planner stays off by default (`plan=False`) regardless, so this does not affect the shipped A-D numbers, but the regression's magnitude at 3B scale is an open question rather than a re-confirmed finding.

Decision: kept the upgrade. `scripts/enterprise_db.py` and `docs/operations.md` now point at Qwen2.5-Coder-3B-Instruct (Q4_K_M) as the shipped default. The 1.5B weights and the numbers above remain available and documented for anyone reproducing the original experiments.

Raw record: `results/local_spider_3b.json`.

## Splitting Generator and Repair into two models (2026-12)

The 3B upgrade above kept a single shared model instance across the Generator, Planner, and Repair Agent stages. To make the two-agent architecture genuine rather than nominal, `SchemaShield` now takes an independent `repair_model` (`src/schemashield/pipeline.py`), defaulting to the Generator's model for backward compatibility when not supplied. `scripts/enterprise_db.py` and the CLI (`--repair-base-url`/`--repair-model`) launch a second, separate llama.cpp endpoint for this role.

### Llama-3.2-3B-Instruct as Repair Agent: tested and rejected

Llama-3.2-3B-Instruct (Q4_K_M) was the first candidate for a genuinely different model family in the Repair role (rather than a different size of the same Qwen family). Live testing against the running llama-server endpoint (temperature 0, direct HTTP calls, not just unit tests) found it reliably returns the literal string `REFUSE` for every repair-eligible prompt -- one where `previous_sql` and `execution_error` are both present and the prompt offers REFUSE as an option -- regardless of the actual question or error. This was isolated methodically, not assumed from one failure:

- Reproduced identically across both the "legacy" and "guided" repair prompt formats.
- Reproduced across three independent rewordings of the prompt, each attempting to decouple "an error occurred" from "you should refuse."
- When the REFUSE option was removed from the prompt entirely, the model generated correct, working SQL -- confirming this is a refusal-conditioning issue specific to this prompt shape, not a capability gap.
- Reproducible at temperature 0 every time: a deterministic, 100% refusal rate, not an intermittent failure.

That determinism is also why a fallback chain (try Llama, fall back to Qwen-1.5B on refusal, or vice versa) was considered and rejected as an architecture: a chain only earns its complexity when a failure is occasional and a retry has a real chance of succeeding differently. Here, whichever model runs first either always refuses (pure wasted latency before falling through) or always succeeds (making the second model dead code that never fires). Instead, `scripts/enterprise_db.py` keeps both Repair model configurations as a single commented/uncommented switch (`REPAIR_WEIGHTS`/`REPAIR_MODEL`, around line 206) so the model family is a deliberate, visible choice rather than a silent hardcode -- Qwen2.5-Coder-1.5B-Instruct active by default, Llama-3.2-3B-Instruct available by uncommenting.

Decision: shipped Qwen2.5-Coder-1.5B-Instruct (Q4_K_M) as the dedicated Repair Agent model, paired with Qwen2.5-Coder-3B-Instruct (Q4_K_M) as Generator/Planner. This is a smaller model than the Generator by design: the Repair Agent's job is a narrower one (fix one query against one concrete error, with the original question and schema already in context), and the 1.5B/3B split keeps the two-agent architecture's total resource footprint close to the single-3B-model baseline while still being two independently swappable models.

### Dual-agent Spider results (3B Generator + 1.5B Repair)

Re-ran the same 40-question harness (seed 42, `--repair-mode legacy`) with the Generator and Repair Agent pointed at separate llama.cpp endpoints -- Qwen2.5-Coder-3B-Instruct and Qwen2.5-Coder-1.5B-Instruct respectively -- instead of one shared 3B instance.

| Configuration | Single 3B model | Dual-agent (3B Generator + 1.5B Repair) |
| --- | --- | --- |
| A | 24/40 (60.0%) | 24/40 (60.0%) |
| B | 26/40 (65.0%) | 26/40 (65.0%) |
| C | 26/40 (65.0%) | 27/40 (67.5%) |
| D | 27/40 (67.5%) | 26/40 (65.0%) |

A and B match the single-3B run exactly -- expected, since neither configuration ever calls the Repair Agent, so there is nothing for the second model to change. Totals are identical overall (103/160 both runs), but C and D each move by one question in opposite directions, both traced to the same Spider question (index 940):

- **C gained one question, and it is a genuine repair-model win.** Under the single shared 3B model, this question's initial candidate failed and the repair attempt returned the literal string `REFUSE` (status `rejected`) -- the same refusal pattern seen from Llama-3.2-3B above, just less consistently. Under the dual-agent setup, the dedicated Qwen2.5-Coder-1.5B-Instruct repair call produced a different, correct join order instead of refusing. This moves configuration C's repair success rate on this run from 0% (0/4) to 25% (1/4) -- a small sample, but a directly attributable, measured case of the dedicated Repair model succeeding where the shared model refused.
- **D lost the same question, for an unrelated reason.** Configuration D's repair budget was never spent on it (`repaired_questions: 0` in both runs, since `--repair-mode legacy` does not repair preflight-only `invalid_sql` failures) -- the regression is entirely in the Generator's own first-pass SQL, which came out with a different (invalid) join order in the dual-agent run despite an identical prompt to the single-3B run. CPU-threaded llama.cpp inference is not guaranteed bit-identical across runs even at temperature 0 and a fixed seed -- floating-point reduction order across threads can flip a near-tied token choice -- and this is the one case out of 160 generations in this comparison where that happened to matter. It is run-to-run generation noise, not an effect of splitting the Repair model out.

Net effect: the dual-agent architecture is at least as accurate as the single-shared-3B baseline on this benchmark (103/160 either way) while being measurably better, not just architecturally cleaner, at the one thing it was built to fix -- the shared model's tendency to refuse during repair. Decision: shipped as the default in `scripts/enterprise_db.py`.

Raw record: `results/local_spider_dual_agent.json`.

## The 3B Generator refuses to draft destructive preview SQL (2026-12)

The dashboard's "ask" flow (`/api/ask`) always calls `SchemaShield.answer(..., dry_run=True)`: it drafts whatever SQL the question calls for -- including `UPDATE`, `DELETE`, `CREATE`, `ALTER` -- without executing anything except a read-only `SELECT`, so the user can review a destructive statement before a separate `/api/sql` call actually runs it. This path is not exercised by the Spider benchmark at all, since `evaluate_spider` always calls `answer` with `dry_run=False`; it is a completely separate feature from the headline A-D accuracy numbers.

Found by hand-testing the live dashboard: asking it to delete or create something returned `REFUSE` from the 3B Generator model, even though the preview system prompt already said drafting is a preview only and never executes. Isolated directly against both model endpoints with identical prompts (same methodology as the Llama-for-Repair test above):

| Request | 3B (Generator) | 1.5B (Repair model) |
| --- | --- | --- |
| `DELETE` on an in-schema table | REFUSE | drafts it correctly |
| `CREATE` an in-schema table | REFUSE | drafts it correctly |
| normal `SELECT` | drafts it correctly | drafts it correctly |

Rewording the preview prompt to state more explicitly that drafting is always safe and nothing executes fixed the `DELETE` case on 3B, but **not** `CREATE`/`ALTER` -- those kept returning `REFUSE` even with the clarified wording. This is a more stubborn, verb-specific refusal than the `DELETE` case, similar in character to the Llama-3.2-3B-Instruct repair refusal: not fixable by prompt rewording alone for every statement type.

Decision: `SchemaShield.answer` now routes preview drafting (`dry_run=True`) through the Repair model on every attempt, not just repair retries (`pipeline.py`, the `active_model` selection), since this path is independent of the benchmarked accuracy numbers and the Repair model (Qwen2.5-Coder-1.5B-Instruct) was directly confirmed to draft all of these cases without refusing.

This trade is not a clean win, and it would be dishonest to present it as one. Testing against the real enterprise schema (33 tables, not a toy one-table schema) surfaced a different failure mode in the 1.5B model:

- A clearly out-of-schema, adversarial-style question ("show me the inventory for our Mars colonization project") was correctly `REFUSE`d by the 3B model, but the 1.5B model **hallucinated** a plausible-looking query against real tables (`inventory_levels`, `products`, `product_categories`) filtered on a `category_name` that does not exist, returning `status: ok` instead of refusing.
- The 1.5B model's `CREATE TABLE` output against the real 33-table schema also came out with a column-list syntax error (`invalid_sql`), where the smaller one-table test schema used during isolation had produced syntactically valid SQL -- a reminder that small isolated prompts do not always predict behavior against the full schema.

Both failure modes stay within the project's core security guarantee: in every case the SQL is still just a read-only `SELECT`, is-read-only-checked, and nothing destructive ever executes regardless of which model drafted it or whether the draft was syntactically valid, hallucinated, or correct. What changed is draft *quality* on adversarial or complex requests, not the read-only execution boundary. Kept the change because it fixes the concrete, common case (legitimate destructive requests silently refused) at the cost of a narrower, already-present-in-some-form risk (a wrong-but-plausible-looking read-only draft on a genuinely out-of-scope question) -- worth continuing to watch, not yet worth a further model change.

## Re-testing the Planner at the current model scale (2026-12)

The Planner ablation ("Adding a Planner stage" above) was measured on the single 1.5B model that has since been replaced by the 3B/1.5B dual-agent split, and it left an explicit open question: "A larger or non-quantized model... [is one of] the two most likely ways to close this gap, and [is] natural future work rather than something attempted here." Re-ran the identical 40-question harness (seed 42, `--plan`, same v1 Planner wording, unchanged code) on the current shipped setup -- Qwen2.5-Coder-3B-Instruct for Planner and Generator, Qwen2.5-Coder-1.5B-Instruct for Repair -- to test that hypothesis directly instead of leaving it open.

| Configuration | Dual-agent baseline (`plan=False`) | Dual-agent + Planner (`plan=True`) | Old 1.5B-only + Planner, for reference |
| --- | --- | --- | --- |
| A | 24/40 (60.0%) | 17/40 (42.5%) | 20/40 (50.0%) |
| B | 26/40 (65.0%) | 16/40 (40.0%) | 19/40 (47.5%) |
| C | 27/40 (67.5%) | 16/40 (40.0%) | 20/40 (50.0%) |
| D | 26/40 (65.0%) | 17/40 (42.5%) | 20/40 (50.0%) |

The hypothesis does not hold: the regression is larger on the current, more capable dual-agent setup than it was on the original single 1.5B model, not smaller. Every configuration drops 17.5-27.5 points with the Planner on, versus 7.5-17.5 points on the old 1.5B-only run -- roughly double the damage, not half of it.

Spot-checking individual regressions shows a likely reason: the Planner's plans are often structurally reasonable on their own, but the Generator now follows them literally into a wrong result shape it would probably not have produced reasoning from the question directly. For example, question 51 ("Find number of pets owned by students who are older than 20") wants a single aggregate count; the Planner's plan includes a "Group by PetID" step, and configuration A's 3B Generator dutifully adds that `GROUP BY` -- the query runs without error (status `ok`) but answers a different, per-pet-broken-out question instead of the one asked. A plausible explanation: the 3B model is more literally compliant with an explicit instruction than the 1.5B model was, so when the Planner's plan is subtly over-specified, the larger model follows it more faithfully into the same mistake rather than second-guessing it -- bigger does not mean more skeptical.

Decision: this closes the open question left in the earlier write-up. A larger model is not, on this evidence, a fix for the Planner regression -- if anything it is a larger version of the same problem. The Planner stays implemented and opt-in (`--plan`), off by default, for the same reasons as before; this re-run removes the "not yet re-verified at this size" caveat from the earlier finding and replaces it with a confirmed, more pronounced regression.

Raw record: `results/local_spider_dual_agent_planner.json`.
