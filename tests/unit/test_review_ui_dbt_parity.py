"""Contract-parity tests guarding against validator drift between Review UI and dbt.

Verifies that UI validation constants stay in lockstep with:
- ``db/migrations/032_corrections_schema.sql`` CHECK constraints and table list
- ``dbt/models/staging/corrections/_corrections__models.yml`` accepted_values & metadata
- ``dbt/models/marts/core/_core__models.yml`` accepted_values
- ``dbt/macros/player_identity.sql`` domestic league list
- Local ``dbt/seeds/result_types.csv`` and ``dbt/seeds/round_codes.csv`` (when present)
"""

from __future__ import annotations

import ast
import csv
import re
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from tt_stats.core.config import project_root
from tt_stats.corrections.schema import CORRECTION_TABLES
from tt_stats.review_ui.data import FALLBACK_REVIEW_SOURCES
from tt_stats.review_ui.match_sponsor_actions import (
    DEFAULT_RESULT_CODES,
    EDITABLE_TABLES,
    LEAGUE_RESULT_CODES,
    MATCH_FORMAT_SPECS,
    VALID_DISCIPLINES,
    VALID_RESULT_CODES,
    VALID_ROUND_CODES,
    VALID_SCORING_RULES,
    VALID_SPONSOR_SOURCES,
)
from tt_stats.review_ui.profile_actions import VALID_GRIPS, VALID_HANDS, VALID_STYLES

_ROOT = project_root()
_MIGRATIONS_DIR = _ROOT / "db" / "migrations"
_MIGRATION_032 = _MIGRATIONS_DIR / "032_corrections_schema.sql"
_CORRECTIONS_YML = (
    _ROOT / "dbt" / "models" / "staging" / "corrections" / "_corrections__models.yml"
)
_CORE_MARTS_YML = _ROOT / "dbt" / "models" / "marts" / "core" / "_core__models.yml"
_DBT_PROJECT_YML = _ROOT / "dbt" / "dbt_project.yml"
_PLAYER_IDENTITY_MACRO = _ROOT / "dbt" / "macros" / "player_identity.sql"
_UNIFIED_MART_SOURCES_MACRO = _ROOT / "dbt" / "macros" / "unified_mart_sources.sql"
_RESULT_TYPES_CSV = _ROOT / "dbt" / "seeds" / "result_types.csv"
_ROUND_CODES_CSV = _ROOT / "dbt" / "seeds" / "round_codes.csv"


