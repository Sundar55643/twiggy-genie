"""Unit and in-process HTTP tests for evaluator token issuance."""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections import deque
from collections.abc import Iterator
from queue import Queue
from threading import Barrier
from types import TracebackType
from typing import Any, Self

import httpx
import pytest

from app.db import get_db_session
from app.main import create_app
from app.schemas.eval import EvaluatorTokenRequest
from app.security.tokens import generate_bearer_token, hash_bearer_token
from app.services.evaluator import issue_evaluator_token


class _Transaction:
    def __init__(self, session: _FakeSession, barrier: Barrier | None = None) -> None:
        self.session = session
        self.barrier = barrier
        self.entered = 0
        self.exit_arguments: list[tuple[Any, Any, Any]] = []
        self.rolled_back = False

    def __enter__(self) -> Self:
        self.entered += 1
        self.session.active_transaction = self
        if self.barrier is not None:
            self.barrier.wait(timeout=5)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        self.exit_arguments.append((exc_type, exc, traceback))
        if exc_type is None:
            self.session.committed_users.extend(self.session.pending_users)
            self.session.committed_tokens.extend(self.session.pending_tokens)
        else:
            self.rolled_back = True
        self.session.pending_users.clear()
        self.session.pending_tokens.clear()
        self.session.active_transaction = None
        return False


class _Result:
    def __init__(self, user_id: int) -> None:
        self.user_id = user_id

    def scalar_one(self) -> int:
        return self.user_id


class _FakeSession:
    """Transactional test double; it does not prove PostgreSQL rollback behavior."""

    def __init__(
        self,
        user_ids: list[int],
        *,
        fail_on_token_insert: bool = False,
        barrier: Barrier | None = None,
    ) -> None:
        self.user_ids = deque(user_ids)
        self.fail_on_token_insert = fail_on_token_insert
        self.barrier = barrier
        self.statements: list[tuple[str, dict[str, Any]]] = []
        self.transactions: list[_Transaction] = []
        self.pending_users: list[dict[str, Any]] = []
        self.pending_tokens: list[dict[str, Any]] = []
        self.committed_users: list[dict[str, Any]] = []
        self.committed_tokens: list[dict[str, Any]] = []
        self.active_transaction: _Transaction | None = None

    def begin(self) -> _Transaction:
        transaction = _Transaction(self, self.barrier)
        self.transactions.append(transaction)
        return transaction

    def execute(self, statement: Any, parameters: dict[str, Any]) -> _Result | None:
        sql = str(statement)
        self.statements.append((sql, parameters))
        assert self.active_transaction is not None, "insert must be inside transaction"
        if "INSERT INTO users" in sql:
            user_id = self.user_ids.popleft()
            self.pending_users.append({**parameters, "id": user_id})
            return _Result(user_id)
        if self.fail_on_token_insert:
            raise RuntimeError("simulated token insert failure")
        self.pending_tokens.append(dict(parameters))
        return None


@pytest.mark.parametrize(
    ("raw_diet", "canonical_diet"),
    [
        ("veg", "veg"),
        ("jain", "jain"),
        ("eggetarian", "eggetarian"),
        ("nonveg", "nonveg"),
    ],
)
def test_profile_accepts_each_supported_diet(raw_diet: str, canonical_diet: str) -> None:
    profile = EvaluatorTokenRequest(
        diet=raw_diet,
        allergens=[],
        city="Chennai",
        budget=500,
    )

    assert profile.diet == canonical_diet


def test_profile_normalizes_allergens_and_preserves_empty_city() -> None:
    profile = EvaluatorTokenRequest(
        diet="Vegetarian",
        allergens=["Peanuts", "Tree nut", "soy", "PEANUT"],
        city="  ",
        budget=0,
    )

    assert profile.diet == "veg"
    assert profile.allergens == ["peanut", "soy", "tree_nut"]
    assert profile.city == ""


