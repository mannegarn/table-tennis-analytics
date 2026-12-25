"""Collect ``ttstat.se`` player bio profiles into ``ttstat_players_raw``."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiResponse
from tt_stats.core.clients.sweden_api import SwedenClient
from tt_stats.core.clients.sweden_routes import validate_sweden_positive_id
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_SWEDEN_TTSTAT_PLAYER
from tt_stats.sweden.land import land_ttstat_players_chunk
from tt_stats.sweden.parse_ttstat import parse_ttstat_player_html

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_PLAYERS_SQL = """
SELECT
    p.player_id,
    p.reason
FROM ingest_sweden.ttstat_players_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'new' THEN 0
        WHEN 'empty_retry' THEN 1
        ELSE 2
    END,
    p.player_id ASC;
"""


def _positive_int_arg(raw: str) -> int:
    try:
        return validate_sweden_positive_id(raw, name="player_id")
    except ValueError as exc:
        raise ValueError(f"invalid player_id: {raw!r}") from exc


def pending_players(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[int, str]]:
    """Return ``(player_id, reason)`` pairs pending profile collection."""
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    rows = connection.execute(_PENDING_PLAYERS_SQL).fetchall()
    queue = [(int(r["player_id"]), str(r["reason"])) for r in rows]
    return queue[:limit]


async def fetch_player_profile(
    client: SwedenClient,
    player_id: int,
) -> ApiResponse:
    """Fetch and parse one ``/players/{player_id}`` overview page."""
    response = await client.fetch_ttstat_player(player_id)
    profile = parse_ttstat_player_html(str(response.data), player_id=player_id)
    payload = profile.to_dict()
    wire = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return ApiResponse(status_code=response.status_code, content=wire, data=payload)


def check_payload(player_id: int, payload: object) -> Checked:
    """Validate one parsed ``ttstat.se`` player bio profile."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"Expected dict profile for player {player_id}, "
            f"got {type(payload).__name__}"
        )
    if payload.get("player_id") != player_id:
        raise PayloadShapeError(
            f"player_id mismatch: expected {player_id}, "
            f"got {payload.get('player_id')!r}"
        )
    full_name = payload.get("full_name")
    if not isinstance(full_name, str) or not full_name.strip():
        raise PayloadShapeError(f"Missing full_name for player {player_id}")
    return Checked(received_count=1)


ENDPOINT = Endpoint[int, SwedenClient](
    name="sweden_ttstat_players",
    endpoint=ENDPOINT_SWEDEN_TTSTAT_PLAYER,
    unit="player",
    found_label="profiles",
    fetch=fetch_player_profile,
    check=check_payload,
    raw_table="ingest_sweden.ttstat_players_raw",
    entity_key=str,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    player_ids: list[int] | None,
) -> Sequence[tuple[int, str | None]]:
    if player_ids is None:
        return pending_players(connection)
    return [(pid, None) for pid in dict.fromkeys(player_ids)]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-sweden-players-collect``."""
    return collector_main(
        ENDPOINT,
        argv,
        description="Collect Pingisligan player profiles from ttstat.se.",
        ids_flag="--player-ids",
        ids_help="Explicit ttstat.se player IDs to collect.",
        queue=_queue,
        client_factory=SwedenClient,
        land_chunk=land_ttstat_players_chunk,
        ingest_schema="ingest_sweden",
        ids_type=_positive_int_arg,
        concurrency=lambda s: s.sweden_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
