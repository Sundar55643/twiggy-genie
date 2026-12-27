# Twiggy Genie: task board (27 Dec)

Do the steps in order. A and B run at the same time where shown. New chat for every task.

## Running two agents in one VS Code folder

- A (Codex) never edits `app/web/` or `evals/`. B edits nothing else (docs only in B3).
- Agents do not run git. You commit after each task, adding only that agent's files.
- No agent reads `.env`. Do not give B the Groq or Gemini key that the live app uses.
- Run pytest and ruff before every push.

## 0. You, now

- [ ] Open the challenge portal and confirm the deadline.
- [ ] Check the Codex allowance: ChatGPT, Settings, Usage.

## 1. You: deploy what already works (no AI quota needed)

Save `AGENTS.md`, `TASKS.md`, `fix-mcp-host.patch` and `smoke_live.py` to Downloads. From the repo root:

    git apply "$HOME\Downloads\fix-mcp-host.patch"     # if refused, add --ignore-whitespace
    copy "$HOME\Downloads\smoke_live.py" scripts\
    copy "$HOME\Downloads\AGENTS.md" .
    copy "$HOME\Downloads\TASKS.md" .
    .\.venv\Scripts\python.exe -m pytest -q
    git add app/mcp_server/server.py scripts/smoke_live.py AGENTS.md TASKS.md
    git commit -m "fix: allow deployment host on /mcp; add live smoke test"
    git push

Vercel: Add New Project, import `twiggy-genie`, and set these environment variables:

- `DATABASE_URL`: Neon connection string of the branch that holds the imported data (production). Keep `sslmode=require`.
- `PUBLIC_HOST`: the production domain you will submit, without `https://`. Redeploy after setting it.

Then run:

    .\.venv\Scripts\python.exe scripts\smoke_live.py https://YOUR-DOMAIN

Pass: health 200, /mcp without token 401, tools 4/8 (8/8 after A2), cart total printed.

## 2. A1 (Codex): preview_order, place_order

    Read AGENTS.md, SPEC.md sections 3 and 5, and the confirmations, orders and order_items
    tables in schema.sql. Add MCP tools preview_order and place_order. Rules go in app/services/
    (REST will reuse them), SQL in app/repositories/. Return the `preview` shape from AGENTS.md
    unless the brief below says otherwise. Argument and field names must match the brief:
    [PASTE THE BRIEF'S DEFINITIONS OF THESE TWO TOOLS]
    Watch for: empty or invalid cart creates no confirmation; expiry is set in the INSERT;
    one transaction consumes the confirmation with a conditional UPDATE (id, user, cart hash,
    total, step, unused, unexpired), creates the order and empties the cart; over 2000 the first
    place_order returns a step-2 confirmation and creates no order.
    Test replay, expiry, changed cart, another user's id and the two-step case.
    Run pytest and ruff, show the real output, explain the change in 6 lines.

## 3. A2 (Codex): track_order, cancel_order

    Read AGENTS.md and SPEC.md section 5 (ETA and order lifecycle). Add MCP tools track_order
    and cancel_order. Status is derived from placed_at, never stored. Cancel only while PLACED
    or ACCEPTED, with one conditional UPDATE. Another user's order looks "not found".
    Brief definitions: [PASTE]
    Test the status boundaries, a late cancel and cross-user access. Run pytest and ruff.

Commit, push, run the smoke test again: it must show 8/8.

## B1 (free agent): web page. Start together with A1

    Read the REST contract in AGENTS.md. Create one file, app/web/index.html (plain HTML, CSS,
    JS, no build step). Signup and login; profile (diet: veg, jain, eggetarian, nonveg;
    allergens: dairy, gluten, soy, peanut, tree_nut, egg, shellfish; city: Bengaluru, Mumbai,
    Delhi, Hyderabad, Chennai, Pune; budget; address); restaurant search, menu, add to cart;
    cart panel; preview with safety receipt; Confirm button (second confirm when asked); order
    status and cancel; chat box that shows tool calls.
    Ordering must work with buttons even if /api/chat does not exist yet.
    Keep the token in localStorage. Show server text with textContent, never innerHTML.
    Edit nothing outside app/web/.

## 4. A3 (Codex): REST API

    Read the REST contract in AGENTS.md. Add every route except /api/chat in app/api/, calling
    the same services as MCP. Hash passwords with hashlib.scrypt; signup and login issue tokens
    stored hashed like eval tokens. Serve app/web/index.html at GET /, registered above the MCP
    mount in app/main.py. Test signup, login, cross-user access and one full order.
    Run pytest and ruff.

## 5. A4 (Codex): Genie chat

First add `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` in Vercel and your local `.env`.

    Read AGENTS.md and SPEC.md section 6. Add POST /api/chat using an OpenAI-compatible
    chat-completions API (env: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL; add the HTTP client to
    requirements.txt). The model gets the MCP tools except place_order, run for the caller's
    own identity with no copied rules, at most 8 calls per message. Application code places
    the order only on the user's explicit yes or Confirm with a pending confirmation.
    Free limits are small: short system prompt, trim tool results, retry once on 429.
    Keep state in agent_sessions and calls in agent_tool_logs. Test with a fake LLM.
    Run pytest and ruff.

## B2 (free agent): evaluation, after A4

    Read AGENTS.md and data/twiggy_genie_v1/intents.json. Create evals/run_evals.py. For each
    request: create a user with POST /api/eval/token, send it to POST /api/chat, confirm only
    if the request expects an order. Record success, constraint violations (checked against
    cart and dish data, not the reply text), tool calls, latency, tokens and cost.
    Add --limit, pause between calls, retry on 429, write evals/report.json.
    Never mark a case passed that was not checked.

Run `--limit 5` first. Then run all 40; if the daily token cap stops it, report how many ran.

## B3 (free agent): docs, last

    Update README.md, ARCHITECTURE.md, NOTES.md and AI_USAGE.md from the code, test output and
    evals/report.json. Include the live URL, how to connect an MCP client, what broke and how
    it was fixed (/mcp returned 421 Invalid Host header), and which AI tool did what.
    Claim only results that were observed.

## Before you submit

- [ ] Smoke test on the live domain shows 8/8.
- [ ] Signup, order and cancel work in an incognito window.
- [ ] Repo pushed; live link; 3 lines on what you built.

## If time runs short, cut in this order

Bonus features, then eval polish, then chat (the page still orders with buttons).
Never cut: deployment, the 8 MCP tools, confirmation and allergen checks.
