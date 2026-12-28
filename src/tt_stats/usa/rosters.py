"""Collect Omnipong ``t=100`` player rosters into ``ingest_usa.rosters_raw``."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.usa_api import UsaClient
from tt_stats.core.clients.usa_routes import DEFAULT_USA_MAX_CONCURRENT_REQUESTS
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.usa.discover import (
    check_known_tournament_ids,
    parse_tournament_id_arg,
    validate_optional_limit,
)
from tt_stats.usa.land import (
    ENDPOINT_USA_ROSTER,
    TournamentKey,
    land_rosters_chunk,
)
from tt_stats.usa.parse import parse_roster_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_ROSTERS_SQL = """
SELECT
    p.tournament_id,
    GREATEST(p.start_date, p.end_date) AS effective_end_date,
    p.reason
FROM ingest_usa.rosters_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'post_event_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.event_year DESC,
    p.tournament_id DESC;
"""

_EXPLICIT_TOURNAMENTS_SQL = """
SELECT
    t.tournament_id,
    GREATEST(t.start_date, t.end_date) AS effective_end_date
FROM ingest_usa.tournament_targets AS t
WHERE t.tournament_id = ANY(%(ids)s::integer[])
ORDER BY t.event_year DESC, t.tournament_id DESC;
"""


def pending_rosters(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[TournamentKey, str]]:
    """Return ``(TournamentKey, reason)`` pairs pending ``t=100`` roster fetches."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_ROSTERS_SQL).fetchall()
    queue = [
        (
            TournamentKey(
                tournament_id=int(row["tournament_id"]),
                effective_end_date=row["effective_end_date"],
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


async def _fetch_roster(
    client: UsaClient,
    key: TournamentKey,
) -> ApiResponse:
    response = await client.fetch_roster(key.tournament_id)
    try:
        parsed = parse_roster_page(response.data, tournament_id=key.tournament_id)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


def check_payload(key: TournamentKey, payload: object) -> Checked:
    """Validate one parsed Omnipong ``t=100`` player roster payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed roster JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    raw_tid = payload.get("tournament_id")
    if (
        isinstance(raw_tid, bool)
        or not isinstance(raw_tid, int)
        or raw_tid != key.tournament_id
    ):
        problems.append(
            f"tournament_id {raw_tid!r} does not match expected {key.tournament_id}"
        )

    players = object_rows(payload.get("players"), what="roster players")
    if (
        len(players) == 0
        and key.effective_end_date is not None
        and datetime.now(UTC).date() > key.effective_end_date
    ):
        problems.append(
            f"completed tournament {key.tournament_id} "
            f"(ended {key.effective_end_date.isoformat()}) returned 0 roster players"
        )

    seen_pids: set[int] = set()
    for idx, row in enumerate(players):
        pid = row.get("omnipong_player_id")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            problems.append(f"player[{idx}] invalid omnipong_player_id={pid!r}")
        elif pid in seen_pids:
            problems.append(f"duplicate omnipong_player_id={pid}")
        else:
            seen_pids.add(pid)
        full_name = row.get("full_name")
        if not isinstance(full_name, str) or not full_name.strip():
            problems.append(f"player[{idx}] missing full_name")

    return Checked(len(players), error=rows_error(problems))


ROSTERS = Endpoint[TournamentKey, UsaClient](
    name="usa_rosters",
    endpoint=ENDPOINT_USA_ROSTER,
    unit="roster",
    found_label="players",
    fetch=_fetch_roster,
    check=check_payload,
    raw_table="ingest_usa.rosters_raw",
    entity_key=lambda key: str(key.tournament_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    tournament_ids: list[int] | None,
) -> Sequence[tuple[TournamentKey, str | None]]:
    if tournament_ids is None:
        return pending_rosters(connection)
    requested = check_known_tournament_ids(connection, tournament_ids)
    rows = connection.execute(
        _EXPLICIT_TOURNAMENTS_SQL,
        {"ids": requested},
    ).fetchall()
    return [
        (
            TournamentKey(
                tournament_id=int(row["tournament_id"]),
                effective_end_date=row["effective_end_date"],
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-usa-rosters-collect``."""
    return collector_main(
        ROSTERS,
        argv,
        description=(
            "Fetch pending Omnipong t=100 player rosters into ingest_usa.rosters_raw."
        ),
        ids_flag="--tournaments",
        ids_help=(
            "Explicit discovered Omnipong tournament r= IDs (e.g. 4625 3912), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UsaClient,
        land_chunk=land_rosters_chunk,
        ingest_schema="ingest_usa",
        ids_type=parse_tournament_id_arg,
        concurrency=lambda settings: getattr(
            settings,
            "usa_max_concurrent_requests",
            DEFAULT_USA_MAX_CONCURRENT_REQUESTS,
        ),
    )


if __name__ == "__main__":
    raise SystemExit(main())
