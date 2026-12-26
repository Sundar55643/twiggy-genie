"""Restaurant discovery and profile-based safety rules."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.domain.normalization import normalize_allergens, normalize_diet
from app.repositories import restaurants as restaurant_repository
from app.schemas.restaurant_search import (
    GetMenuOutput,
    GetMenuRestaurantSummary,
    SearchDishResult,
    SearchRestaurantResult,
    SearchRestaurantsOutput,
)

MAX_RESTAURANTS = 20
MAX_ALTERNATIVES = 3


class SearchProfileMissingError(LookupError):
    """The authenticated user no longer has a profile row."""


def dish_exclusions(
    diet: str,
    user_allergens: list[str],
    dish: Mapping[str, Any],
) -> tuple[bool, list[str]]:
    """Return whether a dish is safe for the profile and its exclusion reasons."""
    veg_type = dish["veg_type"]
    jain_friendly = bool(dish["jain_friendly"])
    if diet == "veg":
        diet_allowed = veg_type == "veg"
    elif diet == "jain":
        diet_allowed = jain_friendly
    elif diet == "eggetarian":
        diet_allowed = veg_type in {"veg", "egg"}
    else:
        diet_allowed = diet == "nonveg"
    dish_allergens = set(normalize_allergens(dish["allergens"]))
    intersecting_allergens = sorted(dish_allergens.intersection(user_allergens))
    reasons: list[str] = []
    if not diet_allowed:
        reasons.append(f"diet: {diet}")
    if intersecting_allergens:
        reasons.append(f"allergens: {', '.join(intersecting_allergens)}")
    return diet_allowed and not intersecting_allergens, reasons


def _as_float(value: object) -> float:
    return float(value) if isinstance(value, (int, float, Decimal)) else float(str(value))


def _dish_result(row: Mapping[str, Any]) -> SearchDishResult:
    return SearchDishResult(
        dish_id=str(row["dish_id"]),
        name=str(row["dish_name"]),
        base_name=str(row["base_name"]),
        veg_type=row["veg_type"],
        jain_friendly=bool(row["jain_friendly"]),
        allergens=normalize_allergens(row["allergens"]),
        price=int(row["price"]),
        rating=_as_float(row["dish_rating"]),
        spice_level=int(row["spice_level"]),
        prep_minutes=int(row["prep_minutes"]),
    )


def _restaurant_result(
    row: Mapping[str, Any], dishes: list[SearchDishResult] | None = None
) -> SearchRestaurantResult:
    return SearchRestaurantResult(
        restaurant_id=str(row["restaurant_id"]),
        name=str(row["name"]),
        city=str(row["city"]),
        cuisine=str(row["cuisine"]),
        rating=_as_float(row["restaurant_rating"]),
        price_band=int(row["price_band"]),
        is_open=bool(row["is_open"]),
        matching_dishes=dishes or [],
    )


def _safe_rows(
    rows: list[Mapping[str, Any]], diet: str, user_allergens: list[str]
) -> tuple[list[Mapping[str, Any]], list[str]]:
    safe: list[Mapping[str, Any]] = []
    exclusions: set[str] = set()
    for row in rows:
        allowed, reasons = dish_exclusions(diet, user_allergens, row)
        if allowed:
            safe.append(row)
        else:
            exclusions.update(reasons)
    return safe, sorted(exclusions)


def _group_matches(
    rows: list[Mapping[str, Any]],
) -> list[SearchRestaurantResult]:
    grouped: dict[str, tuple[Mapping[str, Any], list[SearchDishResult]]] = {}
    for row in rows:
        restaurant_id = str(row["restaurant_id"])
        if restaurant_id not in grouped:
            grouped[restaurant_id] = (row, [])
        grouped[restaurant_id][1].append(_dish_result(row))
    return [
        _restaurant_result(restaurant, dishes)
        for restaurant, dishes in list(grouped.values())[:MAX_RESTAURANTS]
    ]


def _alternatives(
    session: Session,
    *,
    diet: str,
    user_allergens: list[str],
    city: str,
) -> list[SearchRestaurantResult]:
    rows = restaurant_repository.list_dish_candidates(session, city=None)
    safe_rows, _ = _safe_rows(rows, diet, user_allergens)
    safe_rows.sort(
        key=lambda row: (
            not (bool(row["is_open"]) and str(row["city"]).casefold() == city.casefold())
            if city
            else not bool(row["is_open"]),
            not bool(row["is_open"]),
            str(row["name"]).casefold(),
            str(row["restaurant_id"]),
            str(row["dish_name"]).casefold(),
            str(row["dish_id"]),
        )
    )
    alternatives: list[SearchRestaurantResult] = []
    seen_dishes: set[str] = set()
    for row in safe_rows:
        dish_id = str(row["dish_id"])
        if dish_id in seen_dishes:
            continue
        seen_dishes.add(dish_id)
        alternatives.append(_restaurant_result(row, [_dish_result(row)]))
        if len(alternatives) >= MAX_ALTERNATIVES:
            break
    return alternatives


def search_restaurants(
    session: Session,
    *,
    user_id: int,
    dish_name: str | None,
) -> SearchRestaurantsOutput:
    """Search the user's city and apply diet/allergen filtering before returning."""
    profile = restaurant_repository.get_search_profile(session, user_id)
    if profile is None:
        raise SearchProfileMissingError

    diet = normalize_diet(profile["diet"])
    user_allergens = normalize_allergens(profile["allergens"])
    city = str(profile["city"] or "").strip()

    if dish_name is None:
        restaurant_rows = restaurant_repository.list_restaurants(
            session,
            city=city or None,
            result_limit=MAX_RESTAURANTS,
        )
        if restaurant_rows:
            return SearchRestaurantsOutput(
                reason="results_found",
                message=f"Found {len(restaurant_rows)} restaurants in {city}." if city else f"Found {len(restaurant_rows)} restaurants.",
                restaurants=[_restaurant_result(row) for row in restaurant_rows],
                alternatives=[],
                constraints=[],
            )
        return SearchRestaurantsOutput(
            reason="no_restaurants_in_city" if city else "no_restaurants",
            message=(
                f"No restaurants were found in {city}. Here are safe alternatives from other locations."
                if city
                else "No restaurants were found."
            ),
            restaurants=[],
            alternatives=_alternatives(
                session,
                diet=diet,
                user_allergens=user_allergens,
                city=city,
            ),
            constraints=[],
        )

    candidates = restaurant_repository.list_dish_candidates(
        session,
        city=city or None,
        dish_name=dish_name,
    )
    safe_rows, exclusion_reasons = _safe_rows(candidates, diet, user_allergens)
    if safe_rows:
        restaurants = _group_matches(safe_rows)
        return SearchRestaurantsOutput(
            reason="results_found",
            message=f"Found safe matches for {dish_name} in {city}." if city else f"Found safe matches for {dish_name}.",
            restaurants=restaurants,
            alternatives=[],
            constraints=[],
        )

    if not candidates:
        reason: Literal[
            "no_matching_dish",
            "excluded_by_diet",
            "excluded_by_allergens",
            "excluded_by_diet_and_allergens",
        ] = "no_matching_dish"
        message = (
            f"No dish matching {dish_name} was found in {city}."
            if city
            else f"No dish matching {dish_name} was found."
        )
    elif exclusion_reasons:
        diet_excluded = any(item.startswith("diet:") for item in exclusion_reasons)
        allergens_excluded = any(item.startswith("allergens:") for item in exclusion_reasons)
        reason = (
            "excluded_by_diet_and_allergens"
            if diet_excluded and allergens_excluded
            else "excluded_by_diet"
            if diet_excluded
            else "excluded_by_allergens"
        )
        message = (
            f"Matching dishes were excluded by your profile restrictions: {'; '.join(exclusion_reasons)}."
        )
    else:
        reason = "no_matching_dish"
        message = f"No safe dishes matching {dish_name} were found."

    return SearchRestaurantsOutput(
        reason=reason,
        message=f"{message} Safe alternatives are listed when available.",
        restaurants=[],
        alternatives=_alternatives(
            session,
            diet=diet,
            user_allergens=user_allergens,
            city=city,
        ),
        constraints=exclusion_reasons,
    )


