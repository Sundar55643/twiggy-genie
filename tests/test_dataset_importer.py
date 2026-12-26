"""Unit tests for normalization utilities and the Twiggy Genie dataset importer."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.domain.normalization import (
    CANONICAL_ALLERGENS,
    NormalizationError,
    build_base_name,
    normalize_allergens,
    normalize_diet,
    normalize_veg_type,
)
from scripts.import_dataset import (
    ALLOWED_APP_ENV,
    ALLOWED_DATABASE_NAME,
    ALLOWED_NEON_BRANCH,
    ALLOWED_NEON_BRANCH_ID,
    ALLOWED_NEON_PROJECT_ID,
    ALLOWED_PRODUCTION_BRANCH,
    ALLOWED_PRODUCTION_BRANCH_ID,
    ALLOWED_PRODUCTION_HOST,
    ALLOWED_VALIDATION_HOST,
    ALLOWED_VALIDATION_PORT,
    DEFAULT_DATA_DIR,
    REQUIRED_PRODUCTION_CONFIRMATION,
    REQUIRED_TARGET_CONFIRMATION,
    DatasetValidationError,
    TargetValidationError,
    _confirm_write,
    assert_safe_validation_target,
    describe_database_target,
    import_to_database,
    main,
    normalize_database_url,
    validate_and_prepare_connection_url,
    validate_dataset,
    validate_dishes,
    validate_intents,
    validate_restaurants,
    validate_target_safety,
)


def _sample_restaurant(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "id": "R001",
        "name": "Chaat Hub 1",
        "city": "Bengaluru",
        "cuisine": "South Indian",
        "description": "Untrusted text for testing.",
        "lat": 12.97,
        "lng": 77.59,
        "rating": 4.5,
        "open_hours": "10:00-23:00",
        "is_open": True,
        "price_band": 2,
    }
    row.update(overrides)
    return row


def _sample_dish(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "id": "D0001",
        "restaurant_id": "R001",
        "name": "Masala Dosa (Regular)",
        "veg_type": "veg",
        "jain_friendly": False,
        "spice_level": 0,
        "allergens": [],
        "price": 250,
        "prep_minutes": 15,
        "rating": 4.2,
    }
    row.update(overrides)
    return row


def _sample_intent(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "id": 1,
        "profile": {
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 500,
        },
        "text": "Order spicy veg food",
        "expect": {"diet_ok": True},
    }
    row.update(overrides)
    return row


# ---------------------------------------------------------------------------
# Diet and veg_type normalization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("veg", "veg"),
        (" VEG ", "veg"),
        ("Vegetarian", "veg"),
        ("jain", "jain"),
        ("Jain Friendly", "jain"),
        ("jain-friendly", "jain"),
        ("eggetarian", "eggetarian"),
        ("Egg", "eggetarian"),
        ("ovo-vegetarian", "eggetarian"),
        ("nonveg", "nonveg"),
        ("non-veg", "nonveg"),
        ("Non Veg", "nonveg"),
        ("non_vegetarian", "nonveg"),
    ],
)
def test_normalize_diet_supported_values_and_aliases(raw: str, expected: str) -> None:
    assert normalize_diet(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "vegan", "pescatarian", 123])
def test_normalize_diet_rejects_invalid_values(raw: object) -> None:
    with pytest.raises(NormalizationError):
        normalize_diet(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("veg", "veg"),
        ("vegetarian", "veg"),
        ("egg", "egg"),
        ("eggetarian", "egg"),
        ("nonveg", "nonveg"),
        ("non-veg", "nonveg"),
    ],
)
def test_normalize_veg_type(raw: str, expected: str) -> None:
    assert normalize_veg_type(raw) == expected


# ---------------------------------------------------------------------------
# Allergen normalization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("allergen", sorted(CANONICAL_ALLERGENS))
def test_normalize_all_seven_canonical_allergens(allergen: str) -> None:
    assert normalize_allergens([allergen]) == [allergen]


def test_normalize_peanuts_and_tree_nut() -> None:
    assert normalize_allergens(["Peanuts"]) == ["peanut"]
    assert normalize_allergens(["Tree nut"]) == ["tree_nut"]
    assert normalize_allergens(["  TREE   NUT  ", "peanuts"]) == ["peanut", "tree_nut"]


def test_normalize_allergens_empty_and_none_preserved() -> None:
    assert normalize_allergens([]) == []
    assert normalize_allergens(None) == []


def test_normalize_allergens_deduplicates_variants() -> None:
    assert normalize_allergens(["Peanuts", "peanut", "PEANUTS", "tree-nut", "Tree nut"]) == [
        "peanut",
        "tree_nut",
    ]


@pytest.mark.parametrize("bad_value", ["sesame", "mustard", "   "])
def test_normalize_allergens_rejects_unknown_with_original_value(bad_value: str) -> None:
    with pytest.raises(NormalizationError) as exc_info:
        normalize_allergens(["dairy", bad_value])
    assert bad_value in str(exc_info.value)


def test_normalize_allergens_rejects_bare_string_and_non_strings() -> None:
    with pytest.raises(NormalizationError):
        normalize_allergens("peanut")
    with pytest.raises(NormalizationError):
        normalize_allergens([123])


# ---------------------------------------------------------------------------
# Dish base_name suffix handling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("dish_name", "expected_base"),
    [
        ("Paneer Tikka (Combo)", "Paneer Tikka"),
        ("Paneer Tikka (Large)", "Paneer Tikka"),
        ("Masala Dosa (Regular)", "Masala Dosa"),
        ("Chicken Biryani (Special)", "Chicken Biryani"),
        ("Idli Sambar\t (Combo)", "Idli Sambar"),
    ],
)
def test_build_base_name_strips_supported_suffixes(
    dish_name: str, expected_base: str
) -> None:
    assert build_base_name(dish_name) == expected_base


@pytest.mark.parametrize(
    "dish_name",
    [
        "Mysore Masala Dosa",
        "Veg Thali (Coastal)",
        "Paneer Tikka (Mini)",
        "Paneer Tikka (combo)",
    ],
)
def test_build_base_name_preserves_non_supported_names(dish_name: str) -> None:
    assert build_base_name(dish_name) == dish_name


# ---------------------------------------------------------------------------
# Structural validation rules
# ---------------------------------------------------------------------------


def test_validate_dishes_preserves_exact_id_and_name() -> None:
    dishes, _, errors = validate_dishes(
        [_sample_dish(id="D0042", name="Veg Biryani (Special)")],
        {"R001"},
        strict_expected_counts=False,
    )
    assert errors == []
    assert dishes[0].id == "D0042"
    assert dishes[0].name == "Veg Biryani (Special)"
    assert dishes[0].base_name == "Veg Biryani"
    assert dishes[0].allergens == []


def test_validate_dishes_rejects_unknown_restaurant_reference() -> None:
    _, _, errors = validate_dishes(
        [_sample_dish(restaurant_id="R999")],
        {"R001"},
        strict_expected_counts=False,
    )
    assert any("unknown restaurant_id" in err for err in errors)


def test_validate_restaurants_and_dishes_reject_duplicate_ids() -> None:
    _, _, r_errors = validate_restaurants(
        [_sample_restaurant(id="R001"), _sample_restaurant(id="R001")],
        strict_expected_counts=False,
    )
    assert any("duplicate restaurant id" in err for err in r_errors)

    _, _, d_errors = validate_dishes(
        [_sample_dish(id="D0001"), _sample_dish(id="D0001")],
        {"R001"},
        strict_expected_counts=False,
    )
    assert any("duplicate dish id" in err for err in d_errors)


@pytest.mark.parametrize("bad_spice", [-1, 6, True, "3"])
def test_validate_dishes_rejects_invalid_spice_levels(bad_spice: object) -> None:
    _, _, errors = validate_dishes(
        [_sample_dish(spice_level=bad_spice)],
        {"R001"},
        strict_expected_counts=False,
    )
    assert any("spice_level" in err for err in errors)


def test_validate_dishes_accepts_spice_levels_zero_and_five() -> None:
    dishes, _, errors = validate_dishes(
        [
            _sample_dish(id="D0001", spice_level=0),
            _sample_dish(id="D0002", spice_level=5),
        ],
        {"R001"},
        strict_expected_counts=False,
    )
    assert errors == []
    assert [d.spice_level for d in dishes] == [0, 5]


def test_validate_missing_required_fields_rejected() -> None:
    bad_restaurant = _sample_restaurant()
    del bad_restaurant["cuisine"]
    _, _, r_errors = validate_restaurants([bad_restaurant], strict_expected_counts=False)
    assert any("missing required field" in err for err in r_errors)

    bad_dish = _sample_dish()
    del bad_dish["prep_minutes"]
    _, _, d_errors = validate_dishes([bad_dish], {"R001"}, strict_expected_counts=False)
    assert any("missing required field" in err for err in d_errors)

    bad_intent = _sample_intent()
    del bad_intent["expect"]
    _, i_errors = validate_intents([bad_intent], {"Bengaluru"}, strict_expected_counts=False)
    assert any("missing required field" in err for err in i_errors)


def test_validate_incorrect_record_counts_rejected() -> None:
    _, _, r_errors = validate_restaurants(
        [_sample_restaurant()], strict_expected_counts=True
    )
    assert any("expected 120" in err for err in r_errors)

    _, _, d_errors = validate_dishes(
        [_sample_dish()], {"R001"}, strict_expected_counts=True
    )
    assert any("expected 3000" in err for err in d_errors)

    _, i_errors = validate_intents(
        [_sample_intent()], {"Bengaluru"}, strict_expected_counts=True
    )
    assert any("expected 40" in err for err in i_errors)


# ---------------------------------------------------------------------------
# Full official v1 dataset validation (read-only)
# ---------------------------------------------------------------------------


def test_official_v1_dataset_passes_full_validation() -> None:
    dataset = validate_dataset(DEFAULT_DATA_DIR)
    r_report = dataset.report["restaurants"]
    d_report = dataset.report["dishes"]
    i_report = dataset.report["intents"]

    assert r_report["count"] == 120
    assert r_report["open_count"] == 111
    assert r_report["closed_count"] == 9
    assert len(r_report["city_counts"]) == 6
    assert all(count == 20 for count in r_report["city_counts"].values())

    assert d_report["count"] == 3000
    assert d_report["veg_type_counts"] == {"egg": 193, "nonveg": 775, "veg": 2032}
    assert d_report["empty_allergen_count"] == 875
    assert d_report["spice_level_counts"]["0"] == 430
    assert d_report["supported_suffix_counts"] == {
        "(Combo)": 609,
        "(Large)": 571,
        "(Regular)": 564,
        "(Special)": 560,
    }
    assert d_report["unstripped_trailing_parentheticals"] == {"(Coastal)": 14}

    assert i_report["count"] == 40
    assert i_report["imported_to_db"] is False


def test_missing_data_dir_raises_validation_error(tmp_path: Path) -> None:
    with pytest.raises(DatasetValidationError):
        validate_dataset(tmp_path)


# ---------------------------------------------------------------------------
# URL redaction and CLI safety checks
# ---------------------------------------------------------------------------


def test_database_url_normalization_and_redaction() -> None:
    secret_url = "postgresql://alice:super-secret-pw@ep-demo.neon.tech:5432/twiggy_dev"
    assert normalize_database_url(secret_url).startswith("postgresql+psycopg://")
    target = describe_database_target(secret_url)
    assert target["database"] == "twiggy_dev"
    assert target["host"] == "ep-demo.neon.tech"
    assert "super-secret-pw" not in str(target)
    assert "alice" not in str(target)


def test_cli_default_mode_validates_without_db(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main([])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "VALIDATION PASSED" in captured.out


# ---------------------------------------------------------------------------
# Fail-closed Neon branch protection & confirmation tests
# ---------------------------------------------------------------------------


_VALID_VALIDATION_URL = (
    f"postgresql://testuser:not-a-real-secret@{ALLOWED_VALIDATION_HOST}:5432/"
    f"{ALLOWED_DATABASE_NAME}?sslmode=require"
)


def _set_valid_validation_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure valid synthetic non-production validation metadata."""
    for key in (
        "ENVIRONMENT",
        "DB_BRANCH",
        "PG_BRANCH",
        "PGHOST",
        "PGHOSTADDR",
        "PGPORT",
        "PGDATABASE",
        "PGSERVICE",
        "PGSERVICEFILE",
        "PGOPTIONS",
        "PGSSLMODE",
        "PGCHANNELBINDING",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL", _VALID_VALIDATION_URL)
    monkeypatch.setenv("APP_ENV", ALLOWED_APP_ENV)
    monkeypatch.setenv("NEON_BRANCH", ALLOWED_NEON_BRANCH)
    monkeypatch.setenv("NEON_BRANCH_ID", ALLOWED_NEON_BRANCH_ID)
    monkeypatch.setenv("NEON_PROJECT_ID", ALLOWED_NEON_PROJECT_ID)


_VALID_PRODUCTION_URL = (
    f"postgresql://testuser:not-a-real-secret@{ALLOWED_PRODUCTION_HOST}:5432/"
    f"{ALLOWED_DATABASE_NAME}?sslmode=require"
)


def _set_valid_production_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_valid_validation_env(monkeypatch)
    monkeypatch.setenv("NEON_BRANCH", ALLOWED_PRODUCTION_BRANCH)
    monkeypatch.setenv("NEON_BRANCH_ID", ALLOWED_PRODUCTION_BRANCH_ID)


def test_valid_validation_target_passes_safety_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_validation_env(monkeypatch)
    target = describe_database_target(_VALID_VALIDATION_URL)
    assert validate_target_safety(target) == []
    assert_safe_validation_target(target)
    assert "not-a-real-secret" not in str(target)
    assert "testuser" not in str(target)


def test_exact_production_target_passes_safety_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_production_env(monkeypatch)
    target = describe_database_target(_VALID_PRODUCTION_URL)
    assert validate_target_safety(target, "production") == []
    assert validate_and_prepare_connection_url(_VALID_PRODUCTION_URL, "production")[0].host == ALLOWED_PRODUCTION_HOST


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("NEON_BRANCH", "schema-validation"),
        ("NEON_BRANCH_ID", "br-wrong-id"),
        ("NEON_PROJECT_ID", "wrong-project-id"),
    ],
)
def test_production_target_rejects_wrong_markers(
    monkeypatch: pytest.MonkeyPatch, field: str, value: str
) -> None:
    _set_valid_production_env(monkeypatch)
    monkeypatch.setenv(field, value)
    target = describe_database_target(_VALID_PRODUCTION_URL)
    assert validate_target_safety(target, "production")


