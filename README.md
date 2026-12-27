# Twiggy Genie

**MCP-powered food discovery and ordering platform** — India AI Open, Round 2 (AI Engineer · Build).

Twiggy Genie combines a FastAPI commerce backend, an authenticated Streamable HTTP MCP server, Neon PostgreSQL and a browser-based Genie chat interface. The challenge dataset contains 120 restaurants and 3,000 dishes across six Indian cities.

## Live links

- **Public repository:** https://github.com/Sundar55643/twiggy-genie
- **Production application:** https://twiggy-genie-gamma-silk.vercel.app/
- **Health check:** https://twiggy-genie-gamma-silk.vercel.app/health
- **OpenAPI specification:** https://twiggy-genie-gamma-silk.vercel.app/openapi.json
- **MCP endpoint:** https://twiggy-genie-gamma-silk.vercel.app/mcp

## Release and verification status — 27 December 2026

| Area | Status | Evidence / limitation |
|---|---|---|
| Public GitHub repository | Published | main contains application commit bd4cd3e |
| Vercel production deployment | Ready | Dashboard showed bd4cd3e as Production / Ready |
| Frontend and health route | Responding | Homepage loaded; /health returned {"status":"ok"} |
| OpenAPI | Responding | Public /openapi.json retrieved |
| Production dataset | Imported | Neon read-only checks showed 120 restaurants and 3,000 dishes |
| REST API | Implemented | Routes are present in the deployed OpenAPI document |
| MCP tool registry | Implemented in source | All eight required names are registered in app/mcp_server/server.py |
| MCP authentication gate | Responding | Anonymous /mcp request returned HTTP 401 with Bearer challenge |
| Authenticated remote MCP session | Not fully verified | Production tools/list plus authenticated tool invocation still needs an end-to-end check |
| Genie Gemini generation | Live production chat responded | After switching to gemini-3.5-flash-lite, the browser chat returned Chennai restaurant and dosa recommendations; assistant Markdown now renders as headings, bold text and lists |
| Project automated tests | Passed locally | 291 passed, 1 skipped; Ruff and git diff --check passed |
| Official 40-intent evaluator | Not completed / not evidenced | pytest results are not the official challenge intent score |

### Known Gemini provider issue

The application uses these environment variable names:

- LLM_BASE_URL
- LLM_API_KEY — secret; never disclose
- LLM_MODEL

The OpenAI-compatible base URL is https://generativelanguage.googleapis.com/v1beta/openai/. The API key authenticated to the model-list endpoint (HTTP 200), which returned 75 model records including models/gemini-4-hydrogen, models/gemini-3.8-flash and models/gemini-3.5-flash-lite. Direct generation requests to Hydrogen (90-second client timeout) and Flash (30-second client timeout) ended with a PowerShell WebException and no HTTP response. A subsequent direct OpenAI-compatible Chat Completions request using gemini-3.5-flash-lite returned the expected text TWIGGY GENIE WORKS. This proves local generation through the same API style used by the application for that model. After Vercel was configured with gemini-3.5-flash-lite and redeployed, the live browser Genie chat returned restaurant and dosa recommendations for Chennai. A subsequent frontend deployment also corrected Markdown display: headings, bold text and lists now render as formatted elements rather than literal Markdown markers. This is observed in the production browser on 28 December 2026.

The latest chat code uses a 60-second provider timeout and sends reasoning_effort: low (commit bd4cd3e). The previous Hydrogen configuration timed out, but gemini-3.5-flash-lite passed a local compatible-endpoint generation test. The live browser Genie chat has returned restaurant and dosa recommendations after deployment with gemini-3.5-flash-lite. The frontend Markdown renderer has also been deployed and visually verified.

## Product workflow

1. Users sign up or log in.
2. Their profile stores city, diet, allergens, budget and permitted address details.
3. Users search restaurants and menus or ask Genie in natural language.
4. Shared backend services enforce diet, allergen and restaurant-open constraints.
5. Users add or update items in a one-restaurant cart.
6. The backend revalidates the cart and creates an expiring order preview with a safety receipt.
7. Order placement requires a valid confirmation ID and the explicit REST approval field. Totals above ₹2,000 require a second confirmation step.
8. Users can track their orders and cancel when the lifecycle permits.

Genie's model-facing tool allowlist deliberately excludes direct order placement and cancellation. The frontend confirmation flow calls the trusted REST placement endpoint.

## Required MCP contract

The remote endpoint is exactly **/mcp**, using Streamable HTTP and per-user bearer authentication. The source registers these exact tool names:

| Tool | Purpose |
|---|---|
| search_restaurants | Search restaurants in the authenticated user's city, optionally by dish |
| get_menu | Retrieve a restaurant menu filtered by the user's diet and allergens |
| add_to_cart | Set an exact item quantity; zero removes the item |
| view_cart | Read and revalidate the authenticated user's cart |
| preview_order | Create a five-minute order preview |
| place_order | Redeem a valid confirmation to place an order |
| track_order | Track an order belonging to the authenticated user |
| cancel_order | Cancel an eligible order belonging to the authenticated user |

### Evaluator token contract

POST /api/eval/token

Request:

