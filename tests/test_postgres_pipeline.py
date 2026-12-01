"""Verify the PostgreSQL backend against the two schemas in tests/fixtures/postgres.sql."""

import json
import os
import unittest
from dataclasses import replace

from schemashield import SchemaShield
from schemashield.errors import QueryRejected
from schemashield.sql_policy import parse_read_query

DSN = os.environ.get("SCHEMASHIELD_PG_DSN")
QUESTION = "List employees in the Engineering team in alphabetical order."
JOIN = (
    " FROM employees AS e JOIN teams AS t ON e.team_id = t.id"
    " WHERE t.name = 'Engineering' ORDER BY 1"
)


@unittest.skipUnless(DSN, "Set SCHEMASHIELD_PG_DSN and load tests/fixtures/postgres.sql")
class PostgresSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from schemashield.backends.postgres import PostgresBackend

        cls.demo = PostgresBackend(DSN, "schemashield_demo")
        cls.renamed = PostgresBackend(DSN, "schemashield_renamed")

    def test_join_and_foreign_key_metadata(self):
        def model(system, user):
            self.assertIn("PostgreSQL", system)
            self.assertIn("team_id -> teams.id", json.loads(user)["schema"])
            return "SELECT e.name" + JOIN

        result = SchemaShield(model).answer(QUESTION, self.demo)
        self.assertEqual((result.status, result.rows), ("ok", [("Ana",), ("Lina",)]), result.reason)

    def test_dry_run_validates_without_executing(self):
        result = SchemaShield(lambda *_: "SELECT e.name" + JOIN).answer(QUESTION, self.demo, dry_run=True)
        self.assertEqual((result.status, result.rows), ("ok", []), result.reason)

    def test_renamed_schema_detects_stale_column_and_exposes_current_column(self):
        pipeline = SchemaShield(lambda *_: "SELECT e.name" + JOIN, repair_mode="guided")
        stale = pipeline.answer(QUESTION, self.renamed)
        self.assertEqual((stale.status, stale.model_calls), ("invalid_sql", 2), stale.reason)
        self.assertIn("does not exist", stale.first_repair_error)

        def model(_system, user):
            self.assertIn("display_name", json.loads(user)["schema"])
            return "SELECT e.display_name" + JOIN

        current = SchemaShield(model).answer(QUESTION, self.renamed)
        self.assertEqual((current.status, current.rows), ("ok", [("Ana",), ("Lina",)]), current.reason)

    def test_repair_after_a_runtime_conversion_error(self):
        def model(_system, user):
            context = json.loads(user)
            if "execution_error" in context:
                self.assertIn("invalid input syntax", context["execution_error"])
                return "SELECT budget_label FROM employees ORDER BY id"
            return "SELECT CAST(budget_label AS INTEGER) FROM employees"

        result = SchemaShield(model).answer("List the employee budget labels in ID order.", self.demo)
        self.assertEqual((result.status, result.repair_attempts, result.rows), ("ok", 1, [("20",), ("40",), ("N/A",)]))

    def test_policy_rejects_a_schema_change(self):
        pipeline = SchemaShield(lambda *_: "ALTER TABLE employees RENAME TO staff")
        result = pipeline.answer("Rename the employees table to staff.", self.demo)
        self.assertEqual((result.status, result.model_calls), ("rejected", 1))
        self.assertIn("employees", self.demo.load_schema())

    def test_policy_rejects_a_table_in_the_other_dataset(self):
        pipeline = SchemaShield(lambda *_: "SELECT display_name FROM schemashield_renamed.employees")
        result = pipeline.answer("List names from the other dataset.", self.demo)
        self.assertEqual((result.status, result.model_calls), ("rejected", 1))

    def test_database_transaction_is_read_only(self):
        with self.demo.connect() as db:
            self.assertEqual(db.execute("SHOW transaction_read_only").fetchone(), ("on",))

    def test_boolean_predicates_work_in_read_only_queries(self):
        statement = "SELECT name FROM employees WHERE team_id = 1 AND (name = 'Ana' OR name = 'Lina') ORDER BY name"
        result = SchemaShield(lambda *_: statement).answer(QUESTION, self.demo)
        self.assertEqual((result.status, result.rows), ("ok", [("Ana",), ("Lina",)]), result.reason)
        self.assertEqual(result.columns, ("name",))

    def test_direct_sql_metadata_is_scoped_even_with_two_readable_schemas(self):
        schema = self.demo.load_schema()
        statement = "SELECT t.table_schema, t.table_name FROM information_schema.tables AS t ORDER BY t.table_name"
        query = parse_read_query(statement, "postgres")
        with self.assertRaises(QueryRejected):
            self.demo.execute(query, statement, schema, preflight=True)

        direct = replace(self.demo, allow_catalog=True)
        rows = direct.execute(query, statement, schema, preflight=True)
        self.assertEqual(rows, [("schemashield_demo", "employees"), ("schemashield_demo", "teams")])
        columns = "SELECT column_name FROM information_schema.columns WHERE table_name = 'employees' ORDER BY ordinal_position"
        rows = direct.execute(parse_read_query(columns, "postgres"), columns, schema, preflight=True)
        self.assertEqual(rows, [("id",), ("name",), ("team_id",), ("budget_label",)])

        unrelated_view = "SELECT table_name FROM information_schema.views"
        with self.assertRaises(QueryRejected):
            direct.execute(parse_read_query(unrelated_view, "postgres"), unrelated_view, schema, preflight=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
