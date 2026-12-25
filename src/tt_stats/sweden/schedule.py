"""Collect full-season Pingisligan tie schedules from ``ttstat.se``."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

from tt_stats.core.clients.http import ApiError, ApiResponse
from tt_stats.core.clients.sweden_api import (
    SwedenClient,
    SwedenGenderScope,
    SwedenPingisliganPhase,
)
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_SWEDEN_TTSTAT_SEASON
from tt_stats.sweden.discover import check_known_seasons, parse_sweden_season_arg
from tt_stats.sweden.land import TtstatSeasonKey, land_ttstat_schedules_chunk
from tt_stats.sweden.parse_ttstat import TtstatSeasonPage, parse_ttstat_season_page_html

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_SCHEDULES_SQL = """
SELECT
    p.season_id,
    p.season,
    p.season_start_year,
    p.gender_scope,
    p.phase,
    p.event_label,
    p.part_label,
    p.expected_ties_count,
    p.reason
FROM ingest_sweden.ttstat_schedules_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_season' THEN 0
        WHEN 'incomplete_pages' THEN 1
        ELSE 2
    END,
    p.season_start_year DESC,
    p.gender_scope ASC,
    p.season_id ASC;
"""

_EXPLICIT_SCHEDULES_SQL = """
SELECT
    st.season_id,
    st.season,
    st.season_start_year,
    st.gender_scope,
    st.phase,
    st.event_label,
    st.part_label,
    st.expected_ties_count
FROM ingest_sweden.ttstat_season_targets AS st
WHERE st.season = ANY(%(seasons)s::text[])
ORDER BY st.season_start_year DESC, st.gender_scope ASC, st.season_id ASC;
"""

# Max probe requests per season when locating pages 2..N of an interleaved
# season. Typical seasons need 2 to 5 requests; heavily interleaved seasons
# (e.g. 2023/24 Women) need ~8 to 15.
_MAX_PAGE_PROBES = 60


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def _row_to_key(row: dict[str, Any]) -> TtstatSeasonKey:
    exp = row.get("expected_ties_count")
    return TtstatSeasonKey(
        season_id=int(row["season_id"]),
        season=str(row["season"]),
        season_start_year=int(row["season_start_year"]),
        gender_scope=cast(SwedenGenderScope, str(row["gender_scope"])),
        phase=cast(SwedenPingisliganPhase, str(row["phase"])),
        event_label=str(row["event_label"]),
        part_label=str(row["part_label"]),
        expected_ties_count=int(exp) if exp is not None else None,
    )


def pending_schedules(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[TtstatSeasonKey, str]]:
    """Return ``(TtstatSeasonKey, reason)`` pairs pending schedule collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_SCHEDULES_SQL).fetchall()
    queue = [(_row_to_key(r), str(r["reason"])) for r in rows]
    return queue[:validated_limit]


def _page_signature(page: TtstatSeasonPage) -> tuple[str, str, str]:
    return (
        page.season_label.strip(),
        page.event_label.strip().lower(),
        page.part_label.strip().lower(),
    )


