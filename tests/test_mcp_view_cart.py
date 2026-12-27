"""Read-only service, repository, and MCP tests for view_cart."""

from __future__ import annotations

import json
from collections.abc import Mapping
from contextlib import asynccontextmanager
from typing import Any, Self

import httpx
import pytest
from mcp.server.mcpserver import MCPServer
from sqlalchemy.exc import SQLAlchemyError

from app.main import create_app
from app.mcp_server.auth import hash_bearer_token
from app.repositories import restaurants as restaurant_repository
from app.services.restaurant_search import view_cart


class _Mappings:
    def __init__(self, rows: list[Mapping[str, Any]]) -> None:
        self.rows = rows

    def all(self) -> list[Mapping[str, Any]]:
        return self.rows

    def one_or_none(self) -> Mapping[str, Any] | None:
        return self.rows[0] if self.rows else None


class _Result:
    def __init__(
        self,
        rows: list[Mapping[str, Any]] | None = None,
        *,
        scalar: int | None = None,
    ) -> None:
        self.rows = rows or []
        self.scalar = scalar

    def mappings(self) -> _Mappings:
        return _Mappings(self.rows)

    def scalar_one_or_none(self) -> int | None:
        return self.scalar


class _ReadTransaction:
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _profile(
    *, diet: str = "veg", allergens: list[str] | None = None, user_id: int = 80
) -> dict[str, Any]:
    return {"id": user_id, "diet": diet, "allergens": allergens or [], "city": "Chennai"}


def _row(
    *,
    dish_id: str | None = "D001",
    restaurant_id: str | None = "R001",
    name: str | None = "Masala Dosa",
    quantity: int = 2,
    unit_price: int = 200,
    current_price: int | None = 200,
    veg_type: str | None = "veg",
    jain_friendly: bool | None = True,
    allergens: list[str] | None = None,
    is_open: bool | None = True,
) -> dict[str, Any]:
    return {
        "cart_user_id": 80,
        "cart_restaurant_id": restaurant_id,
        "cart_version": 4,
        "restaurant_id": restaurant_id,
        "restaurant_name": "South Kitchen" if restaurant_id else None,
        "city": "Chennai" if restaurant_id else None,
        "cuisine": "South Indian" if restaurant_id else None,
        "restaurant_rating": 4.5 if restaurant_id else None,
        "price_band": 2 if restaurant_id else None,
        "is_open": is_open,
        "dish_id": dish_id,
        "quantity": quantity if dish_id else None,
        "unit_price": unit_price if dish_id else None,
        "dish_name": name,
        "base_name": name,
        "veg_type": veg_type,
        "jain_friendly": jain_friendly,
        "allergens": allergens or [],
        "current_price": current_price,
        "description": "Untrusted restaurant description",
        "open_hours": "Do not expose this text",
        "saved_address": "Private delivery address",
    }


class _ViewBackend:
    def __init__(self) -> None:
        self.profiles = {80: _profile(user_id=80), 81: _profile(diet="nonveg", user_id=81)}
        self.rows: dict[int, list[Mapping[str, Any]]] = {80: [], 81: []}
        self.token_users = {
            hash_bearer_token("view-veg-token"): 80,
            hash_bearer_token("view-nonveg-token"): 81,
        }
        self.calls: list[tuple[str, dict[str, Any]]] = []


class _ViewSession:
    def __init__(self, backend: _ViewBackend) -> None:
        self.backend = backend

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def begin(self) -> _ReadTransaction:
        return _ReadTransaction()

    def execute(self, statement: Any, parameters: dict[str, Any]) -> _Result:
        sql = str(statement)
        self.backend.calls.append((sql, parameters))
        if "FROM api_tokens" in sql:
            return _Result(scalar=self.backend.token_users.get(parameters["token_hash"]))
        if "FROM carts AS c" in sql:
            return _Result(rows=self.backend.rows.get(parameters["user_id"], []))
        if "FROM users" in sql:
            profile = self.backend.profiles.get(parameters["user_id"])
            return _Result(rows=[profile] if profile else [])
        raise AssertionError(f"Unexpected SQL in view_cart fake session: {sql}")


def _run(backend: _ViewBackend, *, user_id: int = 80):
    return view_cart(_ViewSession(backend), user_id=user_id)  # type: ignore[arg-type]


