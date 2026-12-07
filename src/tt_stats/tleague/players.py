"""Collect T.League player profile payloads into ``ingest_tleague.players_raw``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.tleague_api import TleagueClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TLEAGUE_PLAYER
from tt_stats.tleague.land import PlayerKey, land_players_chunk, player_entity_key
from tt_stats.tleague.parse import (
    is_player_not_found_html,
    parse_player_profile_html,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Newest season first, then deterministic numeric-order player_id.
_PENDING_PLAYERS_SQL = """
WITH pending AS (
    SELECT
        p.player_id,
        p.season,
        p.season_start_year,
        p.reason
    FROM ingest_tleague.players_pending AS p
    WHERE %(seasons)s::text[] IS NULL
       OR p.season = ANY(%(seasons)s::text[])
),
player_match_seasons AS (
    SELECT DISTINCT
        btrim(pl.value ->> 'player_id') AS player_id,
        m.season_start_year
    FROM ingest_tleague.matches_raw AS m
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(m.payload -> 'rubbers') = 'array'
                THEN m.payload -> 'rubbers'
            ELSE '[]'::jsonb
        END
    ) AS rub
    CROSS JOIN LATERAL (
        VALUES
            (rub.value -> 'home_players'),
            (rub.value -> 'away_players')
    ) AS side_arr (players_json)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(rub.value) = 'object'
             AND jsonb_typeof(side_arr.players_json) = 'array'
                THEN side_arr.players_json
            ELSE '[]'::jsonb
        END
    ) AS pl
    WHERE jsonb_typeof(pl.value) = 'object'
      AND jsonb_typeof(pl.value -> 'player_id') IN ('string', 'number')
      AND btrim(pl.value ->> 'player_id') ~ '^[1-9][0-9]*$'
    UNION
    SELECT DISTINCT
        btrim(pl.value ->> 'player_id') AS player_id,
        m.season_start_year
    FROM ingest_tleague.matches_raw AS m
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(m.payload -> 'bench_players') = 'array'
                THEN m.payload -> 'bench_players'
            ELSE '[]'::jsonb
        END
    ) AS pl
    WHERE jsonb_typeof(pl.value) = 'object'
      AND jsonb_typeof(pl.value -> 'player_id') IN ('string', 'number')
      AND btrim(pl.value ->> 'player_id') ~ '^[1-9][0-9]*$'
)
SELECT
    p.player_id,
    p.season,
    p.season_start_year,
    p.reason,
    COALESCE(
        ARRAY_AGG(DISTINCT pms.season_start_year ORDER BY pms.season_start_year DESC)
        FILTER (
            WHERE pms.season_start_year IS NOT NULL
              AND pms.season_start_year < p.season_start_year
        ),
        ARRAY[]::integer[]
    ) AS fallback_season_years
FROM pending AS p
LEFT JOIN player_match_seasons AS pms
    ON pms.player_id = p.player_id
   AND pms.season_start_year < p.season_start_year
GROUP BY
    p.player_id,
    p.season,
    p.season_start_year,
    p.reason
ORDER BY
    p.season_start_year DESC,
    length(p.player_id) ASC,
    p.player_id ASC;
"""


@dataclass(frozen=True, slots=True)
class PlayerFallbackHtml:
    """Profile HTML fetched from an earlier season when the latest is missing."""

    html: str
    source_season: str
    source_season_start_year: int


def pending_players(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
) -> list[tuple[PlayerKey, str]]:
    """Return ``(PlayerKey, reason)`` pairs pending collection."""
    rows = connection.execute(
        _PENDING_PLAYERS_SQL,
        {"seasons": list(seasons) if seasons is not None else None},
    ).fetchall()
    queue = [
        (
            PlayerKey(
                player_id=str(row["player_id"]),
                season=str(row["season"]),
                season_start_year=int(row["season_start_year"]),
                fallback_season_years=tuple(
                    int(y) for y in (row.get("fallback_season_years") or ())
                ),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


async def _fetch_player(client: TleagueClient, key: PlayerKey) -> ApiResponse:
    """Fetch a player profile, falling back to earlier seasons on missing pages."""
    response = await client.fetch_player_detail(key.player_id, key.season_start_year)
    if not is_player_not_found_html(response.data):
        return response

    last_response = response
    for fallback_year in key.fallback_season_years:
        fallback_response = await client.fetch_player_detail(
            key.player_id, fallback_year
        )
        if not is_player_not_found_html(fallback_response.data):
            return ApiResponse(
                status_code=fallback_response.status_code,
                content=fallback_response.content,
                data=PlayerFallbackHtml(
                    html=fallback_response.data,
                    source_season=f"{fallback_year}-{fallback_year + 1}",
                    source_season_start_year=fallback_year,
                ),
            )
        last_response = fallback_response

    attempted = [key.season_start_year, *key.fallback_season_years]
    sentinel: dict[str, Any] = {
        "player_id": key.player_id,
        "season": key.season,
        "season_start_year": key.season_start_year,
        "not_found": True,
        "attempted_season_years": attempted,
    }
    return ApiResponse(
        status_code=last_response.status_code,
        content=last_response.content,
        data=sentinel,
    )


def check_payload(key: PlayerKey, raw: object) -> Checked:
    """Parse (if HTML) and validate one T.League player profile payload."""
    if isinstance(raw, PlayerFallbackHtml):
        try:
            parsed = parse_player_profile_html(
                raw.html,
                player_id=key.player_id,
                season=raw.source_season,
                season_start_year=raw.source_season_start_year,
            )
        except ApiPayloadError as error:
            raise PayloadShapeError(str(error)) from error
        payload: object = {
            **parsed,
            "season": key.season,
            "season_start_year": key.season_start_year,
            "profile_source_season": raw.source_season,
            "profile_source_season_start_year": raw.source_season_start_year,
        }
    elif isinstance(raw, str):
        try:
            payload = parse_player_profile_html(
                raw,
                player_id=key.player_id,
                season=key.season,
                season_start_year=key.season_start_year,
            )
        except ApiPayloadError as error:
            raise PayloadShapeError(str(error)) from error
    else:
        payload = raw

    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected player HTML or JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    if str(payload.get("player_id", "")).strip() != key.player_id:
        problems.append(
            f"player_id mismatch: expected {key.player_id!r}, "
            f"got {payload.get('player_id')!r}"
        )
    if payload.get("not_found") is True:
        return Checked(0, error=rows_error(problems), payload=payload)

    name_ja = payload.get("name_ja")
    if not isinstance(name_ja, str) or not name_ja.strip():
        problems.append("missing non-empty 'name_ja'")

    return Checked(1, error=rows_error(problems), payload=payload)


PLAYERS = Endpoint[PlayerKey, TleagueClient](
    name="tleague_players",
    endpoint=ENDPOINT_TLEAGUE_PLAYER,
    unit="player",
    found_label="profiles",
    fetch=_fetch_player,
    check=check_payload,
    raw_table="ingest_tleague.players_raw",
    entity_key=player_entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[PlayerKey, str | None]]:
    return pending_players(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-tleague-players-collect``."""
    return collector_main(
        PLAYERS,
        argv,
        description=(
            "Fetch pending T.League player profiles into ingest_tleague.players_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to players seen in these seasons (e.g. 2025-2026).",
        queue=_queue,
        client_factory=TleagueClient,
        land_chunk=land_players_chunk,
        ingest_schema="ingest_tleague",
        ids_type=str,
        concurrency=lambda settings: settings.tleague_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
