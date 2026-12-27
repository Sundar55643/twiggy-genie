"""Official MCP Streamable HTTP app with database-backed bearer auth."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from typing import Annotated

from mcp.server.auth.middleware.auth_context import (
    AuthContextMiddleware,
    get_access_token,
)
from mcp.server.auth.middleware.bearer_auth import (
    BearerAuthBackend,
    RequireAuthMiddleware,
)
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field, StrictStr, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.types import Receive, Scope, Send

from app.mcp_server.auth import DatabaseTokenVerifier, SessionFactoryProvider
from app.schemas.orders import (
    CancelOrderInput,
    CancelOrderOutput,
    OrderPreview,
    PlaceOrderInput,
    PlaceOrderOutput,
    TrackOrderInput,
    TrackOrderOutput,
)
from app.schemas.restaurant_search import (
    AddToCartInput,
    AddToCartOutput,
    GetMenuInput,
    GetMenuOutput,
    SearchRestaurantsInput,
    SearchRestaurantsOutput,
    ViewCartOutput,
)
from app.services.orders import OrderNotFoundError, OrderRejectedError
from app.services.orders import cancel_order as run_cancel_order
from app.services.orders import place_order as run_place_order
from app.services.orders import preview_order as run_preview_order
from app.services.orders import track_order as run_track_order
from app.services.restaurant_search import SearchProfileMissingError
from app.services.restaurant_search import add_to_cart as run_add_to_cart
from app.services.restaurant_search import get_menu as run_get_menu
from app.services.restaurant_search import search_restaurants as run_restaurant_search
from app.services.restaurant_search import view_cart as run_view_cart


class _MCPPathAuthRouter:
    """Apply bearer middleware only to the exact public MCP route."""

    def __init__(self, authenticated_app: Starlette, unauthenticated_app: Starlette) -> None:
        self.authenticated_app = authenticated_app
        self.unauthenticated_app = unauthenticated_app
        self.router = authenticated_app.router

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") == "/mcp":
            await self.authenticated_app(scope, receive, send)
            return
        await self.unauthenticated_app(scope, receive, send)


def _transport_security() -> TransportSecuritySettings:
    """Allow localhost plus this deployment's own hostnames on /mcp."""
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
    for key in ("PUBLIC_HOST", "VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL"):
        host = os.environ.get(key, "").strip()
        if host:
            hosts.append(host)
            origins.append(f"https://{host}")
    return TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)


