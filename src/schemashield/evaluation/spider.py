"""Run the four configurations on Spider's SQLite development split."""
from __future__ import annotations

import json
import random
import sqlite3
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from statistics import fmean

from ..backends.sqlite import execute_read_query, load_schema
from ..errors import ExecutionLimit, InvalidSQL, ModelError, QueryRejected
from ..pipeline import CONFIGS, SchemaShield
from ..sql_policy import parse_read_query


def compare_rows(predicted, expected, ordered: bool) -> bool:
    return predicted == expected if ordered else Counter(predicted) == Counter(expected)


def evaluate_spider(pipeline: SchemaShield, root: Path, limit: int, seed: int, *, plan: bool = False) -> dict:
    cases = json.loads((root / "dev.json").read_text(encoding="utf-8"))
    sample = random.Random(seed).sample(range(len(cases)), min(limit, len(cases)))
    databases = {}
    records = []
    skipped = []
    for index in sample:
        case = cases[index]
        database = case["db_id"]
        if database not in databases:
            path = root / "database" / database / f"{database}.sqlite"
            databases[database] = (path, load_schema(path))
        path, schema = databases[database]
        try:
            reference = parse_read_query(case["query"])
            expected = execute_read_query(path, case["query"], schema)
        except (InvalidSQL, QueryRejected, ExecutionLimit, sqlite3.Error) as exc:
            skipped.append({"index": index, "database": database, "reason": str(exc)})
            continue

        for config in CONFIGS:
            result = pipeline.answer(case["question"], path, config, schema=schema, plan=plan)
            if result.status == "model_error":
                raise ModelError(f"Spider question {index}, configuration {config}: {result.reason}")
            correct = result.rows is not None and compare_rows(
                result.rows, expected, ordered=reference.args.get("order") is not None
            )
            record = asdict(result)
            record.pop("rows")
            records.append({
                "index": index,
                "database": database,
                "question": case["question"],
                "reference_sql": case["query"],
                "config": config,
                "correct": correct,
                **record,
            })

    return {
        "seed": seed,
        "sample_indices": sample,
        "skipped_reference_queries": skipped,
        "summary": summarize(records),
        "records": records,
    }


def summarize(records: list[dict]) -> dict:
    summary = {}
    for config in CONFIGS:
        group = [item for item in records if item["config"] == config]
        if not group:
            continue
        repaired = [item for item in group if item["repair_attempts"]]
        summary[config] = {
            "questions": len(group),
            "execution_accuracy": fmean(item["correct"] for item in group),
            "sql_parse_rate": fmean(item["parsed"] for item in group),
            "status_counts": dict(Counter(item["status"] for item in group)),
            "repaired_questions": len(repaired),
            "repair_success_rate": fmean(item["correct"] for item in repaired) if repaired else None,
            "mean_latency_ms": round(fmean(item["elapsed_ms"] for item in group), 2),
            "mean_model_calls": fmean(item["model_calls"] for item in group),
        }
    return summary
