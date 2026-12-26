"""Collect FNTR ``stage=final`` game pages into ``fntr_game_pages_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.russia_api import RussiaClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_RUSSIA_FNTR_GAME_PAGE
from tt_stats.russia.discover import check_known_fntr_events, parse_positive_int_arg
from tt_stats.russia.land import (
    FntrGamePageKey,
    count_fntr_game_page_sets,
    land_fntr_game_pages_chunk,
)
from tt_stats.russia.plnt_results import validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_GAME_PAGES_SQL = """
SELECT
    p.game_id,
    p.championship_id,
    p.discipline_id,
    p.stage_id,
    p.reason
FROM ingest_russia.fntr_game_pages_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.effective_end_date DESC NULLS LAST,
    p.championship_id ASC,
    p.discipline_id ASC,
    p.stage_id ASC,
    p.game_id ASC;
"""

# Strictly reads stage_type = 'final' (NEVER 'group'!).
_EXPLICIT_EVENT_GAME_PAGES_SQL = """
WITH final_rounds AS (
    SELECT
        sr.championship_id,
        sr.discipline_id,
        sr.stage_id,
        dt.discipline_kind,
        rnd.value AS round_obj
    FROM ingest_russia.fntr_schedules_raw AS sr
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = sr.championship_id
       AND dt.discipline_id = sr.discipline_id
       AND dt.is_active
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = sr.championship_id
       AND et.is_active
    CROSS JOIN LATERAL jsonb_array_elements(sr.payload) AS elem (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(elem.value) = 'object'
             AND jsonb_typeof(elem.value -> 'table') = 'object'
             AND jsonb_typeof(elem.value -> 'table' -> 'sections') = 'array'
                THEN elem.value -> 'table' -> 'sections'
            ELSE '[]'::jsonb
        END
    ) AS sec (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(sec.value) = 'object'
             AND jsonb_typeof(sec.value -> 'rounds') = 'array'
                THEN sec.value -> 'rounds'
            ELSE '[]'::jsonb
        END
    ) AS rnd (value)
    WHERE sr.stage_type = 'final'
      AND sr.championship_id = ANY(%(event_ids)s::integer[])
      AND jsonb_typeof(rnd.value) = 'object'
),
extracted AS (
    SELECT
        CASE
            WHEN jsonb_typeof(g.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(g.value -> 'id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(g.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(g.value ->> 'id')::integer
        END AS game_id,
        fr.championship_id,
        fr.discipline_id,
        fr.stage_id
    FROM final_rounds AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.round_obj -> 'games') = 'array'
                THEN fr.round_obj -> 'games'
            ELSE '[]'::jsonb
        END
    ) AS g (value)
    WHERE fr.discipline_kind IN ('mens_singles', 'womens_singles')
      AND jsonb_typeof(g.value) = 'object'
      AND COALESCE(g.value -> 'tour_skipped', 'false'::jsonb)
          IS DISTINCT FROM 'true'::jsonb
      AND g.value -> 'player_a_id' IS NOT NULL
      AND g.value -> 'player_a_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'player_a_id', '')) <> ''
      AND g.value -> 'player_b_id' IS NOT NULL
      AND g.value -> 'player_b_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'player_b_id', '')) <> ''
      AND g.value -> 'winner_id' IS NOT NULL
      AND g.value -> 'winner_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'winner_id', '')) <> ''

    UNION ALL

    SELECT
        CASE
            WHEN jsonb_typeof(g.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(g.value -> 'id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(g.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(g.value ->> 'id')::integer
        END AS game_id,
        fr.championship_id,
        fr.discipline_id,
        fr.stage_id
    FROM final_rounds AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.round_obj -> 'series') = 'array'
                THEN fr.round_obj -> 'series'
            ELSE '[]'::jsonb
        END
    ) AS ser (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(ser.value) = 'object'
             AND COALESCE(ser.value -> 'tour_skipped', 'false'::jsonb)
                 IS DISTINCT FROM 'true'::jsonb
             AND translate(
                     lower(btrim(COALESCE(ser.value ->> 'score_a', ''))),
                     'ВПНЯТ',
                     'впнят'
                 ) NOT IN ('в', 'п', 'wo', 'н/я', 'т.п.')
             AND translate(
                     lower(btrim(COALESCE(ser.value ->> 'score_b', ''))),
                     'ВПНЯТ',
                     'впнят'
                 ) NOT IN ('в', 'п', 'wo', 'н/я', 'т.п.')
             AND jsonb_typeof(ser.value -> 'games') = 'array'
                THEN ser.value -> 'games'
            ELSE '[]'::jsonb
        END
    ) AS g (value)
    WHERE fr.discipline_kind IN ('mens_team', 'womens_team')
      AND jsonb_typeof(g.value) = 'object'
      AND NOT (
          btrim(COALESCE(g.value ->> 'score_a', '')) IN ('', '0')
          AND btrim(COALESCE(g.value ->> 'score_b', '')) IN ('', '0')
      )
)
SELECT DISTINCT ON (e.game_id)
    e.game_id,
    e.championship_id,
    e.discipline_id,
    e.stage_id