@pytest.mark.parametrize(
    "bad_url",
    [
        f"postgresql://testuser:secret@ep-wrong.neon.tech:5432/{ALLOWED_DATABASE_NAME}?sslmode=require",
        f"postgresql://testuser:secret@{ALLOWED_PRODUCTION_HOST}:6543/{ALLOWED_DATABASE_NAME}?sslmode=require",
        f"postgresql://testuser:secret@{ALLOWED_PRODUCTION_HOST}:5432/other_db?sslmode=require",
        f"postgresql://testuser:secret@{ALLOWED_PRODUCTION_HOST}:5432/{ALLOWED_DATABASE_NAME}?sslmode=require&host=evil.neon.tech",
        f"postgresql://testuser:secret@{ALLOWED_PRODUCTION_HOST}:5432/{ALLOWED_DATABASE_NAME}?sslmode=require&sslmode=disable",
    ],
)
def test_production_target_rejects_url_overrides_before_connection(
    monkeypatch: pytest.MonkeyPatch, bad_url: str
) -> None:
    _set_valid_production_env(monkeypatch)
    target = describe_database_target(bad_url)
    assert validate_target_safety(target, "production")


@pytest.mark.parametrize("missing", ["NEON_BRANCH", "NEON_BRANCH_ID", "NEON_PROJECT_ID", "APP_ENV"])
def test_production_target_rejects_missing_required_markers(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    _set_valid_production_env(monkeypatch)
    monkeypatch.delenv(missing, raising=False)
    target = describe_database_target(_VALID_PRODUCTION_URL)
    assert validate_target_safety(target, "production")


def test_production_target_rejects_conflicting_branch_and_environment_markers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_production_env(monkeypatch)
    monkeypatch.setenv("DB_BRANCH", "schema-validation")
    target = describe_database_target(_VALID_PRODUCTION_URL)
    assert validate_target_safety(target, "production")
    monkeypatch.delenv("DB_BRANCH")
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert validate_target_safety(describe_database_target(_VALID_PRODUCTION_URL), "production")


@pytest.mark.parametrize("env_key", ["PGHOST", "PGPORT", "PGDATABASE", "PGSERVICE", "PGOPTIONS"])
def test_production_target_rejects_libpq_overrides(
    monkeypatch: pytest.MonkeyPatch, env_key: str
) -> None:
    _set_valid_production_env(monkeypatch)
    monkeypatch.setenv(env_key, "unexpected-value")
    target = describe_database_target(_VALID_PRODUCTION_URL)
    assert validate_target_safety(target, "production")


def test_production_confirmation_is_profile_specific(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_production_env(monkeypatch)
    target = describe_database_target(_VALID_PRODUCTION_URL)
    _confirm_write(target, REQUIRED_PRODUCTION_CONFIRMATION, "production")
    with pytest.raises(RuntimeError):
        _confirm_write(target, REQUIRED_TARGET_CONFIRMATION, "production")
    with pytest.raises(RuntimeError):
        _confirm_write(target, REQUIRED_PRODUCTION_CONFIRMATION, "validation")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(RuntimeError):
        _confirm_write(target, None, "production")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt: REQUIRED_PRODUCTION_CONFIRMATION)
    _confirm_write(target, None, "production")


@pytest.mark.parametrize(
    "argv", [["--target", "production"], ["--target", "production", "--dry-run"]]
)
def test_production_target_selection_and_dry_run_never_import(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
) -> None:
    _set_valid_production_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", _VALID_PRODUCTION_URL)
    monkeypatch.setattr("scripts.import_dataset._load_local_env", lambda: None)
    called = False

    def _fail_if_called(*args: object, **kwargs: object) -> dict[str, int]:
        nonlocal called
        called = True
        raise AssertionError("production target selection must not import")

    monkeypatch.setattr("scripts.import_dataset.import_to_database", _fail_if_called)
    assert main(argv) == 0
    assert called is False
    output = capsys.readouterr().out
    if "--dry-run" in argv:
        assert '"database_writes": 0' in output


def test_production_apply_without_confirmation_never_imports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_production_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", _VALID_PRODUCTION_URL)
    monkeypatch.setattr("scripts.import_dataset._load_local_env", lambda: None)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    called = False

    def _fail_if_called(*args: object, **kwargs: object) -> dict[str, int]:
        nonlocal called
        called = True
        raise AssertionError("missing production confirmation must block import")

    monkeypatch.setattr("scripts.import_dataset.import_to_database", _fail_if_called)
    assert main(["--target", "production", "--apply"]) == 1
    assert called is False


def test_correct_confirm_target_passes_cli_and_interactive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_validation_env(monkeypatch)
    target = describe_database_target(_VALID_VALIDATION_URL)
    _confirm_write(target, REQUIRED_TARGET_CONFIRMATION)

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    captured_prompts: list[str] = []

    def _fake_input(prompt: str) -> str:
        captured_prompts.append(prompt)
        return REQUIRED_TARGET_CONFIRMATION

    monkeypatch.setattr("builtins.input", _fake_input)
    _confirm_write(target, None)
    assert len(captured_prompts) == 1
    for expected_piece in (
        ALLOWED_NEON_PROJECT_ID,
        ALLOWED_NEON_BRANCH,
        ALLOWED_NEON_BRANCH_ID,
        ALLOWED_DATABASE_NAME,
        ALLOWED_VALIDATION_HOST,
    ):
        assert expected_piece in captured_prompts[0]


@pytest.mark.parametrize(
    ("case_name", "env_updates", "url_override"),
    [
        ("missing_branch_metadata", {"NEON_BRANCH": None}, None),
        ("unspecified_branch", {"NEON_BRANCH": "unspecified"}, None),
        ("production_branch", {"NEON_BRANCH": "production"}, None),
        ("main_branch", {"NEON_BRANCH": "main"}, None),
        ("conflicting_env_prod", {"ENVIRONMENT": "production"}, None),
        ("conflicting_env_staging", {"ENVIRONMENT": "staging"}, None),
        ("conflicting_db_branch_prod", {"DB_BRANCH": "prod"}, None),
        ("conflicting_pg_branch_other", {"PG_BRANCH": "staging"}, None),
        ("wrong_branch_id", {"NEON_BRANCH_ID": "br-wrong-id"}, None),
        ("missing_branch_id", {"NEON_BRANCH_ID": None}, None),
        ("wrong_project_id", {"NEON_PROJECT_ID": "wrong-project-id"}, None),
        ("missing_project_id", {"NEON_PROJECT_ID": None}, None),
        ("missing_app_env", {"APP_ENV": None}, None),
        ("wrong_app_env", {"APP_ENV": "production"}, None),
        (
            "wrong_hostname",
            {},
            f"postgresql://testuser:secret@ep-other-host.neon.tech:5432/{ALLOWED_DATABASE_NAME}",
        ),
        (
            "wrong_database",
            {},
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/other_db",
        ),
    ],
)
def test_apply_blocked_and_never_writes_on_unsafe_target(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case_name: str,
    env_updates: dict[str, str | None],
    url_override: str | None,
) -> None:
    _set_valid_validation_env(monkeypatch)
    # Prevent reading developer's local .env during isolated safety tests.
    monkeypatch.setattr("scripts.import_dataset._load_local_env", lambda: None)

    for key, value in env_updates.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    if url_override is not None:
        monkeypatch.setenv("DATABASE_URL", url_override)

    import_called = False

    def _fail_if_called(*args: object, **kwargs: object) -> dict[str, int]:
        nonlocal import_called
        import_called = True
        raise AssertionError(f"import_to_database must not be called ({case_name})")

    monkeypatch.setattr("scripts.import_dataset.import_to_database", _fail_if_called)

    exit_code = main(["--apply", "--confirm-target", REQUIRED_TARGET_CONFIRMATION])
    assert exit_code == 1, f"Expected --apply to be blocked for {case_name}"
    assert import_called is False
    stderr = capsys.readouterr().err
    assert "ERROR" in stderr


@pytest.mark.parametrize(
    "bad_confirm",
    [None, "", "neondb", "production/neondb", "schema-validation/other"],
)
def test_apply_blocked_on_incorrect_or_missing_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    bad_confirm: str | None,
) -> None:
    _set_valid_validation_env(monkeypatch)
    monkeypatch.setattr("scripts.import_dataset._load_local_env", lambda: None)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)

    called = False

    def _fail_if_called(*args: object, **kwargs: object) -> dict[str, int]:
        nonlocal called
        called = True
        raise AssertionError("import_to_database must not be called on bad confirmation")

    monkeypatch.setattr("scripts.import_dataset.import_to_database", _fail_if_called)

    argv = ["--apply"]
    if bad_confirm is not None:
        argv.extend(["--confirm-target", bad_confirm])
    assert main(argv) == 1
    assert called is False


