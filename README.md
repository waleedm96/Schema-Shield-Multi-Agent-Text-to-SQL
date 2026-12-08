# Schema-Shield-Multi-Agent-Text-to-SQL

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Tests: 24 passing](https://img.shields.io/badge/tests-24%20passing-brightgreen)

A security-aware, self-repairing multi-agent LLM framework for reliable text-to-SQL.

SchemaShield converts natural-language questions into read-only SQL for SQLite and PostgreSQL through six cooperating stages -- Retrieval, Planner, Generator, Gatekeeper, Sandbox, and a Repair Agent -- instead of one undifferentiated prompt. The Flask dashboard displays live results, the PostgreSQL data dictionary, and execution history.

## Open the dashboard

In the prepared Windows workspace, run from the project root:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dashboard]"
.\.venv\Scripts\python.exe scripts\enterprise_db.py dashboard
```

Open [127.0.0.1:8050](http://127.0.0.1:8050). The launcher starts the local model when needed and connects to the enterprise database. The workspace includes five saved reports, natural-language and direct SQL modes, sortable results, and CSV export. Employees can click **List tables** to get the live catalog with descriptions and links. Schema Explorer documents all 33 tables and shows live PostgreSQL columns, keys, and sample records. Execution Logs record successful and failed dashboard runs.

## Quick start

Use Python 3.11 or newer. From the project root on Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m schemashield --help
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

With the environment activated, use `python -m schemashield` or the installed `schemashield` command. Install `".[postgres]"` for the PostgreSQL adapter or `".[embeddings]"` for Sentence Transformers retrieval.

## Run the enterprise PostgreSQL database

The prepared Windows workspace includes a persistent PostgreSQL dataset with **33 tables and 456,819 synthetic rows** across sales, shipping, finance, procurement, inventory, returns, and support.

```powershell
.\.venv\Scripts\python.exe scripts\enterprise_db.py setup
.\.venv\Scripts\python.exe scripts\enterprise_db.py ask "How many sales orders are there?"
.\.venv\Scripts\python.exe scripts\enterprise_db.py report regional_revenue
```

Setup can be repeated against the installed dataset. The `ask` command starts the packaged local model when there is no inference endpoint configured, then connects SchemaShield using a read-only PostgreSQL login. See the [enterprise database guide](docs/enterprise-database.md) for the schema, connection details, and multi-table reports.

## Run the lightweight SQLite demo

Set `SCHEMASHIELD_BASE_URL` to a chat-completions API base URL, typically ending in `/v1`, and `SCHEMASHIELD_MODEL` to its model ID. Set `SCHEMASHIELD_API_KEY` if the inference server requires it.

```powershell
.\.venv\Scripts\python.exe scripts\create_demo_db.py .runtime\demo.sqlite
.\.venv\Scripts\python.exe -m schemashield ask .runtime\demo.sqlite "Which employees have a team?"
```

Omit the question to open an interactive prompt. The CLI prints the SQL, execution status, result rows, and model-call count. See the [operations guide](docs/operations.md) for local inference and the PostgreSQL demo.

## Project layout

| Path | Contents |
| --- | --- |
| `src/schemashield/` | Pipeline, retrieval, repair, model client, SQL policy, and CLI |
| `src/schemashield/web/` | Flask app, table catalog, execution history, templates, and frontend assets |
| `src/schemashield/backends/` | SQLite and PostgreSQL schema inspection and query execution |
| `src/schemashield/evaluation/` | Spider evaluation and paired repair replay |
| `tests/` | Pipeline checks and synthetic database fixtures |
| `database/enterprise/` | PostgreSQL schema, deterministic seed data, indexes, and analytical reports |
| `scripts/` | Local database and demo commands |
| `docs/` | Architecture, operations, course references, and benchmark report |
| `results/` | Recorded benchmark data and run provenance |
| `.github/workflows/` | Package build and SQLite and PostgreSQL checks |

## Architecture

SchemaShield implements the six-component framework from the project proposal (`docs/reference/SchemaShield_MLTA_Proposal.pdf`) as six real, separately testable stages:

| Stage | Does | Code |
| --- | --- | --- |
| Retrieval | Picks relevant tables and their foreign-key neighbors | `src/schemashield/retrieval.py` |
| Planner | A dedicated LLM call that drafts a short query strategy before any SQL is written -- implemented and tested, opt-in via `plan=True` / `--plan` | `src/schemashield/pipeline.py` |
| Generator | An LLM call that turns the question (and the plan, when requested) into one candidate SQL statement | `src/schemashield/pipeline.py` |
| Gatekeeper | Parses the candidate and rejects anything but a single read-only statement | `src/schemashield/sql_policy.py` |
| Sandbox | Executes only inside a read-only SQLite file or PostgreSQL transaction | `src/schemashield/backends/` |
| Repair Agent | Rewrites a failed candidate from the database's own error message, bounded to one retry, using its own dedicated model | `src/schemashield/repair.py` |

Configurations A-D (below) are an ablation over Retrieval, Repair, and preflight validation, matching the proposal's section 3 exactly. The Planner is a fifth, independent switch layered on top of any of them -- see [Architecture](docs/architecture.md) for why it defaults to off.

Generator/Planner and Repair Agent are two independently configured models, not one model reused across roles: the shipped default runs Qwen2.5-Coder-3B-Instruct (Q4_K_M) for Generator/Planner and Qwen2.5-Coder-1.5B-Instruct (Q4_K_M) for Repair, each served from its own local llama.cpp endpoint (`SCHEMASHIELD_BASE_URL`/`SCHEMASHIELD_MODEL` and `SCHEMASHIELD_REPAIR_BASE_URL`/`SCHEMASHIELD_REPAIR_MODEL`). A different model family (Llama-3.2-3B-Instruct) was evaluated for the Repair role and rejected after live testing found it reliably refuses repair-eligible requests -- see "Llama-3.2-3B-Instruct as Repair Agent: tested and rejected" in the [benchmark guide](docs/evaluation.md).

## Evaluation

The recorded Spider run (dual-agent: Qwen2.5-Coder-3B-Instruct for Generator/Planner, Qwen2.5-Coder-1.5B-Instruct for Repair -- the shipped default) used the same 40 questions across four configurations: the full-schema baseline scored 24/40, retrieval scored 26/40, repair scored 27/40, and the full configuration scored 26/40. The paired repair follow-up recorded zero correct recoveries on 13 failed queries. The CLI defaults to the original repair strategy and exposes experimental guided repair through `--repair-mode guided`. See "Dual-agent Spider results" in the [benchmark guide](docs/evaluation.md) for the comparison against the single-shared-3B-model run this replaced, including the one question that moved between configurations C and D and why.

A Planner stage was added to match the proposal's architecture (see above) and is fully implemented and tested, but it ships off by default: measuring it against the original 1.5B model found it cost accuracy at that scale (23/20, 26/19, 25/20, 25/20 for A/B/C/D with `--plan`); it has not yet been re-measured against the 3B default above, so it stays off pending that follow-up. See "Adding a Planner stage" in the [benchmark guide](docs/evaluation.md) for the full ablation and the reasoning.

- [Benchmark guide](docs/evaluation.md)
- [Word benchmark report](docs/reports/SchemaShield_Benchmark_Results.docx)
- [Recorded run data](results/README.md)
- [Architecture](docs/architecture.md)

The project uses controlled benchmark and demo databases. See the operations guide for the database and inference configuration expected by the application.

## Development

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy src
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
