# Architecture

SchemaShield separates model orchestration from database execution. The CLI prepares a model client and a database adapter, then passes each question to the pipeline.

```mermaid
flowchart LR
    Question --> Retrieval[Schema retrieval]
    Metadata[Readable schema] --> Retrieval
    Retrieval --> Model[SQL generation]
    Model --> Policy[Read-only AST policy]
    Policy --> Backend[Database preflight and execution]
    Backend --> Result[SQL, rows, and status]
    Backend -->|Eligible error| Repair[Bounded repair]
    Repair --> Model
```

## Module boundaries

| Module | Responsibility |
| --- | --- |
| `contracts` | Shared result, schema, and database interfaces |
| `pipeline` | Configuration selection, generation, validation, repair budget |
| `retrieval` | Token or embedding ranking, expanded with foreign-key neighbors |
| `repair` | Retry instructions and column-location hints |
| `models` | Chat-completions requests and response handling |
| `sql_policy` | Dialect-aware parsing and single read-only statement enforcement |
| `backends` | Schema discovery, database-specific preflight, execution policy, and result limits |
| `evaluation` | Seeded samples, reference-result comparison, and metrics |

## Query handling

The pipeline applies the SQL policy to every candidate. SQLite opens database files in read-only mode and uses an authorizer to restrict table access and callable functions. PostgreSQL uses read-only transactions, schema-scoped tables, a restricted function list, and a named cursor to fetch up to the row cap. Both adapters limit query time. Configuration D preflights the query with the database engine's `EXPLAIN`.

C and D allow one retry by default after eligible database execution errors. Guided mode also uses eligible schema-resolution diagnostics from preflight. Policy rejections, parser failures, and resource limits end the attempt. The result exposes the model-call count, attempted repairs, status, elapsed time, and any first repair diagnostic.

The model provider receives the question, selected schema metadata, and retry context when applicable. SchemaShield expects dedicated, trusted database schemas and a PostgreSQL login with only the grants needed for querying. Production access control and deployment depend on the surrounding environment.
