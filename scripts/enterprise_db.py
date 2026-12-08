"""Create, run, and query the persistent local PostgreSQL enterprise dataset."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import urlopen

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from schemashield.backends.postgres import PostgresBackend
from schemashield.contracts import Rows
from schemashield.errors import BackendError, DatabaseQueryError, ExecutionLimit, InvalidSQL, QueryRejected
from schemashield.sql_policy import parse_read_query

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".runtime/postgres/bin"
STATE = ROOT / ".runtime/enterprise"
CLUSTER = STATE / "cluster"
CREDENTIALS = STATE / "credentials.json"
DATASET = ROOT / "database/enterprise"
REPORTS = {
    "regional_revenue": 12,
    "receivables": 3,
    "supplier_performance": 10,
    "returns_by_category": 10,
    "support_sla": 10,
}
HOST = "127.0.0.1"
PORT = 51432
DATABASE = "schemashield_enterprise"
ADMIN = "schemashield_admin"
READER = "schemashield_reader"
SCHEMA = "enterprise"
DATASET_VERSION = 1
HIDE_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def pg_tool(name: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    target = BIN / f"{name}.exe"
    if not target.is_file():
        raise RuntimeError(f"PostgreSQL executable missing at {target}")
    return subprocess.run(
        [str(target), *args], cwd=BIN, creationflags=HIDE_WINDOW, timeout=90,
        check=check, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def running() -> bool:
    return (CLUSTER / "PG_VERSION").is_file() and pg_tool("pg_ctl", "status", "-D", str(CLUSTER), check=False).returncode == 0


def start() -> None:
    if not (CLUSTER / "PG_VERSION").is_file() or not CREDENTIALS.is_file():
        raise RuntimeError("Run enterprise_db.py setup to initialize PostgreSQL.")
    if not running():
        launcher_log = STATE / "launcher.log"
        with launcher_log.open("w", encoding="utf-8") as log:
            result = subprocess.run(
                [str(BIN / "pg_ctl.exe"), "start", "-D", str(CLUSTER), "-l", str(STATE / "postgres.log"),
                 "-o", f"-h {HOST} -p {PORT}", "-w", "-t", "45"],
                cwd=BIN, creationflags=HIDE_WINDOW, timeout=60, stdout=log, stderr=subprocess.STDOUT,
            )
        if result.returncode:
            raise RuntimeError(f"PostgreSQL startup failed. See {launcher_log} and {STATE / 'postgres.log'}.")


def connection(user: str, database: str = DATABASE) -> str:
    passwords = json.loads(CREDENTIALS.read_text(encoding="utf-8"))
    return make_conninfo(
        host=HOST, port=PORT, dbname=database, user=user, password=passwords[user],
        connect_timeout=5,
    )


def initialize_cluster() -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    if not CREDENTIALS.exists():
        if CLUSTER.exists():
            raise RuntimeError("The existing PostgreSQL data directory needs its original credentials file.")
        with CREDENTIALS.open("x", encoding="utf-8") as file:
            json.dump({role: secrets.token_urlsafe(32) for role in (ADMIN, READER)}, file)
    if (CLUSTER / "PG_VERSION").is_file():
        return
    password = json.loads(CREDENTIALS.read_text(encoding="utf-8"))[ADMIN]
    with NamedTemporaryFile(dir=STATE, mode="w", encoding="ascii", delete=False) as file:
        password_file = Path(file.name)
        file.write(password + "\n")
    try:
        pg_tool(
            "initdb", "-D", str(CLUSTER), "--username", ADMIN, "--encoding=UTF8",
            "--no-locale", "--auth=scram-sha-256", "--pwfile", str(password_file),
        )
    finally:
        password_file.unlink(missing_ok=True)


def setup() -> None:
    initialize_cluster()
    start()
    with psycopg.connect(connection(ADMIN, "postgres"), autocommit=True) as db:
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (READER,)).fetchone():
            password = json.loads(CREDENTIALS.read_text(encoding="utf-8"))[READER]
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(READER), sql.Literal(password)))
        if not db.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DATABASE,)).fetchone():
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DATABASE)))
        db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(DATABASE)))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(DATABASE), sql.Identifier(READER)))
        db.execute(sql.SQL("ALTER ROLE {} IN DATABASE {} SET default_transaction_read_only = on").format(
            sql.Identifier(READER), sql.Identifier(DATABASE),
        ))

    with psycopg.connect(connection(ADMIN)) as db:
        db.execute("SELECT pg_advisory_xact_lock(8157341)")
        if db.execute("SELECT to_regclass('enterprise_meta.dataset_version')").fetchone()[0]:
            row = db.execute("SELECT version FROM enterprise_meta.dataset_version").fetchone()
            if row != (DATASET_VERSION,):
                raise RuntimeError("The installed dataset version does not match these SQL files.")
            return
        for filename in ("001_schema.sql", "002_seed.sql", "003_indexes.sql"):
            print(f"Applying {filename}", flush=True)
            db.execute((DATASET / filename).read_text(encoding="utf-8"))
        db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(SCHEMA), sql.Identifier(READER)))
        db.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
            sql.Identifier(SCHEMA), sql.Identifier(READER),
        ))
        db.execute("CREATE SCHEMA enterprise_meta")
        db.execute("CREATE TABLE enterprise_meta.dataset_version (version integer PRIMARY KEY)")
        db.execute("INSERT INTO enterprise_meta.dataset_version VALUES (%s)", (DATASET_VERSION,))
    with psycopg.connect(connection(ADMIN), autocommit=True) as db:
        db.execute("ANALYZE")


def show_status() -> None:
    if not running():
        print("Local PostgreSQL is stopped.")
        return
    with psycopg.connect(connection(READER)) as db:
        name, reader, read_only = db.execute(
            "SELECT current_database(), current_user, current_setting('transaction_read_only')"
        ).fetchone()
        tables = db.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name", (SCHEMA,),
        ).fetchall()
        counts = [
            (table, db.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(
                sql.Identifier(SCHEMA), sql.Identifier(table)
            )).fetchone()[0])
            for (table,) in tables
        ]
    print(f"{name} on {HOST}:{PORT} | schema {SCHEMA} | login {reader} | read-only {read_only}")
    for table, count in counts:
        print(f"{table:<24} {count:>9,}")
    print(f"{len(tables)} tables, {sum(count for _, count in counts):,} rows")


def report_rows(name: str, backend: PostgresBackend, schema: dict) -> Rows:
    statement = (DATASET / "reports" / f"{name}.sql").read_text(encoding="utf-8")
    query = parse_read_query(statement, backend.dialect)
    return backend.execute(query, statement, schema, preflight=True)


def verify() -> None:
    start()
    backend = PostgresBackend(connection(READER), SCHEMA)
    schema = backend.load_schema()
    if len(schema) != 33:
        raise RuntimeError(f"Expected 33 readable tables, found {len(schema)}.")
    with psycopg.connect(connection(READER)) as db:
        db.execute("SET LOCAL search_path TO enterprise, pg_catalog")
        read_only, can_write, can_create = db.execute("""
            SELECT current_setting('transaction_read_only'),
                   has_table_privilege('enterprise.sales_orders', 'INSERT'),
                   has_schema_privilege('enterprise', 'CREATE')
        """).fetchone()
        if (read_only, can_write, can_create) != ("on", False, False):
            raise RuntimeError("The demo login has unexpected permissions.")
        count = db.execute("SELECT count(*) FROM sales_orders").fetchone()[0]
        if count != 24_000:
            raise RuntimeError(f"Expected 24,000 sales orders, found {count:,}.")
        checks = db.execute((DATASET / "verify.sql").read_text(encoding="utf-8")).fetchall()
    violations = [(name, count) for name, count in checks if count]
    if violations:
        raise RuntimeError(f"Dataset reconciliation failures: {violations}")
    print(f"{len(checks)} reconciliation checks passed under the read-only login.")
    for name, expected in REPORTS.items():
        rows = report_rows(name, backend, schema)
        if len(rows) != expected:
            raise RuntimeError(f"{name} returned {len(rows)} rows, expected {expected}.")
        print(f"{name}: {len(rows)} rows")


GENERATOR_WEIGHTS = ROOT / ".runtime/qwen2.5-coder-3b-instruct-q4_k_m.gguf"
GENERATOR_MODEL = "Qwen2.5-Coder-3B-Instruct-Q4_K_M"

# Repair model: pick ONE of the two pairs below by commenting/uncommenting it.
# Qwen2.5-Coder-1.5B-Instruct is the shipped default — tested and confirmed to
# repair successfully. Llama-3.2-3B-Instruct was evaluated for this role and
# reliably refuses every repair-eligible request (see docs/evaluation.md,
# "Llama-3.2-3B-Instruct as Repair Agent: tested and rejected") — it is kept
# here, disabled, so the choice of model family is visible and swappable
# rather than silently hardcoded.

REPAIR_WEIGHTS = ROOT / ".runtime/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf"
REPAIR_MODEL = "Qwen2.5-Coder-1.5B-Instruct-Q4_K_M"

# REPAIR_WEIGHTS = ROOT / ".runtime/llama-3.2-3b-instruct-q4_k_m.gguf"
# REPAIR_MODEL = "Llama-3.2-3B-Instruct-Q4_K_M"


@contextmanager
def _local_model_server(weights: Path, model: str, log_name: str):
    binary = ROOT / ".runtime/llama/llama-server.exe"
    if not binary.is_file() or not weights.is_file():
        raise RuntimeError(f"Missing llama.cpp binary or weights for {model}.")
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        port = listener.getsockname()[1]
    url = f"http://{HOST}:{port}"
    print(f"Starting the local {model} model.", file=sys.stderr, flush=True)
    log_path = STATE / log_name
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [str(binary), "-m", str(weights), "--alias", model, "--host", HOST, "--port",
             str(port), "-c", "8192", "-t", "7", "-np", "1", "-ngl", "0"],
            cwd=binary.parent, stdout=log, stderr=subprocess.STDOUT, creationflags=HIDE_WINDOW,
        )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    with urlopen(url + "/health", timeout=2):
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.5)
            else:
                raise RuntimeError(f"Local model could not start. See {log_path}.")
            yield url + "/v1"
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=15)


@contextmanager
def inference_environment(env: dict[str, str]):
    if env.get("SCHEMASHIELD_BASE_URL") and env.get("SCHEMASHIELD_MODEL"):
        yield env
        return
    with _local_model_server(GENERATOR_WEIGHTS, GENERATOR_MODEL, "model.log") as generator_url:
        result = dict(env, SCHEMASHIELD_BASE_URL=generator_url, SCHEMASHIELD_MODEL=GENERATOR_MODEL)
        if env.get("SCHEMASHIELD_REPAIR_BASE_URL") and env.get("SCHEMASHIELD_REPAIR_MODEL"):
            yield result
            return
        with _local_model_server(REPAIR_WEIGHTS, REPAIR_MODEL, "model_repair.log") as repair_url:
            yield dict(result, SCHEMASHIELD_REPAIR_BASE_URL=repair_url, SCHEMASHIELD_REPAIR_MODEL=REPAIR_MODEL)


def ask(question: str | None, config: str) -> int:
    start()
    print(f"Querying PostgreSQL {DATABASE}.{SCHEMA} at {HOST}:{PORT} as {READER}.", file=sys.stderr, flush=True)
    with inference_environment(dict(os.environ, SCHEMASHIELD_PG_DSN=connection(READER))) as env:
        args = [sys.executable, "-m", "schemashield", "ask-postgres", "--schema", SCHEMA, "--config", config]
        if question:
            args.append(question)
        return subprocess.run(args, cwd=ROOT, env=env).returncode


def dashboard(port: int) -> None:
    from waitress import serve

    from schemashield import SchemaShield
    from schemashield.models import hosted_model
    from schemashield.web import create_app

    start()
    with inference_environment(dict(os.environ)) as env:
        model = hosted_model(
            env["SCHEMASHIELD_BASE_URL"], env["SCHEMASHIELD_MODEL"], env.get("SCHEMASHIELD_API_KEY"),
        )
        repair_model = None
        if env.get("SCHEMASHIELD_REPAIR_BASE_URL") and env.get("SCHEMASHIELD_REPAIR_MODEL"):
            repair_model = hosted_model(
                env["SCHEMASHIELD_REPAIR_BASE_URL"], env["SCHEMASHIELD_REPAIR_MODEL"], env.get("SCHEMASHIELD_API_KEY"),
            )
        app = create_app(
            PostgresBackend(connection(READER), SCHEMA), SchemaShield(model, repair_model=repair_model),
            DATASET / "reports", STATE / "dashboard.sqlite",
        )
        print(f"SchemaShield dashboard: http://{HOST}:{port}", flush=True)
        serve(app, host=HOST, port=port, threads=4)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("setup", "start", "stop", "status", "verify"):
        sub.add_parser(name)
    report = sub.add_parser("report", help="Run a saved multi-table SQL report through SchemaShield")
    report.add_argument("name", choices=REPORTS)
    web = sub.add_parser("dashboard", help="Start the browser dashboard")
    web.add_argument("--port", type=int, choices=range(1, 65536), default=8050, metavar="PORT")
    ask_command = sub.add_parser("ask")
    ask_command.add_argument("question", nargs="?")
    ask_command.add_argument("--config", choices=("A", "B", "C", "D"), default="D")
    args = parser.parse_args()
    try:
        if args.command == "setup":
            setup()
            show_status()
        elif args.command == "start":
            start()
            print(f"PostgreSQL is running on {HOST}:{PORT}.")
        elif args.command == "stop":
            if running():
                pg_tool("pg_ctl", "stop", "-D", str(CLUSTER), "-m", "fast", "-w", "-t", "45")
            print("Local PostgreSQL is stopped.")
        elif args.command == "status":
            show_status()
        elif args.command == "verify":
            verify()
        elif args.command == "report":
            start()
            backend = PostgresBackend(connection(READER), SCHEMA)
            print(json.dumps(report_rows(args.name, backend, backend.load_schema()), indent=2, default=str))
        elif args.command == "dashboard":
            dashboard(args.port)
        else:
            return ask(args.question, args.config)
    except subprocess.CalledProcessError as exc:
        print(f"Enterprise PostgreSQL: {exc.stderr or exc.stdout or exc}", file=sys.stderr)
        return 1
    except (
        BackendError, DatabaseQueryError, ExecutionLimit, ImportError, InvalidSQL, OSError, psycopg.Error,
        QueryRejected, RuntimeError, subprocess.TimeoutExpired,
    ) as exc:
        print(f"Enterprise PostgreSQL: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
