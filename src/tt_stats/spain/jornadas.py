"""Collect Spanish RFETM Superdivision jornada match sheets into ``jornadas_raw``."""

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
from tt_stats.core.ingest_runs import ENDPOINT_SPAIN_JORNADA
from tt_stats.spain.discover import (
    check_known_seasons,
    parse_season_arg,
    validate_optional_limit,
)
from tt_stats.spain.land import (
    SpainJornadaKey,
    compute_jornada_stats,
    land_jornadas_chunk,
)
from tt_stats.spain.parse import canonical_json_bytes, parse_jornada_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_JORNADAS_SQL = """
SELECT
    p.season,
    p.liga_id,
    p.liga_code,
    p.grupo,
    p.subgrupo,
    p.sexo,
    p.jornada,
    p.season_start_year,
    p.tempo_b64,
    p.is_current_season,
    p.reason
FROM ingest_spain.jornadas_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'unplayed_near_kickoff' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        WHEN 'empty_retry' THEN 3
        WHEN 'new' THEN 4
        ELSE 5
    END,
    p.season_start_year DESC,
    p.liga_id ASC,
    p.grupo ASC,
    p.sexo ASC,
    p.jornada ASC;
"""

# Explicit --seasons runs read division_targets (NEVER jornadas_raw) so failed
# or unfetched jornadas retry cleanly.
_EXPLICIT_JORNADAS_SQL = """
SELECT
    dt.season,
    dt.liga_id,
    dt.liga_code,
    dt.grupo,
    dt.subgrupo,
    dt.sexo,
    j.jornada,
    dt.season_start_year,
    dt.tempo_b64,
    dt.is_current_season
FROM ingest_spain.division_targets AS dt
CROSS JOIN LATERAL unnest(dt.jornada_numbers) AS j (jornada)
WHERE dt.is_active
  AND dt.collection_mode = 'jornada'
  AND j.jornada >= 1
  AND dt.season = ANY(%(seasons)s::text[])
ORDER BY
    dt.season_start_year DESC,
    dt.liga_id ASC,
    dt.grupo ASC,
    dt.sexo ASC,
    j.jornada ASC;
"""

_VALID_TIE_STATES = frozenset({"Finished", "Walkover", "Cancelled", "Scheduled"})


def _row_to_key(row: Any) -> SpainJornadaKey:
    return SpainJornadaKey(
        season=str(row["season"]),
        liga_id=int(row["liga_id"]),
        liga_code=str(row["liga_code"]),
        grupo=int(row["grupo"]),
        subgrupo=str(row["subgrupo"]),
        sexo=row["sexo"],
        jornada=int(row["jornada"]),
        season_start_year=int(row["season_start_year"]),
        tempo_b64=str(row["tempo_b64"]),
        is_current_season=bool(row["is_current_season"]),
    )


def pending_jornadas(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[SpainJornadaKey, str]]:
    """Return ``(SpainJornadaKey, reason)`` pairs pending jornada collection."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_JORNADAS_SQL).fetchall()
    queue = [(_row_to_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


async def _fetch_jornada(
    client: SpainClient,
    key: SpainJornadaKey,
) -> ApiResponse:
    response = await client.fetch_division_jornada(
        season=key.season,
        liga_code=key.liga_code,
        grupo=key.grupo,
        subgrupo=key.subgrupo,
        jornada=key.jornada,
        sexo=key.sexo,
        allow_zero=False,
    )
    try:
        parsed = parse_jornada_page(
            str(response.data),
            season=key.season,
            liga_id=key.liga_id,
            liga_code=key.liga_code,
            grupo=key.grupo,
            subgrupo=key.subgrupo,
            sexo=key.sexo,
            jornada=key.jornada,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: SpainJornadaKey, raw: object) -> Checked:
    """Validate one parsed RFETM jornada payload against ``key``."""
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected JSON object for Spain jornada {key.entity_key}, "
            f"got {type(raw).__name__}"
        )
    if (
        raw.get("season") != key.season
        or raw.get("liga_id") != key.liga_id
        or raw.get("grupo") != key.grupo
        or raw.get("subgrupo") != key.subgrupo
        or raw.get("sexo") != key.sexo
        or raw.get("jornada") != key.jornada
    ):
        raise PayloadShapeError(
            f"Spain jornada payload coordinates mismatch {key.entity_key}"
        )

    ties = object_rows(raw.get("ties"), what="jornada ties")
    problems: list[str] = []
    for idx, tie in enumerate(ties):
        state = tie.get("tie_state")
        if state not in _VALID_TIE_STATES:
            problems.append(f"ties[{idx}] invalid tie_state={state!r}")
        for id_field in ("home_team_id", "away_team_id"):
            val = tie.get(id_field)
            if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
                problems.append(f"ties[{idx}] invalid {id_field}={val!r}")
        rubbers = tie.get("rubbers")
        if not isinstance(rubbers, list):
            problems.append(f"ties[{idx}] missing rubbers list")

    received_count, played_rubbers, unplayed_ties, _, _ = compute_jornada_stats(raw)
    return Checked(
        received_count=received_count,
        error=rows_error(problems),
        payload=raw,
        facts={
            "played_rubbers": played_rubbers,
            "unplayed_ties": unplayed_ties,
        },
    )


JORNADAS = Endpoint[SpainJornadaKey, SpainClient](
    name="spain_jornadas",
    endpoint=ENDPOINT_SPAIN_JORNADA,
    unit="jornada",
    found_label="ties",
    fetch=_fetch_jornada,
    check=check_payload,
    raw_table="ingest_spain.jornadas_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[SpainJornadaKey, str | None]]:
    if seasons is None:
        return pending_jornadas(connection)
    requested = check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_JORNADAS_SQL,
        {"seasons": requested},
    ).fetchall()
    return [(_row_to_key(row), None) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-spain-jornadas-collect``."""
    return collector_main(
        JORNADAS,
        argv,
        description=(
            "Fetch pending RFETM Superdivision jornada match sheets into "
            "ingest_spain.jornadas_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit seasons (e.g. 2024-2025 2026-2027) to collect from "
            "division_targets, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=SpainClient,
        land_chunk=land_jornadas_chunk,
        ingest_schema="ingest_spain",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.spain_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
