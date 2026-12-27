"""Read-only repository queries for restaurant search."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

_GET_PROFILE = text(
    """
    SELECT id, diet, allergens, city
    FROM users
    WHERE id = :user_id
    """
)

_LIST_RESTAURANTS = text(
    """
    SELECT
        r.id AS restaurant_id,
        r.name,
        r.city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open
    FROM restaurants AS r
    WHERE LOWER(r.city) = LOWER(:city)
    ORDER BY r.rating DESC NULLS LAST, r.name ASC, r.id ASC
    LIMIT :result_limit
    """
)

_LIST_ALL_RESTAURANTS = text(
    """
    SELECT
        r.id AS restaurant_id,
        r.name,
        r.city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open
    FROM restaurants AS r
    ORDER BY r.rating DESC NULLS LAST, r.name ASC, r.id ASC
    LIMIT :result_limit
    """
)

_DISH_CANDIDATE_SELECT = """
    SELECT
        r.id AS restaurant_id,
        r.name,
        r.city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open,
        d.id AS dish_id,
        d.name AS dish_name,
        d.base_name,
        d.veg_type,
        d.jain_friendly,
        d.allergens,
        d.price,
        d.rating AS dish_rating,
        d.spice_level,
        d.prep_minutes
    FROM restaurants AS r
    JOIN dishes AS d ON d.restaurant_id = r.id
"""

_DISH_MATCH_ORDER = """
    ORDER BY r.rating DESC NULLS LAST, r.name ASC, r.id ASC, d.name ASC, d.id ASC
"""

_ALL_DISH_CANDIDATES = text(_DISH_CANDIDATE_SELECT + _DISH_MATCH_ORDER)

_GET_RESTAURANT_MENU = text(
    """
    SELECT
        r.id AS restaurant_id,
        r.name,
        r.city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open,
        d.id AS dish_id,
        d.name AS dish_name,
        d.base_name,
        d.veg_type,
        d.jain_friendly,
        d.allergens,
        d.price,
        d.rating AS dish_rating,
        d.spice_level,
        d.prep_minutes
    FROM restaurants AS r
    LEFT JOIN dishes AS d ON d.restaurant_id = r.id
    WHERE r.id = :restaurant_id
    ORDER BY d.name ASC NULLS LAST, d.id ASC NULLS LAST
    """
)

_GET_CART_PROFILE_FOR_UPDATE = text(
    """
    SELECT id, diet, allergens, city
    FROM users
    WHERE id = :user_id
    FOR SHARE
    """
)

_CREATE_CART = text(
    """
    INSERT INTO carts (user_id)
    VALUES (:user_id)
    ON CONFLICT (user_id) DO NOTHING
    """
)

_LOCK_CART = text(
    """
    SELECT user_id, restaurant_id, version
    FROM carts
    WHERE user_id = :user_id
    FOR UPDATE
    """
)

_CURRENT_CART_ITEMS = text(
    """
    SELECT
        ci.dish_id,
        ci.restaurant_id,
        ci.quantity,
        ci.unit_price,
        d.name AS dish_name,
        d.base_name,
        d.veg_type,
        d.jain_friendly,
        d.allergens,
        d.price AS current_price,
        d.rating AS dish_rating,
        d.spice_level,
        d.prep_minutes,
        r.id AS current_restaurant_id,
        r.name AS restaurant_name,
        r.city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open
    FROM cart_items AS ci
    JOIN dishes AS d ON d.id = ci.dish_id AND d.restaurant_id = ci.restaurant_id
    JOIN restaurants AS r ON r.id = ci.restaurant_id
    WHERE ci.user_id = :user_id
    ORDER BY ci.dish_id
    FOR UPDATE OF ci, d, r
    """
)

_GET_CART_VIEW = text(
    """
    SELECT
        c.restaurant_id AS cart_restaurant_id,
        r.id AS restaurant_id,
        r.name AS restaurant_name,
        r.city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open,
        ci.dish_id,
        ci.quantity,
        ci.unit_price,
        d.name AS dish_name,
        d.base_name,
        d.veg_type,
        d.jain_friendly,
        d.allergens,
        d.price AS current_price
    FROM carts AS c
    LEFT JOIN restaurants AS r ON r.id = c.restaurant_id
    LEFT JOIN cart_items AS ci ON ci.user_id = c.user_id
    LEFT JOIN dishes AS d
        ON d.id = ci.dish_id AND d.restaurant_id = ci.restaurant_id
    WHERE c.user_id = :user_id
    ORDER BY ci.dish_id NULLS FIRST
    """
)

_GET_CURRENT_DISH = text(
    """
    SELECT
        d.id AS dish_id,
        d.restaurant_id,
        d.name AS dish_name,
        d.base_name,
        d.veg_type,
        d.jain_friendly,
        d.allergens,
        d.price AS current_price,
        d.rating AS dish_rating,
        d.spice_level,
        d.prep_minutes,
        r.name AS restaurant_name,
        r.city,
        r.cuisine,
        r.rating AS restaurant_rating,
        r.price_band,
        r.is_open
    FROM dishes AS d
    JOIN restaurants AS r ON r.id = d.restaurant_id
    WHERE d.id = :dish_id
    FOR SHARE OF d, r
    """
)

_SET_CART_RESTAURANT_AND_BUMP_VERSION = text(
    """
    UPDATE carts
    SET restaurant_id = :restaurant_id,
        version = version + 1
    WHERE user_id = :user_id
    """
)

_SET_CART_ITEM_QUANTITY = text(
    """
    INSERT INTO cart_items (user_id, restaurant_id, dish_id, quantity, unit_price)
    VALUES (:user_id, :restaurant_id, :dish_id, :quantity, :unit_price)
    ON CONFLICT (user_id, dish_id)
    DO UPDATE SET quantity = EXCLUDED.quantity
    """
)

_REMOVE_CART_ITEM = text(
    """
    DELETE FROM cart_items
    WHERE user_id = :user_id AND dish_id = :dish_id
    """
)


def get_search_profile(session: Session, user_id: int) -> Mapping[str, Any] | None:
    """Fetch only the authenticated user's search preferences."""
    row = session.execute(_GET_PROFILE, {"user_id": user_id}).mappings().one_or_none()
    return row


