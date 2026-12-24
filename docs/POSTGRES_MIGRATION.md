# Migrating AAISE from SQLite (POC) to PostgreSQL (Production)

This guide moves an existing AAISE SQLite database to PostgreSQL. Local/POC
installations continue to use SQLite by default; staging and production must
use a PostgreSQL (or another approved production RDBMS) `DATABASE_URL`.

## 1. Prerequisites

- Docker Desktop / Docker Engine is running and Linux containers are enabled.
- Run commands from the repository root.
- Install the project environment and PostgreSQL driver:

  ```powershell
  .\.venv\Scripts\python.exe -m pip install "psycopg[binary]>=3.2.0"
  ```

  On Linux/macOS, use `./.venv/bin/python` instead.

## 2. Start PostgreSQL 16 with Docker Compose

The Compose service key is `postgres` and its container name is
`aaise-postgres`:

```powershell
docker compose up -d postgres
docker compose ps
docker exec aaise-postgres pg_isready -U aaise -d aaise
```

Expected health output contains `accepting connections`.

The service publishes PostgreSQL only on `127.0.0.1:5432`. Do not open
`http://127.0.0.1:5432` in a browser; PostgreSQL is not an HTTP service.

## 3. Configure the database

For local testing in the current PowerShell session:

```powershell
$env:DATABASE_URL="postgresql+psycopg://aaise:aaise_dev_password@127.0.0.1:5432/aaise"
$env:AAISE_ENV="development"
```

For a persistent local configuration, add the equivalent values to the
ignored `.env` file. Never commit real passwords, JWT secrets, bootstrap
secrets, or provider API keys.

For staging/production, also configure strong non-default values for
`POSTGRES_PASSWORD`, `AAISE_JWT_SECRET`, and `AAISE_BOOTSTRAP_SECRET`. The
application refuses to start in staging/production with SQLite or missing
required authentication secrets.

## 4. Run Alembic migrations on PostgreSQL

Use the same interpreter that has the project dependencies installed:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

The log must say `Context impl PostgresqlImpl`. If it says `SQLiteImpl`,
`DATABASE_URL` was not applied to that process.

## 5. Transfer existing SQLite data

The utility reads the source database in foreign-key order. Always run a
dry-run first:

```powershell
.\.venv\Scripts\python.exe scripts\migrate_sqlite_to_postgres.py `
  --source sqlite:///./data/aaise.db `
  --target "$env:DATABASE_URL" `
  --dry-run
```

Review the reported table and row counts. If they are correct, run the
transfer:

```powershell
.\.venv\Scripts\python.exe scripts\migrate_sqlite_to_postgres.py `
  --source sqlite:///./data/aaise.db `
  --target "$env:DATABASE_URL"
```

The transfer is safe to re-run for primary-key duplicates because it uses
`ON CONFLICT DO NOTHING`. Take a backup before a production migration. The
pre-seeded `auth_bootstrap_state` and `token_budget_ledger` rows must be
verified after migration because an existing target row is intentionally not
overwritten by that conflict policy.

## 6. Verify data in PostgreSQL

Using `psql`, DBeaver, or another PostgreSQL client, connect with:

```text
Host:     127.0.0.1
Port:     5432
Database: aaise
Username: aaise
Password: the value configured in POSTGRES_PASSWORD
```

Run representative checks:

```sql
SELECT version_num FROM alembic_version;
SELECT COUNT(*) FROM projects;
SELECT COUNT(*) FROM users;
SELECT COUNT(*) FROM workflow_runs;
SELECT COUNT(*) FROM messages;
SELECT * FROM auth_bootstrap_state;
SELECT * FROM token_budget_ledger;
```

The Alembic version must be the current head, and the important row counts
should match the SQLite dry-run/source counts. Check the two singleton tables
against SQLite explicitly if the source already had bootstrap or token-budget
state.

## 7. Run the live PostgreSQL proof

This test creates an isolated temporary PostgreSQL 16 container, verifies the
full migration and API/repository query surface, tests SQLite-to-PostgreSQL
parity, and removes the temporary container in `finally`:

```powershell
.\.venv\Scripts\python.exe -m pytest `
  tests/integration/test_postgres_migrations_live.py -v -s
```

## 8. Start AAISE against PostgreSQL

Keep `DATABASE_URL` set in the same shell used to start the backend:

```powershell
.\.venv\Scripts\python.exe run_backend.py
```

Then verify:

- `GET /api/v1/health`
- `GET /api/v1/auth/status`
- a project/list query from the AAISE UI or API

Do not run `docker compose down -v` on a database containing data; the `-v`
flag removes the persistent PostgreSQL volume.
