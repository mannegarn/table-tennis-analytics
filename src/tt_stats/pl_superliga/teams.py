"""Collect Polish club equipment and rosters into ``ingest_pl_superliga.teams_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypeGuard

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.pl_superliga_api import PlSuperligaClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_PL_SUPERLIGA_TEAM
from tt_stats.pl_superliga.discover import check_known_seasons, parse_season_arg
from tt_stats.pl_superliga.land import TeamKey, land_teams_chunk
from tt_stats.pl_superliga.parse import canonical_json_bytes, parse_team_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Active refreshes first, then post-season/stale catch-ups, then new teams.
_PENDING_TEAMS_SQL = """
SELECT
    p.team_id,
    p.league_id,
    p.season,
    p.season_start_year,
    p.division,
    p.reason
FROM ingest_pl_superliga.teams_pending AS p
WHERE %(seasons)s::text[] IS NULL
   OR p.season = ANY(%(seasons)s::text[])
ORDER BY
    CASE p.reason
        WHEN 'current_refresh' THEN 0
        WHEN 'post_season_refresh' THEN 1
        WHEN 'stale_after_season_end' THEN 2
        ELSE 3
    END,
    p.season_start_year DESC,
    p.league_id ASC,
    p.team_id ASC;
"""


def _is_positive_int(value: Any) -> TypeGuard[int]:
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


def pending_teams(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
) -> list[tuple[TeamKey, str]]:
    """Return ``(TeamKey, reason)`` pairs pending club page collection."""
    validated_seasons = (
        check_known_seasons(connection, seasons) if seasons is not None else None
    )
    rows = connection.execute(
        _PENDING_TEAMS_SQL,
        {"seasons": validated_seasons},
    ).fetchall()
    queue = [
        (
            TeamKey(
                team_id=int(row["team_id"]),
                league_id=int(row["league_id"]),
                season=str(row["season"]),
                season_start_year=int(row["season_start_year"]),
                division=str(row["division"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


async def _fetch_team_profile(
    client: PlSuperligaClient,
    key: TeamKey,
) -> ApiResponse:
    """Fetch HTML, parse to canonical JSONB, and return canonical bytes for hashing."""
    response = await client.fetch_team(key.team_id)
    try:
        parsed = parse_team_page(response.data, expected_team_id=key.team_id)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: TeamKey, raw: object) -> Checked:
    """Validate one parsed Polish club payload against ``key``."""
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected parsed team JSON object, got {type(raw).__name__}"
        )

    roster = object_rows(raw.get("roster"), what="roster rows")
    problems: list[str] = []

    team_id = raw.get("team_id")
    if (
        isinstance(team_id, bool)
        or not isinstance(team_id, int)
        or team_id != key.team_id
    ):
        problems.append(f"team_id mismatch: expected {key.team_id}, got {team_id!r}")
    team_name = raw.get("team_name")
    if not isinstance(team_name, str) or not team_name.strip():
        problems.append(f"missing non-empty 'team_name': {team_name!r}")
    if raw.get("season") != key.season:
        problems.append(
            f"season mismatch: expected {key.season!r}, got {raw.get('season')!r}"
        )

    league_id = raw.get("league_id")
    if league_id is not None and (
        isinstance(league_id, bool)
        or not isinstance(league_id, int)
        or league_id != key.league_id
    ):
        problems.append(
            f"league_id mismatch: expected {key.league_id}, got {league_id!r}"
        )
    division = raw.get("division")
    if (division is not None or raw.get("league_name")) and division != key.division:
        problems.append(
            f"division mismatch: expected {key.division!r}, got {division!r}"
        )

    seen_players: set[int] = set()
    for idx, player in enumerate(roster):
        pid = player.get("player_id")
        if not _is_positive_int(pid):
            problems.append(f"roster[{idx}] invalid 'player_id': {pid!r}")
        elif pid in seen_players:
            problems.append(f"roster[{idx}] duplicate 'player_id': {pid}")
        else:
            seen_players.add(pid)
        full_name = player.get("full_name")
        if not isinstance(full_name, str) or not full_name.strip():
            problems.append(f"roster[{idx}] missing non-empty 'full_name'")

    return Checked(
        len(roster),
        error=rows_error(problems),
        payload=raw,
    )


TEAMS = Endpoint[TeamKey, PlSuperligaClient](
    name="pl_superliga_teams",
    endpoint=ENDPOINT_PL_SUPERLIGA_TEAM,
    unit="team",
    found_label="players",
    fetch=_fetch_team_profile,
    check=check_payload,
    raw_table="ingest_pl_superliga.teams_raw",
    entity_key=lambda key: str(key.team_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[TeamKey, str | None]]:
    return pending_teams(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-pl-superliga-teams-collect``."""
    return collector_main(
        TEAMS,
        argv,
        description=(
            "Fetch pending Polish club equipment and rosters into "
            "ingest_pl_superliga.teams_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to clubs in these seasons (e.g. 2025-2026).",
        queue=_queue,
        client_factory=PlSuperligaClient,
        land_chunk=land_teams_chunk,
        ingest_schema="ingest_pl_superliga",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.pl_superliga_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
