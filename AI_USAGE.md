# AI-Assisted Development Record

The project author directs implementation and reviews generated work. Codex in the VS Code extension assisted with implementation and tests. ChatGPT assisted with planning, review, and verification. AI assistance does not replace author review or observed test output.

| Work | Assistance | Review and verification record |
|---|---|---|
| TASK 004A — FastAPI foundation | Codex implementation assistance; ChatGPT planning/review | FastAPI routes, configuration, engine lifecycle, and tests were reviewed. The reported foundation suite passed without a database connection. |
| TASK 004B — evaluator token endpoint | Codex implementation/test assistance; ChatGPT review | Profile validation, transaction behavior, and SHA-256-only token storage were reviewed. Reported test results used mocks; they were not live database verification. |
| TASK 004C — MCP bearer authentication | Codex implementation/test assistance; ChatGPT security review | Token lookup, revocation, request context, middleware ordering, and HTTP/concurrency tests were reviewed. |
| TASK 004D — `search_restaurants` | Codex implementation/test assistance; ChatGPT planning and integration review | Search filters, output fields, and untrusted description handling were reviewed. A separate actual Neon validation-branch integration used the local `/mcp` endpoint and official MCP client; this was live validation-branch evidence, distinct from pytest results. |
| TASK 005A — `get_menu` | Codex implementation and test assistance; ChatGPT planning/review | The typed input/output, parameterized menu query, shared diet/allergen filtering, auth-context identity use, and description exclusion were reviewed. The focused test file completed with 16 passed, and the full project suite completed with 222 passed and 1 skipped in ordinary Windows PowerShell. Ruff reported all checks passed and `git diff --check` reported no whitespace errors. The Codex Windows runner previously hung during asyncio socket-pair setup; tests completed successfully in the ordinary PowerShell terminal. No live database connection was used for `get_menu` tests. |
| TASK 005B — `add_to_cart` | Codex implementation and test assistance; ChatGPT planning/review | The strict input, token-derived ownership, conflict-safe cart creation, `SELECT FOR UPDATE` cart locking, transactional mutations, exact quantity/removal behavior, latest-profile validation, price snapshot rules, safe alternatives, and generic error handling were reviewed. The focused add-to-cart test file completed with 18 passed; the full suite completed with 240 passed and 1 skipped. Ruff reported all checks passed and `git diff --check` reported no whitespace errors. An initial sandboxed attempt stalled in Windows socket-pair setup; rerunning with local socket setup permitted completed successfully. A dedicated concurrent PostgreSQL integration test has not been run; runtime concurrency verification is deferred until an isolated test PostgreSQL database is available. Fake-session tests do not prove PostgreSQL concurrency serialization. No live database connection was used. |
| TASK 005C — `view_cart` | Codex implementation and test assistance; ChatGPT planning/review | The empty public input schema, token-derived ownership, read-only parameterized cart query, profile eligibility checks, price snapshot/current-price reporting, closed restaurant handling, and defensive missing-dish representation were reviewed. The focused test file completed with 10 passed; the full suite completed with 250 passed and 1 skipped. No database connection was used. |
| TASK 004E Phase 2A — deployment preparation | Codex implementation assistance; ChatGPT review | Python/dependency preparation, local environment documentation, and Git ignore rules were reviewed. At that phase's completion, no deployment or production database verification had occurred; production dataset import and independent verification were completed later. |

## Human review

The author reviews generated source and documentation against `SPEC.md`, relevant diffs, and test output. Authentication and schema changes received focused review for token hashing, user isolation, constraints, and production-safety claims. This record does not assert that every future commerce flow has been implemented or reviewed.

## Verification distinctions

- Latest full pytest result: **250 passed, 1 skipped**. Focused `get_menu`: **16 passed**; focused `add_to_cart`: **18 passed**; focused `view_cart`: **10 passed**. Ruff reported **All checks passed**, and `git diff --check` reported no whitespace errors.
- `add_to_cart` uses conflict-safe cart creation, cart-row `SELECT FOR UPDATE`, and transactional mutations. Runtime concurrency verification has not been performed against PostgreSQL; it is deferred until an isolated test PostgreSQL database is available. Fake-session tests do not establish PostgreSQL concurrency serialization.
- The Codex Windows test runner previously hung during asyncio socket-pair setup. The focused and full test runs completed successfully in the ordinary PowerShell terminal; the Codex runner hang was not a failed test run.
- Actual MCP search integration succeeded against the Neon `schema-validation` branch and reported 120 restaurants and 3,000 dishes. It did not modify restaurant or dish records. Eight evaluator test users and eight token records remain there.
- Production structural verification completed before the dataset import. The import completed atomically with 120 restaurants and 3,000 dishes; intents were not imported. Independent read-only verification confirmed 6 cities, 111 open and 9 closed restaurants, and 875 dishes with empty allergen arrays. `schema.sql` was not rerun against production.
- Production dataset and structural verification are complete. No Vercel deployment, live MCP endpoint verification, or evaluator acceptance has occurred. Do not describe validation-branch results as production verification.

## Working principles

- Review generated code and requirements before accepting changes.
- Test mandatory business and security rules.
- Never commit secrets, credentials, connection strings, tokens, or token hashes.
- Report skipped tests and limitations accurately.
