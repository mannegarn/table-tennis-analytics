"""Collect PLNT Premier/Super League results into ``ingest_russia.plnt_results_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.russia_api import RussiaClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_RUSSIA_PLNT_RESULTS
from tt_stats.russia.discover import parse_season_arg
from tt_stats.russia.land import (
    PlntKey,
    count_plnt_results_items,
    land_plnt_results_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_PLNT_SQL = """
SELECT
    p.season_id,
    p.league_id,
    p.sex_id,
    p.reason
FROM ingest_russia.plnt_results_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'current_season_stale' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.season_start_year DESC,
    p.league_id ASC,
    p.sex_id ASC;
"""

_EXPLICIT_PLNT_SQL = """
SELECT
    t.season_id,
    t.league_id,
    t.sex_id,
    t.season_name
FROM ingest_russia.plnt_targets AS t
WHERE t.is_active
  AND (
      t.season_name = ANY(%(seasons)s::text[])
      OR t.season_id::text = ANY(%(seasons)s::text[])
  )
ORDER BY t.season_start_year DESC, t.league_id ASC, t.sex_id ASC;
"""


def validate_optional_limit(limit: int | None) -> int | None:
    """Validate an optional positive integer queue limit."""
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def pending_plnt_results(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[PlntKey, str]]:
    """Return ``(PlntKey, reason)`` pairs pending PLNT ``results/get`` fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_PLNT_SQL).fetchall()
    queue = [
        (
            PlntKey(
                season_id=int(row["season_id"]),
                league_id=int(row["league_id"]),
                sex_id=int(row["sex_id"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: PlntKey, payload: object) -> Checked:
    """Validate one PLNT ``results/get`` JSON payload (guarding PHP empty ``[]``)."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for PLNT {key.entity_key}, "
            f"got {type(payload).__name__}"
        )
    results = payload.get("results")
    if results == []:
        return Checked(received_count=0, facts={"days": 0})
    if not isinstance(results, dict):
        raise PayloadShapeError(
            f"expected dict or empty list in PLNT results for {key.entity_key}, "
            f"got {type(results).__name__}"
        )

    problems: list[str] = []
    for date_label, ties in results.items():
        if not isinstance(ties, list):
            problems.append(f"results[{date_label!r}] is not a list")
            continue
        for idx, tie in enumerate(ties):
            if not isinstance(tie, dict):
                problems.append(f"results[{date_label!r}][{idx}] is not an object")
                continue
            games = tie.get("games")
            if games is not None and not isinstance(games, list):
                problems.append(f"results[{date_label!r}][{idx}].games is not a list")

    count = count_plnt_results_items(payload)
    return Checked(
        received_count=count,
        error=rows_error(problems),
        facts={"days": len(results)},
    )


PLNT_RESULTS = Endpoint[PlntKey, RussiaClient](
    name="russia_plnt_results",
    endpoint=ENDPOINT_RUSSIA_PLNT_RESULTS,
    unit="slice",
    found_label="rubbers",
    fetch=lambda client, key: client.fetch_plnt_results(
        key.season_id, key.league_id, key.sex_id
    ),
    check=check_payload,
    raw_table="ingest_russia.plnt_results_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[PlntKey, str | None]]:
    if seasons is None:
        return pending_plnt_results(connection)
    deduped = list(dict.fromkeys(seasons))
    rows = connection.execute(_EXPLICIT_PLNT_SQL, {"seasons": deduped}).fetchall()
    matched_tokens: set[str] = set()
    for row in rows:
        matched_tokens.add(str(row["season_name"]))
        matched_tokens.add(str(row["season_id"]))
    missing = [season for season in deduped if season not in matched_tokens]
    if missing:
        raise ValueError(
            f"Unknown or inactive PLNT season(s) in ingest_russia.plnt_targets: "
            f"{missing}; run tt-russia-discover first"
        )
    return [
        (
            PlntKey(
                season_id=int(row["season_id"]),
                league_id=int(row["league_id"]),
                sex_id=int(row["sex_id"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-russia-plnt-collect``."""
    return collector_main(
        PLNT_RESULTS,
        argv,
        description=(
            "Fetch pending PLNT Premier & Super League results from "
            "plnt.ttfr.ru into ingest_russia.plnt_results_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit PLNT seasons (e.g. 2025-2026 or 34) to collect, "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=RussiaClient,
        land_chunk=land_plnt_results_chunk,
        ingest_schema="ingest_russia",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.russia_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
