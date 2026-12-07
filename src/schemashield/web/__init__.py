"""Flask workbench for the local PostgreSQL dataset."""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

import psycopg
from flask import Flask, abort, jsonify, render_template, request
from sqlglot import exp

from ..backends.postgres import PostgresBackend
from ..errors import BackendError, DatabaseQueryError, ExecutionLimit, InvalidSQL, QueryRejected
from ..pipeline import SchemaShield
from ..repair import ground_empty_result
from ..sql_policy import parse_read_query
from .audit import AuditLog
from .catalog import data_dictionary, table_preview
from .discovery import catalog_intent, catalog_result, catalog_sql_note

REPORTS = {
    "regional_revenue": ("Regional revenue", "Top two product categories by delivered net sales in each region, 2025."),
    "receivables": ("Overdue receivables", "Open invoice balances by customer segment at the start of 2026."),
    "supplier_performance": ("Supplier performance", "Late receipts and unit fill rates by supplier, 2025."),
    "returns_by_category": ("Returns by category", "Categories with the highest refunded unit rates, 2025 deliveries."),
    "support_sla": ("Support SLA", "Resolution times and SLA breaches by segment, topic, and priority, 2025."),
}
EXAMPLES = (
    ("Describe carriers", "Describe the carriers table"),
    ("Delivered orders by channel",
     "Count delivered orders per sales channel. Use sales_orders o JOIN sales_channels c ON o.channel_id = "
     "c.channel_id. Filter o.order_status = 'delivered'. Select only c.channel_name and COUNT(*). "
     "Group and sort by c.channel_name."),
    ("Order count", "How many sales orders are there?"),
    ("Warehouse count", "How many warehouses are in the warehouses table?"),
)
SQL_EXAMPLES = (
    ("List tables with SQL", "SELECT table_name FROM information_schema.tables WHERE table_schema = 'enterprise' ORDER BY table_name;"),
    ("Count carrier rows", "SELECT count(*) AS carrier_count FROM enterprise.carriers;"),
)
QUERY_FAILURES = {
    QueryRejected: "rejected", ExecutionLimit: "execution_limit",
    InvalidSQL: "invalid_sql", DatabaseQueryError: "execution_error",
}


