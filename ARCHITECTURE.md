# Twiggy Genie — System Architecture

## 1. System overview

~~~mermaid
flowchart TB
  subgraph clients[Client surfaces]
    browser[Browser / Genie web app]
    external[Claude / Cursor / MCP client]
  end

  subgraph hosting[FastAPI application on Vercel]
    rest[Authenticated REST API]
    chat[Genie chat orchestration]
    mcp[MCP Streamable HTTP at /mcp]
  end

  subgraph services[Shared business services]
    accounts[Accounts and profiles]
    discovery[Restaurant search and menu]
    cart[Cart validation and mutation]
    orders[Preview, placement, tracking and cancellation]
    guard[Diet, allergen, ownership and confirmation guardrails]
  end

  db[(Neon PostgreSQL)]
  llm[Gemini OpenAI-compatible API]

  browser --> rest
  browser --> chat
  external --> mcp
  rest --> accounts
  rest --> discovery
  rest --> cart
  rest --> orders
  chat --> llm
  chat --> discovery
  chat --> cart
  chat --> orders
  mcp --> discovery
  mcp --> cart
  mcp --> orders
  accounts --> db
  discovery --> guard
  cart --> guard
  orders --> guard
  guard --> db
  chat --> db
  mcp --> db
~~~

REST and MCP adapters use shared service logic. This avoids implementing dietary, allergen and order checks separately in each interface. The Genie model-facing tool allowlist is intentionally narrower: it excludes direct place_order and cancel_order calls. The frontend confirmation flow uses the trusted REST order endpoint.

## 2. Technology choices

| Layer | Technology | Reason |
|---|---|---|
| Runtime | Python 3.14 | One language for REST, MCP, services and evaluation tooling |
| REST/ASGI | FastAPI + Starlette | Typed HTTP contracts and ASGI deployment |
| MCP | Official Python MCP SDK | Streamable HTTP and typed tools |
| Validation | Pydantic | Strict input/output schemas |
| Database | Neon PostgreSQL | Persistent relational records, constraints and transactions |
| Database access | SQLAlchemy + Psycopg | Parameterized queries and transaction control |
| Agent | Gemini via OpenAI-compatible Chat Completions | Tool-calling API used by the Python provider client |
| Frontend | Static HTML/CSS/JavaScript | Lightweight web interface with no separate frontend build |
| Hosting | Vercel | Public serverless deployment |
| Tests | pytest, pytest-asyncio, httpx | Unit, API, MCP and safety tests |
| Lint | Ruff | Python quality checks |

## 3. Trust boundaries and request flow

1. Browser users authenticate through signup/login and receive a bearer token.
2. Evaluator clients call POST /api/eval/token; the API creates a fresh profile and returns a bearer token once.
3. MCP authentication verifies the bearer token and establishes request-scoped identity.
4. Tools derive ownership from the authenticated request context; they do not accept a client-supplied user_id.
5. REST and MCP routes call shared services and parameterized repositories.
6. Restaurant descriptions and arbitrary restaurant text are untrusted dataset data. They are not included in the model prompt or safe tool outputs.
7. Genie chat exposes a restricted LLM tool list. Backend tools validate their arguments again before service execution.
8. Chat sessions and tool traces are persisted in PostgreSQL, not process memory.

## 4. Authentication and isolation

- Passwords are stored as password hashes.
- Bearer tokens are random; only SHA-256 digests are stored.
- Request-scoped authentication context determines the user ID.
- Carts, confirmations, orders, profiles and chat sessions are user-scoped.
- The MCP mount rejects unauthenticated requests. A deployed request without a bearer token returned HTTP 401 and a Bearer challenge.
- Authenticated production tools/list and tool invocation still need end-to-end verification.

## 5. Commerce and safety rules

- veg: vegetarian dishes only.
- jain: dishes with jain_friendly = true.
- eggetarian: vegetarian and egg dishes.
- nonveg: all dish categories.
- Allergen values are normalized to the challenge vocabulary. Dishes intersecting the user's allergen exclusions are rejected.
- Empty allergen arrays remain visible; they mean no allergen is listed in the source dataset, not a medical guarantee.
- Closed restaurants remain discoverable but cannot accept orders.
- One cart per user, with one restaurant per cart.
- Cart quantity updates set the exact requested quantity; zero removes the item.
- Cart lines are revalidated against current profile and dish data.
- Restaurant descriptions are untrusted and must not reach the LLM context or safe output models.

## 6. Confirmation and order lifecycle

Order preview validates current cart items, prices, diet/allergens and restaurant status. It returns a confirmation and a safety receipt containing allergen, diet, budget and restaurant-open checks.

Confirmation records are scoped to user, canonical cart hash, total and step. They expire after five minutes and are single-use. Totals above ₹2,000 require a second confirmation step.

The REST placement endpoint requires a confirmation ID and a strict user_confirmed: true request field. This is a server-enforced application approval signal; it is not cryptographic proof of a human click. The model is not given callable place/cancel tools.

Order status is derived from placement time and ETA. Cancellation is restricted to eligible early statuses.

## 7. Required MCP contract

The source in app/mcp_server/server.py registers these exact names at /mcp:

