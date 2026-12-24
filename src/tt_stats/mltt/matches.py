"""Collect MLTT team tie box-score payloads into ``ingest_mltt.matches_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.mltt_api import MLTT_RUBBER_SLOTS, MlttClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_MLTT_MATCH_RESULT
from tt_stats.mltt.discover import check_known_seasons, parse_positive_season_arg
from tt_stats.mltt.land import (
    MatchKey,
    count_populated_rubbers,
    land_matches_chunk,
    parse_optional_non_negative_score,
)
from tt_stats.mltt.schedule import _validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Score updates and active grace windows first, then stale catch-ups, then new ties.
_PENDING_MATCHES_SQL = """
SELECT
    p.match_id,
    p.schedule_id,
    p.season_id,
    p.team1_id,
    p.team2_id,
    p.schedule_team1_points,
    p.schedule_team2_points,
    p.reason
FROM ingest_mltt.matches_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'score_updated' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.match_date DESC NULLS LAST,
    p.match_id ASC;
"""

_EXPLICIT_SEASON_MATCHES_SQL = """
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
raw_ties AS (
    SELECT
        m.item_ordinal,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'id') IS DISTINCT FROM 'string' THEN NULL
            WHEN lower(btrim(m.value ->> 'id'))
                !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN NULL
            ELSE lower(btrim(m.value ->> 'id'))
        END AS match_id,
        sm.schedule_id,
        sm.season_id,
        sn.season_number,
        sm.fetched_at AS schedule_fetched_at,
        CASE
            WHEN st.schedule_id IS NOT NULL
                THEN GREATEST(st.start_date, st.end_date)
        END AS schedule_effective_end_date,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'team1Id') = 'string'
                AND lower(btrim(m.value ->> 'team1Id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN lower(btrim(m.value ->> 'team1Id'))
            WHEN jsonb_typeof(m.value -> 'team1') = 'object'
                AND jsonb_typeof(m.value -> 'team1' -> 'id') = 'string'
                AND lower(btrim(m.value -> 'team1' ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN lower(btrim(m.value -> 'team1' ->> 'id'))
        END AS team1_id,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'team2Id') = 'string'
                AND lower(btrim(m.value ->> 'team2Id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN lower(btrim(m.value ->> 'team2Id'))
            WHEN jsonb_typeof(m.value -> 'team2') = 'object'
                AND jsonb_typeof(m.value -> 'team2' -> 'id') = 'string'
                AND lower(btrim(m.value -> 'team2' ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN lower(btrim(m.value -> 'team2' ->> 'id'))
        END AS team2_id,
        COALESCE(
            CASE
                WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
                WHEN jsonb_typeof(m.value -> 'date') IS DISTINCT FROM 'string'
                    THEN NULL
                WHEN btrim(m.value ->> 'date')
                    !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[T ])'
                    THEN NULL
                WHEN SUBSTRING(LEFT(btrim(m.value ->> 'date'), 10) FROM 6 FOR 2)
                    IN ('04', '06', '09', '11')
                    AND SUBSTRING(
                        LEFT(btrim(m.value ->> 'date'), 10) FROM 9 FOR 2
                    )::int > 30 THEN NULL
                WHEN SUBSTRING(LEFT(btrim(m.value ->> 'date'), 10) FROM 6 FOR 2) = '02'
                    AND SUBSTRING(
                        LEFT(btrim(m.value ->> 'date'), 10) FROM 9 FOR 2
                    )::int > CASE
                        WHEN (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(m.value ->> 'date'), 10) FROM 1 FOR 4
                                )::int,
                                400
                            ) = 0
                            OR (
                                MOD(
                                    SUBSTRING(
                                        LEFT(btrim(m.value ->> 'date'), 10) FROM 1 FOR 4
                                    )::int,
                                    4
                                ) = 0
                                AND MOD(
                                    SUBSTRING(
                                        LEFT(btrim(m.value ->> 'date'), 10) FROM 1 FOR 4
                                    )::int,
                                    100
                                ) <> 0
                            )
                        ) THEN 29
                        ELSE 28
                    END THEN NULL
                ELSE LEFT(btrim(m.value ->> 'date'), 10)::date
            END,
            CASE
                WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
                WHEN jsonb_typeof(m.value -> 'startDateTime') IS DISTINCT FROM 'string'
                    THEN NULL
                WHEN btrim(m.value ->> 'startDateTime')
                    !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[T ])'
                    THEN NULL
                WHEN SUBSTRING(
                    LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 6 FOR 2
                ) IN ('04', '06', '09', '11')
                    AND SUBSTRING(
                        LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 9 FOR 2
                    )::int > 30 THEN NULL
                WHEN SUBSTRING(
                    LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 6 FOR 2
                ) = '02'
                    AND SUBSTRING(
                        LEFT(btrim(m.value ->> 'startDateTime'), 10) FROM 9 FOR 2
                    )::int > CASE
                        WHEN (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(m.value ->> 'startDateTime'), 10)
                                    FROM 1 FOR 4
                                )::int,
                                400
                            ) = 0
                            OR (
                                MOD(
                                    SUBSTRING(
                                        LEFT(btrim(m.value ->> 'startDateTime'), 10)
                                        FROM 1 FOR 4
                                    )::int,
                                    4
                                ) = 0
                                AND MOD(
                                    SUBSTRING(
                                        LEFT(btrim(m.value ->> 'startDateTime'), 10)
                                        FROM 1 FOR 4
                                    )::int,
                                    100
                                ) <> 0
                            )
                        ) THEN 29
                        ELSE 28
                    END THEN NULL
                ELSE LEFT(btrim(m.value ->> 'startDateTime'), 10)::date
            END
        ) AS match_date,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'team1') IS DISTINCT FROM 'object'
                THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'team1' -> 'points'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'team1' ->> 'points') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(m.value -> 'team1' ->> 'points')) > 9 THEN NULL
            ELSE btrim(m.value -> 'team1' ->> 'points')::integer
        END AS schedule_team1_points,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'team2') IS DISTINCT FROM 'object'
                THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'team2' -> 'points'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'team2' ->> 'points') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(m.value -> 'team2' ->> 'points')) > 9 THEN NULL
            ELSE btrim(m.value -> 'team2' ->> 'points')::integer
        END AS schedule_team2_points
    FROM ingest_mltt.schedule_matches_raw AS sm
    INNER JOIN ingest_mltt.season_targets AS sn
        ON sn.season_id = sm.season_id
    LEFT JOIN ingest_mltt.schedule_targets AS st
        ON st.schedule_id = sm.schedule_id
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(sm.payload) = 'array' THEN sm.payload
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS m (value, item_ordinal)
    WHERE sn.season_number = ANY(%(seasons)s::integer[])
),
distinct_ties AS (
    SELECT DISTINCT ON (rt.match_id)
        rt.match_id,
        rt.schedule_id,
        rt.season_id,
        rt.season_number,
        rt.team1_id,
        rt.team2_id,
        rt.match_date,
        COALESCE(rt.match_date, rt.schedule_effective_end_date) AS effective_date,
        rt.schedule_team1_points,
        rt.schedule_team2_points
    FROM raw_ties AS rt
    WHERE rt.match_id IS NOT NULL
      AND rt.team1_id IS NOT NULL
      AND rt.team2_id IS NOT NULL
      AND rt.team1_id <> rt.team2_id
    ORDER BY
        rt.match_id,
        rt.schedule_fetched_at DESC,
        rt.schedule_effective_end_date DESC NULLS LAST,
        rt.schedule_id DESC,
        (
            COALESCE(rt.schedule_team1_points, 0)
            + COALESCE(rt.schedule_team2_points, 0)
        ) DESC,
        (
            rt.schedule_team1_points IS NOT NULL
            AND rt.schedule_team2_points IS NOT NULL
        ) DESC,
        rt.match_date DESC NULLS LAST,
        rt.item_ordinal ASC
)
SELECT
    dt.match_id,
    dt.schedule_id,
    dt.season_id,
    dt.team1_id,
    dt.team2_id,
    dt.schedule_team1_points,
    dt.schedule_team2_points