def test_direct_import_to_database_blocks_unsafe_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_validation_env(monkeypatch)
    monkeypatch.setenv("NEON_BRANCH", "production")
    dataset = validate_dataset(DEFAULT_DATA_DIR)
    with pytest.raises(TargetValidationError):
        import_to_database(dataset, _VALID_VALIDATION_URL)


def test_dry_run_reports_warnings_when_branch_config_missing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("scripts.import_dataset._load_local_env", lambda: None)
    for key in (
        "DATABASE_URL",
        "APP_ENV",
        "ENVIRONMENT",
        "NEON_BRANCH",
        "DB_BRANCH",
        "PG_BRANCH",
        "NEON_BRANCH_ID",
        "NEON_PROJECT_ID",
    ):
        monkeypatch.delenv(key, raising=False)

    assert main(["--dry-run"]) == 0
    captured = capsys.readouterr()
    assert "no database writes occurred" in captured.out
    assert "WARNING:" in captured.err
    assert '"restaurant_count": 120' in captured.out
    assert '"dish_count": 3000' in captured.out
    assert '"total_upsert_operations": 3120' in captured.out
    assert '"database_writes": 0' in captured.out
    assert '"safety_check_passed": false' in captured.out


# ---------------------------------------------------------------------------
# Adversarial URL query-parameter & libpq environment override tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case_name", "bad_url"),
    [
        (
            "query_host_override",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?host=evil.neon.tech",
        ),
        (
            "query_hostaddr_override",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?hostaddr=127.0.0.1",
        ),
        (
            "query_dbname_override",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?dbname=production_db",
        ),
        (
            "query_database_override",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?database=production_db",
        ),
        (
            "query_port_override",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?port=6543",
        ),
        (
            "query_service_override",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?service=prod_service",
        ),
        (
            "query_servicefile_override",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?servicefile=/tmp/pg_service.conf",
        ),
        (
            "query_options_search_path_override",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?options=-csearch_path=evil_schema",
        ),
        (
            "incorrect_authority_port",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:6543/{ALLOWED_DATABASE_NAME}?sslmode=require",
        ),
        (
            "duplicate_sslmode_query_param",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?sslmode=require&sslmode=disable",
        ),
        (
            "disallowed_sslmode_disable",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?sslmode=disable",
        ),
        (
            "missing_sslmode",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}",
        ),
        (
            "disallowed_sslmode_allow",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?sslmode=allow",
        ),
        (
            "disallowed_sslmode_prefer",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?sslmode=prefer",
        ),
        (
            "fragment_injection",
            f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/{ALLOWED_DATABASE_NAME}?sslmode=require#override",
        ),
    ],
)
def test_url_override_attacks_blocked_before_engine_creation(
    monkeypatch: pytest.MonkeyPatch,
    case_name: str,
    bad_url: str,
) -> None:
    _set_valid_validation_env(monkeypatch)
    monkeypatch.setattr("scripts.import_dataset._load_local_env", lambda: None)
    monkeypatch.setenv("DATABASE_URL", bad_url)

    engine_created = False

    def _fail_create_engine(*args: object, **kwargs: object) -> object:
        nonlocal engine_created
        engine_created = True
        raise AssertionError(f"create_engine must not be called ({case_name})")

    monkeypatch.setattr("sqlalchemy.create_engine", _fail_create_engine)

    # CLI blocks without creating any engine.
    assert main(["--apply", "--confirm-target", REQUIRED_TARGET_CONFIRMATION]) == 1
    assert engine_created is False

    # Direct import_to_database() call also blocks without creating any engine.
    dataset = validate_dataset(DEFAULT_DATA_DIR)
    with pytest.raises(TargetValidationError):
        import_to_database(dataset, bad_url)
    assert engine_created is False


