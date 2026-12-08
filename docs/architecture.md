# Architecture

SchemaShield separates model orchestration from database execution. The CLI prepares a model client and a database adapter, then passes each question to the pipeline.

The pipeline implements the six-stage framework from the project proposal (`docs/reference/SchemaShield_MLTA_Proposal.pdf`) as six cooperating components, each with its own responsibility, prompt, and failure mode:

```mermaid
flowchart LR
    Question --> Retrieval[Retrieval]
    Metadata[Readable schema] --> Retrieval
    Retrieval --> Planner[Planner]
    Planner --> Generator[Generator]
    Generator --> Gatekeeper[Gatekeeper]
    Gatekeeper --> Sandbox[Sandbox]
    Sandbox --> Result[SQL, rows, and status]
    Sandbox -->|Eligible error| Repair[Repair Agent]
    Repair --> Generator
```

## Proposal components to code

| Diagram box | Role | Implementation |
| --- | --- | --- |
| Retrieval | Select relevant tables and foreign-key neighbors from the schema | `retrieval.py::SchemaRetriever.select` |
| Planner | A distinct LLM call that drafts a short query strategy (tables, join path, filters) from the retrieved schema, before any SQL is written | `pipeline.py::PLANNER_PROMPT`, called in `SchemaShield.answer` |
| Generator | An LLM call that turns the question (and, when present, the plan) into one candidate SQL statement | `pipeline.py::SYSTEM_PROMPT` / `PREVIEW_SYSTEM_PROMPT`, called in the same method |
| Gatekeeper | Dialect-aware parsing plus AST-level enforcement that only a single read-only statement proceeds to execution | `sql_policy.py::parse_read_query`, `is_read_only` |
| Sandbox | Database-specific read-only execution: SQLite's authorizer and read-only file mode, PostgreSQL's read-only transactions and scoped function allowlist | `backends/sqlite.py`, `backends/postgres.py` |
| Repair Agent | A separately prompted retry, on its own dedicated model, that rewrites a failed candidate using the database's own error message, bounded to one attempt by default | `repair.py::REPAIR_PROMPT`, `repair_context`; the retry loop in `pipeline.py::SchemaShield.answer` |

The Planner and Generator are deliberately two separate model calls rather than one combined prompt: the Planner never sees SQL syntax in its own instructions and is scored only on an unstructured strategy, while the Generator is scored only on producing one valid statement. This keeps each call's responsibility narrow and lets the plan be inspected on its own (`Result.plan`) independently of the SQL it produced.

Generator/Planner and Repair Agent are also two separate *model instances*, not just two prompts against the same weights: `SchemaShield.__init__` takes an independent `repair_model` (defaulting to the Generator's model only for backward compatibility when one isn't supplied). The shipped default pairs Qwen2.5-Coder-3B-Instruct for Generator/Planner with the smaller Qwen2.5-Coder-1.5B-Instruct for Repair, each served from its own llama.cpp endpoint -- see `docs/operations.md` for the two sets of environment variables and `docs/evaluation.md` for why a different model family (Llama-3.2-3B-Instruct) was tried for the Repair role and rejected.

The Repair model also serves one more role beyond repairing failed candidates: preview drafting (`answer(..., dry_run=True)`, used by the dashboard's "ask" flow to show a destructive statement before it can be run) routes through it on every attempt, not just the Generator. The 3B Generator model reliably refuses to even draft some destructive statements in preview mode, even though drafting never executes anything -- see "The 3B Generator refuses to draft destructive preview SQL" in `docs/evaluation.md` for the evidence and the trade-off this introduces.

The Planner is implemented and tested, but it is **opt-in** (`SchemaShield.answer(..., plan=True)`, or `--plan` on the CLI) rather than wired into any of the four benchmarked configurations below. The ablation in `docs/evaluation.md` found it costs execution accuracy at this project's model scale (two independent attempts, both regressions), so the configuration that ships -- and the one the dashboard and CLI use by default -- does not call it. The component exists to satisfy the proposal's architecture and is exercised by its own tests and its own documented experiment, not folded into the headline A-D numbers.

## Module boundaries

| Module | Responsibility |
| --- | --- |
| `contracts` | Shared result, schema, and database interfaces |
| `pipeline` | Configuration selection, planning, generation, validation, repair budget |
| `retrieval` | Token or embedding ranking, expanded with foreign-key neighbors |
| `repair` | Retry instructions and column-location hints |
| `models` | Chat-completions requests and response handling |
| `sql_policy` | Dialect-aware parsing and single read-only statement enforcement |
| `backends` | Schema discovery, database-specific preflight, execution policy, and result limits |
| `evaluation` | Seeded samples, reference-result comparison, and metrics |

## Configurations as an ablation over these stages

Each lettered configuration in `pipeline.py::CONFIGS` turns stages on cumulatively, matching the proposal's section 3 definitions exactly, so the four-way comparison is literally an ablation of the diagram above:

| Config | Retrieval | Generator | Repair Agent | Preflight (Gatekeeper + Sandbox dry-check) |
| --- | --- | --- | --- | --- |
| A — direct prompting | off (full schema) | on | off | off |
| B — schema-aware retrieval | on | on | off | off |
| C — retrieval with self-correction | on | on | on | off |
| D — complete framework | on | on | on | on |

The Gatekeeper itself (parsing and the read-only AST check) is not optional in any configuration — every candidate, in every configuration, passes through `parse_read_query` before it can reach the Sandbox. What configuration D adds on top of C is the preflight `EXPLAIN` pass, which lets schema-resolution errors (not just execution errors) trigger the Repair Agent. The Planner is a fifth, independent switch (`plan=True`) layered on top of any of A-D; it is off in the numbers above for the reason given in the previous section.

## Query handling

The pipeline applies the SQL policy to every candidate. SQLite opens database files in read-only mode and uses an authorizer to restrict table access and callable functions. PostgreSQL uses read-only transactions, schema-scoped tables, a restricted function list, and a named cursor to fetch up to the row cap. Both adapters limit query time. Configuration D preflights the query with the database engine's `EXPLAIN`.

C and D allow one retry by default after eligible database execution errors. Guided mode also uses eligible schema-resolution diagnostics from preflight. Policy rejections, parser failures, and resource limits end the attempt. The result exposes the model-call count, attempted repairs, status, elapsed time, the Planner's strategy text, and any first repair diagnostic.

The model provider receives the question, selected schema metadata, the plan (when `plan=True` is requested), and retry context when applicable. SchemaShield expects dedicated, trusted database schemas and a PostgreSQL login with only the grants needed for querying. Production access control and deployment depend on the surrounding environment.