FROM extracted AS e
WHERE e.game_id IS NOT NULL
ORDER BY e.game_id ASC, e.championship_id DESC, e.discipline_id DESC, e.stage_id DESC;
"""


def pending_fntr_game_pages(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[FntrGamePageKey, str]]:
    """Return ``(FntrGamePageKey, reason)`` pairs pending game-page fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_GAME_PAGES_SQL).fetchall()
    queue = [
        (
            FntrGamePageKey(
                game_id=int(row["game_id"]),
                championship_id=int(row["championship_id"]),
                discipline_id=int(row["discipline_id"]),
                stage_id=int(row["stage_id"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: FntrGamePageKey, payload: object) -> Checked:
    """Validate one ``/api/fntr/v2/game-page/{id}`` JSON payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for FNTR game-page {key.game_id}, "
            f"got {type(payload).__name__}"
        )
    meta = payload.get("meta")
    if not isinstance(meta, dict):
        raise PayloadShapeError(f"missing 'meta' object for game-page {key.game_id}")
    raw_id = meta.get("game_id")
    if isinstance(raw_id, bool) or raw_id != key.game_id:
        raise PayloadShapeError(
            f"game-page meta.game_id {raw_id!r} does not match requested {key.game_id}"
        )
    players = payload.get("players")
    if not isinstance(players, dict):
        raise PayloadShapeError(f"missing 'players' object for game-page {key.game_id}")
    score = payload.get("score")
    if not isinstance(score, dict):
        raise PayloadShapeError(f"missing 'score' object for game-page {key.game_id}")

    sets_count = count_fntr_game_page_sets(payload)
    return Checked(
        received_count=sets_count,
        facts={
            "has_serie": bool(meta.get("has_serie")),
            "online_status": str(meta.get("online_status") or ""),
        },
    )


FNTR_GAME_PAGES = Endpoint[FntrGamePageKey, RussiaClient](
    name="russia_fntr_game_pages",
    endpoint=ENDPOINT_RUSSIA_FNTR_GAME_PAGE,
    unit="game",
    found_label="sets",
    fetch=lambda client, key: client.fetch_fntr_game_page(key.game_id),
    check=check_payload,
    raw_table="ingest_russia.fntr_game_pages_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[FntrGamePageKey, str | None]]:
    if event_ids is None:
        return pending_fntr_game_pages(connection)
    requested = check_known_fntr_events(connection, event_ids)
    rows = connection.execute(
        _EXPLICIT_EVENT_GAME_PAGES_SQL,
        {"event_ids": requested},
    ).fetchall()
    return [
        (
            FntrGamePageKey(
                game_id=int(row["game_id"]),
                championship_id=int(row["championship_id"]),
                discipline_id=int(row["discipline_id"]),
                stage_id=int(row["stage_id"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-russia-fntr-game-pages-collect``."""
    return collector_main(
        FNTR_GAME_PAGES,
        argv,
        description=(
            "Fetch pending stage=final FNTR game pages into "
            "ingest_russia.fntr_game_pages_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit FNTR championship IDs whose stage=final game pages "
            "should be collected, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=RussiaClient,
        land_chunk=land_fntr_game_pages_chunk,
        ingest_schema="ingest_russia",
        ids_type=parse_positive_int_arg,
        concurrency=lambda settings: settings.russia_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
