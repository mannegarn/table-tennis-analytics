"""Collect RFETM ``jugador=`` singles histories into ``player_histories_raw``."""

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
from tt_stats.core.ingest_runs import ENDPOINT_SPAIN_PLAYER_HISTORY
from tt_stats.spain.discover import (
    check_known_seasons,
    parse_season_arg,
    validate_optional_limit,
)
from tt_stats.spain.land import (
    SpainPlayerHistoryKey,
    count_player_history_rubbers,
    land_player_histories_chunk,
)
from tt_stats.spain.parse import canonical_json_bytes, parse_player_history_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_PLAYER_HISTORIES_SQL = """
SELECT
    p.season,
    p.lic,
    p.season_start_year,
    p.tempo_b64,
    p.reason
FROM ingest_spain.player_histories_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'new' THEN 0
        WHEN 'empty_retry' THEN 1
        WHEN 'current_daily' THEN 2
        ELSE 3
    END,
    p.season_start_year DESC,
    p.lic ASC;
"""

# Explicit --seasons runs derive unique (season, lic) from division_targets +
# rankings_raw (NEVER player_histories_raw) so unfetched/failed histories retry.
_EXPLICIT_PLAYER_HISTORIES_SQL = """
SELECT DISTINCT ON (dt.season, btrim(p.value ->> 'lic'))
    dt.season,
    btrim(p.value ->> 'lic') AS lic,
    dt.season_start_year,
    dt.tempo_b64
FROM ingest_spain.division_targets AS dt
INNER JOIN ingest_spain.rankings_raw AS rr
    ON rr.season = dt.season
   AND rr.liga_id = dt.liga_id
   AND rr.grupo = dt.grupo
   AND rr.subgrupo = dt.subgrupo
   AND rr.sexo = dt.sexo
CROSS JOIN LATERAL jsonb_array_elements(
    CASE
        WHEN jsonb_typeof(rr.payload -> 'players') = 'array'
            THEN rr.payload -> 'players'
        ELSE '[]'::jsonb
    END
) AS p (value)
WHERE dt.is_active
  AND dt.collection_mode = 'player_reconstruct'
  AND dt.season = ANY(%(seasons)s::text[])
  AND jsonb_typeof(p.value) = 'object'
  AND btrim(COALESCE(p.value ->> 'lic', '')) ~ '^[0-9]{1,12}$'
ORDER BY dt.season ASC, btrim(p.value ->> 'lic') ASC, rr.fetched_at DESC;
"""

_ABC_SLOTS = frozenset({"A", "B", "C"})
_XYZ_SLOTS = frozenset({"X", "Y", "Z"})


def _row_to_key(row: Any) -> SpainPlayerHistoryKey:
    return SpainPlayerHistoryKey(
        season=str(row["season"]),
        lic=str(row["lic"]),
        season_start_year=int(row["season_start_year"]),
        tempo_b64=str(row["tempo_b64"]),
    )


def pending_player_histories(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[SpainPlayerHistoryKey, str]]:
    """Return ``(SpainPlayerHistoryKey, reason)`` pairs pending ``jugador=`` fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_PLAYER_HISTORIES_SQL).fetchall()
    queue = [(_row_to_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


async def _fetch_player_history(
    client: SpainClient,
    key: SpainPlayerHistoryKey,
) -> ApiResponse:
    response = await client.fetch_player_history(
        season=key.season,
        lic=key.lic,
        tempo_b64=key.tempo_b64,
    )
    try:
        parsed = parse_player_history_page(
            str(response.data),
            season=key.season,
            lic=key.lic,
            tempo_b64=key.tempo_b64,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: SpainPlayerHistoryKey, raw: object) -> Checked:
    """Validate one parsed ``jugador=`` payload (canonicalized to ``abc/xyz``)."""
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected JSON object for Spain player history {key.entity_key}, "
            f"got {type(raw).__name__}"
        )
    if (
        raw.get("season") != key.season
        or raw.get("lic") != key.lic
        or raw.get("tempo_b64") != key.tempo_b64
    ):
        raise PayloadShapeError(
            f"Spain player history payload keys mismatch requested {key.entity_key}"
        )

    rubbers = object_rows(raw.get("rubbers"), what="player history rubbers")
    problems: list[str] = []
    for idx, rubber in enumerate(rubbers):
        if rubber.get("slot_abc") not in _ABC_SLOTS:
            problems.append(
                f"rubbers[{idx}] invalid slot_abc={rubber.get('slot_abc')!r}"
            )
        if rubber.get("slot_xyz") not in _XYZ_SLOTS:
            problems.append(
                f"rubbers[{idx}] invalid slot_xyz={rubber.get('slot_xyz')!r}"
            )
        abc_lic = rubber.get("abc_lic")
        xyz_lic = rubber.get("xyz_lic")
        if (
            not isinstance(abc_lic, str)
            or not abc_lic.isascii()
            or not abc_lic.isdigit()
            or not (1 <= len(abc_lic) <= 12)
        ):
            problems.append(f"rubbers[{idx}] invalid abc_lic={abc_lic!r}")
        if (
            not isinstance(xyz_lic, str)
            or not xyz_lic.isascii()
            or not xyz_lic.isdigit()
            or not (1 <= len(xyz_lic) <= 12)
        ):
            problems.append(f"rubbers[{idx}] invalid xyz_lic={xyz_lic!r}")
        if not isinstance(rubber.get("games"), list):
            problems.append(f"rubbers[{idx}] missing games list")

    return Checked(
        received_count=count_player_history_rubbers(raw),
        error=rows_error(problems),
        payload=raw,
    )


PLAYER_HISTORIES = Endpoint[SpainPlayerHistoryKey, SpainClient](
    name="spain_player_histories",
    endpoint=ENDPOINT_SPAIN_PLAYER_HISTORY,
    unit="player",
    found_label="rubbers",
    fetch=_fetch_player_history,
    check=check_payload,
    raw_table="ingest_spain.player_histories_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[SpainPlayerHistoryKey, str | None]]:
    if seasons is None:
        return pending_player_histories(connection)
    requested = check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_PLAYER_HISTORIES_SQL,
        {"seasons": requested},
    ).fetchall()
    return [(_row_to_key(row), None) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-spain-player-histories-collect``."""
    return collector_main(
        PLAYER_HISTORIES,
        argv,
        description=(
            "Fetch pending RFETM jugador= singles histories for "
            "player_reconstruct seasons into ingest_spain.player_histories_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit seasons (e.g. 2025-2026) to collect from division_targets "
            "+ rankings_raw, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=SpainClient,
        land_chunk=land_player_histories_chunk,
        ingest_schema="ingest_spain",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.spain_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
