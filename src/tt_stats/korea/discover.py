"""Discover KSOC tournaments, KTTP competitions, and KTTP yearly team rosters."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.korea_api import (
    KsocClient,
    KttpClient,
    serialize_korea_json_bytes,
)
from tt_stats.core.clients.korea_routes import (
    KTTP_FIRST_YEAR,
    parse_kttp_competition_key,
    validate_korea_year,
    validate_ksoc_to_cd,
    validate_kttp_positive_id,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.ingest_runs import (
    ENDPOINT_KOREA_KSOC_TOURNAMENTS,
    ENDPOINT_KOREA_KTTP_COMPETITIONS,
    ENDPOINT_KOREA_KTTP_TEAMS,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    RunRecord,
    record_runs,
    safe_record_runs,
)
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.korea.land import (
    KsocEventTarget,
    KttpCompetitionTarget,
    KttpTeamRosterRecord,
    land_discovery_targets,
)
from tt_stats.korea.parse_ksoc import classify_ksoc_tournament

if TYPE_CHECKING:
    from psycopg import Connection

logger = get_logger(__name__)

_KNOWN_KSOC_EVENTS_SQL = """
SELECT to_cd
FROM ingest_korea.ksoc_event_targets
WHERE to_cd = ANY(%(event_ids)s::text[]);
"""


def validate_optional_limit(limit: int | None) -> int | None:
    """Validate an optional positive integer queue limit."""
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def parse_ksoc_to_cd_arg(raw: str) -> str:
    """Parse one KSOC ``to_cd`` CLI argument."""
    try:
        return validate_ksoc_to_cd(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def parse_kttp_comp_key_arg(raw: str) -> str:
    """Parse one pipe-free KTTP ``competition_key`` CLI argument (e.g. ``23-T``)."""
    try:
        num, ctype = parse_kttp_competition_key(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    return f"{num}-{ctype}"


def parse_positive_int_arg(raw: str) -> int:
    """Parse one positive integer CLI argument (rejecting 0 and negatives)."""
    try:
        value = int(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"invalid positive integer: {raw!r}"
        ) from error
    try:
        return validate_kttp_positive_id(value, name="id")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def parse_year_arg(raw: str) -> int:
    """Parse one 4-digit Korea calendar year CLI argument."""
    try:
        value = int(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"invalid year: {raw!r}") from error
    try:
        return validate_korea_year(value, name="year")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validate_ksoc_to_cd_list(values: Sequence[str]) -> list[str]:
    """Validate and deduplicate a non-empty sequence of KSOC ``to_cd`` codes."""
    if not values:
        raise ValueError("event_ids cannot be empty")
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in values:
        validated = validate_ksoc_to_cd(raw)
        if validated not in seen:
            seen.add(validated)
            deduped.append(validated)
    return deduped


def check_known_ksoc_events(
    connection: Connection[Any],
    event_ids: Sequence[str],
) -> list[str]:
    """Validate and confirm each ``to_cd`` exists in ``ksoc_event_targets``."""
    requested = validate_ksoc_to_cd_list(event_ids)
    rows = connection.execute(
        _KNOWN_KSOC_EVENTS_SQL,
        {"event_ids": requested},
    ).fetchall()
    known = {str(row["to_cd"]) for row in rows}
    unknown = [to_cd for to_cd in requested if to_cd not in known]
    if unknown:
        raise ValueError(
            f"Unknown KSOC to_cd(s) not in ingest_korea.ksoc_event_targets: "
            f"{unknown}; run tt-korea-discover first"
        )
    return requested


def _parse_optional_iso(raw: Any) -> date | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


def build_ksoc_event_targets(
    raw_rows: Sequence[dict[str, Any]],
    *,
    start_year: int = 2021,
    event_ids: Sequence[str] | None = None,
    years: Sequence[int] | None = None,
) -> list[KsocEventTarget]:
    """Classify parsed ``INF201.do`` rows into ``KsocEventTarget`` objects."""
    validate_korea_year(start_year, name="start_year")
    requested_ids = (
        set(validate_ksoc_to_cd_list(event_ids)) if event_ids is not None else None
    )
    requested_years = set(years) if years is not None else None

    targets: list[KsocEventTarget] = []
    seen_ids: set[str] = set()
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        to_cd = validate_ksoc_to_cd(str(row["to_cd"]))
        if to_cd in seen_ids:
            continue
        seen_ids.add(to_cd)

        event_name_ko = str(row.get("event_name_ko", "")).strip()
        if not event_name_ko:
            raise ApiPayloadError(f"Blank event_name_ko for KSOC {to_cd}")

        start_dt = _parse_optional_iso(row.get("start_date"))
        end_dt = _parse_optional_iso(row.get("end_date"))
        family, edition, is_finals_split, is_active, exclusion_reason = (
            classify_ksoc_tournament(
                event_name_ko,
                start_date=start_dt,
                end_date=end_dt,
                start_year=start_year,
            )
        )

        # Keep 2021+ rows (including excluded rows for full audit trail),
        # skipping pre-start_year unless explicitly requested via --event-ids.
        dated = [d for d in (start_dt, end_dt) if d is not None]
        effective_year = max(dated).year if dated else None
        if requested_ids is not None:
            if to_cd not in requested_ids:
                continue
        else:
            if effective_year is not None and effective_year < start_year:
                continue
            if requested_years is not None and (
                effective_year is None or effective_year not in requested_years
            ):
                continue

        venue_raw = row.get("venue_ko")
        venue_ko = (
            str(venue_raw).strip()
            if isinstance(venue_raw, str) and venue_raw.strip()
            else None
        )
        targets.append(
            KsocEventTarget(
                to_cd=to_cd,
                event_name_ko=event_name_ko,
                competition_family=family,
                edition_number=edition,
                is_finals_split=is_finals_split,
                start_date=start_dt,
                end_date=end_dt,
                venue_ko=venue_ko,
                is_active=is_active,
                exclusion_reason=exclusion_reason,
                raw_row=row,
            )
        )

    if requested_ids is not None:
        found = {t.to_cd for t in targets}
        missing = sorted(requested_ids - found)
        if missing:
            raise ValueError(
                f"Requested KSOC to_cd(s) not found on INF201.do: {missing}"
            )
    elif not targets:
        raise ApiPayloadError(
            f"No KSOC tournaments found from {len(raw_rows)} parsed rows"
        )

    targets.sort(
        key=lambda ev: (
            ev.start_date or ev.end_date or date.min,
            ev.to_cd,
        ),
        reverse=True,
    )
    return targets


def build_kttp_competition_targets(
    raw_items: Sequence[dict[str, Any]],
) -> list[KttpCompetitionTarget]:
    """Convert parsed KTTP competition dicts into ``KttpCompetitionTarget`` objects."""
    targets: list[KttpCompetitionTarget] = []
    seen_keys: set[str] = set()
    for item in raw_items:
        comp_key = str(item["competition_key"])
        if comp_key in seen_keys:
            continue
        seen_keys.add(comp_key)
        targets.append(
            KttpCompetitionTarget(
                competition_key=comp_key,
                competition_num=int(item["competition_num"]),
                competition_type=item["competition_type"],
                competition_year=int(item["competition_year"]),
                competition_name_ko=str(item["competition_name_ko"]),
                is_active=bool(item["is_active"]),
                exclusion_reason=item.get("exclusion_reason"),
                raw_competition=dict(item.get("raw_competition", {})),
            )
        )
    targets.sort(
        key=lambda c: (c.competition_year, c.competition_num),
        reverse=True,
    )
    return targets


async def discover_korea_targets(
    ksoc_client: KsocClient,
    kttp_client: KttpClient | None,
    *,
    start_year: int = 2021,
    include_kttp: bool = True,
    event_ids: Sequence[str] | None = None,
    years: Sequence[int] | None = None,
    current_utc_year: int | None = None,
    runs_out: list[RunRecord] | None = None,
) -> tuple[
    list[KsocEventTarget],
    list[KttpCompetitionTarget],
    list[KttpTeamRosterRecord],
    list[RunRecord],
]:
    """Fetch KSOC tournament list, KTTP competitions, and KTTP yearly team rosters."""
    validate_korea_year(start_year, name="start_year")
    ref_year = (
        current_utc_year if current_utc_year is not None else datetime.now(tz=UTC).year
    )
    runs: list[RunRecord] = runs_out if runs_out is not None else []

    ksoc_started = datetime.now(tz=UTC)
    try:
        raw_ksoc = await ksoc_client.fetch_all_tournaments()
        ksoc_events = build_ksoc_event_targets(
            raw_ksoc,
            start_year=start_year,
            event_ids=event_ids,
            years=years,
        )
    except Exception as error:
        runs.append(
            RunRecord(
                endpoint=ENDPOINT_KOREA_KSOC_TOURNAMENTS,
                entity_key="catalog",
                status=STATUS_FAILED,
                started_at=ksoc_started,
                error=str(error),
            )
        )
        raise
    else:
        ksoc_sha = hashlib.sha256(serialize_korea_json_bytes(raw_ksoc)).hexdigest()
        runs.append(
            RunRecord(
                endpoint=ENDPOINT_KOREA_KSOC_TOURNAMENTS,
                entity_key="catalog",
                status=STATUS_SUCCEEDED,
                started_at=ksoc_started,
                http_status=200,
                received_count=len(ksoc_events),
                payload_sha256=ksoc_sha,
            )
        )

    kttp_competitions: list[KttpCompetitionTarget] = []
    kttp_rosters: list[KttpTeamRosterRecord] = []

    if include_kttp and kttp_client is not None:
        first_kttp_year = max(KTTP_FIRST_YEAR, start_year)
        if years is not None:
            kttp_years = sorted({y for y in years if y >= KTTP_FIRST_YEAR})
        else:
            kttp_years = list(
                range(first_kttp_year, max(ref_year, first_kttp_year) + 1)
            )

        raw_kttp_items: list[dict[str, Any]] = []
        for year in kttp_years:
            comp_started = datetime.now(tz=UTC)
            try:
                year_comps = await kttp_client.fetch_competitions(year)
            except Exception as error:
                runs.append(
                    RunRecord(
                        endpoint=ENDPOINT_KOREA_KTTP_COMPETITIONS,
                        entity_key=str(year),
                        status=STATUS_FAILED,
                        started_at=comp_started,
                        error=str(error),
                    )
                )
                raise
            raw_kttp_items.extend(year_comps)
            runs.append(
                RunRecord(
                    endpoint=ENDPOINT_KOREA_KTTP_COMPETITIONS,
                    entity_key=str(year),
                    status=STATUS_SUCCEEDED,
                    started_at=comp_started,
                    http_status=200,
                    received_count=len(year_comps),
                    payload_sha256=hashlib.sha256(
                        serialize_korea_json_bytes(year_comps)
                    ).hexdigest(),
                )
            )
        kttp_competitions = build_kttp_competition_targets(raw_kttp_items)

        teams_started = datetime.now(tz=UTC)
        try:
            teams = await kttp_client.fetch_teams()
            total_roster_players = 0
            for team in teams:
                roster_resp = await kttp_client.fetch_team_roster(
                    gender_type=team["gender_type"],
                    team_id=team["team_id"],
                    gender=team["gender"],
                    team_name_ko=team["team_name_ko"],
                    snapshot_year=ref_year,
                )
                roster_payload: dict[str, Any] = roster_resp.data
                players = roster_payload.get("players", [])
                total_roster_players += len(players)
                kttp_rosters.append(
                    KttpTeamRosterRecord(
                        snapshot_year=ref_year,
                        team_id=int(team["team_id"]),
                        gender=team["gender"],
                        team_name_ko=str(team["team_name_ko"]),
                        payload=roster_payload,
                        payload_sha256=hashlib.sha256(roster_resp.content).hexdigest(),
                        received_count=len(players),
                        fetched_at=datetime.now(tz=UTC),
                    )
                )
        except Exception as error:
            runs.append(
                RunRecord(
                    endpoint=ENDPOINT_KOREA_KTTP_TEAMS,
                    entity_key=str(ref_year),
                    status=STATUS_FAILED,
                    started_at=teams_started,
                    error=str(error),
                )
            )
            raise
        else:
            runs.append(
                RunRecord(
                    endpoint=ENDPOINT_KOREA_KTTP_TEAMS,
                    entity_key=str(ref_year),
                    status=STATUS_SUCCEEDED,
                    started_at=teams_started,
                    http_status=200,
                    received_count=total_roster_players,
                    payload_sha256=hashlib.sha256(
                        serialize_korea_json_bytes([r.payload for r in kttp_rosters])
                    ).hexdigest(),
                )
            )

    return (ksoc_events, kttp_competitions, kttp_rosters, runs)


async def _run_discover(
    *,
    start_year: int,
    include_kttp: bool,
    event_ids: Sequence[str] | None,
    years: Sequence[int] | None,
    runs_out: list[RunRecord],
) -> tuple[
    list[KsocEventTarget],
    list[KttpCompetitionTarget],
    list[KttpTeamRosterRecord],
    list[RunRecord],
]:
    async with KsocClient() as ksoc_client:
        if include_kttp:
            async with KttpClient() as kttp_client:
                return await discover_korea_targets(
                    ksoc_client,
                    kttp_client,
                    start_year=start_year,
                    include_kttp=True,
                    event_ids=event_ids,
                    years=years,
                    runs_out=runs_out,
                )
        return await discover_korea_targets(
            ksoc_client,
            None,
            start_year=start_year,
            include_kttp=False,
            event_ids=event_ids,
            years=years,
            runs_out=runs_out,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-korea-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover KSOC tournaments, KTTP competitions, and KTTP yearly "
            "team rosters into ingest_korea."
        )
    )
    parser.add_argument(
        "--event-ids",
        nargs="+",
        type=parse_ksoc_to_cd_arg,
        default=None,
        help="Optional KSOC to_cd filter (e.g. 202514178 202514180).",
    )
    parser.add_argument(
        "--years",
        nargs="+",
        type=parse_year_arg,
        default=None,
        help="Optional calendar year filter (e.g. 2025 2026).",
    )
    parser.add_argument(
        "--ksoc-only",
        action="store_true",
        help="Skip KTTP competitions and team rosters during discovery.",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    include_kttp = settings.korea_include_kttp and not args.ksoc_only
    recorded_runs: list[RunRecord] = []
    try:
        ksoc_events, kttp_comps, kttp_rosters, runs = asyncio.run(
            _run_discover(
                start_year=settings.korea_start_year,
                include_kttp=include_kttp,
                event_ids=args.event_ids,
                years=args.years,
                runs_out=recorded_runs,
            )
        )
        with get_connection(autocommit=True) as connection:
            landed_ksoc, landed_kttp, landed_rosters = land_discovery_targets(
                connection,
                ksoc_events,
                kttp_comps,
                kttp_rosters,
            )
            safe_record_runs(
                lambda recs: record_runs(connection, recs, schema="ingest_korea"),
                runs,
            )
    except (ApiError, ValueError) as error:
        if recorded_runs:
            try:
                with get_connection(autocommit=True) as connection:
                    safe_record_runs(
                        lambda recs: record_runs(
                            connection, recs, schema="ingest_korea"
                        ),
                        recorded_runs,
                    )
            except Exception as db_error:
                logger.warning(
                    "korea_discover_failure_run_not_recorded",
                    extra={"error": str(db_error)},
                )
        logger.error("korea_discover_failed", extra={"error": str(error)})
        print(f"Korea discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    active_ksoc = sum(1 for ev in ksoc_events if ev.is_active)
    active_kttp = sum(1 for comp in kttp_comps if comp.is_active)
    print(  # noqa: T201
        f"Discovered {landed_ksoc:,} KSOC {plural(landed_ksoc, 'event')} "
        f"({active_ksoc:,} active), {landed_kttp:,} KTTP "
        f"{plural(landed_kttp, 'competition')} ({active_kttp:,} active), and "
        f"{landed_rosters:,} KTTP team {plural(landed_rosters, 'roster')} -> "
        "ingest_korea"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
