"""Collect FNTR global player profiles into ``ingest_russia.fntr_players_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.russia_api import RussiaClient, parse_russia_iso_date
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_RUSSIA_FNTR_PLAYER
from tt_stats.russia.discover import parse_positive_int_arg, validate_positive_id_list
from tt_stats.russia.land import count_fntr_player_profile, land_fntr_players_chunk
from tt_stats.russia.plnt_results import validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_PLAYERS_SQL = """
SELECT
    p.player_id,
    p.reason
FROM ingest_russia.fntr_players_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'new' THEN 0
        WHEN 'empty_retry' THEN 1
        ELSE 2
    END,
    p.latest_activity_date DESC NULLS LAST,
    p.player_id ASC;
"""


def pending_fntr_players(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[int, str]]:
    """Return ``(player_id, reason)`` pairs pending ``/api/fntr/player/{id}`` fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_PLAYERS_SQL).fetchall()
    queue = [(int(row["player_id"]), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(player_id: int, payload: object) -> Checked:
    """Validate one ``/api/fntr/player/{id}`` JSON payload (never logging raw DOB)."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for FNTR player {player_id}, "
            f"got {type(payload).__name__}"
        )
    raw_id = payload.get("id")
    if isinstance(raw_id, bool) or raw_id != player_id:
        raise PayloadShapeError(
            f"FNTR player id {raw_id!r} missing or does not match requested {player_id}"
        )

    count = count_fntr_player_profile(payload)
    if count == 0:
        return Checked(
            received_count=0,
            error=f"empty FNTR player profile (missing name) for {player_id}",
        )

    has_dob = parse_russia_iso_date(payload.get("birthday")) is not None
    has_domestic_region = (
        isinstance(payload.get("region"), str)
        and bool(payload["region"].strip())
        and isinstance(payload.get("federal_district"), str)
        and bool(payload["federal_district"].strip())
    )
    return Checked(
        received_count=count,
        facts={
            "has_dob": has_dob,
            "is_domestic_rus": has_domestic_region,
        },
    )


FNTR_PLAYERS = Endpoint[int, RussiaClient](
    name="russia_fntr_players",
    endpoint=ENDPOINT_RUSSIA_FNTR_PLAYER,
    unit="player",
    found_label="profiles",
    fetch=lambda client, player_id: client.fetch_fntr_player(player_id),
    check=check_payload,
    raw_table="ingest_russia.fntr_players_raw",
    entity_key=str,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    player_ids: list[int] | None,
) -> Sequence[tuple[int, str | None]]:
    if player_ids is None:
        return pending_fntr_players(connection)
    requested = validate_positive_id_list(player_ids, name="player_ids")
    return [(pid, None) for pid in requested]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-russia-fntr-players-collect``."""
    return collector_main(
        FNTR_PLAYERS,
        argv,
        description=(
            "Fetch pending global FNTR player profiles into "
            "ingest_russia.fntr_players_raw."
        ),
        ids_flag="--player-ids",
        ids_help=(
            "Explicit global FNTR player IDs to collect, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=RussiaClient,
        land_chunk=land_fntr_players_chunk,
        ingest_schema="ingest_russia",
        ids_type=parse_positive_int_arg,
        concurrency=lambda settings: settings.russia_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
