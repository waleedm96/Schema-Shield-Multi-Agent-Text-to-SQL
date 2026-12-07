"""Shared data structures and interfaces."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from sqlglot import exp


@dataclass(frozen=True)
class Table:
    columns: dict[str, str]
    foreign_keys: tuple[tuple[str, str, str], ...]


Schema = dict[str, Table]
Model = Callable[[str, str], str]
Rows = list[tuple]


class RowSet(list[tuple]):
    """Result rows with column labels provided by the database driver."""

    def __init__(self, rows=(), columns: tuple[str, ...] = (), *, truncated: bool = False):
        super().__init__(rows)
        self.columns = columns
        self.truncated = truncated


class DatabaseBackend(Protocol):
    dialect: str
    prompt_dialect: str

    def load_schema(self) -> Schema: ...

    def execute(self, query: exp.Query, sql_text: str, schema: Schema, *, preflight: bool, dry_run: bool = False) -> Rows: ...


@dataclass
class Result:
    status: str = "model_error"
    sql: str = ""
    rows: Rows | None = None
    reason: str = ""
    retrieved_tables: list[str] = field(default_factory=list)
    model_calls: int = 0
    repair_attempts: int = 0
    first_repair_error: str = ""
    parsed: bool = False
    is_read_only: bool = True
    plan: str = ""
    elapsed_ms: float = 0.0
    hint: str = ""

    @property
    def columns(self) -> tuple[str, ...]:
        return self.rows.columns if isinstance(self.rows, RowSet) else ()
