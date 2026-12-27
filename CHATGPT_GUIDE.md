# Twiggy Genie — ChatGPT / coding-agent handoff

## Project identity
Solo India AI Open Round 2 project: Twiggy Genie, an MCP-powered food discovery and ordering platform.

## Canonical links
- Repository: https://github.com/Sundar55643/twiggy-genie
- Production: https://twiggy-genie-gamma-silk.vercel.app/
- Health: https://twiggy-genie-gamma-silk.vercel.app/health
- OpenAPI: https://twiggy-genie-gamma-silk.vercel.app/openapi.json
- MCP: https://twiggy-genie-gamma-silk.vercel.app/mcp

## Work method
- Work sequentially, one task at a time. Give the user one next action and wait for actual output.
- Keep changes small and review exact diffs before accepting them.
- Never claim a test, deployment, tool call, database write or evaluation passed without seeing its result.
- Never request or reveal .env, API keys, bearer tokens, passwords or complete database URLs.
- Do not execute fresh-database schema.sql against populated production.
- Do not create production users, orders or other production records without the user's explicit approval.
- Never stage all files blindly. Preserve and inspect untracked files before committing.
- Keep required endpoint paths and MCP tool names exact.

## Current implementation
- A1: Order preview and placement with expiring confirmation, cart/total/user binding and second confirmation above ₹2,000.
- A2: Order tracking and cancellation.
- B1: Browser frontend.
- A3: Authenticated REST APIs, profile, commerce and evaluator token endpoint.
- A4: Persistent Genie chat, tool trace and explicit frontend approval flow.
- MCP source registers all eight required tools:
  search_restaurants, get_menu, add_to_cart, view_cart,
  preview_order, place_order, track_order, cancel_order.
- Neon production dataset import: 120 restaurants and 3,000 dishes.
- Vercel dashboard showed application commit bd4cd3e as Production / Ready.
- Latest full local tests: 291 passed, 1 skipped; Ruff and git diff --check passed.

## Current Git history
- 83ccd52: secure Genie chat integration.
- 10e4842: safe LLM provider diagnostics.
- a27a74b: provider timeout increased to 60 seconds.
- bd4cd3e: Gemini reasoning effort set to low.
- 07eaefe: final documentation update (README, architecture, AI usage, notes, .env.example).

## Critical unresolved issues
1. **Gemini inference:** Model-list request authenticated successfully (HTTP 200) and returned 75 models, including models/gemini-4-hydrogen and models/gemini-3.8-flash. Local DNS and TCP 443 succeeded. Direct OpenAI-compatible generation tests to Hydrogen (90 seconds) and Flash (30 seconds) ended with PowerShell WebException and no HTTP status. Vercel /api/chat shows llm_provider_transport_error category=TimeoutError. The 60-second application timeout and reasoning_effort: low did not fix the earlier Hydrogen timeout. A later OpenAI-compatible Chat Completions test using gemini-3.5-flash-lite succeeded locally and returned TWIGGY GENIE WORKS. Vercel was switched to gemini-3.5-flash-lite and the live browser Genie returned Chennai restaurant/dosa recommendations on 28 December 2026. The frontend Markdown renderer was also deployed; formatted headings, bold text and lists are visually verified.
2. **Authenticated remote MCP:** Anonymous /mcp returns HTTP 401 with Bearer challenge, as expected. A production authenticated MCP tools/list and tool invocation have not been completed/evidenced.
3. **Official evaluation:** The official 40-intent evaluation suite and success/violation/latency/cost report have not been completed/evidenced.
4. **Concurrency:** A dedicated real-PostgreSQL cart-concurrency integration test has not been run.

## Environment-variable names
- DATABASE_URL
- PUBLIC_HOST
- LLM_BASE_URL
- LLM_API_KEY (secret)
- LLM_MODEL

Real values belong only in private local .env or Vercel secrets. .env.example must contain placeholders only.

## Next priorities
1. Preserve the submission and verify that AccioJob accepted it.
2. Verify multi-turn edits, safety refusals, tool-call traces and the complete browser ordering journey.
3. Verify authenticated production MCP discovery and safe calls.
4. Run the official challenge evaluation and record genuine results.
5. Keep the production URL live through 31 January 2027.

## Important technical constraints
- Shared service-layer guardrails are authoritative; prompts are not the security boundary.
- User identity comes from bearer auth context, not model-supplied IDs.
- Restaurant description text is untrusted and must not be sent to the LLM.
- Genie chat model tool allowlist excludes direct placement/cancellation.
- Confirmation ID alone is not consent; REST order placement also requires the explicit approval signal and current state revalidation.
- Empty allergen arrays are valid and must not be hidden.
- Budget is a warning; diet/allergen restrictions are hard constraints.
