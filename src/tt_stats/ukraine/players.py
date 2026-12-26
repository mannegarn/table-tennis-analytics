"""Collect Ukrainian player overviews into ``ingest_ukraine.players_raw``."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.ukraine_api import UkraineClient, extract_ukraine_ittf_id
from tt_stats.core.clients.ukraine_routes import validate_ukraine_player_id
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_UKRAINE_PLAYER_OVERVIEW
from tt_stats.ukraine.land import (
    PlayerKey,
    count_player_overview_items,
    land_players_chunk,
)
from tt_stats.ukraine.tournaments import _validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_PLAYERS_SQL = """
SELECT
    p.player_id,
    p.player_slug,
    p.reason
FROM ingest_ukraine.players_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'new' THEN 0
        WHEN 'slug_updated' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.latest_tournament_date DESC NULLS LAST,
    p.player_id ASC;
"""

_EXPLICIT_PLAYERS_SQL = """
WITH active_tournaments AS (
    SELECT
        tr.tournament_id,
        tr.fetched_at,
        COALESCE(
            CASE
                WHEN (tr.payload ->> 'end') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
                    THEN (left(tr.payload ->> 'end', 10))::date
            END,
            CASE
                WHEN (tr.payload ->> 'start') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
                    THEN (left(tr.payload ->> 'start', 10))::date
            END
        ) AS effective_tournament_date,
        CASE
            WHEN jsonb_typeof(tr.payload -> 'competitors') = 'array'
                THEN tr.payload -> 'competitors'
            ELSE '[]'::jsonb
        END AS competitors
    FROM ingest_ukraine.tournaments_raw AS tr
    INNER JOIN ingest_ukraine.tournament_targets AS tt
        ON tt.tournament_slug = tr.tournament_slug
       AND tt.is_active
),
competitor_players AS (
    SELECT
        at.tournament_id,
        at.effective_tournament_date,
        at.fetched_at,
        NULLIF(btrim(comp.value -> 'player' ->> 'id'), '') AS player_id,
        NULLIF(btrim(comp.value -> 'player' ->> 'slug'), '') AS player_slug
    FROM active_tournaments AS at
    CROSS JOIN LATERAL jsonb_array_elements(at.competitors) AS comp (value)
    WHERE jsonb_typeof(comp.value) = 'object'
      AND jsonb_typeof(comp.value -> 'player') = 'object'

    UNION ALL

    SELECT
        at.tournament_id,
        at.effective_tournament_date,
        at.fetched_at,
        NULLIF(btrim(pl.value ->> 'id'), '') AS player_id,
        NULLIF(btrim(pl.value ->> 'slug'), '') AS player_slug
    FROM active_tournaments AS at
    CROSS JOIN LATERAL jsonb_array_elements(at.competitors) AS comp (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(comp.value) = 'object'
             AND jsonb_typeof(comp.value -> 'players') = 'array'
                THEN comp.value -> 'players'
            ELSE '[]'::jsonb
        END
    ) AS pl (value)
    WHERE jsonb_typeof(pl.value) = 'object'
)
SELECT DISTINCT ON (cp.player_id)
    cp.player_id,
    cp.player_slug
FROM competitor_players AS cp
WHERE cp.player_id = ANY(%(player_ids)s::text[])
  AND cp.player_slug IS NOT NULL
ORDER BY
    cp.player_id,
    cp.effective_tournament_date DESC NULLS LAST,
    cp.fetched_at DESC,
    cp.tournament_id DESC,
    cp.player_slug ASC;
"""


def parse_player_id_arg(raw: str) -> str:
    """Validate one ``--player-ids`` CLI argument."""
    try:
        return validate_ukraine_player_id(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def pending_players(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[PlayerKey, str]]:
    """Return ``(PlayerKey, reason)`` pairs pending player overview collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_PLAYERS_SQL).fetchall()
    queue = [
        (
            PlayerKey(
                player_id=str(row["player_id"]),
                player_slug=str(row["player_slug"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: PlayerKey, payload: object) -> Checked:
    """Validate one ``/en/api/players/{slug}/overview`` JSON payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for Ukraine player {key.player_id}, "
            f"got {type(payload).__name__}"
        )
    raw_slug = payload.get("slug")
    if raw_slug is not None and (
        not isinstance(raw_slug, str) or raw_slug.strip() != key.player_slug
    ):
        raise PayloadShapeError(
            f"player overview slug {raw_slug!r} does not match requested "
            f"{key.player_slug!r}"
        )
    count = count_player_overview_items(payload)
    if count == 0:
        return Checked(
            received_count=0,
            error=f"empty player overview (missing name) for {key.player_slug}",
        )
    ittf_id = extract_ukraine_ittf_id(payload)
    return Checked(
        received_count=count,
        facts={"has_ittf_id": ittf_id is not None},
    )


PLAYERS = Endpoint[PlayerKey, UkraineClient](
    name="ukraine_players",
    endpoint=ENDPOINT_UKRAINE_PLAYER_OVERVIEW,
    unit="player",
    found_label="profiles",
    fetch=lambda client, key: client.fetch_player_overview(key.player_slug),
    check=check_payload,
    raw_table="ingest_ukraine.players_raw",
    entity_key=lambda key: key.player_id,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    player_ids: list[str] | None,
) -> Sequence[tuple[PlayerKey, str | None]]:
    if player_ids is None:
        return pending_players(connection)
    deduped = list(dict.fromkeys(validate_ukraine_player_id(p) for p in player_ids))
    rows = connection.execute(
        _EXPLICIT_PLAYERS_SQL,
        {"player_ids": deduped},
    ).fetchall()
    by_id = {str(r["player_id"]): str(r["player_slug"]) for r in rows}
    unknown = [pid for pid in deduped if pid not in by_id]
    if unknown:
        raise ValueError(
            f"Unknown Ukraine player_id(s) not in active tournaments_raw: {unknown}"
        )
    return [(PlayerKey(player_id=pid, player_slug=by_id[pid]), None) for pid in deduped]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ukraine-players-collect``."""
    return collector_main(
        PLAYERS,
        argv,
        description=(
            "Fetch pending Ukrainian player overview JSON payloads from "
            "ua-tabletennis.com into ingest_ukraine.players_raw."
        ),
        ids_flag="--player-ids",
        ids_help=(
            "Explicit Ukraine player UUIDs to collect, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UkraineClient,
        land_chunk=land_players_chunk,
        ingest_schema="ingest_ukraine",
        ids_type=parse_player_id_arg,
        concurrency=lambda settings: settings.ukraine_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
