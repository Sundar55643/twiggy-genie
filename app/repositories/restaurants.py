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
