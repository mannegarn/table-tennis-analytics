"""Read-only warehouse, dbt metadata, and corrections queries for the Review UI.

Every warehouse query executes inside ``SET TRANSACTION READ ONLY`` with a
strict ``statement_timeout`` and parameterized bindings. Exact birth dates are
returned only for local localhost rendering and are never logged or written into
change-log summaries.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.profile_keys import _discover_id_map_tables
from tt_stats.corrections.repository import list_corrections
from tt_stats.corrections.schema import (
    CORRECTION_TABLES,
    DEFAULT_SNAPSHOT_PATH,
    TABLE_SPECS,
)
from tt_stats.health_report import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_RUN_RESULTS_PATH,
    DbtResultItem,
    DbtRunSummary,
    FailedFetch,
    LiveMatch,
    _clean_readonly_select,
    _fetch_active_failures,
    _fetch_live_matches,
    _is_sensitive_column,
    load_dbt_manifest_info,
    load_dbt_run_results,
)
from tt_stats.players.identity_review import (
    WarningQuerySpec,
    _build_cross_league_review_row,
    _build_intra_league_review_row,
    _build_override_ref_sets,
    _build_wtt_review_row,
    _classify_override_row,
    _fetch_league_player_enrichment,
    _read_overrides_from_db,
    load_identity_warning_queries,
)

logger = get_logger(__name__)

_READONLY_TIMEOUT_MS = "15000ms"
_SEARCH_TIMEOUT_MS = "10000ms"
_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_LEAGUE_OVERRIDE_RE = re.compile(r"ref\(['\"]([a-z0-9_]+)_match_score_overrides['\"]\)")
_INT_SENIOR_SINGLES_RE = re.compile(r"ref\(['\"]int_([a-z0-9_]+)_senior_singles['\"]\)")
_INT_SENIOR_SINGLES_GAMES_RE = re.compile(
    r"ref\(['\"]int_([a-z0-9_]+)_senior_singles_games['\"]\)"
)

# The same words name each kind of fix on every page and in every message.
TABLE_LABELS: dict[str, str] = {
    "player_identity": "Player link",
    "player_profile": "Player details",
    "event_sponsor": "Sponsor",
    "league_match_score": "League score",
    "wtt_match_score": "WTT score",
    "wtt_match_format": "WTT format",
    "wtt_match_player": "WTT match player",
    "wtt_deduced_match": "WTT deduced match",
    "wtt_player_alias": "WTT player merge",
    "dismissal": "Dismissed warning",
    "snapshot": "Backup",
}

# change_log.action values in plain words. The stored values stay the same.
LOG_ACTION_LABELS: dict[str, str] = {
    "insert": "Saved",
    "update": "Edited",
    "revert": "Undone",
    "reactivate": "Redone",
    "promote": "Moved to ITTF ID",
    "delete": "Deleted",
    "restore": "Restored from backup",
}


def table_label(table_name: str) -> str:
    """Return the plain name for a corrections table, for pages and messages."""
    return TABLE_LABELS.get(table_name, table_name)


# Short words kept in capitals when a column name is turned into words.
_FIELD_WORD_CAPS: dict[str, str] = {
    "id": "ID",
    "ittf": "ITTF",
    "wtt": "WTT",
    "dob": "DOB",
    "sk": "SK",
}


def field_label(column: str) -> str:
    """Turn a column name into words: ``target_ittf_id`` -> ``Target ITTF ID``.

    Used for score check columns and History changes, so new dbt checks and
    new correction columns get readable names with no extra code.
    """
    words = [w for w in column.strip().split("_") if w]
    if not words:
        return column
    out = [_FIELD_WORD_CAPS.get(w.lower(), w.lower()) for w in words]
    first = out[0]
    out[0] = first if first.isupper() else first[:1].upper() + first[1:]
    return " ".join(out)


_SOURCE_LABELS: dict[str, str] = {
    "wtt": "WTT",
    "ittf": "ITTF",
    "ttbl": "TTBL",
    "ttbl_damen": "TTBL Damen",
    "tleague": "T.League",
    "ettu": "ETTU",
    "pl_superliga": "PL Superliga",
    "mltt": "MLTT",
    "jtta": "JTTA",
    "uk": "UK",
    "china": "China",
    "sweden": "Sweden",
    "results_ittf": "ITTF Results",
    "utt": "UTT",
    "ukraine": "Ukraine",
    "russia": "Russia",
    "korea": "Korea",
    "spain": "Spain",
    "multisport": "Multi-Sport & Euro Majors",
    "germany_dm": "Germany DM",
    "usa": "USA",
}


def format_source_label(source_system: str) -> str:
    """Return a readable display label for any known or future source system."""
    key = source_system.strip().lower()
    if key in _SOURCE_LABELS:
        return _SOURCE_LABELS[key]
    return key.replace("_", " ").upper()


def _parse_iso_date(raw: str) -> date | None:
    text = raw.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _parse_birth_year(raw: str) -> int | None:
    text = raw.strip()
    if not text:
        return None
    if len(text) == 4 and text.isascii() and text.isdigit():
        year = int(text)
        return year if 1900 <= year <= 2100 else None
    parsed = _parse_iso_date(text)
    return parsed.year if parsed is not None else None


def _dob_diff_label(src_dob: str, tgt_dob: str) -> str:
    d1 = _parse_iso_date(src_dob)
    d2 = _parse_iso_date(tgt_dob)
    if d1 is not None and d2 is not None:
        if d1.month == d2.month and d1.day == d2.day and d1.year != d2.year:
            years = abs(d1.year - d2.year)
            return f"Differs ({years} yr)"
        days = abs((d1 - d2).days)
        if days <= 31:
            return f"Differs ({days}d)"
    return "Differs"


def describe_identity_fields(
    row: Mapping[str, str],
) -> dict[str, tuple[str, str] | None]:
    """Return per-field ``(pill_tone, label)`` badges for an identity candidate row.

    Keys: ``name``, ``dob``, ``country``, and ``conflict`` (set only when all
    three fields match so the reviewer sees why dbt did not auto-match).
    """
    reason = (row.get("match_reason") or "").strip().lower()
    review_type = (row.get("review_type") or "").strip().lower()
    src_name = (row.get("source_name") or "").strip()
    tgt_name = (row.get("target_name") or "").strip()
    src_dob = (row.get("source_dob") or "").strip()
    tgt_dob = (row.get("target_dob") or "").strip()
    src_country = (row.get("source_country") or "").strip()
    tgt_country = (row.get("target_country") or "").strip()
    same_country = (row.get("same_country") or "").strip().lower()
    try:
        siblings = int(row.get("sibling_count") or "1")
    except ValueError:
        siblings = 1

    # 1. Name
    if not src_name or not tgt_name:
        name_pill: tuple[str, str] = ("muted", "Missing")
    elif "fuzzy" in reason or "subset" in reason:
        name_pill = ("warn", "Similar")
    elif "name" in reason and "surname" not in reason:
        name_pill = ("good", "Matches")
    elif "surname" in reason:
        name_pill = ("warn", "Same surname")
    elif reason in ("dob_country", "dob"):
        name_pill = ("bad", "Differs")
    elif src_name.casefold() == tgt_name.casefold():
        name_pill = ("good", "Matches")
    else:
        name_pill = ("bad", "Differs")

    # 2. Birth date (or 4-digit birth year for sources like PL Superliga that
    #    publish year only; never treated as an exact full-DOB auto-match).
    src_iso = _parse_iso_date(src_dob)
    tgt_iso = _parse_iso_date(tgt_dob)
    src_year = _parse_birth_year(src_dob)
    tgt_year = _parse_birth_year(tgt_dob)
    dob_exact_match = False
    if src_dob and tgt_dob:
        if src_iso is not None and tgt_iso is not None:
            if src_iso == tgt_iso:
                dob_pill: tuple[str, str] = ("good", "Matches")
                dob_exact_match = True
            else:
                dob_pill = ("bad", _dob_diff_label(src_dob, tgt_dob))
        elif src_year is not None and tgt_year is not None:
            if src_year == tgt_year:
                dob_pill = ("good", "Year matches")
            else:
                years = abs(src_year - tgt_year)
                dob_pill = ("bad", f"Year differs ({years} yr)")
        elif src_dob == tgt_dob:
            dob_pill = ("good", "Matches")
            dob_exact_match = True
        else:
            dob_pill = ("bad", "Differs")
    elif not src_dob and tgt_dob:
        dob_pill = (
            "muted",
            "No league DOB" if review_type == "wtt_match" else "Missing DOB",
        )
    elif src_dob and not tgt_dob:
        dob_pill = (
            "muted",
            "No WTT DOB" if review_type == "wtt_match" else "Missing DOB",
        )
    else:
        dob_pill = ("muted", "No DOB")

    # 3. Country
    country_pill: tuple[str, str] | None = None
    if same_country == "true":
        country_pill = ("good", "Matches")
    elif same_country == "false" and src_country and tgt_country:
        country_pill = ("bad", "Differs")
    elif src_country and tgt_country:
        country_pill = (
            ("good", "Matches")
            if src_country.upper() == tgt_country.upper()
            else ("bad", "Differs")
        )
    elif src_country or tgt_country:
        country_pill = ("muted", "Missing")

    # 4. Gender, only for rows that carry the other side's gender (WTT rows get
    # target_gender from the WTT player catalog; other row types have none).
    src_gender = (row.get("gender") or "").strip().upper()
    tgt_gender = (row.get("target_gender") or "").strip().upper()
    gender_pill: tuple[str, str] | None = None
    if "target_gender" not in row:
        pass
    elif src_gender and tgt_gender:
        gender_pill = (
            ("good", "Matches") if src_gender == tgt_gender else ("bad", "Differs")
        )
    elif src_gender or tgt_gender:
        gender_pill = ("muted", "Missing")

    # 5. If every field matches, explain why dbt held it back from auto-matching.
    all_match = (
        name_pill[0] == "good"
        and dob_exact_match
        and (country_pill is None or country_pill[0] == "good")
        and (gender_pill is None or gender_pill[0] == "good")
    )
    conflict_pill: tuple[str, str] | None = None
    if all_match:
        if siblings > 1:
            conflict_pill = (
                "warn",
                "Multiple WTT IDs"
                if review_type == "wtt_match"
                else "Multiple matches",
            )
        else:
            conflict_pill = ("warn", "Needs check")

    return {
        "name": name_pill,
        "dob": dob_pill,
        "country": country_pill,
        "gender": gender_pill,
        "conflict": conflict_pill,
    }


def _annotate_wtt_target_profile(
    conn: Connection[Any], rows: Sequence[dict[str, str]]
) -> None:
    """Add the WTT side's gender and organization to WTT candidate rows.

    The dbt warning test only returns the WTT name, DOB and country, so the
    page reads gender and organization from the WTT player catalog. Rows keep
    empty strings when the catalog is missing or has no value.
    """
    for r in rows:
        r.setdefault("target_gender", "")
        r.setdefault("target_org", "")
    ids = sorted({r["target_id"] for r in rows if r.get("target_id")})
    if not ids or not _regclass_exists(conn, "intermediate_wtt.int_wtt_player_catalog"):
        return
    try:
        found = _run_readonly_query(
            conn,
            """
            SELECT ittf_id,
                   COALESCE(gender, '') AS gender,
                   COALESCE(organization_code, '') AS organization_code
            FROM intermediate_wtt.int_wtt_player_catalog
            WHERE ittf_id = ANY(%s);
            """,
            [ids],
        )
    except psycopg.Error as exc:
        # Display-only extra: the page still works without it.
        logger.warning("WTT catalog lookup failed: %s", type(exc).__name__)
        return
    by_id = {str(f["ittf_id"]): f for f in found}
    for r in rows:
        hit = by_id.get(r.get("target_id", ""))
        if hit is not None:
            r["target_gender"] = str(hit["gender"]).strip()
            r["target_org"] = str(hit["organization_code"]).strip()


def _regclass_exists(conn: Connection[Any], qualified_name: str) -> bool:
    row = conn.execute(
        "SELECT to_regclass(%s) IS NOT NULL AS exists;",
        (qualified_name,),
    ).fetchone()
    return bool(row and row["exists"])


@contextmanager
def _readonly_scope(
    conn: Connection[Any],
    *,
    timeout_ms: str = _READONLY_TIMEOUT_MS,
) -> Iterator[Connection[Any]]:
    """Run one or more read-only queries with timeout and JIT disabled."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(sql.Literal(timeout_ms))
        )
        conn.execute("SET LOCAL jit = off;")
        yield conn


def _run_readonly_query(
    conn: Connection[Any],
    query: str | sql.Composed,
    params: Sequence[Any] | None = None,
    *,
    timeout_ms: str = _READONLY_TIMEOUT_MS,
) -> list[dict[str, Any]]:
    """Run one read-only SQL query with an explicit timeout and JIT disabled."""
    with _readonly_scope(conn, timeout_ms=timeout_ms):
        cur = (
            conn.execute(query)
            if params is None
            else conn.execute(query, tuple(params))
        )
        return [dict(row) for row in cur.fetchall()]


