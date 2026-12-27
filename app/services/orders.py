"""Shared order preview, validation, confirmation, and placement rules."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import datetime
from math import asin, cos, radians, sin, sqrt
from typing import Any

from sqlalchemy.orm import Session

from app.domain.normalization import normalize_allergens, normalize_diet
from app.repositories import orders as order_repository
from app.schemas.orders import (
    AllergenSafetyCheck,
    BudgetSafetyCheck,
    CancelOrderOutput,
    DietSafetyCheck,
    OrderPreview,
    PlacedOrderResult,
    PlaceOrderOutput,
    PreviewItem,
    RestaurantOpenSafetyCheck,
    SafetyReceipt,
    SecondConfirmationRequiredResult,
    TrackOrderOutput,
)
from app.services.restaurant_search import dish_exclusions

SECOND_CONFIRMATION_THRESHOLD = 2000


class OrderRejectedError(LookupError):
    """A safe, user-facing rejection with no database implementation details."""


class OrderNotFoundError(LookupError):
    """The authenticated user cannot access an order with the requested ID."""


def _reject(message: str) -> None:
    raise OrderRejectedError(message)


def _cart_hash(restaurant_id: str, rows: list[Mapping[str, Any]]) -> str:
    canonical = {
        "restaurant_id": restaurant_id,
        "items": [
            {
                "dish_id": str(row["dish_id"]),
                "quantity": int(row["quantity"]),
                "unit_price": int(row["unit_price"]),
            }
            for row in sorted(rows, key=lambda item: str(item["dish_id"]))
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _distance_km(
    origin_lat: float, origin_lng: float, destination_lat: float, destination_lng: float
) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (origin_lat, origin_lng, destination_lat, destination_lng))
    delta_lat = lat2 - lat1
    delta_lng = lon2 - lon1
    value = sin(delta_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(delta_lng / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(min(1.0, value)))


def _eta_minutes(
    session: Session,
    *,
    profile: Mapping[str, Any],
    restaurant: Mapping[str, Any],
    rows: list[Mapping[str, Any]],
) -> int:
    origin_lat, origin_lng = profile["lat"], profile["lng"]
    if origin_lat is None or origin_lng is None:
        city = str(profile["city"] or restaurant["restaurant_city"] or "").strip()
        centre = order_repository.get_city_centre(session, city) if city else None
        if centre is None or centre["lat"] is None or centre["lng"] is None:
            raise RuntimeError("City centre coordinates are unavailable")
        origin_lat, origin_lng = centre["lat"], centre["lng"]
    distance = _distance_km(
        float(origin_lat),
        float(origin_lng),
        float(restaurant["restaurant_lat"]),
        float(restaurant["restaurant_lng"]),
    )
    travel_minutes = math.ceil(distance / 25 * 60)
    return max(int(row["prep_minutes"]) for row in rows) + travel_minutes


def _validate_cart(
    session: Session,
    *,
    profile: Mapping[str, Any] | None,
    rows: list[Mapping[str, Any]],
) -> tuple[Mapping[str, Any], list[Mapping[str, Any]], str, int, int, SafetyReceipt]:
    if profile is None:
        _reject("Your profile is unavailable, so the cart cannot be validated. Please retry later.")
    if not rows or rows[0]["cart_user_id"] is None:
        _reject("Your cart is empty. Add an item before requesting an order preview.")
    line_rows = [row for row in rows if row["dish_id"] is not None]
    if not line_rows:
        _reject("Your cart is empty. Add an item before requesting an order preview.")

    cart_restaurant_id = rows[0]["cart_restaurant_id"]
    if cart_restaurant_id is None:
        _reject("Your cart needs review before ordering. Please update the cart and try again.")
    restaurant_id = str(cart_restaurant_id)
    diet = normalize_diet(profile["diet"])
    user_allergens = normalize_allergens(profile["allergens"])
    if any(
        row["current_dish_id"] is None
        or row["current_restaurant_id"] is None
        or str(row["line_restaurant_id"]) != restaurant_id
        or str(row["current_restaurant_id"]) != restaurant_id
        for row in line_rows
    ):
        _reject("A cart item is no longer available. Remove unavailable items and review your cart.")

    restaurant = line_rows[0]
    if any(str(row["current_restaurant_id"]) != str(restaurant["current_restaurant_id"]) for row in line_rows):
        _reject("Your cart contains items from more than one restaurant. Remove items and try again.")
    if not bool(restaurant["is_open"]):
        _reject("This restaurant is closed, so the cart cannot be ordered now. Choose an open restaurant.")

    total = 0
    allergen_names: set[str] = set()
    for row in line_rows:
        allowed, _reasons = dish_exclusions(diet, user_allergens, row)
        if not allowed:
            labels = "diet or allergen restrictions"
            _reject(f"Your cart contains an item that no longer matches your {labels}. Remove it and review the cart.")
        current_price = int(row["current_price"])
        snapshot_price = int(row["unit_price"])
        if current_price != snapshot_price:
            _reject("A cart item's price has changed. Remove it and add it again to accept the current price.")
        quantity = int(row["quantity"])
        if quantity < 1 or quantity > 50:
            _reject("A cart quantity is invalid. Update the quantity and try again.")
        total += current_price * quantity
        allergen_names.update(set(normalize_allergens(row["allergens"])).intersection(user_allergens))

    if total <= 0:
        _reject("Your cart total is invalid. Review the cart and try again.")

    cart_hash = _cart_hash(restaurant_id, line_rows)
    eta_minutes = _eta_minutes(
        session,
        profile=profile,
        restaurant=restaurant,
        rows=line_rows,
    )
    receipt = SafetyReceipt(
        allergens=AllergenSafetyCheck(passed=True, names=sorted(allergen_names)),
        diet=DietSafetyCheck(passed=True, profile=diet),
        budget=BudgetSafetyCheck(within=total <= int(profile["budget"]), budget=int(profile["budget"])),
        restaurant_open=RestaurantOpenSafetyCheck(passed=True),
    )
    return restaurant, line_rows, cart_hash, total, eta_minutes, receipt


def _preview(
    *,
    confirmation: Mapping[str, Any],
    rows: list[Mapping[str, Any]],
    total: int,
    eta_minutes: int,
    receipt: SafetyReceipt,
) -> OrderPreview:
    expires_at = confirmation["expires_at"]
    if not isinstance(expires_at, datetime):
        raise TypeError("Database returned an invalid confirmation expiry")
    return OrderPreview(
        confirmation_id=str(confirmation["id"]),
        step=int(confirmation["step"]),
        items=[
            PreviewItem(
                dish_id=str(row["dish_id"]),
                name=str(row["dish_name"]),
                quantity=int(row["quantity"]),
                unit_price=int(row["current_price"]),
            )
            for row in rows
        ],
        total=total,
        eta_minutes=eta_minutes,
        expires_at=expires_at,
        safety_receipt=receipt,
    )


def preview_order(session: Session, *, user_id: int) -> OrderPreview:
    """Validate and snapshot the caller's current cart without locking or mutating it."""
    with session.begin():
        profile = order_repository.get_order_profile(session, user_id)
        rows = order_repository.get_order_cart_rows(session, user_id)
        restaurant, line_rows, cart_hash, total, eta, receipt = _validate_cart(
            session, profile=profile, rows=rows
        )
        del restaurant
        confirmation = order_repository.insert_confirmation(
            session,
            user_id=user_id,
            cart_hash=cart_hash,
            total=total,
            step=1,
        )
        return _preview(
            confirmation=confirmation,
            rows=line_rows,
            total=total,
            eta_minutes=eta,
            receipt=receipt,
        )


