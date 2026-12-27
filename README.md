# Twiggy Genie

MCP-powered food discovery and ordering platform for India AI Open — Round 2.

## Current status

- FastAPI foundation and `GET /health`: complete.
- `POST /api/eval/token`: complete. It creates a user profile and returns a random bearer token; only its lowercase SHA-256 digest is stored.
- MCP bearer authentication: complete, with identity scoped to each request.
- `search_restaurants`: complete and verified through the local HTTP `/mcp` endpoint against the Neon `schema-validation` branch.
- `get_menu`: implemented with authenticated-user diet/allergen filtering, typed safe output, and unit/MCP isolation tests.
- `add_to_cart`: implemented with authenticated cart ownership, exact quantity replacement/removal, current-profile revalidation, price snapshots, and safe MCP output. It uses conflict-safe cart creation, `SELECT FOR UPDATE` cart-row locking, and transactional cart mutations.
- `view_cart`: implemented as an authenticated read-only cart view with current price, profile eligibility, and restaurant status checks.
- Completed MCP tools (4): `search_restaurants`, `get_menu`, `add_to_cart`, and `view_cart`.
- Remaining MCP tools (4): `preview_order`, `place_order`, `track_order`, and `cancel_order`.
- `add_to_cart` focused tests: 18 passed, including authentication, cross-user isolation, generic errors, exact quantity behavior, and safe cart validation. A dedicated concurrent PostgreSQL integration test has not been run; runtime concurrency verification is deferred until an isolated test PostgreSQL database is available. Fake-session tests do not establish PostgreSQL concurrency serialization.
- `view_cart` focused tests: 10 passed. The latest full project suite completed with 250 passed and 1 skipped.
- Production dataset import completed atomically: 120 restaurants and 3,000 dishes; intents were not imported. Independent read-only verification confirmed 6 cities, 111 open and 9 closed restaurants, and 875 dishes with empty allergen arrays. Production structure was verified before import; `schema.sql` was not rerun against production.
- Focused `get_menu` tests: 16 passed. Latest complete project suite: 240 passed, 1 skipped. Ruff reported **All checks passed**; `git diff --check` reported no whitespace errors. These runs completed in Windows PowerShell after local asyncio socket-pair setup was permitted.
- Eight evaluator test users and eight token records from integration testing remain on the validation branch.
- The four remaining MCP tools and the frontend are pending. No Vercel deployment has occurred.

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

The focused `get_menu` test file completed with 16 passed, the `add_to_cart` test file with 18 passed, and the `view_cart` test file with 10 passed. The latest full suite completed with 250 passed and 1 skipped. Ruff reported **All checks passed** and `git diff --check` reported no whitespace errors. The sandboxed Codex runner initially hung during local asyncio socket-pair setup; rerunning with local socket setup permitted completed successfully. Production dataset import and read-only verification are complete. Vercel deployment, live MCP endpoint verification, and evaluator acceptance have not occurred.

The official 40-intent evaluation suite and frontend are still pending.