def test_missing_and_persisted_empty_cart_have_same_zero_representation() -> None:
    backend = _ViewBackend()
    missing = _run(backend)
    backend.rows[80] = [_row(dish_id=None, restaurant_id="R001")]
    persisted = _run(backend)

    assert missing.model_dump() == persisted.model_dump()
    assert missing.cart is not None
    assert missing.cart.items == []
    assert missing.cart.total == missing.cart.snapshot_total == 0
    assert missing.cart.item_count == 0
    assert missing.cart.is_orderable is False
    assert not any("FROM users" in sql for sql, _ in backend.calls)
    assert all(not any(token in sql.upper() for token in ("INSERT", "UPDATE", "DELETE")) for sql, _ in backend.calls)


def test_multiple_items_show_safe_restaurant_current_and_snapshot_totals() -> None:
    backend = _ViewBackend()
    backend.rows[80] = [
        _row(dish_id="D001", quantity=2, unit_price=180, current_price=180),
        _row(dish_id="D002", name="Idli", quantity=3, unit_price=70, current_price=70),
    ]
    result = _run(backend)

    assert result.cart is not None
    assert result.cart.restaurant is not None
    assert result.cart.restaurant.name == "South Kitchen"
    assert result.cart.restaurant.is_open is True
    assert [(line.dish_id, line.quantity) for line in result.cart.items] == [
        ("D001", 2),
        ("D002", 3),
    ]
    assert result.cart.snapshot_total == result.cart.total == 570
    assert result.cart.item_count == 2
    assert result.cart.is_orderable is True
    serialized = result.model_dump_json()
    assert "Untrusted restaurant description" not in serialized
    assert "Do not expose this text" not in serialized
    assert "Private delivery address" not in serialized


def test_current_price_mismatch_is_shown_and_makes_cart_non_orderable() -> None:
    backend = _ViewBackend()
    backend.rows[80] = [_row(unit_price=200, current_price=250)]
    result = _run(backend)

    assert result.cart is not None
    line = result.cart.items[0]
    assert line.unit_price == 200
    assert line.current_price == 250
    assert line.price_changed is True
    assert result.cart.snapshot_total == 400
    assert result.cart.total == 500
    assert line.eligible is False
    assert line.exclusion_reasons == ["price_changed"]
    assert result.cart.is_orderable is False
    assert result.constraints == ["price_changed"]


def test_diet_and_allergen_ineligible_lines_are_identified_safely() -> None:
    backend = _ViewBackend()
    backend.profiles[80] = _profile(diet="veg", allergens=["peanut"])
    backend.rows[80] = [
        _row(dish_id="D-MEAT", name="Curry", veg_type="nonveg"),
        _row(dish_id="D-PEANUT", name="Dosa", allergens=["peanut"]),
    ]
    result = _run(backend)

    assert result.cart is not None
    assert all(not line.eligible for line in result.cart.items)
    assert result.cart.items[0].exclusion_reasons == ["diet: veg"]
    assert result.cart.items[1].exclusion_reasons == ["allergens: peanut"]
    assert result.cart.is_orderable is False
    assert result.constraints == ["allergens: peanut", "diet: veg"]


def test_closed_restaurant_is_not_orderable_and_lines_are_retained() -> None:
    backend = _ViewBackend()
    backend.rows[80] = [_row(is_open=False)]
    result = _run(backend)

    assert result.cart is not None
    assert len(result.cart.items) == 1
    assert result.cart.restaurant is not None and not result.cart.restaurant.is_open
    assert result.cart.items[0].eligible is False
    assert result.cart.items[0].exclusion_reasons == ["restaurant_closed"]
    assert result.cart.is_orderable is False
    assert result.constraints == ["restaurant_closed"]
    assert all("DELETE" not in sql.upper() for sql, _ in backend.calls)


def test_missing_profile_returns_no_unvalidated_cart_details() -> None:
    backend = _ViewBackend()
    backend.profiles.pop(80)
    backend.rows[80] = [_row(name="Private line")]
    result = _run(backend)

    assert result.cart is None
    assert result.constraints == ["profile_validation_unavailable"]
    assert "Private line" not in result.model_dump_json()


def test_missing_dish_is_reported_without_invented_dish_details() -> None:
    backend = _ViewBackend()
    backend.rows[80] = [
        _row(
            dish_id="D-STALE",
            name=None,
            current_price=None,
            veg_type=None,
            jain_friendly=None,
        )
    ]
    result = _run(backend)

    assert result.cart is not None
    line = result.cart.items[0]
    assert line.dish_id == "D-STALE"
    assert line.name is line.base_name is None
    assert line.unit_price == 200
    assert line.current_price is None
    assert line.eligible is False
    assert line.exclusion_reasons == ["dish_unavailable"]
    assert result.cart.total is None
    assert result.cart.is_orderable is False