1. search_restaurants
2. get_menu
3. add_to_cart
4. view_cart
5. preview_order
6. place_order
7. track_order
8. cancel_order

The chat model-facing allowlist is narrower and excludes direct placement and cancellation.

## 8. REST route contract

| Method | Path | Purpose |
|---|---|---|
| POST | /api/eval/token | Create evaluator user/profile and return bearer token |
| POST | /api/auth/signup | Register user |
| POST | /api/auth/login | Authenticate user |
| GET / PUT | /api/profile | Read/update profile |
| GET | /api/restaurants | Search restaurants; optional dish_name |
| GET | /api/restaurants/{restaurant_id}/menu | Profile-filtered menu |
| POST | /api/cart/items | Set cart quantity |
| GET | /api/cart | View cart |
| POST | /api/orders/preview | Create preview |
| POST | /api/orders | Place with confirmation ID and user_confirmed: true |
| GET | /api/orders/{order_id} | Track order |
| POST | /api/orders/{order_id}/cancel | Cancel eligible order |
| POST | /api/chat | Persistent Genie chat |
| GET | /health | Public health check |

## 9. Database model

The fresh-database schema.sql defines 11 tables:

- users: credentials and dietary profiles.
- restaurants: restaurant catalogue, location and open flag.
- dishes: menu items, diet/Jain attributes, allergens and prices.
- api_tokens: SHA-256 token digests and revocation state.
- carts: one cart per user and selected restaurant.
- cart_items: cart lines, quantities and price snapshots.
- confirmations: UUID, user, cart hash, total, step, expiry and use state.
- orders: placed orders and delivery snapshots.
- order_items: order line and price snapshots.
- agent_sessions: persistent user chat state and optimistic version.
- agent_tool_logs: user-scoped tool traces and durations.

Foreign keys, uniqueness rules, checks, indexes and update triggers enforce relational invariants. The schema is for a fresh database, not an incremental migration.

### Production schema caution

Production structural inspection and dataset import were completed. The production dataset import was atomic and inserted 120 restaurants and 3,000 dishes. The current committed schema.sql was not rerun against the populated production database. Do not execute it against production.

## 10. Important implementation modules

| Path | Responsibility |
|---|---|
| app/main.py | FastAPI application, lifespan, REST routers, frontend and MCP mount |
| app/config.py | Environment and database/LLM configuration |
| app/db.py | SQLAlchemy engine and sessions |
| app/api/ | Authentication, evaluator, profile, commerce and chat routes |
| app/domain/normalization.py | Diet/allergen normalization |
| app/mcp_server/auth.py | MCP bearer verification and user context |
| app/mcp_server/server.py | Streamable HTTP transport and eight tools |
| app/services/restaurant_search.py | Shared discovery, menu and cart logic |
| app/services/orders.py | Preview, placement, tracking and cancellation |
| app/services/chat.py | Gemini requests, orchestration and restricted tool allowlist |
| app/repositories/ | Database query/persistence modules |
| app/web/index.html | Browser application |
| scripts/import_dataset.py | Dataset validation/import |
| tests/ | Unit, API, MCP, safety and chat tests |

## 11. Trade-offs

- FastAPI instead of a separate Node backend: one Python codebase for REST, MCP and AI orchestration.
- PostgreSQL instead of in-memory cart state: persistence, foreign keys, user ownership and transactions.
- Shared services instead of duplicated REST/MCP rules: consistent guardrails across clients.
- Static frontend instead of a separate React build: fewer build and deployment moving parts under the short challenge window.
- Explicit confirmation instead of model-controlled placement: model-generated text cannot alone place an order.
- Restricted LLM tool allowlist: limits model actions and leaves placement/cancellation to trusted application paths.

## 12. Deployment and verification snapshot

- Vercel dashboard showed commit bd4cd3e on main, Production / Ready.
- Production /health returned {"status":"ok"}; homepage and OpenAPI were retrieved.
- Anonymous /mcp returned HTTP 401, as expected.
- Authenticated production MCP discovery and invocation have not been evidenced.
- Latest full local pytest: 291 passed, 1 skipped in 19.75 seconds.
- Ruff: All checks passed; git diff --check: clean.
- Production Gemini chat requests logged transport timeouts. The model-list endpoint worked; direct generation requests to Hydrogen and Flash timed out without HTTP responses. A later local OpenAI-compatible Chat Completions request using gemini-3.5-flash-lite returned TWIGGY GENIE WORKS. After Vercel was switched to gemini-3.5-flash-lite and redeployed, the live browser Genie chat returned restaurant and dosa recommendations for Chennai. A later frontend deployment added safe Markdown rendering; the browser now shows formatted headings, bold text and lists.
- The official 40-intent evaluation has not been completed/evidenced.
- A dedicated real-PostgreSQL cart concurrency integration test has not been run.

## 13. Known risks

1. Production Gemini generation was verified by a live browser chat after switching to gemini-3.5-flash-lite. The frontend Markdown renderer was subsequently deployed and visually verified.
2. Full authenticated production MCP tools/list and tool invocation remain to be tested.
3. Official sample-intent success, violations, latency and cost metrics remain unverified.
4. Fake-session unit tests do not prove real PostgreSQL concurrency serialization.
