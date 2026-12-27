"""Discover Spanish RFETM Superdivision seasons, divisions, clubs, and weeks."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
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


@dataclass(frozen=True, slots=True)
class SpainDiscoveryResult:
    """In-memory bundle returned by :func:`discover_spain` prior to landing."""

    current_season: str
    discovered_seasons: tuple[str, ...]
    divisions: tuple[SpainDivisionTarget, ...]
    standings: tuple[SpainStandingsRecord, ...]
    teams: tuple[SpainTeamTarget, ...]
    listapar_weeks: tuple[SpainListaparWeekTarget, ...]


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


async def discover_spain(
    client: SpainClient,
    *,
    seasons: Sequence[str] | None = None,
    start_season: int = 2021,
) -> SpainDiscoveryResult:
    """Discover RFETM seasons, Superdivision divisions, standings, clubs, and weeks."""
    validated_start = validate_spain_start_year(start_season)

    root_resp = await client.fetch_current_season()
    current_season = str(root_resp.data)
    current_landing_resp = await client.fetch_season_landing(current_season)
    current_landing_html = str(current_landing_resp.data)

    all_seasons = parse_season_dropdown(
        current_landing_html,
        current_season=current_season,
        start_season=validated_start,
    )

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
        target_seasons = all_seasons

    divisions_out: list[SpainDivisionTarget] = []
    standings_out: list[SpainStandingsRecord] = []
    teams_by_key: dict[tuple[str, int], SpainTeamTarget] = {}
    weeks_out: list[SpainListaparWeekTarget] = []

    for season in target_seasons:
        _, season_start_year = validate_spain_season(season)
        is_current = season == current_season

        if season == current_season:
            landing_html = current_landing_html
        else:
            landing_resp = await client.fetch_season_landing(season)
            landing_html = str(landing_resp.data)

        raw_divs = parse_season_landing_divisions(landing_html, season=season)
        if not raw_divs:
            raise ApiPayloadError(
                f"No Superdivision divisions found on RFETM landing page for {season}"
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
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    started_at = datetime.now(tz=UTC)
    entity_key = ",".join(args.seasons) if args.seasons else "all"

    async def _run() -> SpainDiscoveryResult:
        async with SpainClient(settings=settings) as client:
            return await discover_spain(
                client,
                seasons=args.seasons,
                start_season=settings.spain_start_season,
            )

    try:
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

    print(  # noqa: T201
        f"Discovered Spain RFETM (current={result.current_season}): "
        f"{div_cnt:,} {plural(div_cnt, 'division')}, "
        f"{st_cnt:,} standings, "
        f"{team_cnt:,} {plural(team_cnt, 'team')}, "
        f"{week_cnt:,} {plural(week_cnt, 'listapar week')}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
