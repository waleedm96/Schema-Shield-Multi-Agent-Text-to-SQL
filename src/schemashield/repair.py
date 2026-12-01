"""Repair prompt construction and schema hints."""
import re

from .contracts import Schema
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