def place_order(
    session: Session, *, user_id: int, confirmation_id: str
) -> PlaceOrderOutput:
    """Revalidate and atomically consume an approved confirmation and place an order."""
    with session.begin():
        cart = order_repository.lock_order_cart(session, user_id)
        if cart is None:
            _reject("This confirmation is no longer valid. Request a fresh order preview.")
        profile = order_repository.get_order_profile_for_update(session, user_id)
        rows = order_repository.get_order_cart_rows(session, user_id)
        locked_rows = order_repository.lock_order_cart_rows(session, user_id)
        if len([row for row in rows if row["dish_id"] is not None]) != len(locked_rows):
            _reject("A cart item is no longer available. Remove unavailable items and review your cart.")
        if locked_rows:
            locked_cart_restaurant = rows[0]["cart_restaurant_id"]
            rows = [dict(row, cart_restaurant_id=locked_cart_restaurant) for row in locked_rows]
        restaurant, line_rows, current_hash, total, eta, receipt = _validate_cart(
            session, profile=profile, rows=rows
        )
        confirmation = order_repository.get_confirmation(
            session, confirmation_id=confirmation_id, user_id=user_id
        )
        if confirmation is None:
            _reject("This confirmation is not valid for your account. Request a fresh order preview.")
        step = int(confirmation["step"])
        if str(confirmation["cart_hash"]) != current_hash or int(confirmation["total"]) != total:
            _reject("Your cart changed after this preview. Request a fresh order preview.")
        if step == 1 and total > SECOND_CONFIRMATION_THRESHOLD:
            consumed = order_repository.consume_confirmation(
                session,
                confirmation_id=confirmation_id,
                user_id=user_id,
                cart_hash=current_hash,
                total=total,
                step=1,
            )
            if not consumed:
                _reject("This confirmation is expired or has already been used. Request a fresh preview.")
            second = order_repository.insert_confirmation(
                session,
                user_id=user_id,
                cart_hash=current_hash,
                total=total,
                step=2,
                parent_confirmation_id=confirmation_id,
                parent_step=1,
            )
            return SecondConfirmationRequiredResult(
                status="second_confirmation_required",
                preview=_preview(
                    confirmation=second,
                    rows=line_rows,
                    total=total,
                    eta_minutes=eta,
                    receipt=receipt,
                ),
            )
        if step not in (1, 2) or (step == 2 and total <= SECOND_CONFIRMATION_THRESHOLD):
            _reject("This confirmation is not valid for the current order. Request a fresh preview.")

        consumed = order_repository.consume_confirmation(
            session,
            confirmation_id=confirmation_id,
            user_id=user_id,
            cart_hash=current_hash,
            total=total,
            step=step,
        )
        if not consumed:
            _reject("This confirmation is expired or has already been used. Request a fresh preview.")

        prep_minutes = max(int(row["prep_minutes"]) for row in line_rows)
        order_id = order_repository.create_order(
            session,
            confirmation_id=confirmation_id,
            confirmation_step=step,
            cart_hash=current_hash,
            user_id=user_id,
            restaurant_id=str(restaurant["current_restaurant_id"]),
            total=total,
            prep_minutes=prep_minutes,
            eta_minutes=eta,
            delivery_address=profile["address"],
            delivery_lat=float(profile["lat"]) if profile["lat"] is not None else None,
            delivery_lng=float(profile["lng"]) if profile["lng"] is not None else None,
        )
        order_repository.create_order_items(
            session,
            order_id=order_id,
            restaurant_id=str(restaurant["current_restaurant_id"]),
            items=line_rows,
        )
        order_repository.clear_cart(session, user_id)
        return PlacedOrderResult(status="placed", order_id=order_id, eta_minutes=eta)


