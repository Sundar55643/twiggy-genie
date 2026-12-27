"""Restaurant discovery and profile-based safety rules."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.domain.normalization import normalize_allergens, normalize_diet
from app.repositories import restaurants as restaurant_repository
from app.schemas.restaurant_search import (
    AddToCartOutput,
    CartLineResult,
    CartSummary,
    GetMenuOutput,
    GetMenuRestaurantSummary,
    SearchDishResult,
    SearchRestaurantResult,
    SearchRestaurantsOutput,
    ViewCartLineResult,
    ViewCartOutput,
    ViewCartSummary,
)

MAX_RESTAURANTS = 20
MAX_ALTERNATIVES = 3


class SearchProfileMissingError(LookupError):
    """The authenticated user no longer has a profile row."""


class _CartRejected(Exception):
    """Internal signal used to roll back cart creation before a rejection."""

    def __init__(self, output: AddToCartOutput) -> None:
        self.output = output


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


def _safe_cart_lines(
    rows: list[Mapping[str, Any]], diet: str, user_allergens: list[str]
) -> tuple[list[Mapping[str, Any]], list[str]]:
    safe: list[Mapping[str, Any]] = []
    constraints: set[str] = set()
    for row in rows:
        allowed, reasons = dish_exclusions(diet, user_allergens, row)
        if not bool(row["is_open"]):
            constraints.add("restaurant_closed")
            allowed = False
        if int(row["unit_price"]) != int(row["current_price"]):
            constraints.add("price_changed")
            allowed = False
        if allowed:
            safe.append(row)
        else:
            constraints.update(reasons)
    return safe, sorted(constraints)


def _cart_summary(
    rows: list[Mapping[str, Any]],
    *,
    constraints: list[str] | None = None,
    empty_cart: bool = False,
) -> CartSummary | None:
    if not rows and not empty_cart:
        return None
    lines = [
        CartLineResult(
            dish_id=str(row["dish_id"]),
            name=str(row["dish_name"]),
            base_name=str(row["base_name"]),
            quantity=int(row["quantity"]),
            unit_price=int(row["unit_price"]),
            current_price=int(row["current_price"]),
            veg_type=row["veg_type"],
            jain_friendly=bool(row["jain_friendly"]),
            allergens=normalize_allergens(row["allergens"]),
        )
        for row in rows
    ]
    total = (
        sum(int(row["current_price"]) * int(row["quantity"]) for row in rows)
        if not constraints
        else None
    )
    return CartSummary(
        restaurant_id=str(rows[0]["restaurant_id"]) if rows else None,
        items=lines,
        total=0 if empty_cart and not rows else total,
    )


def view_cart(session: Session, *, user_id: int) -> ViewCartOutput:
    """Return a read-only, current validation view of the authenticated user's cart."""
    with session.begin():
        rows = restaurant_repository.get_cart_view(session, user_id)
        line_rows = [row for row in rows if row["dish_id"] is not None]
        if not line_rows:
            return ViewCartOutput(
                message="Your cart is empty.",
                cart=ViewCartSummary(
                    restaurant_id=None,
                    restaurant=None,
                    items=[],
                    item_count=0,
                    snapshot_total=0,
                    total=0,
                    is_orderable=False,
                ),
            )

        profile = restaurant_repository.get_search_profile(session, user_id)
        if profile is None:
            return ViewCartOutput(
                message="Your cart could not be validated because your profile is unavailable.",
                cart=None,
                constraints=["profile_validation_unavailable"],
            )

        diet = normalize_diet(profile["diet"])
        user_allergens = normalize_allergens(profile["allergens"])
        first_row = rows[0]
        restaurant_id = first_row["cart_restaurant_id"]
        restaurant = None
        constraints: set[str] = set()
        if restaurant_id is not None and first_row["restaurant_id"] is not None:
            restaurant = GetMenuRestaurantSummary(
                restaurant_id=str(first_row["restaurant_id"]),
                name=str(first_row["restaurant_name"]),
                city=str(first_row["city"]),
                cuisine=str(first_row["cuisine"]),
                rating=_as_float(first_row["restaurant_rating"]),
                price_band=int(first_row["price_band"]),
                is_open=bool(first_row["is_open"]),
            )
        elif restaurant_id is not None:
            constraints.add("restaurant_unavailable")

        items: list[ViewCartLineResult] = []
        snapshot_total = 0
        current_total = 0
        current_total_available = True
        for row in line_rows:
            dish_available = row["dish_name"] is not None
            reasons: list[str] = []
            price_changed: bool | None = None
            if not dish_available:
                reasons.append("dish_unavailable")
            else:
                allowed, profile_reasons = dish_exclusions(diet, user_allergens, row)
                reasons.extend(profile_reasons)
                if restaurant is None:
                    reasons.append("restaurant_unavailable")
                elif not restaurant.is_open:
                    reasons.append("restaurant_closed")
                price_changed = int(row["unit_price"]) != int(row["current_price"])
                if price_changed:
                    reasons.append("price_changed")
                eligible = allowed and not reasons

            if not dish_available:
                eligible = False
                current_price = None
                allergens = None
            else:
                current_price = int(row["current_price"])
                allergens = normalize_allergens(row["allergens"])

            quantity = int(row["quantity"])
            unit_price = int(row["unit_price"])
            snapshot_total += quantity * unit_price
            if current_price is None:
                current_total_available = False
            else:
                current_total += quantity * current_price
            constraints.update(reasons)
            items.append(
                ViewCartLineResult(
                    dish_id=str(row["dish_id"]),
                    name=str(row["dish_name"]) if dish_available else None,
                    base_name=str(row["base_name"]) if dish_available else None,
                    quantity=quantity,
                    unit_price=unit_price,
                    current_price=current_price,
                    veg_type=row["veg_type"] if dish_available else None,
                    jain_friendly=bool(row["jain_friendly"]) if dish_available else None,
                    allergens=allergens,
                    eligible=eligible,
                    exclusion_reasons=sorted(set(reasons)),
                    price_changed=price_changed,
                )
            )

        constraint_list = sorted(constraints)
        is_orderable = bool(items) and not constraint_list
        return ViewCartOutput(
            message=(
                "Your cart is currently orderable based on the latest data."
                if is_orderable
                else "Your cart is not currently orderable. Review the listed constraints."
            ),
            cart=ViewCartSummary(
                restaurant_id=str(restaurant_id) if restaurant_id is not None else None,
                restaurant=restaurant,
                items=items,
                item_count=len(items),
                snapshot_total=snapshot_total,
                total=current_total if current_total_available else None,
                is_orderable=is_orderable,
            ),
            constraints=constraint_list,
        )
