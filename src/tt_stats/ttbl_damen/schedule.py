"""Collect TTBL Damen group schedules into ``ingest_ttbl_damen.groups_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.ttbl_damen_api import TtblDamenClient
from tt_stats.core.clients.ttbl_damen_routes import _validate_competition_type
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_DAMEN_GROUP
from tt_stats.ttbl_damen.land import GroupKey, group_entity_key, land_groups_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Current season first, then newest season, then ascending group_id.
_PENDING_GROUPS_SQL = """
SELECT
    p.season,
    p.group_id,
    p.season_slug,
    p.competition_type,
    p.group_slug,
    p.group_type,
    p.reason
FROM ingest_ttbl_damen.groups_pending AS p
WHERE (
      %(competition_type)s::text IS NULL
      OR p.competition_type = %(competition_type)s::text
  )
  AND (
      %(seasons)s::text[] IS NULL
      OR p.season = ANY(%(seasons)s::text[])
  )
ORDER BY
    (p.reason = 'current') DESC,
    p.season DESC,
    p.group_id ASC;
"""


def pending_groups(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
    competition_type: str | None = None,
) -> list[tuple[GroupKey, str]]:
    """Return ``(GroupKey, reason)`` pairs pending collection."""
    validated_comp = (
        _validate_competition_type(competition_type)
        if competition_type is not None
        else None
    )
    rows = connection.execute(
        _PENDING_GROUPS_SQL,
        {
            "competition_type": validated_comp,
            "seasons": list(seasons) if seasons is not None else None,
        },
    ).fetchall()
    queue = [
        (
            GroupKey(
                season=str(row["season"]),
                group_id=str(row["group_id"]),
                season_slug=str(row["season_slug"]),
                competition_type=str(row["competition_type"]),
                group_slug=str(row["group_slug"]),
                group_type=str(row["group_type"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: GroupKey, payload: object) -> Checked:
    """Validate one mytischtennis.de group schedule payload and count its ties."""
    _ = key
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected schedule JSON object, got {type(payload).__name__}"
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PayloadShapeError("missing 'data' object in schedule payload")
    meetings = data.get("meetings")
    if not isinstance(meetings, list):
        raise PayloadShapeError("missing 'data.meetings' list in schedule payload")

    total_meetings = 0
    problems: list[str] = []
    for bucket_idx, bucket in enumerate(meetings):
        if not isinstance(bucket, dict):
            raise PayloadShapeError(
                f"expected bucket object at data.meetings[{bucket_idx}], "
                f"got {type(bucket).__name__}"
            )
        for bucket_key, entries in bucket.items():
            if not isinstance(entries, list):
                raise PayloadShapeError(
                    f"expected list for bucket {bucket_key!r} at "
                    f"data.meetings[{bucket_idx}], got {type(entries).__name__}"
                )
            for entry_idx, meeting in enumerate(entries):
                if not isinstance(meeting, dict):
                    raise PayloadShapeError(
                        f"expected meeting object at data.meetings[{bucket_idx}]"
                        f"[{bucket_key!r}][{entry_idx}], got {type(meeting).__name__}"
                    )
                total_meetings += 1
                meeting_id = meeting.get("meeting_id")
                valid_str = isinstance(meeting_id, str) and bool(meeting_id.strip())
                valid_int = isinstance(meeting_id, int) and not isinstance(
                    meeting_id, bool
                )
                if not (valid_str or valid_int):
                    problems.append(
                        f"meeting [{bucket_key!r}][{entry_idx}] missing valid "
                        "'meeting_id'"
                    )
                state = meeting.get("state")
                if state is not None and not isinstance(state, str):
                    problems.append(
                        f"meeting [{bucket_key!r}][{entry_idx}] has invalid 'state': "
                        f"{state!r}"
                    )

    return Checked(total_meetings, error=rows_error(problems))


GROUPS = Endpoint[GroupKey, TtblDamenClient](
    name="ttbl_damen_schedule",
    endpoint=ENDPOINT_TTBL_DAMEN_GROUP,
    unit="group",
    found_label="ties",
    fetch=lambda client, key: client.fetch_group_schedule(
        key.season_slug,
        key.competition_type,
        key.group_slug,
        key.group_id,
    ),
    check=check_payload,
    raw_table="ingest_ttbl_damen.groups_raw",
    entity_key=group_entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[GroupKey, str | None]]:
    return pending_groups(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-damen-schedule-collect``."""
    return collector_main(
        GROUPS,
        argv,
        description=(
            "Fetch pending TTBL Damen league and cup schedule JSON payloads "
            "into ingest_ttbl_damen.groups_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to groups in these seasons (e.g. 2025-2026).",
        queue=_queue,
        client_factory=TtblDamenClient,
        land_chunk=land_groups_chunk,
        ingest_schema="ingest_ttbl_damen",
        ids_type=str,
        concurrency=lambda settings: settings.ttbl_damen_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
