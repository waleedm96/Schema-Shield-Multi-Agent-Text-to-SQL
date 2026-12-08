# Recorded evaluation data

| File | Contents |
| --- | --- |
| [spider.json](spider.json) | Original 40-question benchmark with 160 configuration outcomes |
| [repair_first_pass.json](repair_first_pass.json) | First guided prompt comparison on six original errors and a separate 24-question sample |
| [repair_revised.json](repair_revised.json) | Revised prompt replay using the same saved initial queries |
| [local_spider_planner.json](local_spider_planner.json) | 40-question re-run after adding the Planner stage, v1 prompt wording |
| [local_spider_planner_v2.json](local_spider_planner_v2.json) | Same re-run with a schema-grounded Planner prompt and a "verify against schema" Generator instruction |
| [local_spider_3b.json](local_spider_3b.json) | 40-question re-run on Qwen2.5-Coder-3B-Instruct, one shared model for Generator and Repair |
| [local_spider_dual_agent.json](local_spider_dual_agent.json) | Same re-run split across two models: Qwen2.5-Coder-3B-Instruct for Generator/Planner, Qwen2.5-Coder-1.5B-Instruct for Repair |
| [local_spider_dual_agent_planner.json](local_spider_dual_agent_planner.json) | Planner re-tested on the dual-agent setup above (`--plan`), to check whether a larger model closes the earlier 1.5B-only Planner regression |

The [Word report](../docs/reports/SchemaShield_Benchmark_Results.docx) contains the analysis of the original benchmark; the Planner ablation is written up in [docs/evaluation.md](../docs/evaluation.md#adding-a-planner-stage-2026-12). Use a distinct output filename when reproducing a run locally.