def _escape_like(text: str) -> str:
    """Escape LIKE/ILIKE wildcards so user queries match literal text."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass(frozen=True, slots=True)
class DiscoveredWarningTest:
    """One dbt warning test discovered dynamically via ``meta.review_ui``."""

    node_name: str
    tab: str
    check_name: str
    source_system: str
    key_columns: tuple[str, ...]
    description: str
    sql_text: str


@dataclass(frozen=True, slots=True)
class DiscoveredLeagueScoreConfig:
    """One league score override contract discovered from ``manifest.json``."""

    league: str
    staging_rubbers_model: str
    staging_schema: str
    tie_id_column: str
    rubber_ordinal_column: str
    unassigned_player_policy: str
    check_finished: bool
    exclude_cross_gender: bool = False
    allow_game_scores: bool = True
    default_result_code_sql: str = "'PLAYED'"
    expected_winning_games: int | None = None
    require_defaulting_side_without_winner: bool = False
    require_winner_side: bool = False
    require_standard_11pt_games: bool = False


@dataclass(frozen=True, slots=True)
class ReviewMetadata:
    """Dynamic dbt metadata read from ``dbt/target/manifest.json``."""

    manifest_available: bool
    warning_tests: tuple[DiscoveredWarningTest, ...] = ()
    league_score_configs: tuple[DiscoveredLeagueScoreConfig, ...] = ()
    discovered_sources: tuple[str, ...] = ()
    error: str | None = None


_MANIFEST_CACHE: dict[tuple[str, int, int], ReviewMetadata] = {}
_MANIFEST_CACHE_MAX = 4
_SCORE_WARNING_ROW_CAP = 500

_FileKey = tuple[str, int, int]
# Parsing manifest.json costs about 0.1 s each time, and To fix read it three
# times per load. These caches reuse the parse until dbt rewrites the file.
_IDENTITY_SPECS_CACHE: dict[_FileKey, tuple[WarningQuerySpec, ...]] = {}
_DBT_SUMMARY_CACHE: dict[tuple[_FileKey | None, _FileKey | None], DbtRunSummary] = {}


def _file_key(path: Path) -> _FileKey | None:
    """Return (path, mtime_ns, size), or None when the file cannot be read."""
    try:
        resolved = path.resolve()
        st = resolved.stat()
    except OSError:
        return None
    return (str(resolved), st.st_mtime_ns, st.st_size)


def _cached_identity_warning_queries(
    manifest_path: Path,
) -> tuple[WarningQuerySpec, ...]:
    """``load_identity_warning_queries``, reused until manifest.json changes.

    Errors are never cached, so a fixed build shows up on the next load.
    """
    key = _file_key(manifest_path)
    if key is not None and key in _IDENTITY_SPECS_CACHE:
        return _IDENTITY_SPECS_CACHE[key]
    specs = tuple(load_identity_warning_queries(manifest_path=manifest_path))
    if key is not None:
        _IDENTITY_SPECS_CACHE.clear()
        _IDENTITY_SPECS_CACHE[key] = specs
    return specs


def _cached_dbt_run_results(
    run_results_path: Path, manifest_path: Path
) -> DbtRunSummary:
    """``load_dbt_run_results``, reused until either JSON file changes."""
    rr_key = _file_key(run_results_path)
    mf_key = _file_key(manifest_path)
    cache_key = (rr_key, mf_key)
    if rr_key is not None and cache_key in _DBT_SUMMARY_CACHE:
        return _DBT_SUMMARY_CACHE[cache_key]
    summary = load_dbt_run_results(run_results_path, manifest_path=manifest_path)
    if rr_key is not None and summary.state == "ok":
        _DBT_SUMMARY_CACHE.clear()
        _DBT_SUMMARY_CACHE[cache_key] = summary
    return summary


def discover_review_metadata(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> ReviewMetadata:
    """Discover review tabs, warning queries, and leagues from ``manifest.json``."""
    if not manifest_path.exists():
        return ReviewMetadata(
            manifest_available=False,
            error=f"Manifest not found ({manifest_path.name}); run `make dbt-build`.",
        )
    try:
        resolved_manifest = manifest_path.resolve()
        stat = resolved_manifest.stat()
    except OSError as exc:
        return ReviewMetadata(
            manifest_available=False,
            error=f"Could not stat manifest.json: {type(exc).__name__}",
        )

    cache_key = (str(resolved_manifest), stat.st_mtime_ns, stat.st_size)
    cached = _MANIFEST_CACHE.get(cache_key)
    if cached is not None:
        return cached

    try:
        raw = json.loads(resolved_manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return ReviewMetadata(
            manifest_available=False,
            error=f"Could not read manifest.json: {type(exc).__name__}",
        )
    if not isinstance(raw, dict):
        return ReviewMetadata(
            manifest_available=False,
            error="Invalid manifest.json root structure.",
        )

    nodes = raw.get("nodes")
    if not isinstance(nodes, dict):
        return ReviewMetadata(manifest_available=True)

    dbt_root = resolved_manifest.parent.parent.resolve()
    warning_tests: list[DiscoveredWarningTest] = []
    raw_league_configs: list[dict[str, Any]] = []
    league_expected_games: dict[str, int] = {}
    league_require_defaulting_side: set[str] = set()
    league_require_winner_side: set[str] = set()
    league_require_standard_11pt: set[str] = set()
    sources_seen: set[str] = set()
    model_schemas: dict[str, str] = {}

    for node in nodes.values():
        if not isinstance(node, dict):
            continue
        if node.get("resource_type") == "model":
            model_name = str(node.get("name") or "")
            schema = str(node.get("schema") or "")
            if model_name and schema:
                model_schemas[model_name] = schema
            if schema.startswith("marts_"):
                src = schema.removeprefix("marts_")
                if _SAFE_IDENT_RE.match(src) and src != "ittf":
                    sources_seen.add(src)

    for node in nodes.values():
        if not isinstance(node, dict) or node.get("resource_type") != "test":
            continue
        node_name = str(node.get("name") or "")
        raw_cfg = node.get("config")
        cfg: dict[str, Any] = raw_cfg if isinstance(raw_cfg, dict) else {}
        if cfg.get("enabled", True) is False:
            continue
        raw_meta = cfg.get("meta")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        if not meta:
            node_meta = node.get("meta")
            if isinstance(node_meta, dict):
                meta = node_meta

        review_ui = meta.get("review_ui")
        if isinstance(review_ui, dict):
            tab = str(review_ui.get("tab") or "").strip().lower()
            check_name = str(review_ui.get("check_name") or "").strip()
            source_system = str(review_ui.get("source_system") or "").strip().lower()
            raw_keys = review_ui.get("key_columns") or ()
            key_cols = tuple(str(k).strip() for k in raw_keys if str(k).strip())
            sql_text = ""
            compiled_rel = node.get("compiled_path")
            if isinstance(compiled_rel, str) and compiled_rel.strip():
                compiled_file = (dbt_root / compiled_rel).resolve()
                if compiled_file.is_relative_to(dbt_root) and compiled_file.is_file():
                    sql_text = compiled_file.read_text(encoding="utf-8")
            if not sql_text and isinstance(node.get("compiled_code"), str):
                sql_text = node["compiled_code"]
            if tab and check_name and source_system and sql_text.strip():
                warning_tests.append(
                    DiscoveredWarningTest(
                        node_name=node_name,
                        tab=tab,
                        check_name=check_name,
                        source_system=source_system,
                        key_columns=key_cols,
                        description=str(node.get("description") or "").strip(),
                        sql_text=sql_text,
                    )
                )

        tm = node.get("test_metadata")
        if isinstance(tm, dict):
            tname = str(tm.get("name") or "")
            raw_kw = tm.get("kwargs")
            kw: dict[str, Any] = raw_kw if isinstance(raw_kw, dict) else {}
            model_expr = str(kw.get("model") or "")
            if tname == "match_score_overrides_valid":
                m = _LEAGUE_OVERRIDE_RE.search(model_expr)
                rubbers_model = str(kw.get("staging_rubbers_model") or "").strip()
                if m and rubbers_model:
                    league = m.group(1)
                    sources_seen.add(league)
                    raw_drc = kw.get("default_result_code_sql")
                    default_rc_sql = (
                        str(raw_drc).strip()
                        if isinstance(raw_drc, str) and raw_drc.strip()
                        else "'PLAYED'"
                    )
                    raw_league_configs.append(
                        {
                            "league": league,
                            "staging_rubbers_model": rubbers_model,
                            "staging_schema": model_schemas.get(
                                rubbers_model, f"staging_{league}"
                            ),
                            "tie_id_column": str(kw.get("tie_id_column") or "tie_id"),
                            "rubber_ordinal_column": str(
                                kw.get("rubber_ordinal_column") or "rubber_ordinal"
                            ),
                            "unassigned_player_policy": str(
                                kw.get("unassigned_player_policy") or "disallow_all"
                            ),
                            "check_finished": bool(kw.get("check_finished", True)),
                            "exclude_cross_gender": bool(
                                kw.get("exclude_cross_gender", False)
                            ),
                            "allow_game_scores": bool(
                                kw.get("allow_game_scores", True)
                            ),
                            "default_result_code_sql": default_rc_sql,
                        }
                    )
            elif tname == "senior_singles_result_consistency":
                m_ss = _INT_SENIOR_SINGLES_RE.search(model_expr)
                if m_ss:
                    lg = m_ss.group(1)
                    ewg = kw.get("expected_winning_games")
                    if isinstance(ewg, int) and not isinstance(ewg, bool) and ewg >= 1:
                        league_expected_games[lg] = ewg
                    if bool(kw.get("require_defaulting_side_without_winner", False)):
                        league_require_defaulting_side.add(lg)
            elif tname == "not_null" and kw.get("column_name") == "winner_side":
                m_ss = _INT_SENIOR_SINGLES_RE.search(model_expr)
                if m_ss:
                    league_require_winner_side.add(m_ss.group(1))
            elif (
                tname == "accepted_values"
                and kw.get("column_name") == "is_valid_game_score"
            ):
                m_sg = _INT_SENIOR_SINGLES_GAMES_RE.search(model_expr)
                vals = kw.get("values")
                if m_sg and isinstance(vals, list) and vals == [True]:
                    league_require_standard_11pt.add(m_sg.group(1))

    league_configs = [
        DiscoveredLeagueScoreConfig(
            league=c["league"],
            staging_rubbers_model=c["staging_rubbers_model"],
            staging_schema=c["staging_schema"],
            tie_id_column=c["tie_id_column"],
            rubber_ordinal_column=c["rubber_ordinal_column"],
            unassigned_player_policy=c["unassigned_player_policy"],
            check_finished=c["check_finished"],
            exclude_cross_gender=c["exclude_cross_gender"],
            allow_game_scores=c["allow_game_scores"],
            default_result_code_sql=c["default_result_code_sql"],
            expected_winning_games=league_expected_games.get(c["league"]),
            require_defaulting_side_without_winner=(
                c["league"] in league_require_defaulting_side
            ),
            require_winner_side=(c["league"] in league_require_winner_side),
            require_standard_11pt_games=(c["league"] in league_require_standard_11pt),
        )
        for c in raw_league_configs
    ]

    warning_tests.sort(
        key=lambda t: (t.tab, t.source_system, t.check_name, t.node_name)
    )
    league_configs.sort(key=lambda c: c.league)
    ordered_sources = sorted(
        sources_seen,
        key=lambda s: (0 if s == "wtt" else 1, s),
    )
    result = ReviewMetadata(
        manifest_available=True,
        warning_tests=tuple(warning_tests),
        league_score_configs=tuple(league_configs),
        discovered_sources=tuple(ordered_sources),
    )
    if len(_MANIFEST_CACHE) >= _MANIFEST_CACHE_MAX:
        _MANIFEST_CACHE.clear()
    _MANIFEST_CACHE[cache_key] = result
    return result


@dataclass(frozen=True, slots=True)
class SourceFreshness:
    """Freshness state for one discovered data source."""

    source_system: str
    label: str
    covered_in_last_run: bool
    has_unsynced_changes: bool
    status: str  # "in_sync", "unsynced", "partial_build", "not_built"


@dataclass(frozen=True, slots=True)
class SnapshotStatus:
    """On-disk ``data/corrections/snapshot.json`` backup status."""

    path: Path
    exists: bool
    row_count: int | None = None
    updated_at_utc: datetime | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class FailedBuildNode:
    """One dbt node that failed or errored in the last ``run_results.json``."""

    name: str
    resource_type: str
    status: str
    failures: int | None


@dataclass(frozen=True, slots=True)
class BadManualWttId:
    """An active manual ITTF ID whose WTT fetch came back with no player."""

    ittf_id: str
    source_keys: tuple[str, ...]


# Relations the review UI or the website export reads. A failed dbt build can
# drop these views (DROP ... CASCADE on rebuilt parents) and then skip
# recreating them.
CORE_REVIEW_RELATIONS: tuple[str, ...] = (
    "intermediate.int_player_identity",
    "marts.dim_players",
    "marts.dim_events",
    "marts.fct_senior_singles_matches",
    "marts.fct_senior_singles_games",
)


@dataclass(frozen=True, slots=True)
class BuildFreshness:
    """Warehouse build freshness and pending-rebuild banner state."""

    built_at_utc: datetime | None
    last_edit_at_utc: datetime | None
    unsynced_change_count: int
    last_run_was_partial: bool
    dbt_run_generated_at: str | None
    sources: tuple[SourceFreshness, ...]
    unfetched_manual_wtt_ids: tuple[str, ...]
    snapshot: SnapshotStatus
    active_counts_by_table: dict[str, int]
    reverted_counts_by_table: dict[str, int]
    failed_build_nodes: tuple[FailedBuildNode, ...] = ()
    skipped_build_node_count: int = 0
    missing_core_relations: tuple[str, ...] = ()
    bad_manual_wtt_ids: tuple[BadManualWttId, ...] = ()

    @property
    def build_failed(self) -> bool:
        """Return True when the last dbt run failed or core views went missing.

        Before the first build (no ``mart_metadata``) missing views are expected:
        the "Marts not built" bar covers that, and the queues still say "Not
        checked" instead of a green 0.
        """
        return bool(self.failed_build_nodes) or (
            bool(self.missing_core_relations) and self.built_at_utc is not None
        )

    @property
    def bad_manual_wtt_id_set(self) -> frozenset[str]:
        return frozenset(b.ittf_id for b in self.bad_manual_wtt_ids)

    @property
    def flagged_manual_wtt_ids(self) -> frozenset[str]:
        """IDs whose rows get a pill: waiting for fetch, or wrong (fetch empty)."""
        return frozenset(self.unfetched_manual_wtt_ids) | self.bad_manual_wtt_id_set

    @property
    def needs_rebuild(self) -> bool:
        """Return True when corrections have unsynced edits or marts are unbuilt."""
        return (
            self.built_at_utc is None
            or self.unsynced_change_count > 0
            or self.last_run_was_partial
            or self.build_failed
        )

    @property
    def total_active_corrections(self) -> int:
        return sum(self.active_counts_by_table.values())


def _read_snapshot_status(snapshot_path: Path) -> SnapshotStatus:
    if not snapshot_path.exists():
        return SnapshotStatus(path=snapshot_path, exists=False)
    try:
        stat = snapshot_path.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
        payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
        tables = payload.get("tables") if isinstance(payload, dict) else None
        total = (
            sum(len(rows) for rows in tables.values() if isinstance(rows, list))
            if isinstance(tables, dict)
            else None
        )
        return SnapshotStatus(
            path=snapshot_path,
            exists=True,
            row_count=total,
            updated_at_utc=mtime,
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return SnapshotStatus(path=snapshot_path, exists=True, error=str(exc))


@dataclass(frozen=True, slots=True)
class RunResultsSummary:
    """The parts of ``dbt/target/run_results.json`` the banner needs."""

    generated_at: str | None = None
    attempted_models: frozenset[str] = frozenset()
    succeeded_models: frozenset[str] = frozenset()
    failed_nodes: tuple[FailedBuildNode, ...] = ()
    skipped_count: int = 0


_FAILED_NODE_STATUSES = frozenset({"fail", "error", "runtime error"})


def _node_short_name(unique_id: str) -> str:
    """``test.tt_stats.assert_x.abc123`` -> ``assert_x``; models keep the last part."""
    parts = unique_id.split(".")
    if parts[0] == "test" and len(parts) >= 4:
        return parts[2]
    return parts[-1] if parts else unique_id


def _load_run_results(run_results_path: Path) -> RunResultsSummary:
    """Parse ``run_results.json``; a missing or broken file is an empty summary."""
    if not run_results_path.exists():
        return RunResultsSummary()
    try:
        raw = json.loads(run_results_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return RunResultsSummary()
    if not isinstance(raw, dict):
        return RunResultsSummary()
    raw_meta = raw.get("metadata")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    raw_gen = meta.get("generated_at")
    gen_at = str(raw_gen) if isinstance(raw_gen, str) else None
    attempted: set[str] = set()
    succeeded: set[str] = set()
    failed: list[FailedBuildNode] = []
    skipped = 0
    results = raw.get("results")
    if isinstance(results, list):
        for entry in results:
            if not isinstance(entry, dict):
                continue
            uid = str(entry.get("unique_id") or "")
            status = str(entry.get("status") or "").lower()
            if status == "skipped":
                skipped += 1
            if status in _FAILED_NODE_STATUSES and uid:
                raw_failures = entry.get("failures")
                failed.append(
                    FailedBuildNode(
                        name=_node_short_name(uid),
                        resource_type=uid.split(".")[0],
                        status=status,
                        failures=(
                            raw_failures
                            if isinstance(raw_failures, int)
                            and not isinstance(raw_failures, bool)
                            else None
                        ),
                    )
                )
            if uid.startswith("model."):
                parts = uid.split(".")
                if len(parts) >= 3:
                    model_name = parts[-1]
                    attempted.add(model_name)
                    if status == "success":
                        succeeded.add(model_name)
    failed.sort(key=lambda n: (n.resource_type != "test", n.name))
    return RunResultsSummary(
        generated_at=gen_at,
        attempted_models=frozenset(attempted),
        succeeded_models=frozenset(succeeded),
        failed_nodes=tuple(failed),
        skipped_count=skipped,
    )


def _fetch_bad_manual_wtt_ids(conn: Connection[Any]) -> tuple[BadManualWttId, ...]:
    """Active manual ITTF IDs whose fetch returned an empty WTT profile.

    Same rule as ``identity_actions``: ``received_count = 0`` in
    ``ingest_wtt.player_details_raw`` means WTT has no player with that ID.
    Such an ID keeps the player WTT-blocked in dbt until it is fixed or undone.
    """
    if not (
        _regclass_exists(conn, "corrections.player_identity")
        and _regclass_exists(conn, "ingest_wtt.player_details_raw")
    ):
        return ()
    # Like identity_actions: an ID already in int_wtt_player_catalog,
    # marts_wtt.dim_players, or ingest_wtt.player_directory_raw is real.
    known_clauses: list[sql.Composable] = []
    if _regclass_exists(conn, "intermediate_wtt.int_wtt_player_catalog"):
        known_clauses.append(
            sql.SQL(
                """
                AND NOT EXISTS (
                    SELECT 1 FROM intermediate_wtt.int_wtt_player_catalog AS w
                    WHERE w.ittf_id = pi.target_ittf_id
                )
                """
            )
        )
    if _regclass_exists(conn, "marts_wtt.dim_players"):
        known_clauses.append(
            sql.SQL(
                """
                AND NOT EXISTS (
                    SELECT 1 FROM marts_wtt.dim_players AS w
                    WHERE w.ittf_id = pi.target_ittf_id
                )
                """
            )
        )
    if _regclass_exists(conn, "ingest_wtt.player_directory_raw"):
        known_clauses.append(
            sql.SQL(
                """
                AND NOT EXISTS (
                    SELECT 1 FROM ingest_wtt.player_directory_raw AS d
                    WHERE d.player_id = CASE
                        WHEN pi.target_ittf_id ~ '^[1-9][0-9]{0,17}$'
                        THEN pi.target_ittf_id::bigint
                    END
                )
                """
            )
        )
    mart_clause = sql.SQL("\n").join(known_clauses) if known_clauses else sql.SQL("")
    rows = _run_readonly_query(
        conn,
        sql.SQL(
            """
            SELECT
                pi.target_ittf_id,
                pi.source_system || ':' || pi.source_player_id AS source_key
            FROM corrections.player_identity AS pi
            INNER JOIN ingest_wtt.player_details_raw AS r
                ON r.player_id = CASE
                    WHEN pi.target_ittf_id ~ '^[1-9][0-9]{{0,17}}$'
                    THEN pi.target_ittf_id::bigint
                END
            WHERE pi.status = 'active'
              AND pi.target_ittf_id ~ '^[1-9][0-9]{{0,17}}$'
              AND r.received_count = 0
              {mart_clause}
            ORDER BY pi.target_ittf_id, source_key;
            """
        ).format(mart_clause=mart_clause),
    )
    by_id: dict[str, list[str]] = {}
    for r in rows:
        by_id.setdefault(str(r["target_ittf_id"]), []).append(str(r["source_key"]))
    return tuple(
        BadManualWttId(ittf_id=k, source_keys=tuple(v)) for k, v in by_id.items()
    )


def _fetch_missing_core_relations(conn: Connection[Any]) -> tuple[str, ...]:
    return tuple(r for r in CORE_REVIEW_RELATIONS if not _regclass_exists(conn, r))


def fetch_build_freshness(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> BuildFreshness:
    """Compute per-source freshness, unsynced edit counts, and snapshot status."""
    built_at: datetime | None = None
    if _regclass_exists(conn, "marts.mart_metadata"):
        rows = _run_readonly_query(
            conn,
            "SELECT built_at_utc FROM marts.mart_metadata LIMIT 1;",
        )
        if rows and isinstance(rows[0].get("built_at_utc"), datetime):
            ts = rows[0]["built_at_utc"]
            built_at = ts.astimezone(UTC) if ts.tzinfo else ts.replace(tzinfo=UTC)

    active_counts: dict[str, int] = dict.fromkeys(CORRECTION_TABLES, 0)
    reverted_counts: dict[str, int] = dict.fromkeys(CORRECTION_TABLES, 0)
    for table in CORRECTION_TABLES:
        if not _regclass_exists(conn, f"corrections.{table}"):
            continue
        cnt_rows = _run_readonly_query(
            conn,
            sql.SQL(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'active') AS active_cnt,
                    COUNT(*) FILTER (WHERE status = 'reverted') AS reverted_cnt
                FROM {};
                """
            ).format(sql.Identifier("corrections", table)),
        )
        if cnt_rows:
            active_counts[table] = int(cnt_rows[0]["active_cnt"])
            reverted_counts[table] = int(cnt_rows[0]["reverted_cnt"])

    last_edit_at: datetime | None = None
    unsynced_count = 0
    latest_by_table: dict[str, datetime] = {}
    if _regclass_exists(conn, "corrections.change_log"):
        log_rows = _run_readonly_query(
            conn,
            """
            SELECT
                table_name,
                MAX(changed_at) AS max_changed_at
            FROM corrections.change_log
            GROUP BY table_name;
            """,
        )
        for r in log_rows:
            ts = r.get("max_changed_at")
            if isinstance(ts, datetime):
                utc_ts = ts.astimezone(UTC) if ts.tzinfo else ts.replace(tzinfo=UTC)
                latest_by_table[str(r["table_name"])] = utc_ts
                if last_edit_at is None or utc_ts > last_edit_at:
                    last_edit_at = utc_ts

        if built_at is not None:
            cnt = _run_readonly_query(
                conn,
                """
                SELECT COUNT(*) AS n
                FROM corrections.change_log
                WHERE changed_at > %s;
                """,
                (built_at,),
            )
            unsynced_count = int(cnt[0]["n"]) if cnt else 0
        elif last_edit_at is not None:
            cnt = _run_readonly_query(
                conn,
                "SELECT COUNT(*) AS n FROM corrections.change_log;",
            )
            unsynced_count = int(cnt[0]["n"]) if cnt else 0

    # Check active manual numeric WTT IDs waiting to be fetched on next refresh-all.
    # Matches identity_actions.py: an ID already present in int_wtt_player_catalog,
    # marts_wtt.dim_players, ingest_wtt.player_directory_raw, or fetched with
    # received_count > 0 in ingest_wtt.player_details_raw is not unfetched.
    unfetched_ids: list[str] = []
    if _regclass_exists(conn, "corrections.player_identity") and _regclass_exists(
        conn, "ingest_wtt.player_details_raw"
    ):
        known_wtt_clauses: list[sql.Composable] = []
        if _regclass_exists(conn, "intermediate_wtt.int_wtt_player_catalog"):
            known_wtt_clauses.append(
                sql.SQL(
                    """
                    AND NOT EXISTS (
                        SELECT 1
                        FROM intermediate_wtt.int_wtt_player_catalog AS w
                        WHERE w.ittf_id = pi.target_ittf_id
                    )
                    """
                )
            )
        if _regclass_exists(conn, "marts_wtt.dim_players"):
            known_wtt_clauses.append(
                sql.SQL(
                    """
                    AND NOT EXISTS (
                        SELECT 1
                        FROM marts_wtt.dim_players AS w
                        WHERE w.ittf_id = pi.target_ittf_id
                    )
                    """
                )
            )
        if _regclass_exists(conn, "ingest_wtt.player_directory_raw"):
            known_wtt_clauses.append(
                sql.SQL(
                    """
                    AND NOT EXISTS (
                        SELECT 1
                        FROM ingest_wtt.player_directory_raw AS d
                        WHERE d.player_id = CASE
                            WHEN pi.target_ittf_id ~ '^[1-9][0-9]{0,17}$'
                            THEN pi.target_ittf_id::bigint
                        END
                    )
                    """
                )
            )
        wtt_mart_clause = (
            sql.SQL("\n").join(known_wtt_clauses) if known_wtt_clauses else sql.SQL("")
        )
        unfetched_rows = _run_readonly_query(
            conn,
            sql.SQL(
                """
                SELECT DISTINCT pi.target_ittf_id
                FROM corrections.player_identity AS pi
                WHERE pi.status = 'active'
                  AND pi.target_ittf_id ~ '^[1-9][0-9]{{0,17}}$'
                  AND NOT EXISTS (
                      SELECT 1
                      FROM ingest_wtt.player_details_raw AS r
                      WHERE r.received_count > 0
                        AND r.player_id = CASE
                            WHEN pi.target_ittf_id ~ '^[1-9][0-9]{{0,17}}$'
                            THEN pi.target_ittf_id::bigint
                        END
                  )
                  {wtt_mart_clause}
                ORDER BY pi.target_ittf_id ASC;
                """
            ).format(wtt_mart_clause=wtt_mart_clause),
        )
        unfetched_ids = [str(r["target_ittf_id"]) for r in unfetched_rows]

    # IDs the fetch already answered with "no such player" are not waiting: they
    # are wrong and get their own red line in the banner.
    bad_ids = _fetch_bad_manual_wtt_ids(conn)
    bad_id_set = {b.ittf_id for b in bad_ids}
    unfetched_ids = [i for i in unfetched_ids if i not in bad_id_set]

    run_summary = _load_run_results(run_results_path)
    dbt_gen_at = run_summary.generated_at
    attempted_models = run_summary.attempted_models
    succeeded_models = run_summary.succeeded_models
    sources = metadata.discovered_sources or (
        "wtt",
        "ttbl",
        "ttbl_damen",
        "tleague",
        "ettu",
        "pl_superliga",
        "mltt",
        "jtta",
        "uk",
        "china",
        "sweden",
        "results_ittf",
        "utt",
        "ukraine",
        "russia",
        "korea",
        "spain",
        "multisport",
        "germany_dm",
        "usa",
    )
    source_states: list[SourceFreshness] = []
    any_partial = False

    wtt_tables = {
        "event_sponsor",
        "wtt_match_score",
        "wtt_match_format",
        "wtt_match_player",
        "wtt_deduced_match",
        "wtt_player_alias",
        "player_identity",
        "player_profile",
        "dismissal",
        "snapshot",
    }
    league_tables = {
        "league_match_score",
        "player_identity",
        "player_profile",
        "dismissal",
        "snapshot",
    }

    has_run_models = bool(attempted_models)
    for src in sources:
        expected_model = f"{src}__dim_players"
        covered = not has_run_models or (expected_model in succeeded_models)
        if src == "wtt" and has_run_models:
            covered = covered and ("wtt__dim_events" in succeeded_models)
        if has_run_models and not covered:
            any_partial = True

        relevant_tables = wtt_tables if src == "wtt" else league_tables
        src_unsynced = False
        if built_at is not None:
            for tbl in relevant_tables:
                tbl_ts = latest_by_table.get(tbl)
                if tbl_ts is not None and tbl_ts > built_at:
                    src_unsynced = True
                    break

        if built_at is None:
            status = "not_built"
        elif src_unsynced:
            status = "unsynced"
        elif not covered:
            status = "partial_build"
        else:
            status = "in_sync"

        source_states.append(
            SourceFreshness(
                source_system=src,
                label=format_source_label(src),
                covered_in_last_run=covered,
                has_unsynced_changes=src_unsynced,
                status=status,
            )
        )

    return BuildFreshness(
        built_at_utc=built_at,
        last_edit_at_utc=last_edit_at,
        unsynced_change_count=unsynced_count,
        last_run_was_partial=any_partial,
        dbt_run_generated_at=dbt_gen_at,
        sources=tuple(source_states),
        unfetched_manual_wtt_ids=tuple(unfetched_ids),
        snapshot=_read_snapshot_status(snapshot_path),
        active_counts_by_table=active_counts,
        reverted_counts_by_table=reverted_counts,
        failed_build_nodes=run_summary.failed_nodes,
        skipped_build_node_count=run_summary.skipped_count,
        missing_core_relations=_fetch_missing_core_relations(conn),
        bad_manual_wtt_ids=bad_ids,
    )


@dataclass(frozen=True, slots=True)
class ScoreWarningGroup:
    """One live score/format warning test group on the To Fix page."""

    node_name: str
    check_name: str
    source_system: str
    source_label: str
    description: str
    key_columns: tuple[str, ...]
    columns: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]
    row_meta: tuple[dict[str, Any], ...] = ()
    truncated: bool = False
    error: str | None = None

    @property
    def pending_count(self) -> int:
        if not self.row_meta:
            return len(self.rows)
        return sum(1 for m in self.row_meta if not m.get("saved_correction_id"))

    @property
    def saved_count(self) -> int:
        return sum(1 for m in self.row_meta if m.get("saved_correction_id"))


@dataclass(frozen=True, slots=True)
class PendingSponsorItem:
    """One senior WTT event missing a ``table_sponsor``."""

    event_id: int
    event_name: str
    start_date: str
    ball_sponsor: str
    senior_singles_matches: int
    existing_note: str = ""