@pytest.mark.parametrize(
    ("env_key", "env_val"),
    [
        ("PGHOST", "evil.neon.tech"),
        ("PGHOSTADDR", "127.0.0.1"),
        ("PGPORT", "6543"),
        ("PGDATABASE", "production_db"),
        ("PGSERVICE", "prod_service"),
        ("PGSERVICEFILE", "/tmp/pg_service.conf"),
        ("PGOPTIONS", "-csearch_path=evil_schema"),
        ("PGSSLMODE", "disable"),
        ("PGSSLMODE", "prefer"),
        ("PGCHANNELBINDING", "disable"),
        ("PGCHANNELBINDING", "prefer"),
    ],
)
def test_libpq_env_overrides_blocked_before_engine_creation(
    monkeypatch: pytest.MonkeyPatch,
    env_key: str,
    env_val: str,
) -> None:
    _set_valid_validation_env(monkeypatch)
    monkeypatch.setattr("scripts.import_dataset._load_local_env", lambda: None)
    monkeypatch.setenv(env_key, env_val)

    engine_created = False

    def _fail_create_engine(*args: object, **kwargs: object) -> object:
        nonlocal engine_created
        engine_created = True
        raise AssertionError(f"create_engine must not be called with {env_key} set")

    monkeypatch.setattr("sqlalchemy.create_engine", _fail_create_engine)

    assert main(["--apply", "--confirm-target", REQUIRED_TARGET_CONFIRMATION]) == 1
    assert engine_created is False

    dataset = validate_dataset(DEFAULT_DATA_DIR)
    with pytest.raises(TargetValidationError):
        import_to_database(dataset, _VALID_VALIDATION_URL)
    assert engine_created is False


