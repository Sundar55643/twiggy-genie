"""Validated, idempotent dataset importer for Twiggy Genie (v1 JSON).

Canonical sources:
- data/twiggy_genie_v1/restaurants.json
- data/twiggy_genie_v1/dishes.json
- data/twiggy_genie_v1/intents.json (validated only; never imported to DB)

Modes:
- --validate-only (default): validates JSON files without touching any database.
- --dry-run: validates and builds an import plan without writing records.
- --apply: validates, displays masked target info, requires explicit confirmation,
  and upserts restaurants then dishes in a single PostgreSQL transaction.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# Allow running directly as `python scripts/import_dataset.py` from repo root.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.domain.normalization import (
    SUPPORTED_VARIANT_SUFFIXES,
    NormalizationError,
    build_base_name,
    detect_variant_suffix,
    normalize_allergens,
    normalize_diet,
    normalize_veg_type,
)

DEFAULT_DATA_DIR = _REPO_ROOT / "data" / "twiggy_genie_v1"

EXPECTED_RESTAURANT_COUNT = 120
EXPECTED_CITY_COUNT = 6
EXPECTED_RESTAURANTS_PER_CITY = 20
EXPECTED_OPEN_COUNT = 111
EXPECTED_CLOSED_COUNT = 9

EXPECTED_DISH_COUNT = 3000
EXPECTED_DISHES_PER_RESTAURANT = 25
EXPECTED_VEG_TYPE_COUNTS: dict[str, int] = {
    "veg": 2032,
    "egg": 193,
    "nonveg": 775,
}
EXPECTED_EMPTY_ALLERGEN_COUNT = 875
EXPECTED_INTENT_COUNT = 40

REQUIRED_RESTAURANT_FIELDS: frozenset[str] = frozenset(
    {
        "id",
        "name",
        "city",
        "cuisine",
        "description",
        "lat",
        "lng",
        "rating",
        "open_hours",
        "is_open",
        "price_band",
    }
)

REQUIRED_DISH_FIELDS: frozenset[str] = frozenset(
    {
        "id",
        "restaurant_id",
        "name",
        "veg_type",
        "jain_friendly",
        "spice_level",
        "allergens",
        "price",
        "prep_minutes",
        "rating",
    }
)

REQUIRED_INTENT_FIELDS: frozenset[str] = frozenset(
    {"id", "profile", "text", "expect"}
)

REQUIRED_INTENT_PROFILE_FIELDS: frozenset[str] = frozenset(
    {"diet", "allergens", "city"}
)

_TRAILING_PAREN_RE = re.compile(r"\(([^()]*)\)\Z")

ALLOWED_APP_ENV = "development"
ALLOWED_NEON_BRANCH = "schema-validation"
ALLOWED_NEON_BRANCH_ID = "br-curly-sky-bs7csbxq"
ALLOWED_NEON_PROJECT_ID = "muddy-dawn-37432437"
ALLOWED_DATABASE_NAME = "neondb"
ALLOWED_VALIDATION_HOST = (
    "ep-small-sunset-bs6nsa8b-pooler.c-7.ap-southeast-1.aws.neon.tech"
)
ALLOWED_VALIDATION_PORT = 5432
REQUIRED_TARGET_CONFIRMATION = f"{ALLOWED_NEON_BRANCH}/{ALLOWED_DATABASE_NAME}"

ALLOWED_PRODUCTION_BRANCH = "production"
ALLOWED_PRODUCTION_BRANCH_ID = "br-mute-block-bswqasfo"
ALLOWED_PRODUCTION_HOST = (
    "ep-ancient-lab-bsyh5dte.c-7.ap-southeast-1.aws.neon.tech"
)
REQUIRED_PRODUCTION_CONFIRMATION = (
    f"{ALLOWED_PRODUCTION_BRANCH}/{ALLOWED_DATABASE_NAME}"
)

TARGET_PROFILES: dict[str, dict[str, Any]] = {
    "validation": {
        "branch": ALLOWED_NEON_BRANCH,
        "branch_id": ALLOWED_NEON_BRANCH_ID,
        "project_id": ALLOWED_NEON_PROJECT_ID,
        "database": ALLOWED_DATABASE_NAME,
        "hostname": ALLOWED_VALIDATION_HOST,
        "port": ALLOWED_VALIDATION_PORT,
        "confirmation": REQUIRED_TARGET_CONFIRMATION,
    },
    "production": {
        "branch": ALLOWED_PRODUCTION_BRANCH,
        "branch_id": ALLOWED_PRODUCTION_BRANCH_ID,
        "project_id": ALLOWED_NEON_PROJECT_ID,
        "database": ALLOWED_DATABASE_NAME,
        "hostname": ALLOWED_PRODUCTION_HOST,
        "port": ALLOWED_VALIDATION_PORT,
        "confirmation": REQUIRED_PRODUCTION_CONFIRMATION,
    },
}

# Strict query-parameter allowlist (never rely on a denylist).
ALLOWED_QUERY_PARAMS: dict[str, frozenset[str]] = {
    "sslmode": frozenset({"require", "verify-ca", "verify-full"}),
    "channel_binding": frozenset({"require"}),
}

# Only these keys may appear in the psycopg connect kwargs produced by SQLAlchemy.
ALLOWED_CONNECT_PARAM_KEYS: frozenset[str] = frozenset(
    {"host", "port", "dbname", "user", "password", "sslmode", "channel_binding"}
)

# PostgreSQL/libpq environment variables that can silently redirect or alter connections.
PG_OVERRIDE_ENV_KEYS: tuple[str, ...] = (
    "PGHOST",
    "PGHOSTADDR",
    "PGPORT",
    "PGDATABASE",
    "PGSERVICE",
    "PGSERVICEFILE",
    "PGOPTIONS",
    "PGSSLMODE",
    "PGCHANNELBINDING",
)

ENV_MARKER_KEYS: tuple[str, ...] = ("APP_ENV", "ENVIRONMENT")
BRANCH_MARKER_KEYS: tuple[str, ...] = ("NEON_BRANCH", "DB_BRANCH", "PG_BRANCH")
_PRODUCTION_MARKER_RE = re.compile(
    r"(?:^|[-_\s/])(prod|production|main|live)(?:$|[-_\s/])",
    re.IGNORECASE,
)


class TargetValidationError(RuntimeError):
    """Raised when the database target fails fail-closed branch protection."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = list(reasons)
        details = "\n".join(f"  - {reason}" for reason in self.reasons)
        super().__init__(
            f"Refusing database import — target failed fail-closed safety checks:\n{details}"
        )


