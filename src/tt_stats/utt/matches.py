"""Collect India UTT match-center tie payloads into ``ingest_utt.matches_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.utt_api import UttClient, parse_utt_season_title
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_UTT_MATCH_CENTER
from tt_stats.utt.discover import check_known_seasons, parse_positive_season_arg
from tt_stats.utt.land import (
    MatchKey,
    count_populated_rubbers,
    land_matches_chunk,
    parse_optional_non_negative_score,
)
from tt_stats.utt.schedule import _validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Score/status updates and active grace windows first, then stale catch-ups, then new.
_PENDING_MATCHES_SQL = """
SELECT
    p.tie_slug,
    p.season_number,
    p.schedule_team1_score,
    p.schedule_team2_score,
    p.schedule_event_status,
    p.reason
FROM ingest_utt.matches_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'score_updated' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.season_number DESC,
    p.tie_date DESC NULLS LAST,
    p.tie_slug ASC;
"""

#: Always derive explicit ``--seasons`` targets from ``fixtures_raw`` (never
#: ``matches_raw``) so ties that failed their first fetch can be retried.
_EXPLICIT_SEASON_MATCHES_SQL = """
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
raw_ties AS (
    SELECT
        f.item_ordinal,
        fr.season_number,
        fr.fetched_at AS fixtures_fetched_at,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(f.value -> 'slug') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(f.value ->> 'slug') = '' THEN NULL
            ELSE btrim(f.value ->> 'slug')
        END AS tie_slug,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(f.value -> 'date') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(f.value ->> 'date')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])'
                THEN NULL
            WHEN SUBSTRING(LEFT(btrim(f.value ->> 'date'), 10) FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    LEFT(btrim(f.value ->> 'date'), 10) FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(LEFT(btrim(f.value ->> 'date'), 10) FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    LEFT(btrim(f.value ->> 'date'), 10) FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        MOD(
                            SUBSTRING(
                                LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                            )::int,
                            400
                        ) = 0
                        OR (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int,
                                4
                            ) = 0
                            AND MOD(
                                SUBSTRING(
                                    LEFT(btrim(f.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int,
                                100
                            ) <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            ELSE LEFT(btrim(f.value ->> 'date'), 10)::date
        END AS tie_date,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(f.value -> 'team1Score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(f.value ->> 'team1Score') !~ '^[0-9]{1,4}$' THEN NULL
            ELSE btrim(f.value ->> 'team1Score')::smallint
        END AS schedule_team1_score,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(f.value -> 'team2Score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(f.value ->> 'team2Score') !~ '^[0-9]{1,4}$' THEN NULL
            ELSE btrim(f.value ->> 'team2Score')::smallint
        END AS schedule_team2_score,
        CASE
            WHEN jsonb_typeof(f.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(f.value -> 'eventStatus') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(f.value ->> 'eventStatus') = '' THEN NULL
            ELSE btrim(f.value ->> 'eventStatus')
        END AS schedule_event_status
    FROM ingest_utt.fixtures_raw AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.payload) = 'object'
             AND jsonb_typeof(fr.payload -> 'data') = 'object'
             AND jsonb_typeof(fr.payload -> 'data' -> 'fixturesAndResults') = 'array'
                THEN fr.payload -> 'data' -> 'fixturesAndResults'
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS f (value, item_ordinal)
    WHERE fr.season_number = ANY(%(seasons)s::smallint[])
),
distinct_ties AS (
    SELECT DISTINCT ON (rt.tie_slug)
        rt.tie_slug,
        rt.season_number,
        rt.tie_date,
        rt.schedule_team1_score,
        rt.schedule_team2_score,
        rt.schedule_event_status
    FROM raw_ties AS rt
    WHERE rt.tie_slug IS NOT NULL
    ORDER BY
        rt.tie_slug,
        rt.season_number DESC,
        rt.fixtures_fetched_at DESC,
        (
            COALESCE(rt.schedule_team1_score, 0)
            + COALESCE(rt.schedule_team2_score, 0)
        ) DESC,
        (lower(COALESCE(rt.schedule_event_status, '')) = 'completed') DESC,
        (
            rt.schedule_team1_score IS NOT NULL
            AND rt.schedule_team2_score IS NOT NULL
        ) DESC,
        rt.tie_date DESC NULLS LAST,
        rt.item_ordinal ASC
)
SELECT
    dt.tie_slug,
    dt.season_number,
    dt.schedule_team1_score,
    dt.schedule_team2_score,
    dt.schedule_event_status
FROM distinct_ties AS dt
CROSS JOIN bounds AS b
WHERE (
    COALESCE(dt.schedule_team1_score, 0) + COALESCE(dt.schedule_team2_score, 0)
) > 0
   OR lower(COALESCE(dt.schedule_event_status, '')) = 'completed'
   OR (dt.tie_date IS NOT NULL AND dt.tie_date <= b.today)
ORDER BY dt.season_number DESC, dt.tie_date DESC NULLS LAST, dt.tie_slug ASC;
"""


def _row_to_match_key(row: dict[str, Any]) -> MatchKey:
    raw_status = row.get("schedule_event_status")
    return MatchKey(
        tie_slug=str(row["tie_slug"]),
        season_number=int(row["season_number"]),
        schedule_team1_score=(
            int(row["schedule_team1_score"])
            if row["schedule_team1_score"] is not None
            else None
        ),
        schedule_team2_score=(
            int(row["schedule_team2_score"])
            if row["schedule_team2_score"] is not None
            else None
        ),
        schedule_event_status=str(raw_status) if raw_status is not None else None,
    )


def pending_matches(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[MatchKey, str]]:
    """Return ``(MatchKey, reason)`` pairs pending match-center collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_MATCHES_SQL).fetchall()
    queue = [(_row_to_match_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def _team_header_score(data: dict[str, Any], team_key: str) -> int | None:
    team_obj = data.get(team_key)
    if not isinstance(team_obj, dict):
        return None
    try:
        return parse_optional_non_negative_score(team_obj.get("score"))
    except ValueError:
        return None


def check_payload(key: MatchKey, payload: object) -> Checked:
    """Validate one UTT ``/api/utt/match-center?slug={slug}`` JSON envelope."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected a JSON object for UTT match-center, got {type(payload).__name__}"
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PayloadShapeError(
            "expected JSON object 'data' in UTT match-center, "
            f"got {type(data).__name__}"
        )
    matches = data.get("matches")
    if not isinstance(matches, list):
        raise PayloadShapeError(
            "expected list 'data.matches' in UTT match-center, "
            f"got {type(matches).__name__}"
        )
    for idx, rubber in enumerate(matches):
        if not isinstance(rubber, dict):
            raise PayloadShapeError(
                f"data.matches[{idx}] is not an object: {type(rubber).__name__}"
            )

    problems: list[str] = []

    raw_slug = data.get("slug")
    if not isinstance(raw_slug, str) or raw_slug.strip() != key.tie_slug:
        problems.append(
            f"data.slug {raw_slug!r} does not match requested tie_slug {key.tie_slug!r}"
        )

    raw_season = data.get("season")
    if raw_season is not None:
        parsed_season = parse_utt_season_title(raw_season)
        if parsed_season != key.season_number:
            problems.append(
                f"data.season {raw_season!r} does not match expected season "
                f"{key.season_number}"
            )

    for team_key in ("team1", "team2"):
        team_obj = data.get(team_key)
        if team_obj is not None and not isinstance(team_obj, dict):
            problems.append(
                f"invalid data.{team_key}: expected object, "
                f"got {type(team_obj).__name__}"
            )

    for idx, rubber in enumerate(matches):
        for list_field in ("team_1_players", "team_2_players", "games"):
            raw_list = rubber.get(list_field)
            if raw_list is None:
                continue
            if not isinstance(raw_list, list) or not all(
                isinstance(item, dict) for item in raw_list
            ):
                problems.append(
                    f"data.matches[{idx}].{list_field} must be a list of objects"
                )

    populated_rubbers = count_populated_rubbers(payload)

    # A scored or Completed tie returning 0 populated rubbers must fail so
    # cooldown backoff retries it instead of settling an empty shell.
    schedule_points = (key.schedule_team1_score or 0) + (key.schedule_team2_score or 0)
    header_points = (_team_header_score(data, "team1") or 0) + (
        _team_header_score(data, "team2") or 0
    )
    schedule_completed = (
        key.schedule_event_status or ""
    ).strip().lower() == "completed"
    raw_event_status = data.get("event_status")
    header_completed = (
        isinstance(raw_event_status, str)
        and raw_event_status.strip().lower() == "completed"
    )
    if populated_rubbers == 0 and (
        schedule_points > 0
        or header_points > 0
        or schedule_completed
        or header_completed
    ):
        problems.append(
            f"tie reports scores/Completed status (schedule={schedule_points}, "
            f"header={header_points}) with 0 populated rubbers"
        )

    return Checked(
        populated_rubbers,
        error=rows_error(problems),
        facts={"raw_matches": len(matches)},
    )


MATCH_CENTER = Endpoint[MatchKey, UttClient](
    name="utt_match_center",
    endpoint=ENDPOINT_UTT_MATCH_CENTER,
    unit="tie",
    found_label="rubbers",
    fetch=lambda client, key: client.fetch_match_center(key.tie_slug),
    check=check_payload,
    raw_table="ingest_utt.matches_raw",
    entity_key=lambda key: key.tie_slug,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[int] | None,
) -> Sequence[tuple[MatchKey, str | None]]:
    if seasons is None:
        return pending_matches(connection)
    requested = check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_SEASON_MATCHES_SQL,
        {"seasons": requested},
    ).fetchall()
    return [(_row_to_match_key(row), None) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-utt-matches-collect``."""
    return collector_main(
        MATCH_CENTER,
        argv,
        description=(
            "Fetch pending India UTT match-center tie payloads into "
            "ingest_utt.matches_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit discovered UTT season numbers to collect (e.g. 6 7), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UttClient,
        land_chunk=land_matches_chunk,
        ingest_schema="ingest_utt",
        ids_type=parse_positive_season_arg,
        concurrency=lambda settings: settings.utt_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