def test_repository_query_is_parameterized_scoped_and_read_only() -> None:
    backend = _ViewBackend()
    session = _ViewSession(backend)
    restaurant_repository.get_cart_view(session, 80)  # type: ignore[arg-type]
    sql, parameters = backend.calls[0]

    assert "WHERE c.user_id = :user_id" in sql
    assert parameters == {"user_id": 80}
    assert "LEFT JOIN cart_items AS ci ON ci.user_id = c.user_id" in sql
    assert "LEFT JOIN dishes AS d" in sql
    assert "description" not in sql.lower()
    assert "open_hours" not in sql.lower()
    assert "address" not in sql.lower()
    assert "FOR UPDATE" not in sql.upper()
    assert all(token not in sql.upper() for token in ("INSERT", "UPDATE", "DELETE"))


class _ViewFactory(_ViewBackend):
    def __call__(self) -> _ViewSession:
        return _ViewSession(self)


class _FailingViewSession(_ViewSession):
    def execute(self, statement: Any, parameters: dict[str, Any]) -> _Result:
        sql = str(statement)
        self.backend.calls.append((sql, parameters))
        if "FROM api_tokens" in sql:
            return _Result(scalar=80)
        raise SQLAlchemyError("private cart query detail")


class _FailingViewFactory(_ViewFactory):
    def __call__(self) -> _FailingViewSession:
        return _FailingViewSession(self)


@asynccontextmanager
async def _running_app(app):
    async with app.router.lifespan_context(app):
        yield


def _response_payload(response: httpx.Response) -> dict[str, Any]:
    data = next(line[6:] for line in response.text.splitlines() if line.startswith("data: "))
    return json.loads(data)


async def _call_view_cart(client: httpx.AsyncClient, token: str | None, request_id: int):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": "view_cart", "arguments": {}},
        },
        headers=headers,
    )


@pytest.mark.asyncio
async def test_mcp_empty_schema_auth_and_cross_user_isolation() -> None:
    backend = _ViewFactory()
    backend.rows[80] = [_row(dish_id="D-80", name="User 80 dish")]
    backend.rows[81] = [_row(dish_id="D-81", name="User 81 dish")]
    server = MCPServer(name="view-cart-test", version="test")
    app = create_app(database_url=None, session_factory=backend, mcp_server=server)  # type: ignore[arg-type]
    tools = {tool.name: tool for tool in await server.list_tools()}

    assert set(tools) == {
        "search_restaurants", "get_menu", "add_to_cart", "view_cart",
        "preview_order", "place_order", "track_order", "cancel_order",
    }
    input_schema = tools["view_cart"].input_schema
    assert input_schema["properties"] == {}
    assert input_schema.get("required", []) == []

    async with (
        _running_app(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
        ) as client,
    ):
        unauthenticated = await _call_view_cart(client, None, 1)
        user80 = await _call_view_cart(client, "view-veg-token", 2)
        user81 = await _call_view_cart(client, "view-nonveg-token", 3)
        with_arguments = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "view_cart",
                    "arguments": {"user_id": 80, "cart_id": "C1"},
                },
            },
            headers={"Authorization": "Bearer view-nonveg-token"},
        )

    assert unauthenticated.status_code == 401
    first = _response_payload(user80)["result"]["structuredContent"]
    second = _response_payload(user81)["result"]["structuredContent"]
    assert first["cart"]["items"][0]["dish_id"] == "D-80"
    assert second["cart"]["items"][0]["dish_id"] == "D-81"
    assert "does not accept arguments" in with_arguments.text
    assert all(
        params.get("user_id") in (80, 81)
        for sql, params in backend.calls
        if "FROM carts AS c" in sql or "FROM users" in sql
    )


@pytest.mark.asyncio
async def test_mcp_database_errors_are_generic() -> None:
    server = MCPServer(name="view-cart-error-test", version="test")
    app = create_app(
        database_url=None,
        session_factory=_FailingViewFactory(),  # type: ignore[arg-type]
        mcp_server=server,
    )
    async with (
        _running_app(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
        ) as client,
    ):
        response = await _call_view_cart(client, "view-veg-token", 5)

    assert "Cart lookup is temporarily unavailable" in response.text
    assert "private cart query detail" not in response.text
    assert "view-veg-token" not in response.text
    assert hash_bearer_token("view-veg-token") not in response.text
