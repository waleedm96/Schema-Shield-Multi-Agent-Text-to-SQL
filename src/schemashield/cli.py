"""Command-line entry point for SchemaShield."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile

from .backends.sqlite import SQLiteBackend
from .contracts import DatabaseBackend
from .errors import BackendError, ModelError
from .evaluation.repair import compare_repairs
from .evaluation.spider import evaluate_spider
from .models import hosted_model
from .pipeline import CONFIGS, SchemaShield
from .repair import REPAIR_MODES
from .retrieval import SchemaRetriever


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            json.dump(report, output, indent=2)
            output.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def ask_questions(
    pipeline: SchemaShield, database: DatabaseBackend, question: str | None, config: str, *, plan: bool = False,
) -> int:
    schema = database.load_schema()

    def show(text: str) -> bool:
        result = pipeline.answer(text, database, config, schema=schema, plan=plan)
        print(json.dumps(asdict(result), indent=2, default=str, ensure_ascii=True))
        return result.status != "model_error"

    if question is not None:
        return int(not show(question))
    while question := input("Question (blank to finish): ").strip():
        show(question)
    return 0


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="schemashield", description="Translate questions into read-only SQL and evaluate the results.",
    )
    parser.add_argument("--version", action="version", version=version("schemashield"))
    parser.add_argument("--base-url", default=os.getenv("SCHEMASHIELD_BASE_URL"))
    parser.add_argument("--model", default=os.getenv("SCHEMASHIELD_MODEL"))
    parser.add_argument("--repair-base-url", default=os.getenv("SCHEMASHIELD_REPAIR_BASE_URL"))
    parser.add_argument("--repair-model", default=os.getenv("SCHEMASHIELD_REPAIR_MODEL"))
    parser.add_argument("--embedding-model", help="Optional Sentence Transformers model name")
    parser.add_argument("--repair-mode", choices=REPAIR_MODES, default="legacy")
    parser.add_argument(
        "--plan", action="store_true",
        help="Add a Planner call before generation (see docs/evaluation.md; off by default, it costs accuracy "
        "at small model scales)",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    ask = commands.add_parser("ask", help="Query an SQLite database")
    ask.add_argument("database", type=Path)
    ask.add_argument("question", nargs="?")
    ask.add_argument("--config", choices=CONFIGS, default="D")

    postgres = commands.add_parser("ask-postgres", help="Query a PostgreSQL schema through a read-only login")
    postgres.add_argument("question", nargs="?")
    postgres.add_argument("--schema", default="schemashield_demo")
    postgres.add_argument("--config", choices=CONFIGS, default="D")

    spider = commands.add_parser("spider", help="Evaluate the four configurations on Spider")
    spider.add_argument("directory", type=Path)
    spider.add_argument("--limit", type=int, default=40)
    spider.add_argument("--seed", type=int, default=42)
    spider.add_argument("--output", type=Path, default=Path("results/local_spider.json"))

    repair = commands.add_parser("repair", help="Compare repair strategies on shared starting SQL")
    repair.add_argument("--spider", type=Path, default=Path("data/spider"))
    repair.add_argument("--baseline", type=Path, default=Path("results/spider.json"))
    repair.add_argument("--replay-heldout", type=Path)
    repair.add_argument("--output", type=Path, default=Path("results/local_repair.json"))
    repair.add_argument("--heldout-size", type=int, default=24)
    repair.add_argument("--seed", type=int, default=43)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    if not args.base_url or not args.model:
        parser.error("Set SCHEMASHIELD_BASE_URL and SCHEMASHIELD_MODEL or pass --base-url and --model.")
    if args.command == "spider" and args.limit < 1:
        parser.error("--limit must be positive.")
    if args.command == "repair" and args.heldout_size < 1:
        parser.error("--heldout-size must be positive.")

    model = hosted_model(args.base_url, args.model, os.getenv("SCHEMASHIELD_API_KEY"))
    repair_model = (
        hosted_model(args.repair_base_url, args.repair_model, os.getenv("SCHEMASHIELD_API_KEY"))
        if args.repair_base_url and args.repair_model else None
    )
    try:
        if args.command == "repair":
            initial = read_json(args.replay_heldout) if args.replay_heldout else None
            report = compare_repairs(
                model, args.spider, read_json(args.baseline), args.heldout_size, args.seed, initial_run=initial,
            )
            report.update(baseline=str(args.baseline), replayed_from=str(args.replay_heldout) if initial else None)
        else:
            pipeline = SchemaShield(
                model, SchemaRetriever(args.embedding_model), repair_mode=args.repair_mode, repair_model=repair_model,
            )
            if args.command == "ask":
                return ask_questions(pipeline, SQLiteBackend(args.database), args.question, args.config, plan=args.plan)
            if args.command == "ask-postgres":
                dsn = os.getenv("SCHEMASHIELD_PG_DSN")
                if not dsn:
                    parser.error("Set SCHEMASHIELD_PG_DSN to the read-only PostgreSQL connection string.")
                try:
                    from .backends.postgres import PostgresBackend
                except ModuleNotFoundError as exc:
                    if exc.name != "psycopg":
                        raise
                    raise BackendError("Install the PostgreSQL dependencies with pip install 'schemashield[postgres]'.") from exc
                return ask_questions(pipeline, PostgresBackend(dsn, args.schema), args.question, args.config, plan=args.plan)
            report = evaluate_spider(pipeline, args.directory, args.limit, args.seed, plan=args.plan)
            report.update(embedding_model=args.embedding_model, repair_mode=args.repair_mode, plan=args.plan)

        report["model"] = args.model
        report["repair_model"] = args.repair_model if repair_model else args.model
        write_report(args.output, report)
        print(json.dumps(report["summary"], indent=2))
        print(f"Skipped reference queries: {len(report['skipped_reference_queries'])}")
        print(f"Saved {args.output}")
        return int(not report["records"])
    except (BackendError, ImportError, ModelError, OSError, ValueError, sqlite3.Error) as exc:
        print(f"SchemaShield: {exc}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        return 0