FROM distinct_ties AS dt
CROSS JOIN bounds AS b
WHERE (
    COALESCE(dt.schedule_team1_points, 0) + COALESCE(dt.schedule_team2_points, 0)
) > 0
   OR (dt.effective_date IS NOT NULL AND dt.effective_date <= b.today)
ORDER BY dt.season_number DESC, dt.match_date DESC NULLS LAST, dt.match_id ASC;
"""


def _row_to_match_key(row: dict[str, Any]) -> MatchKey:
    return MatchKey(
        match_id=str(row["match_id"]),
        schedule_id=str(row["schedule_id"]),
        season_id=str(row["season_id"]),
        team1_id=str(row["team1_id"]),
        team2_id=str(row["team2_id"]),
        schedule_team1_points=(
            int(row["schedule_team1_points"])
            if row["schedule_team1_points"] is not None
            else None
        ),
        schedule_team2_points=(
            int(row["schedule_team2_points"])
            if row["schedule_team2_points"] is not None
            else None
        ),
    )


def pending_matches(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[MatchKey, str]]:
    """Return ``(MatchKey, reason)`` pairs pending match-result collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_MATCHES_SQL).fetchall()
    queue = [(_row_to_match_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(key: MatchKey, payload: object) -> Checked:
    """Validate one MLTT ``/api/results`` JSON object for ``key``."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected a JSON object for match result, got {type(payload).__name__}"
        )

    expected_team1 = key.team1_id.strip().lower()
    expected_team2 = key.team2_id.strip().lower()
    problems: list[str] = []
    scores: dict[str, int | None] = {}

    for side_name, expected_team_id, score_fact in (
        ("teamA", expected_team1, "team_a_score"),
        ("teamB", expected_team2, "team_b_score"),
    ):
        side = payload.get(side_name)
        if not isinstance(side, dict):
            problems.append(f"missing or non-object {side_name!r}")
            continue
        team_info = side.get("team_info")
        if not isinstance(team_info, dict):
            problems.append(f"missing or non-object '{side_name}.team_info'")
        else:
            raw_team_id = team_info.get("id")
            if (
                not isinstance(raw_team_id, str)
                or raw_team_id.strip().lower() != expected_team_id
            ):
                problems.append(
                    f"{side_name}.team_info.id {raw_team_id!r} does not match "
                    f"expected {expected_team_id!r}"
                )

        try:
            parsed_score = parse_optional_non_negative_score(side.get("team_score"))
        except ValueError:
            problems.append(
                f"invalid {side_name}.team_score: {side.get('team_score')!r}"
            )
            parsed_score = None
        scores[score_fact] = parsed_score

        for slot in MLTT_RUBBER_SLOTS:
            slot_val = side.get(slot)
            if slot_val is not None and not isinstance(slot_val, dict):
                problems.append(
                    f"invalid {side_name}.{slot}: expected object, "
                    f"got {type(slot_val).__name__}"
                )

        golden_game = side.get("golden_game")
        if golden_game is not None and not isinstance(golden_game, dict):
            problems.append(
                f"invalid {side_name}.golden_game: expected object, "
                f"got {type(golden_game).__name__}"
            )
        free_agents = side.get("free_agents")
        if free_agents is not None and not isinstance(free_agents, list):
            problems.append(
                f"invalid {side_name}.free_agents: expected list, "
                f"got {type(free_agents).__name__}"
            )

    populated_rubbers = count_populated_rubbers(payload)

    # A scored tie returning 0 populated rubbers must fail validation so cooldown
    # backoff retries it instead of permanently settling an empty shell.
    schedule_points = (key.schedule_team1_points or 0) + (
        key.schedule_team2_points or 0
    )
    result_points = (scores.get("team_a_score") or 0) + (
        scores.get("team_b_score") or 0
    )
    if populated_rubbers == 0 and (schedule_points > 0 or result_points > 0):
        problems.append(
            f"tie reports points (schedule={schedule_points}, "
            f"result={result_points}) with 0 populated rubbers"
        )

    return Checked(
        populated_rubbers,
        error=rows_error(problems),
        facts=scores,
    )


MATCH_RESULTS = Endpoint[MatchKey, MlttClient](
    name="mltt_match_result",
    endpoint=ENDPOINT_MLTT_MATCH_RESULT,
    unit="match",
    found_label="rubbers",
    fetch=lambda client, key: client.fetch_match_result(
        key.match_id, key.team1_id, key.team2_id
    ),
    check=check_payload,
    raw_table="ingest_mltt.matches_raw",
    entity_key=lambda key: key.match_id,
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
    """Console entry point used by ``tt-mltt-matches-collect``."""
    return collector_main(
        MATCH_RESULTS,
        argv,
        description=(
            "Fetch pending MLTT team tie box scores and rosters into "
            "ingest_mltt.matches_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit discovered MLTT season numbers to collect (e.g. 2 3), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=MlttClient,
        land_chunk=land_matches_chunk,
        ingest_schema="ingest_mltt",
        ids_type=parse_positive_season_arg,
        concurrency=lambda settings: settings.mltt_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
