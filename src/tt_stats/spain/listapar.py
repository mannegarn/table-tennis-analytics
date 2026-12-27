"""Collect RFETM ``listapar=par`` weekly tie schedules into ``listapar_weeks_raw``."""

from __future__ import annotations

from datetime import date, datetime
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
from tt_stats.core.ingest_runs import ENDPOINT_SPAIN_LISTAPAR
from tt_stats.spain.discover import (
    check_known_seasons,
    parse_season_arg,
    validate_optional_limit,
)
from tt_stats.spain.land import (
    SpainListaparKey,
    count_listapar_ties,
    land_listapar_chunk,
)
from tt_stats.spain.parse import canonical_json_bytes, parse_listapar_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_LISTAPAR_SQL = """
SELECT
    p.season,
    p.lunes_semana,
    p.reason
FROM ingest_spain.listapar_weeks_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_week_grace' THEN 0
        WHEN 'stale_after_week_end' THEN 1
        WHEN 'empty_retry' THEN 2
        WHEN 'new' THEN 3
        ELSE 4
    END,
    p.season_start_year DESC,
    p.lunes_semana ASC;
"""

# Explicit --seasons runs read listapar_week_targets (NEVER listapar_weeks_raw).
_EXPLICIT_LISTAPAR_SQL = """
SELECT
    wt.season,
    wt.lunes_semana
FROM ingest_spain.listapar_week_targets AS wt
WHERE wt.is_active
  AND wt.season = ANY(%(seasons)s::text[])
ORDER BY wt.season_start_year DESC, wt.lunes_semana ASC;
"""


def _coerce_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(str(value))


def pending_listapar_weeks(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[SpainListaparKey, str]]:
    """Return ``(SpainListaparKey, reason)`` pairs pending ``listapar=par`` POST."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_LISTAPAR_SQL).fetchall()
    queue = [
        (
            SpainListaparKey(
                season=str(row["season"]),
                lunes_semana=_coerce_date(row["lunes_semana"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


async def _fetch_listapar_week(
    client: SpainClient,
    key: SpainListaparKey,
) -> ApiResponse:
    response = await client.fetch_listapar_week(
        season=key.season,
        lunes_semana=key.lunes_semana,
    )
    try:
        parsed = parse_listapar_page(
            str(response.data),
            season=key.season,
            lunes_semana=key.lunes_semana,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: SpainListaparKey, raw: object) -> Checked:
    """Validate one parsed ``listapar=par`` payload (0 ties valid on bye weeks)."""
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected JSON object for Spain listapar {key.entity_key}, "
            f"got {type(raw).__name__}"
        )
    if (
        raw.get("season") != key.season
        or raw.get("lunes_semana") != key.lunes_semana.isoformat()
    ):
        raise PayloadShapeError(
            f"Spain listapar payload keys mismatch requested {key.entity_key}"
        )

    ties = object_rows(raw.get("ties"), what="listapar ties")
    problems: list[str] = []
    for idx, tie in enumerate(ties):
        if tie.get("cat") not in {"SUM", "SUF"}:
            problems.append(f"ties[{idx}] unexpected cat={tie.get('cat')!r}")
        if tie.get("sexo") not in {"M", "F"}:
            problems.append(f"ties[{idx}] invalid sexo={tie.get('sexo')!r}")
        for field in ("home_team_id", "away_team_id", "jornada"):
            val = tie.get(field)
            if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
                problems.append(f"ties[{idx}] invalid {field}={val!r}")

    return Checked(
        received_count=count_listapar_ties(raw),
        error=rows_error(problems),
        payload=raw,
    )


LISTAPAR_WEEKS = Endpoint[SpainListaparKey, SpainClient](
    name="spain_listapar",
    endpoint=ENDPOINT_SPAIN_LISTAPAR,
    unit="week",
    found_label="ties",
    fetch=_fetch_listapar_week,
    check=check_payload,
    raw_table="ingest_spain.listapar_weeks_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[SpainListaparKey, str | None]]:
    if seasons is None:
        return pending_listapar_weeks(connection)
    requested = check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_LISTAPAR_SQL,
        {"seasons": requested},
    ).fetchall()
    return [
        (
            SpainListaparKey(
                season=str(row["season"]),
                lunes_semana=_coerce_date(row["lunes_semana"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-spain-listapar-collect``."""
    return collector_main(
        LISTAPAR_WEEKS,
        argv,
        description=(
            "Fetch pending RFETM listapar=par weekly SUM/SUF tie schedules into "
            "ingest_spain.listapar_weeks_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit seasons (e.g. 2025-2026) to collect from "
            "listapar_week_targets, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=SpainClient,
        land_chunk=land_listapar_chunk,
        ingest_schema="ingest_spain",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.spain_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
