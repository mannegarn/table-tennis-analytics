"""Collect finished TTBL Damen tie reports from ``dttb.click-tt.de``."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING, Any

from tt_stats.core.cli import add_queue_arguments, validate_queue_arguments
from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.ttbl_damen_api import TtblDamenClient
from tt_stats.core.clients.ttbl_damen_clicktt_parser import (
    parse_clicktt_meeting_report,
)
from tt_stats.core.clients.ttbl_damen_routes import _validate_competition_type
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_DAMEN_CLICKTT_MATCH
from tt_stats.ttbl_damen.land import (
    ClickTtMatchKey,
    MatchKey,
    land_clicktt_matches_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

#: Legacy mytischtennis pending query (preserved for historical landing tests).
_LEGACY_PENDING_MATCHES_SQL = """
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

#: Click-TT pending queue backed by ``ingest_ttbl_damen.clicktt_matches_pending``.
#: Default mode fetches only ``reason = 'new'`` (unlanded in legacy ``matches_raw``);
#: ``--backfill-bridge`` also includes ``reason = 'overlap'`` to seed the player bridge.
_PENDING_CLICKTT_MATCHES_SQL = """
SELECT
    p.meeting_id,
    p.season,
    p.group_id,
    p.competition_type,
    p.championship,
    p.group_type,
    p.meeting_state,
    p.reason
FROM ingest_ttbl_damen.clicktt_matches_pending AS p
WHERE (
      %(backfill_bridge)s::boolean
      OR p.reason = 'new'
  )
  AND (
      %(competition_type)s::text IS NULL
      OR p.competition_type = %(competition_type)s::text
  )
  AND (
      %(seasons)s::text[] IS NULL
      OR p.season = ANY(%(seasons)s::text[])
  )
ORDER BY
    (p.reason = 'new') DESC,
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
    """Return legacy ``(MatchKey, reason)`` pairs from ``matches_pending``."""
    validated_comp = (
        _validate_competition_type(competition_type)
        if competition_type is not None
        else None
    )
    rows = connection.execute(
        _LEGACY_PENDING_MATCHES_SQL,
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


def pending_clicktt_matches(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
    competition_type: str | None = None,
    backfill_bridge: bool = False,
) -> list[tuple[ClickTtMatchKey, str]]:
    """Return ``(ClickTtMatchKey, reason)`` pairs pending click-TT collection."""
    validated_comp = (
        _validate_competition_type(competition_type)
        if competition_type is not None
        else None
    )
    rows = connection.execute(
        _PENDING_CLICKTT_MATCHES_SQL,
        {
            "backfill_bridge": backfill_bridge,
            "competition_type": validated_comp,
            "seasons": list(seasons) if seasons is not None else None,
        },
    ).fetchall()
    queue = [
        (
            ClickTtMatchKey(
                meeting_id=str(row["meeting_id"]),
                season=str(row["season"]),
                group_id=str(row["group_id"]),
                competition_type=str(row["competition_type"]),
                championship=str(row["championship"]),
                group_type=str(row["group_type"]),
                meeting_state=str(row["meeting_state"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: ClickTtMatchKey, raw_html: object) -> Checked:
    """Parse and validate one click-TT ``groupMeetingReport`` HTML response."""
    if not isinstance(raw_html, str) or not raw_html.strip():
        raise PayloadShapeError(
            "expected non-empty groupMeetingReport HTML string, "
            f"got {type(raw_html).__name__}"
        )
    try:
        parsed = parse_clicktt_meeting_report(
            raw_html,
            meeting_id=key.meeting_id,
            season=key.season,
            competition_type=key.competition_type,
            group_id=key.group_id,
            championship=key.championship,
        )
    except ApiPayloadError as error:
        raise PayloadShapeError(str(error)) from error

    if parsed.get("is_login_gated"):
        return Checked(
            0,
            error="click-TT meeting report is login-gated (archived season)",
        )
    if parsed.get("is_stub_unplayed"):
        return Checked(
            0,
            error="click-TT meeting report is an unplayed stub (0:0)",
        )
    if not parsed.get("has_rubber_table"):
        return Checked(0, error="click-TT meeting report has no rubber table")

    rubbers = parsed.get("rubbers")
    if not isinstance(rubbers, list):
        raise PayloadShapeError(
            "parsed click-TT groupMeetingReport missing 'rubbers' list"
        )
    if not rubbers:
        return Checked(0, error="click-TT meeting report has 0 rubbers")

    return Checked(len(rubbers), payload=(parsed, raw_html))


MATCHES = Endpoint[ClickTtMatchKey, TtblDamenClient](
    name="ttbl_damen_matches",
    endpoint=ENDPOINT_TTBL_DAMEN_CLICKTT_MATCH,
    unit="match",
    found_label="rubbers",
    fetch=lambda client, key: client.fetch_clicktt_meeting_report(
        key.championship,
        key.group_id,
        key.meeting_id,
    ),
    check=check_payload,
    raw_table="ingest_ttbl_damen.clicktt_matches_raw",
    entity_key=lambda key: key.meeting_id,
)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-damen-matches-collect``."""
    description = (
        "Fetch pending finished TTBL Damen league and cup match reports "
        "from dttb.click-tt.de into ingest_ttbl_damen.clicktt_matches_raw."
    )
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--seasons",
        dest="seasons",
        nargs="+",
        type=str,
        default=None,
        help="Limit collection to finished ties in these seasons (e.g. 2025-2026).",
    )
    parser.add_argument(
        "--backfill-bridge",
        action="store_true",
        default=False,
        help=(
            "Also fetch played click-TT meetings already in legacy matches_raw "
            "to seed the clicktt:<person_id> <-> NU... player bridge."
        ),
    )
    add_queue_arguments(parser, unit=MATCHES.unit)
    args = parser.parse_args(argv)
    validate_queue_arguments(parser, args)

    forwarded: list[str] = []
    if args.seasons is not None:
        forwarded.extend(["--seasons", *args.seasons])
    if args.limit is not None:
        forwarded.extend(["--limit", str(args.limit)])
    if args.chunk_size is not None:
        forwarded.extend(["--chunk-size", str(args.chunk_size)])

    return collector_main(
        MATCHES,
        forwarded,
        description=description,
        ids_flag="--seasons",
        ids_help="Limit collection to finished ties in these seasons (e.g. 2025-2026).",
        queue=lambda connection, _settings, seasons: pending_clicktt_matches(
            connection,
            seasons=seasons,
            backfill_bridge=args.backfill_bridge,
        ),
        client_factory=TtblDamenClient,
        land_chunk=land_clicktt_matches_chunk,
        ingest_schema="ingest_ttbl_damen",
        ids_type=str,
        concurrency=lambda settings: settings.ttbl_damen_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