def list_restaurants(
    session: Session,
    *,
    city: str | None,
    result_limit: int = 20,
) -> list[Mapping[str, Any]]:
    """Return safe restaurant columns in deterministic rating/name/ID order."""
    if city:
        statement = _LIST_RESTAURANTS
        parameters: dict[str, object] = {"city": city, "result_limit": result_limit}
    else:
        statement = _LIST_ALL_RESTAURANTS
        parameters = {"result_limit": result_limit}
    return list(session.execute(statement, parameters).mappings().all())


def _literal_contains_pattern(value: str) -> str:
    """Build an ILIKE contains pattern where input `%`, `_`, and `!` are literal."""
    escaped = value.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def list_dish_candidates(
    session: Session,
    *,
    city: str | None,
    dish_name: str | None = None,
) -> list[Mapping[str, Any]]:
    """Return dish and safe restaurant fields for service-layer eligibility checks."""
    clauses: list[str] = []
    parameters: dict[str, object] = {}
    if city:
        clauses.append("LOWER(r.city) = LOWER(:city)")
        parameters["city"] = city
    if dish_name:
        clauses.append("d.base_name ILIKE :dish_pattern ESCAPE '!'")
        parameters["dish_pattern"] = _literal_contains_pattern(dish_name)

    statement = _ALL_DISH_CANDIDATES
    if clauses:
        statement = text(
            _DISH_CANDIDATE_SELECT
            + "    WHERE "
            + " AND ".join(clauses)
            + _DISH_MATCH_ORDER
        )
    return list(session.execute(statement, parameters).mappings().all())


def get_restaurant_menu(
    session: Session, *, restaurant_id: str
) -> list[Mapping[str, Any]]:
    """Return one restaurant and its dishes without untrusted text fields."""
    return list(
        session.execute(
            _GET_RESTAURANT_MENU,
            {"restaurant_id": restaurant_id},
        )
        .mappings()
        .all()
    )


def get_cart_profile_for_update(session: Session, user_id: int) -> Mapping[str, Any] | None:
    """Read and hold the user's current safety profile through the transaction."""
    return (
        session.execute(_GET_CART_PROFILE_FOR_UPDATE, {"user_id": user_id})
        .mappings()
        .one_or_none()
    )


def lock_cart(session: Session, user_id: int, *, create: bool) -> Mapping[str, Any] | None:
    """Optionally create, then lock the caller's singleton cart row."""
    if create:
        session.execute(_CREATE_CART, {"user_id": user_id})
    return session.execute(_LOCK_CART, {"user_id": user_id}).mappings().one_or_none()


def get_current_cart_items(session: Session, user_id: int) -> list[Mapping[str, Any]]:
    """Read current cart lines and current dish/restaurant facts under row locks."""
    return list(
        session.execute(_CURRENT_CART_ITEMS, {"user_id": user_id})
        .mappings()
        .all()
    )


def get_cart_view(session: Session, user_id: int) -> list[Mapping[str, Any]]:
    """Read the caller's cart, restaurant, and current dish facts without locks."""
    return list(session.execute(_GET_CART_VIEW, {"user_id": user_id}).mappings().all())


def get_current_dish(session: Session, dish_id: str) -> Mapping[str, Any] | None:
    """Read current dish and restaurant facts without untrusted description fields."""
    return (
        session.execute(_GET_CURRENT_DISH, {"dish_id": dish_id})
        .mappings()
        .one_or_none()
    )


def set_cart_restaurant_and_bump_version(
    session: Session, *, user_id: int, restaurant_id: str | None
) -> None:
    session.execute(
        _SET_CART_RESTAURANT_AND_BUMP_VERSION,
        {"user_id": user_id, "restaurant_id": restaurant_id},
    )


def set_cart_item_quantity(
    session: Session,
    *,
    user_id: int,
    restaurant_id: str,
    dish_id: str,
    quantity: int,
    unit_price: int,
) -> None:
    session.execute(
        _SET_CART_ITEM_QUANTITY,
        {
            "user_id": user_id,
            "restaurant_id": restaurant_id,
            "dish_id": dish_id,
            "quantity": quantity,
            "unit_price": unit_price,
        },
    )


def remove_cart_item(session: Session, *, user_id: int, dish_id: str) -> bool:
    result = session.execute(_REMOVE_CART_ITEM, {"user_id": user_id, "dish_id": dish_id})
    return result.rowcount > 0
