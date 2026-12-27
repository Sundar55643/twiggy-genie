"""Parameterized persistence operations for previews and order placement."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

_ORDER_PROFILE = text(
    """
    SELECT id, diet, allergens, city, budget, address, lat, lng
    FROM users
    WHERE id = :user_id
    """
)

_LOCK_ORDER_PROFILE = text(
    """
    SELECT id, diet, allergens, city, budget, address, lat, lng
    FROM users
    WHERE id = :user_id
    FOR SHARE
    """
)

_LOCK_ORDER_CART = text(
    """
    SELECT user_id, restaurant_id, version
    FROM carts
    WHERE user_id = :user_id
    FOR UPDATE
    """
)

_ORDER_CART_ROWS = text(
    """
    SELECT
        c.user_id AS cart_user_id,
        c.restaurant_id AS cart_restaurant_id,
        ci.dish_id,
        ci.restaurant_id AS line_restaurant_id,
        ci.quantity,
        ci.unit_price,
        d.id AS current_dish_id,
        d.name AS dish_name,
        d.base_name,
        d.veg_type,
        d.jain_friendly,
        d.allergens,
        d.price AS current_price,
        d.prep_minutes,
        r.id AS current_restaurant_id,
        r.name AS restaurant_name,
        r.city AS restaurant_city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open,
        r.lat AS restaurant_lat,
        r.lng AS restaurant_lng
    FROM carts AS c
    LEFT JOIN cart_items AS ci ON ci.user_id = c.user_id
    LEFT JOIN dishes AS d
        ON d.id = ci.dish_id AND d.restaurant_id = ci.restaurant_id
    LEFT JOIN restaurants AS r ON r.id = ci.restaurant_id
    WHERE c.user_id = :user_id
    ORDER BY ci.dish_id NULLS FIRST
    """
)

_LOCK_ORDER_CART_ROWS = text(
    """
    SELECT
        c.user_id AS cart_user_id,
        c.restaurant_id AS cart_restaurant_id,
        ci.dish_id,
        ci.restaurant_id AS line_restaurant_id,
        ci.quantity,
        ci.unit_price,
        d.id AS current_dish_id,
        d.name AS dish_name,
        d.base_name,
        d.veg_type,
        d.jain_friendly,
        d.allergens,
        d.price AS current_price,
        d.prep_minutes,
        r.id AS current_restaurant_id,
        r.name AS restaurant_name,
        r.city AS restaurant_city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open,
        r.lat AS restaurant_lat,
        r.lng AS restaurant_lng
    FROM carts AS c
    JOIN cart_items AS ci ON ci.user_id = c.user_id
    JOIN dishes AS d ON d.id = ci.dish_id AND d.restaurant_id = ci.restaurant_id
    JOIN restaurants AS r ON r.id = ci.restaurant_id
    WHERE c.user_id = :user_id
    ORDER BY ci.dish_id
    FOR SHARE OF ci, d, r
    """
)

_CITY_CENTRE = text(
    """
    SELECT AVG(lat) AS lat, AVG(lng) AS lng
    FROM restaurants
    WHERE LOWER(city) = LOWER(:city)
    """
)

_GET_CONFIRMATION = text(
    """
    SELECT id::text AS id, user_id, cart_hash, total, step,
           parent_confirmation_id::text AS parent_confirmation_id,
           used_at, expires_at
    FROM confirmations
    WHERE id = :confirmation_id AND user_id = :user_id
    """
)

_INSERT_CONFIRMATION = text(
    """
    INSERT INTO confirmations (
        user_id, cart_hash, total, step,
        parent_confirmation_id, parent_step, expires_at
    )
    VALUES (
        :user_id, :cart_hash, :total, :step,
        :parent_confirmation_id, :parent_step,
        NOW() + INTERVAL '5 minutes'
    )
    RETURNING id::text AS id, step, expires_at
    """
)

_CONSUME_CONFIRMATION = text(
    """
    UPDATE confirmations
    SET used_at = NOW()
    WHERE id = :confirmation_id
      AND user_id = :user_id
      AND cart_hash = :cart_hash
      AND total = :total
      AND step = :step
      AND used_at IS NULL
      AND expires_at > NOW()
    RETURNING id::text AS id
    """
)

_INSERT_ORDER = text(
    """
    INSERT INTO orders (
        confirmation_id, confirmation_step, cart_hash, user_id,
        restaurant_id, total, prep_minutes, eta_minutes,
        delivery_address, delivery_lat, delivery_lng
    )
    VALUES (
        :confirmation_id, :confirmation_step, :cart_hash, :user_id,
        :restaurant_id, :total, :prep_minutes, :eta_minutes,
        :delivery_address, :delivery_lat, :delivery_lng
    )
    RETURNING id
    """
)

_INSERT_ORDER_ITEM = text(
    """
    INSERT INTO order_items (order_id, restaurant_id, dish_id, quantity, price)
    VALUES (:order_id, :restaurant_id, :dish_id, :quantity, :price)
    """
)

_CLEAR_CART = text(
    """
    DELETE FROM cart_items
    WHERE user_id = :user_id
    """
)

_RESET_CART = text(
    """
    UPDATE carts
    SET restaurant_id = NULL, version = version + 1
    WHERE user_id = :user_id
    """
)

_GET_ORDER_STATUS = text(
    """
    SELECT
        id AS order_id,
        CASE
            WHEN cancelled_at IS NOT NULL THEN 'CANCELLED'
            WHEN NOW() < placed_at + INTERVAL '1 minute' THEN 'PLACED'
            WHEN NOW() < placed_at + INTERVAL '2 minutes' THEN 'ACCEPTED'
            WHEN NOW() < placed_at + GREATEST(prep_minutes, 3) * INTERVAL '1 minute'
                THEN 'PREPARING'
            WHEN NOW() < placed_at
                + GREATEST(eta_minutes, GREATEST(prep_minutes, 3) + 1) * INTERVAL '1 minute'
                THEN 'OUT_FOR_DELIVERY'
            ELSE 'DELIVERED'
        END AS status,
        total,
        eta_minutes,
        placed_at
    FROM orders
    WHERE id = :order_id AND user_id = :user_id
    """
)

_CANCEL_ORDER = text(
    """
    UPDATE orders
    SET cancelled_at = NOW()
    WHERE id = :order_id
      AND user_id = :user_id
      AND cancelled_at IS NULL
      AND NOW() < placed_at + INTERVAL '2 minutes'
    RETURNING id AS order_id
    """
)


def get_order_profile(session: Session, user_id: int) -> Mapping[str, Any] | None:
    return session.execute(_ORDER_PROFILE, {"user_id": user_id}).mappings().one_or_none()


def get_order_profile_for_update(session: Session, user_id: int) -> Mapping[str, Any] | None:
    return (
        session.execute(_LOCK_ORDER_PROFILE, {"user_id": user_id})
        .mappings()
        .one_or_none()
    )


def lock_order_cart(session: Session, user_id: int) -> Mapping[str, Any] | None:
    return session.execute(_LOCK_ORDER_CART, {"user_id": user_id}).mappings().one_or_none()


def get_order_cart_rows(session: Session, user_id: int) -> list[Mapping[str, Any]]:
    return list(session.execute(_ORDER_CART_ROWS, {"user_id": user_id}).mappings().all())


def lock_order_cart_rows(session: Session, user_id: int) -> list[Mapping[str, Any]]:
    return list(
        session.execute(_LOCK_ORDER_CART_ROWS, {"user_id": user_id}).mappings().all()
    )


def get_city_centre(session: Session, city: str) -> Mapping[str, Any] | None:
    return session.execute(_CITY_CENTRE, {"city": city}).mappings().one_or_none()


def get_confirmation(
    session: Session, *, confirmation_id: str, user_id: int
) -> Mapping[str, Any] | None:
    return session.execute(
        _GET_CONFIRMATION,
        {"confirmation_id": confirmation_id, "user_id": user_id},
    ).mappings().one_or_none()


def insert_confirmation(
    session: Session,
    *,
    user_id: int,
    cart_hash: str,
    total: int,
    step: int,
    parent_confirmation_id: str | None = None,
    parent_step: int | None = None,
) -> Mapping[str, Any]:
    row = session.execute(
        _INSERT_CONFIRMATION,
        {
            "user_id": user_id,
            "cart_hash": cart_hash,
            "total": total,
            "step": step,
            "parent_confirmation_id": parent_confirmation_id,
            "parent_step": parent_step,
        },
    ).mappings().one_or_none()
    if row is None:
        raise RuntimeError("Confirmation insert returned no row")
    return row


def consume_confirmation(
    session: Session,
    *,
    confirmation_id: str,
    user_id: int,
    cart_hash: str,
    total: int,
    step: int,
) -> bool:
    row = session.execute(
        _CONSUME_CONFIRMATION,
        {
            "confirmation_id": confirmation_id,
            "user_id": user_id,
            "cart_hash": cart_hash,
            "total": total,
            "step": step,
        },
    ).mappings().one_or_none()
    return row is not None


def create_order(
    session: Session,
    *,
    confirmation_id: str,
    confirmation_step: int,
    cart_hash: str,
    user_id: int,
    restaurant_id: str,
    total: int,
    prep_minutes: int,
    eta_minutes: int,
    delivery_address: str | None,
    delivery_lat: float | None,
    delivery_lng: float | None,
) -> int:
    row = session.execute(
        _INSERT_ORDER,
        {
            "confirmation_id": confirmation_id,
            "confirmation_step": confirmation_step,
            "cart_hash": cart_hash,
            "user_id": user_id,
            "restaurant_id": restaurant_id,
            "total": total,
            "prep_minutes": prep_minutes,
            "eta_minutes": eta_minutes,
            "delivery_address": delivery_address,
            "delivery_lat": delivery_lat,
            "delivery_lng": delivery_lng,
        },
    ).scalar_one()
    return int(row)


def create_order_items(
    session: Session,
    *,
    order_id: int,
    restaurant_id: str,
    items: Sequence[Mapping[str, Any]],
) -> None:
    for item in items:
        session.execute(
            _INSERT_ORDER_ITEM,
            {
                "order_id": order_id,
                "restaurant_id": restaurant_id,
                "dish_id": str(item["dish_id"]),
                "quantity": int(item["quantity"]),
                "price": int(item["current_price"]),
            },
        )


def clear_cart(session: Session, user_id: int) -> None:
    session.execute(_CLEAR_CART, {"user_id": user_id})
    session.execute(_RESET_CART, {"user_id": user_id})


def get_order_status(
    session: Session, *, order_id: int, user_id: int
) -> Mapping[str, Any] | None:
    return session.execute(
        _GET_ORDER_STATUS, {"order_id": order_id, "user_id": user_id}
    ).mappings().one_or_none()


def cancel_order_if_allowed(
    session: Session, *, order_id: int, user_id: int
) -> bool:
    row = session.execute(
        _CANCEL_ORDER, {"order_id": order_id, "user_id": user_id}
    ).mappings().one_or_none()
    return row is not None
