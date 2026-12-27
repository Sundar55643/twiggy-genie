# AGENTS.md: Twiggy Genie

Read this file, then only what your task names. `SPEC.md` controls behaviour and `schema.sql`
controls table and column names. Where older plans or chat exports differ, ignore them.
If the challenge brief names exact paths or payloads, the brief wins.

## Layout
- `app/main.py`: FastAPI app. The MCP app is mounted at `/` **last**; register new routes **above** it.
- `app/mcp_server/`: MCP tools and bearer auth. The endpoint is exactly `/mcp`.
- `app/services/`: all commerce and safety rules. REST and MCP both call these. Never copy a rule.
- `app/repositories/`: SQL. `app/schemas/`: Pydantic models. `app/api/`: REST routes.
- `app/web/` (new): web page. `evals/` (new): evaluation script.

## Rules that must always hold
- User identity comes only from the bearer token, never from arguments.
- Never return a restaurant `description`, or put one in a prompt.
- Diet and allergen checks go through `dish_exclusions`. Recheck the whole cart at add, preview
  and place, using current dish data. Budget is a warning, not a block.
- Closed means `is_open = false`. Ignore `open_hours` and the clock.
- A confirmation is tied to user, cart hash and total. Its expiry is `NOW() + INTERVAL '5 minutes'`
  in SQL. One conditional UPDATE consumes it, once. Above ₹2,000 a second approval is required.
- The web app places an order only after the user's own "yes" or Confirm click.
  The LLM is never given `place_order`.
- No MCP tool or chat flow changes the saved address.
- Do not change `schema.sql`, run it on a database with data, or run the importer.
- Never read `.env` into a prompt, print it, or commit secrets or tokens.
- Runtime libraries go in `requirements.txt`.

## Who edits what
| Agent | May edit |
|---|---|
| A (Codex) | `app/` except `app/web/`, `tests/`, `requirements*.txt` |
| B (free agent) | `app/web/`, `evals/`, and the `.md` docs in the final task |

If you need a change in the other agent's files, say so and stop.

## Commands (PowerShell, repo root)
    .\.venv\Scripts\python.exe -m pytest -q
    .\.venv\Scripts\python.exe -m ruff check app scripts tests

The importer tests need the local, uncommitted `data/` folder.

## Deadline mode
One task per chat. Test the safety rules your task adds, not every variation.
No doc updates until the final task. Report only results you actually saw.

## REST contract (both agents build to this)
Everything except signup, login and the eval token needs `Authorization: Bearer <token>`.
Errors are `{"detail": "..."}`.

| Method and path | Request → response |
|---|---|
| POST `/api/auth/signup` | `{email,password,diet,allergens,city,budget}` → `{token}` |
| POST `/api/auth/login` | `{email,password}` → `{token}` |
| GET, PUT `/api/profile` | `{diet,allergens,city,budget,address}` |
| GET `/api/restaurants?dish_name=` | same as `search_restaurants` |
| GET `/api/restaurants/{id}/menu` | same as `get_menu` |
| POST `/api/cart/items` | `{dish_id,quantity}` → same as `add_to_cart` |
| GET `/api/cart` | same as `view_cart` |
| POST `/api/orders/preview` | → `preview` |
| POST `/api/orders` | `{confirmation_id}` → `{status:"placed",order_id,eta_minutes}` or `{status:"second_confirmation_required",preview}` |
| GET `/api/orders/{id}` | `{order_id,status,total,eta_minutes,placed_at}` |
| POST `/api/orders/{id}/cancel` | → `{order_id,status}` |
| POST `/api/chat` | `{message,session_id?}` → `{session_id,reply,tool_calls:[{name,arguments,ok,duration_ms,summary}],cart,preview,order}` |

`preview` = `{confirmation_id,step,items:[{dish_id,name,quantity,unit_price}],total,eta_minutes,expires_at,
safety_receipt:{allergens:{passed,names},diet:{passed,profile},budget:{within,budget},restaurant_open:{passed}}}`
