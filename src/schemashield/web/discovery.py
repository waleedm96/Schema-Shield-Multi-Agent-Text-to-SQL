"""Deterministic table discovery for employees using the question box."""

from __future__ import annotations

import re

from sqlglot import exp

from ..backends.postgres import PostgresBackend
from ..errors import QueryRejected
from .catalog import data_dictionary

TABLE = r"(?P<table>[a-z0-9_][a-z0-9_ .-]*)"
LEAD = r"(?:list|ist|show|display|give me|tell me|i want(?: to know)?|i need(?: to know)?|i would like(?: to know)?)"
WH_LEAD = r"(?:what|which) (?:is |are )?(?:the )?"
FILLER = r"(?:please |all |every )?(?:the )?"
CATALOG_PATTERNS = {
    "list": rf"{LEAD} (?:me )?(?:all )?(?:the )?(?:database )?tables"
            rf"|(?:what|which) tables (?:are(?: available| there)?|exist)",
    "count": r"(?:how many (?:database )?tables(?: are(?: there)?| exist)?|count (?:the )?(?:database )?tables)",
    "columns": rf"(?:describe {FILLER}|{LEAD} (?:me )?{FILLER}(?:columns|fields)(?: names?)? "
               rf"(?:for|in|of|from) {FILLER}|{WH_LEAD}(?:columns|fields)(?: names?)? "
               rf"(?:are in|does|for|in|of) {FILLER}){TABLE}",
    "primary_key": rf"(?:{LEAD} (?:me )?{FILLER}(?:primary keys?|pks?)(?: names?)? (?:for|in|of) {FILLER}"
                   rf"|{WH_LEAD}(?:primary keys?|pks?)(?: names?)? (?:for|in|of) {FILLER}){TABLE}",
    "keys": rf"(?:{LEAD} (?:me )?{FILLER}(?:relationships|keys|foreign keys?|fks?)(?: names?)? "
            rf"(?:for|in|of) {FILLER}|{WH_LEAD}(?:relationships|keys|foreign keys?|fks?)(?: names?)? "
            rf"(?:for|in|of) {FILLER}){TABLE}",
    "row_count": rf"(?:how many (?:rows|records) (?:are )?(?:there )?(?:in|does) |"
                 rf"count (?:the )?(?:rows|records) in ){FILLER}{TABLE}",
}


def catalog_intent(question: str, schema_name: str) -> tuple[str, str | None] | None:
    text = " ".join(question.casefold().translate(str.maketrans("", "", "\"'`")).split()).strip("?.! ")
    text = re.sub(r"^(?:please |can you |could you )| please$", "", text)
    inventory = re.sub(
        rf" in (?:{re.escape(schema_name.casefold())}(?: schema)?|the {re.escape(schema_name.casefold())}(?: schema)?|"
        rf"(?:this|the) (?:database|schema))$",
        "", text,
    )
    for action, pattern in CATALOG_PATTERNS.items():
        match = re.fullmatch(pattern, inventory if action in {"list", "count"} else text)
        if match:
            name = match.groupdict().get("table")
            if name:
                if re.search(r" (?:by|and|where|with) ", name):
                    continue
                name = re.sub(r"^(?:the |a |an |tables? )+", "", name)
                name = re.sub(r" (?:tables?|have|has)$", "", name).replace(" ", "_")
                prefix = schema_name.casefold() + "."
                if name.startswith(prefix):
                    name = name[len(prefix):]
            return action, name
    return None


def catalog_result(backend: PostgresBackend, action: str, table_name: str | None) -> dict:
    tables, relationships = data_dictionary(backend)
    data = {"title": "Database tables", "description": "Live catalog of readable PostgreSQL tables.", "sql": ""}
    if action == "list":
        return dict(data, columns=["table_name", "business_area", "description", "column_count"], rows=[
            (name, table["group"], table["description"], len(table["columns"]))
            for name, table in sorted(tables.items())
        ], list_tables=True)
    if action == "count":
        return dict(data, title="Table count", columns=["table_count"], rows=[(len(tables),)])
    if table_name is None:
        raise QueryRejected(f"Which table did you mean? Browse the table list in {backend.schema_name} first.")
    if table_name not in tables:
        guesses = sorted(name for name in tables if table_name in name or name in table_name)
        hint = f" Did you mean: {', '.join(guesses)}?" if guesses else ""
        raise QueryRejected(
            f"'{table_name}' is not a readable table in {backend.schema_name}.{hint} Browse the table list to find its name."
        )

    table = tables[table_name]
    data.update(title=table_name, description=table["description"], catalog_table=table_name)
    if action == "row_count":
        query = exp.select(exp.Count(this=exp.Star()).as_("row_count")).from_(
            exp.Table(this=exp.to_identifier(table_name, quoted=True))
        )
        statement = query.sql(dialect=backend.dialect)
        rows = backend.execute(query, statement, backend.load_schema(), preflight=True)
        return dict(data, title=f"Row count for {table_name}", sql=statement, columns=rows.columns, rows=rows)
    if action == "primary_key":
        pk_columns = [column["name"] for column in table["columns"] if column["primary_key"]]
        return dict(
            data, title=f"Primary key for {table_name}",
            columns=["primary_key_column(s)"],
            rows=[(", ".join(pk_columns),)] if pk_columns else [],
        )
    if action == "keys":
        outgoing = [
            ("Foreign key", ", ".join(rel["source_columns"]), rel["target_table"], ", ".join(rel["target_columns"]))
            for rel in relationships if rel["source_table"] == table_name
        ]
        incoming = [
            ("Referenced by", ", ".join(rel["target_columns"]), rel["source_table"], ", ".join(rel["source_columns"]))
            for rel in relationships if rel["target_table"] == table_name
        ]
        return dict(
            data, title=f"Keys for {table_name}",
            description=f"{table_name}'s own foreign keys, then the other tables that reference it.",
            columns=["relationship", f"{table_name} column(s)", "other table", "other table column(s)"],
            rows=outgoing + incoming,
        )
    return dict(data, title=f"Columns in {table_name}", columns=["column_name", "data_type", "nullable", "attributes"], rows=[
        (column["name"], column["type"], "Yes" if column["nullable"] else "No", ", ".join(flag for flag, applies in (
            ("Primary key", column["primary_key"]),
            ("Foreign key", any(rel["source_table"] == table_name and column["name"] in rel["source_columns"] for rel in relationships)),
            ("Generated", column["generated"]),
        ) if applies))
        for column in table["columns"]
    ])


def catalog_sql_note(query: exp.Query, backend: PostgresBackend, schema_names) -> str:
    if not any(t.db.casefold() == "information_schema" and t.name.casefold() in {"tables", "columns"} for t in query.find_all(exp.Table)):
        return ""
    for node in query.find_all(exp.EQ):
        for left, right in ((node.left, node.right), (node.right, node.left)):
            if (isinstance(left, exp.Column) and left.name.casefold() == "table_schema"
                    and isinstance(right, exp.Literal) and right.is_string and right.this in schema_names):
                return (
                    f"'{right.this}' is a table in the '{backend.schema_name}' schema. "
                    f"Use table_name = '{right.this}' to find its catalog entry, "
                    f"or SELECT count(*) FROM {right.this} to count its records."
                )
    return f"Catalog results are scoped to readable tables in the '{backend.schema_name}' schema."