def create_mcp_asgi_app(
    session_factory_provider: SessionFactoryProvider,
    *,
    server: MCPServer | None = None,
) -> _MCPPathAuthRouter:
    """Build the stateless MCP transport and wrap it in ordered auth middleware."""
    verifier = DatabaseTokenVerifier(session_factory_provider)
    server = server or MCPServer(name="twiggy-genie", version="0.1.0")
    streamable_app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        transport_security=_transport_security(),
    )

    @server.tool(
        name="search_restaurants",
        description=(
            "Find restaurants in the authenticated user's city. Optionally match a dish name; "
            "returned dishes satisfy the user's diet and allergen profile. Closed restaurants "
            "are identified with is_open=false and are not represented as orderable."
        ),
        structured_output=True,
    )
    async def search_restaurants(
        dish_name: Annotated[str | None, Field(max_length=100)] = None,
    ) -> SearchRestaurantsOutput:
        """Search safe restaurants using only the authenticated user's profile."""
        access_token = get_access_token()
        if access_token is None or access_token.subject is None:
            raise ToolError("Authentication is required to search restaurants. Please retry with your bearer token.")
        try:
            user_id = int(access_token.subject)
            if user_id <= 0:
                raise ValueError
        except ValueError:
            raise ToolError("The authenticated user context is invalid. Please obtain a fresh bearer token.") from None

        search_input = SearchRestaurantsInput(dish_name=dish_name)

        def search_in_worker() -> SearchRestaurantsOutput:
            session_factory = session_factory_provider()
            if session_factory is None:
                raise RuntimeError("Database session factory is unavailable")
            with session_factory() as session:
                return run_restaurant_search(
                    session,
                    user_id=user_id,
                    dish_name=search_input.dish_name,
                )

        try:
            return await asyncio.to_thread(search_in_worker)
        except SearchProfileMissingError:
            raise ToolError("Your user profile is unavailable. Please create a profile and try again.") from None
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise ToolError("Restaurant search is temporarily unavailable. Please try again.") from None

    @server.tool(
        name="get_menu",
        description=(
            "Get a restaurant's menu filtered by the authenticated user's diet and allergen "
            "profile. Closed restaurants may be browsed but are not orderable."
        ),
        structured_output=True,
    )
    async def get_menu(
        restaurant_id: Annotated[StrictStr, Field(min_length=1, max_length=100)],
    ) -> GetMenuOutput:
        """Return profile-safe dishes for one restaurant ID."""
        access_token = get_access_token()
        if access_token is None or access_token.subject is None:
            raise ToolError("Authentication is required to get a menu. Please retry with your bearer token.")
        try:
            user_id = int(access_token.subject)
            if user_id <= 0:
                raise ValueError
        except ValueError:
            raise ToolError("The authenticated user context is invalid. Please obtain a fresh bearer token.") from None

        menu_input = GetMenuInput(restaurant_id=restaurant_id)

        def get_menu_in_worker() -> GetMenuOutput:
            session_factory = session_factory_provider()
            if session_factory is None:
                raise RuntimeError("Database session factory is unavailable")
            with session_factory() as session:
                return run_get_menu(
                    session,
                    user_id=user_id,
                    restaurant_id=menu_input.restaurant_id,
                )

        try:
            return await asyncio.to_thread(get_menu_in_worker)
        except SearchProfileMissingError:
            raise ToolError("Your user profile is unavailable. Please create a profile and try again.") from None
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise ToolError("Menu lookup is temporarily unavailable. Please try again.") from None

    @server.tool(
        name="add_to_cart",
        description=(
            "Set a dish's quantity in the authenticated user's cart. Quantity 0 removes the dish; "
            "positive quantities set the exact quantity from 1 to 50."
        ),
        structured_output=True,
    )
    async def add_to_cart(
        dish_id: Annotated[StrictStr, Field(min_length=1, max_length=100)],
        quantity: Annotated[int, Field(strict=True)],
        context: Context,
    ) -> AddToCartOutput:
        """Set or remove a dish quantity using the authenticated user's cart."""
        request_params = context.request_context.params or {}
        raw_arguments = request_params.get("arguments")
        if not isinstance(raw_arguments, Mapping) or set(raw_arguments) != {"dish_id", "quantity"}:
            raise ToolError("Only dish_id and quantity are accepted. Please send those two fields only.")

        access_token = get_access_token()
        if access_token is None or access_token.subject is None:
            raise ToolError("Authentication is required to update your cart. Please retry with your bearer token.")
        try:
            user_id = int(access_token.subject)
            if user_id <= 0:
                raise ValueError
        except ValueError:
            raise ToolError("The authenticated user context is invalid. Please obtain a fresh bearer token.") from None

        cart_input = AddToCartInput(dish_id=dish_id, quantity=quantity)

        def add_to_cart_in_worker() -> AddToCartOutput:
            session_factory = session_factory_provider()
            if session_factory is None:
                raise RuntimeError("Database session factory is unavailable")
            with session_factory() as session:
                return run_add_to_cart(
                    session,
                    user_id=user_id,
                    dish_id=cart_input.dish_id,
                    quantity=cart_input.quantity,
                )

        try:
            return await asyncio.to_thread(add_to_cart_in_worker)
        except SearchProfileMissingError:
            raise ToolError("Your user profile is unavailable. Please create a profile and try again.") from None
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise ToolError("Cart update is temporarily unavailable. Please try again.") from None

    @server.tool(
        name="view_cart",
        description=(
            "View the authenticated user's current cart, including current eligibility and price checks. "
            "This tool does not change the cart."
        ),
        structured_output=True,
    )
    async def view_cart(context: Context) -> ViewCartOutput:
        """Read the authenticated user's cart without accepting a user or cart identifier."""
        request_params = context.request_context.params or {}
        raw_arguments = request_params.get("arguments")
        if raw_arguments is not None and (
            not isinstance(raw_arguments, Mapping) or bool(raw_arguments)
        ):
            raise ToolError("view_cart does not accept arguments. Call it without arguments.")

        access_token = get_access_token()
        if access_token is None or access_token.subject is None:
            raise ToolError("Authentication is required to view your cart. Please retry with your bearer token.")
        try:
            user_id = int(access_token.subject)
            if user_id <= 0:
                raise ValueError
        except ValueError:
            raise ToolError("The authenticated user context is invalid. Please obtain a fresh bearer token.") from None

        def view_cart_in_worker() -> ViewCartOutput:
            session_factory = session_factory_provider()
            if session_factory is None:
                raise RuntimeError("Database session factory is unavailable")
            with session_factory() as session:
                return run_view_cart(session, user_id=user_id)

        try:
            return await asyncio.to_thread(view_cart_in_worker)
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise ToolError("Cart lookup is temporarily unavailable. Please try again.") from None

    @server.tool(
        name="preview_order",
        description=(
            "Create a five-minute order preview for the authenticated user's complete cart. "
            "The preview rechecks current dish prices, diet and allergens, restaurant status, "
            "budget and ETA. Do not call place_order until the user has explicitly approved "
            "this preview. For totals above ₹2,000, the returned second preview requires a "
            "second explicit user approval."
        ),
        structured_output=True,
    )
    async def preview_order(context: Context) -> OrderPreview:
        """Return the authenticated user's validated cart preview."""
        request_params = context.request_context.params or {}
        raw_arguments = request_params.get("arguments")
        if raw_arguments is not None and (
            not isinstance(raw_arguments, Mapping) or bool(raw_arguments)
        ):
            raise ToolError("preview_order does not accept arguments. Call it without arguments.")

        access_token = get_access_token()
        if access_token is None or access_token.subject is None:
            raise ToolError("Authentication is required to preview an order. Please retry with your bearer token.")
        try:
            user_id = int(access_token.subject)
            if user_id <= 0:
                raise ValueError
        except ValueError:
            raise ToolError("The authenticated user context is invalid. Please obtain a fresh bearer token.") from None

        def preview_in_worker() -> OrderPreview:
            session_factory = session_factory_provider()
            if session_factory is None:
                raise RuntimeError("Database session factory is unavailable")
            with session_factory() as session:
                return run_preview_order(session, user_id=user_id)

        try:
            return await asyncio.to_thread(preview_in_worker)
        except OrderRejectedError as exc:
            raise ToolError(str(exc)) from None
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise ToolError("Order preview is temporarily unavailable. Please try again.") from None

    @server.tool(
        name="place_order",
        description=(
            "Place an order using exactly one confirmation_id from a current preview. "
            "Only invoke this tool after the user explicitly says yes or confirms the exact "
            "preview. A confirmation ID alone is not consent. For an order above ₹2,000, "
            "the first call returns a new step-2 preview; obtain a second explicit approval "
            "before calling this tool with that new confirmation_id."
        ),
        structured_output=True,
    )
    async def place_order(
        confirmation_id: Annotated[StrictStr, Field(min_length=36, max_length=36)],
        context: Context,
    ) -> PlaceOrderOutput:
        """Place only after the caller has obtained the user's explicit approval."""
        request_params = context.request_context.params or {}
        raw_arguments = request_params.get("arguments")
        if not isinstance(raw_arguments, Mapping) or set(raw_arguments) != {"confirmation_id"}:
            raise ToolError("Only confirmation_id is accepted. Send that field only.")

        access_token = get_access_token()
        if access_token is None or access_token.subject is None:
            raise ToolError("Authentication is required to place an order. Please retry with your bearer token.")
        try:
            user_id = int(access_token.subject)
            if user_id <= 0:
                raise ValueError
        except ValueError:
            raise ToolError("The authenticated user context is invalid. Please obtain a fresh bearer token.") from None

        try:
            order_input = PlaceOrderInput(confirmation_id=confirmation_id)
        except ValidationError:
            raise ToolError("The confirmation_id is invalid. Request a fresh order preview.") from None

        def place_in_worker() -> PlaceOrderOutput:
            session_factory = session_factory_provider()
            if session_factory is None:
                raise RuntimeError("Database session factory is unavailable")
            with session_factory() as session:
                return run_place_order(
                    session,
                    user_id=user_id,
                    confirmation_id=order_input.confirmation_id,
                )

        try:
            return await asyncio.to_thread(place_in_worker)
        except OrderRejectedError as exc:
            raise ToolError(str(exc)) from None
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise ToolError("Order placement is temporarily unavailable. Please try again.") from None

    @server.tool(
        name="track_order",
        description=(
            "Track an order belonging to the authenticated user. Status is derived from "
            "placed_at and the order's ETA; another user's order is reported as not found."
        ),
        structured_output=True,
    )
    async def track_order(
        order_id: Annotated[int, Field(gt=0, strict=True)],
        context: Context,
    ) -> TrackOrderOutput:
        """Return the authenticated user's order status and delivery details."""
        request_params = context.request_context.params or {}
        raw_arguments = request_params.get("arguments")
        if not isinstance(raw_arguments, Mapping) or set(raw_arguments) != {"order_id"}:
            raise ToolError("Only order_id is accepted. Send that field only.")

        access_token = get_access_token()
        if access_token is None or access_token.subject is None:
            raise ToolError("Authentication is required to track an order. Please retry with your bearer token.")
        try:
            user_id = int(access_token.subject)
            if user_id <= 0:
                raise ValueError
        except ValueError:
            raise ToolError("The authenticated user context is invalid. Please obtain a fresh bearer token.") from None

        try:
            order_input = TrackOrderInput(order_id=order_id)
        except ValidationError:
            raise ToolError("The order_id is invalid. Provide a positive order ID.") from None

        def track_in_worker() -> TrackOrderOutput:
            session_factory = session_factory_provider()
            if session_factory is None:
                raise RuntimeError("Database session factory is unavailable")
            with session_factory() as session:
                return run_track_order(
                    session, user_id=user_id, order_id=order_input.order_id
                )

        try:
            return await asyncio.to_thread(track_in_worker)
        except OrderNotFoundError as exc:
            raise ToolError(str(exc)) from None
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise ToolError("Order tracking is temporarily unavailable. Please try again.") from None

    @server.tool(
        name="cancel_order",
        description=(
            "Cancel an order belonging to the authenticated user. Cancellation is allowed "
            "only while its derived status is PLACED or ACCEPTED; otherwise track the order."
        ),
        structured_output=True,
    )
    async def cancel_order(
        order_id: Annotated[int, Field(gt=0, strict=True)],
        context: Context,
    ) -> CancelOrderOutput:
        """Cancel the authenticated user's order only if its current status allows it."""
        request_params = context.request_context.params or {}
        raw_arguments = request_params.get("arguments")
        if not isinstance(raw_arguments, Mapping) or set(raw_arguments) != {"order_id"}:
            raise ToolError("Only order_id is accepted. Send that field only.")

        access_token = get_access_token()
        if access_token is None or access_token.subject is None:
            raise ToolError("Authentication is required to cancel an order. Please retry with your bearer token.")
        try:
            user_id = int(access_token.subject)
            if user_id <= 0:
                raise ValueError
        except ValueError:
            raise ToolError("The authenticated user context is invalid. Please obtain a fresh bearer token.") from None

        try:
            order_input = CancelOrderInput(order_id=order_id)
        except ValidationError:
            raise ToolError("The order_id is invalid. Provide a positive order ID.") from None

        def cancel_in_worker() -> CancelOrderOutput:
            session_factory = session_factory_provider()
            if session_factory is None:
                raise RuntimeError("Database session factory is unavailable")
            with session_factory() as session:
                return run_cancel_order(
                    session, user_id=user_id, order_id=order_input.order_id
                )

        try:
            return await asyncio.to_thread(cancel_in_worker)
        except (OrderNotFoundError, OrderRejectedError) as exc:
            raise ToolError(str(exc)) from None
        except (SQLAlchemyError, RuntimeError, ValueError):
            raise ToolError("Order cancellation is temporarily unavailable. Please try again.") from None

    # Starlette builds middleware in reverse so requests run in this order:
    # AuthenticationMiddleware -> AuthContextMiddleware -> RequireAuthMiddleware -> MCP.
    authenticated_app = Starlette(
        routes=streamable_app.routes,
        middleware=[
            Middleware(
                AuthenticationMiddleware,
                backend=BearerAuthBackend(verifier),
            ),
            Middleware(AuthContextMiddleware),
            Middleware(RequireAuthMiddleware, required_scopes=[]),
        ],
        lifespan=streamable_app.router.lifespan_context,
    )
    return _MCPPathAuthRouter(authenticated_app, streamable_app)
