"""Verify the pipeline and evaluation harness without a model account."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from schemashield import SchemaRetriever, SchemaShield
from schemashield.backends.sqlite import execute_read_query, load_schema
from schemashield.errors import ExecutionLimit
from schemashield.evaluation.spider import compare_rows, evaluate_spider

QUERY = "SELECT employees.name FROM employees JOIN teams ON employees.team_id = teams.id ORDER BY employees.name"
QUESTION = "Which employee names have a team, in alphabetical order?"


class SchemaShieldSmokeTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "database" / "office" / "office.sqlite"
        self.path.parent.mkdir(parents=True)
        fixture = Path(__file__).parent / "fixtures/sqlite.sql"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(fixture.read_text(encoding="utf-8"))

    def test_retrieval_keeps_foreign_key_neighbors(self):
        names = SchemaRetriever(top_k=1).select("List employees", load_schema(self.path))
        self.assertEqual(names, ["employees", "teams"])

    def test_planner_runs_before_generation_when_requested(self):
        calls = []

        def model(system, user):
            calls.append((system, json.loads(user)))
            return "Join employees to teams on team_id." if len(calls) == 1 else QUERY

        result = SchemaShield(model).answer(QUESTION, self.path, "D", plan=True)
        self.assertEqual((result.status, result.model_calls), ("ok", 2))
        self.assertEqual(result.plan, "Join employees to teams on team_id.")
        planner_system, planner_prompt = calls[0]
        self.assertIn("strategy", planner_system)
        self.assertNotIn("plan", planner_prompt)
        generator_system, generator_prompt = calls[1]
        self.assertNotIn("strategy", generator_system)
        self.assertEqual(generator_prompt["plan"], "Join employees to teams on team_id.")

    def test_planner_is_off_by_default(self):
        result = SchemaShield(lambda *_: QUERY).answer(QUESTION, self.path, "D")
        self.assertEqual((result.status, result.plan, result.model_calls), ("ok", "", 1))

    def test_repair_uses_database_feedback(self):
        def model(_system, user):
            prompt = json.loads(user)
            if "execution_error" not in prompt:
                return "SELECT abs(-9223372036854775808)"
            self.assertIn("integer overflow", prompt["execution_error"])
            return QUERY

        pipeline = SchemaShield(model)
        for config in ("A", "B"):
            with self.subTest(config=config):
                result = pipeline.answer(QUESTION, self.path, config)
                self.assertEqual((result.status, result.model_calls), ("execution_error", 1))
        for config in ("C", "D"):
            with self.subTest(config=config):
                result = pipeline.answer(QUESTION, self.path, config)
                self.assertEqual((result.status, result.model_calls, result.repair_attempts), ("ok", 2, 1))
                self.assertEqual(result.rows, [("Ana",), ("Lina",)])

    def test_repair_uses_a_dedicated_repair_model(self):
        generator_calls = []
        repair_calls = []

        def generator(_system, user):
            generator_calls.append(json.loads(user))
            return "SELECT abs(-9223372036854775808)"

        def repair_model(_system, user):
            repair_calls.append(json.loads(user))
            return QUERY

        pipeline = SchemaShield(generator, repair_model=repair_model)
        for config in ("C", "D"):
            with self.subTest(config=config):
                generator_calls.clear()
                repair_calls.clear()
                result = pipeline.answer(QUESTION, self.path, config)
                self.assertEqual((result.status, result.model_calls, result.repair_attempts), ("ok", 2, 1))
                self.assertEqual(len(generator_calls), 1)
                self.assertEqual(len(repair_calls), 1)
                self.assertIn("execution_error", repair_calls[0])

    def test_repair_budget_is_bounded(self):
        pipeline = SchemaShield(lambda *_: "SELECT abs(-9223372036854775808)")
        result = pipeline.answer(QUESTION, self.path)
        self.assertEqual((result.status, result.model_calls, result.repair_attempts), ("execution_error", 2, 1))

    def test_empty_result_hint_flags_a_case_mismatched_literal(self):
        pipeline = SchemaShield(lambda *_: "SELECT * FROM employees WHERE name = 'lina'")
        result = pipeline.answer("Find lina", self.path, "A")
        self.assertEqual((result.status, result.rows), ("ok", []))
        self.assertIn("'Lina' exists", result.hint)

    def test_empty_result_hint_is_silent_without_a_confident_match(self):
        pipeline = SchemaShield(lambda *_: "SELECT * FROM employees WHERE name = 'Zzzzz'")
        result = pipeline.answer("Find Zzzzz", self.path, "A")
        self.assertEqual((result.status, result.rows, result.hint), ("ok", [], ""))

    def test_schema_validation_catches_stale_identifiers(self):
        pipeline = SchemaShield(lambda *_: "SELECT full_name FROM employees", repair_mode="legacy")
        result = pipeline.answer("List names", self.path, "D")
        self.assertEqual((result.status, result.repair_attempts), ("invalid_sql", 0))

    def test_preflight_repair_reports_column_owners_outside_retrieval(self):
        def model(system, user):
            prompt = json.loads(user)
            if "execution_error" not in prompt:
                self.assertNotIn("inventory:", prompt["schema"])
                return "SELECT quantity FROM employees"
            self.assertIn("Rebuild the query", system)
            self.assertIn("no such column: quantity", prompt["execution_error"])
            self.assertEqual(prompt["reported_column_locations"], ["inventory.quantity"])
            self.assertIn("inventory:", prompt["schema"])
            return QUERY

        pipeline = SchemaShield(model, SchemaRetriever(top_k=1), repair_mode="guided")
        result = pipeline.answer("List employees", self.path)
        self.assertEqual((result.status, result.model_calls), ("ok", 2))
        self.assertEqual(result.first_repair_error, "no such column: quantity")

    def test_repaired_candidate_must_pass_same_read_only_policy(self):
        replies = iter(("SELECT full_name FROM employees", "ALTER TABLE employees RENAME TO staff"))
        pipeline = SchemaShield(lambda *_: next(replies), repair_mode="guided")
        result = pipeline.answer("List employee names", self.path)
        self.assertEqual((result.status, result.model_calls, result.repair_attempts), ("rejected", 2, 1))
        self.assertIn("employees", load_schema(self.path))

    def test_schema_validation_accepts_legacy_spider_literals(self):
        sql = 'SELECT id FROM employees WHERE name = "Ana"; -- Spider-style literal'
        result = SchemaShield(lambda *_: sql).answer("Find Ana", self.path, "D")
        self.assertEqual((result.status, result.rows), ("ok", [(3,)]))

    def test_policy_rejection_does_not_trigger_a_repair(self):
        pipeline = SchemaShield(lambda *_: "ALTER TABLE employees RENAME TO staff")
        for config in ("A", "B", "C", "D"):
            with self.subTest(config=config):
                result = pipeline.answer("Rename employees to staff", self.path, config)
                self.assertEqual((result.status, result.repair_attempts), ("rejected", 0))
        self.assertIn("employees", load_schema(self.path))

    def test_dry_run_validates_without_executing(self):
        result = SchemaShield(lambda *_: QUERY).answer(QUESTION, self.path, "D", dry_run=True)
        self.assertEqual((result.status, result.sql, result.rows, result.is_read_only), ("ok", QUERY, [], True))

    def test_dry_run_still_reports_preflight_failures(self):
        pipeline = SchemaShield(lambda *_: "SELECT full_name FROM employees", repair_mode="legacy")
        result = pipeline.answer("List names", self.path, "D", dry_run=True)
        self.assertEqual((result.status, result.repair_attempts), ("invalid_sql", 0))

    def test_dry_run_previews_write_statements_without_touching_the_database(self):
        schema = load_schema(self.path)
        count_sql = "SELECT count(*) FROM employees"
        before = execute_read_query(self.path, count_sql, schema)

        sql = "DELETE FROM employees WHERE name LIKE 'A%'"
        result = SchemaShield(lambda *_: sql).answer("Delete employees named A", self.path, "D", dry_run=True)
        self.assertEqual((result.status, result.sql, result.rows, result.is_read_only, result.parsed), ("ok", sql, [], False, True))
        self.assertEqual(execute_read_query(self.path, count_sql, schema), before)

        rejected = SchemaShield(lambda *_: sql).answer("Delete employees named A", self.path, "D")
        self.assertEqual(rejected.status, "rejected")

    def test_dry_run_drafts_through_the_repair_model_not_the_generator(self):
        # Some Generator models refuse to even draft destructive statements in
        # preview mode, even though drafting never executes anything. Preview
        # drafting routes through the Repair model instead, for every attempt.
        generator_calls = []
        sql = "DELETE FROM employees WHERE name LIKE 'A%'"

        def generator(_system, user):
            generator_calls.append(json.loads(user))
            return "REFUSE"

        def repair_model(_system, _user):
            return sql

        result = SchemaShield(generator, repair_model=repair_model).answer(
            "Delete employees named A", self.path, "D", dry_run=True,
        )
        self.assertEqual((result.status, result.sql, result.rows), ("ok", sql, []))
        self.assertEqual(generator_calls, [])

    def test_output_limit(self):
        with self.assertRaises(ExecutionLimit):
            execute_read_query(self.path, QUERY, load_schema(self.path), max_rows=1)

    def test_set_operations_and_ctes(self):
        sql = "WITH assigned AS (SELECT name FROM employees WHERE team_id IS NOT NULL) "
        sql += "SELECT name FROM assigned UNION SELECT name FROM teams"
        result = SchemaShield(lambda *_: sql).answer("List assigned staff and teams", self.path)
        self.assertEqual(result.status, "ok", result.reason)
        self.assertCountEqual(result.rows, [("Ana",), ("Engineering",), ("Lina",)])

    def test_spider_harness_scores_every_configuration(self):
        cases = [{"db_id": "office", "question": QUESTION, "query": QUERY}]
        (self.root / "dev.json").write_text(json.dumps(cases), encoding="utf-8")
        report = evaluate_spider(SchemaShield(lambda *_: QUERY), self.root, limit=5, seed=42)
        self.assertEqual(report["sample_indices"], [0])
        self.assertEqual(report["skipped_reference_queries"], [])
        self.assertEqual(set(report["summary"]), set("ABCD"))
        self.assertTrue(all(item["execution_accuracy"] == 1 for item in report["summary"].values()))

    def test_row_comparison_preserves_duplicates_and_required_order(self):
        self.assertFalse(compare_rows([(1,)], [(1,), (1,)], ordered=False))
        self.assertTrue(compare_rows([(2,), (1,)], [(1,), (2,)], ordered=False))
        self.assertFalse(compare_rows([(2,), (1,)], [(1,), (2,)], ordered=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
