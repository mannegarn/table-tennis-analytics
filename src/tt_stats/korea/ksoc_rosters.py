"""Collect KSOC full-tournament rosters (``INF302.do``) into ``ksoc_rosters_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.korea_api import KsocClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_KOREA_KSOC_ROSTER
from tt_stats.korea.discover import (
    check_known_ksoc_events,
    parse_ksoc_to_cd_arg,
    validate_optional_limit,
)
from tt_stats.korea.land import (
    KsocEventKey,
    count_ksoc_roster_athletes,
    land_ksoc_rosters_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_ROSTERS_SQL = """
SELECT
    p.to_cd,
    p.effective_end_date,
    p.reason
FROM ingest_korea.ksoc_rosters_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.effective_end_date DESC NULLS LAST,
    p.to_cd ASC;
"""


def pending_ksoc_rosters(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[KsocEventKey, str]]:
    """Return ``(KsocEventKey, reason)`` pairs pending ``INF302.do`` roster fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_ROSTERS_SQL).fetchall()
    queue = [
        (
            KsocEventKey(
                to_cd=str(row["to_cd"]),
                effective_end_date=row["effective_end_date"],
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: KsocEventKey, payload: object) -> Checked:
    """Validate one parsed ``INF302.do`` full-tournament roster payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for KSOC roster {key.to_cd}, "
            f"got {type(payload).__name__}"
        )
    if payload.get("to_cd") != key.to_cd:
        raise PayloadShapeError(
            f"KSOC roster to_cd {payload.get('to_cd')!r} != requested {key.to_cd!r}"
        )
    athletes = payload.get("athletes")
    if not isinstance(athletes, list):
        raise PayloadShapeError(f"KSOC roster {key.to_cd} missing 'athletes' list")

    problems: list[str] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(athletes):
        if not isinstance(item, dict):
            problems.append(f"athletes[{idx}] is not an object")
            continue
        id_no = item.get("id_no")
        if not isinstance(id_no, str) or not id_no.strip():
            problems.append(f"athletes[{idx}].id_no missing")
        elif id_no in seen_ids:
            problems.append(f"duplicate id_no {id_no!r} in roster")
        else:
            seen_ids.add(id_no)

    return Checked(
        received_count=count_ksoc_roster_athletes(payload),
        error=rows_error(problems),
    )


KSOC_ROSTERS = Endpoint[KsocEventKey, KsocClient](
    name="korea_ksoc_rosters",
    endpoint=ENDPOINT_KOREA_KSOC_ROSTER,
    unit="event",
    found_label="athletes",
    fetch=lambda client, key: client.fetch_roster(key.to_cd),
    check=check_payload,
    raw_table="ingest_korea.ksoc_rosters_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[str] | None,
) -> Sequence[tuple[KsocEventKey, str | None]]:
    if event_ids is None:
        return pending_ksoc_rosters(connection)
    requested = check_known_ksoc_events(connection, event_ids)
    return [(KsocEventKey(to_cd=to_cd), None) for to_cd in requested]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-korea-ksoc-rosters-collect``."""
    return collector_main(
        KSOC_ROSTERS,
        argv,
        description=(
            "Fetch pending KSOC full-tournament athlete rosters via INF302.do "
            "into ingest_korea.ksoc_rosters_raw."
        ),
        ids_flag="--event-ids",
        ids_help="Explicit KSOC to_cd codes to collect, bypassing the pending view.",
        queue=_queue,
        client_factory=KsocClient,
        land_chunk=land_ksoc_rosters_chunk,
        ingest_schema="ingest_korea",
        ids_type=parse_ksoc_to_cd_arg,
        concurrency=lambda settings: settings.korea_ksoc_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
