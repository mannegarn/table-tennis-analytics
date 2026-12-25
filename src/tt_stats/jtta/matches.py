"""Collect All-Japan senior singles match sheets into ``ingest_jtta.matches_raw``."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.jtta_api import JttaClient
from tt_stats.core.clients.jtta_routes import (
    JTTA_SINGLES_CATEGORIES,
    validate_jtta_category,
)
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_JTTA_MATCHES
from tt_stats.jtta.discover import check_known_fiscal_years, parse_fiscal_year_arg
from tt_stats.jtta.land import MatchSheetKey, land_matches_chunk
from tt_stats.jtta.parse import parse_matches_page
from tt_stats.jtta.timetables import _validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_MATCH_CODE_RE = re.compile(r"^(MS|WS)([0-9]{4})$", re.ASCII)

_PENDING_MATCHES_SQL = """
SELECT
    p.fiscal_year,
    p.category,
    GREATEST(p.start_date, p.end_date) AS effective_end_date,
    p.reason
FROM ingest_jtta.matches_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'post_event_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.fiscal_year DESC,
    p.category ASC;
"""

_EXPLICIT_YEAR_EDITIONS_SQL = """
SELECT
    et.fiscal_year,
    GREATEST(et.start_date, et.end_date) AS effective_end_date
FROM ingest_jtta.edition_targets AS et
WHERE et.fiscal_year = ANY(%(years)s::integer[])
ORDER BY et.fiscal_year DESC;
"""


def pending_match_sheets(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[MatchSheetKey, str]]:
    """Return ``(MatchSheetKey, reason)`` pairs pending match-sheet collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_MATCHES_SQL).fetchall()
    queue = [
        (
            MatchSheetKey(
                fiscal_year=int(row["fiscal_year"]),
                category=validate_jtta_category(str(row["category"])),
                effective_end_date=row["effective_end_date"],
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


async def _fetch_match_sheet(
    client: JttaClient,
    key: MatchSheetKey,
) -> ApiResponse:
    """Fetch ``show.cgi`` HTML, parse to JSONB, and keep raw HTTP bytes for hashing."""
    response = await client.fetch_matches(key.fiscal_year, key.category)
    try:
        parsed = parse_matches_page(
            response.data,
            fiscal_year=key.fiscal_year,
            category=key.category,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


def check_payload(key: MatchSheetKey, payload: object) -> Checked:
    """Validate one parsed All-Japan ``show.cgi`` match sheet against ``key``."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed match sheet JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    raw_fy = payload.get("fiscal_year")
    if (
        isinstance(raw_fy, bool)
        or not isinstance(raw_fy, int)
        or raw_fy != key.fiscal_year
    ):
        problems.append(
            f"fiscal_year {raw_fy!r} does not match expected {key.fiscal_year}"
        )
    raw_cat = payload.get("category")
    if raw_cat != key.category:
        problems.append(
            f"category {raw_cat!r} does not match expected {key.category!r}"
        )

    matches = object_rows(payload.get("matches"), what="match sheet matches")

    # A completed/historical edition returning 0 matches must fail validation so
    # cooldown backoff retries it instead of permanently settling an empty shell.
    if (
        len(matches) == 0
        and key.effective_end_date is not None
        and datetime.now(UTC).date() > key.effective_end_date
    ):
        problems.append(
            f"completed edition {key.fiscal_year} {key.category} "
            f"(ended {key.effective_end_date.isoformat()}) returned 0 matches"
        )

    seen_codes: set[str] = set()
    for idx, match in enumerate(matches):
        code = match.get("match_code")
        num = match.get("match_number")
        cat = match.get("category")
        score = match.get("overall_score_raw")
        rnd = match.get("round_label_ja")

        code_match = _MATCH_CODE_RE.fullmatch(code) if isinstance(code, str) else None
        if code_match is None or code_match.group(1) != key.category:
            problems.append(f"match[{idx}] invalid match_code {code!r}")
        else:
            code_str = code_match.group(0)
            if code_str in seen_codes:
                problems.append(f"duplicate match_code {code_str!r}")
            else:
                seen_codes.add(code_str)
            expected_num = int(code_match.group(2))
            if isinstance(num, bool) or not isinstance(num, int) or num != expected_num:
                problems.append(
                    f"match[{idx}] match_number {num!r} disagrees with "
                    f"match_code {code_str!r}"
                )

        if cat != key.category:
            problems.append(
                f"match[{idx}] category {cat!r} disagrees with {key.category!r}"
            )
        if not isinstance(score, str) or not score.strip():
            problems.append(f"match[{idx}] missing overall_score_raw")
        if not isinstance(rnd, str) or not rnd.strip():
            problems.append(f"match[{idx}] missing round_label_ja")
        games = match.get("game_scores_raw")
        if (
            not isinstance(games, list)
            or not games
            or not all(isinstance(g, str) and bool(g.strip()) for g in games)
        ):
            problems.append(
                f"match[{idx}] game_scores_raw must be a non-empty list of strings"
            )

    return Checked(
        len(matches),
        error=rows_error(problems),
    )


MATCH_SHEETS = Endpoint[MatchSheetKey, JttaClient](
    name="jtta_matches",
    endpoint=ENDPOINT_JTTA_MATCHES,
    unit="match sheet",
    found_label="matches",
    fetch=_fetch_match_sheet,
    check=check_payload,
    raw_table="ingest_jtta.matches_raw",
    entity_key=lambda key: f"{key.fiscal_year}:{key.category}",
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    years: list[int] | None,
) -> Sequence[tuple[MatchSheetKey, str | None]]:
    if years is None:
        return pending_match_sheets(connection)
    requested = check_known_fiscal_years(connection, years)
    rows = connection.execute(
        _EXPLICIT_YEAR_EDITIONS_SQL,
        {"years": requested},
    ).fetchall()
    queue: list[tuple[MatchSheetKey, str | None]] = []
    for row in rows:
        fy = int(row["fiscal_year"])
        end_date = row["effective_end_date"]
        for cat in JTTA_SINGLES_CATEGORIES:
            queue.append(
                (
                    MatchSheetKey(
                        fiscal_year=fy,
                        category=cat,
                        effective_end_date=end_date,
                    ),
                    None,
                )
            )
    return queue


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-jtta-matches-collect``."""
    return collector_main(
        MATCH_SHEETS,
        argv,
        description=(
            "Fetch pending All-Japan Championships senior singles (MS/WS) match "
            "sheets into ingest_jtta.matches_raw."
        ),
        ids_flag="--years",
        ids_help=(
            "Explicit discovered JTTA fiscal years to collect (e.g. 2020 2025), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=JttaClient,
        land_chunk=land_matches_chunk,
        ingest_schema="ingest_jtta",
        ids_type=parse_fiscal_year_arg,
        concurrency=lambda settings: settings.jtta_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
