"""Isolated authentication and in-process Streamable HTTP tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from typing import Any, Self

import httpx
import pytest
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import Context, MCPServer

from app.main import create_app
from app.mcp_server.auth import DatabaseTokenVerifier
from app.security.tokens import hash_bearer_token


class _Result:
    def __init__(self, value: int | None) -> None:
        self.value = value

    def scalar_one_or_none(self) -> int | None:
        return self.value


class _TokenRecord:
    def __init__(self, user_id: int | None, revoked_at: str | None = None) -> None:
        self.user_id = user_id
        self.revoked_at = revoked_at


class _Session:
    def __init__(self, rows: dict[str, _TokenRecord], *, fail: bool = False) -> None:
        self.rows = rows
        self.fail = fail
        self.statements: list[tuple[str, dict[str, Any]]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, statement: Any, parameters: dict[str, Any]) -> _Result:
        sql = str(statement)
        self.statements.append((sql, parameters))
        if self.fail:
            raise RuntimeError("private database failure detail")
        record = self.rows.get(parameters["token_hash"])
        if record is None or ("revoked_at IS NULL" in sql and record.revoked_at is not None):
            return _Result(None)
        return _Result(record.user_id)


class _SessionFactory:
    def __init__(self, rows: dict[str, _TokenRecord], *, fail: bool = False) -> None:
        self.rows = rows
        self.fail = fail
        self.sessions: list[_Session] = []

    def __call__(self) -> _Session:
        session = _Session(self.rows, fail=self.fail)
        self.sessions.append(session)
        return session


def _session_factory_provider(factory: _SessionFactory):
    return lambda: factory  # type: ignore[return-value]


def _identity_server() -> MCPServer:
    server = MCPServer(name="twiggy-auth-test", version="test")

    @server.tool()
    async def inspect_identity(ctx: Context) -> str:
        """Test-only tool that reports the current request's authenticated identity."""
        del ctx
        first = get_access_token()
        await asyncio.sleep(0.01)
        second = get_access_token()
        first_subject = first.subject if first else None
        second_subject = second.subject if second else None
        return f"{first_subject}|{second_subject}"

    return server


@asynccontextmanager
async def _running_app(app):
    async with app.router.lifespan_context(app):
        yield


def _initialize_body() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "auth-test", "version": "1"},
        },
    }


def _tool_call_body(request_id: int) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": "inspect_identity", "arguments": {}},
    }


def _tool_text(response: httpx.Response) -> str:
    payload = response.json() if response.headers.get("content-type", "").startswith("application/json") else None
    if payload is None:
        event_data = next(
            line.removeprefix("data: ")
            for line in response.text.splitlines()
            if line.startswith("data: ")
        )
        payload = json.loads(event_data)
    result = payload["result"]
    return result["content"][0]["text"]


@pytest.mark.asyncio
async def test_verifier_uses_task_004b_sha256_and_parameterized_lookup() -> None:
    raw_token = "an opaque test token"
    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    factory = _SessionFactory({digest: _TokenRecord(user_id=321)})
    verifier = DatabaseTokenVerifier(_session_factory_provider(factory))

    access_token = await verifier.verify_token(raw_token)

    assert access_token is not None
    assert access_token.subject == "321"
    assert access_token.client_id == "twiggy-genie"
    assert access_token.scopes == []
    sql, parameters = factory.sessions[0].statements[0]
    assert ":token_hash" in sql
    assert "revoked_at IS NULL" in sql
    assert "JOIN users" in sql
    assert parameters == {"token_hash": digest}
    assert raw_token not in sql


@pytest.mark.asyncio
async def test_verifier_rejects_unknown_token_with_absent_record() -> None:
    factory = _SessionFactory({})
    verifier = DatabaseTokenVerifier(_session_factory_provider(factory))
    assert await verifier.verify_token("unknown-token") is None


@pytest.mark.asyncio
async def test_verifier_rejects_existing_revoked_record_using_active_filter() -> None:
    token = "revoked-token"
    digest = hash_bearer_token(token)
    factory = _SessionFactory(
        {digest: _TokenRecord(user_id=322, revoked_at="2026-12-26T10:00:00+00:00")}
    )
    verifier = DatabaseTokenVerifier(_session_factory_provider(factory))

    assert await verifier.verify_token(token) is None
    sql, parameters = factory.sessions[0].statements[0]
    assert "revoked_at IS NULL" in sql
    assert parameters == {"token_hash": digest}


