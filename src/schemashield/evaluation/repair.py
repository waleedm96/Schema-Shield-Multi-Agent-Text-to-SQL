"""Compare repair strategies on identical initial SQLite queries."""
from __future__ import annotations

import json
import random
import sqlite3
from pathlib import Path

from ..backends.sqlite import execute_read_query, load_schema
from ..contracts import Model
from ..errors import ExecutionLimit, InvalidSQL, ModelError, QueryRejected
from ..pipeline import SchemaShield
from ..sql_policy import parse_read_query
from .spider import compare_rows


def compare_repairs(
    model: Model, root: Path, baseline: dict, heldout_size: int, seed: int, *, initial_run: dict | None = None,
) -> dict:
    cases = json.loads((root / "dev.json").read_text(encoding="utf-8"))
    baseline_indices = set(baseline["sample_indices"])
    heldout_pool = [index for index in range(len(cases)) if index not in baseline_indices]
    heldout_indices = random.Random(seed).sample(heldout_pool, min(heldout_size, len(heldout_pool)))
    replay_heldout = {}
    if initial_run is not None:
        if initial_run["heldout_indices"] != heldout_indices:
            raise ValueError("The saved initial queries use a different held-out sample.")
        replay_heldout = {row["index"]: row for row in initial_run["records"] if row["split"] == "heldout"}
    saved_errors = {
        row["index"]: row["sql"] for row in baseline["records"]
        if row["config"] == "B" and row["status"] == "execution_error"
    }
    strategies = {"legacy_C": ("legacy", "C"), "guided_C": ("guided", "C"), "guided_D": ("guided", "D")}
    initial_generator = SchemaShield(model)
    records = []
    skipped = []
    schemas = {}
    for split, indices in (("baseline_errors", list(saved_errors)), ("heldout", heldout_indices)):
        for index in indices:
            case = cases[index]
            path = root / "database" / case["db_id"] / f"{case['db_id']}.sqlite"
            if path not in schemas:
                schemas[path] = load_schema(path)
            schema = schemas[path]
            try:
                reference = parse_read_query(case["query"])
                expected = execute_read_query(path, case["query"], schema)
            except (ExecutionLimit, InvalidSQL, QueryRejected, sqlite3.Error) as exc:
                skipped.append({"split": split, "index": index, "reason": str(exc)})
                continue
            ordered = reference.args.get("order") is not None
            if split == "heldout" and index in replay_heldout:
                initial = replay_heldout[index]
                starting_sql, initial_status = initial["initial_sql"], initial["initial_status"]
                initial_correct = initial["initial_correct"]
            elif split == "heldout":
                initial = initial_generator.answer(case["question"], path, "B", schema=schema)
                if initial.status == "model_error":
                    raise ModelError(f"Question {index}: {initial.reason}")
                starting_sql = initial.sql
                initial_status = initial.status
                initial_correct = initial.rows is not None and compare_rows(initial.rows, expected, ordered)
            else:
                starting_sql, initial_status, initial_correct = saved_errors[index], "execution_error", False
            record = {
                "split": split, "index": index, "database": case["db_id"],
                "question": case["question"], "initial_sql": starting_sql,
                "initial_status": initial_status, "initial_correct": initial_correct, "repairs": {},
            }
            if initial_status == "execution_error":
                for label, (mode, config) in strategies.items():
                    def replay(system, prompt, starting_sql=starting_sql):
                        return model(system, prompt) if "execution_error" in json.loads(prompt) else starting_sql

                    result = SchemaShield(replay, repair_mode=mode).answer(case["question"], path, config, schema=schema)
                    if result.status == "model_error":
                        raise ModelError(f"Question {index}, {label}: {result.reason}")
                    record["repairs"][label] = {
                        "sql": result.sql, "status": result.status, "reason": result.reason,
                        "attempted": bool(result.repair_attempts),
                        "trigger": result.first_repair_error,
                        "correct": result.rows is not None and compare_rows(result.rows, expected, ordered),
                    }
            records.append(record)
            print(f"{split} {index}: {initial_status}", flush=True)

    summary = {}
    for split in ("baseline_errors", "heldout"):
        group = [record for record in records if record["split"] == split]
        errors = [record for record in group if record["repairs"]]
        summary[split] = {
            "questions": len(group), "initial_correct": sum(record["initial_correct"] for record in group),
            "initial_execution_errors": len(errors),
            "strategies": {
                label: {
                    "attempted": sum(record["repairs"][label]["attempted"] for record in errors),
                    "recovered": sum(record["repairs"][label]["correct"] for record in errors),
                    "executed": sum(record["repairs"][label]["status"] == "ok" for record in errors),
                }
                for label in strategies
            },
        }
    return {
        "heldout_seed": seed, "heldout_indices": heldout_indices,
        "skipped_reference_queries": skipped, "summary": summary, "records": records,
    }