def _load_yaml_models(path: Path) -> dict[str, dict[str, Any]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    models = raw.get("models")
    assert isinstance(models, list)
    return {
        str(model["name"]): model
        for model in models
        if isinstance(model, dict) and "name" in model
    }


def _accepted_values(model: dict[str, Any], column_name: str) -> set[str]:
    for col in model.get("columns") or []:
        if col.get("name") != column_name:
            continue
        for test in col.get("data_tests") or []:
            if isinstance(test, dict) and "accepted_values" in test:
                cfg = test["accepted_values"]
                args = cfg.get("arguments", cfg)
                values = args.get("values")
                assert isinstance(values, list)
                return {str(v) for v in values}
    raise AssertionError(
        f"Missing accepted_values test for {model.get('name')}.{column_name}"
    )


def _extract_sql_in_list(sql_text: str, constraint_name: str) -> set[str]:
    header = re.search(
        rf"CONSTRAINT\s+{re.escape(constraint_name)}\s+CHECK\s*\(",
        sql_text,
        re.IGNORECASE,
    )
    assert header is not None, (
        f"Constraint {constraint_name} not found in migration 032"
    )
    start = header.end()
    depth = 1
    idx = start
    while idx < len(sql_text) and depth > 0:
        ch = sql_text[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        idx += 1
    assert depth == 0, f"Unbalanced parentheses in {constraint_name}"
    body = sql_text[start : idx - 1]
    in_match = re.search(r"IN\s*\((.*?)\)", body, re.DOTALL | re.IGNORECASE)
    assert in_match is not None, f"IN (...) clause missing in {constraint_name}"
    return set(re.findall(r"'([^']+)'", in_match.group(1)))


def test_editable_tables_match_schema_migration_and_dbt_metadata() -> None:
    migration_tables: set[str] = set()
    for mig in sorted(_MIGRATIONS_DIR.glob("*.sql")):
        sql_text = mig.read_text(encoding="utf-8")
        for name in re.findall(
            r"CREATE TABLE IF NOT EXISTS corrections\.([a-z_]+)", sql_text
        ):
            if name != "change_log":
                migration_tables.add(name)
    assert set(CORRECTION_TABLES) == migration_tables
    assert set(EDITABLE_TABLES) == migration_tables

    models = _load_yaml_models(_CORRECTIONS_YML)
    meta_tables = {
        str(m["meta"]["review_ui"]["table"])
        for m in models.values()
        if isinstance(m.get("meta"), dict)
        and isinstance(m["meta"].get("review_ui"), dict)
        and "table" in m["meta"]["review_ui"]
    }
    assert meta_tables == migration_tables


def test_profile_enums_match_dbt_and_migration() -> None:
    sql_text = _MIGRATION_032.read_text(encoding="utf-8")
    corr_models = _load_yaml_models(_CORRECTIONS_YML)
    core_models = _load_yaml_models(_CORE_MARTS_YML)

    for ui_vals, col, constraint in (
        (VALID_HANDS, "hand", "player_profile_hand_check"),
        (VALID_GRIPS, "grip", "player_profile_grip_check"),
        (VALID_STYLES, "style", "player_profile_style_check"),
    ):
        ui_set = set(ui_vals)
        assert ui_set == _accepted_values(corr_models["player_profile_overrides"], col)
        assert ui_set == _accepted_values(core_models["dim_players"], col)
        assert ui_set == _extract_sql_in_list(sql_text, constraint)


def test_match_format_and_sponsor_enums_match_dbt_and_migration() -> None:
    sql_text = _MIGRATION_032.read_text(encoding="utf-8")
    corr_models = _load_yaml_models(_CORRECTIONS_YML)
    fmt_model = corr_models["match_format_overrides"]

    assert set(VALID_DISCIPLINES) == _accepted_values(fmt_model, "discipline")
    assert set(VALID_DISCIPLINES) == _extract_sql_in_list(
        sql_text, "wtt_match_format_discipline_check"
    )

    assert set(MATCH_FORMAT_SPECS) == _accepted_values(fmt_model, "match_format")
    assert set(MATCH_FORMAT_SPECS) == _extract_sql_in_list(
        sql_text, "wtt_match_format_match_format_check"
    )

    assert set(VALID_SCORING_RULES) == _accepted_values(fmt_model, "scoring_rule")
    assert set(VALID_SCORING_RULES) == _extract_sql_in_list(
        sql_text, "wtt_match_format_scoring_rule_check"
    )

    assert set(VALID_SPONSOR_SOURCES) == _extract_sql_in_list(
        sql_text, "event_sponsor_source_check"
    )


def test_result_and_round_codes_match_migration_and_local_seeds() -> None:
    sql_text = _MIGRATION_032.read_text(encoding="utf-8")

    assert set(VALID_RESULT_CODES) == _extract_sql_in_list(
        sql_text, "league_match_score_result_code_check"
    )
    assert set(DEFAULT_RESULT_CODES) == _extract_sql_in_list(
        sql_text, "league_match_score_no_games_on_default_check"
    )
    assert set(LEAGUE_RESULT_CODES) <= set(VALID_RESULT_CODES)
    assert set(DEFAULT_RESULT_CODES) <= set(LEAGUE_RESULT_CODES)

    assert set(VALID_ROUND_CODES) == _extract_sql_in_list(
        sql_text, "wtt_match_format_round_code_check"
    )

    # Local seed CSVs are gitignored (CI uses empty stubs); verify when populated.
    if _RESULT_TYPES_CSV.exists():
        with _RESULT_TYPES_CSV.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if rows:
            csv_codes = {str(r["result_code"]).strip().upper() for r in rows}
            csv_defaults = {
                str(r["result_code"]).strip().upper()
                for r in rows
                if str(r.get("is_default_result", "")).strip().lower() == "true"
            }
            assert set(VALID_RESULT_CODES) == csv_codes
            assert set(DEFAULT_RESULT_CODES) == csv_defaults

    if _ROUND_CODES_CSV.exists():
        with _ROUND_CODES_CSV.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if rows:
            csv_rounds = {str(r["round_code"]).strip().upper() for r in rows}
            assert set(VALID_ROUND_CODES) == csv_rounds


def test_all_domestic_leagues_have_review_ui_score_override_metadata() -> None:
    macro_text = _PLAYER_IDENTITY_MACRO.read_text(encoding="utf-8")
    list_match = re.search(
        r"macro\s+player_identity_sources\(\).*?\[(.*?)\]",
        macro_text,
        re.DOTALL,
    )
    assert list_match is not None
    leagues = set(re.findall(r"'([a-z][a-z0-9_]*)'", list_match.group(1)))
    assert leagues

    corr_models = _load_yaml_models(_CORRECTIONS_YML)
    score_override_leagues = {
        str(m["meta"]["review_ui"]["source_system"])
        for m in corr_models.values()
        if isinstance(m.get("meta"), dict)
        and isinstance(m["meta"].get("review_ui"), dict)
        and m["meta"]["review_ui"].get("kind") == "score_overrides"
        and m["meta"]["review_ui"].get("table") == "league_match_score"
    }
    assert score_override_leagues == leagues

    # Every default_result_code_sql expression is evaluated by Review UI's
    # _fetch_staging_rubber against `staging_<league>.stg_<league>__rubbers AS r`
    # only (no `o` override alias), so it must never reference `o.`.
    for model_name, model in corr_models.items():
        for test in model.get("data_tests") or []:
            if not isinstance(test, dict) or "match_score_overrides_valid" not in test:
                continue
            cfg = test["match_score_overrides_valid"]
            args = cfg.get("arguments", cfg)
            drc = args.get("default_result_code_sql")
            if isinstance(drc, str):
                assert re.search(r"\bo\.", drc) is None, (
                    f"{model_name} default_result_code_sql must reference `r.*` "
                    f"only (found `o.` reference): {drc!r}"
                )


def _strip_sql_and_jinja_comments(sql_text: str) -> str:
    without_jinja = re.sub(r"\{#.*?#\}", "", sql_text, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", "", without_jinja)


def _extract_macro_string_list(sql_text: str, macro_name: str) -> list[str]:
    cleaned = _strip_sql_and_jinja_comments(sql_text)
    match = re.search(
        rf"macro\s+{re.escape(macro_name)}\(\).*?\[(.*?)\]",
        cleaned,
        re.DOTALL,
    )
    assert match is not None, f"Macro {macro_name}() list not found"
    return re.findall(r"'([a-z][a-z0-9_]*)'", match.group(1))


def _sources_exposing_column(
    sources: list[str], model_suffix: str, column_name: str
) -> set[str]:
    marts_dir = _ROOT / "dbt" / "models" / "marts"
    found: set[str] = set()
    pattern = re.compile(rf"\b{re.escape(column_name)}\b")
    for src in sources:
        model_path = marts_dir / src / f"{src}__{model_suffix}.sql"
        assert model_path.exists(), f"Missing source mart model: {model_path}"
        sql_body = _strip_sql_and_jinja_comments(model_path.read_text(encoding="utf-8"))
        if pattern.search(sql_body):
            found.add(src)
    return found


def test_unified_mart_source_macros_match_core_marts_and_dbt_project() -> None:
    identity_macro_text = _PLAYER_IDENTITY_MACRO.read_text(encoding="utf-8")
    domestic = _extract_macro_string_list(
        identity_macro_text,
        "player_identity_sources",
    )
    expected_sources = ["wtt", *domestic]
    assert len(expected_sources) == len(set(expected_sources))
    assert tuple(expected_sources) == FALLBACK_REVIEW_SOURCES

    specs_match = re.search(
        r"macro\s+player_identity_source_specs\(\)(.*?)endmacro",
        _strip_sql_and_jinja_comments(identity_macro_text),
        re.DOTALL,
    )
    assert specs_match is not None
    dict_match = re.search(
        r"set\s+specs\s*=\s*(\{.*\})\s*-?%\}",
        specs_match.group(1),
        re.DOTALL,
    )
    assert dict_match is not None
    specs = ast.literal_eval(dict_match.group(1))
    assert isinstance(specs, dict)
    assert list(specs.keys()) == domestic
    allowed_spec_keys = {
        "match_name",
        "name_ja",
        "dob",
        "birth_year",
        "country",
        "direct_wtt_id",
    }
    for src, spec in specs.items():
        assert isinstance(spec, dict), f"Spec for {src} must be a dict"
        unknown_keys = set(spec.keys()) - allowed_spec_keys
        assert not unknown_keys, f"Unknown spec keys for {src}: {unknown_keys}"
        assert spec.get("country", "ioc") in {"ioc", "iso3", "none"}, (
            f"Invalid country mode for {src}: {spec.get('country')!r}"
        )

    core_models = _load_yaml_models(_CORE_MARTS_YML)
    for model_name in ("dim_events", "dim_matches", "fct_senior_singles_matches"):
        assert set(expected_sources) == _accepted_values(
            core_models[model_name], "source_system"
        )

    unified_macro_text = _UNIFIED_MART_SOURCES_MACRO.read_text(encoding="utf-8")
    tier_b_set_only = set(
        _extract_macro_string_list(unified_macro_text, "mart_tier_b_set_only_sources")
    )
    event_excl = set(
        _extract_macro_string_list(unified_macro_text, "mart_event_exclusion_sources")
    )
    match_excl = set(
        _extract_macro_string_list(unified_macro_text, "mart_match_exclusion_sources")
    )
    cross_gender = set(
        _extract_macro_string_list(unified_macro_text, "mart_cross_gender_sources")
    )

    assert tier_b_set_only <= set(domestic)
    assert event_excl <= match_excl <= set(domestic)
    assert cross_gender <= set(domestic)

    marts_dir = _ROOT / "dbt" / "models" / "marts"
    missing_games_models = {
        src
        for src in expected_sources
        if not (marts_dir / src / f"{src}__fct_senior_singles_games.sql").exists()
    }
    assert tier_b_set_only == missing_games_models
    game_sources = [src for src in expected_sources if src not in tier_b_set_only]

    assert event_excl == _sources_exposing_column(
        expected_sources, "dim_events", "is_mart_excluded"
    )
    assert match_excl == _sources_exposing_column(
        expected_sources, "dim_matches", "is_mart_excluded"
    )
    assert match_excl == _sources_exposing_column(
        expected_sources, "fct_senior_singles_matches", "is_mart_excluded"
    )
    assert match_excl == _sources_exposing_column(
        expected_sources, "dim_players", "is_mart_excluded"
    )
    assert (match_excl - tier_b_set_only) == _sources_exposing_column(
        game_sources, "fct_senior_singles_games", "is_mart_excluded"
    )
    assert cross_gender == _sources_exposing_column(
        expected_sources, "dim_matches", "is_cross_gender"
    )

    dbt_project = yaml.safe_load(_DBT_PROJECT_YML.read_text(encoding="utf-8"))
    assert isinstance(dbt_project, dict)
    dbt_vars = dbt_project.get("vars") or {}
    active_event_families = {
        str(src)
        for src, vals in (dbt_vars.get("excluded_mart_event_families") or {}).items()
        if vals
    }
    active_round_stages = {
        str(src)
        for src, vals in (dbt_vars.get("excluded_mart_round_stages") or {}).items()
        if vals
    }
    assert active_event_families <= event_excl
    assert (active_event_families | active_round_stages) <= match_excl
