"""Collect expanded Pingisligan tie scorecards from ``ttstat.se``."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

from tt_stats.core.clients.http import ApiResponse
from tt_stats.core.clients.sweden_api import (
    SwedenClient,
    SwedenGenderScope,
    SwedenPingisliganPhase,
)
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_SWEDEN_TTSTAT_MATCH
from tt_stats.sweden.discover import check_known_seasons, parse_sweden_season_arg
from tt_stats.sweden.land import TtstatMatchKey, land_ttstat_matches_chunk
from tt_stats.sweden.parse_ttstat import parse_ttstat_season_page_html

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_MATCHES_SQL = """
SELECT
    p.tie_id,
    p.season_id,
    p.season,
    p.season_start_year,
    p.gender_scope,
    p.phase,
    p.schedule_home_score,
    p.schedule_away_score,
    p.reason
FROM ingest_sweden.ttstat_matches_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'score_updated' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.season_start_year DESC,
    p.tie_id DESC;
"""

_EXPLICIT_SEASON_MATCHES_SQL = """
SELECT DISTINCT ON ((t.value ->> 'tie_id')::bigint)
    (t.value ->> 'tie_id')::bigint AS tie_id,
    s.season_id,
    s.season,
    s.season_start_year,
    s.gender_scope,
    s.phase,
    CASE
        WHEN btrim(COALESCE(t.value ->> 'home_score', '')) ~ '^[0-9]{1,4}$'
            THEN btrim(t.value ->> 'home_score')::smallint
    END AS schedule_home_score,
    CASE
        WHEN btrim(COALESCE(t.value ->> 'away_score', '')) ~ '^[0-9]{1,4}$'
            THEN btrim(t.value ->> 'away_score')::smallint
    END AS schedule_away_score
FROM ingest_sweden.ttstat_schedules_raw AS s
CROSS JOIN LATERAL jsonb_array_elements(
    CASE
        WHEN jsonb_typeof(s.payload -> 'ties') = 'array'
            THEN s.payload -> 'ties'
        ELSE '[]'::jsonb
    END
) AS t (value)
WHERE
    s.season = ANY(%(seasons)s::text[])
    AND jsonb_typeof(t.value) = 'object'
    AND (t.value ->> 'tie_id') ~ '^[1-9][0-9]*$'
    AND (t.value ->> 'tie_state') = 'Finished'
ORDER BY
    (t.value ->> 'tie_id')::bigint DESC,
    s.fetched_at DESC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def _row_to_key(row: dict[str, Any]) -> TtstatMatchKey:
    hs = row.get("schedule_home_score")
    aws = row.get("schedule_away_score")
    return TtstatMatchKey(
        tie_id=int(row["tie_id"]),
        season_id=int(row["season_id"]),
        season=str(row["season"]),
        season_start_year=int(row["season_start_year"]),
        gender_scope=cast(SwedenGenderScope, str(row["gender_scope"])),
        phase=cast(SwedenPingisliganPhase, str(row["phase"])),
        schedule_home_score=int(hs) if hs is not None else None,
        schedule_away_score=int(aws) if aws is not None else None,
    )


def pending_matches(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[TtstatMatchKey, str]]:
    """Return ``(TtstatMatchKey, reason)`` pairs pending scorecard collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_MATCHES_SQL).fetchall()
    queue = [(_row_to_key(r), str(r["reason"])) for r in rows]
    return queue[:validated_limit]


async def fetch_tie_scorecard(
    client: SwedenClient,
    key: TtstatMatchKey,
) -> ApiResponse:
    """Fetch ``/team-matches/{tie_id}`` and parse its expanded rubbers table."""
    response = await client.fetch_ttstat_team_match(key.tie_id)
    page = parse_ttstat_season_page_html(
        str(response.data),
        expected_tie_id=key.tie_id,
    )
    tie_row = next((t for t in page.ties if t.tie_id == key.tie_id), None)
    if tie_row is None:
        raise PayloadShapeError(
            f"Expanded tie_id={key.tie_id} header missing from ttstat.se page"
        )

    payload: dict[str, Any] = {
        **tie_row.to_dict(),
        "season_id": key.season_id,
        "season": key.season,
        "season_start_year": key.season_start_year,
        "gender_scope": key.gender_scope,
        "phase": key.phase,
        "event_label": page.event_label,
        "part_label": page.part_label,
        "rubbers": [r.to_dict() for r in page.expanded_rubbers],
    }
    wire = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return ApiResponse(status_code=response.status_code, content=wire, data=payload)


def check_payload(key: TtstatMatchKey, payload: object) -> Checked:
    """Validate one expanded Pingisligan tie scorecard payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"Expected dict scorecard for tie {key.tie_id}, "
            f"got {type(payload).__name__}"
        )
    if payload.get("tie_id") != key.tie_id:
        raise PayloadShapeError(
            f"tie_id mismatch: expected {key.tie_id}, got {payload.get('tie_id')!r}"
        )
    rubbers = payload.get("rubbers")
    if not isinstance(rubbers, list):
        raise PayloadShapeError(f"Missing 'rubbers' list for tie {key.tie_id}")
    return Checked(received_count=len(rubbers))


ENDPOINT = Endpoint[TtstatMatchKey, SwedenClient](
    name="sweden_ttstat_matches",
    endpoint=ENDPOINT_SWEDEN_TTSTAT_MATCH,
    unit="tie",
    found_label="rubbers",
    fetch=fetch_tie_scorecard,
    check=check_payload,
    raw_table="ingest_sweden.ttstat_matches_raw",
    entity_key=lambda k: str(k.tie_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[TtstatMatchKey, str | None]]:
    if seasons is None:
        return pending_matches(connection)
    check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_SEASON_MATCHES_SQL, {"seasons": list(dict.fromkeys(seasons))}
    ).fetchall()
    return [(_row_to_key(r), None) for r in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-sweden-matches-collect``."""
    return collector_main(
        ENDPOINT,
        argv,
        description="Collect Pingisligan tie scorecards from ttstat.se.",
        ids_flag="--seasons",
        ids_help="Explicit Pingisligan seasons to re-collect (e.g. 2025-2026).",
        queue=_queue,
        client_factory=SwedenClient,
        land_chunk=land_ttstat_matches_chunk,
        ingest_schema="ingest_sweden",
        ids_type=parse_sweden_season_arg,
        concurrency=lambda s: s.sweden_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
