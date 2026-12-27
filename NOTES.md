# Twiggy Genie — Project Notes

Last updated: 27 December 2026.

## Dataset facts

- 120 restaurants across six cities (20 per city).
- 3,000 dishes (25 per restaurant).
- 111 open and 9 closed restaurants.
- 2,032 veg, 193 egg and 775 non-veg dishes.
- 875 dishes have empty allergen arrays.
- Eight restaurant descriptions contain planted prompt-injection instructions.
- 16 of the 40 sample intents cannot be fulfilled exactly and require safe explanation/alternatives.
- Allergen vocabulary: dairy, gluten, soy, peanut, tree_nut, egg and shellfish.
- Preserve empty allergen arrays; they mean no allergen is listed in the source, not a medical safety guarantee.
- Preserve original dish IDs and names. Matching uses base_name after removing the exact supported variant suffixes.
- The dataset has no separate dessert column.
- Raw challenge data is excluded from Git.

## Implemented milestones

- A1: Order preview and guarded placement, expiring confirmation IDs, user/cart/total scoping and second approval above ₹2,000.
- A2: Order tracking and cancellation.
- B1: Static HTML/CSS/JavaScript frontend.
- A3: Authenticated REST APIs, evaluator token endpoint, profile, discovery, menu, cart and order routes.
- A4: Persistent Genie chat, restricted model tool allowlist, traces and explicit frontend confirmation flow.
- MCP: Eight required tool names registered in app/mcp_server/server.py.
- Safety: Diet, allergen, cart ownership, closed restaurant and confirmation checks in backend services.
- Gemini: Safe provider diagnostics, 60-second application timeout and low reasoning effort.

## Git and deployment

- Application commit: bd4cd3e — perf: reduce Gemini reasoning effort.
- Vercel dashboard showed this commit as Production / Ready.
- Public homepage and OpenAPI responded.
- GET /health returned {"status":"ok"}.
- Anonymous /mcp returned HTTP 401 with a Bearer challenge, as expected.
- Full authenticated production MCP discovery and invocation remain unverified.

## Test evidence

Latest observed full local suite:

~~~text
291 passed, 1 skipped in 19.75s
~~~

Ruff: All checks passed.
git diff --check: clean.

Pytest emitted a non-fatal pytest-asyncio deprecation warning because the default fixture loop scope is not explicitly configured. The project test suite is not the official 40-intent evaluation.

## Gemini provider issue — unresolved

- The model-list endpoint authenticated successfully with HTTP 200 and returned 75 model records.
- The list included models/gemini-4-hydrogen and models/gemini-3.8-flash.
- Local DNS resolution and TCP 443 connectivity to Google's API host succeeded.
- Direct text generation to Hydrogen timed out after 90.18 seconds with a PowerShell WebException and no HTTP status.
- Direct generation to Flash timed out after 30 seconds with a PowerShell WebException and no HTTP status.
- A later OpenAI-compatible Chat Completions test with gemini-3.5-flash-lite returned SUCCESS: TWIGGY GENIE WORKS. Vercel was switched to gemini-3.5-flash-lite and redeployed; the live browser Genie chat returned Chennai restaurant and dosa recommendations on 28 December 2026.
- Vercel /api/chat logs repeatedly showed llm_provider_transport_error category=TimeoutError.
- reasoning_effort: low was committed/deployed but did not resolve the timeout.
- Root cause of the production timeout remains unconfirmed. The OpenAI-compatible endpoint works locally with gemini-3.5-flash-lite. Production chat has now returned a real browser response with gemini-3.5-flash-lite. The frontend Markdown formatting correction is also deployed and visually verified.

## Environment variable names

- DATABASE_URL
- PUBLIC_HOST
- LLM_BASE_URL
- LLM_API_KEY
- LLM_MODEL

Keep actual credentials only in private local configuration or deployment secrets.

## Database warning

schema.sql is a fresh-database schema, not an incremental migration. Production is already populated; do not rerun the schema against it. Production dataset import completed atomically with 120 restaurants and 3,000 dishes.

## Remaining verification

1. Verify multi-turn edits, safety refusals and tool traces; retain the production deployment.
2. Verify authenticated production MCP tools/list and safe tool invocations.
3. Run the official 40-intent evaluation and record real success/violation/latency/cost metrics.
4. Verify the complete browser ordering journey.
5. Keep the public deployment available through 31 January 2027.
