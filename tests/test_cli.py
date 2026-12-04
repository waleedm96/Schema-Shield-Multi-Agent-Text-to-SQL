"""Exercise the installed CLI from a directory outside the project."""

import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from schemashield.cli import write_report

QUERY = "SELECT name FROM employees ORDER BY id"
PROJECT = Path(__file__).resolve().parents[1]


class ModelHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"choices": [{"message": {"content": QUERY}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class CommandLineTest(unittest.TestCase):
    def test_installed_commands_and_default_output_paths(self):
        with TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                root = Path(directory)
                spider = root / "spider"
                database = spider / "database" / "office" / "office.sqlite"
                subprocess.run(
                    [sys.executable, str(PROJECT / "scripts/create_demo_db.py"), str(database)],
                    cwd=root, capture_output=True, check=True, timeout=20,
                )
                case = {"db_id": "office", "query": QUERY, "question": "List employees in ID order."}
                (spider / "dev.json").write_text(json.dumps([case, case]), encoding="utf-8")

                baseline = {
                    "sample_indices": [0],
                    "records": [{
                        "index": 0, "config": "B", "status": "execution_error",
                        "sql": "SELECT missing_name FROM employees",
                    }],
                }
                baseline_path = root / "results/spider.json"
                write_report(baseline_path, baseline)
                original = baseline_path.read_bytes()

                def run(*args):
                    return subprocess.run(
                        [
                            sys.executable, "-m", "schemashield",
                            "--base-url", f"http://127.0.0.1:{server.server_port}/v1", "--model", "test", *args,
                        ],
                        cwd=root, check=True, capture_output=True, text=True, timeout=20,
                    )

                response = json.loads(run("ask", str(database), case["question"]).stdout)
                self.assertEqual((response["status"], response["rows"]), ("ok", [["Lina"], ["Noor"], ["Ana"]]))
                self.assertEqual(response["model_calls"], 1)

                planned = json.loads(run("--plan", "ask", str(database), case["question"]).stdout)
                self.assertEqual((planned["status"], planned["model_calls"]), ("ok", 2))
                self.assertEqual(planned["plan"], QUERY)

                run("spider", str(spider), "--limit", "2")
                comparison = json.loads((root / "results/local_spider.json").read_text(encoding="utf-8"))
                self.assertEqual([item["execution_accuracy"] for item in comparison["summary"].values()], [1.0] * 4)

                run("repair", "--spider", str(spider), "--heldout-size", "1")
                followup = json.loads((root / "results/local_repair.json").read_text(encoding="utf-8"))
                repairs = followup["summary"]["baseline_errors"]["strategies"]
                self.assertEqual([item["recovered"] for item in repairs.values()], [1] * 3)
                self.assertEqual(baseline_path.read_bytes(), original)
            finally:
                server.shutdown()
                thread.join()

    def test_failed_report_serialization_preserves_existing_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            write_report(path, {"status": "complete"})
            with self.assertRaises(TypeError):
                write_report(path, {"value": object()})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"status": "complete"})
            self.assertEqual(list(path.parent.iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