def _cart_alternatives(
    session: Session,
    *,
    diet: str,
    user_allergens: list[str],
    city: str,
    exclude_restaurant_id: str | None = None,
) -> list[SearchRestaurantResult]:
    rows = restaurant_repository.list_dish_candidates(session, city=None)
    safe_rows, _ = _safe_rows(rows, diet, user_allergens)
    safe_rows = [
        row
        for row in safe_rows
        if bool(row["is_open"])
        and str(row["restaurant_id"]) != exclude_restaurant_id
    ]
    safe_rows.sort(
        key=lambda row: (
            str(row["city"]).casefold() != city.casefold() if city else False,
            -_as_float(row["restaurant_rating"]),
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
        if len(alternatives) == MAX_ALTERNATIVES:
            break
    return alternatives


def _rejection(
    *,
    message: str,
    constraints: list[str],
    cart_rows: list[Mapping[str, Any]],
    alternatives: list[SearchRestaurantResult] | None = None,
) -> AddToCartOutput:
    return AddToCartOutput(
        outcome="rejected",
        message=message,
        cart=_cart_summary(cart_rows, constraints=constraints),
        alternatives=alternatives or [],
        constraints=constraints,
    )


def add_to_cart(
    session: Session,
    *,
    user_id: int,
    dish_id: str,
    quantity: int,
) -> AddToCartOutput:
    """Set one item quantity atomically under the authenticated user's cart lock."""
    if isinstance(quantity, bool) or not isinstance(quantity, int):
        return _rejection(
            message="Quantity must be a whole number from 0 to 50. Please enter a valid quantity.",
            constraints=["quantity_invalid"],
            cart_rows=[],
        )
    if quantity < 0 or quantity > 50:
        return _rejection(
            message="Quantity must be from 0 to 50. Please enter a valid quantity.",
            constraints=["quantity_out_of_range"],
            cart_rows=[],
        )

    if quantity == 0:
        with session.begin():
            cart = restaurant_repository.lock_cart(session, user_id, create=False)
            if cart is None:
                return AddToCartOutput(
                    outcome="item_already_absent",
                    message="That item is not in your cart, so nothing changed.",
                    cart=None,
                )
            removed = restaurant_repository.remove_cart_item(
                session,
                user_id=user_id,
                dish_id=dish_id,
            )
            rows = restaurant_repository.get_current_cart_items(session, user_id)
            if removed:
                restaurant_id = str(rows[0]["restaurant_id"]) if rows else None
                restaurant_repository.set_cart_restaurant_and_bump_version(
                    session,
                    user_id=user_id,
                    restaurant_id=restaurant_id,
                )
            if not removed:
                profile = restaurant_repository.get_cart_profile_for_update(session, user_id)
                if profile is None:
                    return AddToCartOutput(
                        outcome="item_already_absent",
                        message="That item is not in your cart, so nothing changed.",
                        cart=None,
                        constraints=["profile_unavailable"] if rows else [],
                    )
                diet = normalize_diet(profile["diet"])
                user_allergens = normalize_allergens(profile["allergens"])
                safe_rows, constraints = _safe_cart_lines(rows, diet, user_allergens)
                return AddToCartOutput(
                    outcome="item_already_absent",
                    message="That item is not in your cart, so nothing changed.",
                    cart=_cart_summary(safe_rows, constraints=constraints),
                    constraints=constraints,
                )

            profile = restaurant_repository.get_cart_profile_for_update(session, user_id)
            if profile is None:
                return AddToCartOutput(
                    outcome="item_removed",
                    message="The item was removed. Your remaining cart could not be validated; please review it.",
                    cart=None,
                    constraints=["profile_unavailable"] if rows else [],
                )
            diet = normalize_diet(profile["diet"])
            user_allergens = normalize_allergens(profile["allergens"])
            safe_rows, constraints = _safe_cart_lines(rows, diet, user_allergens)
            cart_summary = _cart_summary(
                safe_rows,
                constraints=constraints,
                empty_cart=not rows,
            )
            message = "The item was removed from your cart."
            if constraints:
                message += " Some remaining items need review and are omitted from this summary."
                if "price_changed" in constraints:
                    message += (
                        " One or more remaining items has a changed price; set its quantity "
                        "to 0, then add it again to accept the current price."
                    )
            return AddToCartOutput(
                outcome="item_removed",
                message=message,
                cart=cart_summary,
                alternatives=_cart_alternatives(
                    session,
                    diet=diet,
                    user_allergens=user_allergens,
                    city=str(profile["city"] or "").strip(),
                )
                if constraints
                else [],
                constraints=constraints,
            )

    try:
        with session.begin():
            profile = restaurant_repository.get_cart_profile_for_update(session, user_id)
            if profile is None:
                return AddToCartOutput(
                    outcome="rejected",
                    message="Your user profile is unavailable. Please create a profile and try again.",
                    cart=None,
                    constraints=["profile_unavailable"],
                )
            diet = normalize_diet(profile["diet"])
            user_allergens = normalize_allergens(profile["allergens"])
            city = str(profile["city"] or "").strip()

            cart = restaurant_repository.lock_cart(session, user_id, create=True)
            if cart is None:
                raise RuntimeError("Cart lock failed")
            cart_rows = restaurant_repository.get_current_cart_items(session, user_id)
            safe_cart_rows, cart_constraints = _safe_cart_lines(
                cart_rows,
                diet,
                user_allergens,
            )
            target = restaurant_repository.get_current_dish(session, dish_id)
            if target is None:
                raise _CartRejected(
                    _rejection(
                        message="That dish is unavailable. Check the dish ID and try again.",
                        constraints=["dish_unavailable"],
                        cart_rows=safe_cart_rows,
                    )
                )

            if cart_constraints:
                message = "Your current cart needs review before another item can be added."
                if "price_changed" in cart_constraints:
                    message += (
                        " One or more items has a changed price; set its quantity to 0, "
                        "then add it again to accept the current price."
                    )
                alternatives = (
                    _cart_alternatives(
                        session,
                        diet=diet,
                        user_allergens=user_allergens,
                        city=city,
                    )
                    if any(
                        item.startswith(("diet:", "allergens:"))
                        or item == "restaurant_closed"
                        for item in cart_constraints
                    )
                    else []
                )
                raise _CartRejected(
                    _rejection(
                        message=message,
                        constraints=cart_constraints,
                        cart_rows=safe_cart_rows,
                        alternatives=alternatives,
                    )
                )

            allowed, target_reasons = dish_exclusions(diet, user_allergens, target)
            if not bool(target["is_open"]):
                raise _CartRejected(
                    _rejection(
                        message="This restaurant is closed, so its dishes cannot be added. Choose an open restaurant.",
                        constraints=["restaurant_closed"],
                        cart_rows=safe_cart_rows,
                        alternatives=_cart_alternatives(
                            session,
                            diet=diet,
                            user_allergens=user_allergens,
                            city=city,
                            exclude_restaurant_id=str(target["restaurant_id"]),
                        ),
                    )
                )
            if not allowed:
                raise _CartRejected(
                    _rejection(
                        message="That dish does not match your diet or allergen profile. Choose one of the eligible alternatives.",
                        constraints=target_reasons,
                        cart_rows=safe_cart_rows,
                        alternatives=_cart_alternatives(
                            session,
                            diet=diet,
                            user_allergens=user_allergens,
                            city=city,
                            exclude_restaurant_id=str(target["restaurant_id"]),
                        ),
                    )
                )

            current_restaurant_id = cart["restaurant_id"]
            target_restaurant_id = str(target["restaurant_id"])
            if current_restaurant_id is not None and current_restaurant_id != target_restaurant_id:
                raise _CartRejected(
                    _rejection(
                        message="Your cart already contains items from another restaurant. Remove those items before choosing a different restaurant.",
                        constraints=["different_restaurant"],
                        cart_rows=safe_cart_rows,
                    )
                )

            existing_line = next(
                (row for row in cart_rows if str(row["dish_id"]) == dish_id),
                None,
            )
            if existing_line is not None and int(existing_line["quantity"]) == quantity:
                return AddToCartOutput(
                    outcome="item_set",
                    message="That item already has the requested quantity; your cart was unchanged.",
                    cart=_cart_summary(safe_cart_rows),
                )

            restaurant_repository.set_cart_restaurant_and_bump_version(
                session,
                user_id=user_id,
                restaurant_id=target_restaurant_id,
            )
            restaurant_repository.set_cart_item_quantity(
                session,
                user_id=user_id,
                restaurant_id=target_restaurant_id,
                dish_id=dish_id,
                quantity=quantity,
                unit_price=(
                    int(existing_line["unit_price"])
                    if existing_line is not None
                    else int(target["current_price"])
                ),
            )
            updated_rows = restaurant_repository.get_current_cart_items(session, user_id)
            valid_rows, updated_constraints = _safe_cart_lines(
                updated_rows,
                diet,
                user_allergens,
            )
            if updated_constraints:
                raise RuntimeError("Cart validation failed after mutation")
            return AddToCartOutput(
                outcome="item_set",
                message="The requested quantity was set in your cart.",
                cart=_cart_summary(valid_rows),
            )
    except _CartRejected as exc:
        return exc.output
