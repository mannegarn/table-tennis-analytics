"""Collect RFETM ``op=rk`` rankings for ``player_reconstruct`` divisions."""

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
from tt_stats.core.ingest_runs import ENDPOINT_SPAIN_RANKINGS
from tt_stats.spain.discover import (
    check_known_seasons,
    parse_season_arg,
    validate_optional_limit,
)
from tt_stats.spain.land import (
    SpainRankingsKey,
    count_rankings_players,
    land_rankings_chunk,
)
from tt_stats.spain.parse import canonical_json_bytes, parse_rankings_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_RANKINGS_SQL = """
SELECT
    p.season,
    p.liga_id,
    p.liga_code,
    p.grupo,
    p.subgrupo,
    p.sexo,
    p.reason,
    EXISTS (
        SELECT 1
        FROM ingest_spain.standings_raw AS sr
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE
                WHEN jsonb_typeof(sr.payload -> 'teams') = 'array'
                    THEN sr.payload -> 'teams'
                ELSE '[]'::jsonb
            END
        ) AS t (value)
        WHERE sr.season = p.season
          AND sr.liga_id = p.liga_id
          AND sr.grupo = p.grupo
          AND sr.subgrupo = p.subgrupo
          AND sr.sexo = p.sexo
          AND COALESCE(t.value ->> 'played_ties', '0') ~ '^[1-9][0-9]*$'
    ) AS has_played_ties
FROM ingest_spain.rankings_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'new' THEN 0
        WHEN 'empty_retry' THEN 1
        WHEN 'current_daily' THEN 2
        ELSE 3
    END,
    p.season_start_year DESC,
    p.liga_id ASC,
    p.sexo ASC;
"""

# Explicit --seasons runs read division_targets (NEVER rankings_raw).
_EXPLICIT_RANKINGS_SQL = """
SELECT
    dt.season,
    dt.liga_id,
    dt.liga_code,
    dt.grupo,
    dt.subgrupo,
    dt.sexo,
    EXISTS (
        SELECT 1
        FROM ingest_spain.standings_raw AS sr
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE
                WHEN jsonb_typeof(sr.payload -> 'teams') = 'array'
                    THEN sr.payload -> 'teams'
                ELSE '[]'::jsonb
            END
        ) AS t (value)
        WHERE sr.season = dt.season
          AND sr.liga_id = dt.liga_id
          AND sr.grupo = dt.grupo
          AND sr.subgrupo = dt.subgrupo
          AND sr.sexo = dt.sexo
          AND COALESCE(t.value ->> 'played_ties', '0') ~ '^[1-9][0-9]*$'
    ) AS has_played_ties
FROM ingest_spain.division_targets AS dt
WHERE dt.is_active
  AND dt.collection_mode = 'player_reconstruct'
  AND dt.season = ANY(%(seasons)s::text[])
ORDER BY dt.season_start_year DESC, dt.liga_id ASC, dt.sexo ASC;
"""


def _row_to_key(row: Any) -> SpainRankingsKey:
    return SpainRankingsKey(
        season=str(row["season"]),
        liga_id=int(row["liga_id"]),
        liga_code=str(row["liga_code"]),
        grupo=int(row["grupo"]),
        subgrupo=str(row["subgrupo"]),
        sexo=row["sexo"],
        expect_non_empty=bool(row["has_played_ties"]),
    )


def pending_rankings(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[SpainRankingsKey, str]]:
    """Return ``(SpainRankingsKey, reason)`` pairs pending ``op=rk`` fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_RANKINGS_SQL).fetchall()
    queue = [(_row_to_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


async def _fetch_rankings(
    client: SpainClient,
    key: SpainRankingsKey,
) -> ApiResponse:
    response = await client.fetch_rankings(
        season=key.season,
        liga_code=key.liga_code,
        grupo=key.grupo,
        subgrupo=key.subgrupo,
        sexo=key.sexo,
    )
    try:
        parsed = parse_rankings_page(
            str(response.data),
            season=key.season,
            liga_id=key.liga_id,
            liga_code=key.liga_code,
            grupo=key.grupo,
            subgrupo=key.subgrupo,
            sexo=key.sexo,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: SpainRankingsKey, raw: object) -> Checked:
    """Validate one parsed ``op=rk`` rankings payload (non-empty when ties played)."""
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected JSON object for Spain rankings {key.entity_key}, "
            f"got {type(raw).__name__}"
        )
    if (
        raw.get("season") != key.season
        or raw.get("liga_id") != key.liga_id
        or raw.get("grupo") != key.grupo
        or raw.get("subgrupo") != key.subgrupo
        or raw.get("sexo") != key.sexo
    ):
        raise PayloadShapeError(
            f"Spain rankings payload keys mismatch requested {key.entity_key}"
        )

    players = object_rows(raw.get("players"), what="rankings players")
    if key.expect_non_empty and not players:
        return Checked(
            received_count=0,
            error=(
                f"rankings empty for {key.entity_key} despite played_ties > 0 "
                "in standings_raw"
            ),
            payload=raw,
        )

    problems: list[str] = []
    for idx, player in enumerate(players):
        lic = player.get("lic")
        if (
            not isinstance(lic, str)
            or not lic.isascii()
            or not lic.isdigit()
            or not (1 <= len(lic) <= 12)
        ):
            problems.append(f"players[{idx}] invalid lic={lic!r}")
        if (
            not isinstance(player.get("team_name"), str)
            or not str(player.get("team_name")).strip()
        ):
            problems.append(f"players[{idx}] blank team_name")

    return Checked(
        received_count=count_rankings_players(raw),
        error=rows_error(problems),
        payload=raw,
    )


RANKINGS = Endpoint[SpainRankingsKey, SpainClient](
    name="spain_rankings",
    endpoint=ENDPOINT_SPAIN_RANKINGS,
    unit="division",
    found_label="players",
    fetch=_fetch_rankings,
    check=check_payload,
    raw_table="ingest_spain.rankings_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[SpainRankingsKey, str | None]]:
    if seasons is None:
        return pending_rankings(connection)
    requested = check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_RANKINGS_SQL,
        {"seasons": requested},
    ).fetchall()
    return [(_row_to_key(row), None) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-spain-rankings-collect``."""
    return collector_main(
        RANKINGS,
        argv,
        description=(
            "Fetch pending RFETM op=rk rankings for player_reconstruct divisions "
            "into ingest_spain.rankings_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit seasons (e.g. 2025-2026) to collect from division_targets, "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=SpainClient,
        land_chunk=land_rankings_chunk,
        ingest_schema="ingest_spain",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.spain_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