@pytest.mark.parametrize(
    "query_string",
    [
        "sslmode=require",
        "sslmode=verify-ca",
        "sslmode=verify-full",
        "sslmode=require&channel_binding=require",
        "sslmode=verify-ca&channel_binding=require",
        "sslmode=verify-full&channel_binding=require",
    ],
)
def test_valid_neon_urls_with_allowlisted_tls_params_pass(
    monkeypatch: pytest.MonkeyPatch,
    query_string: str,
) -> None:
    _set_valid_validation_env(monkeypatch)
    suffix = f"?{query_string}" if query_string else ""
    url = f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}/{ALLOWED_DATABASE_NAME}{suffix}"
    sa_url, target = validate_and_prepare_connection_url(url)
    assert sa_url.host == ALLOWED_VALIDATION_HOST
    assert sa_url.database == ALLOWED_DATABASE_NAME
    assert target["effective_port"] == ALLOWED_VALIDATION_PORT
    assert target["host_allowlisted"] is True
    assert target["port_allowlisted"] is True
    assert target["database_allowlisted"] is True
    assert "secret" not in str(target)


def test_import_passes_exact_validated_url_object_to_create_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_validation_env(monkeypatch)
    url = (
        f"postgresql://testuser:secret@{ALLOWED_VALIDATION_HOST}:5432/"
        f"{ALLOWED_DATABASE_NAME}?sslmode=require&channel_binding=require"
    )
    validated_url, _ = validate_and_prepare_connection_url(url)
    captured_args: list[object] = []

    class _DummyConn:
        def execute(self, *args: object, **kwargs: object) -> None:
            return None

    class _DummyCtx:
        def __enter__(self) -> _DummyConn:
            return _DummyConn()

        def __exit__(self, *args: object) -> bool:
            return False

    class _DummyEngine:
        def begin(self) -> _DummyCtx:
            return _DummyCtx()

        def dispose(self) -> None:
            return None

    def _capture_create_engine(engine_url: object, **kwargs: object) -> _DummyEngine:
        captured_args.append(engine_url)
        return _DummyEngine()

    monkeypatch.setattr("sqlalchemy.create_engine", _capture_create_engine)

    dataset = validate_dataset(DEFAULT_DATA_DIR)
    result = import_to_database(dataset, url)
    assert result == {"restaurants_upserted": 120, "dishes_upserted": 3000}
    assert len(captured_args) == 1
    passed_url = captured_args[0]
    from sqlalchemy.engine import URL

    assert isinstance(passed_url, URL)
    assert passed_url == validated_url
    assert passed_url.host == ALLOWED_VALIDATION_HOST
    assert passed_url.port == ALLOWED_VALIDATION_PORT
    assert passed_url.database == ALLOWED_DATABASE_NAME


