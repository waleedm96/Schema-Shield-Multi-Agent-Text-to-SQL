"""Dashboard regression checks for column labels and durable execution history."""

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from schemashield.contracts import Result, RowSet


@unittest.skipUnless(
    importlib.util.find_spec("flask") and importlib.util.find_spec("psycopg"),
    "Install the dashboard extra for Flask checks",
)
class DashboardTest(unittest.TestCase):
    def test_catalog_requests_recognize_common_employee_wording(self):
        from schemashield.web.discovery import catalog_intent

        cases = {
            "Can you list all tables in the enterprise schema?": ("list", None),
            "How many tables are in the database?": ("count", None),
            "Describe the carriers table": ("columns", "carriers"),
            "Show the columns in enterprise.sales_order_items": ("columns", "sales_order_items"),
            "Show foreign keys for carriers": ("keys", "carriers"),
            "How many rows are in carriers?": ("row_count", "carriers"),
            "Describe sales orders by region": None,
            "i want all the columns names of tables order": ("columns", "order"),
            "tell me FK of sales_orders table": ("keys", "sales_orders"),
            "tell me PK of sales_orders table": ("primary_key", "sales_orders"),
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(catalog_intent(question, "enterprise"), expected)

    def test_dashboard_records_successes_and_issues_across_app_instances(self):
        from schemashield.web import create_app

        dry_run_calls = []

        def answer(question, _backend, dry_run=False):
            dry_run_calls.append(dry_run)
            if question == "Order count":
                return Result(status="ok", sql="SELECT count(*) FROM sales_orders",
                              rows=RowSet([(24_000,)], ("count",)))
            return Result(status="invalid_sql", reason="Unknown column.", sql="SELECT missing FROM sales_orders")

        pipeline = SimpleNamespace(answer=answer)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "dashboard.sqlite"
            client = create_app(object(), pipeline, root, database).test_client()
            self.assertEqual(client.post("/api/ask", data="Order count").status_code, 415)
            self.assertEqual(client.post("/api/ask", json={"question": " "}).status_code, 400)
            successful = client.post("/api/ask", json={"question": "Order count"}).json
            self.assertEqual(successful["columns"], ["count"])
            self.assertEqual(successful["rows"], [[24_000]])
            self.assertEqual(dry_run_calls, [True])
            failed = client.post("/api/ask", json={"question": "Out of scope column"}).json
            self.assertEqual(failed["status"], "invalid_sql")

            reopened = create_app(object(), pipeline, root, database).test_client()
            issues = reopened.get("/logs?status=issues").get_data(as_text=True)
            self.assertIn("Unknown column.", issues)
            self.assertNotIn("Order count", issues)
            successes = reopened.get("/logs?status=ok").get_data(as_text=True)
            self.assertIn("Order count", successes)
            self.assertIn("SELECT count(*) FROM sales_orders", successes)

    def test_english_questions_starting_with_select_are_not_run_as_sql(self):
        from schemashield.web import create_app

        asked = []

        def answer(question, _backend, dry_run=False):
            asked.append(question)
            return Result(status="ok", sql="SELECT * FROM customers", rows=RowSet([], ()))

        pipeline = SimpleNamespace(answer=answer)
        backend = SimpleNamespace(dialect="postgres")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            client = create_app(backend, pipeline, root, root / "dashboard.sqlite").test_client()
            result = client.post("/api/ask", json={"question": "Select all the customers"}).json
            self.assertEqual(result["source"], "question")
            self.assertEqual(asked, ["Select all the customers"])
