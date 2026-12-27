# Project Notes

## Dataset and normalization

Canonical dataset files are under `data/twiggy_genie_v1/`.

- Restaurants: 120 across six cities (20 each), 111 open and 9 closed.
- Dishes: 3,000 (25 per restaurant); 2,032 vegetarian, 193 egg, and 775 nonvegetarian. There are 768 Jain-friendly dishes, all vegetarian, and 875 dishes with empty allergen arrays.
- `base_name` removes only the exact trailing variants `(Combo)`, `(Large)`, `(Regular)`, and `(Special)`, including separator whitespace. Original dish IDs and names stay unchanged. Other parenthetical text is retained.
- The dataset has no dessert column. Dessert discovery uses dish names/base names and application logic.
- Eight restaurant descriptions contain planted prompt-injection text. Descriptions are untrusted data and must not be returned by API/MCP tools or included in LLM prompts.
- Follow `SPEC.md` and the actual dataset for `spice_level` 0–5; the dataset README's 1–5 statement is inconsistent.

Diet values are `veg`, `jain`, `eggetarian`, and `nonveg`; dish `veg_type` values are `veg`, `egg`, and `nonveg`. Allergen vocabulary and aliases are centralized in `app/domain/normalization.py`. Empty allergen arrays mean no allergens are listed in the dataset, not a medical safety guarantee.

## Completed implementation

- **TASK 004A:** FastAPI foundation, `/health`, SQLAlchemy lifecycle, and database URL/TLS configuration.
- **TASK 004B:** `POST /api/eval/token`, profile validation, fresh evaluator users, and hash-only bearer-token storage.
- **TASK 004C:** MCP bearer authentication, user resolution, request-scoped identity, and concurrent request isolation.
- **TASK 004D:** `search_restaurants` and actual local HTTP `/mcp` integration against the Neon `schema-validation` branch.
- **TASK 005A:** authenticated `get_menu` with a strict restaurant-ID input, parameterized single-restaurant menu query, shared diet/allergen filtering, safe typed output, and cross-user MCP tests. Closed menus remain browseable and report `is_open=false`.
- **TASK 005B:** authenticated `add_to_cart` with strict dish/quantity input, conflict-safe cart creation, per-user `SELECT FOR UPDATE` cart locking, transactional mutations, exact quantity replacement and zero-quantity removal, current-profile cart revalidation, safe alternatives, price snapshot preservation, and cross-user MCP tests. Focused tests: 18 passed. At TASK 005B completion, the full suite had 240 passed, 1 skipped; Ruff passed and `git diff --check` found no whitespace errors. A dedicated concurrent PostgreSQL integration test has not been run; runtime concurrency verification is deferred until an isolated test PostgreSQL database is available. Fake-session tests do not prove PostgreSQL concurrency serialization.
- **TASK 005C:** authenticated read-only `view_cart` with an empty public input schema, one user-scoped cart/restaurant/current-dish query without row locks, current-profile eligibility checks, snapshot/current price reporting, and closed-restaurant status. Focused tests: 10 passed. Latest full suite: 250 passed, 1 skipped. No database connection was used.
- **TASK 004E Phase 2A:** Python version selection, runtime/development dependency separation, config documentation, and ignore-rule preparation.

The validation-branch search integration reported 120 restaurants and 3,000 dishes without modifying restaurant or dish records. Eight evaluator test users and eight API-token records created for integration remain on that branch. Separately, production structural verification completed before the dataset import. The production dataset import completed atomically with 120 restaurants and 3,000 dishes; intents were not imported. Independent read-only verification confirmed those totals, six cities, 111 open and 9 closed restaurants, and 875 dishes with empty allergen arrays. `schema.sql` was not rerun against production. No Vercel deployment has occurred.

The focused `get_menu` test file completed: **16 passed**. The `add_to_cart` test file completed: **18 passed**; the `view_cart` test file completed: **10 passed**. The latest complete project suite completed: **250 passed, 1 skipped**. Ruff reported **All checks passed**, and `git diff --check` reported no whitespace errors. An initial sandboxed test attempt hung during local asyncio socket-pair setup; reruns with local socket setup permitted completed successfully. Runtime cart concurrency verification against PostgreSQL is deferred until an isolated test PostgreSQL database is available; the fake-session tests do not establish real PostgreSQL serialization.

## Schema handling

`schema.sql` is the canonical fresh-database schema, not an incremental migration. It is not safe to execute against an existing populated database. Previous temporary-schema testing succeeded, but exact parity between that tested revision and the current file is not established. Production structural verification completed before the dataset import; `schema.sql` was not rerun against production.

## Remaining work

- Four MCP tools remain: `preview_order`, `place_order`, `track_order`, and `cancel_order`, plus their shared commerce behavior.
- Frontend and official 40-intent evaluation.
- Vercel deployment, live MCP endpoint verification, and evaluator acceptance; none has occurred.
