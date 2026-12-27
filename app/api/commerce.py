"""Authenticated REST adapters for existing commerce services."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import authenticated_user_id
from app.db import get_db_session
from app.schemas.orders import (
    CancelOrderInput,
    CancelOrderOutput,
    OrderPreview,
    PlaceOrderOutput,
    RestPlaceOrderInput,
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
from app.services.restaurant_search import search_restaurants as run_search_restaurants
from app.services.restaurant_search import view_cart as run_view_cart

router = APIRouter(prefix="/api", tags=["commerce"])


@router.get("/restaurants", response_model=SearchRestaurantsOutput)
def search_restaurants(
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
    dish_name: Annotated[str | None, Query(max_length=100)] = None,
) -> SearchRestaurantsOutput:
    search_input = SearchRestaurantsInput(dish_name=dish_name)
    try:
        return run_search_restaurants(
            session, user_id=user_id, dish_name=search_input.dish_name
        )
    except SearchProfileMissingError:
        raise HTTPException(status_code=404, detail="Your profile is unavailable.") from None
    except (SQLAlchemyError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="Restaurant search is temporarily unavailable. Please retry.",
        ) from None


@router.get("/restaurants/{restaurant_id}/menu", response_model=GetMenuOutput)
def get_menu(
    restaurant_id: Annotated[str, Path(min_length=1, max_length=100)],
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> GetMenuOutput:
    try:
        menu_input = GetMenuInput(restaurant_id=restaurant_id)
        return run_get_menu(
            session,
            user_id=user_id,
            restaurant_id=menu_input.restaurant_id,
        )
    except SearchProfileMissingError:
        raise HTTPException(status_code=404, detail="Your profile is unavailable.") from None
    except ValidationError:
        raise HTTPException(
            status_code=422, detail="restaurant_id must be a non-empty ID."
        ) from None
    except (SQLAlchemyError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="Menu lookup is temporarily unavailable. Please retry.",
        ) from None


@router.post("/cart/items", response_model=AddToCartOutput)
def add_cart_item(
    item: AddToCartInput,
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> AddToCartOutput:
    try:
        return run_add_to_cart(
            session,
            user_id=user_id,
            dish_id=item.dish_id,
            quantity=item.quantity,
        )
    except SearchProfileMissingError:
        raise HTTPException(status_code=404, detail="Your profile is unavailable.") from None
    except (SQLAlchemyError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="Cart update is temporarily unavailable. Please retry.",
        ) from None


@router.get("/cart", response_model=ViewCartOutput)
def get_cart(
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> ViewCartOutput:
    try:
        return run_view_cart(session, user_id=user_id)
    except (SQLAlchemyError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="Cart lookup is temporarily unavailable. Please retry.",
        ) from None


@router.post("/orders/preview", response_model=OrderPreview)
def preview_order(
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> OrderPreview:
    try:
        return run_preview_order(session, user_id=user_id)
    except OrderRejectedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except (SQLAlchemyError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="Order preview is temporarily unavailable. Please retry.",
        ) from None


@router.post("/orders", response_model=PlaceOrderOutput)
def create_order(
    order: RestPlaceOrderInput,
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> PlaceOrderOutput:
    if order.user_confirmed is not True:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit user confirmation is required to place this order.",
        )
    try:
        return run_place_order(
            session,
            user_id=user_id,
            confirmation_id=order.confirmation_id,
        )
    except OrderRejectedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except (SQLAlchemyError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="Order placement is temporarily unavailable. Please retry.",
        ) from None


@router.get("/orders/{order_id}", response_model=TrackOrderOutput)
def track_order(
    order_id: Annotated[int, Path(gt=0)],
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> TrackOrderOutput:
    try:
        order_input = TrackOrderInput(order_id=order_id)
        return run_track_order(
            session,
            user_id=user_id,
            order_id=order_input.order_id,
        )
    except OrderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except (SQLAlchemyError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="Order tracking is temporarily unavailable. Please retry.",
        ) from None


@router.post("/orders/{order_id}/cancel", response_model=CancelOrderOutput)
def cancel_order(
    order_id: Annotated[int, Path(gt=0)],
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> CancelOrderOutput:
    try:
        order_input = CancelOrderInput(order_id=order_id)
        return run_cancel_order(
            session,
            user_id=user_id,
            order_id=order_input.order_id,
        )
    except OrderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except OrderRejectedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except (SQLAlchemyError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="Order cancellation is temporarily unavailable. Please retry.",
        ) from None
