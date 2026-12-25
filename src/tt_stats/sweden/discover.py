"""Discover Pingisligan seasons (``ttstat.se``) and Bordtennis-SM (SBTF Stupa)."""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import re
import sys
from collections.abc import Sequence
from typing import Any

from psycopg import Connection

from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.sweden_api import (
    SwedenClient,
    classify_sbtf_sm_category,
    classify_sbtf_sm_event,
    parse_ttstat_pingisligan_season,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.sweden.land import (
    SbtfCategoryTarget,
    SbtfEventTarget,
    TtstatSeasonTarget,
    land_sbtf_discovery_targets,
    land_ttstat_season_targets,
)
from tt_stats.sweden.parse_ttstat import (
    parse_ttstat_medalists_season_ids,
    parse_ttstat_season_page_html,
    parse_ttstat_standings_expected_ties,
    parse_ttstat_team_seasons_html,
)

logger = get_logger(__name__)

# Perennial Pingisligan clubs across Men (Halmstad, Söderhamn, Spårvägen, Eslöv)
# and Women (Eslöv PK/AI, Köping/Åstorp/Spårvägen split groups) whose season
# history links cover every 2021-2022..2026-2027+ regular, split, and playoff ID.
_SEED_CLUB_IDS: tuple[int, ...] = (8, 9, 11, 14, 326, 336, 348, 1277)

# Probe this many consecutive season_ids above the highest club-linked ID so
# newly opened spring split/playoff buckets are picked up automatically even
# before team histories refresh.
_FORWARD_SEASON_PROBE_COUNT = 8

_SEASON_ARG_RE = re.compile(r"^(\d{4})-(\d{4})$")


def parse_sweden_season_arg(raw: str) -> str:
    """Validate a ``YYYY-YYYY`` Pingisligan season CLI argument."""
    value = raw.strip()
    match = _SEASON_ARG_RE.fullmatch(value)
    if match is None or int(match.group(2)) != int(match.group(1)) + 1:
        raise argparse.ArgumentTypeError(
            f"Invalid season {raw!r}; expected YYYY-YYYY (e.g. 2025-2026)"
        )
    return value


def check_known_seasons(
    connection: Connection[Any],
    seasons: Sequence[str],
) -> None:
    """Raise ``ValueError`` if any requested Pingisligan season is not discovered."""
    if not seasons:
        return
    rows = connection.execute(
        """
        SELECT DISTINCT season
        FROM ingest_sweden.ttstat_season_targets
        WHERE season = ANY(%(seasons)s::text[]);
        """,
        {"seasons": list(seasons)},
    ).fetchall()
    known = {str(r["season"]) for r in rows}
    missing = [s for s in seasons if s not in known]
    if missing:
        raise ValueError(
            f"Unknown Sweden Pingisligan season(s): {', '.join(missing)}. "
            "Run tt-sweden-discover first."
        )


def _parse_iso_date(raw: Any, *, field_name: str) -> dt.date:
    if not isinstance(raw, str) or not raw.strip():
        raise ApiPayloadError(f"Missing {field_name} in SBTF Stupa event")
    text = raw.strip()
    try:
        return dt.datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return dt.date.fromisoformat(text[:10])
        except ValueError as exc:
            raise ApiPayloadError(
                f"Invalid {field_name} in SBTF Stupa event: {raw!r}"
            ) from exc


async def discover_ttstat_seasons(
    client: SwedenClient,
    *,
    start_season: int = 2021,
    seasons_filter: set[str] | None = None,
) -> list[TtstatSeasonTarget]:
    """Discover all in-scope Pingisligan season-phase targets on ``ttstat.se``."""
    candidate_ids: set[int] = set()

    for team_id in _SEED_CLUB_IDS:
        resp = await client.fetch_ttstat_team_seasons(team_id)
        for item in parse_ttstat_team_seasons_html(str(resp.data)):
            classified = parse_ttstat_pingisligan_season(
                item.season_label,
                item.event_label,
                item.part_label,
                start_season=start_season,
            )
            if classified is not None:
                candidate_ids.add(item.season_id)

    medalists_resp = await client.fetch_ttstat_medalists()
    medalists_ids = parse_ttstat_medalists_season_ids(str(medalists_resp.data))
    # Only include medalists season IDs near or above our discovered 2021+ floor
    # so we don't fetch decades-old seasons needlessly.
    min_floor = min(candidate_ids) if candidate_ids else 100
    for sid in medalists_ids:
        if sid >= min_floor:
            candidate_ids.add(sid)

    if candidate_ids:
        max_sid = max(candidate_ids)
        for probe_id in range(max_sid + 1, max_sid + 1 + _FORWARD_SEASON_PROBE_COUNT):
            candidate_ids.add(probe_id)

    all_verified: list[tuple[int, str, int, Any, Any, str, str, int | None, bool]] = []
    for sid in sorted(candidate_ids):
        try:
            page_resp = await client.fetch_ttstat_season_matches(sid)
            page = parse_ttstat_season_page_html(str(page_resp.data))
        except ApiError:
            continue

        classified = parse_ttstat_pingisligan_season(
            page.season_label,
            page.event_label,
            page.part_label,
            start_season=start_season,
        )
        if classified is None:
            continue

        season, start_year, gender_scope, phase = classified
        has_unfinished = any(t.tie_state == "Scheduled" for t in page.ties)

        expected_ties: int | None = None
        if phase != "playoffs" and (seasons_filter is None or season in seasons_filter):
            try:
                st_resp = await client.fetch_ttstat_season_standings(sid)
                expected_ties = parse_ttstat_standings_expected_ties(str(st_resp.data))
            except ApiError:
                expected_ties = None

        all_verified.append(
            (
                sid,
                season,
                start_year,
                gender_scope,
                phase,
                page.event_label,
                page.part_label,
                expected_ties,
                has_unfinished,
            )
        )

    if not all_verified:
        return []

    max_year = max(row[2] for row in all_verified)
    return [
        TtstatSeasonTarget(
            season_id=sid,
            season=season,
            season_start_year=start_year,
            gender_scope=gender_scope,
            phase=phase,
            event_label=event_label,
            part_label=part_label,
            is_current_season=(start_year == max_year or has_unfinished),
            expected_ties_count=expected_ties,
        )
        for (
            sid,
            season,
            start_year,
            gender_scope,
            phase,
            event_label,
            part_label,
            expected_ties,
            has_unfinished,
        ) in all_verified
        if seasons_filter is None or season in seasons_filter
    ]


async def discover_sbtf_sm(
    client: SwedenClient,
    *,
    min_year: int = 2021,
) -> tuple[list[SbtfEventTarget], list[SbtfCategoryTarget]]:
    """Discover senior Bordtennis-SM editions and HS/DS categories on Stupa SBTF."""
    raw_events = await client.fetch_all_sbtf_events()
    event_targets: list[SbtfEventTarget] = []
    category_targets: list[SbtfCategoryTarget] = []
    seen_event_ids: set[int] = set()
    seen_cat_ids: set[int] = set()

    for raw_ev in raw_events:
        classified = classify_sbtf_sm_event(raw_ev, min_year=min_year)
        if classified is None:
            continue
        event_year, clean_name = classified
        raw_id = raw_ev.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            raise ApiPayloadError(f"Invalid SBTF event id: {raw_id!r}")
        if raw_id in seen_event_ids:
            continue
        seen_event_ids.add(raw_id)

        start_date = _parse_iso_date(
            raw_ev.get("event_start_date"), field_name="event_start_date"
        )
        end_date = _parse_iso_date(
            raw_ev.get("event_end_date") or raw_ev.get("event_start_date"),
            field_name="event_end_date",
        )
        raw_status = raw_ev.get("event_status")
        event_status = (
            raw_status
            if isinstance(raw_status, int)
            and not isinstance(raw_status, bool)
            and raw_status >= 0
            else 0
        )

        event_targets.append(
            SbtfEventTarget(
                event_id=raw_id,
                event_year=event_year,
                event_name=clean_name,
                start_date=start_date,
                end_date=end_date,
                event_status=event_status,
                raw_event=raw_ev,
            )
        )

        raw_cats = await client.fetch_sbtf_event_categories(raw_id)
        for raw_cat in raw_cats:
            cat_info = classify_sbtf_sm_category(raw_cat)
            if cat_info is None:
                continue
            gender_cat, label, abbr = cat_info
            raw_cid = raw_cat.get("id")
            if (
                isinstance(raw_cid, bool)
                or not isinstance(raw_cid, int)
                or raw_cid <= 0
            ):
                raise ApiPayloadError(f"Invalid SBTF category id: {raw_cid!r}")
            if raw_cid in seen_cat_ids:
                raise ApiPayloadError(f"Duplicate SBTF event_category_id: {raw_cid}")
            seen_cat_ids.add(raw_cid)
            category_targets.append(
                SbtfCategoryTarget(
                    event_category_id=raw_cid,
                    event_id=raw_id,
                    category_name=label,
                    category_abbr=abbr,
                    gender_category=gender_cat,
                    raw_category=raw_cat,
                )
            )

    event_targets.sort(key=lambda e: (e.event_year, e.event_id))
    category_targets.sort(key=lambda c: (c.event_id, c.event_category_id))
    return event_targets, category_targets


async def _run_discover(
    settings: Settings,
    *,
    seasons_filter: set[str] | None,
) -> tuple[list[TtstatSeasonTarget], list[SbtfEventTarget], list[SbtfCategoryTarget]]:
    async with SwedenClient(settings=settings) as client:
        ttstat_targets = await discover_ttstat_seasons(
            client,
            start_season=settings.sweden_start_season,
            seasons_filter=seasons_filter,
        )
        sm_events, sm_cats = await discover_sbtf_sm(
            client,
            min_year=settings.sweden_start_season,
        )
    return ttstat_targets, sm_events, sm_cats


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-sweden-discover``."""
    configure_logging()
    parser = argparse.ArgumentParser(
        description=(
            "Discover Swedish Pingisligan seasons (ttstat.se) and "
            "Bordtennis-SM editions (SBTF Stupa)."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        type=parse_sweden_season_arg,
        default=None,
        help="Optional Pingisligan seasons to filter (e.g. 2025-2026 2026-2027).",
    )
    args = parser.parse_args(argv)
    seasons_filter = set(args.seasons) if args.seasons else None

    try:
        settings = get_settings()
        ttstat_targets, sm_events, sm_cats = asyncio.run(
            _run_discover(settings, seasons_filter=seasons_filter)
        )
        with get_connection(settings=settings) as conn:
            n_seasons = land_ttstat_season_targets(
                conn,
                ttstat_targets,
                preserve_current_flag=(seasons_filter is not None),
            )
            n_events, n_cats = land_sbtf_discovery_targets(conn, sm_events, sm_cats)
    except Exception as exc:
        logger.exception("sweden_discover_failed")
        print(f"Sweden discovery failed: {exc}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {n_seasons:,} Pingisligan {plural(n_seasons, 'season-phase')}, "
        f"{n_events:,} Bordtennis-SM {plural(n_events, 'event')}, and "
        f"{n_cats:,} SM {plural(n_cats, 'category')}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
