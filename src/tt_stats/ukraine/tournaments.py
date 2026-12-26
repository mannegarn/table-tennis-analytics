"""Collect Ukrainian tournaments into ``ingest_ukraine.tournaments_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.ukraine_api import (
    UkraineClient,
    classify_ukraine_tournament,
)
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.config import get_settings
from tt_stats.core.ingest_runs import ENDPOINT_UKRAINE_TOURNAMENT
from tt_stats.ukraine.discover import check_known_slugs, parse_tournament_slug_arg
from tt_stats.ukraine.land import count_tournament_rubbers, land_tournaments_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_TOURNAMENTS_SQL = """
SELECT
    p.tournament_slug,
    p.reason
FROM ingest_ukraine.tournaments_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'ongoing' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        WHEN 'empty_retry' THEN 3
        ELSE 4
    END,
    p.start_date DESC NULLS LAST,
    p.tournament_slug ASC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def pending_tournaments(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[str, str]]:
    """Return ``(tournament_slug, reason)`` pairs pending tournament fetch."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_TOURNAMENTS_SQL).fetchall()
    queue = [(str(row["tournament_slug"]), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(
    slug: str,
    payload: object,
    *,
    start_year: int | None = None,
) -> Checked:
    """Validate one ``/en/api/tournaments/{slug}`` JSON payload.

    Out-of-scope or pre-``start_year`` tournaments return ``Checked(0,
    facts={"excluded_reason": ...})`` with ``error=None`` so the lander
    deactivates their ``tournament_targets`` row cleanly instead of logging a
    false fetch failure.
    """
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected a JSON object for Ukraine tournament {slug}, "
            f"got {type(payload).__name__}"
        )
    raw_slug = payload.get("slug")
    if not isinstance(raw_slug, str) or raw_slug.strip() != slug:
        raise PayloadShapeError(
            f"tournament slug {raw_slug!r} does not match requested {slug!r}"
        )
    raw_id = payload.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise PayloadShapeError(f"missing tournament id for {slug}")

    resolved_start = (
        get_settings().ukraine_start_year if start_year is None else start_year
    )
    in_scope, reason = classify_ukraine_tournament(payload, start_year=resolved_start)
    if not in_scope:
        return Checked(
            received_count=0,
            facts={"excluded_reason": reason},
        )

    problems: list[str] = []
    stages = payload.get("stages")
    if stages is not None:
        if not isinstance(stages, list):
            problems.append(f"stages must be a list, got {type(stages).__name__}")
        else:
            for si, stage in enumerate(stages):
                if not isinstance(stage, dict):
                    problems.append(f"stages[{si}] is not an object")
                    continue
                draws = stage.get("draws")
                if draws is not None:
                    if not isinstance(draws, list):
                        problems.append(f"stages[{si}].draws is not a list")
                    else:
                        for di, draw in enumerate(draws):
                            if not isinstance(draw, dict):
                                problems.append(
                                    f"stages[{si}].draws[{di}] is not an object"
                                )
                                continue
                            matches = draw.get("matches")
                            if matches is not None and not isinstance(matches, list):
                                problems.append(
                                    f"stages[{si}].draws[{di}].matches is not a list"
                                )
    competitors = payload.get("competitors")
    if competitors is not None and (
        not isinstance(competitors, list)
        or not all(isinstance(c, dict) for c in competitors)
    ):
        problems.append("competitors must be a list of objects")

    rubber_count = count_tournament_rubbers(payload)
    return Checked(
        received_count=rubber_count,
        error=rows_error(problems),
        facts={
            "series_slug": str((payload.get("series") or {}).get("slug") or ""),
            "competitors": len(competitors) if isinstance(competitors, list) else 0,
        },
    )


TOURNAMENTS = Endpoint[str, UkraineClient](
    name="ukraine_tournaments",
    endpoint=ENDPOINT_UKRAINE_TOURNAMENT,
    unit="tournament",
    found_label="rubbers",
    fetch=lambda client, slug: client.fetch_tournament(slug),
    check=check_payload,
    raw_table="ingest_ukraine.tournaments_raw",
    entity_key=str,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    slugs: list[str] | None,
) -> Sequence[tuple[str, str | None]]:
    if slugs is None:
        return pending_tournaments(connection)
    requested = check_known_slugs(connection, slugs)
    return [(slug, None) for slug in requested]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ukraine-tournaments-collect``."""
    return collector_main(
        TOURNAMENTS,
        argv,
        description=(
            "Fetch pending Ukrainian tournament JSON payloads from "
            "ua-tabletennis.com into ingest_ukraine.tournaments_raw."
        ),
        ids_flag="--slugs",
        ids_help=(
            "Explicit discovered Ukraine tournament slugs to collect, "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UkraineClient,
        land_chunk=land_tournaments_chunk,
        ingest_schema="ingest_ukraine",
        ids_type=parse_tournament_slug_arg,
        concurrency=lambda settings: settings.ukraine_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
