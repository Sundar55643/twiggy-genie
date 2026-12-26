# AI-Assisted Development Record

The project author directs implementation and reviews generated work. Codex in the VS Code extension assisted with implementation and tests. ChatGPT assisted with planning, review, and verification. AI assistance does not replace author review or observed test output.

| Work | Assistance | Review and verification record |
|---|---|---|
| TASK 004A — FastAPI foundation | Codex implementation assistance; ChatGPT planning/review | FastAPI routes, configuration, engine lifecycle, and tests were reviewed. The reported foundation suite passed without a database connection. |
| TASK 004B — evaluator token endpoint | Codex implementation/test assistance; ChatGPT review | Profile validation, transaction behavior, and SHA-256-only token storage were reviewed. Reported test results used mocks; they were not live database verification. |
| TASK 004C — MCP bearer authentication | Codex implementation/test assistance; ChatGPT security review | Token lookup, revocation, request context, middleware ordering, and HTTP/concurrency tests were reviewed. |
| TASK 004D — `search_restaurants` | Codex implementation/test assistance; ChatGPT planning and integration review | Search filters, output fields, and untrusted description handling were reviewed. A separate actual Neon validation-branch integration used the local `/mcp` endpoint and official MCP client; this was live validation-branch evidence, distinct from pytest results. |
| TASK 004E Phase 2A — deployment preparation | Codex implementation assistance; ChatGPT review | Python/dependency preparation, local environment documentation, and Git ignore rules were reviewed. No deployment or production database verification occurred. |

## Human review

The author reviews generated source and documentation against `SPEC.md`, relevant diffs, and test output. Authentication and schema changes received focused review for token hashing, user isolation, constraints, and production-safety claims. This record does not assert that every future commerce flow has been implemented or reviewed.

## Verification distinctions

- Latest full pytest result reported by the author from ordinary PowerShell: **183 passed, 1 skipped**. The optional importer database integration test was skipped. Ruff passed.
- The full pytest outcome is a test-run report, not proof of production behavior. Pytest async tests encountered a local socketpair/event-loop hang in the Codex Windows execution environment; the suite succeeded when run directly from ordinary PowerShell.
- Actual MCP search integration succeeded against the Neon `schema-validation` branch and reported 120 restaurants and 3,000 dishes. It did not modify restaurant or dish records. Eight evaluator test users and eight token records remain there.
- Previous temporary-schema testing succeeded, but exact parity with the current `schema.sql` revision is not established. Production schema and dataset readiness remain unverified.
- No Vercel deployment has occurred. Do not describe validation-branch results as production verification.

## Working principles

- Review generated code and requirements before accepting changes.
- Test mandatory business and security rules.
- Never commit secrets, credentials, connection strings, tokens, or token hashes.
- Report skipped tests and limitations accurately.
