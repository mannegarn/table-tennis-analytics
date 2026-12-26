"""Collect KTTP athlete profiles (``bo_table=player``) into ``kttp_players_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from tt_stats.core.clients.korea_api import KttpClient
from tt_stats.core.clients.korea_routes import KoreaGender, validate_kttp_positive_id
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_KOREA_KTTP_PLAYER
from tt_stats.korea.discover import parse_positive_int_arg, validate_optional_limit
from tt_stats.korea.land import (
    KttpPlayerKey,
    count_kttp_player_profile,
    land_kttp_players_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_KTTP_PLAYERS_SQL = """
SELECT
    p.wr_id,
    p.team_id,
    p.gender,
    p.reason
FROM ingest_korea.kttp_players_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'new' THEN 0
        WHEN 'empty_retry' THEN 1
        ELSE 2
    END,
    p.latest_snapshot_year DESC,
    p.wr_id ASC;
"""

_EXPLICIT_KTTP_PLAYERS_SQL = """
WITH roster_players AS (
    SELECT
        CASE
            WHEN jsonb_typeof(p.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(p.value -> 'wr_id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(p.value ->> 'wr_id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(p.value ->> 'wr_id')::integer
        END AS wr_id,
        tr.team_id,
        tr.gender,
        tr.snapshot_year,
        tr.fetched_at
    FROM ingest_korea.kttp_team_rosters_raw AS tr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(tr.payload -> 'players') = 'array'
                THEN tr.payload -> 'players'
            ELSE '[]'::jsonb
        END
    ) AS p (value)
)
SELECT DISTINCT ON (rp.wr_id)
    rp.wr_id,
    rp.team_id,
    rp.gender
FROM roster_players AS rp
WHERE rp.wr_id = ANY(%(player_ids)s::integer[])
ORDER BY
    rp.wr_id ASC,
    rp.snapshot_year DESC,
    rp.fetched_at DESC,
    rp.team_id DESC;
"""


def pending_kttp_players(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[KttpPlayerKey, str]]:
    """Return ``(KttpPlayerKey, reason)`` pairs pending KTTP profile fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_KTTP_PLAYERS_SQL).fetchall()
    queue = [
        (
            KttpPlayerKey(
                wr_id=int(row["wr_id"]),
                team_id=int(row["team_id"]),
                gender=cast(KoreaGender, str(row["gender"])),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: KttpPlayerKey, payload: object) -> Checked:
    """Validate one parsed KTTP athlete profile (never logging exact DOB)."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for KTTP player wr_id={key.wr_id}, "
            f"got {type(payload).__name__}"
        )
    raw_id = payload.get("wr_id")
    if isinstance(raw_id, bool) or raw_id != key.wr_id:
        raise PayloadShapeError(
            f"KTTP player wr_id {raw_id!r} != requested {key.wr_id}"
        )

    count = count_kttp_player_profile(payload)
    return Checked(
        received_count=count,
        facts={
            "has_dob": bool(payload.get("dob")),
            "has_height": payload.get("height_cm") is not None,
        },
    )


KTTP_PLAYERS = Endpoint[KttpPlayerKey, KttpClient](
    name="korea_kttp_players",
    endpoint=ENDPOINT_KOREA_KTTP_PLAYER,
    unit="player",
    found_label="profiles",
    fetch=lambda client, key: client.fetch_player_detail(
        team_id=key.team_id,
        wr_id=key.wr_id,
        gender=key.gender,
    ),
    check=check_payload,
    raw_table="ingest_korea.kttp_players_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    settings: Settings,
    player_ids: list[int] | None,
) -> Sequence[tuple[KttpPlayerKey, str | None]]:
    if player_ids is None:
        if not settings.korea_include_kttp:
            return []
        return pending_kttp_players(connection)
    requested = list(
        dict.fromkeys(
            validate_kttp_positive_id(pid, name="player_ids") for pid in player_ids
        )
    )
    rows = connection.execute(
        _EXPLICIT_KTTP_PLAYERS_SQL,
        {"player_ids": requested},
    ).fetchall()
    by_id = {
        int(row["wr_id"]): KttpPlayerKey(
            wr_id=int(row["wr_id"]),
            team_id=int(row["team_id"]),
            gender=cast(KoreaGender, str(row["gender"])),
        )
        for row in rows
    }
    unknown = [pid for pid in requested if pid not in by_id]
    if unknown:
        raise ValueError(
            f"Unknown KTTP wr_id(s) not in ingest_korea.kttp_team_rosters_raw: "
            f"{unknown}; run tt-korea-discover first"
        )
    return [(by_id[pid], None) for pid in requested]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-korea-kttp-players-collect``."""
    return collector_main(
        KTTP_PLAYERS,
        argv,
        description=(
            "Fetch pending KTTP athlete profiles (bo_table=player) into "
            "ingest_korea.kttp_players_raw."
        ),
        ids_flag="--player-ids",
        ids_help=(
            "Explicit KTTP player wr_id integers to collect, bypassing the "
            "pending view."
        ),
        queue=_queue,
        client_factory=KttpClient,
        land_chunk=land_kttp_players_chunk,
        ingest_schema="ingest_korea",
        ids_type=parse_positive_int_arg,
        concurrency=lambda settings: settings.korea_kttp_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