@dataclass(frozen=True, slots=True)
class PendingProfileItem:
    """One active player missing ``hand``, ``grip``, or ``style``."""

    player_sk: int
    ittf_id: str
    player_name: str
    country_code: str
    gender: str
    dob: str
    hand: str
    grip: str
    style: str
    matches_played: int
    anchor_source_system: str = ""
    anchor_source_player_id: str = ""
    active_profile_id: int | None = None
    active_profile_summary: str = ""
    active_profile_fills_missing: bool = False
    active_profile_needs_rebuild: bool = False
    active_profile_key_query: str = ""
    active_profile_key_label: str = ""
    override_dob: str = ""
    override_hand: str = ""
    override_grip: str = ""
    override_style: str = ""
    override_note: str = ""
    is_wtt_blocked: bool = False
    active_identity_id: int | None = None
    active_identity_summary: str = ""
    active_identity_unfetched: str = ""


# Player details filters: every gap, league-only players with no ITTF ID,
# or players with an ITTF ID who only lack hand, grip or style.
PROFILE_FILTERS: tuple[str, ...] = ("all", "no_ittf", "details")


@dataclass(frozen=True, slots=True)
class ProfileQueueCounts:
    """Player details counts. "rated" means at least 1 rated singles match."""

    rated_all: int = 0
    rated_no_ittf: int = 0
    rated_details: int = 0
    any_all: int = 0
    any_no_ittf: int = 0
    any_details: int = 0
    # False when marts.fct_senior_singles_matches is missing.
    match_counts_available: bool = True

    def count_for(self, profile_filter: str, *, include_unrated: bool) -> int:
        """Players in view for one filter."""
        prefix = "any" if include_unrated else "rated"
        name = profile_filter if profile_filter in PROFILE_FILTERS else "all"
        return int(getattr(self, f"{prefix}_{name}"))

    @property
    def tab_count(self) -> int:
        """Number on the To fix tab: rated players, or all if not countable."""
        return self.rated_all if self.match_counts_available else self.any_all

    @property
    def unrated_count(self) -> int:
        """Players missing details who have no rated match."""
        return self.any_all - self.rated_all


BUILD_ERROR_FIX_KINDS: tuple[str, ...] = ("correction", "download", "code")
_BUILD_ERROR_ROW_LIMIT = 20
_BUILD_ERROR_SAMPLE_TIMEOUT_MS = "5000ms"
_FIX_COMMAND_RE = re.compile(r"^make [a-z0-9_\-]+(?: [A-Za-z0-9_=+\-.]+)*$")
_FIX_HINT_MAX = 500


@dataclass(frozen=True, slots=True)
class BuildErrorFix:
    """What to do about a failed dbt step, from the test's ``meta.review_ui_fix``.

    ``kind`` is one of ``BUILD_ERROR_FIX_KINDS`` or ``"unknown"`` (not tagged).
    ``table`` names a corrections table for "correction" fixes; ``command`` is
    a ``make`` command for "download" fixes.
    """

    kind: str
    hint: str = ""
    table: str = ""
    command: str = ""


@dataclass(frozen=True, slots=True)
class BuildError:
    """One dbt test or model that failed or errored in the last build."""

    node: str
    unique_id: str
    resource_type: str
    status: str
    failures: int | None
    summary: str
    message: str
    file_path: str
    fix: BuildErrorFix
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    # True when the test's SQL was re-run for this page load.
    checked_now: bool = False
    check_error: str | None = None

    @property
    def fixed_since_build(self) -> bool:
        """The test SQL returns no rows now, so a rebuild should clear it."""
        return self.checked_now and not self.rows and self.check_error is None


_BUILD_FIX_CACHE: dict[_FileKey, dict[str, tuple[BuildErrorFix | None, str]]] = {}


def _parse_build_fix(meta: Mapping[str, Any]) -> BuildErrorFix | None:
    """Read and validate ``meta.review_ui_fix``; None when absent or invalid."""
    raw = meta.get("review_ui_fix")
    if not isinstance(raw, Mapping):
        return None
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in BUILD_ERROR_FIX_KINDS:
        return None
    hint = " ".join(str(raw.get("hint") or "").split())[:_FIX_HINT_MAX]
    table = str(raw.get("table") or "").strip().lower()
    if table not in CORRECTION_TABLES:
        table = ""
    command = " ".join(str(raw.get("command") or "").split())
    if not _FIX_COMMAND_RE.match(command):
        command = ""
    return BuildErrorFix(kind=kind, hint=hint, table=table, command=command)


def _build_fix_info(
    manifest_path: Path,
) -> dict[str, tuple[BuildErrorFix | None, str]]:
    """Map dbt unique_id -> (fix tag, source file path), cached per manifest."""
    key = _file_key(manifest_path)
    if key is not None and key in _BUILD_FIX_CACHE:
        return _BUILD_FIX_CACHE[key]
    nodes, _ = load_dbt_manifest_info(manifest_path)
    info: dict[str, tuple[BuildErrorFix | None, str]] = {}
    for uid, node in nodes.items():
        if node.get("resource_type") not in ("test", "model"):
            continue
        raw_cfg = node.get("config")
        cfg: Mapping[str, Any] = raw_cfg if isinstance(raw_cfg, Mapping) else {}
        raw_meta = cfg.get("meta")
        meta: Mapping[str, Any] = raw_meta if isinstance(raw_meta, Mapping) else {}
        if not meta and isinstance(node.get("meta"), Mapping):
            meta = node["meta"]
        raw_path = str(node.get("original_file_path") or "").strip()
        info[uid] = (_parse_build_fix(meta), f"dbt/{raw_path}" if raw_path else "")
    if key is not None:
        _BUILD_FIX_CACHE.clear()
        _BUILD_FIX_CACHE[key] = info
    return info


def _sample_failing_rows(
    conn: Connection[Any], compiled_code: str | None
) -> tuple[bool, tuple[str, ...], tuple[tuple[str, ...], ...], str | None]:
    """Re-run one failed test read-only; DOB columns are hidden.

    Returns (checked_now, columns, rows, error). ``checked_now`` is False when
    there is no plain SELECT to run (model errors, unusual tests).
    """
    cleaned = _clean_readonly_select(compiled_code)
    if cleaned is None:
        return False, (), (), None
    query = sql.SQL(
        "SELECT * FROM (\n{subquery}\n) AS _build_error LIMIT {lim};"
    ).format(subquery=sql.SQL(cleaned), lim=sql.Literal(_BUILD_ERROR_ROW_LIMIT))
    try:
        found = _run_readonly_query(
            conn, query, timeout_ms=_BUILD_ERROR_SAMPLE_TIMEOUT_MS
        )
    except psycopg.Error as exc:
        logger.warning("Build error re-check failed: %s", type(exc).__name__)
        return True, (), (), f"Could not re-run the test ({type(exc).__name__})."
    if not found:
        return True, (), (), None
    cols = tuple(str(c) for c in found[0])
    rows = tuple(
        tuple(
            "hidden" if _is_sensitive_column(c) else _short_cell(r.get(c)) for c in cols
        )
        for r in found
    )
    return True, cols, rows, None


def _short_cell(value: object, max_len: int = 120) -> str:
    if value is None:
        return "-"
    text = " ".join(str(value).split())
    if len(text) > max_len:
        text = text[: max_len - 3].rstrip() + "..."
    return text or "-"


def load_build_errors(
    conn: Connection[Any],
    dbt_summary: DbtRunSummary,
    manifest_path: Path,
) -> tuple[BuildError, ...]:
    """Failed and errored dbt steps from the last build, with failing rows now."""
    if dbt_summary.state != "ok":
        return ()
    failed = [i for i in dbt_summary.items if i.status in ("fail", "error")]
    if not failed:
        return ()
    fix_info = _build_fix_info(manifest_path)
    out: list[BuildError] = []
    for item in failed:
        tagged, file_path = fix_info.get(item.unique_id, (None, ""))
        resource_type = item.unique_id.split(".")[0] if item.unique_id else ""
        if tagged is not None:
            fix = tagged
        elif item.status == "error":
            fix = BuildErrorFix(
                kind="code",
                hint=(
                    "dbt could not run this step (SQL or setup error), so it "
                    "is not about your data. The message below says why."
                ),
            )
        else:
            fix = BuildErrorFix(kind="unknown")
        checked, cols, rows, err = (
            _sample_failing_rows(conn, item.compiled_code)
            if item.status == "fail"
            else (False, (), (), None)
        )
        out.append(
            BuildError(
                node=item.node,
                unique_id=item.unique_id,
                resource_type=resource_type,
                status=item.status,
                failures=item.failures,
                summary=item.summary,
                message=" ".join(item.message.split()),
                file_path=file_path,
                fix=fix,
                columns=cols,
                rows=rows,
                checked_now=checked,
                check_error=err,
            )
        )
    return tuple(out)


@dataclass(frozen=True, slots=True)
class WttDuplicatePairView:
    """One candidate duplicate WTT player pair (same DOB, gender, org + name)."""

    id_a: str
    name_a: str
    senior_a: int
    bio_a: str
    id_b: str
    name_b: str
    senior_b: int
    bio_b: str
    org: str
    gender: str
    birth_year: str
    match_reason: str  # "exact_name" | "name_overlap"
    has_photo_a: bool = False
    has_photo_b: bool = False


@dataclass(frozen=True, slots=True)
class PendingDashboard:
    """Complete read-only payload for the To Fix tab."""

    identity_wtt: tuple[dict[str, str], ...]
    identity_cross_league: tuple[dict[str, str], ...]
    identity_intra_league: tuple[dict[str, str], ...]
    unmatched_anchors_count: int
    identity_error: str | None
    score_groups: tuple[ScoreWarningGroup, ...]
    pending_sponsors: tuple[PendingSponsorItem, ...]
    pending_profiles: tuple[PendingProfileItem, ...]
    pending_profiles_total: int
    active_failures: tuple[FailedFetch, ...]
    live_matches: tuple[LiveMatch, ...]
    other_dbt_warnings: tuple[DbtResultItem, ...]
    dbt_summary: DbtRunSummary
    sponsors_error: str | None = None
    # False when the slow health queries were skipped (Health tab not open).
    health_checked: bool = True
    profile_counts: ProfileQueueCounts = ProfileQueueCounts()
    profile_filter: str = "all"
    profile_include_unrated: bool = False
    build_errors: tuple[BuildError, ...] = ()
    wtt_duplicates: tuple[WttDuplicatePairView, ...] = ()
    wtt_duplicates_error: str | None = None

    @property
    def wtt_duplicates_count(self) -> int:
        return len(self.wtt_duplicates)

    @property
    def score_error_count(self) -> int:
        """Score checks that could not run (their 0 rows are not real)."""
        return sum(1 for g in self.score_groups if g.error)

    @property
    def identity_count(self) -> int:
        return sum(
            1
            for r in (
                *self.identity_wtt,
                *self.identity_cross_league,
                *self.identity_intra_league,
            )
            if not r.get("saved_correction_id")
        )

    @property
    def identity_saved_count(self) -> int:
        return sum(
            1
            for r in (
                *self.identity_wtt,
                *self.identity_cross_league,
                *self.identity_intra_league,
            )
            if r.get("saved_correction_id")
        )

    @property
    def scores_count(self) -> int:
        return sum(g.pending_count for g in self.score_groups)

    @property
    def scores_saved_count(self) -> int:
        return sum(g.saved_count for g in self.score_groups)

    @property
    def sponsors_count(self) -> int:
        return len(self.pending_sponsors)

    @property
    def profiles_saved_count(self) -> int:
        return sum(1 for p in self.pending_profiles if p.active_profile_needs_rebuild)

    @property
    def health_count(self) -> int:
        return (
            len(self.active_failures)
            + len(self.live_matches)
            + len(self.other_dbt_warnings)
        )

    @property
    def actionable_total(self) -> int:
        return self.identity_count + self.scores_count + self.sponsors_count


def _discover_ingest_schemas(conn: Connection[Any]) -> list[tuple[str, str]]:
    """Discover all ``ingest_*`` schemas containing an ``ingest_runs`` table."""
    rows = _run_readonly_query(
        conn,
        """
        SELECT table_schema
        FROM information_schema.tables
        WHERE table_schema LIKE 'ingest\\_%' ESCAPE '\\'
          AND table_name = 'ingest_runs'
        ORDER BY table_schema ASC;
        """,
    )
    discovered: list[tuple[str, str]] = []
    for r in rows:
        schema = str(r["table_schema"])
        src = schema.removeprefix("ingest_")
        discovered.append((format_source_label(src), schema))
    return discovered


def fetch_sponsor_brand_suggestions(conn: Connection[Any]) -> tuple[str, ...]:
    """Return sorted distinct equipment sponsor brands for local autocomplete."""
    brands: set[str] = set()
    if _regclass_exists(conn, "corrections.event_sponsor"):
        for r in _run_readonly_query(
            conn,
            """
            SELECT DISTINCT table_sponsor AS brand
            FROM corrections.event_sponsor
            WHERE table_sponsor IS NOT NULL
            UNION
            SELECT DISTINCT ball_sponsor AS brand
            FROM corrections.event_sponsor
            WHERE ball_sponsor IS NOT NULL;
            """,
        ):
            val = str(r.get("brand") or "").strip()
            if val:
                brands.add(val)
    if _regclass_exists(conn, "marts_wtt.dim_events"):
        for r in _run_readonly_query(
            conn,
            """
            SELECT DISTINCT table_sponsor AS brand
            FROM marts_wtt.dim_events
            WHERE table_sponsor IS NOT NULL AND btrim(table_sponsor) <> ''
            UNION
            SELECT DISTINCT ball_sponsor AS brand
            FROM marts_wtt.dim_events
            WHERE ball_sponsor IS NOT NULL AND btrim(ball_sponsor) <> '';
            """,
        ):
            val = str(r.get("brand") or "").strip()
            if val:
                brands.add(val)
    if _regclass_exists(conn, "seeds.sponsor_domains"):
        for r in _run_readonly_query(
            conn,
            "SELECT DISTINCT sponsor_name AS brand FROM seeds.sponsor_domains "
            "WHERE sponsor_name IS NOT NULL;",
        ):
            val = str(r.get("brand") or "").strip()
            if val:
                brands.add(val)
    return tuple(sorted(brands, key=str.lower))


def _side_names_sql(side: str, columns: set[str]) -> sql.Composable:
    """Return SQL for one side's player names ("A" or "A / B"), or NULL."""
    parts: list[sql.Composable] = []
    for n in (1, 2):
        # Leagues name this column differently; T.League only has Japanese names.
        for col in (f"{side}_player_{n}_name", f"{side}_player_{n}_name_ja"):
            if col in columns:
                parts.append(
                    sql.SQL("NULLIF(TRIM({c}::text), '')").format(c=sql.Identifier(col))
                )
                break
    if not parts:
        return sql.SQL("NULL::text")
    return sql.SQL("NULLIF(CONCAT_WS(' / ', {p}), '')").format(
        p=sql.SQL(", ").join(parts)
    )


def _fetch_rubber_context(
    conn: Connection[Any],
    cfg: DiscoveredLeagueScoreConfig | None,
    rubber_ids: Sequence[str],
) -> dict[str, tuple[str, str, bool]]:
    """Batch-fetch ``rubber_id -> (discipline, "home v away", is_cross_gender)``.

    The players give each flagged row context without a second page. Name
    columns are found per league, so a league without them still works.
    """
    if not rubber_ids or cfg is None:
        return {}
    if not (
        _SAFE_IDENT_RE.match(cfg.staging_schema)
        and _SAFE_IDENT_RE.match(cfg.staging_rubbers_model)
    ):
        return {}
    qualified = f"{cfg.staging_schema}.{cfg.staging_rubbers_model}"
    if not _regclass_exists(conn, qualified):
        return {}
    columns = {
        str(r["column_name"])
        for r in _run_readonly_query(
            conn,
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s;",
            (cfg.staging_schema, cfg.staging_rubbers_model),
        )
    }
    rows = _run_readonly_query(
        conn,
        sql.SQL(
            "SELECT rubber_id::text AS rid, {disc} AS disc, "
            "{home} AS home, {away} AS away, {xg} AS is_xg "
            "FROM {tbl} WHERE rubber_id::text = ANY(%s);"
        ).format(
            disc=(
                sql.SQL("COALESCE(discipline::text, '')")
                if "discipline" in columns
                else sql.SQL("''")
            ),
            home=_side_names_sql("home", columns),
            away=_side_names_sql("away", columns),
            xg=(
                sql.SQL("COALESCE(is_cross_gender, FALSE)")
                if cfg.exclude_cross_gender and "is_cross_gender" in columns
                else sql.SQL("FALSE")
            ),
            tbl=sql.Identifier(cfg.staging_schema, cfg.staging_rubbers_model),
        ),
        (list(rubber_ids),),
    )
    out: dict[str, tuple[str, str, bool]] = {}
    for r in rows:
        home = str(r.get("home") or "")
        away = str(r.get("away") or "")
        players = f"{home or '?'} v {away or '?'}" if (home or away) else ""
        out[str(r["rid"])] = (
            str(r["disc"]).strip().lower(),
            players,
            bool(r.get("is_xg")),
        )
    return out


def _league_score_clears_warning(
    check_name: str,
    lg_rec: Mapping[str, Any],
) -> bool:
    """Return True only when an active league override actually clears the dbt check."""
    cname = check_name.strip().lower()
    rc = str(lg_rec.get("result_code") or "").strip().upper()
    if cname == "non_standard_set_scores":
        return lg_rec.get("results_game_scores") is not None or rc in {
            "WO",
            "RET",
            "INJ",
            "DSQ",
            "DNS",
            "NO_SCORE",
        }
    if cname == "senior_singles_suspected_defaults":
        return rc in {"WO", "RET", "INJ", "DSQ", "DNS", "NO_SCORE", "DRAW"}
    return True


def _format_league_score_summary(rec: Mapping[str, Any]) -> str:
    bits = [
        str(rec[c])
        for c in ("result_code", "overall_scores", "results_game_scores")
        if rec.get(c)
    ]
    return ", ".join(bits) if bits else "saved"


def _format_wtt_score_summary(rec: Mapping[str, Any]) -> str:
    bits = [
        str(rec[c]) for c in ("overall_scores", "results_game_scores") if rec.get(c)
    ]
    return ", ".join(bits) if bits else "saved"


_SPONSOR_QUEUE_RELATIONS = (
    "marts_wtt.dim_events",
    "staging_wtt.stg_match_details",
    "corrections.event_sponsor",
)


def _missing_sponsor_relations(conn: Connection[Any]) -> tuple[str, ...]:
    return tuple(r for r in _SPONSOR_QUEUE_RELATIONS if not _regclass_exists(conn, r))


def _fetch_pending_sponsors(conn: Connection[Any]) -> list[PendingSponsorItem]:
    if _missing_sponsor_relations(conn):
        return []

    has_mart = _regclass_exists(conn, "marts_wtt.fct_senior_singles_matches")
    if has_mart:
        query = """
            WITH senior_events AS (
                SELECT DISTINCT d.event_id
                FROM staging_wtt.stg_match_details AS d
                WHERE d.document_code ~ '^TTE(?:[MW](?:SINGLES|DOUBLES|TEAM)|XTEAM)'
                  AND d.document_code !~ '^TTE[MWX](?:SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
                UNION
                SELECT DISTINCT e_m.source_event_id AS event_id
                FROM marts_wtt.fct_senior_singles_matches AS f
                INNER JOIN marts_wtt.dim_events AS e_m
                    ON e_m.event_sk = f.event_sk
            ),
            match_counts AS (
                SELECT
                    e_m.source_event_id AS event_id,
                    COUNT(f.match_sk) AS singles_matches
                FROM marts_wtt.fct_senior_singles_matches AS f
                INNER JOIN marts_wtt.dim_events AS e_m
                    ON e_m.event_sk = f.event_sk
                GROUP BY e_m.source_event_id
            )
            SELECT
                e.source_event_id::bigint AS event_id,
                e.event_name,
                e.start_date,
                COALESCE(c.ball_sponsor, e.ball_sponsor, '') AS ball_sponsor,
                COALESCE(c.note, '') AS existing_note,
                COALESCE(mc.singles_matches, 0) AS singles_matches
            FROM marts_wtt.dim_events AS e
            INNER JOIN senior_events AS s
                ON e.source_event_id = s.event_id
            LEFT JOIN corrections.event_sponsor AS c
                ON c.event_id = e.source_event_id
               AND c.status = 'active'
            LEFT JOIN match_counts AS mc
                ON mc.event_id = e.source_event_id
            WHERE c.table_sponsor IS NULL
              AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
            ORDER BY e.start_date DESC NULLS LAST, e.source_event_id DESC;
        """
    else:
        query = """
            WITH senior_events AS (
                SELECT DISTINCT d.event_id
                FROM staging_wtt.stg_match_details AS d
                WHERE d.document_code ~ '^TTE(?:[MW](?:SINGLES|DOUBLES|TEAM)|XTEAM)'
                  AND d.document_code !~ '^TTE[MWX](?:SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
            )
            SELECT
                e.source_event_id::bigint AS event_id,
                e.event_name,
                e.start_date,
                COALESCE(c.ball_sponsor, e.ball_sponsor, '') AS ball_sponsor,
                COALESCE(c.note, '') AS existing_note,
                0 AS singles_matches
            FROM marts_wtt.dim_events AS e
            INNER JOIN senior_events AS s
                ON e.source_event_id = s.event_id
            LEFT JOIN corrections.event_sponsor AS c
                ON c.event_id = e.source_event_id
               AND c.status = 'active'
            WHERE c.table_sponsor IS NULL
              AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
            ORDER BY e.start_date DESC NULLS LAST, e.source_event_id DESC;
        """

    rows = _run_readonly_query(conn, query)
    return [
        PendingSponsorItem(
            event_id=int(r["event_id"]),
            event_name=str(r["event_name"] or ""),
            start_date=(
                r["start_date"].isoformat() if r.get("start_date") is not None else ""
            ),
            ball_sponsor=str(r["ball_sponsor"] or ""),
            senior_singles_matches=int(r["singles_matches"] or 0),
            existing_note=str(r["existing_note"] or ""),
        )
        for r in rows
    ]