async def fetch_full_season_schedule(
    client: SwedenClient,
    key: TtstatSeasonKey,
) -> ApiResponse:
    """Fetch all pages ``1..N`` of a ``ttstat.se`` season into one JSON payload.

    ``ttstat.se`` paginates ``/seasons/{id}/team-matches`` at 20 ties per page
    with no URL page parameter, while ``/team-matches/{tie_id}`` renders the
    exact page containing ``tie_id`` (using the unified ``Visa alla`` filter).
    Probing outward from the current page bounds—jumping over sibling-division
    pages and inspecting internal ID gaps when seasons are interleaved—finds
    every page ``1..N`` deterministically, verified by ``Sida k av N``.
    """
    resp1 = await client.fetch_ttstat_season_matches(key.season_id)
    page1 = parse_ttstat_season_page_html(str(resp1.data))
    sig = _page_signature(page1)

    pages_by_num: dict[int, TtstatSeasonPage] = {page1.current_page: page1}
    total_pages = page1.total_pages
    ties_by_id: dict[int, dict[str, Any]] = {t.tie_id: t.to_dict() for t in page1.ties}

    if total_pages > 1 and page1.ties:
        # Enter the ``/team-matches/{tie_id}`` view once so ``total_pages`` and
        # page indices reflect its unified filter consistently (important for
        # ongoing seasons where ``/seasons/{id}`` defaults to Played only).
        anchor_tie_id = min(t.tie_id for t in page1.ties)
        rp0 = await client.fetch_ttstat_team_match(anchor_tie_id)
        pg0 = parse_ttstat_season_page_html(str(rp0.data))
        if _page_signature(pg0) == sig:
            pages_by_num = {pg0.current_page: pg0}
            total_pages = pg0.total_pages
            for t in pg0.ties:
                ties_by_id[t.tie_id] = t.to_dict()

        seen_our_ids: set[int] = set(ties_by_id)
        seen_other_ids: set[int] = set()
        probed_ids: set[int] = {anchor_tie_id}
        probes_used = 0

        # Track IDs of sibling pages we jumped past so we can inspect internal
        # gaps inside interleaved ranges (e.g. 2023/24 Women inside 7065..7147).
        other_ranges: list[tuple[int, int]] = []

        async def _probe(tie_id: int) -> tuple[bool, int | None, int | None]:
            nonlocal probes_used, total_pages
            if tie_id < 1 or tie_id in probed_ids or tie_id in seen_other_ids:
                return False, None, None
            probed_ids.add(tie_id)
            probes_used += 1
            try:
                rp = await client.fetch_ttstat_team_match(tie_id)
                pg = parse_ttstat_season_page_html(str(rp.data))
            except ApiError:
                seen_other_ids.add(tie_id)
                return False, None, None

            pg_ids = [t.tie_id for t in pg.ties]
            lo, hi = (min(pg_ids), max(pg_ids)) if pg_ids else (tie_id, tie_id)
            if _page_signature(pg) == sig:
                pages_by_num[pg.current_page] = pg
                if pg.total_pages > total_pages:
                    total_pages = pg.total_pages
                for t in pg.ties:
                    ties_by_id[t.tie_id] = t.to_dict()
                    seen_our_ids.add(t.tie_id)
                return True, lo, hi

            seen_other_ids.update(pg_ids)
            seen_other_ids.add(tie_id)
            other_ranges.append((lo, hi))
            return False, lo, hi

        # Phase 1: walk outward in BOTH directions from the current ID bounds,
        # jumping cleanly past any sibling-division page we encounter.
        down_cursor = min(seen_our_ids) - 1
        up_cursor = max(seen_our_ids) + 1
        down_misses = 0
        up_misses = 0

        while len(pages_by_num) < total_pages and probes_used < _MAX_PAGE_PROBES:
            progressed = False
            if up_misses < 5:
                matched, lo, hi = await _probe(up_cursor)
                if matched:
                    up_misses = 0
                    progressed = True
                    up_cursor = max(up_cursor + 1, (hi or up_cursor) + 1)
                else:
                    up_misses += 1
                    up_cursor = max(up_cursor + 1, (hi or up_cursor) + 1)

            if len(pages_by_num) >= total_pages or probes_used >= _MAX_PAGE_PROBES:
                break

            if down_misses < 5 and down_cursor >= 1:
                matched, lo, hi = await _probe(down_cursor)
                if matched:
                    down_misses = 0
                    progressed = True
                    down_cursor = min(down_cursor - 1, (lo or down_cursor) - 1)
                else:
                    down_misses += 1
                    down_cursor = min(down_cursor - 1, (lo or down_cursor) - 1)

            if not progressed and up_misses >= 5 and down_misses >= 5:
                break

        # Phase 2: if a page is still missing (interleaved inside a sibling
        # division's ID span), probe unassigned gap IDs inside encountered
        # sibling ranges (stride 5 first, then stride 1).
        if len(pages_by_num) < total_pages and probes_used < _MAX_PAGE_PROBES:
            known_all = seen_our_ids | seen_other_ids
            candidate_gaps: list[int] = []
            for r_lo, r_hi in other_ranges:
                for cand in range(r_hi, r_lo - 1, -1):
                    if cand not in known_all and cand not in probed_ids:
                        candidate_gaps.append(cand)
            # Deduplicate preserving reverse-chronological order.
            unique_gaps = list(dict.fromkeys(candidate_gaps))
            for stride in (5, 1):
                if len(pages_by_num) >= total_pages or probes_used >= _MAX_PAGE_PROBES:
                    break
                for cand in unique_gaps[::stride]:
                    if (
                        len(pages_by_num) >= total_pages
                        or probes_used >= _MAX_PAGE_PROBES
                    ):
                        break
                    if cand in seen_our_ids or cand in seen_other_ids:
                        continue
                    await _probe(cand)

    merged_ties = [ties_by_id[tid] for tid in sorted(ties_by_id)]
    finished_count = sum(1 for t in merged_ties if t["tie_state"] == "Finished")
    walkover_count = sum(1 for t in merged_ties if t["tie_state"] == "Walkover")

    combined = {
        "season_id": key.season_id,
        "season": key.season,
        "season_start_year": key.season_start_year,
        "gender_scope": key.gender_scope,
        "phase": key.phase,
        "event_label": page1.event_label,
        "part_label": page1.part_label,
        "total_pages": total_pages,
        "discovered_pages": len(pages_by_num),
        "expected_ties_count": key.expected_ties_count,
        "finished_count": finished_count,
        "walkover_count": walkover_count,
        "ties": merged_ties,
    }
    wire = json.dumps(
        combined,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return ApiResponse(status_code=resp1.status_code, content=wire, data=combined)


def check_payload(key: TtstatSeasonKey, payload: object) -> Checked:
    """Validate one merged Pingisligan season schedule payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"Expected dict schedule payload for season {key.season_id}, "
            f"got {type(payload).__name__}"
        )
    ties = payload.get("ties")
    if not isinstance(ties, list):
        raise PayloadShapeError(
            f"Missing 'ties' list in schedule payload for season {key.season_id}"
        )
    total_pages = payload.get("total_pages")
    discovered_pages = payload.get("discovered_pages")
    if (
        not isinstance(total_pages, int)
        or not isinstance(discovered_pages, int)
        or discovered_pages < total_pages
    ):
        return Checked(
            received_count=len(ties),
            error=(
                f"Incomplete pagination for season {key.season_id}: "
                f"discovered {discovered_pages} of {total_pages} pages"
            ),
        )
    expected = key.expected_ties_count
    finished = int(payload.get("finished_count", 0))
    walkovers = int(payload.get("walkover_count", 0))
    completed = finished + walkovers
    if expected is not None and completed < expected:
        return Checked(
            received_count=len(ties),
            error=(
                f"Tie count mismatch for season {key.season_id}: "
                f"found {completed} completed ties ({finished} finished, "
                f"{walkovers} walkovers) vs {expected} expected from standings"
            ),
        )
    return Checked(
        received_count=len(ties),
        facts={
            "finished": finished,
            "walkovers": walkovers,
            "pages": f"{discovered_pages}/{total_pages}",
        },
    )


ENDPOINT = Endpoint[TtstatSeasonKey, SwedenClient](
    name="sweden_ttstat_schedule",
    endpoint=ENDPOINT_SWEDEN_TTSTAT_SEASON,
    unit="season",
    found_label="ties",
    fetch=fetch_full_season_schedule,
    check=check_payload,
    raw_table="ingest_sweden.ttstat_schedules_raw",
    entity_key=lambda k: str(k.season_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[TtstatSeasonKey, str | None]]:
    if seasons is None:
        return pending_schedules(connection)
    check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_SCHEDULES_SQL, {"seasons": list(dict.fromkeys(seasons))}
    ).fetchall()
    return [(_row_to_key(r), None) for r in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-sweden-schedule-collect``."""
    return collector_main(
        ENDPOINT,
        argv,
        description="Collect Pingisligan season schedules from ttstat.se.",
        ids_flag="--seasons",
        ids_help="Explicit Pingisligan seasons to re-collect (e.g. 2025-2026).",
        queue=_queue,
        client_factory=SwedenClient,
        land_chunk=land_ttstat_schedules_chunk,
        ingest_schema="ingest_sweden",
        ids_type=parse_sweden_season_arg,
        concurrency=lambda s: s.sweden_max_concurrent_requests,
        default_chunk_size=5,
    )


if __name__ == "__main__":
    raise SystemExit(main())
