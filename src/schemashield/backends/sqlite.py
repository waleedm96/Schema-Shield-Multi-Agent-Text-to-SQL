"""Read-only SQLite adapter with engine-backed validation."""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from sqlglot import exp

from ..contracts import Rows, Schema, Table
from ..errors import DatabaseQueryError, ExecutionLimit, InvalidSQL, QueryRejected, SchemaResolutionError


def connect_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def load_schema(path: Path) -> Schema:
    with closing(connect_read_only(path)) as db:
        tables = db.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' "
            "AND name NOT GLOB 'sqlite_*' ORDER BY name"
        )
        schema = {}
        for (name,) in tables:
            columns = db.execute("SELECT name, type FROM pragma_table_info(?)", (name,))
            keys = db.execute('SELECT "from", "table", "to" FROM pragma_foreign_key_list(?)', (name,))
            schema[name] = Table(
                {column: kind or "TEXT" for column, kind in columns},
                tuple((column, target, target_column or "<primary key>") for column, target, target_column in keys),
            )
        return schema


READ_FUNCTIONS = frozenset("""
abs avg cast char coalesce concat concat_ws count date datetime dense_rank first_value
floor format glob group_concat hex if ifnull iif instr julianday lag last_value lead length
like lower ltrim max min mod nth_value ntile nullif percent_rank printf rank replace
round row_number rtrim sign strftime substr substring sum time total trim typeof unicode
unixepoch upper
""".split())


def execute_read_query(
    path: Path, sql: str, schema: Schema, *, preflight: bool = False, dry_run: bool = False,
    timeout: float = 3.0, max_rows: int = 10_000,
) -> Rows:
    allowed_tables = {name.casefold() for name in schema}
    deadline = time.monotonic() + timeout
    denied = False

    def authorize(action, first, second, database, _source):
        nonlocal denied
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and database in ("main", None) and (first or "").casefold() in allowed_tables:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (second or "").casefold() in READ_FUNCTIONS:
            return sqlite3.SQLITE_OK
        denied = True
        return sqlite3.SQLITE_DENY

    with closing(connect_read_only(path)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.set_authorizer(authorize)
        db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        preparing = preflight or dry_run
        try:
            if preparing:
                # Resolve names using SQLite's own rules, including its legacy quoted strings.
                # EXPLAIN compiles the statement without running the query.
                db.execute("EXPLAIN " + sql).close()
                preparing = False
            if dry_run:
                return []
            rows = db.execute(sql).fetchmany(max_rows + 1)
        except sqlite3.Error as exc:
            if denied or getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY:
                raise QueryRejected("SQLite execution policy denied the query.") from exc
            if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
                raise ExecutionLimit("The query exceeded the time limit.") from exc
            if preparing and getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_ERROR:
                prefixes = ("no such column:", "no such table:", "ambiguous column name:", "misuse of aggregate")
                if str(exc).lower().startswith(prefixes):
                    raise SchemaResolutionError(str(exc)) from exc
                raise InvalidSQL(str(exc)) from exc
            raise
        if len(rows) > max_rows:
            raise ExecutionLimit("The query exceeded the row limit.")
        return rows


@dataclass(frozen=True)
class SQLiteBackend:
    path: Path
    dialect = "sqlite"
    prompt_dialect = "SQLite"

    def load_schema(self) -> Schema:
        return load_schema(self.path)

    def execute(self, _query: exp.Query, sql_text: str, schema: Schema, *, preflight: bool, dry_run: bool = False) -> Rows:
        try:
            return execute_read_query(self.path, sql_text, schema, preflight=preflight, dry_run=dry_run)
        except sqlite3.OperationalError as exc:
            raise DatabaseQueryError(str(exc)) from exc
