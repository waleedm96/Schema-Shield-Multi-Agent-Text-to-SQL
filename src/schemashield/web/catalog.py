"""Read the live PostgreSQL data dictionary using the query login."""

from __future__ import annotations

import json
from pathlib import Path

from psycopg import sql
from psycopg.rows import dict_row

from ..backends.postgres import PostgresBackend

GUIDE = json.loads(Path(__file__).with_name("catalog.json").read_text(encoding="utf-8"))

COLUMNS = """
SELECT c.relname AS table_name, a.attname AS name, format_type(a.atttypid, a.atttypmod) AS type,
       NOT a.attnotnull AS nullable, coalesce(a.attnum = ANY(pk.conkey), false) AS primary_key,
       a.attgenerated <> '' AS generated
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
JOIN pg_attribute AS a ON a.attrelid = c.oid
LEFT JOIN pg_constraint AS pk ON pk.conrelid = c.oid AND pk.contype = 'p'
WHERE n.nspname = %s AND c.relkind IN ('r','p') AND a.attnum > 0
  AND NOT a.attisdropped AND has_table_privilege(c.oid, 'SELECT')
ORDER BY c.relname, a.attnum
"""

RELATIONSHIPS = """
SELECT src.relname AS source_table, dst.relname AS target_table,
       array_agg(a.attname ORDER BY i.ordinal) AS source_columns,
       array_agg(b.attname ORDER BY i.ordinal) AS target_columns
FROM pg_constraint AS f
JOIN pg_class AS src ON src.oid = f.conrelid
JOIN pg_class AS dst ON dst.oid = f.confrelid
JOIN pg_namespace AS n ON n.oid = src.relnamespace
JOIN LATERAL generate_subscripts(f.conkey, 1) AS i(ordinal) ON true
JOIN pg_attribute AS a ON a.attrelid = src.oid AND a.attnum = f.conkey[i.ordinal]
JOIN pg_attribute AS b ON b.attrelid = dst.oid AND b.attnum = f.confkey[i.ordinal]
WHERE n.nspname = %s AND src.relnamespace = dst.relnamespace AND f.contype = 'f'
  AND has_table_privilege(src.oid, 'SELECT') AND has_table_privilege(dst.oid, 'SELECT')
GROUP BY f.oid, src.relname, dst.relname
ORDER BY src.relname, dst.relname, f.oid
"""


def data_dictionary(backend: PostgresBackend) -> tuple[dict[str, dict], list[dict]]:
    tables = {
        table: {"name": table, "group": group, "description": summary, "columns": []}
        for group, entries in GUIDE.items()
        for table, summary in entries.items()
    }
    with backend.connect() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SET LOCAL statement_timeout = '3s'")
        cursor.execute(COLUMNS, (backend.schema_name,))
        for row in cursor.fetchall():
            name = row.pop("table_name")
            item = tables.setdefault(name, {"name": name, "group": "Other tables", "description": "", "columns": []})
            item["columns"].append(row)
        cursor.execute(RELATIONSHIPS, (backend.schema_name,))
        relationships = cursor.fetchall()
    return {name: table for name, table in tables.items() if table["columns"]}, relationships


def table_preview(backend: PostgresBackend, table: dict) -> tuple[int, list[tuple]]:
    with backend.connect() as connection:
        connection.execute("SET LOCAL statement_timeout = '3s'")
        relation = sql.Identifier(backend.schema_name, table["name"])
        total = connection.execute(sql.SQL("SELECT count(*) FROM {}").format(relation)).fetchone()[0]
        primary_key = [sql.Identifier(column["name"]) for column in table["columns"] if column["primary_key"]]
        query = sql.SQL("SELECT * FROM {}").format(relation)
        if primary_key:
            query += sql.SQL(" ORDER BY ") + sql.SQL(", ").join(primary_key)
        return total, connection.execute(query + sql.SQL(" LIMIT 8")).fetchall()
