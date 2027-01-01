"""Dynamic dbt manifest discovery and mtime-cached JSON artifact readers.

What this file owns:
- Inspects `dbt/target/manifest.json` (`discover_review_metadata`) to find all
  active sources (`marts_<source>`), `meta.review_ui` warning tests, and
  per-league score override rules (`match_score_overrides_valid`).
- Caches parsed manifest, identity warning specs, and `run_results.json`
  summaries by `(resolved_path, st_mtime_ns, st_size)`.

Why dynamic discovery and mtime caching exist:
- Zero league lists are hardcoded in Python for score overrides or warning
  tabs: adding a new league's dbt models and YAML tests registers it in the
  Review UI automatically on the next `dbt build`.
- `manifest.json` is multi-megabyte JSON (~0.1s per parse) and a single To Fix
  load needs metadata in three places; keying the in-memory cache by mtime and
  byte size reuses one parse until dbt rewrites the file.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tt_stats.health_report import (
    DEFAULT_MANIFEST_PATH,
    DbtRunSummary,
    load_dbt_run_results,
)
from tt_stats.players.identity_review import (
    WarningQuerySpec,
    load_identity_warning_queries,
)
from tt_stats.review_ui.queries.common import _SAFE_IDENT_RE

_LEAGUE_OVERRIDE_RE = re.compile(r"ref\(['\"]([a-z0-9_]+)_match_score_overrides['\"]\)")
_INT_SENIOR_SINGLES_RE = re.compile(r"ref\(['\"]int_([a-z0-9_]+)_senior_singles['\"]\)")
_INT_SENIOR_SINGLES_GAMES_RE = re.compile(
    r"ref\(['\"]int_([a-z0-9_]+)_senior_singles_games['\"]\)"
)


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


_FileKey = tuple[str, int, int]
_MANIFEST_CACHE: dict[_FileKey, ReviewMetadata] = {}
_MANIFEST_CACHE_MAX = 4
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
    """`load_identity_warning_queries`, reused until `manifest.json` changes.

    Resolves `load_identity_warning_queries` through `tt_stats.review_ui.data`
    in `sys.modules` so tests monkeypatching the `data` facade still intercept.
    """
    key = _file_key(manifest_path)
    if key is not None and key in _IDENTITY_SPECS_CACHE:
        return _IDENTITY_SPECS_CACHE[key]
    data_mod = sys.modules.get("tt_stats.review_ui.data")
    loader = getattr(
        data_mod, "load_identity_warning_queries", load_identity_warning_queries
    )
    specs = tuple(loader(manifest_path=manifest_path))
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


def _scan_model_schemas(
    nodes: Mapping[str, Any],
) -> tuple[dict[str, str], set[str]]:
    model_schemas: dict[str, str] = {}
    sources_seen: set[str] = set()
    for node in nodes.values():
        if not isinstance(node, dict) or node.get("resource_type") != "model":
            continue
        model_name = str(node.get("name") or "")
        schema = str(node.get("schema") or "")
        if model_name and schema:
            model_schemas[model_name] = schema
        if schema.startswith("marts_"):
            src = schema.removeprefix("marts_")
            if _SAFE_IDENT_RE.match(src) and src != "ittf":
                sources_seen.add(src)
    return model_schemas, sources_seen


def _extract_warning_test(
    node: Mapping[str, Any],
    meta: Mapping[str, Any],
    dbt_root: Path,
) -> DiscoveredWarningTest | None:
    review_ui = meta.get("review_ui")
    if not isinstance(review_ui, dict):
        return None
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
    if not (tab and check_name and source_system and sql_text.strip()):
        return None
    return DiscoveredWarningTest(
        node_name=str(node.get("name") or ""),
        tab=tab,
        check_name=check_name,
        source_system=source_system,
        key_columns=key_cols,
        description=str(node.get("description") or "").strip(),
        sql_text=sql_text,
    )


def _extract_league_score_configs(
    nodes: Mapping[str, Any],
    model_schemas: Mapping[str, str],
    sources_seen: set[str],
    dbt_root: Path,
) -> tuple[list[DiscoveredWarningTest], list[DiscoveredLeagueScoreConfig]]:
    warning_tests: list[DiscoveredWarningTest] = []
    raw_league_configs: list[dict[str, Any]] = []
    league_expected_games: dict[str, int] = {}
    league_require_defaulting_side: set[str] = set()
    league_require_winner_side: set[str] = set()
    league_require_standard_11pt: set[str] = set()

    for node in nodes.values():
        if not isinstance(node, dict) or node.get("resource_type") != "test":
            continue
        raw_cfg = node.get("config")
        cfg: dict[str, Any] = raw_cfg if isinstance(raw_cfg, dict) else {}
        if cfg.get("enabled", True) is False:
            continue
        raw_meta = cfg.get("meta")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        if not meta and isinstance(node.get("meta"), dict):
            meta = node["meta"]

        wt = _extract_warning_test(node, meta, dbt_root)
        if wt is not None:
            warning_tests.append(wt)

        tm = node.get("test_metadata")
        if not isinstance(tm, dict):
            continue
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
                        "allow_game_scores": bool(kw.get("allow_game_scores", True)),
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
    return warning_tests, league_configs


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
    model_schemas, sources_seen = _scan_model_schemas(nodes)
    warning_tests, league_configs = _extract_league_score_configs(
        nodes, model_schemas, sources_seen, dbt_root
    )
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
