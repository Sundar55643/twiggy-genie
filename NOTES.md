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
- **TASK 004E Phase 2A:** Python version selection, runtime/development dependency separation, config documentation, and ignore-rule preparation.

The validation-branch search integration reported 120 restaurants and 3,000 dishes without modifying restaurant or dish records. Eight evaluator test users and eight API-token records created for integration remain on that branch. Separately, production structural verification completed before the dataset import. The production dataset import completed atomically with 120 restaurants and 3,000 dishes; intents were not imported. Independent read-only verification confirmed those totals, six cities, 111 open and 9 closed restaurants, and 875 dishes with empty allergen arrays. `schema.sql` was not rerun against production. No Vercel deployment has occurred.

The focused `get_menu` test file completed in ordinary Windows PowerShell: **16 passed**. The complete project suite completed there: **222 passed, 1 skipped**. Ruff reported **All checks passed**, and `git diff --check` reported no whitespace errors. The Codex Windows test runner previously hung during asyncio socket-pair setup; this was not a failed test run.

## Schema handling

`schema.sql` is the canonical fresh-database schema, not an incremental migration. It is not safe to execute against an existing populated database. Previous temporary-schema testing succeeded, but exact parity between that tested revision and the current file is not established. Production structural verification completed before the dataset import; `schema.sql` was not rerun against production.

## Remaining work

- Six MCP tools beyond `search_restaurants` and `get_menu`, plus their shared commerce behavior.
- Frontend and official 40-intent evaluation.
- Vercel deployment, live MCP endpoint verification, and evaluator acceptance; none has occurred.