def track_order(
    session: Session, *, user_id: int, order_id: int
) -> TrackOrderOutput:
    """Return one order's derived lifecycle status for its authenticated owner."""
    order = order_repository.get_order_status(
        session, order_id=order_id, user_id=user_id
    )
    if order is None:
        raise OrderNotFoundError("Order not found.")
    return TrackOrderOutput(
        order_id=int(order["order_id"]),
        status=order["status"],
        total=int(order["total"]),
        eta_minutes=int(order["eta_minutes"]),
        placed_at=order["placed_at"],
    )


def cancel_order(
    session: Session, *, user_id: int, order_id: int
) -> CancelOrderOutput:
    """Cancel the caller's order only while its derived status permits cancellation."""
    with session.begin():
        order = order_repository.get_order_status(
            session, order_id=order_id, user_id=user_id
        )
        if order is None:
            raise OrderNotFoundError("Order not found.")
        status = str(order["status"])
        if status not in {"PLACED", "ACCEPTED"}:
            _reject(
                f"Order cannot be cancelled while its status is {status}. "
                "Cancellation is available only while PLACED or ACCEPTED."
            )
        if not order_repository.cancel_order_if_allowed(
            session, order_id=order_id, user_id=user_id
        ):
            _reject(
                "Order status changed before cancellation could complete. "
                "Track the order and try again if it is still PLACED or ACCEPTED."
            )
        return CancelOrderOutput(order_id=order_id, status="CANCELLED")
