"""Collect TTBL Damen group schedules from ``dttb.click-tt.de``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.ttbl_damen_api import TtblDamenClient
from tt_stats.core.clients.ttbl_damen_clicktt_parser import parse_clicktt_group_page
from tt_stats.core.clients.ttbl_damen_routes import _validate_competition_type
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_DAMEN_CLICKTT_GROUP
from tt_stats.ttbl_damen.land import (
    ClickTtGroupKey,
    GroupKey,
    clicktt_group_entity_key,
    land_clicktt_groups_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Legacy mytischtennis pending query (preserved for historical landing tests).
_LEGACY_PENDING_GROUPS_SQL = """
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

#: Current season first, then newest season, then ascending group_id.
_PENDING_CLICKTT_GROUPS_SQL = """
SELECT
    p.season,
    p.group_id,
    p.competition_type,
    p.championship,
    p.group_name,
    p.group_type,
    p.reason
FROM ingest_ttbl_damen.clicktt_groups_pending AS p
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
    """Return legacy ``(GroupKey, reason)`` pairs from ``groups_pending``."""
    validated_comp = (
        _validate_competition_type(competition_type)
        if competition_type is not None
        else None
    )
    rows = connection.execute(
        _LEGACY_PENDING_GROUPS_SQL,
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


def pending_clicktt_groups(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
    competition_type: str | None = None,
) -> list[tuple[ClickTtGroupKey, str]]:
    """Return ``(ClickTtGroupKey, reason)`` pairs pending click-TT collection."""
    validated_comp = (
        _validate_competition_type(competition_type)
        if competition_type is not None
        else None
    )
    rows = connection.execute(
        _PENDING_CLICKTT_GROUPS_SQL,
        {
            "competition_type": validated_comp,
            "seasons": list(seasons) if seasons is not None else None,
        },
    ).fetchall()
    queue = [
        (
            ClickTtGroupKey(
                season=str(row["season"]),
                group_id=str(row["group_id"]),
                competition_type=str(row["competition_type"]),
                championship=str(row["championship"]),
                group_name=str(row["group_name"]),
                group_type=str(row["group_type"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: ClickTtGroupKey, raw_html: object) -> Checked:
    """Parse and validate one click-TT ``groupPage`` HTML response."""
    if not isinstance(raw_html, str) or not raw_html.strip():
        raise PayloadShapeError(
            f"expected non-empty groupPage HTML string, got {type(raw_html).__name__}"
        )
    try:
        parsed = parse_clicktt_group_page(
            raw_html,
            season=key.season,
            competition_type=key.competition_type,
            group_id=key.group_id,
            championship=key.championship,
        )
    except ApiPayloadError as error:
        raise PayloadShapeError(str(error)) from error

    meetings = parsed.get("meetings")
    if not isinstance(meetings, list):
        raise PayloadShapeError("parsed click-TT groupPage missing 'meetings' list")

    problems: list[str] = []
    for idx, meeting in enumerate(meetings):
        if not isinstance(meeting, dict):
            problems.append(f"meeting[{idx}] is not an object")
            continue
        state = meeting.get("state")
        if state not in {"done", "scheduled"}:
            problems.append(f"meeting[{idx}] has invalid state {state!r}")
        meeting_id = meeting.get("meeting_id")
        if meeting_id is not None and (
            not isinstance(meeting_id, str) or not meeting_id.strip()
        ):
            problems.append(f"meeting[{idx}] has invalid meeting_id {meeting_id!r}")

    return Checked(
        len(meetings),
        error=rows_error(problems),
        payload=(parsed, raw_html),
    )


GROUPS = Endpoint[ClickTtGroupKey, TtblDamenClient](
    name="ttbl_damen_schedule",
    endpoint=ENDPOINT_TTBL_DAMEN_CLICKTT_GROUP,
    unit="group",
    found_label="ties",
    fetch=lambda client, key: client.fetch_clicktt_group_page(
        key.championship,
        key.group_id,
    ),
    check=check_payload,
    raw_table="ingest_ttbl_damen.clicktt_groups_raw",
    entity_key=clicktt_group_entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[ClickTtGroupKey, str | None]]:
    return pending_clicktt_groups(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-damen-schedule-collect``."""
    return collector_main(
        GROUPS,
        argv,
        description=(
            "Fetch pending TTBL Damen league and cup schedules from "
            "dttb.click-tt.de into ingest_ttbl_damen.clicktt_groups_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to groups in these seasons (e.g. 2025-2026).",
        queue=_queue,
        client_factory=TtblDamenClient,
        land_chunk=land_clicktt_groups_chunk,
        ingest_schema="ingest_ttbl_damen",
        ids_type=str,
        concurrency=lambda settings: settings.ttbl_damen_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
