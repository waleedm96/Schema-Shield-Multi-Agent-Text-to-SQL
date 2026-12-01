"""Deterministic table discovery for employees using the question box."""

from __future__ import annotations

import re

from sqlglot import exp

from ..backends.postgres import PostgresBackend
from ..errors import QueryRejected
from .catalog import data_dictionary

TABLE = r"(?P<table>[a-z0-9_][a-z0-9_ .-]*)"
CATALOG_PATTERNS = {
    "list": r"(?:list|ist|show|display|give me) (?:me )?(?:all )?(?:the )?(?:database )?tables"
            r"|(?:what|which) tables (?:are(?: available| there)?|exist)",
    "count": r"(?:how many (?:database )?tables(?: are(?: there)?| exist)?|count (?:the )?(?:database )?tables)",
    "columns": rf"(?:describe (?:the table )?|(?:list|show|display) (?:me )?(?:the )?(?:columns|fields) "
               rf"(?:for|in|of|from) (?:the table )?|what columns (?:are in|does) ){TABLE}",
    "keys": rf"(?:list|show|display) (?:me )?(?:the )?(?:relationships|keys|foreign keys) "
            rf"(?:for|in|of) (?:the table )?{TABLE}",
    "row_count": rf"(?:how many (?:rows|records) (?:are )?(?:there )?(?:in|does) |"
                 rf"count (?:the )?(?:rows|records) in )(?:the table )?{TABLE}",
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
                name = re.sub(r"^(?:the )| (?:table|have|has)$", "", name).replace(" ", "_")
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
    if table_name not in tables:
        raise QueryRejected(f"'{table_name}' is not a readable table in {backend.schema_name}. Browse the table list to find its name.")

    table = tables[table_name]
    data.update(title=table_name, description=table["description"], catalog_table=table_name)
    if action == "row_count":
        query = exp.select(exp.Count(this=exp.Star()).as_("row_count")).from_(
            exp.Table(this=exp.to_identifier(table_name, quoted=True))
        )
        statement = query.sql(dialect=backend.dialect)
        rows = backend.execute(query, statement, backend.load_schema(), preflight=True)
        return dict(data, title=f"Row count for {table_name}", sql=statement, columns=rows.columns, rows=rows)
    if action == "keys":
        return dict(
            data, title=f"Relationships for {table_name}",
            columns=["source_table", "source_columns", "target_table", "target_columns"],
            rows=[
                (rel["source_table"], ", ".join(rel["source_columns"]), rel["target_table"], ", ".join(rel["target_columns"]))
                for rel in relationships if table_name in (rel["source_table"], rel["target_table"])
            ],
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
