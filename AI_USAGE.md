# AI-Assisted Development Record

Twiggy Genie was developed as a solo project for India AI Open Round 2. The author directed the work, selected the architecture, reviewed code changes, ran tests, inspected deployment behavior and made final implementation decisions.

## AI tools used

- **GitHub Copilot Agent / Copilot Fusion:** code implementation and focused test-writing assistance in VS Code.
- **Codex:** implementation assistance and code/test review during earlier tasks.
- **ChatGPT:** task decomposition, architecture planning, security review, debugging analysis, documentation and verification support.
- **Google Gemini API:** intended runtime provider for Genie chat. Production live text generation was verified on 28 December 2026: after Vercel was configured with gemini-3.5-flash-lite and redeployed, the browser Genie chat returned Chennai restaurant and dosa recommendations. A subsequent frontend update rendered Markdown headings, bold text and lists correctly.

## Development milestones

| Milestone | Work | Verification notes |
|---|---|---|
| Database and dataset foundation | PostgreSQL schema, normalization/import tools and Neon data preparation | Production import completed atomically with 120 restaurants and 3,000 dishes. The fresh schema was not rerun on populated production |
| A1 — Preview and placement | Confirmation records, cart/price revalidation, expiry, one-time redemption and second approval above ₹2,000 | Implemented in shared order services and committed |
| A2 — Tracking and cancellation | User-owned order tracking, derived lifecycle and cancellation rules | Implemented and committed |
| B1 — Frontend | Browser signup/login, profile, restaurant discovery, cart/order UI and Genie chat surface | Implemented in app/web/index.html and deployed |
| A3 — REST APIs | Auth, profile, search, menu, cart, preview, placement, tracking, cancellation and evaluator token routes | Implemented as REST adapters over shared services |
| A4 — Genie chat | Persistent multi-turn conversations, restricted model tool allowlist, tool traces, preview display and frontend confirmation flow | Implemented; production inference was verified with gemini-3.5-flash-lite on 28 December 2026 |
| Explicit confirmation correction | Required user_confirmed: true before REST placement service is invoked | Focused/full automated tests passed; the field is an application approval signal, not cryptographic proof of a human click |
| Gemini diagnostics | Provider logs expose only HTTP status or transport exception category | Committed as 10e4842 |
| Gemini timeout adjustment | Provider request timeout increased to 60 seconds with a focused test | Committed as a27a74b |
| Gemini reasoning-effort adjustment | Added reasoning_effort: low to outgoing provider payload and tested it | Committed/deployed as bd4cd3e; this did not resolve the observed live transport timeout |

## Selected commit history

- ea80cd4 — guarded order preview and placement foundation.
- 00443ee — order tracking and cancellation.
- 0fcefaa — Twiggy Genie web frontend.
- 742d645 — authenticated REST API endpoints.
- 83ccd52 — secure Genie chat integration.
- 10e4842 — safe LLM provider diagnostics.
- a27a74b — increase Gemini request timeout.
- bd4cd3e — reduce Gemini reasoning effort.

## Automated verification

Latest observed full local test run:

~~~text
291 passed, 1 skipped in 19.75s
~~~

Quality commands:

~~~powershell
.\.venv\Scripts\ruff.exe check app scripts tests
git diff --check
~~~

Ruff reported **All checks passed** and git diff --check reported no errors. Pytest emitted a non-fatal pytest-asyncio deprecation warning because the default fixture loop scope is unset.

These are the project's automated tests. They are not the official 40-intent competition evaluation and must not be presented as its score.

## Production verification performed

- Vercel dashboard showed bd4cd3e on main, Production / Ready.
- GET /health returned {"status":"ok"}; homepage and OpenAPI responded.
- An unauthenticated request to /mcp returned HTTP 401 with a Bearer challenge.
- Authenticated production MCP tools/list and all eight tool invocations were not fully verified.
- Vercel /api/chat logs repeatedly showed llm_provider_transport_error category=TimeoutError.
- Gemini model-list request authenticated with HTTP 200 and returned 75 model records, including Hydrogen and 3.8 Flash.
- Direct OpenAI-compatible generation attempts to Hydrogen (90-second timeout) and Flash (30-second timeout) ended in PowerShell WebException without an HTTP response.
- A subsequent OpenAI-compatible Chat Completions request using gemini-3.5-flash-lite returned the expected text TWIGGY GENIE WORKS. After switching the Vercel model to gemini-3.5-flash-lite and redeploying, the live browser Genie chat returned restaurant and dosa recommendations for Chennai.
- Local DNS resolution and TCP port 443 connectivity to Google's API host succeeded.
- The deployed low-reasoning-effort change did not resolve the Hydrogen timeout. The local gemini-3.5-flash-lite compatible-endpoint test succeeded; Production chat responded with gemini-3.5-flash-lite; the frontend Markdown rendering fix was then deployed and visually verified.

## Security and privacy practices

- Credentials belong in private .env files or deployment secret settings, never in tracked files.
- .env.example contains placeholders only.
- Never publish API keys, bearer tokens, database passwords or connection strings.
- Restaurant descriptions are treated as untrusted data and excluded from the LLM prompt and safe output schemas.
- User identity is derived from bearer authentication.
- The LLM is not given callable order-placement or cancellation tools.
- Production user/order creation requires deliberate control and must be reported accurately.

## Remaining verification

1. Verify multi-turn edits, safety refusals, tool-call traces and the complete browser ordering journey.
2. Complete authenticated production MCP discovery and safe tool calls.
3. Run the official 40 sample-intent evaluation and report observed success, violations, tool calls, latency and cost.
4. Verify the browser ordering journey in an incognito session.
5. Keep the production deployment available through 31 January 2027.