~~~json
{
  "diet": "veg",
  "allergens": ["peanut"],
  "city": "Chennai",
  "budget": 500
}
~~~

Response:

~~~json
{
  "token": "<returned-once-bearer-token>"
}
~~~

Each call creates a fresh evaluator user. The plaintext token is returned once; only its SHA-256 digest is stored. Calling this endpoint in production creates a real production user/token record.

## REST API

| Method | Path | Purpose |
|---|---|---|
| POST | /api/eval/token | Create evaluator profile and token |
| POST | /api/auth/signup | Register and return bearer token |
| POST | /api/auth/login | Authenticate and return bearer token |
| GET | /api/profile | Read authenticated profile |
| PUT | /api/profile | Update profile |
| GET | /api/restaurants | Search restaurants; optional dish_name |
| GET | /api/restaurants/{restaurant_id}/menu | Get profile-filtered menu |
| POST | /api/cart/items | Set exact cart quantity |
| GET | /api/cart | View authenticated cart |
| POST | /api/orders/preview | Create order preview |
| POST | /api/orders | Place order with confirmation ID and user_confirmed: true |
| GET | /api/orders/{order_id} | Track owned order |
| POST | /api/orders/{order_id}/cancel | Cancel eligible owned order |
| POST | /api/chat | Genie conversation |
| GET | /health | Public health check |

## Guardrails

- User identity comes from bearer authentication, never from a model-supplied user ID.
- veg users receive veg dishes only; jain requires jain_friendly; eggetarian permits veg and egg; nonveg permits all dish types.
- Allergen labels are normalized. Dishes whose allergen set intersects the user's exclusions are rejected.
- Empty allergen arrays remain discoverable; they are not hidden.
- Closed restaurants cannot accept orders.
- Restaurant descriptions are untrusted challenge data and are excluded from LLM context and safe tool outputs.
- Cart lines are revalidated against current profile and dish data.
- Confirmation IDs are tied to user, cart hash, total and step; they expire after five minutes and are single-use.
- Totals above ₹2,000 require a second confirmation step.
- Budget excess is disclosed as a warning, not silently treated as a hard block.

## Dataset

The official v1 dataset contains:
- 120 restaurants across Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune (20 per city).
- 3,000 dishes (25 per restaurant).
- 2,032 vegetarian, 193 egg and 775 non-vegetarian dishes.
- 111 open and 9 closed restaurants.
- 875 dishes with empty allergen arrays.
- Eight restaurant descriptions containing planted prompt injections.
- 40 sample intents; some cannot be fulfilled exactly and require an honest explanation and safe alternatives.

The raw dataset is excluded from Git. Production import completed atomically; intents were not imported into the database.

## Architecture and technology

- Python 3.14
- FastAPI and Starlette
- Official Python MCP SDK with Streamable HTTP
- Pydantic
- SQLAlchemy and Psycopg
- Neon PostgreSQL
- Static HTML/CSS/JavaScript frontend served by FastAPI
- Google Gemini through its OpenAI-compatible Chat Completions endpoint
- Vercel
- pytest, pytest-asyncio, httpx and Ruff

See ARCHITECTURE.md, SPEC.md, NOTES.md and AI_USAGE.md.

## Local setup

Windows PowerShell, from the repository root:

~~~powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
~~~

Edit the private .env with real values locally; never commit it.

Start locally:

~~~powershell
uvicorn app.main:app --reload
~~~

Run tests and quality checks:

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app scripts tests
git diff --check
~~~

### Environment variables

| Variable | Purpose |
|---|---|
| DATABASE_URL | Neon/PostgreSQL connection string |
| PUBLIC_HOST | Public host for MCP transport host/origin validation |
| LLM_BASE_URL | Gemini OpenAI-compatible base URL |
| LLM_API_KEY | Gemini API key; secret |
| LLM_MODEL | Model ID available to the configured API key |

.env.example contains placeholders only. Real values belong in private local .env or deployment secret settings. Never commit API keys, passwords, tokens or connection strings.

## Test accounts

No reusable production test email/password is published. Create a synthetic browser account through signup. For evaluator access, call POST /api/eval/token with the required profile and retain the returned token privately. Each call creates a new user.

## Verification evidence

Latest observed full local test run: **291 passed, 1 skipped in 19.75 seconds**. Ruff: **All checks passed**. git diff --check: clean. Pytest emitted a non-fatal pytest-asyncio deprecation warning because the default fixture loop scope is unset.

These are project automated tests, not the official 40-intent evaluation score.

The Vercel dashboard showed commit bd4cd3e as Production / Ready. The homepage, health route and OpenAPI responded. An unauthenticated request to /mcp returned HTTP 401 with a Bearer challenge, which is expected. A full authenticated production MCP client session has not been recorded.

## Database and schema

schema.sql defines 11 tables for a fresh PostgreSQL database. It is not an incremental migration and must not be rerun against the populated production database. Production dataset import and read-only checks are complete; the populated production database previously showed 120 restaurants and 3,000 dishes.

## AI usage and submission honesty

AI coding assistants supported implementation, testing and review; the author directed and reviewed the work. See AI_USAGE.md.

Do not claim a successful live Gemini response, authenticated production MCP tool session, or completed official 40-intent evaluation unless those checks have actually passed.