def get_menu(
    session: Session,
    *,
    user_id: int,
    restaurant_id: str,
) -> GetMenuOutput:
    """Return one restaurant's menu filtered by the authenticated profile."""
    profile = restaurant_repository.get_search_profile(session, user_id)
    if profile is None:
        raise SearchProfileMissingError

    diet = normalize_diet(profile["diet"])
    user_allergens = normalize_allergens(profile["allergens"])
    rows = restaurant_repository.get_restaurant_menu(
        session,
        restaurant_id=restaurant_id,
    )
    if not rows:
        return GetMenuOutput(
            reason="restaurant_not_found",
            message="That restaurant could not be found. Check the restaurant ID and try again.",
            restaurant=None,
            dishes=[],
            constraints=[],
        )

    first_row = rows[0]
    restaurant = GetMenuRestaurantSummary(
        restaurant_id=str(first_row["restaurant_id"]),
        name=str(first_row["name"]),
        city=str(first_row["city"]),
        cuisine=str(first_row["cuisine"]),
        rating=_as_float(first_row["restaurant_rating"]),
        price_band=int(first_row["price_band"]),
        is_open=bool(first_row["is_open"]),
    )
    source_dishes = [row for row in rows if row["dish_id"] is not None]
    if not source_dishes:
        return GetMenuOutput(
            reason="menu_empty",
            message=(
                f"{restaurant.name} has no dishes listed."
                if restaurant.is_open
                else f"{restaurant.name} is closed and has no dishes listed."
            ),
            restaurant=restaurant,
            dishes=[],
            constraints=[],
        )

    eligible: list[SearchDishResult] = []
    exclusions: set[str] = set()
    for row in source_dishes:
        allowed, reasons = dish_exclusions(diet, user_allergens, row)
        if allowed:
            eligible.append(_dish_result(row))
        else:
            exclusions.update(reasons)

    if not eligible:
        return GetMenuOutput(
            reason="no_eligible_dishes",
            message=(
                f"No dishes at {restaurant.name} match your diet and allergen profile. "
                "You can choose another restaurant or update your profile."
            ),
            restaurant=restaurant,
            dishes=[],
            constraints=sorted(exclusions),
        )

    message = f"Found {len(eligible)} dishes at {restaurant.name} that match your profile."
    if not restaurant.is_open:
        message += " This restaurant is currently closed and is not orderable."
    elif exclusions:
        message += " Other dishes were omitted because they do not match your profile."
    return GetMenuOutput(
        reason="menu_found",
        message=message,
        restaurant=restaurant,
        dishes=eligible,
        constraints=sorted(exclusions),
    )
