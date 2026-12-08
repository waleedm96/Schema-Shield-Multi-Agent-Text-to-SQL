# Operations guide

## Runtime configuration

| Environment variable | Purpose |
| --- | --- |
| `SCHEMASHIELD_BASE_URL` | Chat-completions API base URL for the Generator/Planner model, commonly ending in `/v1` |
| `SCHEMASHIELD_MODEL` | Model ID served by the Generator/Planner endpoint |
| `SCHEMASHIELD_REPAIR_BASE_URL` | Chat-completions API base URL for the dedicated Repair Agent model. Optional -- if unset, Repair Agent reuses the Generator model |
| `SCHEMASHIELD_REPAIR_MODEL` | Model ID served by the Repair Agent endpoint |
| `SCHEMASHIELD_API_KEY` | Optional provider authentication credential, shared by both endpoints |
| `SCHEMASHIELD_PG_DSN` | PostgreSQL connection string for the read-only login |

The CLI also accepts `--base-url`/`--model` and `--repair-base-url`/`--repair-model` before the subcommand. Supply credentials through the process environment. Keep local model downloads and databases in the ignored `.runtime/` and `data/` directories.

## Reuse the local models

SchemaShield runs two separate local models: Qwen2.5-Coder-3B-Instruct handles Generation and Planning, and a smaller, independently-loaded Qwen2.5-Coder-1.5B-Instruct handles Repair -- a genuinely different model instance, not the same weights reused. In the prepared Windows workspace, start each from its own PowerShell session.

```powershell
.\.runtime\llama\llama-server.exe -m .\.runtime\qwen2.5-coder-3b-instruct-q4_k_m.gguf --alias Qwen2.5-Coder-3B-Instruct-Q4_K_M --host 127.0.0.1 --port 8080 -c 8192 -t 7 -np 1 -ngl 0
.\.runtime\llama\llama-server.exe -m .\.runtime\qwen2.5-coder-1.5b-instruct-q4_k_m.gguf --alias Qwen2.5-Coder-1.5B-Instruct-Q4_K_M --host 127.0.0.1 --port 8081 -c 8192 -t 7 -np 1 -ngl 0
```

Point the CLI to both running local endpoints.

```powershell
$env:SCHEMASHIELD_BASE_URL = 'http://127.0.0.1:8080/v1'
$env:SCHEMASHIELD_MODEL = 'Qwen2.5-Coder-3B-Instruct-Q4_K_M'
$env:SCHEMASHIELD_REPAIR_BASE_URL = 'http://127.0.0.1:8081/v1'
$env:SCHEMASHIELD_REPAIR_MODEL = 'Qwen2.5-Coder-1.5B-Instruct-Q4_K_M'
```

`scripts/enterprise_db.py`'s `dashboard` and `ask-postgres` commands start both servers automatically when these variables aren't already set. Leaving the repair variables unset (CLI use outside that script) falls back to a single shared model for both roles -- see the [evaluation guide](evaluation.md) for the two-model decision, including a tested alternative (Llama-3.2-3B-Instruct) that was tried and rejected for the Repair role.

On another machine, obtain [llama.cpp](https://github.com/ggml-org/llama.cpp) and the [Qwen2.5-Coder-3B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF) and [Qwen2.5-Coder-1.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF) weights, or use any compatible endpoints.

## Persistent enterprise PostgreSQL database

Use the [enterprise database guide](enterprise-database.md) to start and query the persistent dataset. Its local cluster stores data inside `.runtime/enterprise/cluster`.

## Flask dashboard

Install the dashboard extra and start the service from the project root.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dashboard]"
.\.venv\Scripts\python.exe scripts\enterprise_db.py dashboard
```

Waitress serves the Flask application on the loopback address at [127.0.0.1:8050](http://127.0.0.1:8050). Pass `--port 8051` if that port is in use. Press Ctrl+C in the server terminal to exit. [Flask on Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/)

Questions and manually run reports are logged to `.runtime/enterprise/dashboard.sqlite`. Each record includes the question or report name, time, outcome, row count, SQL, and any error message. Record times are stored in UTC and displayed in Europe/Paris. The database connection uses the PostgreSQL read-only login.

Use **List tables** or ask “Describe the carriers table” to inspect the live data dictionary without model inference. **Run SQL** accepts a single read-only query. The supported `information_schema.tables` and `information_schema.columns` fields are scoped to readable tables in the selected schema. SQL and catalog actions also appear in Execution Logs.

```sql
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'enterprise'
ORDER BY table_name;

SELECT count(*) AS carrier_count FROM enterprise.carriers;
```

## PostgreSQL integration fixtures

1. Install the extra with `python -m pip install -e ".[postgres]"`.
2. Run the [fixture](../tests/fixtures/postgres.sql) as the owner of a dedicated test database.
3. Give a separate login `USAGE` on the two fixture schemas and `SELECT` on their tables. Set `SCHEMASHIELD_PG_DSN` to that login's connection string.

```powershell
python -m unittest discover -s tests -p test_postgres_pipeline.py -v
python -m schemashield ask-postgres --schema schemashield_demo "Which employees are on the Engineering team?"
python -m schemashield ask-postgres --schema schemashield_renamed "Which employees are on the Engineering team?"
```

The renamed fixture has the same rows and uses `display_name` for the employee name column. The PostgreSQL integration tests use that fixture to check schema changes, joins, bounded repair, and policy rejections.