@pytest.mark.parametrize(
    "payload",
    [
        {"diet": "vegan", "allergens": [], "city": "Chennai", "budget": 500},
        {"diet": "veg", "allergens": ["sesame"], "city": "Chennai", "budget": 500},
        {"diet": "veg", "allergens": [], "city": "Chennai", "budget": -1},
        {"diet": "veg", "allergens": [], "city": "Chennai", "budget": True},
        {"diet": "veg", "allergens": [], "city": "Chennai", "budget": 500, "extra": 1},
        {"diet": "veg", "allergens": [], "city": "Chennai"},
    ],
)
def test_invalid_profile_is_rejected(payload: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        EvaluatorTokenRequest.model_validate(payload)


def test_token_is_cryptographically_random_and_sha256_hashed() -> None:
    first = generate_bearer_token()
    second = generate_bearer_token()

    assert first != second
    assert re.fullmatch(r"[A-Za-z0-9_-]+", first)
    assert hash_bearer_token(first) == hashlib.sha256(first.encode("utf-8")).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", hash_bearer_token(first))


def test_issue_creates_fresh_users_and_persists_only_token_hashes() -> None:
    session = _FakeSession([901, 902])
    profile = EvaluatorTokenRequest(
        diet="veg",
        allergens=["peanut"],
        city="Chennai",
        budget=500,
    )

    first_token = issue_evaluator_token(session, profile)  # type: ignore[arg-type]
    second_token = issue_evaluator_token(session, profile)  # type: ignore[arg-type]

    assert first_token != second_token
    assert [tx.entered for tx in session.transactions] == [1, 1]
    user_statements = [entry for entry in session.statements if "INSERT INTO users" in entry[0]]
    token_statements = [entry for entry in session.statements if "INSERT INTO api_tokens" in entry[0]]
    assert len(user_statements) == len(token_statements) == 2
    assert all("RETURNING id" in sql for sql, _ in user_statements)
    assert all("email, password_hash" in sql and "NULL, NULL" in sql for sql, _ in user_statements)
    assert [params["user_id"] for _, params in token_statements] == [901, 902]
    assert [params["token_hash"] for _, params in token_statements] == [
        hash_bearer_token(first_token),
        hash_bearer_token(second_token),
    ]
    assert all("id" not in params for _, params in user_statements)
    assert all(token not in str(session.statements) for token in (first_token, second_token))


def test_token_insert_failure_rolls_back_user_and_token_inserts() -> None:
    session = _FakeSession([903], fail_on_token_insert=True)
    profile = EvaluatorTokenRequest(
        diet="jain",
        allergens=[],
        city="Chennai",
        budget=500,
    )

    with pytest.raises(RuntimeError, match="simulated token insert failure") as raised:
        issue_evaluator_token(session, profile)  # type: ignore[arg-type]

    assert len(session.transactions) == 1
    transaction = session.transactions[0]
    exception_type, exception, _ = transaction.exit_arguments[0]
    assert exception_type is RuntimeError
    assert exception is raised.value
    assert transaction.rolled_back is True
    assert session.committed_users == []
    assert session.committed_tokens == []
    assert session.pending_users == []
    assert session.pending_tokens == []


@pytest.mark.asyncio
async def test_concurrent_http_issuance_keeps_users_and_tokens_isolated() -> None:
    # ASGI runs this synchronous endpoint in worker threads. A barrier proves both
    # independent request sessions enter their transaction at the same time.
    barrier = Barrier(2)
    sessions = [
        _FakeSession([1101], barrier=barrier),
        _FakeSession([1102], barrier=barrier),
    ]
    available_sessions: Queue[_FakeSession] = Queue()
    for session in sessions:
        available_sessions.put(session)

    def override_session() -> Iterator[_FakeSession]:
        yield available_sessions.get(timeout=5)

    application = create_app(database_url=None)
    application.dependency_overrides[get_db_session] = override_session
    transport = httpx.ASGITransport(app=application)
    profiles = {
        "Chennai": {"diet": "veg", "allergens": ["peanut"], "city": "Chennai", "budget": 500},
        "Mumbai": {"diet": "jain", "allergens": [], "city": "Mumbai", "budget": 700},
    }

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        responses = await asyncio.wait_for(
            asyncio.gather(
                *(client.post("/api/eval/token", json=body) for body in profiles.values())
            ),
            timeout=10,
        )

    assert all(response.status_code == 200 for response in responses)
    response_by_city = {
        response.json()["token"]: request["city"]
        for response, request in zip(responses, profiles.values(), strict=True)
    }
    tokens = list(response_by_city)
    hashes = [hash_bearer_token(token) for token in tokens]
    assert len(set(tokens)) == 2
    assert len(set(hashes)) == 2

    committed_user_ids: set[int] = set()
    committed_hashes: set[str] = set()
    for session in sessions:
        assert len(session.committed_users) == 1
        assert len(session.committed_tokens) == 1
        user = session.committed_users[0]
        token_row = session.committed_tokens[0]
        assert user["id"] == token_row["user_id"]
        expected_token = next(
            token
            for token, city in response_by_city.items()
            if city == user["city"]
        )
        assert token_row["token_hash"] == hash_bearer_token(expected_token)
        assert token_row["token_hash"] not in tokens
        committed_user_ids.add(user["id"])
        committed_hashes.add(token_row["token_hash"])

    assert committed_user_ids == {1101, 1102}
    assert committed_hashes == set(hashes)


def _override_session() -> Iterator[object]:
    yield object()


@pytest.mark.asyncio
async def test_exact_http_contract_needs_no_extra_authorization_header(monkeypatch) -> None:
    issued_profiles: list[EvaluatorTokenRequest] = []

    def fake_issue(session: object, profile: EvaluatorTokenRequest) -> str:
        issued_profiles.append(profile)
        return "fresh-evaluator-token"

    monkeypatch.setattr("app.api.eval.issue_evaluator_token", fake_issue)
    application = create_app(database_url=None)
    application.dependency_overrides[get_db_session] = _override_session
    transport = httpx.ASGITransport(app=application)
    request_body = {
        "diet": "veg",
        "allergens": [],
        "city": "Chennai",
        "budget": 500,
    }

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await asyncio.wait_for(
            client.post("/api/eval/token", json=request_body),
            timeout=5,
        )

    assert response.status_code == 200
    assert response.json() == {"token": "fresh-evaluator-token"}
    assert "authorization" not in response.request.headers
    assert len(issued_profiles) == 1
    assert issued_profiles[0].model_dump() == request_body


@pytest.mark.asyncio
async def test_invalid_http_profile_returns_422_without_issuing_token(monkeypatch) -> None:
    issue_called = False

    def fail_if_issued(session: object, profile: EvaluatorTokenRequest) -> str:
        nonlocal issue_called
        issue_called = True
        raise AssertionError("Invalid profile must not issue a token")

    monkeypatch.setattr("app.api.eval.issue_evaluator_token", fail_if_issued)
    application = create_app(database_url=None)
    application.dependency_overrides[get_db_session] = _override_session
    transport = httpx.ASGITransport(app=application)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await asyncio.wait_for(
            client.post(
                "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["unknown-allergen"],
                    "city": "Chennai",
                    "budget": 500,
                },
            ),
            timeout=5,
        )

    assert response.status_code == 422
    assert issue_called is False
