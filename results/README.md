# Recorded evaluation data

| File | Contents |
| --- | --- |
| [spider.json](spider.json) | Original 40-question benchmark with 160 configuration outcomes |
| [repair_first_pass.json](repair_first_pass.json) | First guided prompt comparison on six original errors and a separate 24-question sample |
| [repair_revised.json](repair_revised.json) | Revised prompt replay using the same saved initial queries |
| [local_spider_planner.json](local_spider_planner.json) | 40-question re-run after adding the Planner stage, v1 prompt wording |
| [local_spider_planner_v2.json](local_spider_planner_v2.json) | Same re-run with a schema-grounded Planner prompt and a "verify against schema" Generator instruction |

The [Word report](../docs/reports/SchemaShield_Benchmark_Results.docx) contains the analysis of the original benchmark; the Planner ablation is written up in [docs/evaluation.md](../docs/evaluation.md#adding-a-planner-stage-2026-12). Use a distinct output filename when reproducing a run locally.
