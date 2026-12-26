"""Canonical normalization utilities for Twiggy Genie.

All dietary, allergen, veg-type, and dish base-name rules live here so
the dataset importer, REST API, MCP server, and agent share one source
of truth.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

CANONICAL_DIETS: frozenset[str] = frozenset(
    {"veg", "jain", "eggetarian", "nonveg"}
)

CANONICAL_VEG_TYPES: frozenset[str] = frozenset(
    {"veg", "egg", "nonveg"}
)

CANONICAL_ALLERGENS: frozenset[str] = frozenset(
    {
        "dairy",
        "gluten",
        "soy",
        "peanut",
        "tree_nut",
        "egg",
        "shellfish",
    }
)

SUPPORTED_VARIANT_SUFFIXES: tuple[str, ...] = (
    "(Combo)",
    "(Large)",
    "(Regular)",
    "(Special)",
)

_DIET_ALIASES: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "v": "veg",
    "jain": "jain",
    "jain_friendly": "jain",
    "jain friendly": "jain",
    "jain-friendly": "jain",
    "eggetarian": "eggetarian",
    "eggitarian": "eggetarian",
    "egg": "eggetarian",
    "ovo": "eggetarian",
    "ovo vegetarian": "eggetarian",
    "ovo-vegetarian": "eggetarian",
    "ovo_vegetarian": "eggetarian",
    "nonveg": "nonveg",
    "non veg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non vegetarian": "nonveg",
    "non-vegetarian": "nonveg",
    "non_vegetarian": "nonveg",
}

_VEG_TYPE_ALIASES: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "egg": "egg",
    "eggetarian": "egg",
    "ovo": "egg",
    "nonveg": "nonveg",
    "non veg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non vegetarian": "nonveg",
    "non-vegetarian": "nonveg",
    "non_vegetarian": "nonveg",
}

_ALLERGEN_ALIASES: dict[str, str] = {
    "dairy": "dairy",
    "gluten": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree-nut": "tree_nut",
    "treenut": "tree_nut",
    "tree_nuts": "tree_nut",
    "tree nuts": "tree_nut",
    "tree-nuts": "tree_nut",
    "treenuts": "tree_nut",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "shell fish": "shellfish",
    "shell-fish": "shellfish",
}

_WHITESPACE_RE = re.compile(r"\s+")
_VARIANT_SUFFIX_RE = re.compile(r"[ \t]+(\((?:Combo|Large|Regular|Special)\))\Z")


class NormalizationError(ValueError):
    """Raised when an input value cannot be safely normalized."""


def _canonical_key(value: str) -> str:
    """Trim, collapse internal whitespace, and lowercase a raw string."""
    return _WHITESPACE_RE.sub(" ", value.strip()).lower()


def normalize_diet(value: object) -> str:
    """Normalize a user dietary preference into a canonical diet value.

    Canonical outputs: 'veg', 'jain', 'eggetarian', 'nonveg'.
    """
    if not isinstance(value, str):
        raise NormalizationError(
            f"Invalid diet value {value!r}: expected a non-empty string."
        )
    key = _canonical_key(value)
    if not key:
        raise NormalizationError(
            f"Invalid diet value {value!r}: value cannot be empty."
        )
    canonical = _DIET_ALIASES.get(key)
    if canonical is None:
        allowed = ", ".join(sorted(CANONICAL_DIETS))
        raise NormalizationError(
            f"Unknown diet value {value!r}. Allowed canonical values: {allowed}."
        )
    return canonical


def normalize_veg_type(value: object) -> str:
    """Normalize a dish veg_type into 'veg', 'egg', or 'nonveg'."""
    if not isinstance(value, str):
        raise NormalizationError(
            f"Invalid veg_type value {value!r}: expected a non-empty string."
        )
    key = _canonical_key(value)
    if not key:
        raise NormalizationError(
            f"Invalid veg_type value {value!r}: value cannot be empty."
        )
    canonical = _VEG_TYPE_ALIASES.get(key)
    if canonical is None:
        allowed = ", ".join(sorted(CANONICAL_VEG_TYPES))
        raise NormalizationError(
            f"Unknown veg_type value {value!r}. Allowed canonical values: {allowed}."
        )
    return canonical


def normalize_allergens(values: object) -> list[str]:
    """Normalize a collection of allergen labels to deduplicated canonical names.

    - None and empty collections return [].
    - Unknown, blank, or non-string entries raise NormalizationError showing
      the original value; unknown allergens are never silently discarded.
    - Bare strings and mappings are rejected to prevent accidental iteration.
    """
    if values is None:
        return []
    if isinstance(values, (str, bytes, dict)) or not isinstance(values, Iterable):
        raise NormalizationError(
            f"Invalid allergens value {values!r}: expected a list/iterable of strings or None."
        )

    normalized: set[str] = set()
    for raw_item in values:
        if not isinstance(raw_item, str):
            raise NormalizationError(
                f"Unknown allergen {raw_item!r}: expected a string."
            )
        key = _canonical_key(raw_item)
        if not key:
            raise NormalizationError(
                f"Unknown allergen {raw_item!r}: allergen value cannot be empty."
            )
        canonical = _ALLERGEN_ALIASES.get(key)
        if canonical is None:
            allowed = ", ".join(sorted(CANONICAL_ALLERGENS))
            raise NormalizationError(
                f"Unknown allergen {raw_item!r}. Allowed canonical values: {allowed}."
            )
        normalized.add(canonical)

    return sorted(normalized)


def detect_variant_suffix(name: str) -> str | None:
    """Return the exact supported trailing variant suffix, if present."""
    if not isinstance(name, str):
        raise NormalizationError(
            f"Invalid dish name {name!r}: expected a string."
        )
    match = _VARIANT_SUFFIX_RE.search(name)
    return match.group(1) if match else None


def build_base_name(name: str) -> str:
    """Strip only exact supported variant suffixes and preceding separator whitespace.

    Supported suffixes: (Combo), (Large), (Regular), (Special).
    All other text (including non-variant labels like '(Coastal)') is preserved.
    """
    if not isinstance(name, str):
        raise NormalizationError(
            f"Invalid dish name {name!r}: expected a non-empty string."
        )
    if not name.strip():
        raise NormalizationError(
            f"Invalid dish name {name!r}: name cannot be empty."
        )

    base = _VARIANT_SUFFIX_RE.sub("", name)
    if not base.strip():
        raise NormalizationError(
            f"Invalid dish name {name!r}: base name would be empty after stripping suffix."
        )
    return base
