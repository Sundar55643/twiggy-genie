# Twiggy Genie Architecture

## Implemented

- **Application:** `app/main.py` exports the FastAPI application. Its lifespan owns the SQLAlchemy engine lifecycle and the MCP session manager. `/health` remains a public health route.
- **Configuration and database:** `app/config.py` loads the root `.env` for local defaults with `override=False`; operating-system and deployment environment values take precedence. `app/db.py` creates a synchronous SQLAlchemy engine and independent sessions. Database work from async MCP authentication is offloaded to a worker thread.
- **Evaluator tokens:** `POST /api/eval/token` validates and normalizes a profile, creates a user and random bearer token, and persists only the token's lowercase SHA-256 digest.
- **MCP authentication:** `app/mcp_server/auth.py` verifies bearer tokens and resolves the user. Authentication context is request-scoped; no mutable process-global user identity is used.
- **MCP transport:** `app/mcp_server/server.py` serves stateless Streamable HTTP at the exact public path `/mcp`.
- **Restaurant search:** the MCP tool uses Pydantic input/output schemas, a shared restaurant-search service, and a restaurant repository. Queries use SQLAlchemy parameters and apply the authenticated user's profile restrictions. Restaurant descriptions and opening-hours text are excluded from results.
- **Menu lookup:** the authenticated `get_menu` MCP tool accepts one restaurant ID, reads the caller identity from the request-scoped bearer auth context, and applies the shared diet/allergen predicate to that restaurant's dishes. Its parameterized repository query omits description and opening-hours columns; closed restaurants remain browseable and are marked closed.
- **Cart mutation:** the authenticated `add_to_cart` MCP tool derives ownership from the request-scoped bearer token, creates carts conflict-safely, and locks the caller's cart row with `SELECT FOR UPDATE` inside the mutation transaction. It revalidates current cart lines and the target dish against the latest profile. Quantities are set exactly or removed at zero; unit-price snapshots are preserved on quantity updates, and unsafe or stale lines block positive mutations. Outputs omit excluded dish details and sensitive restaurant text.
- **Cart view:** the authenticated `view_cart` tool has no user-supplied arguments and returns only the token owner's cart. A separate parameterized read query loads cart, safe restaurant fields, stored prices, and current dish data without `FOR UPDATE` or mutation statements. The service applies current diet/allergen rules, reports price differences and closed restaurants, and handles missing dish rows without fabricating dish details. Empty and missing carts share a zero-total representation.
- **Dataset tooling:** `scripts/import_dataset.py` validates the canonical JSON dataset and provides guarded validation, dry-run, and import modes.
- **Schema:** `schema.sql` defines the canonical fresh-database schema with 11 tables. It is not an incremental migration and is not safe to execute against an existing populated database.

## Validation evidence and limits

The local `/mcp` endpoint was exercised with the official MCP Streamable HTTP client against the Neon `schema-validation` branch. Search verification reported 120 restaurants and 3,000 dishes; no restaurant or dish records were changed. Eight evaluator test users and eight token records remain on that branch.

That integration verifies application behavior against the validation database. Separately, production structural verification completed before the dataset import. The import completed atomically with 120 restaurants and 3,000 dishes; intents were not imported. Independent read-only checks confirmed 6 cities, 111 open and 9 closed restaurants, and 875 dishes with empty allergen arrays. `schema.sql` was not rerun against production. These checks do not establish deployment readiness.

The focused `get_menu` test file completed with 16 passed, the `add_to_cart` file with 18 passed, and the `view_cart` file with 10 passed. The latest full suite completed with 250 passed and 1 skipped. Ruff reported **All checks passed**; `git diff --check` reported no whitespace errors. An initial sandboxed attempt hung during local asyncio socket-pair setup; the focused and full test runs completed when local socket setup was permitted. The cart code uses conflict-safe creation, cart-row `SELECT FOR UPDATE`, and transactional mutations, but no dedicated concurrent PostgreSQL integration test has been run. Runtime concurrency verification is deferred until an isolated test PostgreSQL database is available; fake-session tests do not prove real PostgreSQL concurrency serialization.

## Planned

- Four remaining MCP tools: `preview_order`, `place_order`, `track_order`, and `cancel_order` as specified by `SPEC.md`.
- Shared commerce services and persistent agent behavior for the remaining flows.
- Frontend and official 40-intent evaluation.
- Vercel deployment, live MCP endpoint verification, and evaluator acceptance. None has occurred.
