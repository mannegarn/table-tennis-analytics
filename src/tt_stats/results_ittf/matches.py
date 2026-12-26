"""Collect daily match JSON payloads into ``ingest_results_ittf.day_matches_raw``."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.results_ittf_api import ResultsIttfClient
from tt_stats.core.clients.results_ittf_routes import validate_champ_code
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_RESULTS_ITTF_DAY_MATCHES
from tt_stats.results_ittf.land import DayMatchesKey, land_day_matches_chunk

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Active grace-window days first, then stale catch-ups, then new events (newest first).
_PENDING_DAYS_SQL = """
SELECT
    p.champ_code,
    p.match_date,
    p.reason
FROM ingest_results_ittf.day_matches_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        ELSE 2
    END,
    p.match_date DESC,
    p.champ_code ASC;
"""

_KNOWN_CHAMPS_SQL = """
SELECT champ_code
FROM ingest_results_ittf.event_targets
WHERE champ_code = ANY(%(champ_codes)s::text[])
  AND upstream_source = 'results_ittf'
  AND is_active;
"""

_EXPLICIT_CHAMP_DAYS_SQL = """
SELECT DISTINCT
    et.champ_code,
    btrim(d.value)::date AS match_date
FROM ingest_results_ittf.event_targets AS et
CROSS JOIN LATERAL jsonb_array_elements_text(et.champ_dates) AS d (value)
WHERE et.champ_code = ANY(%(champ_codes)s::text[])
  AND et.upstream_source = 'results_ittf'
  AND et.is_active
  AND btrim(d.value) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
ORDER BY et.champ_code ASC, match_date ASC;
"""


def pending_days(
    connection: Connection[Any],
    *,
    limit: int | None = None,
) -> list[tuple[DayMatchesKey, str]]:
    """Return ``(DayMatchesKey, reason)`` pairs pending day-match collection."""
    rows = connection.execute(_PENDING_DAYS_SQL).fetchall()
    queue = [
        (
            DayMatchesKey(
                champ_code=str(row["champ_code"]),
                match_date=row["match_date"]
                if isinstance(row["match_date"], date)
                else date.fromisoformat(str(row["match_date"])),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: DayMatchesKey, payload: object) -> Checked:
    """Validate one Bornan ``match/d{date}.json`` array for ``key``."""
    _ = key
    rows = object_rows(payload, what="day match rows")
    problems: list[str] = []
    team_ties = 0
    sub_matches = 0

    for idx, row in enumerate(rows):
        match_key = row.get("Key")
        if not isinstance(match_key, str) or not match_key.strip():
            problems.append(f"row {idx} missing non-empty 'Key': {match_key!r}")

        status = row.get("Status")
        if isinstance(status, bool) or not isinstance(status, int):
            problems.append(f"row {idx} invalid integer 'Status': {status!r}")

        if row.get("IsTeam") is True:
            team_ties += 1
            subs = row.get("SubMatches")
            if subs is not None:
                if not isinstance(subs, list):
                    problems.append(
                        f"row {idx} 'SubMatches' is not a list: {type(subs).__name__}"
                    )
                else:
                    sub_matches += len(subs)
                    for s_idx, sub in enumerate(subs):
                        if not isinstance(sub, dict):
                            problems.append(
                                f"row {idx} SubMatches[{s_idx}] is not an object"
                            )

    return Checked(
        len(rows),
        error=rows_error(problems),
        facts={"team_ties": team_ties, "sub_matches": sub_matches},
    )


DAY_MATCHES = Endpoint[DayMatchesKey, ResultsIttfClient](
    name="results_ittf_day_matches",
    endpoint=ENDPOINT_RESULTS_ITTF_DAY_MATCHES,
    unit="event-day",
    found_label="matches",
    fetch=lambda client, key: client.fetch_day_matches(key.champ_code, key.match_date),
    check=check_payload,
    raw_table="ingest_results_ittf.day_matches_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    champ_codes: list[str] | None,
) -> Sequence[tuple[DayMatchesKey, str | None]]:
    if champ_codes is None:
        return pending_days(connection)

    deduped = list(dict.fromkeys(validate_champ_code(c) for c in champ_codes))
    known_rows = connection.execute(
        _KNOWN_CHAMPS_SQL,
        {"champ_codes": deduped},
    ).fetchall()
    known = {str(row["champ_code"]) for row in known_rows}
    unknown = [code for code in deduped if code not in known]
    if unknown:
        raise ValueError(
            f"Unknown results.ittf.com champ_code(s) not in event_targets: {unknown}; "
            "run tt-results-ittf-discover first"
        )
    day_rows = connection.execute(
        _EXPLICIT_CHAMP_DAYS_SQL,
        {"champ_codes": deduped},
    ).fetchall()
    return [
        (
            DayMatchesKey(
                champ_code=str(row["champ_code"]),
                match_date=row["match_date"]
                if isinstance(row["match_date"], date)
                else date.fromisoformat(str(row["match_date"])),
            ),
            None,
        )
        for row in day_rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-results-ittf-matches-collect``."""
    return collector_main(
        DAY_MATCHES,
        argv,
        description=(
            "Collect pending results.ittf.com daily match JSON files into "
            "ingest_results_ittf.day_matches_raw."
        ),
        ids_flag="--champ-codes",
        ids_help=(
            "Explicit discovered Bornan champ_codes to fetch, bypassing the "
            "pending view (e.g. TTE3471 TTE2994)."
        ),
        queue=_queue,
        client_factory=ResultsIttfClient,
        land_chunk=land_day_matches_chunk,
        ingest_schema="ingest_results_ittf",
        ids_type=validate_champ_code,
        concurrency=lambda settings: settings.results_ittf_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