@pytest.mark.asyncio
async def test_verifier_rejects_token_without_an_associated_user() -> None:
    token = "orphaned-token"
    factory = _SessionFactory({hash_bearer_token(token): _TokenRecord(user_id=None)})
    verifier = DatabaseTokenVerifier(_session_factory_provider(factory))

    assert await verifier.verify_token(token) is None


@pytest.mark.asyncio
async def test_verifier_fails_closed_on_database_errors() -> None:
    factory = _SessionFactory({}, fail=True)
    verifier = DatabaseTokenVerifier(_session_factory_provider(factory))
    assert await verifier.verify_token("do-not-log-this") is None


@pytest.mark.asyncio
async def test_mcp_http_rejects_missing_malformed_unknown_and_revoked_tokens() -> None:
    revoked_token = "revoked-token"
    factory = _SessionFactory(
        {
            hash_bearer_token("valid-path-test-token"): _TokenRecord(user_id=700),
            hash_bearer_token(revoked_token): _TokenRecord(
                user_id=701,
                revoked_at="2026-12-26T10:00:00+00:00",
            ),
        }
    )
    application = create_app(
        database_url=None,
        session_factory=factory,  # type: ignore[arg-type]
        mcp_server=_identity_server(),
    )
    transport = httpx.ASGITransport(app=application)

    async with (
        _running_app(application),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
    ):
        responses = [
            await client.post("/mcp", json=_initialize_body()),
            await client.post(
                "/mcp", json=_initialize_body(), headers={"Authorization": "Bearer"}
            ),
            await client.post(
                "/mcp", json=_initialize_body(), headers={"Authorization": "Bearer unknown-token"}
            ),
            await client.post(
                "/mcp", json=_initialize_body(), headers={"Authorization": "Bearer revoked-token"}
            ),
        ]
        nested = await client.post(
            "/mcp/mcp",
            json=_initialize_body(),
            headers={"Authorization": "Bearer valid-path-test-token"},
        )

    assert [response.status_code for response in responses] == [401, 401, 401, 401]
    assert nested.status_code == 404
    assert revoked_token not in responses[3].text
    assert hash_bearer_token(revoked_token) not in responses[3].text


@pytest.mark.asyncio
async def test_mcp_http_accepts_valid_token_and_context_is_cleared_after_request() -> None:
    token = "valid-http-token"
    factory = _SessionFactory({hash_bearer_token(token): _TokenRecord(user_id=501)})
    server = _identity_server()
    application = create_app(
        database_url=None,
        session_factory=factory,  # type: ignore[arg-type]
        mcp_server=server,
    )
    transport = httpx.ASGITransport(app=application)

    async with (
        _running_app(application),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
    ):
        response = await client.post(
            "/mcp",
            json=_tool_call_body(2),
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200
    assert _tool_text(response) == "501|501"
    assert get_access_token() is None


@pytest.mark.asyncio
async def test_concurrent_mcp_http_requests_keep_user_identity_isolated() -> None:
    token_by_user = {"user-a-token": 601, "user-b-token": 602}
    rows = {
        hash_bearer_token(token): _TokenRecord(user_id=user_id)
        for token, user_id in token_by_user.items()
    }
    factory = _SessionFactory(rows)
    application = create_app(
        database_url=None,
        session_factory=factory,  # type: ignore[arg-type]
        mcp_server=_identity_server(),
    )
    transport = httpx.ASGITransport(app=application)

    async with (
        _running_app(application),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
    ):
        responses = await asyncio.gather(
            *(
                client.post(
                    "/mcp",
                    json=_tool_call_body(index),
                    headers={"Authorization": f"Bearer {token}"},
                )
                for index, token in enumerate(token_by_user, start=10)
            )
        )

    assert all(response.status_code == 200 for response in responses)
    assert {_tool_text(response) for response in responses} == {"601|601", "602|602"}
    assert get_access_token() is None
    assert len(factory.sessions) == 2


@pytest.mark.asyncio
async def test_mcp_http_database_failure_is_401_without_details() -> None:
    factory = _SessionFactory({}, fail=True)
    application = create_app(
        database_url=None,
        session_factory=factory,  # type: ignore[arg-type]
        mcp_server=_identity_server(),
    )
    transport = httpx.ASGITransport(app=application)

    async with (
        _running_app(application),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
    ):
        response = await client.post(
            "/mcp",
            json=_initialize_body(),
            headers={"Authorization": "Bearer database-error-token"},
        )

    assert response.status_code == 401
    assert "private database failure detail" not in response.text
    assert "database-error-token" not in response.text
