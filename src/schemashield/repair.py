"""Repair prompt construction and schema hints."""
import re

from sqlglot import exp

from .contracts import DatabaseBackend, Schema
from .errors import BackendError, DatabaseQueryError, ExecutionLimit, InvalidSQL, QueryRejected
from .retrieval import schema_text

REPAIR_PROMPT = (
    "Rebuild the query from the original question and schema as one read-only {dialect} SELECT. "
    "The previous SQL is a failed draft. Replace its invalid identifiers using the reported "
    "column locations and the foreign keys in the schema. Verify the requested columns, filters, "
    "and joins against the question. For ordinary text labels, compare case-insensitively unless "
    "exact case is requested. Return only SQL. If the original question asks to modify data "
    "or schema, return REFUSE."
)

REPAIR_MODES = ("legacy", "guided")


def repair_context(question: str, previous_sql: str, error: str, schema: Schema, selected: list[str]) -> dict:
    # The engines report missing and ambiguous columns in different formats.
    diagnostic = re.search(
        r'(?:no such column:|ambiguous column name:|column)\s+"?([\w.]+)"?', error, re.IGNORECASE
    )
    name = diagnostic[1].rsplit(".", 1)[-1].casefold() if diagnostic else ""
    locations = [
        (table_name, column)
        for table_name, table in schema.items()
        for column in table.columns
        if column.casefold() == name
    ]
    names = list(dict.fromkeys([*selected, *(table for table, _ in locations)]))
    return {
        "question": question,
        "schema": schema_text(schema, names),
        "previous_sql": previous_sql,
        "execution_error": error,
        "reported_column_locations": [f"{table}.{column}" for table, column in locations],
    }


TEXTUAL_TYPE_HINTS = ("char", "text", "string", "clob")


def ground_empty_result(backend: DatabaseBackend, query: exp.Query, schema: Schema) -> str:
    """Sample real column values when a query ran clean but returned nothing.

    Catches the common case where a model-generated literal differs from the data only
    in case (e.g. 'Delivered' vs 'delivered') -- without another model call. Deliberately
    narrow: single-table queries only, and silent unless a confident case-insensitive
    match is found, to avoid false confidence on genuinely empty results.
    """
    tables = {table.name for table in query.find_all(exp.Table)}
    if len(tables) != 1:
        return ""
    table_name = {name.casefold(): name for name in schema}.get(next(iter(tables)).casefold())
    if table_name is None:
        return ""
    columns = schema[table_name].columns
    column_by_casefold = {name.casefold(): name for name in columns}
    for node in query.find_all(exp.EQ):
        for column_side, literal_side in ((node.left, node.right), (node.right, node.left)):
            if not (isinstance(column_side, exp.Column) and isinstance(literal_side, exp.Literal) and literal_side.is_string):
                continue
            column_name = column_by_casefold.get(column_side.name.casefold())
            if column_name is None or not any(hint in columns[column_name].lower() for hint in TEXTUAL_TYPE_HINTS):
                continue
            literal_value = literal_side.this
            lookup = exp.select(exp.column(column_name)).distinct().from_(
                exp.Table(this=exp.to_identifier(table_name, quoted=True))
            ).limit(20)
            try:
                sample = backend.execute(lookup, lookup.sql(dialect=backend.dialect), schema, preflight=False)
            except (BackendError, DatabaseQueryError, ExecutionLimit, InvalidSQL, QueryRejected):
                return ""
            values = {row[0] for row in sample if isinstance(row[0], str)}
            if literal_value in values:
                return ""
            match = next((value for value in values if value.casefold() == literal_value.casefold()), None)
            return f"No rows matched {column_name} = '{literal_value}', but '{match}' exists (case differs)." if match else ""
    return ""