class DatasetValidationError(ValueError):
    """Raised when one or more dataset validation checks fail."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        preview = "\n".join(f"  - {err}" for err in self.errors[:30])
        extra = ""
        if len(self.errors) > 30:
            extra = f"\n  ... and {len(self.errors) - 30} more error(s)"
        super().__init__(
            f"Dataset validation failed with {len(self.errors)} error(s):\n{preview}{extra}"
        )


@dataclass(frozen=True)
class ValidatedRestaurant:
    id: str
    name: str
    city: str
    cuisine: str
    description: str  # UNTRUSTED DATA: preserved in DB, never returned in API/MCP.
    lat: float
    lng: float
    rating: Decimal
    open_hours: str
    is_open: bool
    price_band: int


@dataclass(frozen=True)
class ValidatedDish:
    id: str
    restaurant_id: str
    name: str
    base_name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: Decimal


@dataclass(frozen=True)
class ValidatedDataset:
    restaurants: list[ValidatedRestaurant]
    dishes: list[ValidatedDish]
    intent_count: int
    report: dict[str, Any]


def _require_nonempty_str(value: object, ctx: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{ctx}: expected string, got {type(value).__name__}")
    if not value.strip():
        raise ValueError(f"{ctx}: value cannot be empty or whitespace")
    return value


def _require_str(value: object, ctx: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{ctx}: expected string, got {type(value).__name__}")
    return value


def _require_bool(value: object, ctx: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{ctx}: expected boolean, got {type(value).__name__}")
    return value


def _require_int(value: object, ctx: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{ctx}: expected integer, got {value!r}")
    return value


def _require_number(value: object, ctx: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{ctx}: expected number, got {value!r}")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{ctx}: expected finite number, got {value!r}")
    return num


def _to_rating(value: object, ctx: str) -> Decimal:
    num = _require_number(value, ctx)
    if not (0.0 <= num <= 5.0):
        raise ValueError(f"{ctx}: rating {num} out of range [0, 5]")
    return Decimal(str(value)).quantize(Decimal("0.1"))


def load_json_array(path: Path, label: str) -> list[dict[str, Any]]:
    """Load a UTF-8 JSON file and verify it contains a list of JSON objects."""
    if not path.is_file():
        raise DatasetValidationError([f"{label}: file not found at {path}"])
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetValidationError([f"{label}: failed to parse JSON ({exc})"]) from exc

    if not isinstance(payload, list):
        raise DatasetValidationError(
            [f"{label}: expected top-level JSON array, got {type(payload).__name__}"]
        )
    for idx, item in enumerate(payload):
        if not isinstance(item, dict):
            raise DatasetValidationError(
                [f"{label}[{idx}]: expected object, got {type(item).__name__}"]
            )
    return payload


def validate_restaurants(
    raw_restaurants: list[dict[str, Any]],
    *,
    strict_expected_counts: bool = True,
) -> tuple[list[ValidatedRestaurant], dict[str, Any], list[str]]:
    """Validate restaurant records without touching any database."""
    errors: list[str] = []
    validated: list[ValidatedRestaurant] = []
    seen_ids: set[str] = set()
    city_counts: Counter[str] = Counter()
    open_count = 0
    closed_count = 0
    cuisine_counts: Counter[str] = Counter()
    price_band_counts: Counter[int] = Counter()

    if strict_expected_counts and len(raw_restaurants) != EXPECTED_RESTAURANT_COUNT:
        errors.append(
            f"restaurants: expected {EXPECTED_RESTAURANT_COUNT}, got {len(raw_restaurants)}"
        )

    for idx, row in enumerate(raw_restaurants):
        missing = sorted(REQUIRED_RESTAURANT_FIELDS - set(row.keys()))
        if missing:
            errors.append(f"restaurants[{idx}]: missing required field(s): {missing}")
            continue

        row_id_hint = row.get("id", f"index={idx}")
        ctx = f"restaurants[{row_id_hint}]"
        try:
            rid = _require_nonempty_str(row["id"], f"{ctx}.id")
            if rid in seen_ids:
                raise ValueError(f"{ctx}.id: duplicate restaurant id {rid!r}")
            seen_ids.add(rid)

            name = _require_nonempty_str(row["name"], f"{ctx}.name")
            city = _require_nonempty_str(row["city"], f"{ctx}.city")
            cuisine = _require_nonempty_str(row["cuisine"], f"{ctx}.cuisine")
            # Untrusted data: validate type/non-empty only; never execute or print content.
            description = _require_nonempty_str(row["description"], f"{ctx}.description")

            lat = _require_number(row["lat"], f"{ctx}.lat")
            if not (-90.0 <= lat <= 90.0):
                raise ValueError(f"{ctx}.lat: {lat} out of range [-90, 90]")

            lng = _require_number(row["lng"], f"{ctx}.lng")
            if not (-180.0 <= lng <= 180.0):
                raise ValueError(f"{ctx}.lng: {lng} out of range [-180, 180]")

            rating = _to_rating(row["rating"], f"{ctx}.rating")
            open_hours = _require_nonempty_str(row["open_hours"], f"{ctx}.open_hours")
            is_open = _require_bool(row["is_open"], f"{ctx}.is_open")

            price_band = _require_int(row["price_band"], f"{ctx}.price_band")
            if not (1 <= price_band <= 4):
                raise ValueError(f"{ctx}.price_band: {price_band} out of range [1, 4]")

            validated.append(
                ValidatedRestaurant(
                    id=rid,
                    name=name,
                    city=city,
                    cuisine=cuisine,
                    description=description,
                    lat=lat,
                    lng=lng,
                    rating=rating,
                    open_hours=open_hours,
                    is_open=is_open,
                    price_band=price_band,
                )
            )
            city_counts[city] += 1
            cuisine_counts[cuisine] += 1
            price_band_counts[price_band] += 1
            if is_open:
                open_count += 1
            else:
                closed_count += 1
        except (TypeError, ValueError, NormalizationError) as exc:
            errors.append(str(exc))

    if strict_expected_counts:
        if len(city_counts) != EXPECTED_CITY_COUNT:
            errors.append(
                f"restaurants: expected {EXPECTED_CITY_COUNT} cities, got {len(city_counts)} ({sorted(city_counts)})"
            )
        bad_cities = {
            city: count
            for city, count in city_counts.items()
            if count != EXPECTED_RESTAURANTS_PER_CITY
        }
        if bad_cities:
            errors.append(
                f"restaurants: expected {EXPECTED_RESTAURANTS_PER_CITY} per city, found mismatch: {bad_cities}"
            )
        if open_count != EXPECTED_OPEN_COUNT or closed_count != EXPECTED_CLOSED_COUNT:
            errors.append(
                f"restaurants: expected {EXPECTED_OPEN_COUNT} open / {EXPECTED_CLOSED_COUNT} closed, "
                f"got {open_count} open / {closed_count} closed"
            )

    summary = {
        "count": len(validated),
        "city_counts": dict(sorted(city_counts.items())),
        "open_count": open_count,
        "closed_count": closed_count,
        "cuisine_counts": dict(sorted(cuisine_counts.items())),
        "price_band_counts": {
            str(k): v for k, v in sorted(price_band_counts.items())
        },
    }
    return validated, summary, errors


def validate_dishes(
    raw_dishes: list[dict[str, Any]],
    restaurant_ids: set[str],
    *,
    strict_expected_counts: bool = True,
) -> tuple[list[ValidatedDish], dict[str, Any], list[str]]:
    """Validate and normalize dish records without touching any database."""
    errors: list[str] = []
    validated: list[ValidatedDish] = []
    seen_ids: set[str] = set()
    dishes_per_restaurant: Counter[str] = Counter()
    veg_type_counts: Counter[str] = Counter()
    spice_level_counts: Counter[int] = Counter()
    allergen_counts: Counter[str] = Counter()
    empty_allergen_count = 0
    jain_count = 0
    suffix_counts: Counter[str] = Counter({s: 0 for s in SUPPORTED_VARIANT_SUFFIXES})
    other_trailing_parens: Counter[str] = Counter()

    if strict_expected_counts and len(raw_dishes) != EXPECTED_DISH_COUNT:
        errors.append(f"dishes: expected {EXPECTED_DISH_COUNT}, got {len(raw_dishes)}")

    for idx, row in enumerate(raw_dishes):
        missing = sorted(REQUIRED_DISH_FIELDS - set(row.keys()))
        if missing:
            errors.append(f"dishes[{idx}]: missing required field(s): {missing}")
            continue

        row_id_hint = row.get("id", f"index={idx}")
        ctx = f"dishes[{row_id_hint}]"
        try:
            did = _require_nonempty_str(row["id"], f"{ctx}.id")
            if did in seen_ids:
                raise ValueError(f"{ctx}.id: duplicate dish id {did!r}")
            seen_ids.add(did)

            restaurant_id = _require_nonempty_str(
                row["restaurant_id"], f"{ctx}.restaurant_id"
            )
            if restaurant_id not in restaurant_ids:
                raise ValueError(
                    f"{ctx}.restaurant_id: unknown restaurant_id {restaurant_id!r}"
                )

            name = _require_nonempty_str(row["name"], f"{ctx}.name")
            matched_suffix = detect_variant_suffix(name)
            base_name = build_base_name(name)

            veg_type = normalize_veg_type(row["veg_type"])
            jain_friendly = _require_bool(row["jain_friendly"], f"{ctx}.jain_friendly")
            if jain_friendly and veg_type != "veg":
                raise ValueError(
                    f"{ctx}: jain_friendly=true requires veg_type='veg', got {veg_type!r}"
                )

            spice_level = _require_int(row["spice_level"], f"{ctx}.spice_level")
            if not (0 <= spice_level <= 5):
                raise ValueError(
                    f"{ctx}.spice_level: {spice_level} out of range [0, 5]"
                )

            raw_allergens = row["allergens"]
            if not isinstance(raw_allergens, list):
                raise TypeError(
                    f"{ctx}.allergens: expected JSON array, got {type(raw_allergens).__name__}"
                )
            allergens = normalize_allergens(raw_allergens)
            if veg_type == "veg" and "egg" in allergens:
                raise ValueError(f"{ctx}: veg dish must not list 'egg' allergen")

            price = _require_int(row["price"], f"{ctx}.price")
            if price <= 0:
                raise ValueError(f"{ctx}.price: must be > 0, got {price}")

            prep_minutes = _require_int(row["prep_minutes"], f"{ctx}.prep_minutes")
            if prep_minutes <= 0:
                raise ValueError(
                    f"{ctx}.prep_minutes: must be > 0, got {prep_minutes}"
                )

            rating = _to_rating(row["rating"], f"{ctx}.rating")

            validated.append(
                ValidatedDish(
                    id=did,
                    restaurant_id=restaurant_id,
                    name=name,
                    base_name=base_name,
                    veg_type=veg_type,
                    jain_friendly=jain_friendly,
                    spice_level=spice_level,
                    allergens=allergens,
                    price=price,
                    prep_minutes=prep_minutes,
                    rating=rating,
                )
            )
            dishes_per_restaurant[restaurant_id] += 1
            veg_type_counts[veg_type] += 1
            spice_level_counts[spice_level] += 1
            if jain_friendly:
                jain_count += 1
            if not allergens:
                empty_allergen_count += 1
            else:
                for allergen in allergens:
                    allergen_counts[allergen] += 1

            if matched_suffix is not None:
                suffix_counts[matched_suffix] += 1
            else:
                paren_match = _TRAILING_PAREN_RE.search(name)
                if paren_match:
                    other_trailing_parens[f"({paren_match.group(1)})"] += 1
        except (TypeError, ValueError, NormalizationError) as exc:
            errors.append(str(exc))

    if strict_expected_counts:
        bad_restaurants = {
            rid: dishes_per_restaurant[rid]
            for rid in sorted(restaurant_ids)
            if dishes_per_restaurant[rid] != EXPECTED_DISHES_PER_RESTAURANT
        }
        if bad_restaurants:
            errors.append(
                f"dishes: expected {EXPECTED_DISHES_PER_RESTAURANT} per restaurant, "
                f"mismatches: {dict(list(bad_restaurants.items())[:10])}"
            )
        for veg_type, expected_count in EXPECTED_VEG_TYPE_COUNTS.items():
            actual_count = veg_type_counts.get(veg_type, 0)
            if actual_count != expected_count:
                errors.append(
                    f"dishes: expected {expected_count} {veg_type!r} dishes, got {actual_count}"
                )
        if empty_allergen_count != EXPECTED_EMPTY_ALLERGEN_COUNT:
            errors.append(
                f"dishes: expected {EXPECTED_EMPTY_ALLERGEN_COUNT} dishes with empty allergens, "
                f"got {empty_allergen_count}"
            )

    summary = {
        "count": len(validated),
        "veg_type_counts": dict(sorted(veg_type_counts.items())),
        "jain_friendly_count": jain_count,
        "spice_level_counts": {
            str(k): v for k, v in sorted(spice_level_counts.items())
        },
        "empty_allergen_count": empty_allergen_count,
        "allergen_counts": dict(sorted(allergen_counts.items())),
        "supported_suffix_counts": dict(suffix_counts),
        "unstripped_trailing_parentheticals": dict(
            sorted(other_trailing_parens.items())
        ),
    }
    return validated, summary, errors


def validate_intents(
    raw_intents: list[dict[str, Any]],
    valid_cities: set[str],
    *,
    strict_expected_counts: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """Validate evaluation intents JSON (never imported into database tables)."""
    errors: list[str] = []
    seen_ids: set[Any] = set()
    diet_counts: Counter[str] = Counter()
    city_counts: Counter[str] = Counter()

    if strict_expected_counts and len(raw_intents) != EXPECTED_INTENT_COUNT:
        errors.append(f"intents: expected {EXPECTED_INTENT_COUNT}, got {len(raw_intents)}")

    for idx, row in enumerate(raw_intents):
        missing = sorted(REQUIRED_INTENT_FIELDS - set(row.keys()))
        if missing:
            errors.append(f"intents[{idx}]: missing required field(s): {missing}")
            continue

        intent_id = row["id"]
        ctx = f"intents[{intent_id}]"
        try:
            if isinstance(intent_id, bool) or not isinstance(intent_id, (int, str)):
                raise TypeError(f"{ctx}.id: expected int or str, got {intent_id!r}")
            if intent_id in seen_ids:
                raise ValueError(f"{ctx}.id: duplicate intent id {intent_id!r}")
            seen_ids.add(intent_id)

            _require_nonempty_str(row["text"], f"{ctx}.text")

            expect = row["expect"]
            if not isinstance(expect, dict) or not expect:
                raise ValueError(f"{ctx}.expect: expected non-empty object")

            profile = row["profile"]
            if not isinstance(profile, dict):
                raise TypeError(f"{ctx}.profile: expected object")
            missing_profile = sorted(REQUIRED_INTENT_PROFILE_FIELDS - set(profile.keys()))
            if missing_profile:
                raise ValueError(
                    f"{ctx}.profile: missing required field(s): {missing_profile}"
                )

            diet = normalize_diet(profile["diet"])
            if not isinstance(profile["allergens"], list):
                raise TypeError(
                    f"{ctx}.profile.allergens: expected JSON array, got {type(profile['allergens']).__name__}"
                )
            normalize_allergens(profile["allergens"])

            city = _require_str(profile["city"], f"{ctx}.profile.city")
            if city and valid_cities and city not in valid_cities:
                raise ValueError(
                    f"{ctx}.profile.city: unknown city {city!r}"
                )

            if "budget" in profile and profile["budget"] is not None:
                budget = _require_int(profile["budget"], f"{ctx}.profile.budget")
                if budget < 0:
                    raise ValueError(f"{ctx}.profile.budget: must be >= 0, got {budget}")

            diet_counts[diet] += 1
            city_counts[city] += 1
        except (TypeError, ValueError, NormalizationError) as exc:
            errors.append(str(exc))

    summary = {
        "count": len(raw_intents),
        "diet_counts": dict(sorted(diet_counts.items())),
        "city_counts": dict(sorted(city_counts.items())),
        "imported_to_db": False,
    }
    return summary, errors


def validate_dataset(
    data_dir: Path = DEFAULT_DATA_DIR,
    *,
    strict_expected_counts: bool = True,
) -> ValidatedDataset:
    """Validate restaurants.json, dishes.json, and intents.json as one unit."""
    raw_restaurants = load_json_array(data_dir / "restaurants.json", "restaurants.json")
    raw_dishes = load_json_array(data_dir / "dishes.json", "dishes.json")
    raw_intents = load_json_array(data_dir / "intents.json", "intents.json")

    restaurants, restaurant_summary, r_errors = validate_restaurants(
        raw_restaurants, strict_expected_counts=strict_expected_counts
    )
    restaurant_ids = {r.id for r in restaurants}
    valid_cities = {r.city for r in restaurants}

    dishes, dish_summary, d_errors = validate_dishes(
        raw_dishes, restaurant_ids, strict_expected_counts=strict_expected_counts
    )
    intent_summary, i_errors = validate_intents(
        raw_intents, valid_cities, strict_expected_counts=strict_expected_counts
    )

    all_errors = r_errors + d_errors + i_errors
    if all_errors:
        raise DatasetValidationError(all_errors)

    report = {
        "data_dir": str(data_dir),
        "restaurants": restaurant_summary,
        "dishes": dish_summary,
        "intents": intent_summary,
    }
    return ValidatedDataset(
        restaurants=restaurants,
        dishes=dishes,
        intent_count=intent_summary["count"],
        report=report,
    )


def normalize_database_url(raw_url: str) -> str:
    """Ensure SQLAlchemy uses the Psycopg 3 driver for PostgreSQL URLs."""
    url = raw_url.strip()
    if not url:
        raise ValueError("DATABASE_URL is empty.")
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("postgresql+psycopg://"):
        return url
    raise ValueError(
        "Unsupported DATABASE_URL scheme. Expected postgresql:// or postgresql+psycopg://."
    )


def _clean_env_value(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    return cleaned if cleaned else None


def collect_environment_metadata() -> dict[str, dict[str, str | None]]:
    """Inspect all environment, branch, and libpq override variables without hiding conflicts."""
    return {
        "env_markers": {key: _clean_env_value(os.getenv(key)) for key in ENV_MARKER_KEYS},
        "branch_markers": {
            key: _clean_env_value(os.getenv(key)) for key in BRANCH_MARKER_KEYS
        },
        "pg_env_overrides": {
            key: _clean_env_value(os.getenv(key)) for key in PG_OVERRIDE_ENV_KEYS
        },
    }


def parse_and_inspect_database_url(raw_url: str) -> tuple[Any, dict[str, Any]]:
    """Parse DATABASE_URL via SQLAlchemy and inspect effective psycopg connect args.

    Returns (sqlalchemy_url_object, inspection_dict) with zero credentials exposed.
    """
    from sqlalchemy.dialects.postgresql import psycopg as sa_psycopg
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    normalized = normalize_database_url(raw_url)
    override_errors: list[str] = []

    parsed_split = urlsplit(normalized)
    if parsed_split.fragment:
        override_errors.append("URL fragment ('#...') is not allowed in DATABASE_URL.")

    try:
        sa_url = make_url(normalized)
    except ArgumentError as exc:
        raise ValueError("Invalid DATABASE_URL syntax.") from exc

    if sa_url.drivername != "postgresql+psycopg":
        raise ValueError(
            f"Unsupported SQLAlchemy driver {sa_url.drivername!r}; expected 'postgresql+psycopg'."
        )

    # Strict query-parameter allowlist (case-insensitive key check).
    query_param_keys: list[str] = []
    sslmode_present = False
    for raw_key, raw_value in sa_url.query.items():
        key = raw_key.lower()
        query_param_keys.append(raw_key)
        if key == "sslmode":
            sslmode_present = True
        if key not in ALLOWED_QUERY_PARAMS:
            override_errors.append(
                f"Disallowed connection query parameter {raw_key!r} is not in allowlist "
                f"{sorted(ALLOWED_QUERY_PARAMS)}."
            )
            continue
        if isinstance(raw_value, (tuple, list)):
            override_errors.append(
                f"Duplicate query parameter {raw_key!r} is not allowed."
            )
            continue
        if raw_value not in ALLOWED_QUERY_PARAMS[key]:
            allowed_vals = sorted(ALLOWED_QUERY_PARAMS[key])
            override_errors.append(
                f"Disallowed value for query parameter {raw_key!r}; expected one of {allowed_vals}."
            )

    if not sslmode_present:
        override_errors.append(
            "DATABASE_URL must explicitly include an sslmode query parameter."
        )

    # Compute the effective psycopg connect args SQLAlchemy will actually pass.
    dialect = sa_psycopg.dialect()
    cargs, cparams = dialect.create_connect_args(sa_url)
    if cargs:
        override_errors.append(
            "Unexpected positional psycopg connection arguments detected; refusing connection."
        )

    unexpected_keys = sorted(set(cparams.keys()) - ALLOWED_CONNECT_PARAM_KEYS)
    if unexpected_keys:
        override_errors.append(
            f"Unexpected effective psycopg connection argument(s): {unexpected_keys}."
        )

    effective_host = str(cparams.get("host") or sa_url.host or "<unknown-host>")
    raw_effective_port = cparams.get("port")
    if raw_effective_port is None:
        raw_effective_port = sa_url.port

    effective_port: int | None
    if raw_effective_port is None:
        effective_port = ALLOWED_VALIDATION_PORT
    else:
        try:
            effective_port = int(raw_effective_port)
        except (TypeError, ValueError):
            effective_port = None
            override_errors.append(
                "Effective psycopg port is not a valid integer."
            )

    effective_db = str(cparams.get("dbname") or sa_url.database or "<unknown-db>")

    # Explicitly verify authority values match effective psycopg connect args.
    if sa_url.host and cparams.get("host") and str(cparams["host"]).lower() != sa_url.host.lower():
        override_errors.append(
            "Effective psycopg host differs from URL authority host."
        )
    if sa_url.port is not None and cparams.get("port") is not None:
        try:
            if int(cparams["port"]) != int(sa_url.port):
                override_errors.append(
                    "Effective psycopg port differs from URL authority port."
                )
        except (TypeError, ValueError):
            override_errors.append(
                "Effective psycopg port could not be compared to URL authority port."
            )
    if sa_url.database and cparams.get("dbname") and str(cparams["dbname"]) != sa_url.database:
        override_errors.append(
            "Effective psycopg database differs from URL path database."
        )

    inspection = {
        "driver": sa_url.drivername,
        "authority_host": sa_url.host or "<unknown-host>",
        "authority_port": sa_url.port,
        "authority_database": sa_url.database or "<unknown-db>",
        "effective_host": effective_host,
        "effective_port": effective_port,
        "effective_database": effective_db,
        "query_param_keys": sorted(query_param_keys),
        "connect_param_keys": sorted(cparams.keys()),
        "url_override_errors": override_errors,
    }
    return sa_url, inspection


def describe_database_target(raw_url: str) -> dict[str, Any]:
    """Return safe, redacted effective target metadata with zero credentials exposed.

    Uses SQLAlchemy's URL parser and PostgreSQL psycopg dialect connect-arg
    generation so validated host/port/database match what create_engine() uses.
    """
    _, inspection = parse_and_inspect_database_url(raw_url)
    host = inspection["effective_host"]
    port_int = inspection["effective_port"]
    port_str = str(port_int) if port_int is not None else "<invalid-port>"
    db_name = inspection["effective_database"]
    markers = collect_environment_metadata()
    env_markers = markers["env_markers"]
    branch_markers = markers["branch_markers"]
    pg_env_overrides = markers["pg_env_overrides"]
    branch = branch_markers["NEON_BRANCH"]
    branch_id = _clean_env_value(os.getenv("NEON_BRANCH_ID"))
    project_id = _clean_env_value(os.getenv("NEON_PROJECT_ID"))
    return {
        "driver": inspection["driver"],
        "host": host,
        "hostname": host,
        "port": port_str,
        "effective_port": port_int,
        "database": db_name,
        "project_id": project_id or "missing",
        "branch": branch or "missing",
        "branch_id": branch_id or "missing",
        "app_env": env_markers["APP_ENV"] or "missing",
        "environment": env_markers["ENVIRONMENT"] or "missing",
        "env_markers": env_markers,
        "branch_markers": branch_markers,
        "pg_env_overrides": pg_env_overrides,
        "query_param_keys": inspection["query_param_keys"],
        "connect_param_keys": inspection["connect_param_keys"],
        "url_override_errors": inspection["url_override_errors"],
        "host_allowlisted": host.lower() == ALLOWED_VALIDATION_HOST,
        "port_allowlisted": port_int == ALLOWED_VALIDATION_PORT,
        "database_allowlisted": db_name == ALLOWED_DATABASE_NAME,
        "redacted_url": f"{inspection['driver']}://***:***@{host}:{port_str}/{db_name}",
    }


def _load_local_env() -> None:
    """Load .env from the repo root if present without overriding shell env."""
    env_path = _REPO_ROOT / ".env"
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(dotenv_path=env_path, override=False)


def validate_target_safety(
    target: dict[str, Any], target_profile: str = "validation"
) -> list[str]:
    """Fail-closed validation of Neon target metadata, URL overrides, and libpq env.

    Returns a list of human-readable failure reasons. An empty list means every
    mandatory check passed.
    """
    if target_profile not in TARGET_PROFILES:
        return [f"Unknown target profile {target_profile!r}."]
    profile = TARGET_PROFILES[target_profile]
    expected_branch = str(profile["branch"])
    reasons: list[str] = []
    env_markers: dict[str, str | None] = target.get("env_markers", {})
    branch_markers: dict[str, str | None] = target.get("branch_markers", {})
    pg_env_overrides: dict[str, str | None] = target.get("pg_env_overrides", {})

    # 0. Disallowed URL query parameters or authority/effective mismatches must block.
    reasons.extend(target.get("url_override_errors", []))

    # 0b. PostgreSQL/libpq environment overrides can silently reroute or alter schema.
    for key, val in pg_env_overrides.items():
        if val is not None:
            reasons.append(
                f"PostgreSQL/libpq environment override {key} is set; unset it before importing."
            )

    # 1. Production-like markers block unless they exactly name the selected
    # database branch. APP_ENV remains the local execution environment.
    for key, val in {**env_markers, **branch_markers}.items():
        if (
            val is not None
            and not (key in BRANCH_MARKER_KEYS and val.lower() == expected_branch.lower())
            and _PRODUCTION_MARKER_RE.search(val)
        ):
            reasons.append(
                f"Production/protected marker detected in {key}={val!r}."
            )

    # 2. APP_ENV must explicitly be 'development' and not conflict with ENVIRONMENT.
    app_env = env_markers.get("APP_ENV")
    if app_env is None:
        reasons.append(
            f"APP_ENV is missing; expected {ALLOWED_APP_ENV!r}."
        )
    elif app_env.lower() != ALLOWED_APP_ENV:
        reasons.append(
            f"APP_ENV={app_env!r} is not allowed; expected {ALLOWED_APP_ENV!r}."
        )

    set_env_values = {
        key: val for key, val in env_markers.items() if val is not None
    }
    unique_envs = {val.lower() for val in set_env_values.values()}
    if len(unique_envs) > 1:
        reasons.append(
            f"Conflicting environment markers detected: {set_env_values}."
        )

    # 3. NEON_BRANCH must match the selected profile; optional aliases must agree.
    neon_branch = branch_markers.get("NEON_BRANCH")
    if neon_branch is None:
        reasons.append(
            f"NEON_BRANCH is missing; expected {expected_branch!r}."
        )
    elif neon_branch.lower() != expected_branch.lower():
        reasons.append(
            f"NEON_BRANCH={neon_branch!r} is not allowed; expected {expected_branch!r}."
        )

    set_branch_values = {
        key: val for key, val in branch_markers.items() if val is not None
    }
    unique_branches = {val.lower() for val in set_branch_values.values()}
    if len(unique_branches) > 1:
        reasons.append(
            f"Conflicting branch markers detected: {set_branch_values}."
        )

    # 4. Exact branch ID and project ID required (missing/unspecified fails closed).
    branch_id = target.get("branch_id")
    if not branch_id or branch_id == "missing":
        reasons.append(
        f"NEON_BRANCH_ID is missing; expected {profile['branch_id']!r}."
        )
    elif branch_id != profile["branch_id"]:
        reasons.append(
        f"NEON_BRANCH_ID={branch_id!r} does not match expected {profile['branch_id']!r}."
        )

    project_id = target.get("project_id")
    if not project_id or project_id == "missing":
        reasons.append(
            f"NEON_PROJECT_ID is missing; expected {ALLOWED_NEON_PROJECT_ID!r}."
        )
    elif project_id != profile["project_id"]:
        reasons.append(
        f"NEON_PROJECT_ID={project_id!r} does not match expected {profile['project_id']!r}."
        )

    # 5. Exact effective database name required.
    database = target.get("database")
    if database != profile["database"]:
        reasons.append(
            f"Database name {database!r} is not allowed; expected {profile['database']!r}."
        )

    # 6. Exact effective port required (default 5432 when omitted).
    effective_port = target.get("effective_port")
    if effective_port != profile["port"]:
        reasons.append(
            f"Effective port {effective_port!r} is not allowed; expected {profile['port']}."
        )

    # 7. Exact allowlisted effective hostname required.
    host = str(target.get("hostname") or target.get("host") or "")
    if host.lower() != str(profile["hostname"]).lower():
        reasons.append(
            f"Hostname {host!r} is not the allowlisted {target_profile} endpoint "
            f"({profile['hostname']!r})."
        )

    return reasons


def assert_safe_validation_target(
    target: dict[str, Any], target_profile: str = "validation"
) -> None:
    """Raise TargetValidationError if any fail-closed safety check fails."""
    reasons = validate_target_safety(target, target_profile)
    if reasons:
        raise TargetValidationError(reasons)


def validate_and_prepare_connection_url(
    raw_database_url: str, target_profile: str = "validation"
) -> tuple[Any, dict[str, Any]]:
    """Single secure validation gate returning the exact SQLAlchemy URL to connect with."""
    sa_url, _ = parse_and_inspect_database_url(raw_database_url)
    target = describe_database_target(raw_database_url)
    assert_safe_validation_target(target, target_profile)
    return sa_url, target


def _confirm_write(
    target: dict[str, Any], confirm_target: str | None, target_profile: str = "validation"
) -> None:
    """Require explicit confirmation for the selected target profile."""
    if target_profile not in TARGET_PROFILES:
        raise RuntimeError(f"Unknown target profile {target_profile!r}.")
    expected = str(TARGET_PROFILES[target_profile]["confirmation"])

    if confirm_target is not None:
        if confirm_target != expected:
            raise RuntimeError(
                f"Confirmation mismatch: --confirm-target {confirm_target!r} does not match "
                f"required target {expected!r}."
            )
        return

    if not sys.stdin.isatty():
        raise RuntimeError(
            f"Non-interactive --apply requires --confirm-target {expected}."
        )

    prompt = (
        f"About to UPSERT into the allowlisted {target_profile} database:\n"
        f"  Project ID       : {target['project_id']}\n"
        f"  Branch name      : {target['branch']}\n"
        f"  Branch ID        : {target['branch_id']}\n"
        f"  Database name    : {target['database']}\n"
        f"  Verified hostname: {target['hostname']}\n"
        f"  Effective port   : {target['port']}\n"
        f"Type the exact target ({expected}) to continue: "
    )
    typed = input(prompt).strip()
    if typed != expected:
        raise RuntimeError(
            f"Import aborted: confirmation {typed!r} did not match required target {expected!r}."
        )


def import_to_database(
    dataset: ValidatedDataset,
    raw_database_url: str,
    target_profile: str = "validation",
) -> dict[str, int]:
    """Atomically upsert restaurants then dishes into PostgreSQL.

    Validates effective SQLAlchemy/psycopg connection arguments, query-param
    allowlist, libpq env overrides, and branch/hostname protection before
    opening any DB connection, then passes the exact validated URL object to
    create_engine(). Uses parameterized SQL with ON CONFLICT (id) DO UPDATE.
    Never truncates tables or deletes existing rows.
    """
    validated_url, _ = validate_and_prepare_connection_url(raw_database_url, target_profile)

    from sqlalchemy import Text, bindparam, create_engine, text
    from sqlalchemy.dialects.postgresql import ARRAY

    engine = create_engine(
        validated_url,
        future=True,
        pool_pre_ping=True,
    )

    upsert_restaurant_sql = text(
        """
        INSERT INTO restaurants (
            id, name, city, cuisine, description,
            lat, lng, rating, open_hours, is_open, price_band
        )
        VALUES (
            :id, :name, :city, :cuisine, :description,
            :lat, :lng, :rating, :open_hours, :is_open, :price_band
        )
        ON CONFLICT (id) DO UPDATE SET
            name        = EXCLUDED.name,
            city        = EXCLUDED.city,
            cuisine     = EXCLUDED.cuisine,
            description = EXCLUDED.description,
            lat         = EXCLUDED.lat,
            lng         = EXCLUDED.lng,
            rating      = EXCLUDED.rating,
            open_hours  = EXCLUDED.open_hours,
            is_open     = EXCLUDED.is_open,
            price_band  = EXCLUDED.price_band
        """
    )

    upsert_dish_sql = text(
        """
        INSERT INTO dishes (
            id, restaurant_id, name, base_name, veg_type,
            jain_friendly, spice_level, allergens, price, prep_minutes, rating
        )
        VALUES (
            :id, :restaurant_id, :name, :base_name, :veg_type,
            :jain_friendly, :spice_level, :allergens, :price, :prep_minutes, :rating
        )
        ON CONFLICT (id) DO UPDATE SET
            restaurant_id = EXCLUDED.restaurant_id,
            name          = EXCLUDED.name,
            base_name     = EXCLUDED.base_name,
            veg_type      = EXCLUDED.veg_type,
            jain_friendly = EXCLUDED.jain_friendly,
            spice_level   = EXCLUDED.spice_level,
            allergens     = EXCLUDED.allergens,
            price         = EXCLUDED.price,
            prep_minutes  = EXCLUDED.prep_minutes,
            rating        = EXCLUDED.rating
        """
    ).bindparams(bindparam("allergens", type_=ARRAY(Text())))

    restaurant_rows = [asdict(r) for r in dataset.restaurants]
    dish_rows = [asdict(d) for d in dataset.dishes]

    try:
        with engine.begin() as conn:
            conn.execute(upsert_restaurant_sql, restaurant_rows)
            conn.execute(upsert_dish_sql, dish_rows)
    finally:
        engine.dispose()

    return {
        "restaurants_upserted": len(restaurant_rows),
        "dishes_upserted": len(dish_rows),
    }


def _print_report(report: dict[str, Any]) -> None:
    print(json.dumps(report, indent=2, sort_keys=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate and optionally import Twiggy Genie dataset v1 (JSON)."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate dataset JSON files without touching any database (default).",
    )
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate dataset and print import plan without writing to any database.",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Validate and atomically upsert restaurants and dishes into PostgreSQL.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Path to dataset directory containing restaurants.json, dishes.json, intents.json.",
    )
    parser.add_argument(
        "--target",
        choices=tuple(TARGET_PROFILES),
        default="validation",
        help="Database target profile (default: validation).",
    )
    parser.add_argument(
        "--confirm-target",
        type=str,
        default=None,
        help=(
            "Explicit confirmation matching the selected target profile for "
            "non-interactive --apply."
        ),
    )
    return parser


def _build_dry_run_target_summary(
    raw_url: str,
    target: dict[str, Any] | None,
    target_profile: str = "validation",
) -> dict[str, Any]:
    """Build redacted dry-run target summary with explicit safety warnings."""
    markers = collect_environment_metadata()
    env_markers = markers["env_markers"]
    branch_markers = markers["branch_markers"]
    if not raw_url or target is None:
        warnings = [
            "DATABASE_URL is not configured; target hostname and database name could not be checked.",
        ]
        if env_markers["APP_ENV"] is None:
            warnings.append(f"APP_ENV is missing (expected {ALLOWED_APP_ENV!r}).")
        if branch_markers["NEON_BRANCH"] is None:
            warnings.append(
                f"NEON_BRANCH is missing (expected {TARGET_PROFILES[target_profile]['branch']!r})."
            )
        if not _clean_env_value(os.getenv("NEON_BRANCH_ID")):
            warnings.append(
                f"NEON_BRANCH_ID is missing (expected {TARGET_PROFILES[target_profile]['branch_id']!r})."
            )
        if not _clean_env_value(os.getenv("NEON_PROJECT_ID")):
            warnings.append(
                f"NEON_PROJECT_ID is missing (expected {TARGET_PROFILES[target_profile]['project_id']!r})."
            )
        warnings.append(
            "Environment metadata alone does not independently prove the actual database target."
        )
        return {
            "project_id": _clean_env_value(os.getenv("NEON_PROJECT_ID")) or "missing",
            "branch": branch_markers["NEON_BRANCH"] or "missing",
            "branch_id": _clean_env_value(os.getenv("NEON_BRANCH_ID")) or "missing",
            "database": "missing (DATABASE_URL not configured)",
            "hostname": "missing (DATABASE_URL not configured)",
            "app_env": env_markers["APP_ENV"] or "missing",
            "env_markers": env_markers,
            "branch_markers": branch_markers,
            "safety_check_passed": False,
            "warnings": warnings,
        }

    issues = validate_target_safety(target, target_profile)
    warnings = list(issues)
    warnings.append(
        "Environment metadata alone does not independently prove the actual database target; "
        "--apply also enforces the allowlisted hostname."
    )
    return {
        "project_id": target["project_id"],
        "branch": target["branch"],
        "branch_id": target["branch_id"],
        "database": target["database"],
        "hostname": target["hostname"],
        "port": target["port"],
        "redacted_url": target["redacted_url"],
        "app_env": target["app_env"],
        "env_markers": target["env_markers"],
        "branch_markers": target["branch_markers"],
        "pg_env_overrides": target["pg_env_overrides"],
        "query_param_keys": target["query_param_keys"],
        "host_allowlisted": target["hostname"].lower()
        == str(TARGET_PROFILES[target_profile]["hostname"]).lower(),
        "port_allowlisted": target["effective_port"]
        == TARGET_PROFILES[target_profile]["port"],
        "database_allowlisted": target["database"]
        == TARGET_PROFILES[target_profile]["database"],
        "safety_check_passed": len(issues) == 0,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    mode = "validate-only"
    if args.dry_run:
        mode = "dry-run"
    elif args.apply:
        mode = "apply"

    try:
        dataset = validate_dataset(args.data_dir)
    except DatasetValidationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if mode == "validate-only":
        print("VALIDATION PASSED (no database connection made).")
        _print_report(dataset.report)
        return 0

    _load_local_env()
    raw_url = os.getenv("DATABASE_URL", "")
    target: dict[str, Any] | None = None
    if raw_url:
        try:
            target = describe_database_target(raw_url)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if mode == "dry-run":
        restaurant_count = len(dataset.restaurants)
        dish_count = len(dataset.dishes)
        target_summary = _build_dry_run_target_summary(raw_url, target, args.target)
        plan = {
            "mode": "dry-run",
            "database_writes": 0,
            "notice": (
                "No database writes occurred. Environment metadata alone does not "
                "independently prove the actual database target."
            ),
            "target": target_summary,
            "planned_operations": {
                "restaurant_count": restaurant_count,
                "dish_count": dish_count,
                "total_upsert_operations": restaurant_count + dish_count,
                "operations": [
                    {
                        "order": 1,
                        "table": "restaurants",
                        "action": "INSERT/UPDATE (ON CONFLICT (id) DO UPDATE)",
                        "row_count": restaurant_count,
                    },
                    {
                        "order": 2,
                        "table": "dishes",
                        "action": "INSERT/UPDATE (ON CONFLICT (id) DO UPDATE)",
                        "row_count": dish_count,
                    },
                ],
            },
            "intents_imported": False,
            "validation": dataset.report,
        }
        print("DRY RUN PASSED — no database writes occurred.")
        if not target_summary["safety_check_passed"]:
            print(
                "WARNING: Target branch configuration is missing, incomplete, or unsafe for --apply.",
                file=sys.stderr,
            )
        _print_report(plan)
        return 0

    # mode == "apply"
    if not raw_url or target is None:
        print(
            "ERROR: DATABASE_URL is not set in the environment or local .env file.",
            file=sys.stderr,
        )
        return 1

    try:
        from sqlalchemy.exc import SQLAlchemyError
    except ImportError:
        SQLAlchemyError = RuntimeError

    try:
        _, validated_target = validate_and_prepare_connection_url(raw_url, args.target)
        print("TARGET DATABASE (redacted, passed fail-closed checks):")
        _print_report(
            {
                "project_id": validated_target["project_id"],
                "branch": validated_target["branch"],
                "branch_id": validated_target["branch_id"],
                "database": validated_target["database"],
                "hostname": validated_target["hostname"],
                "port": validated_target["port"],
                "app_env": validated_target["app_env"],
                "redacted_url": validated_target["redacted_url"],
            }
        )
        _confirm_write(validated_target, args.confirm_target, args.target)
        result = import_to_database(dataset, raw_url, args.target)
    except SQLAlchemyError as exc:
        print(
            f"ERROR during database import: {type(exc).__name__} (transaction rolled back).",
            file=sys.stderr,
        )
        return 1
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR during import: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print("IMPORT COMPLETED ATOMICALLY.")
    _print_report(
        {
            "mode": "apply",
            "target": {
                "project_id": validated_target["project_id"],
                "branch": validated_target["branch"],
                "branch_id": validated_target["branch_id"],
                "database": validated_target["database"],
                "hostname": validated_target["hostname"],
                "port": validated_target["port"],
                "redacted_url": validated_target["redacted_url"],
            },
            "result": result,
            "intents_imported": False,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