def create_app(
    backend: PostgresBackend, pipeline: SchemaShield, report_directory: Path, audit_path: Path,
) -> Flask:
    app = Flask(__name__)
    app.config.update(TRUSTED_HOSTS=["127.0.0.1", "localhost"], MAX_CONTENT_LENGTH=16_384)
    audit = AuditLog(audit_path)

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.path.startswith("/api/") or request.endpoint == "logs":
            response.headers["Cache-Control"] = "no-store"
        return response

    def run_and_log(title: str, source: str, work, *, statement: str = ""):
        started_at = datetime.now(UTC)
        started = monotonic()
        outcome: dict[str, Any] = {
            "title": title if source != "sql" else "SQL query", "description": "", "sql": statement,
            "source": source, "status": "ok", "reason": "", "rows": None, "columns": (),
        }
        try:
            outcome.update(work())
        except tuple(QUERY_FAILURES) as exc:
            status = next(status for error, status in QUERY_FAILURES.items() if isinstance(exc, error))
            outcome.update(status=status, reason=str(exc))
        except (BackendError, psycopg.Error):
            app.logger.exception("Dashboard query could not reach PostgreSQL")
            outcome.update(status="database_error", reason="The PostgreSQL query could not complete.")
        outcome["elapsed_ms"] = round((monotonic() - started) * 1000)
        outcome["log_id"] = audit.record(title, source, outcome, started_at)
        return jsonify(outcome)

    def execute_sql(statement: str):
        def work():
            query = parse_read_query(statement, backend.dialect)
            schema = backend.load_schema()
            sql_backend = replace(backend, allow_catalog=True)
            rows = sql_backend.execute(query, statement, schema, preflight=True, on_overflow="truncate")
            note = catalog_sql_note(query, backend, schema)
            if rows.truncated:
                capped = "Showing the first 10,000 rows -- the full result is larger. Download the CSV for this capped set."
                note = f"{note} {capped}" if note else capped
            elif not rows:
                hint = ground_empty_result(sql_backend, query, schema)
                note = f"{note} {hint}" if note and hint else hint or note
            return {"rows": rows, "columns": rows.columns, "description": note}

        return run_and_log(statement, "sql", work, statement=statement)

    def looks_like_real_sql(statement: str) -> bool:
        # A leading "SELECT"/"WITH" isn't enough on its own -- plain English questions
        # ("Select all the customers") parse as syntactically valid but meaningless SQL.
        # Only treat typed text as a direct query once it has a FROM clause that resolves
        # to an actual readable table; otherwise let it fall through to the question path.
        try:
            query = parse_read_query(statement, backend.dialect)
        except (InvalidSQL, QueryRejected):
            return False
        if not query.find(exp.Table):
            return False
        try:
            replace(backend, allow_catalog=True).prepare_query(query, backend.load_schema())
        except (InvalidSQL, QueryRejected, BackendError):
            return False
        return True

    def saved_report(name: str) -> dict:
        if name not in REPORTS:
            abort(404)
        started = monotonic()
        title, description = REPORTS[name]
        statement = (report_directory / f"{name}.sql").read_text(encoding="utf-8")
        status, reason, rows = "ok", "", None
        try:
            query = parse_read_query(statement, backend.dialect)
            rows = backend.execute(query, statement, backend.load_schema(), preflight=True)
        except tuple(QUERY_FAILURES) as exc:
            status = next(status for error, status in QUERY_FAILURES.items() if isinstance(exc, error))
            reason = str(exc)
        except (BackendError, psycopg.Error):
            app.logger.exception("Saved report execution failed")
            status, reason = "database_error", "The PostgreSQL query could not complete."
        return {
            "title": title, "description": description, "report": name, "source": "report",
            "status": status, "reason": reason, "rows": rows, "columns": getattr(rows, "columns", ()),
            "sql": statement, "elapsed_ms": round((monotonic() - started) * 1000),
        }

    @app.get("/")
    def workspace():
        return render_template(
            "workspace.html", active="workspace",
            examples=EXAMPLES, sql_examples=SQL_EXAMPLES, result=None,
        )

    @app.get("/reports")
    def reports_page():
        return render_template("reports.html", active="reports", reports=REPORTS)

    @app.get("/schema")
    def schema_explorer():
        groups: dict[str, list] = {}
        notice = ""
        selected = None
        relationships = []
        sample = []
        count = 0
        try:
            tables, relationships = data_dictionary(backend)
            for table in tables.values():
                groups.setdefault(table["group"], []).append(table)
            selected = tables.get(request.args.get("table", "sales_orders"))
            if selected is None and tables:
                abort(404)
            if selected:
                count, sample = table_preview(backend, selected)
            else:
                notice = "The read-only login cannot see any tables in the selected schema."
        except (BackendError, psycopg.Error):
            app.logger.exception("Dashboard schema unavailable")
            notice = "PostgreSQL schema metadata is temporarily unavailable."
        return render_template(
            "schema.html", active="schema", groups=groups, selected=selected,
            relationships=relationships, sample=sample, row_count=count, notice=notice,
        )

    @app.get("/logs")
    def logs():
        status = request.args.get("status", "all")
        if status not in {"all", "ok", "issues"}:
            abort(400)
        return render_template("logs.html", active="logs", entries=audit.recent(status), status=status)

    @app.post("/api/ask")
    def ask():
        if not request.is_json:
            return jsonify(error="Submit the question as JSON."), 415
        payload = request.get_json(silent=True)
        question = payload.get("question") if isinstance(payload, dict) else None
        if isinstance(question, str) and re.match(r"^\s*(?:SELECT|WITH)\b", question, flags=re.I):
            if len(question.strip()) > 12_000:
                return jsonify(error="Enter at most 12,000 characters of SQL."), 400
            if looks_like_real_sql(question.strip()):
                return execute_sql(question.strip())
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 1600:
            return jsonify(error="Enter a question between 1 and 1,600 characters."), 400
        question = question.strip()
        intent = catalog_intent(question, getattr(backend, "schema_name", "enterprise"))
        if intent:
            return run_and_log(question, "catalog", lambda: catalog_result(backend, *intent))

        def work():
            # Generate and validate the SQL without running it; the client offers a
            # separate "Run this query" action that executes it via /api/sql.
            result = pipeline.answer(question, backend, dry_run=True)
            return {
                "status": result.status, "reason": result.reason, "sql": result.sql,
                "rows": result.rows, "columns": result.columns, "parsed": result.parsed,
                "is_read_only": result.is_read_only,
            }

        return run_and_log(question, "question", work)

    @app.post("/api/sql")
    def run_sql():
        if not request.is_json:
            return jsonify(error="Submit the SQL statement as JSON."), 415
        payload = request.get_json(silent=True)
        statement = payload.get("sql") if isinstance(payload, dict) else None
        if not isinstance(statement, str) or not 1 <= len(statement.strip()) <= 12_000:
            return jsonify(error="Enter a SQL statement between 1 and 12,000 characters."), 400
        return execute_sql(statement.strip())

    @app.post("/api/reports/<name>")
    def run_report(name):
        if not request.is_json:
            return jsonify(error="Submit the report request as JSON."), 415
        started_at = datetime.now(UTC)
        outcome = saved_report(name)
        outcome["log_id"] = audit.record(outcome["title"], "report", outcome, started_at)
        return jsonify(outcome)

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    # Retain logging via the WSGI server's configured handlers.
    app.logger.setLevel(logging.INFO)
    return app
