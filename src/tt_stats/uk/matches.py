"""Collect British League Premier tie match cards into ``ingest_uk.matches_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from tt_stats.core.clients.uk_api import UkClient, UkCompetitionGroup
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_UK_MATCH_CARD
from tt_stats.uk.discover import check_known_seasons, parse_uk_season_arg
from tt_stats.uk.divisions import _validate_optional_limit
from tt_stats.uk.land import MatchKey, count_match_card_sets, land_matches_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Score updates and grace windows first, then stale catch-ups, then new ties.
_PENDING_MATCHES_SQL = """
SELECT
    p.match_id,
    p.division_id,
    p.competition_id,
    p.competition_group,
    p.season,
    p.season_start_year,
    p.division_home_score,
    p.division_away_score,
    p.division_updated_at,
    p.reason
FROM ingest_uk.matches_pending AS p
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
WITH raw_ties AS (
    SELECT
        m.item_ordinal,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(m.value ->> 'id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(m.value ->> 'id')) > 9 THEN NULL
            ELSE btrim(m.value ->> 'id')::integer
        END AS match_id,
        dm.division_id,
        dm.competition_id,
        dm.competition_group,
        dm.season,
        dm.season_start_year,
        dm.fetched_at AS division_fetched_at,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'home') IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'home' -> 'teamId'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'home' ->> 'teamId') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(m.value -> 'home' ->> 'teamId')) > 9 THEN NULL
            ELSE btrim(m.value -> 'home' ->> 'teamId')::integer
        END AS home_team_id,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'away') IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'away' -> 'teamId'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'away' ->> 'teamId') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(m.value -> 'away' ->> 'teamId')) > 9 THEN NULL
            ELSE btrim(m.value -> 'away' ->> 'teamId')::integer
        END AS away_team_id,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'home') IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'home' -> 'score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'home' ->> 'score') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(m.value -> 'home' ->> 'score')) > 9 THEN NULL
            ELSE btrim(m.value -> 'home' ->> 'score')::integer
        END AS division_home_score,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'away') IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(m.value -> 'away' -> 'score'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(m.value -> 'away' ->> 'score') !~ '^[0-9]+$' THEN NULL
            WHEN length(btrim(m.value -> 'away' ->> 'score')) > 9 THEN NULL
            ELSE btrim(m.value -> 'away' ->> 'score')::integer
        END AS division_away_score,
        CASE
            WHEN jsonb_typeof(m.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(m.value -> 'updated') IS DISTINCT FROM 'string' THEN NULL
            ELSE NULLIF(btrim(m.value ->> 'updated'), '')
        END AS division_updated_at
    FROM ingest_uk.division_matches_raw AS dm
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(dm.payload -> 'results') = 'object'
                AND jsonb_typeof(dm.payload -> 'results' -> 'matches') = 'array'
                THEN dm.payload -> 'results' -> 'matches'
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS m (value, item_ordinal)
    WHERE dm.season = ANY(%(seasons)s::text[])
)
SELECT DISTINCT ON (rt.match_id)
    rt.match_id,
    rt.division_id,
    rt.competition_id,
    rt.competition_group,
    rt.season,
    rt.season_start_year,
    rt.division_home_score,
    rt.division_away_score,
    rt.division_updated_at
FROM raw_ties AS rt
WHERE rt.match_id IS NOT NULL
  AND rt.home_team_id IS NOT NULL
  AND rt.away_team_id IS NOT NULL
ORDER BY
    rt.match_id,
    rt.division_fetched_at DESC,
    rt.division_id DESC,
    rt.item_ordinal ASC;
"""


def _row_to_match_key(row: dict[str, Any]) -> MatchKey:
    return MatchKey(
        match_id=int(row["match_id"]),
        division_id=int(row["division_id"]),
        competition_id=int(row["competition_id"]),
        competition_group=cast(UkCompetitionGroup, str(row["competition_group"])),
        season=str(row["season"]),
        season_start_year=int(row["season_start_year"]),
        division_home_score=(
            int(row["division_home_score"])
            if row["division_home_score"] is not None
            else None
        ),
        division_away_score=(
            int(row["division_away_score"])
            if row["division_away_score"] is not None
            else None
        ),
        division_updated_at=(
            str(row["division_updated_at"])
            if row["division_updated_at"] is not None
            else None
        ),
    )


def pending_matches(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[MatchKey, str]]:
    """Return ``(MatchKey, reason)`` pairs pending match-card collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_MATCHES_SQL).fetchall()
    queue = [(_row_to_match_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(key: MatchKey, payload: object) -> Checked:
    """Validate one UK ``/matches/{id}/card`` JSON object for ``key``."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected a JSON object for match card, got {type(payload).__name__}"
        )

    problems: list[str] = []
    match_obj = payload.get("match")
    if not isinstance(match_obj, dict):
        problems.append("missing or non-object 'match'")
        is_forfeit_or_abandoned = False
    else:
        raw_id = match_obj.get("id")
        if isinstance(raw_id, bool) or raw_id != key.match_id:
            problems.append(
                f"match.id {raw_id!r} does not match requested {key.match_id}"
            )
        is_forfeit_or_abandoned = bool(
            match_obj.get("forfeit") or match_obj.get("abandoned")
        )

    sets = payload.get("sets")
    if not isinstance(sets, list):
        problems.append("missing or non-list 'sets'")
    else:
        for idx, item in enumerate(sets):
            if not isinstance(item, dict):
                problems.append(f"sets[{idx}] is not an object")

    players = payload.get("players")
    if not isinstance(players, list):
        problems.append("missing or non-list 'players'")
    else:
        for idx, item in enumerate(players):
            if not isinstance(item, dict):
                problems.append(f"players[{idx}] is not an object")

    set_count = count_match_card_sets(payload)
    summary_score_sum = (key.division_home_score or 0) + (key.division_away_score or 0)
    if set_count == 0 and summary_score_sum > 0 and not is_forfeit_or_abandoned:
        problems.append(
            f"scored tie (home={key.division_home_score}, "
            f"away={key.division_away_score}) returned 0 sets"
        )

    return Checked(
        set_count,
        error=rows_error(problems),
        facts={
            "sets": set_count,
            "players": len(players) if isinstance(players, list) else 0,
        },
    )


MATCH_CARDS = Endpoint[MatchKey, UkClient](
    name="uk_match_card",
    endpoint=ENDPOINT_UK_MATCH_CARD,
    unit="match",
    found_label="rubbers",
    fetch=lambda client, key: client.fetch_match_card(key.match_id),
    check=check_payload,
    raw_table="ingest_uk.matches_raw",
    entity_key=lambda key: str(key.match_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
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
    """Console entry point used by ``tt-uk-matches-collect``."""
    return collector_main(
        MATCH_CARDS,
        argv,
        description=(
            "Fetch pending British League Premier team tie match cards into "
            "ingest_uk.matches_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit discovered UK season slugs to collect (e.g. 2025-2026), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UkClient,
        land_chunk=land_matches_chunk,
        ingest_schema="ingest_uk",
        ids_type=parse_uk_season_arg,
        concurrency=lambda settings: settings.uk_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
