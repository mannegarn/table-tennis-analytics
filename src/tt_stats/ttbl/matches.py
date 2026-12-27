"""Collect finished TTBL match payloads into ``ingest_ttbl.matches_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.core.clients.ttbl_routes import validate_ttbl_competition
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_MATCH
from tt_stats.core.logging_config import get_logger
from tt_stats.ttbl.land import MatchKey, land_matches_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

logger = get_logger(__name__)

#: Newest season first, then competition, ascending gameday, and match ID.
_PENDING_MATCHES_SQL = """
SELECT
    p.match_id,
    p.competition,
    p.season,
    p.gameday_index,
    p.match_state,
    p.reason
FROM ingest_ttbl.matches_pending AS p
WHERE (
    %(seasons)s::text[] IS NULL
    OR p.season = ANY(%(seasons)s::text[])
)
  AND (
    %(competition)s::text IS NULL
    OR p.competition = %(competition)s::text
)
ORDER BY
    p.season DESC,
    p.competition ASC,
    p.gameday_index ASC,
    p.match_id ASC;
"""


def pending_matches(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
    competition: str | None = None,
) -> list[tuple[MatchKey, str]]:
    """Return ``(MatchKey, reason)`` pairs pending collection."""
    validated_comp = (
        validate_ttbl_competition(competition) if competition is not None else None
    )
    rows = connection.execute(
        _PENDING_MATCHES_SQL,
        {
            "seasons": list(seasons) if seasons is not None else None,
            "competition": validated_comp,
        },
    ).fetchall()
    queue = [
        (
            MatchKey(
                match_id=str(row["match_id"]),
                season=str(row["season"]),
                gameday_index=int(row["gameday_index"]),
                match_state=str(row["match_state"]),
                competition=str(row["competition"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: MatchKey, payload: object) -> Checked:
    """Validate one ``/api/internal/match/{match_id}`` JSON payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected match JSON object, got {type(payload).__name__}"
        )

    games = object_rows(payload.get("games"), what="rubber rows")

    problems: list[str] = []
    if payload.get("id") != key.match_id:
        problems.append(
            f"match id mismatch: expected {key.match_id!r}, got {payload.get('id')!r}"
        )

    for index, game in enumerate(games):
        game_idx = game.get("index")
        if isinstance(game_idx, bool) or not isinstance(game_idx, int) or game_idx < 1:
            problems.append(f"rubber {index} has invalid 'index': {game_idx!r}")
        game_state = game.get("gameState")
        if not isinstance(game_state, str) or not game_state.strip():
            problems.append(f"rubber {index} missing non-empty 'gameState'")

    if key.match_state == "Finished" and not games:
        # ttbl.de serves some finished ties as empty stubs (2023-2024 play-offs).
        # Still land it: ``tt-ttbl-clicktt-fallback-collect`` fills the rubbers.
        logger.warning(
            "ttbl_match_finished_empty_games",
            extra={
                "match_id": key.match_id,
                "season": key.season,
                "competition": key.competition,
                "gameday_index": key.gameday_index,
            },
        )

    return Checked(len(games), error=rows_error(problems))


MATCHES = Endpoint[MatchKey, TtblClient](
    name="ttbl_matches",
    endpoint=ENDPOINT_TTBL_MATCH,
    unit="match",
    found_label="rubbers",
    fetch=lambda client, key: client.fetch_match(key.match_id),
    check=check_payload,
    raw_table="ingest_ttbl.matches_raw",
    entity_key=lambda key: key.match_id,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[MatchKey, str | None]]:
    return pending_matches(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-matches-collect``."""
    return collector_main(
        MATCHES,
        argv,
        description=(
            "Fetch pending finished TTBL match payloads into ingest_ttbl.matches_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Limit collection to finished matches in these seasons (e.g. 2025-2026)."
        ),
        queue=_queue,
        client_factory=TtblClient,
        land_chunk=land_matches_chunk,
        ingest_schema="ingest_ttbl",
        ids_type=str,
        concurrency=lambda settings: settings.ttbl_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
