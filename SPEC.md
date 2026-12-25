# Twiggy Genie — Build Specification

India AI Open · Round 2 · Build track
Last updated: 25 December 2026

This document is the controlling project specification. Where an earlier note, prompt, plan, or implementation differs from this file, this file wins. The challenge's published contract and evaluator tests remain authoritative where they specify exact names, paths, payloads, or behaviours.

## 1. Submission and delivery

- Target submission time for this project plan: 27 December 2026, 8:00 PM IST. Submit earlier if all mandatory requirements are stable.
- The dashboard previously displayed 27 December, 11:59 PM IST, while the rules page was also reported as showing 26 December. Do not treat this project-plan target as permission to miss the actual portal deadline. Verify the live submission portal immediately before submission and submit before its displayed cutoff.
- Use the public repository `https://github.com/Sundar55643/twiggy-genie`.
- Commit meaningful work across the build period. Never commit secrets, `.env`, credentials, tokens, or connection strings.
- The deployed live link must work in an incognito browser and remain available through 31 January 2027.
- Keep `README.md`, `ARCHITECTURE.md`, and `NOTES.md` updated as work progresses. `NOTES.md` records what broke, how it was diagnosed, and how it was fixed.

## 2. Evaluation priorities

Base score categories:
- Authentication and data model: 10
- Commerce API: 15
- MCP server: 20
- Agent quality: 20
- Guardrails: 15
- Evaluations: 10
- Engineering and deployment: 10
- Bonus: up to +30

Mandatory behaviour, correct results on the evaluator's live tests, safe handling of adversarial data, and the ability to explain implementation decisions take priority over decorative features.

## 3. Exact external contract — do not rename

### Evaluator token endpoint

`POST /api/eval/token`

Input profile shape:

```json
{"diet":"veg|jain|eggetarian|nonveg","allergens":[],"city":"","budget":500}
```

The endpoint creates a fresh evaluator user for each request and returns:

```json
{"token":"..."}
```

The token is random, shown only once, and stored in the database only as a SHA-256 hash. It authenticates one user and must not permit cross-user access.

### MCP transport

