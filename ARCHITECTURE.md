# Twiggy Genie Architecture

## Implemented

- **Application:** `app/main.py` exports the FastAPI application. Its lifespan owns the SQLAlchemy engine lifecycle and the MCP session manager. `/health` remains a public health route.
- **Configuration and database:** `app/config.py` loads the root `.env` for local defaults with `override=False`; operating-system and deployment environment values take precedence. `app/db.py` creates a synchronous SQLAlchemy engine and independent sessions. Database work from async MCP authentication is offloaded to a worker thread.
- **Evaluator tokens:** `POST /api/eval/token` validates and normalizes a profile, creates a user and random bearer token, and persists only the token's lowercase SHA-256 digest.
- **MCP authentication:** `app/mcp_server/auth.py` verifies bearer tokens and resolves the user. Authentication context is request-scoped; no mutable process-global user identity is used.
- **MCP transport:** `app/mcp_server/server.py` serves stateless Streamable HTTP at the exact public path `/mcp`.
- **Restaurant search:** the MCP tool uses Pydantic input/output schemas, a shared restaurant-search service, and a restaurant repository. Queries use SQLAlchemy parameters and apply the authenticated user's profile restrictions. Restaurant descriptions and opening-hours text are excluded from results.
- **Menu lookup:** the authenticated `get_menu` MCP tool accepts one restaurant ID, reads the caller identity from the request-scoped bearer auth context, and applies the shared diet/allergen predicate to that restaurant's dishes. Its parameterized repository query omits description and opening-hours columns; closed restaurants remain browseable and are marked closed.
- **Dataset tooling:** `scripts/import_dataset.py` validates the canonical JSON dataset and provides guarded validation, dry-run, and import modes.
- **Schema:** `schema.sql` defines the canonical fresh-database schema with 11 tables. It is not an incremental migration and is not safe to execute against an existing populated database.

## Validation evidence and limits

The local `/mcp` endpoint was exercised with the official MCP Streamable HTTP client against the Neon `schema-validation` branch. Search verification reported 120 restaurants and 3,000 dishes; no restaurant or dish records were changed. Eight evaluator test users and eight token records remain on that branch.

That integration verifies application behavior against the validation database. Separately, production structural verification completed before the dataset import. The import completed atomically with 120 restaurants and 3,000 dishes; intents were not imported. Independent read-only checks confirmed 6 cities, 111 open and 9 closed restaurants, and 875 dishes with empty allergen arrays. `schema.sql` was not rerun against production. These checks do not establish deployment readiness.

The focused `get_menu` test file completed with 16 passed, and the full suite completed with 222 passed and 1 skipped in ordinary Windows PowerShell. Ruff reported **All checks passed**; `git diff --check` reported no whitespace errors. The Codex Windows runner previously hung during asyncio socket-pair setup; this was not a failed test run.

## Planned

- Six remaining MCP tools: cart operations, preview, confirmation, order placement, tracking, and cancellation as specified by `SPEC.md`.
- Shared commerce services and persistent agent behavior for the remaining flows.
- Frontend and official 40-intent evaluation.
- Vercel deployment, live MCP endpoint verification, and evaluator acceptance. None has occurred.
