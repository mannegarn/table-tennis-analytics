"""Collect German National Championships KO and group draws into ``draws_raw``."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.germany_dm_api import GermanyDmClient
from tt_stats.core.clients.germany_dm_routes import (
    DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS,
    validate_germany_dm_category,
    validate_germany_dm_stage,
)
from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.germany_dm.discover import (
    check_known_event_years,
    parse_event_year_arg,
)
from tt_stats.germany_dm.land import (
    ENDPOINT_GERMANY_DM_DRAW,
    DrawKey,
    land_draws_chunk,
)
from tt_stats.germany_dm.parse import (
    count_decided_matches,
    parse_group_page,
    parse_ko_page,
)
from tt_stats.germany_dm.starters import _validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_DRAWS_SQL = """
SELECT
    p.event_year,
    p.subdir,
    p.draw_file,
    p.category,
    p.stage,
    p.group_label,
    p.start_date,
    p.effective_end_date,
    p.reason
FROM ingest_germany_dm.draws_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'post_event_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        WHEN 'empty_retry' THEN 3
        ELSE 4
    END,
    p.event_year DESC,
    p.stage ASC,
    p.category ASC,
    p.draw_file ASC;
"""

_EXPLICIT_YEAR_DRAWS_SQL = """
SELECT
    dt.event_year,
    et.subdir,
    dt.draw_file,
    dt.category,
    dt.stage,
    dt.group_label,
    et.start_date,
    GREATEST(et.start_date, et.end_date) AS effective_end_date
FROM ingest_germany_dm.draw_targets AS dt
INNER JOIN ingest_germany_dm.edition_targets AS et
    ON et.event_year = dt.event_year
WHERE dt.event_year = ANY(%(years)s::integer[])
ORDER BY
    dt.event_year DESC,
    dt.stage ASC,
    dt.category ASC,
    dt.draw_file ASC;
"""


def pending_draws(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[DrawKey, str]]:
    """Return ``(DrawKey, reason)`` pairs pending KO or group draw collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_DRAWS_SQL).fetchall()
    queue = [
        (
            DrawKey(
                event_year=int(row["event_year"]),
                subdir=str(row["subdir"]),
                draw_file=str(row["draw_file"]),
                category=validate_germany_dm_category(str(row["category"])),
                stage=validate_germany_dm_stage(str(row["stage"])),
                group_label=(
                    str(row["group_label"]) if row["group_label"] is not None else None
                ),
                start_date=row["start_date"],
                effective_end_date=row["effective_end_date"],
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


async def _fetch_draw(
    client: GermanyDmClient,
    key: DrawKey,
) -> ApiResponse:
    response = await client.fetch_draw(key.subdir, key.draw_file)
    try:
        if key.stage == "group":
            parsed = parse_group_page(
                response.data,
                event_year=key.event_year,
                category=key.category,
                draw_file=key.draw_file,
                reference_date=key.start_date,
                group_label_hint=key.group_label,
            )
        else:
            parsed = parse_ko_page(
                response.data,
                event_year=key.event_year,
                category=key.category,
                draw_file=key.draw_file,
            )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


def check_payload(key: DrawKey, payload: object) -> Checked:
    """Validate one parsed KO or group draw payload against ``key``."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed draw JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    raw_year = payload.get("event_year")
    if (
        isinstance(raw_year, bool)
        or not isinstance(raw_year, int)
        or raw_year != key.event_year
    ):
        problems.append(
            f"event_year {raw_year!r} does not match expected {key.event_year}"
        )
    if payload.get("category") != key.category:
        problems.append(
            f"category {payload.get('category')!r} disagrees with {key.category!r}"
        )
    if payload.get("stage") != key.stage:
        problems.append(f"stage {payload.get('stage')!r} disagrees with {key.stage!r}")
    if payload.get("draw_file") != key.draw_file:
        problems.append(
            f"draw_file {payload.get('draw_file')!r} disagrees with {key.draw_file!r}"
        )

    matches = object_rows(payload.get("matches"), what="draw matches")
    decided_count = count_decided_matches(payload)

    if (
        decided_count == 0
        and key.effective_end_date is not None
        and datetime.now(UTC).date() > key.effective_end_date
    ):
        problems.append(
            f"completed edition {key.event_year} draw {key.draw_file!r} "
            f"(ended {key.effective_end_date.isoformat()}) returned 0 decided matches"
        )

    seen_keys: set[str] = set()
    for idx, match in enumerate(matches):
        mkey = match.get("match_key")
        cat = match.get("category")
        stage = match.get("stage")
        rc = match.get("round_code")
        state = match.get("game_state")
        if not isinstance(mkey, str) or not mkey.strip():
            problems.append(f"match[{idx}] missing match_key")
        elif mkey in seen_keys:
            problems.append(f"duplicate match_key {mkey!r}")
        else:
            seen_keys.add(mkey)
        if cat != key.category:
            problems.append(
                f"match[{idx}] category {cat!r} disagrees with {key.category!r}"
            )
        if stage != key.stage:
            problems.append(
                f"match[{idx}] stage {stage!r} disagrees with {key.stage!r}"
            )
        if not isinstance(rc, str) or not rc.strip():
            problems.append(f"match[{idx}] missing round_code")
        if state not in ("Finished", "Scheduled"):
            problems.append(f"match[{idx}] invalid game_state {state!r}")

    return Checked(
        decided_count,
        error=rows_error(problems),
        facts={"total_matches": len(matches)},
    )


DRAWS = Endpoint[DrawKey, GermanyDmClient](
    name="germany_dm_draw",
    endpoint=ENDPOINT_GERMANY_DM_DRAW,
    unit="draw",
    found_label="decided matches",
    fetch=_fetch_draw,
    check=check_payload,
    raw_table="ingest_germany_dm.draws_raw",
    entity_key=lambda key: f"{key.event_year}:{key.draw_file}",
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    years: list[int] | None,
) -> Sequence[tuple[DrawKey, str | None]]:
    if years is None:
        return pending_draws(connection)
    requested = check_known_event_years(connection, years)
    rows = connection.execute(
        _EXPLICIT_YEAR_DRAWS_SQL,
        {"years": requested},
    ).fetchall()
    return [
        (
            DrawKey(
                event_year=int(row["event_year"]),
                subdir=str(row["subdir"]),
                draw_file=str(row["draw_file"]),
                category=validate_germany_dm_category(str(row["category"])),
                stage=validate_germany_dm_stage(str(row["stage"])),
                group_label=(
                    str(row["group_label"]) if row["group_label"] is not None else None
                ),
                start_date=row["start_date"],
                effective_end_date=row["effective_end_date"],
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-germany-dm-draws-collect``."""
    return collector_main(
        DRAWS,
        argv,
        description=(
            "Fetch pending German National Championships KO and group draw HTML "
            "files into ingest_germany_dm.draws_raw."
        ),
        ids_flag="--years",
        ids_help=(
            "Explicit discovered calendar years to collect (e.g. 2021 2026), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=GermanyDmClient,
        land_chunk=land_draws_chunk,
        ingest_schema="ingest_germany_dm",
        ids_type=parse_event_year_arg,
        concurrency=lambda settings: int(
            getattr(
                settings,
                "germany_dm_max_concurrent_requests",
                DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS,
            )
        ),
    )


if __name__ == "__main__":
    raise SystemExit(main())