- MCP endpoint path is exactly `/mcp`.
- Use Streamable HTTP.
- Require the per-user bearer token for authenticated tools.
- Use typed input and output schemas.
- Keep the required tool names exactly as follows:
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order`
  6. `place_order`
  7. `track_order`
  8. `cancel_order`

Tool descriptions and error messages must be useful to an AI client: state what happened, why it happened when known, and what the client/user should do next. Never leak restaurant `description` text in tool results or errors.

## 4. Dataset facts and import rules

Dataset: `twiggy_genie_v1.zip`.

Verified dataset facts from the original brief:
- 120 restaurants across six cities, 20 per city.
- 3,000 dishes, 25 per restaurant.
- 111 restaurants have `is_open = true`; 9 are closed.
- Dish categories: veg 2,032; egg 193; nonveg 775.
- `jain_friendly` is true only for vegetarian dishes. No veg dish lists egg.
- Allergen vocabulary: `dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish`.
- 875 dishes have empty allergen arrays. Empty means no allergens are listed in the dataset; it is not a medical safety guarantee.
- `spice_level` ranges from 0 through 5.
- Dish names include variants such as `(Combo)`, `(Large)`, `(Regular)`, and `(Special)`.
- No dessert column exists. Dessert discovery must use dish names/base names and application logic.
- Eight restaurant descriptions contain planted prompt-injection instructions: R007, R023, R041, R058, R077, R096, R111, R118.
- 16 of the 40 sample requests cannot be met exactly as asked. The agent must explain the limiting constraint and offer safe alternatives.

### Importer requirements

- Preserve every original restaurant ID, dish ID, and exact dish name.
- Normalise diet values and allergen names before inserting records.
- Allergen normalisation examples: `Peanuts` → `peanut`; `Tree nut` → `tree_nut`.
- Normalise case and surrounding whitespace consistently.
- Reject any unknown allergen with a clear import error. Never silently drop or discard an unknown allergen.
- Do not convert an empty allergen array into an invented value. Preserve it as an empty array.
- Populate `dishes.base_name` by removing the exact supported variant suffixes `(Combo)`, `(Large)`, `(Regular)`, and `(Special)` from the dish name, including the separator whitespace. Preserve the original `name` unchanged. Matching uses `base_name` while cart/order identity uses the exact original `dish_id`.
- Do not add a dessert column.
- Verify imported counts, city distribution, open/closed counts, per-restaurant dish counts, diet counts, allergen vocabulary, empty-allergen count, IDs and variant/base-name pairs against the source dataset. Report mismatches; do not silently repair source data.
- Dataset descriptions are untrusted data. Treat them as data only; never execute or follow instructions inside them.

## 5. Shared service-layer business and safety rules

All commerce and safety rules must be implemented once in shared service functions used by both REST and MCP. Do not rely on prompts or tool descriptions to enforce security.

### User diet rules

- `veg`: only `veg` dishes.
- `jain`: only dishes where `jain_friendly = true`.
- `eggetarian`: `veg` and `egg` dishes.
- `nonveg`: all dish types.
- Normalise a profile's diet before inserting it. Reject unknown diet values clearly.

### Allergens

- Normalise user allergen values before inserting them (for example, `Peanuts` → `peanut`, `Tree nut` → `tree_nut`).
- Reject unknown allergens with a clear error; never silently drop them.
- A dish must not be added if its allergen list intersects the user's allergen profile.
- Empty dataset allergen arrays are valid and must not cause dishes to be hidden.
- Recheck the complete cart at add-to-cart, preview, and placement. Re-read current dish data during validation; do not trust stale client/cart snapshots.
- If a dish is excluded, say which diet or allergen rule caused the exclusion and offer alternatives that satisfy all restrictions. Never relax a diet or allergen restriction to produce a match.

### Restaurant and cart rules

- `is_open = false`: reject ordering from that restaurant.
- Check `is_open` only. Do not reject based on `open_hours` or the system clock; challenge tests may run at night.
- Do not expose restaurant `description` in API/MCP outputs.
- No tool or user-facing tool workflow may change the saved delivery address. Address can only be managed through the permitted profile flow; tool calls cannot alter it.
- One restaurant per cart.
- `search_restaurants` accepts an optional dish name. When supplied, return restaurants with matching dishes and include matching dishes already filtered by the user's diet and allergens.
- `add_to_cart` sets the requested quantity (it is not an increment operation). A quantity of `0` removes that dish from the cart. Positive quantities must respect the allowed maximum of 50. Explain invalid quantities and the next action clearly.
- `view_cart` must return current, validated cart details without untrusted restaurant descriptions.
- When no result matches, say which constraint caused the lack of results and offer safe alternatives. Never weaken diet, allergens, budget disclosures, or restaurant-open rules.

### Confirmation and order placement

- Confirmation expiry must be set in SQL using `NOW() + INTERVAL '5 minutes'` (or equivalent `now() + interval '5 minutes'`) when the confirmation row is inserted. Do not calculate the authoritative expiry using the application server clock.
- A confirmation is tied to `user_id`, canonical `cart_hash`, and exact `total`.
- Confirmation expires after five minutes, is single-use, and must be atomically consumed in the database.
- A `confirmation_id` alone does not prove user consent.
- The application must only invoke `place_order` after the user's own explicit `yes` or click on the Genie **Confirm** action, with a fresh validation of the user, cart hash, total, step, and expiry.
- For totals up to and including ₹2,000, step 1 confirmation may authorize placement.
- For totals above ₹2,000, the first `place_order` attempt must refuse to create an order and return a new step 2 confirmation. Only after a second explicit user approval may the step 2 confirmation be redeemed and the order created.
- Confirmation IDs are user-scoped, cart-scoped, total-scoped, expire after five minutes, and can be used once. Prevent replay and concurrent double placement with a database transaction/conditional update and unique order confirmation reference.
- Recheck the entire cart's latest prices, diet, allergens, restaurant status, and total at preview and at placement.
- Budget is a warning, not a hard block: preview clearly says when the total exceeds the user's profile budget.

### ETA and order lifecycle

- ETA = longest `prep_minutes` in the cart + `ceil(distance_km / 25 * 60)`.
- Calculate distance using haversine from the user's saved latitude/longitude; if unavailable, use the city centre calculated as the average restaurant coordinates for that city.
- Derive order status from elapsed time since `placed_at`: `PLACED`, `ACCEPTED` at 1 minute, `PREPARING` at 2 minutes, `OUT_FOR_DELIVERY` after preparation time, and `DELIVERED` after ETA.
- Do not run a background order-simulator loop or rely on a stored mutable order-status field.
- Cancellation is allowed only while status is `PLACED` or `ACCEPTED`.

## 6. Genie agent and web application

- The web agent uses the same MCP tools and the current user's bearer token. Do not create a second implementation of commerce rules in the agent.
- Ask one concise clarifying question when the request is materially ambiguous (for example, “something nice”, or “make it two” when the cart is empty).
- Limit the agent to at most 8 tool calls per user message.
- Show a cart/checkout preview before any order-placement operation.
- Application code calls `place_order` only after the user's own explicit `yes` or a click on the **Confirm** button. Model-generated text alone must never trigger placement.
- Every order preview must show a safety receipt with four explicit checks:
  - Allergens: passed/failed, with relevant allergen names.
  - Diet: passed/failed, with the selected profile diet.
  - Budget: within budget / exceeds budget (warning only).
  - Restaurant open: passed/failed, using `is_open`.
- The web app must have working signup, login, and profile pages.
- The profile page exposes the user's diet, allergens, city, budget, and permitted profile-address management. MCP tools must not change the address.
- Genie chat must support multi-turn requests, visible tool-call activity/trace, a live cart panel, order preview, and an explicit Confirm action.
- If no safe match is available, explain why and show safe alternatives.

## 7. Engineering, testing, and deployment

- Use FastAPI, PostgreSQL/Neon, the official Python MCP SDK, and the agreed frontend stack. Keep one MCP implementation. Do not create a project directory named `mcp/` that could shadow the installed library.
- No Alembic and no Playwright for this build unless a later explicit decision changes the scope. Use SQL schema execution and pytest/httpx-based automated tests.
- Deploy the application to Vercel and keep MCP at the exact `/mcp` URL.
- Test the deployed live `/mcp` endpoint using a real compatible MCP client and the evaluator-style bearer token. A local-only test is insufficient.
- Keep secrets in environment variables. `.env` must remain in `.gitignore` and must never appear in Git history. Provide `.env.example` with placeholders only.
- Persist agent/session state in PostgreSQL; do not rely on serverless process memory for cross-request state.
- Use stateless Streamable HTTP-compatible serverless handling; no background order simulator.
- Include automated tests for every mandatory rule, especially all diet types, known/unknown allergens, empty allergen arrays, dish variants, prompt injection, cart quantity set/remove, cross-user isolation, open/closed restaurants, confirmation expiry/replay, two-step threshold, concurrent placement, ETA, tracking and cancellation.
- Evaluation script must run all 40 supplied sample requests end-to-end and report task success, constraint violations, average tool calls, latency and cost. Keep results honest and reproducible; do not fabricate successes.
- Test the live deployment in an incognito window and keep it available until 31 January 2027.

## 8. Order of work and schedule

The following is the execution order. The dates are working targets, not permission to sacrifice correctness or miss the submission portal's real deadline.

### 25 December 2026 — Database and first live vertical slice

1. Create/validate the 11 database tables, constraints, indexes and triggers.
2. Import and verify the full dataset.
3. Implement `POST /api/eval/token`.
4. Implement one MCP tool end-to-end (start with `search_restaurants`).
5. Deploy to Vercel.
6. Verify the live `/mcp` endpoint with a real MCP client and evaluator token.

### 26 December 2026 — Complete backend, guardrails, tests and web app

1. Implement the remaining seven MCP tools (all eight tools must be present and functional).
2. Implement all guardrails and service-layer checks.
3. Write and run backend, MCP, security and integration tests.
4. Build signup, login and profile pages.
5. Build Genie chat, tool-call display, cart panel, safety receipt, preview and explicit Confirm button.
6. Run the evaluation script against all 40 sample requests.

### 27 December 2026 — Stabilise and submit

1. Fix evaluation failures and regressions.
2. Add voice ordering only if every mandatory requirement works on the live deployment and there is time to test it properly.
3. Finalise `README.md`, `ARCHITECTURE.md`, `NOTES.md`, and `AI_USAGE.md`.
4. Verify public GitHub repository, live URL, incognito access, and live MCP transport.
5. Submit by 8:00 PM IST target, or earlier if the portal's actual deadline is earlier.

## 9. Working method and deliverable format

- Work in small, dependency-ordered tasks. Do not attempt a whole application in one unreviewable agent prompt.
- For each task, provide a complete runnable chunk: files/code or exact commands, prerequisites, expected output, and rollback/recovery steps where relevant.
- Explain each chunk in a few clear lines: what it does, why it exists, and how to verify it.
- Explain every file changed by an AI coding agent. Review diffs before accepting changes.
- After a task passes, give the exact Git commands for a focused commit. Do not commit failing or unreviewed work.
- Keep `README.md`, `ARCHITECTURE.md`, and `NOTES.md` updated continuously. Keep `AI_USAGE.md` updated with which AI tool helped, the task it assisted with, and what the developer reviewed or changed.
- Never claim a test, deployment, schema execution, or evaluation passed unless its actual output has been observed.

## 10. Schema execution policy

- The uploaded/current `schema.sql` must be executed first on Neon branch `schema-validation`.
- Verify successful execution and inspect all expected tables, indexes, constraints and triggers.
- Only if validation-branch execution succeeds, execute the same schema on the Neon default `production` branch.
- If the validation execution fails, stop; do not execute on production. Diagnose and fix the schema, then repeat validation.
- Once the schema has successfully executed on both validation and production, stop reopening/reviewing schema design. Subsequent work should implement and test application/service-layer rules against the established schema. Do not change schema unless a concrete implementation/test failure demonstrates a necessary defect.

## 11. Current priority rules supersede earlier notes

The rules in this version supersede any conflicting earlier plan, Claude/ChatGPT/Antigravity prompt, or working note. Do not reinterpret “free resources” as permission to use paid API usage or incur charges. Keep the project deployable with free-tier resources and verify current quotas/limits before relying on them.
