"""Focused tests for REST authentication, profile, and commerce adapters."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Self

import httpx
import pytest
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.main import create_app
from app.mcp_server.auth import hash_bearer_token
from app.schemas.orders import (
    AllergenSafetyCheck,
    BudgetSafetyCheck,
    DietSafetyCheck,
    OrderPreview,
    PlacedOrderResult,
    RestaurantOpenSafetyCheck,
    SafetyReceipt,
    SecondConfirmationRequiredResult,
)
from app.schemas.restaurant_search import (
    AddToCartOutput,
    GetMenuOutput,
    SearchRestaurantsOutput,
    ViewCartOutput,
)
from app.services.orders import OrderNotFoundError


class _Mappings:
    def __init__(self, rows: list[Mapping[str, Any]]) -> None:
        self.rows = rows

    def one_or_none(self) -> Mapping[str, Any] | None:
        return self.rows[0] if self.rows else None


class _Result:
    def __init__(
        self,
        *,
        rows: list[Mapping[str, Any]] | None = None,
        scalar: Any = None,
    ) -> None:
        self.rows = rows or []
        self.scalar = scalar

    def mappings(self) -> _Mappings:
        return _Mappings(self.rows)

    def scalar_one(self) -> Any:
        return self.scalar

    def scalar_one_or_none(self) -> Any:
        return self.scalar


class _Transaction:
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class _AccountStore:
    def __init__(self) -> None:
        self.users: dict[int, dict[str, Any]] = {}
        self.email_ids: dict[str, int] = {}
        self.tokens: dict[str, int] = {}
        self.next_user_id = 1


class _AccountSession:
    def __init__(self, store: _AccountStore) -> None:
        self.store = store

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def begin(self) -> _Transaction:
        return _Transaction()

    def execute(self, statement: Any, parameters: dict[str, Any]) -> _Result:
        sql = str(statement)
        if "SELECT users.id" in sql and "FROM api_tokens" in sql:
            return _Result(
                scalar=self.store.tokens.get(parameters["token_hash"])
            )
        if "INSERT INTO users" in sql:
            if parameters["email"] in self.store.email_ids:
                raise IntegrityError(sql, parameters, Exception("duplicate email"))
            user_id = self.store.next_user_id
            self.store.next_user_id += 1
            self.store.users[user_id] = dict(parameters, address=None)
            self.store.email_ids[parameters["email"]] = user_id
            return _Result(scalar=user_id)
        if "INSERT INTO api_tokens" in sql:
            self.store.tokens[parameters["token_hash"]] = parameters["user_id"]
            return _Result()
        if "SELECT id, password_hash" in sql:
            user_id = self.store.email_ids.get(parameters["email"])
            if user_id is None:
                return _Result()
            return _Result(
                rows=[
                    {
                        "id": user_id,
                        "password_hash": self.store.users[user_id]["password_hash"],
                    }
                ]
            )
        if "SELECT diet, allergens, city, budget, address" in sql:
            user = self.store.users.get(parameters["user_id"])
            return _Result(rows=[user] if user else [])
        if "UPDATE users" in sql:
            user = self.store.users.get(parameters["user_id"])
            if user is None:
                return _Result()
            user.update(
                {
                    key: parameters[key]
                    for key in ("diet", "allergens", "city", "budget", "address")
                }
            )
            return _Result(rows=[user])
        raise AssertionError(f"Unexpected SQL in REST test fake: {sql}")


class _AccountSessionFactory:
    def __init__(self, store: _AccountStore) -> None:
        self.store = store

    def __call__(self) -> _AccountSession:
        return _AccountSession(self.store)


@asynccontextmanager
async def _running_app(app):
    async with app.router.lifespan_context(app):
        yield


def _signup_body(email: str = "person@example.com") -> dict[str, Any]:
    return {
        "email": email,
        "password": "correct horse battery",
        "diet": "Vegetarian",
        "allergens": ["Peanuts"],
        "city": " Chennai ",
        "budget": 1200,
    }


def _preview() -> OrderPreview:
    return OrderPreview(
        confirmation_id="00000000-0000-4000-8000-000000000001",
        step=1,
        items=[],
        total=400,
        eta_minutes=30,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        safety_receipt=SafetyReceipt(
            allergens=AllergenSafetyCheck(passed=True, names=[]),
            diet=DietSafetyCheck(passed=True, profile="veg"),
            budget=BudgetSafetyCheck(within=True, budget=1200),
            restaurant_open=RestaurantOpenSafetyCheck(passed=True),
        ),
    )


@pytest.mark.asyncio
async def test_rest_routes_auth_profile_and_order_confirmation_flow(monkeypatch) -> None:
    import app.api.commerce as commerce_api

    store = _AccountStore()
    app = create_app(
        database_url=None,
        session_factory=_AccountSessionFactory(store),  # type: ignore[arg-type]
    )
    calls: list[tuple[str, int, dict[str, Any]]] = []

    def search(session, *, user_id: int, dish_name: str | None):
        del session
        calls.append(("search", user_id, {"dish_name": dish_name}))
        return SearchRestaurantsOutput(
            reason="results_found", message="Found restaurants.", restaurants=[]
        )

    def menu(session, *, user_id: int, restaurant_id: str):
        del session
        calls.append(("menu", user_id, {"restaurant_id": restaurant_id}))
        return GetMenuOutput(
            reason="restaurant_not_found",
            message="Not found.",
            restaurant=None,
            dishes=[],
        )

    def add(session, *, user_id: int, dish_id: str, quantity: int):
        del session
        calls.append(
            ("add", user_id, {"dish_id": dish_id, "quantity": quantity})
        )
        return AddToCartOutput(
            outcome="item_set", message="Quantity set.", cart=None
        )

    def view_cart(session, *, user_id: int):
        del session
        calls.append(("cart", user_id, {}))
        return ViewCartOutput(message="Your cart is empty.", cart=None)

    def preview_order(session, *, user_id: int):
        del session
        calls.append(("preview", user_id, {}))
        return _preview()

    def place_order(session, *, user_id: int, confirmation_id: str):
        del session
        calls.append(("place", user_id, {"confirmation_id": confirmation_id}))
        if confirmation_id == "00000000-0000-4000-8000-000000000001":
            second = _preview().model_copy(
                update={
                    "confirmation_id": "00000000-0000-4000-8000-000000000002",
                    "step": 2,
                    "total": 2400,
                }
            )
            return SecondConfirmationRequiredResult(
                status="second_confirmation_required", preview=second
            )
        return PlacedOrderResult(status="placed", order_id=44, eta_minutes=30)

    def track_order(session, *, user_id: int, order_id: int):
        del session
        calls.append(("track", user_id, {"order_id": order_id}))
        if user_id != 1:
            raise OrderNotFoundError("Order not found.")
        return {
            "order_id": order_id,
            "status": "PLACED",
            "total": 2400,
            "eta_minutes": 30,
            "placed_at": datetime.now(UTC),
        }

    def cancel_order(session, *, user_id: int, order_id: int):
        del session
        calls.append(("cancel", user_id, {"order_id": order_id}))
        return {"order_id": order_id, "status": "CANCELLED"}

    monkeypatch.setattr(commerce_api, "run_search_restaurants", search)
    monkeypatch.setattr(commerce_api, "run_get_menu", menu)
    monkeypatch.setattr(commerce_api, "run_add_to_cart", add)
    monkeypatch.setattr(commerce_api, "run_view_cart", view_cart)
    monkeypatch.setattr(commerce_api, "run_preview_order", preview_order)
    monkeypatch.setattr(commerce_api, "run_place_order", place_order)
    monkeypatch.setattr(commerce_api, "run_track_order", track_order)
    monkeypatch.setattr(commerce_api, "run_cancel_order", cancel_order)

    transport = httpx.ASGITransport(app=app)
    async with (
        _running_app(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
    ):
        signup = await client.post("/api/auth/signup", json=_signup_body())
        first_token = signup.json()["token"]
        login = await client.post(
            "/api/auth/login",
            json={"email": " PERSON@EXAMPLE.COM ", "password": "correct horse battery"},
        )
        token = login.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        profile = await client.get("/api/profile", headers=headers)
        updated_profile = await client.put(
            "/api/profile",
            headers=headers,
            json={
                "diet": "jain",
                "allergens": ["Tree nut"],
                "city": "Mumbai",
                "budget": 900,
                "address": "New saved address",
            },
        )
        restaurants = await client.get(
            "/api/restaurants?dish_name= dosa ", headers=headers
        )
        menu_response = await client.get(
            "/api/restaurants/R001/menu", headers=headers
        )
        cart_item = await client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": "D001", "quantity": 3},
        )
        cart = await client.get("/api/cart", headers=headers)
        preview = await client.post("/api/orders/preview", headers=headers)
        missing_confirmation = await client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": preview.json()["confirmation_id"]},
        )
        false_confirmation = await client.post(
            "/api/orders",
            headers=headers,
            json={
                "confirmation_id": preview.json()["confirmation_id"],
                "user_confirmed": False,
            },
        )
        non_boolean_confirmation = await client.post(
            "/api/orders",
            headers=headers,
            json={
                "confirmation_id": preview.json()["confirmation_id"],
                "user_confirmed": 1,
            },
        )
        first_place = await client.post(
            "/api/orders",
            headers=headers,
            json={
                "confirmation_id": preview.json()["confirmation_id"],
                "user_confirmed": True,
            },
        )
        second_false_confirmation = await client.post(
            "/api/orders",
            headers=headers,
            json={
                "confirmation_id": first_place.json()["preview"]["confirmation_id"],
                "user_confirmed": False,
            },
        )
        second_place = await client.post(
            "/api/orders",
            headers=headers,
            json={
                "confirmation_id": first_place.json()["preview"]["confirmation_id"],
                "user_confirmed": True,
            },
        )
        tracked = await client.get("/api/orders/44", headers=headers)
        cancelled = await client.post("/api/orders/44/cancel", headers=headers)
        malformed = await client.put(
            "/api/profile",
            headers=headers,
            json={
                "diet": "veg",
                "allergens": [],
                "city": "Chennai",
                "budget": 100,
                "address": None,
                "user_id": 999,
            },
        )

        second_signup = await client.post(
            "/api/auth/signup", json=_signup_body("other@example.com")
        )
        root = await client.get("/")
        cross_user = await client.get(
            "/api/orders/44",
            headers={"Authorization": f"Bearer {second_signup.json()['token']}"},
        )
        invalid_order_id = await client.get("/api/orders/0", headers=headers)
        unauthenticated = await client.get("/api/cart")

    assert signup.status_code == 201
    assert login.status_code == 200
    assert first_token != token
    assert all(row["password_hash"].startswith("scrypt$") for row in store.users.values())
    assert hash_bearer_token(first_token) in store.tokens
    assert profile.json() == {
        "diet": "veg",
        "allergens": ["peanut"],
        "city": "Chennai",
        "budget": 1200,
        "address": None,
    }
    assert updated_profile.json()["allergens"] == ["tree_nut"]
    assert updated_profile.json()["address"] == "New saved address"
    assert restaurants.status_code == menu_response.status_code == 200
    assert cart_item.status_code == cart.status_code == 200
    assert preview.status_code == 200
    assert missing_confirmation.status_code == 422
    assert false_confirmation.status_code == 400
    assert non_boolean_confirmation.status_code == 422
    assert first_place.json()["status"] == "second_confirmation_required"
    assert second_false_confirmation.status_code == 400
    assert second_place.json() == {
        "status": "placed",
        "order_id": 44,
        "eta_minutes": 30,
    }
    assert tracked.status_code == cancelled.status_code == 200
    assert cancelled.json() == {"order_id": 44, "status": "CANCELLED"}
    assert malformed.status_code == 422
    assert root.status_code == 200
    assert root.headers["content-type"].startswith("text/html")
    assert cross_user.status_code == 404
    assert invalid_order_id.status_code == 422
    assert unauthenticated.status_code == 401
    assert calls == [
        ("search", 1, {"dish_name": "dosa"}),
        ("menu", 1, {"restaurant_id": "R001"}),
        ("add", 1, {"dish_id": "D001", "quantity": 3}),
        ("cart", 1, {}),
        ("preview", 1, {}),
        (
            "place",
            1,
            {"confirmation_id": "00000000-0000-4000-8000-000000000001"},
        ),
        (
            "place",
            1,
            {"confirmation_id": "00000000-0000-4000-8000-000000000002"},
        ),
        ("track", 1, {"order_id": 44}),
        ("cancel", 1, {"order_id": 44}),
        ("track", 2, {"order_id": 44}),
    ]


@pytest.mark.asyncio
async def test_rest_auth_validation_and_service_failures_are_safe(monkeypatch) -> None:
    import app.api.commerce as commerce_api

    store = _AccountStore()
    app = create_app(
        database_url=None,
        session_factory=_AccountSessionFactory(store),  # type: ignore[arg-type]
    )
    transport = httpx.ASGITransport(app=app)

    async with (
        _running_app(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
    ):
        invalid_diet = await client.post(
            "/api/auth/signup", json={**_signup_body(), "diet": "anything"}
        )
        unknown_allergen = await client.post(
            "/api/auth/signup",
            json={**_signup_body(), "allergens": ["mystery allergen"]},
        )
        signup = await client.post("/api/auth/signup", json=_signup_body())
        duplicate = await client.post("/api/auth/signup", json=_signup_body())
        bad_login = await client.post(
            "/api/auth/login",
            json={"email": "person@example.com", "password": "wrong password"},
        )
        headers = {"Authorization": f"Bearer {signup.json()['token']}"}

        def fail_search(*args, **kwargs):
            raise SQLAlchemyError("private database detail")

        monkeypatch.setattr(commerce_api, "run_search_restaurants", fail_search)
        service_failure = await client.get("/api/restaurants", headers=headers)

    assert invalid_diet.status_code == 422
    assert unknown_allergen.status_code == 422
    assert duplicate.status_code == 409
    assert bad_login.status_code == 401
    assert service_failure.status_code == 503
    assert "private database detail" not in service_failure.text
