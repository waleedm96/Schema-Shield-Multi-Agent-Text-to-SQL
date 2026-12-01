SCHEMASHIELD PROJECT ARCHIVE

Open the SchemaShield folder after extraction. It contains the Flask dashboard, tests, reports,
Spider development data, enterprise schema and seed SQL, and the local Windows model runtime.

Start on Windows with PostgreSQL port 55432 and dashboard port 8050 available.
Run these commands in PowerShell from the extracted SchemaShield folder.

  python -m venv .venv
  .\.venv\Scripts\python.exe -m pip install -e ".[dashboard]"
  .\.venv\Scripts\python.exe scripts\enterprise_db.py setup
  .\.venv\Scripts\python.exe scripts\enterprise_db.py dashboard

Open http://127.0.0.1:8050. Setup initializes a new local cluster and generates new credentials.
The source seed files recreate the enterprise dataset. Stop the cluster when you are finished.

  .\.venv\Scripts\python.exe scripts\enterprise_db.py stop

Exact PostgreSQL data snapshot

The SQL in database/backup/schemashield_enterprise.sql contains the DDL, table data, and
indexes, without roles or passwords. Import it into an empty PostgreSQL database with psql.

  psql -v ON_ERROR_STOP=1 -d YOUR_DATABASE -f database/backup/schemashield_enterprise.sql

The adjacent backup manifest lists row counts and the SHA-256 checksum of the SQL snapshot.
The source Windows virtual environment, local credentials, working PostgreSQL cluster, and
dashboard audit history are excluded.

The benchmark report is in docs/reports. The database guide is docs/enterprise-database.md.
