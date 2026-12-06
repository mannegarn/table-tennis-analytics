"""Collect finished TTBL Damen tie match reports into ``matches_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.ttbl_damen_api import TtblDamenClient
from tt_stats.core.clients.ttbl_damen_routes import _validate_competition_type
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_DAMEN_MATCH
from tt_stats.ttbl_damen.land import MatchKey, land_matches_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Newest season first, then ascending group_id and meeting_id.
_PENDING_MATCHES_SQL = """
SELECT
    p.meeting_id,
    p.season,
    p.group_id,
    p.season_slug,
    p.competition_type,
    p.group_slug,
    p.group_type,
    p.meeting_state,
    p.reason
FROM ingest_ttbl_damen.matches_pending AS p
WHERE (
      %(competition_type)s::text IS NULL
      OR p.competition_type = %(competition_type)s::text
  )
  AND (
      %(seasons)s::text[] IS NULL
      OR p.season = ANY(%(seasons)s::text[])
  )
ORDER BY
    p.season DESC,
    p.group_id ASC,
    p.meeting_id ASC;
"""


def pending_matches(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
    competition_type: str | None = None,
) -> list[tuple[MatchKey, str]]:
    """Return ``(MatchKey, reason)`` pairs pending collection."""
    validated_comp = (
        _validate_competition_type(competition_type)
        if competition_type is not None
        else None
    )
    rows = connection.execute(
        _PENDING_MATCHES_SQL,
        {
            "competition_type": validated_comp,
            "seasons": list(seasons) if seasons is not None else None,
        },
    ).fetchall()
    queue = [
        (
            MatchKey(
                meeting_id=str(row["meeting_id"]),
                season=str(row["season"]),
                group_id=str(row["group_id"]),
                season_slug=str(row["season_slug"]),
                competition_type=str(row["competition_type"]),
                group_slug=str(row["group_slug"]),
                group_type=str(row["group_type"]),
                meeting_state=str(row["meeting_state"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: MatchKey, payload: object) -> Checked:
    """Validate one mytischtennis.de ``spielbericht`` payload and count its rubbers."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected match report JSON object, got {type(payload).__name__}"
        )
    report = payload.get("meetingReport")
    if not isinstance(report, dict):
        raise PayloadShapeError("missing 'meetingReport' object in match report")

    rubbers = object_rows(report.get("match"), what="rubber rows")

    problems: list[str] = []
    meeting_id = payload.get("meetingId")
    if meeting_id is not None and (
        isinstance(meeting_id, bool)
        or not isinstance(meeting_id, int | str)
        or str(meeting_id).strip() != key.meeting_id
    ):
        problems.append(
            f"meetingId mismatch: expected {key.meeting_id!r}, got {meeting_id!r}"
        )

    return Checked(len(rubbers), error=rows_error(problems))


MATCHES = Endpoint[MatchKey, TtblDamenClient](
    name="ttbl_damen_matches",
    endpoint=ENDPOINT_TTBL_DAMEN_MATCH,
    unit="match",
    found_label="rubbers",
    fetch=lambda client, key: client.fetch_match_report(
        key.season_slug,
        key.competition_type,
        key.group_slug,
        key.group_id,
        key.meeting_id,
    ),
    check=check_payload,
    raw_table="ingest_ttbl_damen.matches_raw",
    entity_key=lambda key: key.meeting_id,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[MatchKey, str | None]]:
    return pending_matches(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-damen-matches-collect``."""
    return collector_main(
        MATCHES,
        argv,
        description=(
            "Fetch pending finished TTBL Damen league and cup match reports "
            "into ingest_ttbl_damen.matches_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Limit collection to finished ties in these seasons (e.g. 2025-2026)."
        ),
        queue=_queue,
        client_factory=TtblDamenClient,
        land_chunk=land_matches_chunk,
        ingest_schema="ingest_ttbl_damen",
        ids_type=str,
        concurrency=lambda settings: settings.ttbl_damen_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
