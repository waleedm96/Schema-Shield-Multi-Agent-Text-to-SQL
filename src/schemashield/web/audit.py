"""Persistent execution history scoped to the dashboard."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


class AuditLog:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS executions (
                    id INTEGER PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_rows INTEGER,
                    elapsed_ms INTEGER NOT NULL,
                    sql TEXT NOT NULL,
                    reason TEXT NOT NULL
                )
            """)

    def record(self, title: str, source: str, outcome: dict, started_at: datetime) -> int | None:
        with closing(sqlite3.connect(self.path)) as db, db:
            cursor = db.execute(
                "INSERT INTO executions (started_at, title, source, status, result_rows, elapsed_ms, sql, reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    started_at.astimezone(UTC).isoformat(), title, source, outcome["status"],
                    len(outcome["rows"]) if outcome["rows"] is not None else None, outcome["elapsed_ms"],
                    outcome["sql"], outcome["reason"],
                ),
            )
            return cursor.lastrowid

    def recent(self, status: str) -> list[dict]:
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            condition = {"ok": " WHERE status = 'ok'", "issues": " WHERE status <> 'ok'"}.get(status, "")
            return [dict(row) for row in db.execute(
                "SELECT * FROM executions" + condition + " ORDER BY id DESC LIMIT 100"
            )]
