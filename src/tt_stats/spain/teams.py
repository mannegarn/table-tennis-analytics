"""Collect Spanish RFETM club equipment, venue, and roster pages (``eqdat=``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.spain_api import SpainClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_SPAIN_TEAM
from tt_stats.spain.discover import (
    check_known_seasons,
    parse_season_arg,
    validate_optional_limit,
)
from tt_stats.spain.land import SpainTeamKey, count_team_roster, land_teams_chunk
from tt_stats.spain.parse import canonical_json_bytes, parse_team_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_TEAMS_SQL = """
SELECT
    p.season,
    p.team_id,
    p.tempo_b64,
    p.reason
FROM ingest_spain.teams_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'new' THEN 0
        WHEN 'current_weekly' THEN 1
        WHEN 'post_season_grace' THEN 2
        ELSE 3
    END,
    p.season_start_year DESC,
    p.team_id ASC;
"""

# Explicit --seasons runs read team_targets (NEVER teams_raw).
_EXPLICIT_TEAMS_SQL = """
SELECT
    tt.season,
    tt.team_id,
    tt.tempo_b64
FROM ingest_spain.team_targets AS tt
WHERE tt.is_active
  AND tt.season = ANY(%(seasons)s::text[])
ORDER BY tt.season_start_year DESC, tt.team_id ASC;
"""


def pending_teams(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[SpainTeamKey, str]]:
    """Return ``(SpainTeamKey, reason)`` pairs pending club profile collection."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_TEAMS_SQL).fetchall()
    queue = [
        (
            SpainTeamKey(
                season=str(row["season"]),
                team_id=int(row["team_id"]),
                tempo_b64=str(row["tempo_b64"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


async def _fetch_team(client: SpainClient, key: SpainTeamKey) -> ApiResponse:
    response = await client.fetch_team(
        season=key.season,
        team_id=key.team_id,
        tempo_b64=key.tempo_b64,
    )
    try:
        parsed = parse_team_page(
            str(response.data),
            season=key.season,
            team_id=key.team_id,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: SpainTeamKey, raw: object) -> Checked:
    """Validate one parsed RFETM ``eqdat=`` club payload (0 licenses allowed)."""
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected JSON object for Spain team {key.entity_key}, "
            f"got {type(raw).__name__}"
        )
    if raw.get("season") != key.season or raw.get("team_id") != key.team_id:
        raise PayloadShapeError(
            f"Spain team payload keys mismatch requested {key.entity_key}"
        )
    roster = object_rows(raw.get("roster"), what="team roster entries")
    problems: list[str] = []
    for idx, entry in enumerate(roster):
        lic = entry.get("lic")
        if (
            not isinstance(lic, str)
            or not lic.isascii()
            or not lic.isdigit()
            or not (1 <= len(lic) <= 12)
        ):
            problems.append(f"roster[{idx}] invalid lic={lic!r}")
        raw_name = entry.get("raw_name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            problems.append(f"roster[{idx}] blank raw_name")

    return Checked(
        received_count=count_team_roster(raw),
        error=rows_error(problems),
        payload=raw,
    )


TEAMS = Endpoint[SpainTeamKey, SpainClient](
    name="spain_teams",
    endpoint=ENDPOINT_SPAIN_TEAM,
    unit="team",
    found_label="licenses",
    fetch=_fetch_team,
    check=check_payload,
    raw_table="ingest_spain.teams_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[SpainTeamKey, str | None]]:
    if seasons is None:
        return pending_teams(connection)
    requested = check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_TEAMS_SQL,
        {"seasons": requested},
    ).fetchall()
    return [
        (
            SpainTeamKey(
                season=str(row["season"]),
                team_id=int(row["team_id"]),
                tempo_b64=str(row["tempo_b64"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-spain-teams-collect``."""
    return collector_main(
        TEAMS,
        argv,
        description=(
            "Fetch pending RFETM Superdivision club equipment/rosters into "
            "ingest_spain.teams_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit seasons (e.g. 2025-2026 2026-2027) to collect from "
            "team_targets, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=SpainClient,
        land_chunk=land_teams_chunk,
        ingest_schema="ingest_spain",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.spain_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
