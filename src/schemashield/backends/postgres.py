"""Read-only PostgreSQL backend for trusted, dedicated datasets."""

from dataclasses import dataclass

import psycopg
from psycopg import sql
from sqlglot import exp
from sqlglot.errors import ErrorLevel, OptimizeError, UnsupportedError
from sqlglot.optimizer.scope import traverse_scope

from ..contracts import RowSet, Schema, Table
from ..errors import BackendError, DatabaseQueryError, ExecutionLimit, InvalidSQL, QueryRejected, SchemaResolutionError

COLUMNS = """
SELECT c.relname, a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod)
FROM pg_catalog.pg_class AS c
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_attribute AS a ON a.attrelid = c.oid
WHERE n.nspname = %s AND c.relkind IN ('r', 'p')
  AND a.attnum > 0 AND NOT a.attisdropped
  AND pg_catalog.has_table_privilege(c.oid, 'SELECT')
ORDER BY c.relname, a.attnum
"""

FOREIGN_KEYS = """
SELECT c.relname, a.attname, target.relname, b.attname
FROM pg_catalog.pg_constraint AS f
JOIN pg_catalog.pg_class AS c ON c.oid = f.conrelid
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_class AS target ON target.oid = f.confrelid
JOIN LATERAL pg_catalog.generate_subscripts(f.conkey, 1) AS k(i) ON true
JOIN pg_catalog.pg_attribute AS a ON a.attrelid = c.oid AND a.attnum = f.conkey[k.i]
JOIN pg_catalog.pg_attribute AS b ON b.attrelid = target.oid AND b.attnum = f.confkey[k.i]
WHERE n.nspname = %s AND target.relnamespace = n.oid AND f.contype = 'f'
  AND pg_catalog.has_table_privilege(c.oid, 'SELECT')
  AND pg_catalog.has_table_privilege(target.oid, 'SELECT')
ORDER BY c.relname, f.conname, k.i
"""

READ_FUNCTIONS = frozenset("""
abs array_agg avg cast case ceil ceiling char_length coalesce concat concat_ws count
current_date current_timestamp date_part date_trunc dense_rank extract first_value
floor greatest if lag last_value lead least left length lower ltrim max min mod
nth_value ntile nullif percent_rank rank regexp_replace replace right round row_number
rtrim split_part stddev stddev_pop stddev_samp string_agg strpos substring sum
to_char trim trunc upper var_pop var_samp variance
""".split())

CATALOG_FIELDS = {
    "tables": ("table_catalog", "table_schema", "table_name", "table_type"),
    "columns": (
        "table_catalog", "table_schema", "table_name", "column_name", "ordinal_position",
        "column_default", "is_nullable", "data_type", "character_maximum_length",
        "numeric_precision", "numeric_scale", "is_identity", "is_generated",
    ),
}


def identifier_name(identifier: exp.Identifier | None) -> str:
    if not identifier:
        return ""
    return identifier.name if identifier.quoted else identifier.name.lower()


