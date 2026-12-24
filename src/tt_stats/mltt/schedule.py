"""Collect MLTT weekend schedule match lists into ``schedule_matches_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.mltt_api import MlttClient
from tt_stats.core.clients.mltt_routes import validate_mltt_uuid
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_MLTT_SCHEDULE_MATCHES
from tt_stats.mltt.discover import check_known_seasons, parse_positive_season_arg
from tt_stats.mltt.land import (
    ScheduleKey,
    land_schedule_matches_chunk,
    parse_optional_non_negative_score,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Active and post-event weekends first, then stale catch-ups, then new weekends.
_PENDING_SCHEDULES_SQL = """
SELECT
    p.schedule_id,
    p.season_id,
    p.reason
FROM ingest_mltt.schedules_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'post_event_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    GREATEST(p.start_date, p.end_date) DESC,
    p.schedule_id ASC;
"""

_EXPLICIT_SEASON_SCHEDULES_SQL = """
SELECT
    st.schedule_id,
    st.season_id
FROM ingest_mltt.schedule_targets AS st
INNER JOIN ingest_mltt.season_targets AS sn
    ON sn.season_id = st.season_id
WHERE sn.season_number = ANY(%(seasons)s::integer[])
ORDER BY sn.season_number DESC, st.start_date DESC, st.schedule_id ASC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def pending_schedules(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[ScheduleKey, str]]:
    """Return ``(ScheduleKey, reason)`` pairs pending schedule-matches fetch."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_SCHEDULES_SQL).fetchall()
    queue = [
        (
            ScheduleKey(
                schedule_id=str(row["schedule_id"]),
                season_id=str(row["season_id"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def _extract_optional_team_uuid(
    row: dict[str, Any],
    *,
    top_key: str,
    nested_key: str,
) -> tuple[str | None, str | None]:
    """Return ``(uuid_or_none, error_or_none)`` for one side of a schedule tie."""
    top_raw = row.get(top_key)
    top_uuid: str | None = None
    if top_raw is not None:
        if not isinstance(top_raw, str):
            return None, f"invalid {top_key!r}: {top_raw!r}"
        try:
            top_uuid = validate_mltt_uuid(top_raw, name=top_key)
        except ValueError:
            return None, f"invalid {top_key!r}: {top_raw!r}"

    nested_raw = row.get(nested_key)
    nested_uuid: str | None = None
    if nested_raw is not None:
        if not isinstance(nested_raw, dict):
            return None, f"invalid {nested_key!r}: expected object"
        nested_id = nested_raw.get("id")
        if nested_id is not None:
            if not isinstance(nested_id, str):
                return None, f"invalid '{nested_key}.id': {nested_id!r}"
            try:
                nested_uuid = validate_mltt_uuid(nested_id, name=f"{nested_key}.id")
            except ValueError:
                return None, f"invalid '{nested_key}.id': {nested_id!r}"

    if top_uuid is not None and nested_uuid is not None and top_uuid != nested_uuid:
        return (
            None,
            f"conflicting {top_key} ({top_uuid!r}) and "
            f"{nested_key}.id ({nested_uuid!r})",
        )
    return top_uuid if top_uuid is not None else nested_uuid, None


def _side_points(row: dict[str, Any], side_key: str) -> int:
    side = row.get(side_key)
    if not isinstance(side, dict):
        return 0
    try:
        parsed = parse_optional_non_negative_score(side.get("points"))
    except ValueError:
        return 0
    return parsed if parsed is not None else 0


def check_payload(key: ScheduleKey, payload: object) -> Checked:
    """Validate one MLTT ``/api/schedules/{id}/matches`` JSON array."""
    rows = object_rows(payload, what="schedule matches")
    expected_schedule_id = key.schedule_id.strip().lower()
    problems: list[str] = []
    played_ties = 0

    for idx, row in enumerate(rows):
        raw_id = row.get("id")
        if not isinstance(raw_id, str):
            problems.append(f"row {idx} invalid 'id': {raw_id!r}")
        else:
            try:
                validate_mltt_uuid(raw_id, name="id")
            except ValueError:
                problems.append(f"row {idx} invalid 'id': {raw_id!r}")

        raw_sched = row.get("scheduleId")
        if raw_sched is not None and (
            not isinstance(raw_sched, str)
            or raw_sched.strip().lower() != expected_schedule_id
        ):
            problems.append(
                f"row {idx} scheduleId {raw_sched!r} does not match "
                f"requested schedule {expected_schedule_id!r}"
            )

        team1_id, err1 = _extract_optional_team_uuid(
            row, top_key="team1Id", nested_key="team1"
        )
        team2_id, err2 = _extract_optional_team_uuid(
            row, top_key="team2Id", nested_key="team2"
        )
        if err1 is not None:
            problems.append(f"row {idx} {err1}")
        if err2 is not None:
            problems.append(f"row {idx} {err2}")

        total_points = _side_points(row, "team1") + _side_points(row, "team2")
        if total_points > 0:
            played_ties += 1

        if err1 is None and err2 is None:
            if (team1_id is None) != (team2_id is None):
                problems.append(
                    f"row {idx} has only one team assigned: "
                    f"team1Id={team1_id!r}, team2Id={team2_id!r}"
                )
            elif team1_id is None and total_points > 0:
                problems.append(
                    f"row {idx} has scored tie ({total_points} pts) with missing teams"
                )
            elif team1_id is not None and team1_id == team2_id:
                problems.append(
                    f"row {idx} has identical team1Id and team2Id: {team1_id!r}"
                )

    return Checked(
        len(rows),
        error=rows_error(problems),
        facts={"played_ties": played_ties},
    )


SCHEDULE_MATCHES = Endpoint[ScheduleKey, MlttClient](
    name="mltt_schedule_matches",
    endpoint=ENDPOINT_MLTT_SCHEDULE_MATCHES,
    unit="schedule",
    found_label="ties",
    fetch=lambda client, key: client.fetch_schedule_matches(key.schedule_id),
    check=check_payload,
    raw_table="ingest_mltt.schedule_matches_raw",
    entity_key=lambda key: key.schedule_id,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[int] | None,
) -> Sequence[tuple[ScheduleKey, str | None]]:
    if seasons is None:
        return pending_schedules(connection)
    requested = check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_SEASON_SCHEDULES_SQL,
        {"seasons": requested},
    ).fetchall()
    return [
        (
            ScheduleKey(
                schedule_id=str(row["schedule_id"]),
                season_id=str(row["season_id"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-mltt-schedule-collect``."""
    return collector_main(
        SCHEDULE_MATCHES,
        argv,
        description=(
            "Fetch pending MLTT weekend tie schedules into "
            "ingest_mltt.schedule_matches_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit discovered MLTT season numbers to collect (e.g. 2 3), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=MlttClient,
        land_chunk=land_schedule_matches_chunk,
        ingest_schema="ingest_mltt",
        ids_type=parse_positive_season_arg,
        concurrency=lambda settings: settings.mltt_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