def _format_profile_override_summary(rec: Mapping[str, Any]) -> str:
    """Return a DOB-free summary of populated fields on one profile override."""
    bits: list[str] = []
    for col in ("hand", "grip", "style"):
        val = str(rec.get(col) or "").strip()
        if val:
            bits.append(f"{col}={val}")
    if rec.get("dob") is not None:
        bits.append("dob=set")
    return ", ".join(bits)


def _load_active_profile_maps(
    conn: Connection[Any],
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    """Return active ``corrections.player_profile`` rows indexed by ITTF and source."""
    by_ittf: dict[str, dict[str, Any]] = {}
    by_source: dict[tuple[str, str], dict[str, Any]] = {}
    if not _regclass_exists(conn, "corrections.player_profile"):
        return by_ittf, by_source
    with _readonly_scope(conn):
        for rec in list_corrections(conn, "player_profile", status="active"):
            if rec.get("ittf_id"):
                by_ittf[str(rec["ittf_id"])] = rec
            else:
                src = str(rec.get("source_system") or "").lower()
                spid = str(rec.get("source_player_id") or "")
                if src and spid:
                    by_source[(src, spid)] = rec
    return by_ittf, by_source


def _match_active_profile(
    *,
    ittf_id: str,
    anchor_source_system: str,
    anchor_source_player_id: str,
    member_keys: Sequence[tuple[str, str]],
    by_ittf: Mapping[str, dict[str, Any]],
    by_source: Mapping[tuple[str, str], dict[str, Any]],
) -> dict[str, Any] | None:
    if ittf_id and ittf_id in by_ittf:
        return by_ittf[ittf_id]
    if anchor_source_system and anchor_source_player_id:
        anc = by_source.get((anchor_source_system, anchor_source_player_id))
        if anc is not None:
            return anc
    for mk in member_keys:
        found = by_source.get(mk)
        if found is not None:
            return found
    return None


def _profile_key_query(rec: Mapping[str, Any]) -> str:
    """Return a DOB-free prefixed key for exact Saved fixes filtering."""
    if rec.get("ittf_id"):
        return f"ittf:{rec['ittf_id']}"
    src = str(rec.get("source_system") or "").lower()
    spid = str(rec.get("source_player_id") or "")
    return f"{src}:{spid}" if src and spid else spid


def _identity_has_mart_excluded(conn: Connection[Any]) -> bool:
    """Return True when intermediate.int_player_identity exposes is_mart_excluded."""
    rows = _run_readonly_query(
        conn,
        """
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'intermediate'
          AND table_name = 'int_player_identity'
          AND column_name = 'is_mart_excluded'
        LIMIT 1;
        """,
    )
    return bool(rows)


def _fetch_player_identity_keys(
    conn: Connection[Any],
    player_sks: Sequence[int],
) -> tuple[dict[int, tuple[str, str]], dict[int, list[tuple[str, str]]]]:
    """Fetch anchors and all canonical + intra-league merged raw keys per player_sk."""
    anchors_by_sk: dict[int, tuple[str, str]] = {}
    members_by_sk: dict[int, list[tuple[str, str]]] = {}
    if not player_sks or not _regclass_exists(conn, "intermediate.int_player_identity"):
        return anchors_by_sk, members_by_sk

    id_rows = _run_readonly_query(
        conn,
        """
        SELECT
            player_sk,
            source_system,
            canonical_source_player_id,
            anchor_source_system,
            anchor_source_player_id
        FROM intermediate.int_player_identity
        WHERE player_sk = ANY(%s)
        ORDER BY player_sk, source_priority ASC, canonical_source_player_id ASC;
        """,
        (list(player_sks),),
    )
    sk_by_canon: dict[tuple[str, str], set[int]] = {}
    canon_by_league: dict[str, set[str]] = {}
    for ir in id_rows:
        psk = int(ir["player_sk"])
        src = str(ir["source_system"]).lower()
        cpid = str(ir["canonical_source_player_id"])
        members_by_sk.setdefault(psk, []).append((src, cpid))
        sk_by_canon.setdefault((src, cpid), set()).add(psk)
        canon_by_league.setdefault(src, set()).add(cpid)
        if psk not in anchors_by_sk:
            anc_sys = str(ir.get("anchor_source_system") or "").lower()
            anc_pid = str(ir.get("anchor_source_player_id") or "")
            if anc_sys and anc_pid:
                anchors_by_sk[psk] = (anc_sys, anc_pid)

    if canon_by_league:
        with _readonly_scope(conn):
            for (
                league,
                schema,
                table,
                raw_col,
                canonical_col,
            ) in _discover_id_map_tables(conn):
                cids = sorted(canon_by_league.get(league, ()))
                if not cids:
                    continue
                q = sql.SQL(
                    """
                    SELECT DISTINCT
                        {raw_col}::text AS raw_id,
                        {canon_col}::text AS canonical_id
                    FROM {tbl}
                    WHERE {canon_col}::text = ANY(%s)
                      AND {raw_col}::text <> {canon_col}::text;
                    """
                ).format(
                    raw_col=sql.Identifier(raw_col),
                    canon_col=sql.Identifier(canonical_col),
                    tbl=sql.Identifier(schema, table),
                )
                for r in conn.execute(q, (cids,)).fetchall():
                    raw_id = str(r["raw_id"] or "")
                    cid = str(r["canonical_id"] or "")
                    if not raw_id or not cid:
                        continue
                    for psk in sk_by_canon.get((league, cid), ()):
                        key = (league, raw_id)
                        mlist = members_by_sk.setdefault(psk, [])
                        if key not in mlist:
                            mlist.append(key)

    return anchors_by_sk, members_by_sk


_PROFILE_MATCH_COUNTS_SQL = """
    SELECT player_sk, COUNT(*) AS matches_played
    FROM (
        SELECT p1_player_sk AS player_sk FROM marts.fct_senior_singles_matches
        UNION ALL
        SELECT p2_player_sk AS player_sk FROM marts.fct_senior_singles_matches
    ) AS u
    GROUP BY player_sk
"""
# Used when the match fact is not built: no match counts at all.
_PROFILE_NO_MATCH_COUNTS_SQL = """
    SELECT NULL::bigint AS player_sk, 0::bigint AS matches_played WHERE false
"""
# Players missing hand, grip or style, with their rated match count and
# whether they lack an ITTF ID (league-only players).
_PROFILE_GAPS_SQL = """
    SELECT
        p.player_sk,
        COALESCE(p.ittf_id, '') AS ittf_id,
        COALESCE(p.player_name, '') AS player_name,
        COALESCE(p.country_code, '') AS country_code,
        COALESCE(p.gender, '') AS gender,
        p.dob,
        COALESCE(p.hand, '') AS hand,
        COALESCE(p.grip, '') AS grip,
        COALESCE(p.style, '') AS style,
        COALESCE(mc.matches_played, 0) AS matches_played,
        (p.ittf_id IS NULL OR btrim(p.ittf_id) = '') AS no_ittf_id
    FROM marts.dim_players AS p
    LEFT JOIN match_counts AS mc ON mc.player_sk = p.player_sk
    WHERE p.hand IS NULL OR btrim(p.hand) = ''
       OR p.grip IS NULL OR btrim(p.grip) = ''
       OR p.style IS NULL OR btrim(p.style) = ''
"""


def _fetch_pending_profiles(
    conn: Connection[Any],
    *,
    built_at_utc: datetime | None = None,
    active_pi_by_key: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    profile_filter: str = "all",
    include_unrated: bool = False,
    limit: int = 50,
) -> tuple[list[PendingProfileItem], int, ProfileQueueCounts]:
    """Players missing hand, grip or style, for the Player details section.

    By default only players with at least 1 rated senior singles match are
    listed and counted: other gaps do not change any rating.
    ``profile_filter`` narrows to ``no_ittf`` (league-only players) or
    ``details`` (has an ITTF ID). Returns (top rows, rows in view, counts).
    """
    if profile_filter not in PROFILE_FILTERS:
        profile_filter = "all"
    if not _regclass_exists(conn, "marts.dim_players"):
        return [], 0, ProfileQueueCounts()

    has_matches = _regclass_exists(conn, "marts.fct_senior_singles_matches")
    if not has_matches:
        # No match counts to rank or filter by: list every gap.
        include_unrated = True
    match_counts_sql = (
        _PROFILE_MATCH_COUNTS_SQL if has_matches else _PROFILE_NO_MATCH_COUNTS_SQL
    )
    ctes = sql.SQL("WITH match_counts AS ({mc}), gaps AS ({gaps}) ").format(
        mc=sql.SQL(match_counts_sql), gaps=sql.SQL(_PROFILE_GAPS_SQL)
    )

    count_rows = _run_readonly_query(
        conn,
        ctes
        + sql.SQL("""
        SELECT
            COUNT(*) FILTER (WHERE matches_played > 0) AS rated_all,
            COUNT(*) FILTER (WHERE matches_played > 0 AND no_ittf_id) AS rated_no_ittf,
            COUNT(*) FILTER (WHERE matches_played > 0 AND NOT no_ittf_id)
                AS rated_details,
            COUNT(*) AS any_all,
            COUNT(*) FILTER (WHERE no_ittf_id) AS any_no_ittf,
            COUNT(*) FILTER (WHERE NOT no_ittf_id) AS any_details
        FROM gaps;
        """),
    )
    c = count_rows[0] if count_rows else {}
    counts = ProfileQueueCounts(
        rated_all=int(c.get("rated_all") or 0),
        rated_no_ittf=int(c.get("rated_no_ittf") or 0),
        rated_details=int(c.get("rated_details") or 0),
        any_all=int(c.get("any_all") or 0),
        any_no_ittf=int(c.get("any_no_ittf") or 0),
        any_details=int(c.get("any_details") or 0),
        match_counts_available=has_matches,
    )
    total = counts.count_for(profile_filter, include_unrated=include_unrated)
    if total == 0:
        return [], 0, counts

    rows = _run_readonly_query(
        conn,
        ctes
        + sql.SQL("""
        SELECT *
        FROM gaps
        WHERE (%s::boolean OR matches_played > 0)
          AND (
              %s::text = 'all'
              OR (%s::text = 'no_ittf' AND no_ittf_id)
              OR (%s::text = 'details' AND NOT no_ittf_id)
          )
        ORDER BY matches_played DESC, player_name ASC
        LIMIT %s;
        """),
        (include_unrated, profile_filter, profile_filter, profile_filter, limit),
    )

    sks = [int(r["player_sk"]) for r in rows]
    anchors_by_sk, members_by_sk = _fetch_player_identity_keys(conn, sks)
    blocked_sks: set[int] = set()
    if sks and _regclass_exists(conn, "intermediate.int_player_identity"):
        for br in _run_readonly_query(
            conn,
            """
            SELECT DISTINCT player_sk
            FROM intermediate.int_player_identity
            WHERE player_sk = ANY(%s)
              AND is_wtt_blocked;
            """,
            (sks,),
        ):
            blocked_sks.add(int(br["player_sk"]))
    by_ittf, by_source = _load_active_profile_maps(conn)
    pi_lookup = active_pi_by_key or {}

    items: list[PendingProfileItem] = []
    for r in rows:
        psk = int(r["player_sk"])
        iid = str(r["ittf_id"] or "")
        anc_sys, anc_pid = anchors_by_sk.get(psk, ("", ""))
        active_id_row = (
            pi_lookup.get((anc_sys, anc_pid)) if anc_sys and anc_pid else None
        )
        active_id_cid: int | None = None
        active_id_sum = ""
        active_id_unfetched = ""
        if active_id_row is not None:
            active_id_cid = int(active_id_row["correction_id"])
            active_id_sum = _format_identity_saved_badge(active_id_row)
            tgt_ittf = str(active_id_row.get("target_ittf_id") or "")
            if tgt_ittf and tgt_ittf in unfetched_wtt_ids:
                active_id_unfetched = tgt_ittf
        matched = _match_active_profile(
            ittf_id=iid,
            anchor_source_system=anc_sys,
            anchor_source_player_id=anc_pid,
            member_keys=members_by_sk.get(psk, ()),
            by_ittf=by_ittf,
            by_source=by_source,
        )
        p_hand = str(r["hand"] or "")
        p_grip = str(r["grip"] or "")
        p_style = str(r["style"] or "")

        ov_cid: int | None = None
        ov_sum = ""
        ov_fills = False
        ov_needs_rebuild = False
        ov_key_q = ""
        ov_dob = ""
        ov_hand = ""
        ov_grip = ""
        ov_style = ""
        ov_note = ""
        if matched is not None:
            ov_cid = int(matched["correction_id"])
            ov_sum = _format_profile_override_summary(matched)
            ov_key_q = _profile_key_query(matched)
            raw_ov_dob = matched.get("dob")
            ov_dob = (
                raw_ov_dob.isoformat()
                if isinstance(raw_ov_dob, date)
                else (str(raw_ov_dob) if raw_ov_dob is not None else "")
            )
            ov_hand = str(matched.get("hand") or "")
            ov_grip = str(matched.get("grip") or "")
            ov_style = str(matched.get("style") or "")
            ov_note = str(matched.get("note") or "")
            ov_fills = bool(
                (ov_hand or p_hand) and (ov_grip or p_grip) and (ov_style or p_style)
            )
            raw_upd = matched.get("updated_at")
            upd_utc: datetime | None = None
            if isinstance(raw_upd, datetime):
                upd_utc = (
                    raw_upd.astimezone(UTC)
                    if raw_upd.tzinfo
                    else raw_upd.replace(tzinfo=UTC)
                )
            ov_needs_rebuild = (
                built_at_utc is None
                or upd_utc is None
                or upd_utc > built_at_utc
                or ov_fills
            )

        items.append(
            PendingProfileItem(
                player_sk=psk,
                ittf_id=iid,
                player_name=str(r["player_name"] or ""),
                country_code=str(r["country_code"] or ""),
                gender=str(r["gender"] or ""),
                dob=r["dob"].isoformat() if r.get("dob") is not None else "",
                hand=p_hand,
                grip=p_grip,
                style=p_style,
                matches_played=int(r["matches_played"] or 0),
                anchor_source_system=anc_sys,
                anchor_source_player_id=anc_pid,
                active_profile_id=ov_cid,
                active_profile_summary=ov_sum,
                active_profile_fills_missing=ov_fills,
                active_profile_needs_rebuild=ov_needs_rebuild,
                active_profile_key_query=ov_key_q,
                active_profile_key_label=ov_key_q,
                override_dob=ov_dob,
                override_hand=ov_hand,
                override_grip=ov_grip,
                override_style=ov_style,
                override_note=ov_note,
                is_wtt_blocked=psk in blocked_sks,
                active_identity_id=active_id_cid,
                active_identity_summary=active_id_sum,
                active_identity_unfetched=active_id_unfetched,
            )
        )
    return items, total, counts


def _format_identity_saved_badge(row: Mapping[str, Any]) -> str:
    kind = _classify_override_row(
        {
            "source_system": str(row.get("source_system") or ""),
            "source_player_id": str(row.get("source_player_id") or ""),
            "target_ittf_id": str(row.get("target_ittf_id") or ""),
            "target_source_system": str(row.get("target_source_system") or ""),
            "target_source_player_id": str(row.get("target_source_player_id") or ""),
        }
    )
    if kind == "wtt_link":
        return f"ittf:{row.get('target_ittf_id')}"
    if kind == "wtt_block":
        return "WTT blocked (NONE)"
    if kind == "cross_block":
        return "Cross-league blocked (NONE/NONE)"
    if kind == "dual_block":
        return "Dual blocked (NONE / NONE/NONE)"
    if kind == "cross_link":
        return f"{row.get('target_source_system')}:{row.get('target_source_player_id')}"
    if kind == "intra_merge":
        return f"merged -> {row.get('target_source_player_id')}"
    return "saved"


def fetch_pending_dashboard(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    built_at_utc: datetime | None = None,
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    include_health: bool = True,
    profile_filter: str = "all",
    include_unrated_profiles: bool = False,
) -> PendingDashboard:
    """Query all live pending items and read-only health warnings.

    ``include_health=False`` skips the fetch-failure and LIVE-match queries
    (about 3 s on the full warehouse); the Health tab loads them on its own.
    ``profile_filter`` and ``include_unrated_profiles`` pick which Player
    details rows are listed (see ``_fetch_pending_profiles``).
    """
    wtt_rows: list[dict[str, str]] = []
    cross_rows: list[dict[str, str]] = []
    intra_rows: list[dict[str, str]] = []
    identity_error: str | None = None
    handled_warning_nodes: set[str] = set()

    active_pi_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    active_merges_by_pair: dict[tuple[str, str, str], dict[str, Any]] = {}
    active_dup_dismissals: dict[tuple[str, str], dict[str, Any]] = {}
    if _regclass_exists(conn, "corrections.player_identity"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "player_identity", status="active"):
                src_s = str(rec.get("source_system") or "").lower()
                src_p = str(rec.get("source_player_id") or "")
                if src_s and src_p:
                    active_pi_by_key[(src_s, src_p)] = rec
                tgt_s = str(rec.get("target_source_system") or "").lower()
                tgt_p = str(rec.get("target_source_player_id") or "")
                if src_s and tgt_s == src_s and src_p and tgt_p:
                    a, b = sorted((src_p, tgt_p))
                    active_merges_by_pair[(src_s, a, b)] = rec
    if _regclass_exists(conn, "corrections.dismissal"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "dismissal", status="active"):
                if rec.get("check_name") == "players_possible_duplicates":
                    src_s = str(rec.get("source_system") or "").lower()
                    ikey = str(rec.get("item_key") or "")
                    if src_s and ikey:
                        active_dup_dismissals[(src_s, ikey)] = rec

    # 1. Player identity candidates (live compiled SQL from manifest).
    if metadata.manifest_available:
        try:
            specs = _cached_identity_warning_queries(manifest_path)
            if _regclass_exists(conn, "corrections.player_identity"):
                with _readonly_scope(conn):
                    existing_ov = _read_overrides_from_db(conn)
            else:
                existing_ov = []
            ov_sources, ov_targets = _build_override_ref_sets(existing_ov)
            for spec in specs:
                handled_warning_nodes.add(spec.node_name)
                cleaned = _clean_readonly_select(spec.sql_text)
                if cleaned is None:
                    continue
                raw_rows = _run_readonly_query(
                    conn,
                    sql.SQL(
                        "SELECT * FROM (\n{subquery}\n) AS _review_id LIMIT {lim};"
                    ).format(
                        subquery=sql.SQL(cleaned),
                        lim=sql.Literal(_SCORE_WARNING_ROW_CAP + 1),
                    ),
                )[:_SCORE_WARNING_ROW_CAP]
                if spec.review_type == "wtt_match":
                    wtt_rows.extend(_build_wtt_review_row(r) for r in raw_rows)
                elif spec.review_type == "cross_league_match":
                    cross_rows.extend(
                        _build_cross_league_review_row(r) for r in raw_rows
                    )
                elif spec.review_type == "intra_league_dup" and spec.league:
                    pids = sorted(
                        {
                            str(r.get("player_1_id") or "").strip()
                            for r in raw_rows
                            if str(r.get("player_1_id") or "").strip()
                        }
                        | {
                            str(r.get("player_2_id") or "").strip()
                            for r in raw_rows
                            if str(r.get("player_2_id") or "").strip()
                        }
                    )
                    with _readonly_scope(conn):
                        profiles = _fetch_league_player_enrichment(
                            conn, spec.league, pids
                        )
                    intra_rows.extend(
                        _build_intra_league_review_row(
                            spec.league, r, profiles, ov_sources, ov_targets
                        )
                        for r in raw_rows
                    )
        except Exception as exc:
            logger.warning(
                "Failed to run identity warning queries: %s", type(exc).__name__
            )
            identity_error = (
                "Identity checks could not run, so pairs to review may be "
                "missing here. Rebuild dbt, then reload this page."
            )
    else:
        identity_error = metadata.error

    def _active_kind(rec: Mapping[str, Any]) -> str:
        return _classify_override_row(
            {
                "source_system": str(rec.get("source_system") or ""),
                "source_player_id": str(rec.get("source_player_id") or ""),
                "target_ittf_id": str(rec.get("target_ittf_id") or ""),
                "target_source_system": str(rec.get("target_source_system") or ""),
                "target_source_player_id": str(
                    rec.get("target_source_player_id") or ""
                ),
            }
        )

    _annotate_wtt_target_profile(conn, wtt_rows)
    # The cross-league and duplicate checks only pair players of the same
    # gender, so the one gender value they return is both players' gender.
    for r in (*cross_rows, *intra_rows):
        r.setdefault("target_gender", r.get("gender", ""))

    # Annotate identity candidates with sibling counts & saved-needs-rebuild state.
    wtt_counts: dict[tuple[str, str], int] = {}
    for r in wtt_rows:
        k = (r["source_system"].lower(), r["source_id"])
        wtt_counts[k] = wtt_counts.get(k, 0) + 1
    for r in wtt_rows:
        k = (r["source_system"].lower(), r["source_id"])
        r["sibling_count"] = str(wtt_counts.get(k, 1))
        active = active_pi_by_key.get(k)
        saved_id = ""
        saved_summary = ""
        saved_unfetched = ""
        if active is not None:
            active_kind = _active_kind(active)
            # Every active override except standalone cross_block resolves or
            # supersedes WTT matching until dbt rebuilds.
            if active_kind in (
                "wtt_link",
                "wtt_block",
                "dual_block",
                "cross_link",
                "intra_merge",
            ):
                saved_id = str(active["correction_id"])
                saved_summary = _format_identity_saved_badge(active)
                if (
                    active_kind == "wtt_link"
                    and str(active.get("target_ittf_id") or "") in unfetched_wtt_ids
                ):
                    saved_unfetched = str(active.get("target_ittf_id") or "")
        r["saved_correction_id"] = saved_id
        r["saved_table"] = "player_identity" if saved_id else ""
        r["saved_summary"] = saved_summary
        r["saved_unfetched"] = saved_unfetched

    cross_counts: dict[tuple[str, str], int] = {}
    for r in cross_rows:
        if r.get("suggested_action") == "link_lower_to_higher":
            k = (r["source_system"].lower(), r["source_id"])
            cross_counts[k] = cross_counts.get(k, 0) + 1
    for r in cross_rows:
        k = (r["source_system"].lower(), r["source_id"])
        r["sibling_count"] = str(cross_counts.get(k, 1))
        active = active_pi_by_key.get(k)
        saved_id = ""
        saved_summary = ""
        saved_unfetched = ""
        sugg = r.get("suggested_action") or ""
        if active is not None:
            active_kind = _active_kind(active)
            if sugg in (
                "set_target_ittf_id_on_lower",
                "set_target_ittf_id_on_higher",
            ):
                resolved = active_kind in (
                    "wtt_link",
                    "wtt_block",
                    "dual_block",
                    "intra_merge",
                )
            else:
                resolved = active_kind in (
                    "cross_link",
                    "cross_block",
                    "dual_block",
                    "wtt_link",
                    "intra_merge",
                )
            if resolved:
                saved_id = str(active["correction_id"])
                saved_summary = _format_identity_saved_badge(active)
                if (
                    active_kind == "wtt_link"
                    and str(active.get("target_ittf_id") or "") in unfetched_wtt_ids
                ):
                    saved_unfetched = str(active.get("target_ittf_id") or "")
        if not saved_id and sugg == "link_lower_to_higher":
            tgt_k = (r["target_system"].lower(), r["target_id"])
            tgt_active = active_pi_by_key.get(tgt_k)
            if tgt_active is not None and _active_kind(tgt_active) in (
                "cross_block",
                "dual_block",
                "intra_merge",
            ):
                saved_id = str(tgt_active["correction_id"])
                saved_summary = _format_identity_saved_badge(tgt_active)
        r["saved_correction_id"] = saved_id
        r["saved_table"] = "player_identity" if saved_id else ""
        r["saved_summary"] = saved_summary
        r["saved_unfetched"] = saved_unfetched

    for r in intra_rows:
        lg = r["source_system"].lower()
        p1, p2 = sorted((r["source_id"], r["target_id"]))
        pair_key = f"{p1}|{p2}"
        merged = active_merges_by_pair.get((lg, p1, p2))
        dismissed = active_dup_dismissals.get((lg, pair_key))
        if merged is not None:
            r["saved_correction_id"] = str(merged["correction_id"])
            r["saved_table"] = "player_identity"
            r["saved_summary"] = (
                f"merged {merged['source_player_id']} -> "
                f"{merged['target_source_player_id']}"
            )
        elif dismissed is not None:
            r["saved_correction_id"] = str(dismissed["correction_id"])
            r["saved_table"] = "dismissal"
            r["saved_summary"] = "dismissed as distinct"
        else:
            r["saved_correction_id"] = ""
            r["saved_table"] = ""
            r["saved_summary"] = ""
        r["saved_unfetched"] = ""
        r["sibling_count"] = "1"

    unmatched_anchors_count = 0
    if _regclass_exists(conn, "intermediate.int_player_identity"):
        excl_filter = (
            sql.SQL("AND NOT COALESCE(is_mart_excluded, FALSE)")
            if _identity_has_mart_excluded(conn)
            else sql.SQL("")
        )
        # Count distinct unmatched clusters with at least one active row so
        # active lower-priority members (e.g. spain linked to a QUAL-only jtta
        # anchor) stay counted.
        cnt = _run_readonly_query(
            conn,
            sql.SQL(
                """
                SELECT COUNT(DISTINCT (anchor_source_system, anchor_source_player_id))
                    AS n
                FROM intermediate.int_player_identity
                WHERE ittf_id IS NULL
                  AND NOT is_wtt_blocked
                  {excl_filter};
                """
            ).format(excl_filter=excl_filter),
        )
        unmatched_anchors_count = int(cnt[0]["n"]) if cnt else 0

    # 2. Match score/format warning groups discovered dynamically via meta.review_ui.
    active_league_scores: dict[tuple[str, str], dict[str, Any]] = {}
    if _regclass_exists(conn, "corrections.league_match_score"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "league_match_score", status="active"):
                active_league_scores[
                    (
                        str(rec.get("source_system") or "").lower(),
                        str(rec.get("match_key") or ""),
                    )
                ] = rec
    active_wtt_scores: dict[tuple[int, str], dict[str, Any]] = {}
    if _regclass_exists(conn, "corrections.wtt_match_score"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "wtt_match_score", status="active"):
                active_wtt_scores[
                    (int(rec["event_id"]), str(rec.get("document_code") or ""))
                ] = rec
    active_score_dismissals: dict[tuple[str, str, str], dict[str, Any]] = {}
    if _regclass_exists(conn, "corrections.dismissal"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "dismissal", status="active"):
                active_score_dismissals[
                    (
                        str(rec.get("check_name") or "").lower(),
                        str(rec.get("source_system") or "").lower(),
                        str(rec.get("item_key") or ""),
                    )
                ] = rec

    league_cfg_by_name = {c.league: c for c in metadata.league_score_configs}
    score_groups: list[ScoreWarningGroup] = []
    for test in metadata.warning_tests:
        if test.tab != "scores":
            continue
        handled_warning_nodes.add(test.node_name)
        cleaned = _clean_readonly_select(test.sql_text)
        if cleaned is None:
            continue
        try:
            capped_sql = sql.SQL(
                "SELECT * FROM (\n{subquery}\n) AS _review_warn LIMIT {lim};"
            ).format(
                subquery=sql.SQL(cleaned),
                lim=sql.Literal(_SCORE_WARNING_ROW_CAP + 1),
            )
            res_rows = _run_readonly_query(conn, capped_sql)
            truncated = len(res_rows) > _SCORE_WARNING_ROW_CAP
            if truncated:
                res_rows = res_rows[:_SCORE_WARNING_ROW_CAP]
            cols = tuple(str(k) for k in res_rows[0]) if res_rows else ()

            lcfg = league_cfg_by_name.get(test.source_system)
            rids = sorted(
                {
                    str(r.get("rubber_id") or "").strip()
                    for r in res_rows
                    if str(r.get("rubber_id") or "").strip()
                }
            )
            rubber_ctx = _fetch_rubber_context(conn, lcfg, rids)

            meta_list: list[dict[str, Any]] = []
            for row in res_rows:
                key_parts = [
                    str(row.get(k)).strip()
                    for k in test.key_columns
                    if row.get(k) is not None and str(row.get(k)).strip() != ""
                ]
                item_key = "|".join(key_parts)
                mkey = str(
                    row.get("rubber_id") or row.get("document_code") or ""
                ).strip()
                raw_ev_id = (
                    row.get("event_id")
                    if row.get("event_id") is not None
                    else row.get("source_event_id")
                )
                ev_id_str = str(raw_ev_id).strip() if raw_ev_id is not None else ""
                disc, players, is_xg = rubber_ctx.get(mkey, ("", "", False))

                if test.source_system == "wtt":
                    can_override = bool(ev_id_str and mkey)
                elif lcfg is not None:
                    # Unknown discipline (e.g. minimal fixture without staging)
                    # defaults to allowing override; non-singles and excluded
                    # cross-gender rubbers are explicitly blocked.
                    can_override = (
                        bool(mkey)
                        and (not disc or disc == "singles")
                        and not (lcfg.exclude_cross_gender and is_xg)
                    )
                else:
                    can_override = bool(mkey) and (not disc or disc == "singles")

                saved_cid = ""
                saved_tbl = ""
                saved_sum = ""
                existing_override_summary = ""
                existing_result_code = ""
                existing_overall_scores = ""
                existing_results_game_scores = ""
                existing_note = ""

                dis_rec = active_score_dismissals.get(
                    (test.check_name.lower(), test.source_system.lower(), item_key)
                )
                lg_rec = (
                    active_league_scores.get((test.source_system.lower(), mkey))
                    if (test.source_system != "wtt" and mkey)
                    else None
                )
                wtt_rec = (
                    active_wtt_scores.get((int(ev_id_str), mkey))
                    if (test.source_system == "wtt" and ev_id_str.isdigit() and mkey)
                    else None
                )

                if lg_rec is not None:
                    existing_override_summary = _format_league_score_summary(lg_rec)
                    existing_result_code = str(lg_rec.get("result_code") or "")
                    existing_overall_scores = str(lg_rec.get("overall_scores") or "")
                    existing_results_game_scores = str(
                        lg_rec.get("results_game_scores") or ""
                    )
                    existing_note = str(lg_rec.get("note") or "")
                elif wtt_rec is not None:
                    existing_override_summary = _format_wtt_score_summary(wtt_rec)
                    existing_overall_scores = str(wtt_rec.get("overall_scores") or "")
                    existing_results_game_scores = str(
                        wtt_rec.get("results_game_scores") or ""
                    )
                    existing_note = str(wtt_rec.get("note") or "")

                if dis_rec is not None:
                    saved_cid = str(dis_rec["correction_id"])
                    saved_tbl = "dismissal"
                    saved_sum = "dismissed"
                elif lg_rec is not None and _league_score_clears_warning(
                    test.check_name, lg_rec
                ):
                    saved_cid = str(lg_rec["correction_id"])
                    saved_tbl = "league_match_score"
                    saved_sum = existing_override_summary
                elif wtt_rec is not None:
                    saved_cid = str(wtt_rec["correction_id"])
                    saved_tbl = "wtt_match_score"
                    saved_sum = existing_override_summary

                meta_list.append(
                    {
                        "item_key": item_key,
                        "match_key": mkey,
                        "event_id": ev_id_str,
                        "discipline": disc,
                        "players": players,
                        "can_override_score": can_override,
                        "saved_correction_id": saved_cid,
                        "saved_table": saved_tbl,
                        "saved_summary": saved_sum,
                        "existing_override_summary": existing_override_summary,
                        "existing_result_code": existing_result_code,
                        "existing_overall_scores": existing_overall_scores,
                        "existing_results_game_scores": existing_results_game_scores,
                        "existing_note": existing_note,
                    }
                )

            score_groups.append(
                ScoreWarningGroup(
                    node_name=test.node_name,
                    check_name=test.check_name,
                    source_system=test.source_system,
                    source_label=format_source_label(test.source_system),
                    description=test.description,
                    key_columns=test.key_columns,
                    columns=cols,
                    rows=tuple(res_rows),
                    row_meta=tuple(meta_list),
                    truncated=truncated,
                )
            )
        except Exception as exc:
            logger.warning(
                "Score warning query %s failed: %s",
                test.node_name,
                type(exc).__name__,
            )
            score_groups.append(
                ScoreWarningGroup(
                    node_name=test.node_name,
                    check_name=test.check_name,
                    source_system=test.source_system,
                    source_label=format_source_label(test.source_system),
                    description=test.description,
                    key_columns=test.key_columns,
                    columns=(),
                    rows=(),
                    error="Query unavailable until dbt models are built.",
                )
            )

    # 3. Pending senior WTT event sponsors.
    pending_sponsors = _fetch_pending_sponsors(conn)
    missing_sponsor_rels = _missing_sponsor_relations(conn)
    sponsors_error = (
        "Sponsors could not be checked because "
        + ", ".join(missing_sponsor_rels)
        + " is missing."
        if missing_sponsor_rels
        else None
    )

    # 4. Pending player profiles (top 50 ranked by matches played).
    if profile_filter not in PROFILE_FILTERS:
        profile_filter = "all"
    pending_profiles, pending_profiles_total, profile_counts = _fetch_pending_profiles(
        conn,
        built_at_utc=built_at_utc,
        active_pi_by_key=active_pi_by_key,
        unfetched_wtt_ids=unfetched_wtt_ids,
        profile_filter=profile_filter,
        include_unrated=include_unrated_profiles,
        limit=50,
    )

    # 5. Read-only pipeline health (fetch failures, LIVE matches, other dbt warns).
    active_failures: list[FailedFetch] = []
    live_matches: list[LiveMatch] = []
    if include_health:
        ingest_schemas = _discover_ingest_schemas(conn)
        with _readonly_scope(conn):
            for label, schema in ingest_schemas:
                src_failures, _ = _fetch_active_failures(conn, label, schema)
                active_failures.extend(src_failures)
            live_matches = list(_fetch_live_matches(conn))
    dbt_summary = _cached_dbt_run_results(run_results_path, manifest_path)
    # Failures and errors get their own Build errors section; Pipeline keeps
    # the other warnings.
    build_errors = load_build_errors(conn, dbt_summary, manifest_path)
    wtt_dups: tuple[WttDuplicatePairView, ...] = ()
    wtt_dups_error: str | None = None
    try:
        wtt_dups = _fetch_wtt_duplicate_candidates(conn)
    except Exception as exc:
        logger.warning(
            "Failed to load WTT duplicate candidates: %s", type(exc).__name__
        )
        wtt_dups_error = (
            f"Could not load WTT duplicate candidates ({type(exc).__name__})."
        )
    other_warnings = [
        item
        for item in dbt_summary.items
        if item.node not in handled_warning_nodes
        and item.node != "assert_wtt_dim_matches_live_count"
        and item.status not in ("fail", "error")
    ]

    return PendingDashboard(
        identity_wtt=tuple(wtt_rows),
        identity_cross_league=tuple(cross_rows),
        identity_intra_league=tuple(intra_rows),
        unmatched_anchors_count=unmatched_anchors_count,
        identity_error=identity_error,
        score_groups=tuple(score_groups),
        pending_sponsors=tuple(pending_sponsors),
        sponsors_error=sponsors_error,
        pending_profiles=tuple(pending_profiles),
        pending_profiles_total=pending_profiles_total,
        active_failures=tuple(active_failures),
        live_matches=tuple(live_matches),
        other_dbt_warnings=tuple(other_warnings),
        build_errors=build_errors,
        wtt_duplicates=wtt_dups,
        wtt_duplicates_error=wtt_dups_error,
        dbt_summary=dbt_summary,
        health_checked=include_health,
        profile_counts=profile_counts,
        profile_filter=profile_filter,
        # Without match counts every gap is listed (see _fetch_pending_profiles).
        profile_include_unrated=(
            include_unrated_profiles or not profile_counts.match_counts_available
        ),
    )


def _wtt_name_tokens(name: str) -> frozenset[str]:
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    cleaned = re.sub(r"[^a-z0-9]+", " ", folded.lower()).strip()
    return frozenset(t for t in cleaned.split() if len(t) >= 2)


def _fetch_wtt_duplicate_candidates(
    conn: Connection[Any],
) -> tuple[WttDuplicatePairView, ...]:
    """List WTT pairs with identical (dob, gender, org) and exact/overlapping names."""
    if not _regclass_exists(conn, "marts_wtt.dim_players"):
        return ()

    aliased_ids: set[str] = set()
    if _regclass_exists(conn, "corrections.wtt_player_alias"):
        for r in _run_readonly_query(
            conn,
            "SELECT alias_ittf_id::text AS id FROM corrections.wtt_player_alias "
            "WHERE status = 'active';",
        ):
            aliased_ids.add(str(r["id"]))

    dismissed_keys: set[str] = set()
    if _regclass_exists(conn, "corrections.dismissal"):
        for r in _run_readonly_query(
            conn,
            "SELECT item_key FROM corrections.dismissal "
            "WHERE status = 'active' AND check_name = 'wtt_possible_duplicates' "
            "AND source_system = 'wtt';",
        ):
            dismissed_keys.add(str(r["item_key"]))

    senior_counts: dict[str, int] = {}
    if _regclass_exists(conn, "marts_wtt.fct_senior_singles_matches"):
        for r in _run_readonly_query(
            conn,
            """
            SELECT player_id::text AS id, count(*) AS cnt
            FROM (
                SELECT p1_player_id AS player_id
                FROM marts_wtt.fct_senior_singles_matches
                UNION ALL
                SELECT p2_player_id
                FROM marts_wtt.fct_senior_singles_matches
            ) t
            GROUP BY 1;
            """,
        ):
            senior_counts[str(r["id"])] = int(r["cnt"])

    rows = _run_readonly_query(
        conn,
        """
        SELECT
            a.ittf_id AS id_a,
            a.player_name AS name_a,
            a.hand AS hand_a,
            a.grip AS grip_a,
            a.style AS style_a,
            (a.head_shot IS NOT NULL AND btrim(a.head_shot) <> '') AS has_photo_a,
            b.ittf_id AS id_b,
            b.player_name AS name_b,
            b.hand AS hand_b,
            b.grip AS grip_b,
            b.style AS style_b,
            (b.head_shot IS NOT NULL AND btrim(b.head_shot) <> '') AS has_photo_b,
            a.organization_code AS org,
            a.gender,
            extract(year from a.dob)::int::text AS birth_year
        FROM marts_wtt.dim_players AS a
        INNER JOIN marts_wtt.dim_players AS b
            ON a.ittf_id < b.ittf_id
           AND a.dob IS NOT NULL
           AND a.dob = b.dob
           AND a.gender IN ('M', 'F')
           AND a.gender = b.gender
           AND a.organization_code IS NOT NULL
           AND a.organization_code = b.organization_code;
        """,
    )

    def _bio(hand: Any, grip: Any, style: Any) -> str:
        bits = [str(v).strip() for v in (hand, grip, style) if v]
        return " / ".join(bits) if bits else "-"

    out: list[WttDuplicatePairView] = []
    for r in rows:
        id_a = str(r["id_a"])
        id_b = str(r["id_b"])
        if id_a in aliased_ids or id_b in aliased_ids:
            continue
        pair_key = "|".join(sorted((id_a, id_b)))
        if pair_key in dismissed_keys:
            continue
        name_a = str(r["name_a"] or "")
        name_b = str(r["name_b"] or "")
        tok_a = _wtt_name_tokens(name_a)
        tok_b = _wtt_name_tokens(name_b)
        if not tok_a or not tok_b:
            continue
        if tok_a == tok_b:
            reason = "exact_name"
        elif tok_a & tok_b:
            reason = "name_overlap"
        else:
            continue
        out.append(
            WttDuplicatePairView(
                id_a=id_a,
                name_a=name_a,
                senior_a=senior_counts.get(id_a, 0),
                bio_a=_bio(r["hand_a"], r["grip_a"], r["style_a"]),
                id_b=id_b,
                name_b=name_b,
                senior_b=senior_counts.get(id_b, 0),
                bio_b=_bio(r["hand_b"], r["grip_b"], r["style_b"]),
                org=str(r["org"] or ""),
                gender=str(r["gender"] or ""),
                birth_year=str(r["birth_year"] or ""),
                match_reason=reason,
                has_photo_a=bool(r.get("has_photo_a")),
                has_photo_b=bool(r.get("has_photo_b")),
            )
        )

    out.sort(
        key=lambda p: (
            0 if p.match_reason == "exact_name" else 1,
            0 if (p.senior_a > 0 and p.senior_b > 0) else 1,
            -(p.senior_a + p.senior_b),
            p.org,
            p.id_a,
        )
    )
    return tuple(out)


@dataclass(frozen=True, slots=True)
class DoneRowView:
    """One formatted row displayed on the Done (history) tab."""

    table_name: str
    table_label: str
    correction_id: int
    status: str
    applied_state: str  # "applied", "pending_rebuild", "reverted", "unknown"
    key_summary: str
    context_label: str
    value_summary: str
    note: str
    updated_at: str
    updated_at_sort: float
    raw_fields: dict[str, str] = field(default_factory=dict)
    unfetched_wtt_id: str = ""


@dataclass(frozen=True, slots=True)
class DonePageData:
    """Filtered, paginated payload for the Saved fixes tab (/done)."""

    selected_table: str
    selected_status: str
    query: str
    page: int
    page_size: int
    total_matching: int
    total_pages: int
    rows: tuple[DoneRowView, ...]
    counts_by_table: dict[str, int]


def _enrich_done_lookups(
    conn: Connection[Any],
) -> tuple[dict[int, str], dict[str, str], dict[tuple[str, str], str]]:
    """Fetch lightweight event/player display labels for the Saved fixes tab."""
    event_names: dict[int, str] = {}
    if _regclass_exists(conn, "marts_wtt.dim_events"):
        for r in _run_readonly_query(
            conn,
            "SELECT source_event_id::bigint AS eid, event_name "
            "FROM marts_wtt.dim_events;",
        ):
            event_names[int(r["eid"])] = str(r["event_name"] or "")

    ittf_names: dict[str, str] = {}
    if _regclass_exists(conn, "intermediate_wtt.int_wtt_player_catalog"):
        for r in _run_readonly_query(
            conn,
            "SELECT ittf_id, player_name "
            "FROM intermediate_wtt.int_wtt_player_catalog "
            "WHERE ittf_id IS NOT NULL;",
        ):
            ittf_names[str(r["ittf_id"])] = str(r["player_name"] or "")
    if _regclass_exists(conn, "marts.dim_players"):
        for r in _run_readonly_query(
            conn,
            "SELECT ittf_id, player_name FROM marts.dim_players "
            "WHERE ittf_id IS NOT NULL;",
        ):
            ittf_names[str(r["ittf_id"])] = str(r["player_name"] or "")

    source_player_names: dict[tuple[str, str], str] = {}
    if _regclass_exists(conn, "intermediate.int_player_identity"):
        for r in _run_readonly_query(
            conn,
            """
            SELECT
                source_system,
                canonical_source_player_id,
                COALESCE(wtt_player_name, anchor_full_name, source_full_name, '')
                    AS display_name
            FROM intermediate.int_player_identity;
            """,
        ):
            source_player_names[
                (str(r["source_system"]), str(r["canonical_source_player_id"]))
            ] = str(r["display_name"] or "")

    return event_names, ittf_names, source_player_names


def _format_done_row(
    table: str,
    row: Mapping[str, Any],
    *,
    built_at_utc: datetime | None,
    partial_build: bool = False,
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    event_names: Mapping[int, str],
    ittf_names: Mapping[str, str],
    source_player_names: Mapping[tuple[str, str], str],
) -> DoneRowView:
    status = str(row.get("status") or "active")
    raw_updated = row.get("updated_at")
    updated_utc: datetime | None = None
    if isinstance(raw_updated, datetime):
        updated_utc = (
            raw_updated.astimezone(UTC)
            if raw_updated.tzinfo
            else raw_updated.replace(tzinfo=UTC)
        )

    if status != "active":
        applied_state = "reverted"
    elif built_at_utc is None or updated_utc is None:
        applied_state = "unknown"
    elif updated_utc > built_at_utc:
        applied_state = "pending_rebuild"
    elif partial_build:
        applied_state = "partial_build"
    else:
        applied_state = "applied"

    key_summary = ""
    context_label = ""
    value_parts: list[str] = []
    raw_fields: dict[str, str] = {}
    unfetched_wtt_id = ""

    if table == "player_identity":
        src = str(row.get("source_system") or "")
        spid = str(row.get("source_player_id") or "")
        key_summary = f"{src}:{spid}"
        context_label = source_player_names.get((src, spid), "")
        ittf = row.get("target_ittf_id")
        tsys = row.get("target_source_system")
        tpid = row.get("target_source_player_id")
        raw_fields = {
            "source_system": src,
            "source_player_id": spid,
            "target_ittf_id": str(ittf) if ittf is not None else "",
            "target_source_system": str(tsys) if tsys is not None else "",
            "target_source_player_id": str(tpid) if tpid is not None else "",
            "note": str(row.get("note") or ""),
        }
        if ittf:
            ittf_s = str(ittf)
            tname = ittf_names.get(ittf_s, "")
            suffix = f" ({tname})" if tname else ""
            value_parts.append(f"ittf:{ittf_s}{suffix}")
            if status == "active" and ittf_s in unfetched_wtt_ids:
                unfetched_wtt_id = ittf_s
        if tsys and tpid:
            tname = source_player_names.get((str(tsys), str(tpid)), "")
            suffix = f" ({tname})" if tname else ""
            value_parts.append(f"{tsys}:{tpid}{suffix}")
    elif table == "player_profile":
        raw_dob = row.get("dob")
        dob_str = (
            raw_dob.isoformat()
            if isinstance(raw_dob, date)
            else (str(raw_dob) if raw_dob is not None else "")
        )
        if row.get("ittf_id"):
            iid = str(row["ittf_id"])
            key_summary = f"ittf:{iid}"
            context_label = ittf_names.get(iid, "")
        else:
            src = str(row.get("source_system") or "")
            spid = str(row.get("source_player_id") or "")
            key_summary = f"{src}:{spid}"
            context_label = source_player_names.get((src, spid), "")
        raw_fields = {
            "ittf_id": str(row.get("ittf_id") or ""),
            "source_system": str(row.get("source_system") or ""),
            "source_player_id": str(row.get("source_player_id") or ""),
            "dob": dob_str,
            "hand": str(row.get("hand") or ""),
            "grip": str(row.get("grip") or ""),
            "style": str(row.get("style") or ""),
            "note": str(row.get("note") or ""),
        }
        for col in ("dob", "hand", "grip", "style"):
            val = row.get(col)
            if val is not None:
                val_str = val.isoformat() if hasattr(val, "isoformat") else str(val)
                value_parts.append(f"{col}={val_str}")
    elif table == "event_sponsor":
        eid = int(row["event_id"])
        key_summary = f"event:{eid}"
        context_label = event_names.get(eid, "")
        raw_fields = {
            "event_id": str(eid),
            "table_sponsor": str(row.get("table_sponsor") or ""),
            "ball_sponsor": str(row.get("ball_sponsor") or ""),
            "table_sponsor_source": str(row.get("table_sponsor_source") or ""),
            "note": str(row.get("note") or ""),
        }
        if row.get("table_sponsor"):
            src_tag = row.get("table_sponsor_source")
            tag_str = f" [{src_tag}]" if src_tag else ""
            value_parts.append(f"table={row['table_sponsor']}{tag_str}")
        if row.get("ball_sponsor"):
            value_parts.append(f"ball={row['ball_sponsor']}")
    elif table == "league_match_score":
        src = str(row.get("source_system") or "")
        mkey = str(row.get("match_key") or "")
        key_summary = f"{src}:{mkey}"
        raw_fields = {
            "source_system": src,
            "match_key": mkey,
            "tie_id": str(row.get("tie_id") or ""),
            "rubber_ordinal": (
                str(row["rubber_ordinal"])
                if row.get("rubber_ordinal") is not None
                else ""
            ),
            "overall_scores": str(row.get("overall_scores") or ""),
            "results_game_scores": str(row.get("results_game_scores") or ""),
            "result_code": str(row.get("result_code") or ""),
            "note": str(row.get("note") or ""),
        }
        if row.get("tie_id") is not None:
            ord_str = (
                f" #{row['rubber_ordinal']}"
                if row.get("rubber_ordinal") is not None
                else ""
            )
            context_label = f"tie {row['tie_id']}{ord_str}"
        for col in ("result_code", "overall_scores", "results_game_scores"):
            if row.get(col):
                value_parts.append(f"{col}={row[col]}")
    elif table == "wtt_match_score":
        eid = int(row["event_id"])
        doc = str(row.get("document_code") or "")
        key_summary = f"{eid}:{doc}"
        context_label = event_names.get(eid, "")
        raw_fields = {
            "event_id": str(eid),
            "document_code": doc,
            "overall_scores": str(row.get("overall_scores") or ""),
            "results_game_scores": str(row.get("results_game_scores") or ""),
            "note": str(row.get("note") or ""),
        }
        for col in ("overall_scores", "results_game_scores"):
            if row.get(col):
                value_parts.append(f"{col}={row[col]}")
    elif table == "wtt_match_format":
        key_summary = str(row.get("override_id") or "")
        eid = int(row["event_id"])
        context_label = event_names.get(eid, f"event {eid}")
        raw_team = row.get("is_team_rubber")
        raw_fields = {
            "override_id": key_summary,
            "event_id": str(eid),
            "discipline": str(row.get("discipline") or ""),
            "is_team_rubber": (
                "" if raw_team is None else ("true" if raw_team else "false")
            ),
            "round_code": str(row.get("round_code") or ""),
            "document_code": str(row.get("document_code") or ""),
            "match_format": str(row.get("match_format") or ""),
            "scoring_rule": str(row.get("scoring_rule") or "games_won"),
            "note": str(row.get("note") or ""),
        }
        scope_bits = [f"event={eid}"]
        for col in ("discipline", "round_code", "document_code"):
            if row.get(col):
                scope_bits.append(f"{col}={row[col]}")
        if raw_team is not None:
            scope_bits.append(f"team={'true' if raw_team else 'false'}")
        fmt_bits = [str(row.get("match_format") or "")]
        if row.get("best_of") is not None:
            fmt_bits.append(f"bo{row['best_of']}")
        if row.get("scheduled_games") is not None:
            fmt_bits.append(f"sched={row['scheduled_games']}")
        scoring = str(row.get("scoring_rule") or "").strip()
        if scoring:
            fmt_bits.append(scoring)
        value_parts.append(" ".join(fmt_bits) + " (" + ", ".join(scope_bits) + ")")
    elif table == "wtt_match_player":
        eid = int(row["event_id"])
        doc = str(row.get("document_code") or "")
        side = row.get("player_side")
        key_summary = f"{eid}:{doc}:p{side}"
        context_label = event_names.get(eid, f"event {eid}")
        wrong_id = str(row.get("wrong_player_id") or "")
        correct_id = str(row.get("correct_player_id") or "")
        value_parts.append(
            f"p{side}: {wrong_id} -> {correct_id}"
            + (f" ({ittf_names[correct_id]})" if correct_id in ittf_names else "")
        )
        raw_fields = {
            "event_id": str(eid),
            "document_code": doc,
            "player_side": str(side or ""),
            "wrong_player_id": wrong_id,
            "correct_player_id": correct_id,
            "note": str(row.get("note") or ""),
        }
    elif table == "wtt_player_alias":
        alias_id = str(row.get("alias_ittf_id") or "")
        canon_id = str(row.get("canonical_ittf_id") or "")
        key_summary = alias_id
        context_label = "WTT duplicate merge"
        alias_lbl = (
            f"{alias_id} ({ittf_names[alias_id]})"
            if alias_id in ittf_names
            else alias_id
        )
        canon_lbl = (
            f"{canon_id} ({ittf_names[canon_id]})"
            if canon_id in ittf_names
            else canon_id
        )
        value_parts.append(f"{alias_lbl} -> {canon_lbl}")
        raw_fields = {
            "alias_ittf_id": alias_id,
            "canonical_ittf_id": canon_id,
            "note": str(row.get("note") or ""),
        }
    elif table == "wtt_deduced_match":
        eid = int(row["event_id"])
        doc = str(row.get("document_code") or "")
        key_summary = f"{eid}:{doc}"
        context_label = event_names.get(eid, f"event {eid}")
        p1_id = str(row.get("p1_player_id") or "")
        p2_id = str(row.get("p2_player_id") or "")
        p1_lbl = ittf_names.get(p1_id, p1_id)
        p2_lbl = ittf_names.get(p2_id, p2_id)
        w_side = int(row.get("winner_side") or 0)
        winner_lbl = p1_lbl if w_side == 1 else p2_lbl
        value_parts.append(
            f"{p1_lbl} vs {p2_lbl} (winner: {winner_lbl}; {row.get('match_date')})"
        )
        raw_fields = {
            "event_id": str(eid),
            "document_code": doc,
            "gender_category": str(row.get("gender_category") or ""),
            "raw_round_token": str(row.get("raw_round_token") or ""),
            "match_date": str(row.get("match_date") or ""),
            "match_format": str(row.get("match_format") or ""),
            "best_of": str(row.get("best_of") or ""),
            "p1_player_id": p1_id,
            "p2_player_id": p2_id,
            "winner_side": str(w_side),
            "note": str(row.get("note") or ""),
        }
    elif table == "dismissal":
        key_summary = f"{row.get('source_system')}:{row.get('item_key')}"
        context_label = str(row.get("check_name") or "")
        value_parts.append("dismissed")
        raw_fields = {
            "check_name": context_label,
            "source_system": str(row.get("source_system") or ""),
            "item_key": str(row.get("item_key") or ""),
            "note": str(row.get("note") or ""),
        }

    return DoneRowView(
        table_name=table,
        table_label=TABLE_LABELS.get(table, table),
        correction_id=int(row["correction_id"]),
        status=status,
        applied_state=applied_state,
        key_summary=key_summary,
        context_label=context_label,
        value_summary="; ".join(value_parts) if value_parts else "-",
        note=str(row.get("note") or ""),
        updated_at=(updated_utc.strftime("%Y-%m-%d %H:%M UTC") if updated_utc else "-"),
        updated_at_sort=updated_utc.timestamp() if updated_utc else 0.0,
        raw_fields=raw_fields,
        unfetched_wtt_id=unfetched_wtt_id,
    )


def fetch_done_page(
    conn: Connection[Any],
    *,
    built_at_utc: datetime | None,
    last_run_was_partial: bool = False,
    uncovered_sources: frozenset[str] = frozenset(),
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    table: str = "all",
    status: str = "active",
    query: str = "",
    page: int = 1,
    page_size: int = 50,
) -> DonePageData:
    """Fetch filtered, searchable, paginated corrections history."""
    selected_table = table if table in TABLE_SPECS else "all"
    selected_status = status if status in {"active", "reverted", "all"} else "active"
    cleaned_query = query.strip()
    query_lower = cleaned_query.lower()
    id_match = _FIX_ID_QUERY_RE.fullmatch(cleaned_query)
    id_query = int(id_match.group(1)) if id_match else None

    event_names, ittf_names, source_player_names = _enrich_done_lookups(conn)
    counts_by_table: dict[str, int] = dict.fromkeys(CORRECTION_TABLES, 0)
    all_views: list[DoneRowView] = []

    target_tables = CORRECTION_TABLES if selected_table == "all" else (selected_table,)
    status_arg: str | None = None if selected_status == "all" else selected_status

    def _row_partial(tbl_name: str, rec: Mapping[str, Any]) -> bool:
        if not last_run_was_partial:
            return False
        if tbl_name in {
            "event_sponsor",
            "wtt_match_score",
            "wtt_match_format",
            "wtt_match_player",
            "wtt_deduced_match",
            "wtt_player_alias",
        }:
            return "wtt" in uncovered_sources
        if tbl_name in {"league_match_score", "dismissal", "player_identity"}:
            src_val = str(rec.get("source_system") or "").lower()
            return src_val in uncovered_sources or (
                tbl_name == "player_identity" and "wtt" in uncovered_sources
            )
        if tbl_name == "player_profile":
            src_val = (
                "wtt"
                if rec.get("ittf_id") is not None
                else str(rec.get("source_system") or "").lower()
            )
            return src_val in uncovered_sources
        return False

    for tbl in CORRECTION_TABLES:
        if not _regclass_exists(conn, f"corrections.{tbl}"):
            continue
        with _readonly_scope(conn):
            rows = list_corrections(conn, tbl, status=status_arg)
        views = [
            _format_done_row(
                tbl,
                r,
                built_at_utc=built_at_utc,
                partial_build=_row_partial(tbl, r),
                unfetched_wtt_ids=unfetched_wtt_ids,
                event_names=event_names,
                ittf_names=ittf_names,
                source_player_names=source_player_names,
            )
            for r in rows
        ]
        if query_lower:
            filtered_views: list[DoneRowView] = []
            for v in views:
                # Never match player_profile search against exact DOB values so
                # birth dates cannot be probed via GET query strings.
                searchable_val = (
                    " ".join(
                        v.raw_fields.get(k, "")
                        for k in ("hand", "grip", "style")
                        if v.raw_fields.get(k)
                    ).lower()
                    if v.table_name == "player_profile"
                    else v.value_summary.lower()
                )
                if id_query is not None:
                    # "#216" finds exactly fix 216 (History links here), not
                    # a note or label that happens to contain "#216".
                    if v.correction_id == id_query:
                        filtered_views.append(v)
                    continue
                if (
                    query_lower in v.key_summary.lower()
                    or query_lower in v.context_label.lower()
                    or query_lower in searchable_val
                    or query_lower in v.note.lower()
                    or query_lower in v.table_label.lower()
                ):
                    filtered_views.append(v)
            views = filtered_views
        counts_by_table[tbl] = len(views)
        if tbl in target_tables:
            all_views.extend(views)

    all_views.sort(
        key=lambda v: (v.updated_at_sort, v.correction_id),
        reverse=True,
    )
    total_matching = len(all_views)
    total_pages = max(1, (total_matching + page_size - 1) // page_size)
    safe_page = max(1, min(page, total_pages))
    start = (safe_page - 1) * page_size
    page_rows = all_views[start : start + page_size]

    return DonePageData(
        selected_table=selected_table,
        selected_status=selected_status,
        query=cleaned_query,
        page=safe_page,
        page_size=page_size,
        total_matching=total_matching,
        total_pages=total_pages,
        rows=tuple(page_rows),
        counts_by_table=counts_by_table,
    )


@dataclass(frozen=True, slots=True)
class LogDiffItem:
    """One field change rendered on the History tab (/log)."""

    field: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class LogEntryView:
    """One DOB-redacted entry from ``corrections.change_log``."""

    log_id: int
    logged_at: str
    table_name: str
    table_label: str
    row_id: int | None
    row_key: str
    action: str
    note: str
    diffs: tuple[LogDiffItem, ...]


@dataclass(frozen=True, slots=True)
class LogPageData:
    """Filtered, paginated audit log payload for the History tab (/log)."""

    selected_table: str
    selected_action: str
    page: int
    page_size: int
    total_matching: int
    total_pages: int
    entries: tuple[LogEntryView, ...]


_LOG_ALLOWED_TABLES = frozenset((*CORRECTION_TABLES, "snapshot"))
_LOG_ALLOWED_ACTIONS = frozenset(
    {"insert", "update", "revert", "reactivate", "promote", "delete", "restore"}
)
_LOG_SKIP_DIFF_COLS = frozenset({"correction_id", "created_at", "updated_at"})
# "#216" on Saved fixes means fix 216 only.
_FIX_ID_QUERY_RE = re.compile(r"#(\d{1,18})")
# Stored status values in the words the pages use.
_LOG_STATUS_WORDS = {"active": "Active", "reverted": "Undone"}


def _safe_log_val(key: str, val: Any) -> str:
    if _is_sensitive_column(key):
        return "[redacted]" if val is not None else ""
    if val is None:
        return ""
    return str(val)


def _compute_log_diffs(
    before_row: Any,
    after_row: Any,
) -> tuple[LogDiffItem, ...]:
    before = before_row if isinstance(before_row, Mapping) else {}
    after = after_row if isinstance(after_row, Mapping) else {}
    all_keys = [
        k
        for k in dict.fromkeys((*before.keys(), *after.keys()))
        if k not in _LOG_SKIP_DIFF_COLS
    ]
    diffs: list[LogDiffItem] = []
    for key in all_keys:
        b_val = _safe_log_val(key, before.get(key))
        a_val = _safe_log_val(key, after.get(key))
        if b_val == a_val:
            continue
        if key == "status":
            if not before:
                # A new row is always active; the action already says "Saved".
                continue
            b_val = _LOG_STATUS_WORDS.get(b_val, b_val)
            a_val = _LOG_STATUS_WORDS.get(a_val, a_val)
        diffs.append(LogDiffItem(field=key, before=b_val, after=a_val))
    return tuple(diffs)


def fetch_log_page(
    conn: Connection[Any],
    *,
    table: str = "all",
    action: str = "all",
    page: int = 1,
    page_size: int = 50,
) -> LogPageData:
    """Fetch filtered, paginated DOB-redacted ``corrections.change_log`` rows."""
    selected_table = table if table in _LOG_ALLOWED_TABLES else "all"
    selected_action = action if action in _LOG_ALLOWED_ACTIONS else "all"
    if not _regclass_exists(conn, "corrections.change_log"):
        return LogPageData(
            selected_table=selected_table,
            selected_action=selected_action,
            page=1,
            page_size=page_size,
            total_matching=0,
            total_pages=1,
            entries=(),
        )

    where_clauses: list[sql.Composable] = []
    params: list[Any] = []
    if selected_table != "all":
        where_clauses.append(sql.SQL("table_name = %s"))
        params.append(selected_table)
    if selected_action != "all":
        where_clauses.append(sql.SQL("action = %s"))
        params.append(selected_action)

    where_sql = (
        sql.SQL("WHERE ") + sql.SQL(" AND ").join(where_clauses)
        if where_clauses
        else sql.SQL("")
    )
    cnt_rows = _run_readonly_query(
        conn,
        sql.SQL("SELECT COUNT(*) AS n FROM corrections.change_log {w};").format(
            w=where_sql
        ),
        params,
    )
    total = int(cnt_rows[0]["n"]) if cnt_rows else 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    safe_page = max(1, min(page, total_pages))
    offset = (safe_page - 1) * page_size

    raw_entries = _run_readonly_query(
        conn,
        sql.SQL(
            """
            SELECT
                log_id,
                table_name,
                correction_id,
                action,
                row_key,
                before_row,
                after_row,
                note,
                changed_at
            FROM corrections.change_log
            {w}
            ORDER BY log_id DESC
            LIMIT %s OFFSET %s;
            """
        ).format(w=where_sql),
        [*params, page_size, offset],
    )
    entries: list[LogEntryView] = []
    for r in raw_entries:
        ts = r.get("changed_at")
        ts_str = (
            ts.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
            if isinstance(ts, datetime)
            else "-"
        )
        tname = str(r["table_name"])
        raw_cid = r.get("correction_id")
        entries.append(
            LogEntryView(
                log_id=int(r["log_id"]),
                logged_at=ts_str,
                table_name=tname,
                table_label=TABLE_LABELS.get(tname, tname),
                row_id=int(raw_cid) if raw_cid is not None else None,
                row_key=str(r.get("row_key") or ""),
                action=str(r["action"]),
                note=str(r.get("note") or ""),
                diffs=_compute_log_diffs(r.get("before_row"), r.get("after_row")),
            )
        )

    return LogPageData(
        selected_table=selected_table,
        selected_action=selected_action,
        page=safe_page,
        page_size=page_size,
        total_matching=total,
        total_pages=total_pages,
        entries=tuple(entries),
    )


@dataclass(frozen=True, slots=True)
class FindPlayerResult:
    """One player hit on the Search tab."""

    player_sk: int
    ittf_id: str
    source_keys: str
    player_name: str
    country_code: str
    gender: str
    dob: str
    hand: str
    grip: str
    style: str
    has_profile_override: bool
    matches_played: int = 0
    anchor_source_system: str = ""
    anchor_source_player_id: str = ""
    is_wtt_blocked: bool = False
    active_identity_id: int | None = None
    active_identity_summary: str = ""
    active_identity_unfetched: str = ""
    active_profile_id: int | None = None
    active_profile_summary: str = ""
    active_profile_key_query: str = ""
    active_profile_key_label: str = ""
    override_dob: str = ""
    override_hand: str = ""
    override_grip: str = ""
    override_style: str = ""
    override_note: str = ""


@dataclass(frozen=True, slots=True)
class FindEventResult:
    """One event hit on the Search tab."""

    source_system: str
    source_event_id: str
    event_name: str
    start_date: str
    event_type: str
    ball_sponsor: str
    table_sponsor: str
    senior_singles_matches: int
    has_sponsor_override: bool
    active_sponsor_id: int | None = None
    active_sponsor_summary: str = ""
    active_table_sponsor: str = ""
    active_ball_sponsor: str = ""
    active_formats: tuple[tuple[int, str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class FindMatchResult:
    """One match or rubber hit on the Search tab (includes youth and doubles)."""

    source_system: str
    source_event_id: str
    match_key: str
    event_or_season: str
    start_date: str
    discipline: str
    is_youth: bool
    players: str
    score: str
    result_status: str
    has_score_override: bool
    has_format_override: bool
    is_team_rubber: bool = False
    round_code: str = ""
    active_score_id: int | None = None
    active_score_table: str = ""
    active_score_summary: str = ""
    active_overall_scores: str = ""
    active_results_game_scores: str = ""
    active_result_code: str = ""
    active_score_note: str = ""
    active_format_id: int | None = None
    active_format_override_id: str = ""
    active_format_summary: str = ""
    active_format_is_event_wide: bool = False


@dataclass(frozen=True, slots=True)
class FindDirectoryResult:
    """One WTT/ITTF player directory hit on the Search tab."""

    ittf_id: str
    player_name: str
    country_code: str
    country_name: str
    gender: str
    dob: str
    hand: str
    grip: str
    in_warehouse: bool = False


@dataclass(frozen=True, slots=True)
class FindPageData:
    """Search results payload for the Search tab (/find)."""

    scope: str
    query: str
    source: str
    available_sources: tuple[str, ...]
    unmatched_only: bool = False
    truncated: bool = False
    players: tuple[FindPlayerResult, ...] = ()
    directory: tuple[FindDirectoryResult, ...] = ()
    events: tuple[FindEventResult, ...] = ()
    matches: tuple[FindMatchResult, ...] = ()
    notice: str | None = None


def search_warehouse(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    scope: str = "players",
    query: str = "",
    source: str = "all",
    unmatched_only: bool = False,
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    limit: int = 50,
) -> FindPageData:
    """Search players, WTT directory, events, or matches read-only."""
    selected_scope = (
        scope if scope in {"players", "directory", "events", "matches"} else "players"
    )
    cleaned_q = query.strip()
    available_sources = metadata.discovered_sources or (
        "wtt",
        "ttbl",
        "ttbl_damen",
        "tleague",
        "ettu",
        "pl_superliga",
        "mltt",
        "jtta",
        "uk",
        "china",
        "sweden",
        "results_ittf",
        "utt",
        "ukraine",
        "russia",
        "korea",
        "spain",
        "multisport",
        "germany_dm",
        "usa",
    )
    selected_source = source if source in available_sources else "all"
    only_unmatched = bool(unmatched_only) and selected_scope == "players"

    if not cleaned_q and not only_unmatched:
        return FindPageData(
            scope=selected_scope,
            query="",
            source=selected_source,
            available_sources=available_sources,
            unmatched_only=only_unmatched,
        )
    if cleaned_q and len(cleaned_q) < 2:
        return FindPageData(
            scope=selected_scope,
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            unmatched_only=only_unmatched,
            notice="Enter at least 2 characters to search.",
        )

    pattern = f"%{_escape_like(cleaned_q)}%" if cleaned_q else ""

    if selected_scope == "directory":
        has_stg_dir = _regclass_exists(conn, "staging_wtt.stg_wtt_player_directory")
        has_raw_dir = _regclass_exists(conn, "ingest_wtt.player_directory_raw")
        stg_has_rows = bool(
            has_stg_dir
            and _run_readonly_query(
                conn,
                "SELECT 1 FROM staging_wtt.stg_wtt_player_directory LIMIT 1;",
                timeout_ms=_SEARCH_TIMEOUT_MS,
            )
        )
        raw_has_rows = bool(
            not stg_has_rows
            and has_raw_dir
            and _run_readonly_query(
                conn,
                "SELECT 1 FROM ingest_wtt.player_directory_raw LIMIT 1;",
                timeout_ms=_SEARCH_TIMEOUT_MS,
            )
        )
        if not stg_has_rows and not raw_has_rows:
            return FindPageData(
                scope=selected_scope,
                query=cleaned_q,
                source=selected_source,
                available_sources=available_sources,
                notice=(
                    "WTT player directory is not loaded yet. Run "
                    "`make player-directory-collect` and `make dbt-build`."
                ),
            )
        has_dim_players = _regclass_exists(conn, "marts.dim_players")
        in_wh_sql = (
            sql.SQL(
                "EXISTS (SELECT 1 FROM marts.dim_players AS dp "
                "WHERE dp.ittf_id = d.ittf_id)"
            )
            if has_dim_players
            else sql.SQL("FALSE")
        )
        if stg_has_rows:
            dir_rows = _run_readonly_query(
                conn,
                sql.SQL(
                    """
                    SELECT
                        d.ittf_id,
                        COALESCE(d.player_name, '') AS player_name,
                        COALESCE(d.country_code, '') AS country_code,
                        COALESCE(d.country_name, '') AS country_name,
                        COALESCE(d.gender, '') AS gender,
                        d.dob,
                        COALESCE(d.normalized_hand, d.handedness, '') AS hand,
                        COALESCE(d.normalized_grip, d.grip, '') AS grip,
                        {in_wh_sql} AS in_warehouse
                    FROM staging_wtt.stg_wtt_player_directory AS d
                    WHERE
                        COALESCE(d.player_name, '') ILIKE %s ESCAPE '\\'
                        OR d.ittf_id ILIKE %s ESCAPE '\\'
                        OR COALESCE(d.country_code, '') ILIKE %s ESCAPE '\\'
                        OR COALESCE(d.country_name, '') ILIKE %s ESCAPE '\\'
                    ORDER BY
                        (d.ittf_id = %s) DESC,
                        ({in_wh_sql}) DESC,
                        COALESCE(d.player_name, '') ASC,
                        d.player_id ASC
                    LIMIT %s;
                    """
                ).format(in_wh_sql=in_wh_sql),
                (pattern, pattern, pattern, pattern, cleaned_q, limit + 1),
                timeout_ms=_SEARCH_TIMEOUT_MS,
            )
        else:
            dir_rows = _run_readonly_query(
                conn,
                sql.SQL(
                    """
                    WITH d AS (
                        SELECT
                            r.player_id,
                            r.player_id::text AS ittf_id,
                            NULLIF(btrim(r.payload ->> 'PlayerName'), '')
                                AS player_name,
                            NULLIF(btrim(r.payload ->> 'CountryCode'), '')
                                AS country_code,
                            NULLIF(btrim(r.payload ->> 'CountryName'), '')
                                AS country_name,
                            NULLIF(btrim(r.payload ->> 'Gender'), '') AS gender,
                            CASE
                                WHEN NULLIF(btrim(r.payload ->> 'DOB'), '')
                                    ~ '^[0-9]{{2}}/[0-9]{{2}}/[0-9]{{4}} 00:00:00$'
                                THEN to_date(
                                    btrim(r.payload ->> 'DOB'),
                                    'MM/DD/YYYY 00:00:00'
                                )
                            END AS dob,
                            NULLIF(btrim(r.payload ->> 'Handedness'), '') AS hand,
                            NULLIF(btrim(r.payload ->> 'Grip'), '') AS grip
                        FROM ingest_wtt.player_directory_raw AS r
                    )
                    SELECT
                        d.ittf_id,
                        COALESCE(d.player_name, '') AS player_name,
                        COALESCE(d.country_code, '') AS country_code,
                        COALESCE(d.country_name, '') AS country_name,
                        COALESCE(d.gender, '') AS gender,
                        d.dob,
                        COALESCE(d.hand, '') AS hand,
                        COALESCE(d.grip, '') AS grip,
                        {in_wh_sql} AS in_warehouse
                    FROM d
                    WHERE
                        COALESCE(d.player_name, '') ILIKE %s ESCAPE '\\'
                        OR d.ittf_id ILIKE %s ESCAPE '\\'
                        OR COALESCE(d.country_code, '') ILIKE %s ESCAPE '\\'
                        OR COALESCE(d.country_name, '') ILIKE %s ESCAPE '\\'
                    ORDER BY
                        (d.ittf_id = %s) DESC,
                        ({in_wh_sql}) DESC,
                        COALESCE(d.player_name, '') ASC,
                        d.player_id ASC
                    LIMIT %s;
                    """
                ).format(in_wh_sql=in_wh_sql),
                (pattern, pattern, pattern, pattern, cleaned_q, limit + 1),
                timeout_ms=_SEARCH_TIMEOUT_MS,
            )

        dir_truncated = len(dir_rows) > limit
        if dir_truncated:
            dir_rows = dir_rows[:limit]

        dir_hits: list[FindDirectoryResult] = []
        for r in dir_rows:
            raw_dob = r.get("dob")
            dob_s = (
                raw_dob.isoformat()
                if isinstance(raw_dob, date)
                else (str(raw_dob) if raw_dob is not None else "")
            )
            dir_hits.append(
                FindDirectoryResult(
                    ittf_id=str(r["ittf_id"]),
                    player_name=str(r.get("player_name") or ""),
                    country_code=str(r.get("country_code") or ""),
                    country_name=str(r.get("country_name") or ""),
                    gender=str(r.get("gender") or ""),
                    dob=dob_s,
                    hand=str(r.get("hand") or ""),
                    grip=str(r.get("grip") or ""),
                    in_warehouse=bool(r.get("in_warehouse")),
                )
            )
        return FindPageData(
            scope=selected_scope,
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            truncated=dir_truncated,
            directory=tuple(dir_hits),
        )

    if selected_scope == "players":
        if not _regclass_exists(conn, "marts.dim_players"):
            return FindPageData(
                scope=selected_scope,
                query=cleaned_q,
                source=selected_source,
                available_sources=available_sources,
                unmatched_only=only_unmatched,
                notice=(
                    "marts.dim_players is not built yet, or a failed dbt build "
                    "dropped it. See the bar above for the command."
                ),
            )
        has_identity = _regclass_exists(conn, "intermediate.int_player_identity")
        has_excl_col = has_identity and _identity_has_mart_excluded(conn)
        id_excl_where = (
            sql.SQL("WHERE NOT COALESCE(is_mart_excluded, FALSE)")
            if has_excl_col
            else sql.SQL("")
        )
        i2_excl_and = (
            sql.SQL("AND NOT COALESCE(i2.is_mart_excluded, FALSE)")
            if has_excl_col
            else sql.SQL("")
        )
        has_prof_corr = _regclass_exists(conn, "corrections.player_profile")
        has_id_corr = _regclass_exists(conn, "corrections.player_identity")
        has_matches = _regclass_exists(conn, "marts.fct_senior_singles_matches")
        mc_cte = (
            sql.SQL(
                """
                , match_counts AS (
                    SELECT player_sk, COUNT(*) AS matches_played
                    FROM (
                        SELECT p1_player_sk AS player_sk
                        FROM marts.fct_senior_singles_matches
                        UNION ALL
                        SELECT p2_player_sk AS player_sk
                        FROM marts.fct_senior_singles_matches
                    ) AS u
                    GROUP BY player_sk
                )
                """
            )
            if has_matches
            else sql.SQL(
                ", match_counts AS ("
                "SELECT NULL::bigint AS player_sk, 0::bigint AS matches_played "
                "WHERE FALSE)"
            )
        )

        active_pi_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        if has_id_corr:
            with _readonly_scope(conn):
                for rec in list_corrections(conn, "player_identity", status="active"):
                    src_s = str(rec.get("source_system") or "").lower()
                    src_p = str(rec.get("source_player_id") or "")
                    if src_s and src_p:
                        active_pi_by_key[(src_s, src_p)] = rec

        if has_identity:
            where_clauses: list[sql.Composable] = []
            params: list[Any] = []
            if cleaned_q:
                where_clauses.append(
                    sql.SQL(
                        """
                        (
                            p.player_name ILIKE %s ESCAPE '\\'
                            OR COALESCE(p.ittf_id, '') ILIKE %s ESCAPE '\\'
                            OR COALESCE(p.country_code, '') ILIKE %s ESCAPE '\\'
                            OR COALESCE(ia.source_keys, '') ILIKE %s ESCAPE '\\'
                        )
                        """
                    )
                )
                params.extend([pattern, pattern, pattern, pattern])
            if only_unmatched:
                where_clauses.append(
                    sql.SQL(
                        "p.ittf_id IS NULL "
                        "AND an.anchor_source_system IS NOT NULL "
                        "AND NOT COALESCE(ia.is_wtt_blocked, FALSE)"
                    )
                )
            if selected_source == "wtt":
                where_clauses.append(sql.SQL("p.ittf_id IS NOT NULL"))
            elif selected_source != "all":
                where_clauses.append(
                    sql.SQL(
                        "EXISTS (SELECT 1 FROM intermediate.int_player_identity AS i2 "
                        "WHERE i2.player_sk = p.player_sk AND i2.source_system = %s "
                        "{i2_excl_and})"
                    ).format(i2_excl_and=i2_excl_and)
                )
                params.append(selected_source)

            where_sql = (
                sql.SQL("WHERE ") + sql.SQL(" AND ").join(where_clauses)
                if where_clauses
                else sql.SQL("")
            )
            params.append(limit + 1)
            ov_cte = (
                sql.SQL(
                    """
                    , active_profile_sks AS (
                        SELECT DISTINCT p0.player_sk
                        FROM marts.dim_players AS p0
                        INNER JOIN corrections.player_profile AS cp
                            ON cp.status = 'active'
                           AND cp.ittf_id IS NOT NULL
                           AND cp.ittf_id = p0.ittf_id
                        UNION
                        SELECT DISTINCT i3.player_sk
                        FROM intermediate.int_player_identity AS i3
                        INNER JOIN corrections.player_profile AS cp
                            ON cp.status = 'active'
                           AND cp.ittf_id IS NULL
                           AND cp.source_system = i3.source_system
                           AND cp.source_player_id = i3.canonical_source_player_id
                    )
                    """
                )
                if has_prof_corr
                else sql.SQL(
                    ", active_profile_sks AS ("
                    "SELECT NULL::bigint AS player_sk WHERE FALSE)"
                )
            )
            rows = _run_readonly_query(
                conn,
                sql.SQL(
                    """
                    WITH id_agg AS (
                        SELECT
                            player_sk,
                            string_agg(
                                source_system || ':' || canonical_source_player_id,
                                ', '
                                ORDER BY
                                    source_priority ASC,
                                    canonical_source_player_id ASC
                            ) AS source_keys,
                            bool_or(is_wtt_blocked) AS is_wtt_blocked
                        FROM intermediate.int_player_identity
                        {id_excl_where}
                        GROUP BY player_sk
                    ),
                    anchors AS (
                        SELECT DISTINCT ON (player_sk)
                            player_sk,
                            anchor_source_system,
                            anchor_source_player_id
                        FROM intermediate.int_player_identity
                        {id_excl_where}
                        ORDER BY
                            player_sk,
                            source_priority ASC,
                            canonical_source_player_id ASC
                    )
                    {ov_cte}
                    {mc_cte}
                    SELECT
                        p.player_sk,
                        COALESCE(p.ittf_id, '') AS ittf_id,
                        COALESCE(ia.source_keys, '') AS source_keys,
                        COALESCE(an.anchor_source_system, '') AS anchor_source_system,
                        COALESCE(an.anchor_source_player_id, '')
                            AS anchor_source_player_id,
                        COALESCE(ia.is_wtt_blocked, FALSE) AS is_wtt_blocked,
                        COALESCE(p.player_name, '') AS player_name,
                        COALESCE(p.country_code, '') AS country_code,
                        COALESCE(p.gender, '') AS gender,
                        p.dob,
                        COALESCE(p.hand, '') AS hand,
                        COALESCE(p.grip, '') AS grip,
                        COALESCE(p.style, '') AS style,
                        COALESCE(mc.matches_played, 0) AS matches_played,
                        (ap.player_sk IS NOT NULL) AS has_profile_override
                    FROM marts.dim_players AS p
                    LEFT JOIN id_agg AS ia
                        ON ia.player_sk = p.player_sk
                    LEFT JOIN anchors AS an
                        ON an.player_sk = p.player_sk
                    LEFT JOIN active_profile_sks AS ap
                        ON ap.player_sk = p.player_sk
                    LEFT JOIN match_counts AS mc
                        ON mc.player_sk = p.player_sk
                    {where_sql}
                    ORDER BY
                        COALESCE(mc.matches_played, 0) DESC,
                        (p.ittf_id IS NULL) ASC,
                        p.player_name ASC
                    LIMIT %s;
                    """
                ).format(
                    id_excl_where=id_excl_where,
                    ov_cte=ov_cte,
                    mc_cte=mc_cte,
                    where_sql=where_sql,
                ),
                params,
                timeout_ms=_SEARCH_TIMEOUT_MS,
            )
        else:
            fb_where: list[sql.Composable] = []
            fb_params: list[Any] = []
            if cleaned_q:
                fb_where.append(
                    sql.SQL(
                        "("
                        "player_name ILIKE %s ESCAPE '\\' "
                        "OR COALESCE(ittf_id, '') ILIKE %s ESCAPE '\\' "
                        "OR COALESCE(country_code, '') ILIKE %s ESCAPE '\\'"
                        ")"
                    )
                )
                fb_params.extend([pattern, pattern, pattern])
            if only_unmatched:
                fb_where.append(sql.SQL("ittf_id IS NULL"))
            fb_where_sql = (
                sql.SQL("WHERE ") + sql.SQL(" AND ").join(fb_where)
                if fb_where
                else sql.SQL("")
            )
            fb_params.append(limit + 1)
            fb_mc_cte = (
                sql.SQL(
                    """
                    WITH match_counts AS (
                        SELECT player_sk, COUNT(*) AS matches_played
                        FROM (
                            SELECT p1_player_sk AS player_sk
                            FROM marts.fct_senior_singles_matches
                            UNION ALL
                            SELECT p2_player_sk AS player_sk
                            FROM marts.fct_senior_singles_matches
                        ) AS u
                        GROUP BY player_sk
                    )
                    """
                )
                if has_matches
                else sql.SQL(
                    "WITH match_counts AS ("
                    "SELECT NULL::bigint AS player_sk, 0::bigint AS matches_played "
                    "WHERE FALSE)"
                )
            )
            rows = _run_readonly_query(
                conn,
                sql.SQL(
                    """
                    {fb_mc_cte}
                    SELECT
                        p.player_sk,
                        COALESCE(p.ittf_id, '') AS ittf_id,
                        '' AS source_keys,
                        '' AS anchor_source_system,
                        '' AS anchor_source_player_id,
                        FALSE AS is_wtt_blocked,
                        COALESCE(p.player_name, '') AS player_name,
                        COALESCE(p.country_code, '') AS country_code,
                        COALESCE(p.gender, '') AS gender,
                        p.dob,
                        COALESCE(p.hand, '') AS hand,
                        COALESCE(p.grip, '') AS grip,
                        COALESCE(p.style, '') AS style,
                        COALESCE(mc.matches_played, 0) AS matches_played,
                        FALSE AS has_profile_override
                    FROM marts.dim_players AS p
                    LEFT JOIN match_counts AS mc
                        ON mc.player_sk = p.player_sk
                    {fb_where_sql}
                    ORDER BY COALESCE(mc.matches_played, 0) DESC, p.player_name ASC
                    LIMIT %s;
                    """
                ).format(fb_mc_cte=fb_mc_cte, fb_where_sql=fb_where_sql),
                fb_params,
                timeout_ms=_SEARCH_TIMEOUT_MS,
            )

        truncated = len(rows) > limit
        if truncated:
            rows = rows[:limit]

        found_sks = [int(r["player_sk"]) for r in rows]
        _, find_members_by_sk = _fetch_player_identity_keys(conn, found_sks)
        by_ittf_prof, by_source_prof = _load_active_profile_maps(conn)
        player_hits: list[FindPlayerResult] = []
        for r in rows:
            psk = int(r["player_sk"])
            anc_sys = str(r.get("anchor_source_system") or "").lower()
            anc_pid = str(r.get("anchor_source_player_id") or "")
            iid = str(r["ittf_id"] or "")
            src_keys_str = str(r["source_keys"] or "")
            member_keys = find_members_by_sk.get(psk, ())

            active_id_row = (
                active_pi_by_key.get((anc_sys, anc_pid))
                if anc_sys and anc_pid
                else None
            )
            active_cid: int | None = None
            active_sum = ""
            active_unfetched = ""
            if active_id_row is not None:
                active_cid = int(active_id_row["correction_id"])
                active_sum = _format_identity_saved_badge(active_id_row)
                tgt_ittf = str(active_id_row.get("target_ittf_id") or "")
                if tgt_ittf and tgt_ittf in unfetched_wtt_ids:
                    active_unfetched = tgt_ittf

            prof_row = _match_active_profile(
                ittf_id=iid,
                anchor_source_system=anc_sys,
                anchor_source_player_id=anc_pid,
                member_keys=member_keys,
                by_ittf=by_ittf_prof,
                by_source=by_source_prof,
            )
            prof_cid: int | None = None
            prof_sum = ""
            prof_key_q = ""
            prof_dob = ""
            prof_hand = ""
            prof_grip = ""
            prof_style = ""
            prof_note = ""
            if prof_row is not None:
                prof_cid = int(prof_row["correction_id"])
                prof_sum = _format_profile_override_summary(prof_row)
                prof_key_q = _profile_key_query(prof_row)
                raw_pdob = prof_row.get("dob")
                prof_dob = (
                    raw_pdob.isoformat()
                    if isinstance(raw_pdob, date)
                    else (str(raw_pdob) if raw_pdob is not None else "")
                )
                prof_hand = str(prof_row.get("hand") or "")
                prof_grip = str(prof_row.get("grip") or "")
                prof_style = str(prof_row.get("style") or "")
                prof_note = str(prof_row.get("note") or "")

            player_hits.append(
                FindPlayerResult(
                    player_sk=psk,
                    ittf_id=iid,
                    source_keys=src_keys_str,
                    player_name=str(r["player_name"] or ""),
                    country_code=str(r["country_code"] or ""),
                    gender=str(r["gender"] or ""),
                    dob=r["dob"].isoformat() if r.get("dob") is not None else "",
                    hand=str(r["hand"] or ""),
                    grip=str(r["grip"] or ""),
                    style=str(r["style"] or ""),
                    has_profile_override=(
                        bool(r["has_profile_override"]) or prof_cid is not None
                    ),
                    matches_played=int(r.get("matches_played") or 0),
                    anchor_source_system=anc_sys,
                    anchor_source_player_id=anc_pid,
                    is_wtt_blocked=bool(r.get("is_wtt_blocked")),
                    active_identity_id=active_cid,
                    active_identity_summary=active_sum,
                    active_identity_unfetched=active_unfetched,
                    active_profile_id=prof_cid,
                    active_profile_summary=prof_sum,
                    active_profile_key_query=prof_key_q,
                    active_profile_key_label=prof_key_q,
                    override_dob=prof_dob,
                    override_hand=prof_hand,
                    override_grip=prof_grip,
                    override_style=prof_style,
                    override_note=prof_note,
                )
            )

        return FindPageData(
            scope=selected_scope,
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            unmatched_only=only_unmatched,
            truncated=truncated,
            players=tuple(player_hits),
        )

    if selected_scope == "events":
        if not _regclass_exists(conn, "marts.dim_events"):
            return FindPageData(
                scope=selected_scope,
                query=cleaned_q,
                source=selected_source,
                available_sources=available_sources,
                notice=(
                    "marts.dim_events is not built yet, or a failed dbt build "
                    "dropped it. See the bar above for the command."
                ),
            )
        has_sp_corr = _regclass_exists(conn, "corrections.event_sponsor")
        has_fmt_corr = _regclass_exists(conn, "corrections.wtt_match_format")
        src_clause = (
            sql.SQL("AND e.source_system = %s")
            if selected_source != "all"
            else sql.SQL("")
        )
        ev_params: list[Any] = [pattern, pattern, pattern]
        if selected_source != "all":
            ev_params.append(selected_source)
        ev_params.append(limit + 1)
        sp_expr = (
            sql.SQL(
                "EXISTS (SELECT 1 FROM corrections.event_sponsor AS cs "
                "WHERE cs.status = 'active' AND e.source_system = 'wtt' "
                "AND cs.event_id::text = e.source_event_id::text)"
            )
            if has_sp_corr
            else sql.SQL("FALSE")
        )
        rows = _run_readonly_query(
            conn,
            sql.SQL(
                """
                SELECT
                    e.source_system,
                    e.source_event_id::text AS source_event_id,
                    COALESCE(e.event_name, '') AS event_name,
                    e.start_date,
                    COALESCE(e.event_type, '') AS event_type,
                    COALESCE(e.ball_sponsor, '') AS ball_sponsor,
                    COALESCE(e.table_sponsor, '') AS table_sponsor,
                    COALESCE(e.senior_singles_matches, 0) AS senior_singles_matches,
                    ({sp_expr}) AS has_sponsor_override
                FROM marts.dim_events AS e
                WHERE (
                    e.event_name ILIKE %s ESCAPE '\\'
                    OR e.source_event_id::text ILIKE %s ESCAPE '\\'
                    OR COALESCE(e.event_year::text, '') ILIKE %s ESCAPE '\\'
                )
                {src_clause}
                ORDER BY e.start_date DESC NULLS LAST, e.source_event_id DESC
                LIMIT %s;
                """
            ).format(sp_expr=sp_expr, src_clause=src_clause),
            ev_params,
            timeout_ms=_SEARCH_TIMEOUT_MS,
        )
        ev_truncated = len(rows) > limit
        if ev_truncated:
            rows = rows[:limit]
        active_sponsors_by_eid: dict[str, dict[str, Any]] = {}
        if has_sp_corr:
            with _readonly_scope(conn):
                for rec in list_corrections(conn, "event_sponsor", status="active"):
                    active_sponsors_by_eid[str(rec["event_id"])] = rec
        active_formats_by_eid: dict[str, list[tuple[int, str, str]]] = {}
        if has_fmt_corr:
            with _readonly_scope(conn):
                for rec in list_corrections(conn, "wtt_match_format", status="active"):
                    f_eid = str(rec["event_id"])
                    f_cid = int(rec["correction_id"])
                    f_oid = str(rec.get("override_id") or "")
                    scope_parts = []
                    if rec.get("discipline"):
                        scope_parts.append(str(rec["discipline"]))
                    if rec.get("is_team_rubber") is True:
                        scope_parts.append("team")
                    elif rec.get("is_team_rubber") is False:
                        scope_parts.append("indiv")
                    if rec.get("round_code"):
                        scope_parts.append(str(rec["round_code"]))
                    if rec.get("document_code"):
                        scope_parts.append(str(rec["document_code"]))
                    scope_str = ", ".join(scope_parts) or "all"
                    f_sum = f"{rec['match_format']} ({scope_str})"
                    active_formats_by_eid.setdefault(f_eid, []).append(
                        (f_cid, f_oid, f_sum)
                    )

        event_hits: list[FindEventResult] = []
        for r in rows:
            src_sys = str(r["source_system"])
            ev_id_str = str(r["source_event_id"])
            sp_rec = active_sponsors_by_eid.get(ev_id_str) if src_sys == "wtt" else None
            sp_cid: int | None = None
            sp_sum = ""
            sp_tbl = str(r["table_sponsor"] or "")
            sp_ball = str(r["ball_sponsor"] or "")
            if sp_rec is not None:
                sp_cid = int(sp_rec["correction_id"])
                bits = []
                if sp_rec.get("table_sponsor"):
                    sp_tbl = str(sp_rec["table_sponsor"])
                    bits.append(f"table={sp_tbl}")
                if sp_rec.get("ball_sponsor"):
                    sp_ball = str(sp_rec["ball_sponsor"])
                    bits.append(f"ball={sp_ball}")
                sp_sum = ", ".join(bits)
            ev_fmts = (
                tuple(active_formats_by_eid.get(ev_id_str, ()))
                if src_sys == "wtt"
                else ()
            )
            event_hits.append(
                FindEventResult(
                    source_system=src_sys,
                    source_event_id=ev_id_str,
                    event_name=str(r["event_name"] or ""),
                    start_date=(
                        r["start_date"].isoformat()
                        if r.get("start_date") is not None
                        else ""
                    ),
                    event_type=str(r["event_type"] or ""),
                    ball_sponsor=str(r["ball_sponsor"] or ""),
                    table_sponsor=str(r["table_sponsor"] or ""),
                    senior_singles_matches=int(r["senior_singles_matches"] or 0),
                    has_sponsor_override=bool(r["has_sponsor_override"]),
                    active_sponsor_id=sp_cid,
                    active_sponsor_summary=sp_sum,
                    active_table_sponsor=sp_tbl,
                    active_ball_sponsor=sp_ball,
                    active_formats=ev_fmts,
                )
            )
        return FindPageData(
            scope=selected_scope,
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            truncated=ev_truncated,
            events=tuple(event_hits),
        )

    # scope == "matches": unified search across marts.dim_matches + senior singles
    # + WTT match_details (so youth & doubles matches are included too!).
    if not _regclass_exists(conn, "marts.dim_matches"):
        return FindPageData(
            scope=selected_scope,
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            notice=(
                "marts.dim_matches is not built yet, or a failed dbt build "
                "dropped it. See the bar above for the command."
            ),
        )

    has_fct = _regclass_exists(conn, "marts.fct_senior_singles_matches")
    has_events = _regclass_exists(conn, "marts.dim_events")
    has_wtt_det = _regclass_exists(conn, "staging_wtt.stg_match_details")
    has_wtt_team_rub = _regclass_exists(conn, "staging_wtt.stg_team_match_rubbers")
    has_wtt_sc = _regclass_exists(conn, "corrections.wtt_match_score")
    has_wtt_fmt = _regclass_exists(conn, "corrections.wtt_match_format")
    has_lg_sc = _regclass_exists(conn, "corrections.league_match_score")

    src_clause = (
        sql.SQL("AND m.source_system = %s") if selected_source != "all" else sql.SQL("")
    )
    # Build independent candidate match_sk branches so Postgres filters each
    # source table before joining wide match details across 218k rows.
    candidate_branches: list[sql.Composable] = [
        sql.SQL(
            """
            SELECT m.match_sk
            FROM marts.dim_matches AS m
            WHERE (
                COALESCE(m.source_match_id::text, '') ILIKE %s ESCAPE '\\'
                OR COALESCE(m.document_code, '') ILIKE %s ESCAPE '\\'
                OR m.source_event_id::text ILIKE %s ESCAPE '\\'
            )
            {src_clause}
            """
        ).format(src_clause=src_clause)
    ]
    m_params: list[Any] = [pattern, pattern, pattern]
    if selected_source != "all":
        m_params.append(selected_source)

    if has_events:
        candidate_branches.append(
            sql.SQL(
                """
                SELECT m.match_sk
                FROM marts.dim_matches AS m
                INNER JOIN marts.dim_events AS e
                    ON e.event_sk = m.event_sk
                WHERE e.event_name ILIKE %s ESCAPE '\\'
                {src_clause}
                """
            ).format(src_clause=src_clause)
        )
        m_params.append(pattern)
        if selected_source != "all":
            m_params.append(selected_source)

    if has_fct:
        fct_src_clause = (
            sql.SQL("AND f.source_system = %s")
            if selected_source != "all"
            else sql.SQL("")
        )
        candidate_branches.append(
            sql.SQL(
                """
                SELECT f.match_sk
                FROM marts.fct_senior_singles_matches AS f
                WHERE (
                    COALESCE(f.p1_player_name, '') ILIKE %s ESCAPE '\\'
                    OR COALESCE(f.p2_player_name, '') ILIKE %s ESCAPE '\\'
                )
                {fct_src_clause}
                """
            ).format(fct_src_clause=fct_src_clause)
        )
        m_params.extend([pattern, pattern])
        if selected_source != "all":
            m_params.append(selected_source)

    # EXISTS (a semi-join) lets Postgres hash the few name hits instead of
    # sorting all of dim_matches for a merge join: about 4x faster, same rows.
    if has_wtt_det and selected_source in {"all", "wtt"}:
        candidate_branches.append(
            sql.SQL(
                """
                SELECT m.match_sk
                FROM marts.dim_matches AS m
                WHERE m.source_system = 'wtt'
                  AND EXISTS (
                    SELECT 1
                    FROM staging_wtt.stg_match_details AS d
                    WHERE d.event_id::text = m.source_event_id
                      AND d.document_code = m.document_code
                      AND (
                        COALESCE(d.comp_1_name, '') ILIKE %s ESCAPE '\\'
                        OR COALESCE(d.comp_2_name, '') ILIKE %s ESCAPE '\\'
                      )
                  )
                """
            )
        )
        m_params.extend([pattern, pattern])

    if has_wtt_team_rub and selected_source in {"all", "wtt"}:
        candidate_branches.append(
            sql.SQL(
                """
                SELECT m.match_sk
                FROM marts.dim_matches AS m
                WHERE m.source_system = 'wtt'
                  AND EXISTS (
                    SELECT 1
                    FROM staging_wtt.stg_team_match_rubbers AS tr
                    WHERE tr.event_id::text = m.source_event_id
                      AND tr.document_code = m.document_code
                      AND (
                        COALESCE(tr.comp_1_name, '') ILIKE %s ESCAPE '\\'
                        OR COALESCE(tr.comp_2_name, '') ILIKE %s ESCAPE '\\'
                      )
                  )
                """
            )
        )
        m_params.extend([pattern, pattern])

    m_params.append(limit + 1)
    candidates_union = sql.SQL("\nUNION\n").join(candidate_branches)

    ev_join = (
        sql.SQL("LEFT JOIN marts.dim_events AS e ON e.event_sk = m.event_sk")
        if has_events
        else sql.SQL("")
    )
    ev_name_expr = (
        sql.SQL("COALESCE(e.event_name, m.source_event_id::text)")
        if has_events
        else sql.SQL("m.source_event_id::text")
    )
    fct_join = (
        sql.SQL(
            "LEFT JOIN marts.fct_senior_singles_matches AS f ON f.match_sk = m.match_sk"
        )
        if has_fct
        else sql.SQL("")
    )
    det_join = (
        sql.SQL(
            """
            LEFT JOIN staging_wtt.stg_match_details AS d
                ON m.source_system = 'wtt'
               AND d.event_id::text = m.source_event_id::text
               AND d.document_code = m.document_code
            """
        )
        if has_wtt_det
        else sql.SQL("")
    )
    tr_join = (
        sql.SQL(
            """
            LEFT JOIN staging_wtt.stg_team_match_rubbers AS tr
                ON m.source_system = 'wtt'
               AND tr.event_id::text = m.source_event_id::text
               AND tr.document_code = m.document_code
            """
        )
        if has_wtt_team_rub
        else sql.SQL("")
    )
    p1_sources: list[sql.Composable] = []
    p2_sources: list[sql.Composable] = []
    score_sources: list[sql.Composable] = []
    if has_fct:
        p1_sources.append(sql.SQL("f.p1_player_name"))
        p2_sources.append(sql.SQL("f.p2_player_name"))
        score_sources.append(sql.SQL("f.overall_score_raw"))
    if has_wtt_det:
        p1_sources.append(sql.SQL("d.comp_1_name"))
        p2_sources.append(sql.SQL("d.comp_2_name"))
        score_sources.append(sql.SQL("d.overall_scores"))
    if has_wtt_team_rub:
        p1_sources.append(sql.SQL("tr.comp_1_name"))
        p2_sources.append(sql.SQL("tr.comp_2_name"))
        score_sources.append(sql.SQL("tr.overall_scores"))
    p1_sources.append(sql.SQL("''"))
    p2_sources.append(sql.SQL("''"))
    score_sources.append(sql.SQL("''"))
    p1_expr = sql.SQL("COALESCE({})").format(sql.SQL(", ").join(p1_sources))
    p2_expr = sql.SQL("COALESCE({})").format(sql.SQL(", ").join(p2_sources))
    score_expr = sql.SQL("COALESCE({})").format(sql.SQL(", ").join(score_sources))
    sc_ov_expr = (
        sql.SQL(
            """
            (
                (m.source_system = 'wtt' AND EXISTS (
                    SELECT 1 FROM corrections.wtt_match_score AS ws
                    WHERE ws.status = 'active'
                      AND ws.event_id::text = m.source_event_id::text
                      AND ws.document_code = m.document_code
                ))
                OR (m.source_system <> 'wtt' AND EXISTS (
                    SELECT 1 FROM corrections.league_match_score AS ls
                    WHERE ls.status = 'active'
                      AND ls.source_system = m.source_system
                      AND ls.match_key = m.document_code
                ))
            )
            """
        )
        if (has_wtt_sc and has_lg_sc)
        else sql.SQL("FALSE")
    )
    fmt_ov_expr = (
        sql.SQL(
            """
            (m.source_system = 'wtt' AND EXISTS (
                SELECT 1 FROM corrections.wtt_match_format AS wf
                WHERE wf.status = 'active'
                  AND wf.event_id::text = m.source_event_id::text
                  AND (wf.discipline IS NULL OR wf.discipline = m.discipline)
                  AND (
                      wf.is_team_rubber IS NULL
                      OR wf.is_team_rubber = m.is_team_rubber
                  )
                  AND (wf.round_code IS NULL OR wf.round_code = m.round_code)
                  AND (wf.document_code IS NULL OR wf.document_code = m.document_code)
            ))
            """
        )
        if has_wtt_fmt
        else sql.SQL("FALSE")
    )

    rows = _run_readonly_query(
        conn,
        sql.SQL(
            """
            WITH matched_sks AS (
                {candidates_union}
            ),
            top_matches AS (
                SELECT
                    m.match_sk,
                    m.event_sk,
                    m.source_system,
                    m.source_event_id,
                    m.document_code,
                    m.discipline,
                    m.is_team_rubber,
                    m.round_code,
                    m.is_youth,
                    m.start_date_local,
                    m.result_status
                FROM matched_sks AS ms
                INNER JOIN marts.dim_matches AS m
                    ON m.match_sk = ms.match_sk
                ORDER BY m.start_date_local DESC NULLS LAST, m.match_sk DESC
                LIMIT %s
            )
            SELECT
                m.source_system,
                m.source_event_id::text AS source_event_id,
                m.document_code AS match_key,
                {ev_name_expr} AS event_or_season,
                m.start_date_local,
                COALESCE(m.discipline, '') AS discipline,
                COALESCE(m.is_team_rubber, FALSE) AS is_team_rubber,
                COALESCE(m.round_code, '') AS round_code,
                COALESCE(m.is_youth, FALSE) AS is_youth,
                {p1_expr} AS p1_name,
                {p2_expr} AS p2_name,
                {score_expr} AS score,
                COALESCE(m.result_status, '') AS result_status,
                ({sc_ov_expr}) AS has_score_override,
                ({fmt_ov_expr}) AS has_format_override
            FROM top_matches AS m
            {ev_join}
            {fct_join}
            {det_join}
            {tr_join}
            ORDER BY m.start_date_local DESC NULLS LAST, m.match_sk DESC;
            """
        ).format(
            candidates_union=candidates_union,
            ev_name_expr=ev_name_expr,
            p1_expr=p1_expr,
            p2_expr=p2_expr,
            score_expr=score_expr,
            sc_ov_expr=sc_ov_expr,
            fmt_ov_expr=fmt_ov_expr,
            ev_join=ev_join,
            fct_join=fct_join,
            det_join=det_join,
            tr_join=tr_join,
        ),
        m_params,
        timeout_ms=_SEARCH_TIMEOUT_MS,
    )
    m_truncated = len(rows) > limit
    if m_truncated:
        rows = rows[:limit]

    active_wtt_sc_map: dict[tuple[str, str], dict[str, Any]] = {}
    if has_wtt_sc:
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "wtt_match_score", status="active"):
                active_wtt_sc_map[(str(rec["event_id"]), str(rec["document_code"]))] = (
                    rec
                )
    active_lg_sc_map: dict[tuple[str, str], dict[str, Any]] = {}
    if has_lg_sc:
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "league_match_score", status="active"):
                active_lg_sc_map[
                    (str(rec["source_system"]).lower(), str(rec["match_key"]))
                ] = rec
    active_wtt_fmt_rows: list[dict[str, Any]] = []
    if has_wtt_fmt:
        with _readonly_scope(conn):
            active_wtt_fmt_rows = list_corrections(
                conn, "wtt_match_format", status="active"
            )

    match_results: list[FindMatchResult] = []
    for r in rows:
        src_sys = str(r["source_system"])
        ev_id_str = str(r["source_event_id"])
        mkey = str(r["match_key"] or "")
        disc = str(r["discipline"] or "")
        is_team = bool(r.get("is_team_rubber"))
        rc = str(r.get("round_code") or "")

        sc_cid: int | None = None
        sc_tbl = ""
        sc_sum = ""
        sc_ov = ""
        sc_gs = ""
        sc_rc = ""
        sc_note = ""
        if src_sys == "wtt":
            wrec = active_wtt_sc_map.get((ev_id_str, mkey))
            if wrec is not None:
                sc_cid = int(wrec["correction_id"])
                sc_tbl = "wtt_match_score"
                sc_sum = _format_wtt_score_summary(wrec)
                sc_ov = str(wrec.get("overall_scores") or "")
                sc_gs = str(wrec.get("results_game_scores") or "")
                sc_note = str(wrec.get("note") or "")
        else:
            lrec = active_lg_sc_map.get((src_sys.lower(), mkey))
            if lrec is not None:
                sc_cid = int(lrec["correction_id"])
                sc_tbl = "league_match_score"
                sc_sum = _format_league_score_summary(lrec)
                sc_ov = str(lrec.get("overall_scores") or "")
                sc_gs = str(lrec.get("results_game_scores") or "")
                sc_rc = str(lrec.get("result_code") or "")
                sc_note = str(lrec.get("note") or "")

        fmt_cid: int | None = None
        fmt_oid = ""
        fmt_sum = ""
        fmt_is_event_wide = False
        if src_sys == "wtt":
            matching_fmts = [
                f
                for f in active_wtt_fmt_rows
                if str(f["event_id"]) == ev_id_str
                and (f.get("document_code") is None or f["document_code"] == mkey)
                and (f.get("discipline") is None or f["discipline"] == disc)
                and (
                    f.get("is_team_rubber") is None
                    or bool(f["is_team_rubber"]) == is_team
                )
                and (f.get("round_code") is None or f["round_code"] == rc)
            ]
            if matching_fmts:
                matching_fmts.sort(
                    key=lambda f: (
                        0 if f.get("document_code") is not None else 1,
                        0 if f.get("round_code") is not None else 1,
                        0 if f.get("is_team_rubber") is not None else 1,
                        0 if f.get("discipline") is not None else 1,
                        str(f.get("override_id") or ""),
                    )
                )
                best_fmt = matching_fmts[0]
                fmt_cid = int(best_fmt["correction_id"])
                fmt_oid = str(best_fmt.get("override_id") or "")
                fmt_is_event_wide = best_fmt.get("document_code") is None
                scope_tag = "event rule" if fmt_is_event_wide else "match rule"
                fmt_sum = f"{best_fmt['match_format']} ({fmt_oid}, {scope_tag})"

        match_results.append(
            FindMatchResult(
                source_system=src_sys,
                source_event_id=ev_id_str,
                match_key=mkey,
                event_or_season=str(r["event_or_season"] or ""),
                start_date=(
                    r["start_date_local"].strftime("%Y-%m-%d")
                    if isinstance(r.get("start_date_local"), datetime)
                    else str(r["start_date_local"])
                    if r.get("start_date_local") is not None
                    else ""
                ),
                discipline=disc,
                is_youth=bool(r["is_youth"]),
                players=(
                    f"{r['p1_name']} vs {r['p2_name']}"
                    if (r["p1_name"] or r["p2_name"])
                    else "-"
                ),
                score=str(r["score"] or ""),
                result_status=str(r["result_status"] or ""),
                has_score_override=bool(r["has_score_override"]),
                has_format_override=bool(r["has_format_override"]),
                is_team_rubber=is_team,
                round_code=rc,
                active_score_id=sc_cid,
                active_score_table=sc_tbl,
                active_score_summary=sc_sum,
                active_overall_scores=sc_ov,
                active_results_game_scores=sc_gs,
                active_result_code=sc_rc,
                active_score_note=sc_note,
                active_format_id=fmt_cid,
                active_format_override_id=fmt_oid,
                active_format_summary=fmt_sum,
                active_format_is_event_wide=fmt_is_event_wide,
            )
        )
    return FindPageData(
        scope=selected_scope,
        query=cleaned_q,
        source=selected_source,
        available_sources=available_sources,
        truncated=m_truncated,
        matches=tuple(match_results),
    )