@dataclass(frozen=True)
class PostgresBackend:
    dsn: str
    schema_name: str
    allow_catalog: bool = False
    dialect = "postgres"
    prompt_dialect = "PostgreSQL"

    def connect(self):
        db = psycopg.connect(self.dsn, connect_timeout=5)
        db.read_only = True
        return db

    def load_schema(self) -> Schema:
        try:
            with self.connect() as db:
                db.execute("SET LOCAL statement_timeout = '3s'")
                columns: dict[str, dict[str, str]] = {}
                keys: dict[str, list[tuple[str, str, str]]] = {}
                for table, column, kind in db.execute(COLUMNS, (self.schema_name,)):
                    columns.setdefault(table, {})[column] = kind
                for table, column, target, target_column in db.execute(FOREIGN_KEYS, (self.schema_name,)):
                    keys.setdefault(table, []).append((column, target, target_column))
        except psycopg.Error as exc:
            raise BackendError("Could not read PostgreSQL schema metadata.") from exc
        if not columns:
            raise BackendError(f"No tables are readable in PostgreSQL schema {self.schema_name!r}.")
        return {name: Table(fields, tuple(keys.get(name, ()))) for name, fields in columns.items()}

    def prepare_query(self, query: exp.Query, schema: Schema) -> str:
        query = query.copy()
        if query.find(exp.Operator, exp.NextValueFor):
            raise QueryRejected("Explicit operators and sequence expressions are outside the query policy.")
        for datatype in query.find_all(exp.DataType):
            if datatype.this == exp.DataType.Type.USERDEFINED:
                raise QueryRejected("User-defined types are outside the query policy.")
        for function in query.find_all(exp.Func):
            # SQLGlot models these Boolean operators as Func nodes.
            if isinstance(function, (exp.And, exp.Or)):
                continue
            name = function.name if isinstance(function, exp.Anonymous) else function.sql_name()
            if name.lower() not in READ_FUNCTIONS or isinstance(function.parent, exp.Dot):
                raise QueryRejected("The PostgreSQL function is outside the read-only allowlist.")
        try:
            sources = [source for scope in traverse_scope(query) for _, source in scope.selected_sources.values()]
        except (OptimizeError, RecursionError) as exc:
            raise InvalidSQL("PostgreSQL query sources could not be resolved.") from exc
        for source in sources:
            if not isinstance(source, exp.Table):
                continue
            table = identifier_name(source.this) if isinstance(source.this, exp.Identifier) else ""
            namespace = identifier_name(source.args.get("db"))
            if self.allow_catalog and not source.catalog and namespace == "information_schema" and table in CATALOG_FIELDS:
                # A derived table applies the allowed schema and table list independently of the caller's filters.
                catalog = exp.select(*CATALOG_FIELDS[table]).from_(f"information_schema.{table}").where(
                    exp.column("table_schema").eq(exp.Literal.string(self.schema_name)),
                    exp.column("table_name").isin(*(exp.Literal.string(name) for name in schema)) if schema else exp.false(),
                )
                alias = source.args.get("alias") or exp.TableAlias(this=source.this.copy())
                source.replace(exp.Subquery(this=catalog, alias=alias.copy()))
                continue
            if source.catalog or namespace not in ("", self.schema_name) or table not in schema:
                raise QueryRejected("The query may only read listed tables in the selected PostgreSQL schema.")
            source.set("db", exp.to_identifier(self.schema_name, quoted=True))
        try:
            return query.sql(dialect=self.dialect, comments=False, unsupported_level=ErrorLevel.RAISE)
        except (UnsupportedError, RecursionError) as exc:
            raise InvalidSQL("PostgreSQL could not render the parsed query.") from exc

    def execute(
        self, query: exp.Query, _sql_text: str, schema: Schema, *, preflight: bool, dry_run: bool = False,
        on_overflow: str = "raise",
    ) -> RowSet:
        statement = self.prepare_query(query, schema)
        preparing = False
        try:
            with self.connect() as db:
                db.execute("SET LOCAL search_path TO pg_catalog")
                db.execute("SET LOCAL statement_timeout = '3s'")
                db.execute("SET LOCAL lock_timeout = '1s'")
                if preflight or dry_run:
                    preparing = True
                    db.execute(sql.SQL("EXPLAIN ") + sql.SQL(statement)).close()
                    preparing = False
                if dry_run:
                    return RowSet((), ())
                with db.cursor("schemashield_result") as cursor:
                    cursor.execute(statement)
                    rows = cursor.fetchmany(10_001)
                    columns = tuple(column.name for column in cursor.description or ())
                if len(rows) > 10_000:
                    if on_overflow == "truncate":
                        return RowSet(rows[:10_000], columns, truncated=True)
                    raise ExecutionLimit("The query exceeded the row limit.")
                return RowSet(rows, columns)
        except psycopg.Error as exc:
            state = exc.sqlstate or ""
            message = exc.diag.message_primary or "PostgreSQL did not return a query result."
            if state in {"42501", "25006"}:
                raise QueryRejected("PostgreSQL denied the read-only query.") from exc
            if state in {"57014", "55P03"}:
                raise ExecutionLimit("The query exceeded the PostgreSQL time budget.") from exc
            if preparing and state in {"42702", "42703", "42P01", "42803"}:
                raise SchemaResolutionError(message) from exc
            if preparing and state.startswith("42"):
                raise InvalidSQL(message) from exc
            if state.startswith(("22", "42")):
                raise DatabaseQueryError(message) from exc
            raise BackendError(message) from exc