# ---------------------------------------------------------------------------
# Optional DB integration test (runs only when TEST_DATABASE_URL is set)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason=(
        "TEST_DATABASE_URL is not configured; skipping live PostgreSQL import and "
        "idempotency verification test."
    ),
)
def test_idempotent_import_integration() -> None:
    from sqlalchemy import create_engine, text

    test_url = os.environ["TEST_DATABASE_URL"]
    validated_url, _ = validate_and_prepare_connection_url(test_url)

    dataset = validate_dataset(DEFAULT_DATA_DIR)

    # First import (commits atomically)
    first_result = import_to_database(dataset, test_url)
    assert first_result == {"restaurants_upserted": 120, "dishes_upserted": 3000}

    # Independent connection verifies actual persisted counts after first import
    verify_engine_1 = create_engine(validated_url, future=True, pool_pre_ping=True)
    try:
        with verify_engine_1.connect() as conn:
            restaurant_count_1 = conn.execute(
                text("SELECT COUNT(*) FROM restaurants;")
            ).scalar_one()
            dish_count_1 = conn.execute(
                text("SELECT COUNT(*) FROM dishes;")
            ).scalar_one()
    finally:
        verify_engine_1.dispose()

    assert restaurant_count_1 == 120
    assert dish_count_1 == 3000

    # Second import — idempotency verification (commits atomically)
    second_result = import_to_database(dataset, test_url)
    assert second_result == {"restaurants_upserted": 120, "dishes_upserted": 3000}

    # Second independent connection verifies counts and data invariants
    verify_engine_2 = create_engine(validated_url, future=True, pool_pre_ping=True)
    try:
        with verify_engine_2.connect() as conn:
            restaurant_count_2 = conn.execute(
                text("SELECT COUNT(*) FROM restaurants;")
            ).scalar_one()
            dish_count_2 = conn.execute(
                text("SELECT COUNT(*) FROM dishes;")
            ).scalar_one()
            unique_restaurant_ids = conn.execute(
                text("SELECT COUNT(DISTINCT id) FROM restaurants;")
            ).scalar_one()
            unique_dish_ids = conn.execute(
                text("SELECT COUNT(DISTINCT id) FROM dishes;")
            ).scalar_one()
            orphan_dish_count = conn.execute(
                text(
                    "SELECT COUNT(*) FROM dishes d "
                    "LEFT JOIN restaurants r ON r.id = d.restaurant_id "
                    "WHERE r.id IS NULL;"
                )
            ).scalar_one()
            empty_allergen_count = conn.execute(
                text("SELECT COUNT(*) FROM dishes WHERE cardinality(allergens) = 0;")
            ).scalar_one()
            invalid_allergen_count = conn.execute(
                text(
                    "SELECT COUNT(*) FROM dishes "
                    "WHERE NOT (allergens <@ ARRAY["
                    "'dairy', 'gluten', 'soy', 'peanut', 'tree_nut', 'egg', 'shellfish'"
                    "]::TEXT[]);"
                )
            ).scalar_one()
            blank_base_name_count = conn.execute(
                text("SELECT COUNT(*) FROM dishes WHERE LENGTH(BTRIM(base_name)) = 0;")
            ).scalar_one()
            db_restaurant_ids = {
                row[0] for row in conn.execute(text("SELECT id FROM restaurants;"))
            }
            db_dishes = {
                row[0]: (row[1], row[2])
                for row in conn.execute(text("SELECT id, name, base_name FROM dishes;"))
            }
    finally:
        verify_engine_2.dispose()

    assert restaurant_count_2 == 120
    assert dish_count_2 == 3000
    assert unique_restaurant_ids == 120
    assert unique_dish_ids == 3000
    assert orphan_dish_count == 0
    assert empty_allergen_count == 875
    assert invalid_allergen_count == 0
    assert blank_base_name_count == 0
    assert db_restaurant_ids == {r.id for r in dataset.restaurants}
    assert db_dishes == {d.id: (d.name, d.base_name) for d in dataset.dishes}
