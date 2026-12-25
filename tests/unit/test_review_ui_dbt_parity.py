"""Contract-parity tests guarding against validator drift between Review UI and dbt.

Verifies that UI validation constants stay in lockstep with:
- ``db/migrations/032_corrections_schema.sql`` CHECK constraints and table list
- ``dbt/models/staging/corrections/_corrections__models.yml`` accepted_values & metadata
- ``dbt/models/marts/core/_core__models.yml`` accepted_values
- ``dbt/macros/player_identity.sql`` domestic league list
- Local ``dbt/seeds/result_types.csv`` and ``dbt/seeds/round_codes.csv`` (when present)
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from tt_stats.core.config import project_root
from tt_stats.corrections.schema import CORRECTION_TABLES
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
_PLAYER_IDENTITY_MACRO = _ROOT / "dbt" / "macros" / "player_identity.sql"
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
