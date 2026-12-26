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
- **TASK 004E Phase 2A:** Python version selection, runtime/development dependency separation, config documentation, and ignore-rule preparation.

The actual validation-branch search integration reported 120 restaurants and 3,000 dishes. It did not modify restaurant or dish records. Eight evaluator test users and eight API-token records created for integration remain on that branch. No production database has been verified and no Vercel deployment has occurred.

Latest full pytest outcome reported by the user from ordinary PowerShell: **183 passed, 1 skipped**. Ruff passed. The skipped test is the optional importer database integration test. Pytest async tests hung in the Codex Windows execution environment during local socketpair/event-loop initialization; the full suite succeeded when run directly from ordinary PowerShell.

## Schema handling

`schema.sql` is the canonical fresh-database schema, not an incremental migration. It is not safe to execute against an existing populated database. Previous temporary-schema testing succeeded, but exact parity between that tested revision and the current file is not established. The validation branch's application integration does not prove every DDL constraint or trigger was executed from the exact current file. Production schema execution remains unverified.

## Remaining work

- Seven MCP tools beyond `search_restaurants` and their shared commerce behavior.
- Frontend and official 40-intent evaluation.
- Independent production database/schema readiness verification.
- Vercel deployment preparation and deployment; nothing has been deployed.
