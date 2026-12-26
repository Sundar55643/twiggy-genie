# Twiggy Genie

MCP-powered food discovery and ordering platform for India AI Open — Round 2.

## Current status

- FastAPI foundation and `GET /health`: complete.
- `POST /api/eval/token`: complete. It creates a user profile and returns a random bearer token; only its lowercase SHA-256 digest is stored.
- MCP bearer authentication: complete, with identity scoped to each request.
- `search_restaurants`: complete and verified through the local HTTP `/mcp` endpoint against the Neon `schema-validation` branch.
- `get_menu`: implemented with authenticated-user diet/allergen filtering, typed safe output, and unit/MCP isolation tests.
- Production dataset import completed atomically: 120 restaurants and 3,000 dishes; intents were not imported. Independent read-only verification confirmed 6 cities, 111 open and 9 closed restaurants, and 875 dishes with empty allergen arrays. Production structure was verified before import; `schema.sql` was not rerun against production.
- Focused `get_menu` tests: 16 passed. Complete project suite: 222 passed, 1 skipped. Ruff reported **All checks passed**; `git diff --check` reported no whitespace errors. These runs completed in ordinary Windows PowerShell. The Codex Windows runner previously hung during asyncio socket-pair setup, but that was not a failed test run.
- Eight evaluator test users and eight token records from integration testing remain on the validation branch.
- The other six MCP tools and the frontend are pending. No Vercel deployment has occurred.

## Architecture

The FastAPI application is exported as `app` from `app/main.py`. The evaluator endpoint is available at `/api/eval/token`; the stateless MCP Streamable HTTP endpoint is mounted at `/mcp`. See [ARCHITECTURE.md](ARCHITECTURE.md) for implemented module boundaries and planned work.

Local development loads the project-root `.env` without overriding process-provided values. Copy `.env.example` to `.env` and replace placeholders locally; never commit `.env`. Vercel and other deployments must provide their own environment variables. The application requires a PostgreSQL URL with an explicitly allowed TLS setting; details are in `app/config.py`.

## Dataset and schema

The canonical source dataset is under `data/twiggy_genie_v1/`. `scripts/import_dataset.py --validate-only` validates the local JSON files without connecting to a database; `--dry-run` prints an import plan without writes. Import safety checks are documented in the script and its tests.

`schema.sql` is the canonical **fresh-database schema**, not an incremental migration. It is not safe to execute against an existing populated database. Production structural verification completed before the dataset import, and `schema.sql` was not rerun against production. Dataset and structural verification do not establish deployment readiness.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app scripts tests
```

The focused `get_menu` test file completed with 16 passed, and the full suite completed with 222 passed and 1 skipped in ordinary Windows PowerShell. Ruff reported **All checks passed** and `git diff --check` reported no whitespace errors. The Codex Windows runner previously hung during asyncio socket-pair setup; the tests completed successfully in the ordinary PowerShell terminal. Production dataset import and read-only verification are complete. Vercel deployment, live MCP endpoint verification, and evaluator acceptance have not occurred.

The official 40-intent evaluation suite, remaining MCP tools, commerce flows, and frontend are still pending.
