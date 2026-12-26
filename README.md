# Twiggy Genie

MCP-powered food discovery and ordering platform for India AI Open — Round 2.

## Current status

- FastAPI foundation and `GET /health`: complete.
- `POST /api/eval/token`: complete. It creates a user profile and returns a random bearer token; only its lowercase SHA-256 digest is stored.
- MCP bearer authentication: complete, with identity scoped to each request.
- `search_restaurants`: complete and verified through the local HTTP `/mcp` endpoint against the Neon `schema-validation` branch.
- Dataset: 120 restaurants and 3,000 dishes. The validation-branch search integration confirmed these counts; it did not change restaurant or dish records.
- Latest full test result reported from ordinary PowerShell: 183 passed, 1 skipped. Ruff passed.
- Eight evaluator test users and eight token records from integration testing remain on the validation branch.
- The other seven MCP tools and the frontend are pending. No Vercel deployment has occurred. Production database schema and dataset readiness are unverified.

## Architecture

The FastAPI application is exported as `app` from `app/main.py`. The evaluator endpoint is available at `/api/eval/token`; the stateless MCP Streamable HTTP endpoint is mounted at `/mcp`. See [ARCHITECTURE.md](ARCHITECTURE.md) for implemented module boundaries and planned work.

Local development loads the project-root `.env` without overriding process-provided values. Copy `.env.example` to `.env` and replace placeholders locally; never commit `.env`. Vercel and other deployments must provide their own environment variables. The application requires a PostgreSQL URL with an explicitly allowed TLS setting; details are in `app/config.py`.

## Dataset and schema

The canonical source dataset is under `data/twiggy_genie_v1/`. `scripts/import_dataset.py --validate-only` validates the local JSON files without connecting to a database; `--dry-run` prints an import plan without writes. Import safety checks are documented in the script and its tests.

`schema.sql` is the canonical **fresh-database schema**, not an incremental migration. It is not safe to execute against an existing populated database. Previous temporary-schema testing succeeded, but parity between that tested revision and the exact current file has not been established. Do not infer production readiness from validation-branch integration.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app scripts tests
```

The latest reported full-suite result is 183 passed and 1 skipped; the optional importer database integration test was skipped. Ruff passed. In the Codex Windows execution environment, pytest async tests encountered a local socketpair/event-loop hang; the full suite passed when run directly from ordinary PowerShell. No Vercel deployment or production database verification has occurred.

The official 40-intent evaluation suite, remaining MCP tools, commerce flows, and frontend are still pending.
