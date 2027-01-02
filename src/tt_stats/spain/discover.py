"""Discover Spanish RFETM Superdivision seasons, divisions, clubs, and weeks."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError, ApiRequestError
from tt_stats.core.clients.spain_api import SpainClient
from tt_stats.core.clients.spain_routes import (
    SpainCollectionMode,
    validate_spain_season,
    validate_spain_start_year,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.ingest_runs import (
    ENDPOINT_SPAIN_DISCOVER,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    RunRecord,
    record_run,
    safe_record_run,
)
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.spain.land import (
    SpainDivisionTarget,
    SpainListaparWeekTarget,
    SpainStandingsRecord,
    SpainTeamTarget,
    count_standings_teams,
    land_discovery_targets,
)
from tt_stats.spain.parse import (
    canonical_json_bytes,
    parse_division_overview_page,
    parse_jornada_page,
    parse_listapar_weeks,
    parse_season_dropdown,
    parse_season_landing_divisions,
)

if TYPE_CHECKING:
    from psycopg import Connection

logger = get_logger(__name__)

# Cap the root ``GET /`` redirect probe in discovery so a hung root URL falls
# back to direct ``/{season}/`` landing pages in ~10s instead of stalling for
# 6 x 40s (~4.5 minutes).
_ROOT_REDIRECT_TIMEOUT_SECONDS = 10.0
_ROOT_REDIRECT_MAX_ATTEMPTS = 1


@dataclass(frozen=True, slots=True)
class SpainDiscoveryResult:
    """In-memory bundle returned by :func:`discover_spain` prior to landing."""

    current_season: str
    discovered_seasons: tuple[str, ...]
    divisions: tuple[SpainDivisionTarget, ...]
    standings: tuple[SpainStandingsRecord, ...]
    teams: tuple[SpainTeamTarget, ...]
    listapar_weeks: tuple[SpainListaparWeekTarget, ...]
    skipped_seasons: tuple[str, ...] = ()


def parse_season_arg(raw: str) -> str:
    """Validate a ``--seasons`` CLI argument (``YYYY-YYYY``)."""
    try:
        season, _ = validate_spain_season(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    return season


def validate_optional_limit(limit: int | None) -> int | None:
    """Validate an optional positive integer queue ``limit``."""
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(f"limit must be a positive integer, got {limit!r}")
    return limit


def check_known_seasons(
    connection: Connection[Any],
    seasons: Sequence[str],
) -> list[str]:
    """Validate requested seasons exist in ``ingest_spain.division_targets``."""
    if not seasons:
        raise ValueError("seasons must be a non-empty sequence")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in seasons:
        validated, _ = validate_spain_season(raw)
        if validated not in seen:
            seen.add(validated)
            cleaned.append(validated)

    rows = connection.execute(
        """
        SELECT DISTINCT season
        FROM ingest_spain.division_targets
        WHERE season = ANY(%(seasons)s::text[]);
        """,
        {"seasons": cleaned},
    ).fetchall()
    known = {str(row["season"]) for row in rows}
    unknown = [s for s in cleaned if s not in known]
    if unknown:
        raise ValueError(
            "Unknown Spain season(s) not in ingest_spain.division_targets: "
            + ", ".join(unknown)
            + " (run `make spain-discover` first)"
        )
    return cleaned


def load_discovery_state(
    connection: Connection[Any],
    *,
    today: date | None = None,
) -> tuple[str | None, frozenset[str]]:
    """Read current and already-settled completed seasons from ``ingest_spain``.

    A season is considered settled (skippable on routine discovery runs) only
    when:
    - it is active in ``division_targets`` and none of its active divisions are
      marked ``is_current_season``;
    - every active division has a ``standings_raw`` row (and regular ``liga_id=1``
      divisions have ``received_count > 0``);
    - today and the oldest ``standings_raw.fetched_at`` (UTC date) are both
      strictly past the ``July 15`` post-season grace boundary (matching
      ``052_ingest_spain.sql``); and
    - if any division uses ``player_reconstruct``, at least one active
      ``listapar_week_targets`` row exists for that season.
    """
    resolved_today = today or datetime.now(tz=UTC).date()
    current_row = connection.execute(
        """
        SELECT season
        FROM ingest_spain.division_targets
        WHERE is_current_season
          AND is_active
        ORDER BY season_start_year DESC, season DESC
        LIMIT 1;
        """
    ).fetchone()
    known_current = str(current_row["season"]) if current_row is not None else None

    completed_rows = connection.execute(
        """
        SELECT d.season
        FROM ingest_spain.division_targets AS d
        LEFT JOIN ingest_spain.standings_raw AS s
          ON s.season = d.season
          AND s.liga_id = d.liga_id
          AND s.grupo = d.grupo
          AND s.subgrupo = d.subgrupo
          AND s.sexo = d.sexo
        WHERE d.is_active
        GROUP BY d.season, d.season_start_year
        HAVING NOT bool_or(d.is_current_season)
          AND count(*) = count(s.season)
          AND bool_and(d.liga_id <> 1 OR COALESCE(s.received_count, 0) > 0)
          AND %(today)s::date > make_date(d.season_start_year + 1, 7, 15)
          AND min((s.fetched_at AT TIME ZONE 'UTC')::date)
              > make_date(d.season_start_year + 1, 7, 15)
          AND (
              NOT bool_or(d.collection_mode = 'player_reconstruct')
              OR EXISTS (
                  SELECT 1
                  FROM ingest_spain.listapar_week_targets AS lw
                  WHERE lw.season = d.season
                    AND lw.is_active
              )
          );
        """,
        {"today": resolved_today},
    ).fetchall()
    completed = frozenset(str(row["season"]) for row in completed_rows)
    return known_current, completed


def _candidate_fallback_seasons(
    *,
    start_season: int,
    known_current_season: str | None,
    today: date,
) -> list[str]:
    """Build ordered seed seasons to probe when root ``/`` fails.

    Never returns seasons older than ``known_current_season`` so a fallback
    can never regress ``is_current_season`` backwards during an outage.
    """
    candidates: list[str] = []
    seen: set[str] = set()
    min_year = start_season

    if known_current_season is not None:
        validated_known, known_yr = validate_spain_season(known_current_season)
        if known_yr >= start_season:
            min_year = known_yr
            seen.add(validated_known)
            candidates.append(validated_known)

    # RFETM seasons run roughly September through June.
    years = (
        (today.year, today.year - 1, today.year - 2)
        if today.month >= 7
        else (today.year - 1, today.year, today.year - 2)
    )
    for yr in years:
        if yr >= min_year:
            season_str = f"{yr}-{yr + 1}"
            validated, _ = validate_spain_season(season_str)
            if validated not in seen:
                seen.add(validated)
                candidates.append(validated)
    return candidates


async def _resolve_current_season_and_landing(
    client: SpainClient,
    *,
    start_season: int,
    known_current_season: str | None,
    today: date,
    on_progress: Callable[[str], None] | None = None,
) -> tuple[str, str, list[str]]:
    """Resolve current RFETM season, landing HTML, and season dropdown.

    Isolates root ``GET /`` (with a fast 10s, 1-attempt probe) so a hung root,
    transient 5xx, or non-redirect error page falls back to probing a season
    landing page directly, while never regressing below ``known_current_season``
    and never leaving an unready newer season in ``all_seasons`` to fail or
    invert flags downstream.
    """
    if on_progress is not None:
        on_progress(
            "Checking Spain RFETM current season (https://resultados.rfetm.es/)..."
        )
    root_season: str | None = None
    root_error: ApiError | None = None
    try:
        root_resp = await client.fetch_current_season(
            timeout=_ROOT_REDIRECT_TIMEOUT_SECONDS,
            max_attempts=_ROOT_REDIRECT_MAX_ATTEMPTS,
        )
        root_season = str(root_resp.data)
    except ApiError as error:
        if "Blocked " in str(error):
            raise
        if isinstance(error, ApiRequestError) and not (
            error.status_code is None or error.status_code >= 500
        ):
            raise
        root_error = error

    if root_season is not None:
        if on_progress is not None:
            on_progress(f"Root redirect -> {root_season}; fetching landing page...")
        landing_resp = await client.fetch_season_landing(root_season)
        landing_html = str(landing_resp.data)
        all_seasons = parse_season_dropdown(
            landing_html,
            current_season=root_season,
            start_season=start_season,
        )
        return root_season, landing_html, all_seasons

    if root_error is None:  # pragma: no cover - defensive guard
        raise ApiPayloadError("Failed to resolve current RFETM season")

    candidates = _candidate_fallback_seasons(
        start_season=start_season,
        known_current_season=known_current_season,
        today=today,
    )
    logger.warning(
        "spain_root_redirect_fallback",
        extra={
            "error": str(root_error),
            "status_code": getattr(root_error, "status_code", None),
            "candidates": candidates,
        },
    )
    if on_progress is not None:
        on_progress(
            f"Root redirect unavailable ({root_error}); "
            f"probing fallback season(s): {', '.join(candidates) or 'none'}..."
        )
    for candidate in candidates:
        if on_progress is not None:
            on_progress(f"  probing /{candidate}/...")
        try:
            seed_resp = await client.fetch_season_landing(candidate)
            seed_html = str(seed_resp.data)
            seed_seasons = parse_season_dropdown(
                seed_html,
                current_season=candidate,
                start_season=start_season,
            )
            if not parse_season_landing_divisions(seed_html, season=candidate):
                continue
        except ApiError:
            continue

        _, seed_year = validate_spain_season(candidate)
        newer_candidates = [
            season
            for season in reversed(seed_seasons)
            if validate_spain_season(season)[1] > seed_year
        ]
        unready_newer: set[str] = set()
        for newer in newer_candidates:
            if on_progress is not None:
                on_progress(f"  checking newer season /{newer}/...")
            try:
                newest_resp = await client.fetch_season_landing(newer)
                newest_html = str(newest_resp.data)
                newest_seasons = parse_season_dropdown(
                    newest_html,
                    current_season=newer,
                    start_season=start_season,
                )
                if parse_season_landing_divisions(newest_html, season=newer):
                    filtered_newest = [
                        s for s in newest_seasons if s not in unready_newer
                    ]
                    return newer, newest_html, filtered_newest
                unready_newer.add(newer)
                logger.warning(
                    "spain_fallback_newest_season_unready",
                    extra={
                        "seed_season": candidate,
                        "newest_season": newer,
                        "error": "0 Superdivision divisions on landing page",
                    },
                )
            except ApiError as newest_error:
                unready_newer.add(newer)
                logger.warning(
                    "spain_fallback_newest_season_unready",
                    extra={
                        "seed_season": candidate,
                        "newest_season": newer,
                        "error": str(newest_error),
                    },
                )

        filtered_seed = [s for s in seed_seasons if s not in unready_newer]
        return candidate, seed_html, filtered_seed

    raise root_error


async def discover_spain(
    client: SpainClient,
    *,
    seasons: Sequence[str] | None = None,
    start_season: int = 2021,
    skip_seasons: Collection[str] = (),
    known_current_season: str | None = None,
    today: date | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> SpainDiscoveryResult:
    """Discover RFETM seasons, Superdivision divisions, standings, clubs, and weeks."""
    validated_start = validate_spain_start_year(start_season)
    resolved_today = today or datetime.now(tz=UTC).date()
    validated_known_current: str | None = None
    if known_current_season is not None:
        validated_known_current, _ = validate_spain_season(known_current_season)

    skip_set: set[str] = set()
    for raw_skip in skip_seasons:
        validated_skip, _ = validate_spain_season(raw_skip)
        skip_set.add(validated_skip)

    (
        current_season,
        current_landing_html,
        all_seasons,
    ) = await _resolve_current_season_and_landing(
        client,
        start_season=validated_start,
        known_current_season=validated_known_current,
        today=resolved_today,
        on_progress=on_progress,
    )

    skipped_seasons: list[str] = []
    if seasons is not None:
        if not seasons:
            raise ValueError("seasons must be non-empty when provided")
        requested: list[str] = []
        seen_req: set[str] = set()
        for raw in seasons:
            validated_s, _ = validate_spain_season(raw)
            if validated_s not in seen_req:
                seen_req.add(validated_s)
                requested.append(validated_s)
        target_seasons = requested
    else:
        target_seasons = []
        for season in all_seasons:
            if season != current_season and season in skip_set:
                skipped_seasons.append(season)
            else:
                target_seasons.append(season)
        if skipped_seasons:
            logger.info(
                "spain_discover_skipping_completed_seasons",
                extra={
                    "current_season": current_season,
                    "skipped_seasons": skipped_seasons,
                    "target_seasons": target_seasons,
                },
            )

    if on_progress is not None:
        skip_msg = (
            f", skipping {len(skipped_seasons):,} settled "
            f"{plural(len(skipped_seasons), 'season')}"
            if skipped_seasons
            else ""
        )
        on_progress(
            f"Current season: {current_season}; discovering "
            f"{len(target_seasons):,} {plural(len(target_seasons), 'season')} "
            f"({', '.join(target_seasons)}){skip_msg}..."
        )

    divisions_out: list[SpainDivisionTarget] = []
    standings_out: list[SpainStandingsRecord] = []
    teams_by_key: dict[tuple[str, int], SpainTeamTarget] = {}
    weeks_out: list[SpainListaparWeekTarget] = []

    for season_idx, season in enumerate(target_seasons, start=1):
        _, season_start_year = validate_spain_season(season)
        is_current = season == current_season

        if season == current_season:
            landing_html = current_landing_html
        else:
            if on_progress is not None:
                on_progress(
                    f"  [{season_idx}/{len(target_seasons)}] {season}: "
                    "fetching landing page..."
                )
            landing_resp = await client.fetch_season_landing(season)
            landing_html = str(landing_resp.data)

        raw_divs = parse_season_landing_divisions(landing_html, season=season)
        if not raw_divs:
            raise ApiPayloadError(
                f"No Superdivision divisions found on RFETM landing page for {season}"
            )
        if on_progress is not None:
            on_progress(
                f"  [{season_idx}/{len(target_seasons)}] {season}: "
                f"fetching {len(raw_divs)} {plural(len(raw_divs), 'division')} "
                "(overviews + first-jornada probes)..."
            )

        # Fetch jornada=0 overview for every Superdivision division in this season.
        overviews: list[tuple[dict[str, Any], dict[str, Any], datetime]] = []
        season_tempo_b64: str | None = None
        for div in raw_divs:
            ov_resp = await client.fetch_division_jornada(
                season=season,
                liga_code=str(div["liga_code"]),
                grupo=int(div["grupo"]),
                subgrupo=str(div["subgrupo"]),
                jornada=0,
                sexo=str(div["sexo"]),
                allow_zero=True,
            )
            fetched_at = datetime.now(tz=UTC)
            overview = parse_division_overview_page(
                str(ov_resp.data),
                season=season,
                liga_id=int(div["liga_id"]),
                liga_code=str(div["liga_code"]),
                grupo=int(div["grupo"]),
                subgrupo=str(div["subgrupo"]),
                sexo=str(div["sexo"]),
            )
            if overview["tempo_b64"] and season_tempo_b64 is None:
                season_tempo_b64 = str(overview["tempo_b64"])
            overviews.append((div, overview, fetched_at))

        season_needs_listapar = False
        for div, overview, fetched_at in overviews:
            tempo_b64 = overview["tempo_b64"] or season_tempo_b64
            if not tempo_b64:
                raise ApiPayloadError(
                    f"Could not discover tempo_b64 for {season} "
                    f"liga={div['liga_id']} sexo={div['sexo']}"
                )

            jornada_numbers: list[int] = list(overview["jornada_numbers"])
            if not jornada_numbers:
                raise ApiPayloadError(
                    f"No jornada_numbers discovered for {season} "
                    f"liga={div['liga_id']} sexo={div['sexo']}"
                )

            # Probe jornada_numbers[0] (NEVER hardcoded jornada=1) to detect mode.
            first_jornada = jornada_numbers[0]
            probe_resp = await client.fetch_division_jornada(
                season=season,
                liga_code=str(div["liga_code"]),
                grupo=int(div["grupo"]),
                subgrupo=str(div["subgrupo"]),
                jornada=first_jornada,
                sexo=str(div["sexo"]),
                allow_zero=False,
            )
            probe_parsed = parse_jornada_page(
                str(probe_resp.data),
                season=season,
                liga_id=int(div["liga_id"]),
                liga_code=str(div["liga_code"]),
                grupo=int(div["grupo"]),
                subgrupo=str(div["subgrupo"]),
                sexo=str(div["sexo"]),
                jornada=first_jornada,
            )

            standings_payload = dict(overview["standings_payload"])
            standings_payload["tempo_b64"] = tempo_b64
            standings_teams = standings_payload.get("teams") or []
            total_played_ties = sum(
                int(t.get("played_ties") or 0) for t in standings_teams
            )

            if probe_parsed["ties"]:
                collection_mode: SpainCollectionMode = "jornada"
            elif total_played_ties > 0:
                collection_mode = "player_reconstruct"
                season_needs_listapar = True
            elif is_current:
                collection_mode = "jornada"
            else:
                raise ApiPayloadError(
                    f"Completed season {season} liga={div['liga_id']} "
                    f"sexo={div['sexo']} returned 0 standings played_ties and "
                    f"0 match sheets on jornada={first_jornada}"
                )

            division_name = str(overview["division_name"] or div["division_name"])
            divisions_out.append(
                SpainDivisionTarget(
                    season=season,
                    season_start_year=season_start_year,
                    liga_id=int(div["liga_id"]),
                    liga_code=str(div["liga_code"]),
                    grupo=int(div["grupo"]),
                    subgrupo=str(div["subgrupo"]),
                    sexo=div["sexo"],
                    tempo_b64=tempo_b64,
                    division_name=division_name,
                    collection_mode=collection_mode,
                    jornada_numbers=tuple(jornada_numbers),
                    is_current_season=is_current,
                    is_active=True,
                )
            )

            standings_bytes = canonical_json_bytes(standings_payload)
            standings_out.append(
                SpainStandingsRecord(
                    season=season,
                    liga_id=int(div["liga_id"]),
                    grupo=int(div["grupo"]),
                    subgrupo=str(div["subgrupo"]),
                    sexo=div["sexo"],
                    payload=standings_payload,
                    payload_sha256=hashlib.sha256(standings_bytes).hexdigest(),
                    received_count=count_standings_teams(standings_payload),
                    fetched_at=fetched_at,
                )
            )

            for team_entry in overview["discovered_teams"]:
                tid = int(team_entry["team_id"])
                tname = str(team_entry["team_name"])
                teams_by_key.setdefault(
                    (season, tid),
                    SpainTeamTarget(
                        season=season,
                        team_id=tid,
                        season_start_year=season_start_year,
                        tempo_b64=tempo_b64,
                        team_name=tname,
                        is_current_season=is_current,
                        is_active=True,
                    ),
                )

        if season_needs_listapar:
            lp_resp = await client.fetch_listapar_init(season)
            week_isos = parse_listapar_weeks(str(lp_resp.data), season=season)
            for wk_iso in week_isos:
                weeks_out.append(
                    SpainListaparWeekTarget(
                        season=season,
                        lunes_semana=date.fromisoformat(wk_iso),
                        season_start_year=season_start_year,
                        is_current_season=is_current,
                        is_active=True,
                    )
                )

    return SpainDiscoveryResult(
        current_season=current_season,
        discovered_seasons=tuple(target_seasons),
        divisions=tuple(divisions_out),
        standings=tuple(standings_out),
        teams=tuple(teams_by_key.values()),
        listapar_weeks=tuple(weeks_out),
        skipped_seasons=tuple(skipped_seasons),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-spain-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover Spanish RFETM Superdivision seasons, divisions, standings, "
            "clubs, and listapar weeks into ingest_spain."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        type=parse_season_arg,
        default=None,
        help="Optional list of seasons to discover (e.g. 2025-2026 2026-2027).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "Re-discover already-completed historical seasons instead of skipping them."
        ),
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    started_at = datetime.now(tz=UTC)
    entity_key = ",".join(args.seasons) if args.seasons else "all"

    try:
        with get_connection(autocommit=True) as connection:
            known_current_season, completed_seasons = load_discovery_state(connection)
        skip_seasons: Collection[str] = (
            () if (args.seasons is not None or args.force) else completed_seasons
        )

        def _emit_progress(message: str) -> None:
            print(message, flush=True)  # noqa: T201

        async def _run() -> SpainDiscoveryResult:
            async with SpainClient(settings=settings) as client:
                return await discover_spain(
                    client,
                    seasons=args.seasons,
                    start_season=settings.spain_start_season,
                    skip_seasons=skip_seasons,
                    known_current_season=known_current_season,
                    on_progress=None if settings.log_json else _emit_progress,
                )

        result = asyncio.run(_run())
        with get_connection(autocommit=True) as connection:
            div_cnt, st_cnt, team_cnt, week_cnt = land_discovery_targets(
                connection,
                result.divisions,
                result.standings,
                result.teams,
                result.listapar_weeks,
                current_season=result.current_season,
                clear_other_current_seasons=(args.seasons is None),
            )
            safe_record_run(
                lambda rec: record_run(connection, rec, schema="ingest_spain"),
                RunRecord(
                    endpoint=ENDPOINT_SPAIN_DISCOVER,
                    entity_key=entity_key,
                    status=STATUS_SUCCEEDED,
                    started_at=started_at,
                    http_status=200,
                    received_count=div_cnt,
                ),
            )
    except (ApiError, ValueError) as error:
        logger.error(
            "spain_discover_failed",
            exc_info=True,
            extra={"entity_key": entity_key, "error": str(error)},
        )
        try:
            with get_connection(autocommit=True) as connection:
                safe_record_run(
                    lambda rec: record_run(connection, rec, schema="ingest_spain"),
                    RunRecord(
                        endpoint=ENDPOINT_SPAIN_DISCOVER,
                        entity_key=entity_key,
                        status=STATUS_FAILED,
                        started_at=started_at,
                        error=str(error),
                    ),
                )
        except Exception as db_error:
            logger.warning(
                "spain_discover_failure_not_recorded",
                extra={"entity_key": entity_key, "error": str(db_error)},
            )
        return 1

    skipped_note = (
        f" (skipped {len(result.skipped_seasons):,} completed "
        f"{plural(len(result.skipped_seasons), 'season')})"
        if result.skipped_seasons
        else ""
    )
    print(  # noqa: T201
        f"Discovered Spain RFETM (current={result.current_season}): "
        f"{div_cnt:,} {plural(div_cnt, 'division')}, "
        f"{st_cnt:,} standings, "
        f"{team_cnt:,} {plural(team_cnt, 'team')}, "
        f"{week_cnt:,} {plural(week_cnt, 'listapar week')}"
        f"{skipped_note}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
