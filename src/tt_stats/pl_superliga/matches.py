"""Collect Polish team-tie match protocols into ``ingest_pl_superliga.matches_raw``."""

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
from tt_stats.core.ingest_runs import ENDPOINT_PL_SUPERLIGA_MATCH
from tt_stats.pl_superliga.discover import check_known_seasons, parse_season_arg
from tt_stats.pl_superliga.land import MatchKey, land_matches_chunk
from tt_stats.pl_superliga.parse import canonical_json_bytes, parse_match_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Late verifications and unverified grace-window ties first, then new ties.
_PENDING_MATCHES_SQL = """
SELECT
    p.match_id,
    p.league_id,
    p.season,
    p.season_start_year,
    p.division,
    p.is_verified_badge,
    p.reason
FROM ingest_pl_superliga.matches_pending AS p
WHERE %(seasons)s::text[] IS NULL
   OR p.season = ANY(%(seasons)s::text[])
ORDER BY
    CASE p.reason
        WHEN 'newly_verified' THEN 0
        WHEN 'unverified_grace_window' THEN 1
        WHEN 'stale_unverified' THEN 2
        ELSE 3
    END,
    p.season_start_year DESC,
    p.match_date DESC NULLS LAST,
    p.match_id ASC;
"""


def _is_positive_int(value: Any) -> TypeGuard[int]:
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


def _is_non_negative_int(value: Any) -> TypeGuard[int]:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def _exact_int_eq(value: Any, expected: int) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value == expected


def pending_matches(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
) -> list[tuple[MatchKey, str]]:
    """Return ``(MatchKey, reason)`` pairs pending match protocol collection."""
    validated_seasons = (
        check_known_seasons(connection, seasons) if seasons is not None else None
    )
    rows = connection.execute(
        _PENDING_MATCHES_SQL,
        {"seasons": validated_seasons},
    ).fetchall()
    queue = [
        (
            MatchKey(
                match_id=int(row["match_id"]),
                league_id=int(row["league_id"]),
                season=str(row["season"]),
                season_start_year=int(row["season_start_year"]),
                division=str(row["division"]),
                schedule_is_verified_badge=bool(row["is_verified_badge"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


async def _fetch_match_protocol(
    client: PlSuperligaClient,
    key: MatchKey,
) -> ApiResponse:
    """Fetch HTML, parse to canonical JSONB, and return canonical bytes for hashing."""
    response = await client.fetch_match(key.match_id)
    try:
        parsed = parse_match_page(response.data, expected_match_id=key.match_id)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: MatchKey, raw: object) -> Checked:
    """Validate one parsed Polish team-tie match protocol payload against ``key``."""
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected parsed match JSON object, got {type(raw).__name__}"
        )

    rubbers = object_rows(raw.get("rubbers"), what="rubber rows")
    home_score = raw.get("home_score")
    away_score = raw.get("away_score")
    is_verified = raw.get("is_verified")

    if not rubbers:
        valid_walkover_score = (
            _is_non_negative_int(home_score)
            and _is_non_negative_int(away_score)
            and (max(home_score, away_score) > 0 or is_verified is True)
        )
        if not valid_walkover_score:
            raise PayloadShapeError(
                f"match_id={key.match_id} has 0 rubbers and no valid "
                f"completed/verified tie score (home_score={home_score!r}, "
                f"away_score={away_score!r}, is_verified={is_verified!r})"
            )

    problems: list[str] = []
    if home_score is not None and not _is_non_negative_int(home_score):
        problems.append(f"invalid 'home_score': {home_score!r}")
    if away_score is not None and not _is_non_negative_int(away_score):
        problems.append(f"invalid 'away_score': {away_score!r}")

    match_id = raw.get("match_id")
    if not _exact_int_eq(match_id, key.match_id):
        problems.append(f"match_id mismatch: expected {key.match_id}, got {match_id!r}")
    if raw.get("season") != key.season:
        problems.append(
            f"season mismatch: expected {key.season!r}, got {raw.get('season')!r}"
        )

    league_id = raw.get("league_id")
    if league_id is not None and not _exact_int_eq(league_id, key.league_id):
        problems.append(
            f"league_id mismatch: expected {key.league_id}, got {league_id!r}"
        )
    division = raw.get("division")
    if (division is not None or raw.get("league_name")) and division != key.division:
        problems.append(
            f"division mismatch: expected {key.division!r}, got {division!r}"
        )

    if is_verified is not None and not isinstance(is_verified, bool):
        problems.append(f"non-boolean 'is_verified': {is_verified!r}")

    seen_rubbers: set[int] = set()
    for idx, rubber in enumerate(rubbers):
        rnum = rubber.get("rubber_number")
        if not _is_positive_int(rnum):
            problems.append(f"rubbers[{idx}] invalid 'rubber_number': {rnum!r}")
        elif rnum in seen_rubbers:
            problems.append(f"rubbers[{idx}] duplicate 'rubber_number': {rnum}")
        else:
            seen_rubbers.add(rnum)
        for side_key in ("home_players", "away_players"):
            side = rubber.get(side_key)
            if not isinstance(side, list):
                problems.append(f"rubbers[{idx}].{side_key} is not a list")
                continue
            for p_idx, player in enumerate(side):
                if not isinstance(player, dict) or not _is_positive_int(
                    player.get("player_id")
                ):
                    problems.append(
                        f"rubbers[{idx}].{side_key}[{p_idx}] invalid player_id"
                    )
        games = rubber.get("games")
        if not isinstance(games, list) or not all(isinstance(g, dict) for g in games):
            problems.append(f"rubbers[{idx}].games must be a list of objects")

    return Checked(
        len(rubbers),
        error=rows_error(problems),
        payload=raw,
        facts={"verified": is_verified},
    )


MATCHES = Endpoint[MatchKey, PlSuperligaClient](
    name="pl_superliga_matches",
    endpoint=ENDPOINT_PL_SUPERLIGA_MATCH,
    unit="match",
    found_label="rubbers",
    fetch=_fetch_match_protocol,
    check=check_payload,
    raw_table="ingest_pl_superliga.matches_raw",
    entity_key=lambda key: str(key.match_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[MatchKey, str | None]]:
    return pending_matches(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-pl-superliga-matches-collect``."""
    return collector_main(
        MATCHES,
        argv,
        description=(
            "Fetch pending Polish team-tie match protocols into "
            "ingest_pl_superliga.matches_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to ties in these seasons (e.g. 2025-2026).",
        queue=_queue,
        client_factory=PlSuperligaClient,
        land_chunk=land_matches_chunk,
        ingest_schema="ingest_pl_superliga",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.pl_superliga_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
