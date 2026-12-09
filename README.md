# SchemaShield

**A security-aware, self-repairing multi-agent framework for reliable text-to-SQL.**

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

SchemaShield turns a natural-language question into a **read-only** SQL query for SQLite or PostgreSQL. Instead of one large prompt, it uses separate stages for schema retrieval, SQL generation, safety checking, sandboxed execution, and error-driven repair. Each stage can be tested and measured on its own.

## Contents

- [How it works](#how-it-works)
- [Results](#results)
- [Quick start](#quick-start)
- [Try it on a SQLite database](#try-it-on-a-sqlite-database)
- [Run on PostgreSQL](#run-on-postgresql)
- [Web dashboard](#web-dashboard)
- [Reproduce the benchmark](#reproduce-the-benchmark)
- [Project structure](#project-structure)
- [Development](#development)
- [License](#license)

## How it works

```mermaid
flowchart LR
    Q[Question] --> R[Retrieval]
    R --> G[Generator]
    G --> K[Gatekeeper]
    K --> S[Sandbox]
    S --> O[SQL + rows]
    S -->|database error| A[Repair Agent]
    A --> G
```

| Stage | What it does | Code |
| --- | --- | --- |
| **Retrieval** | Selects the relevant tables and their foreign-key neighbours | `src/schemashield/retrieval.py` |
| **Generator** | An LLM writes one candidate SQL statement | `src/schemashield/pipeline.py` |
| **Gatekeeper** | Parses the SQL and rejects anything except a single read-only statement | `src/schemashield/sql_policy.py` |
| **Sandbox** | Runs the query in a read-only SQLite file or PostgreSQL transaction | `src/schemashield/backends/` |
| **Repair Agent** | Rewrites a failed query using the database's own error message, with one retry | `src/schemashield/repair.py` |
| **Planner** *(optional)* | Drafts a query strategy before generation. Off by default. Enable it with `--plan` | `src/schemashield/pipeline.py` |

The Generator and the Repair Agent use two separately configured models (Qwen2.5-Coder 3B and 1.5B by default). Any OpenAI-compatible chat endpoint works. See [docs/architecture.md](docs/architecture.md) for details.

## Results

Execution accuracy on 40 Spider development questions (seed 42, temperature 0). Each configuration adds one component:

| Config | Setup | Correct | Accuracy |
| --- | --- | --- | --- |
| A | Full schema, direct generation | 24 / 40 | 60.0% |
| B | + schema retrieval | 26 / 40 | 65.0% |
| C | + one repair retry | 27 / 40 | 67.5% |
| D | + table and column validation | 26 / 40 | 65.0% |

Adding the optional Planner **lowered** accuracy to 40–42.5% on every configuration. It stays off by default, and the measurements are reported in full. Full analysis: [docs/evaluation.md](docs/evaluation.md). Raw run data: [results/](results/README.md).

## Quick start

Requires **Python 3.11 or newer**.

**1. Clone and install**

```bash
git clone https://github.com/waleedm96/Schema-Shield-Multi-Agent-Text-to-SQL.git
cd Schema-Shield-Multi-Agent-Text-to-SQL
python -m venv .venv
```

Activate the environment:

| Windows (PowerShell) | macOS / Linux |
| --- | --- |
| `.\.venv\Scripts\Activate.ps1` | `source .venv/bin/activate` |

```bash
pip install -e .
```

**2. Check the install**

```bash
schemashield --version
python -m unittest discover -s tests
```

The PostgreSQL tests are skipped automatically unless a database is configured. No model is needed for the tests.

## Try it on a SQLite database

This needs a language model served through an OpenAI-compatible endpoint. The simplest option is a local [llama.cpp](https://github.com/ggml-org/llama.cpp) server with the [Qwen2.5-Coder-3B-Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF) weights:

```bash
llama-server -m qwen2.5-coder-3b-instruct-q4_k_m.gguf --alias qwen-coder --port 8080
```

In a second terminal, point SchemaShield at the endpoint.

**Windows (PowerShell)**

```powershell
$env:SCHEMASHIELD_BASE_URL = "http://127.0.0.1:8080/v1"
$env:SCHEMASHIELD_MODEL = "qwen-coder"
```

**macOS / Linux**

```bash
export SCHEMASHIELD_BASE_URL="http://127.0.0.1:8080/v1"
export SCHEMASHIELD_MODEL="qwen-coder"
```

Then create the demo database and ask a question:

```bash
python scripts/create_demo_db.py demo.sqlite
python -m schemashield ask demo.sqlite "Which employees have a team?"
```

The command prints the generated SQL, the execution status, the result rows, and the number of model calls. Leave out the question to start an interactive prompt. To use a hosted provider instead, set `SCHEMASHIELD_BASE_URL`, `SCHEMASHIELD_MODEL`, and `SCHEMASHIELD_API_KEY`.

## Run on PostgreSQL

```bash
pip install -e ".[postgres]"
export SCHEMASHIELD_PG_DSN="postgresql://READ_ONLY_USER:PASSWORD@localhost:5432/DATABASE"
python -m schemashield ask-postgres --schema YOUR_SCHEMA "How many orders are there?"
```

Use a **read-only** login. SchemaShield also enforces read-only transactions, but a restricted account is the first line of defence. The fixture in `tests/fixtures/postgres.sql` shows a minimal setup. See [docs/operations.md](docs/operations.md) for all configuration options.

## Web dashboard

The Flask dashboard provides natural-language and direct-SQL modes, saved reports, a schema explorer, sortable results, CSV export, and an execution log. It runs against a bundled enterprise dataset of **33 tables and about 457,000 synthetic rows** (sales, shipping, finance, procurement, inventory, returns, and support).

The launcher script is **Windows only**. It expects PostgreSQL, llama.cpp, and the model weights in a local `.runtime/` folder (git-ignored). Place these files there first:

| Path | Content |
| --- | --- |
| `.runtime/postgres/bin/` | PostgreSQL Windows binaries |
| `.runtime/llama/llama-server.exe` | llama.cpp server |
| `.runtime/qwen2.5-coder-3b-instruct-q4_k_m.gguf` | Generator model |
| `.runtime/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf` | Repair model |

Then run:

```powershell
pip install -e ".[dashboard]"
python scripts\enterprise_db.py setup       # creates the local database, runs once
python scripts\enterprise_db.py dashboard   # starts the dashboard
```

Open <http://127.0.0.1:8050>. Stop the database with `python scripts\enterprise_db.py stop`. Other commands:

```powershell
python scripts\enterprise_db.py ask "How many sales orders are there?"
python scripts\enterprise_db.py report regional_revenue
```

The dataset can be rebuilt from `database/enterprise/` or restored from `database/backup/schemashield_enterprise.sql`. See [docs/enterprise-database.md](docs/enterprise-database.md).

## Reproduce the benchmark

Download [Spider 1.0](https://yale-lily.github.io/spider) and extract it so the folder contains `dev.json` and `database/<db_id>/<db_id>.sqlite`. With the model endpoint configured as above:

```bash
python -m schemashield spider data/spider --limit 40 --seed 42 --output results/my_run.json
```

Add `--plan` to include the Planner. Use a new output file name so recorded results are not overwritten.

## Project structure

| Path | Contents |
| --- | --- |
| `src/schemashield/` | Pipeline, retrieval, repair, SQL policy, model client, and CLI |
| `src/schemashield/backends/` | SQLite and PostgreSQL adapters |
| `src/schemashield/web/` | Flask dashboard |
| `src/schemashield/evaluation/` | Spider evaluation and repair replay |
| `tests/` | Unit and integration tests with fixtures |
| `database/enterprise/` | Enterprise PostgreSQL schema, seed data, and reports |
| `scripts/` | Demo database and enterprise database launcher |
| `docs/` | Architecture, operations, evaluation, and benchmark report |
| `results/` | Recorded benchmark runs |

## Development

```bash
pip install -e ".[dev]"
ruff check .
mypy src
python -m unittest discover -s tests -v
```

Continuous integration (`.github/workflows/ci.yml`) runs linting, type checks, tests on Python 3.11–3.13, and the PostgreSQL integration tests.

## License

Released under the [MIT License](LICENSE).
