"""Fill empty TTBL ties from official DTTB click-TT match reports.

ttbl.de serves a few finished ties as empty stubs (``games = []``), for example
all six 2023-2024 Bundesliga play-off ties. The same ties exist with full rubber
and set scores on DTTB click-TT (``mytischtennis.de``). This collector pairs each
empty stub 1:1 with its click-TT meeting and lands the raw match report in
``ingest_ttbl.clicktt_matches_raw``. ``ingest_ttbl.matches_raw`` is never touched.

Only curated groups in :data:`CLICKTT_FALLBACK_GROUPS` are searched, so a new
gap needs a reviewed group entry rather than a guessed URL.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from tt_stats.core.cli import (
    add_queue_arguments,
    chunk_count,
    quiet_http_logs,
    report_collect_run,
    validate_queue_arguments,
)
from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.ttbl_damen_api import TtblDamenClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    FetchSummary,
    PayloadShapeError,
    collect,
    object_rows,
    rows_error,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.ingest_runs import (
    ENDPOINT_TTBL_CLICKTT_MATCH,
    RunRecord,
    record_runs,
)
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.ttbl.land import ClickTtMatchKey, land_clicktt_matches_chunk

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from psycopg import Connection

    from tt_stats.core.clients.http import ApiResponse

logger = get_logger(__name__)

#: TTBL dates are local German dates; click-TT and ttbl.de both send UTC.
BERLIN_TZ = ZoneInfo("Europe/Berlin")

_INGEST_SCHEMA = "ingest_ttbl"


@dataclass(frozen=True, slots=True)
class ClickTtGroupSpec:
    """One curated click-TT group that holds official reports for TTBL ties."""

    season_slug: str
    competition_type: str
    group_slug: str
    group_id: str

    @property
    def group_path(self) -> str:
        """Return the click-TT group path, as landed in ``group_path``."""
        return (
            f"/click-tt/DTTB/{self.season_slug}/{self.competition_type}"
            f"/{self.group_slug}/gruppe/{self.group_id}"
        )


#: ``(competition, season)`` -> click-TT group searched for that season's stubs.
CLICKTT_FALLBACK_GROUPS: Mapping[tuple[str, str], ClickTtGroupSpec] = MappingProxyType(
    {
        ("bundesliga", "2023-2024"): ClickTtGroupSpec(
            season_slug="23--24",
            competition_type="ligen",
            group_slug="TTBL_Play-offs",
            group_id="444482",
        ),
    }
)


@dataclass(frozen=True, slots=True)
class PendingStub:
    """One finished TTBL tie landed with zero rubbers."""

    match_id: str
    competition: str
    season: str
    gameday_index: int
    home_team_name: str | None
    away_team_name: str | None
    start_unix_seconds: int | None


@dataclass(frozen=True, slots=True)
class ClickTtMeeting:
    """One meeting row from a click-TT group schedule."""

    meeting_id: str
    start: datetime
    home_team_name: str
    away_team_name: str


#: Newest season first, then competition, ascending gameday, and match ID.
_PENDING_STUBS_SQL = """
SELECT
    p.match_id,
    p.competition,
    p.season,
    p.gameday_index,
    p.home_team_name,
    p.away_team_name,
    p.start_unix_seconds
FROM ingest_ttbl.clicktt_matches_pending AS p
WHERE (
    %(seasons)s::text[] IS NULL
    OR p.season = ANY(%(seasons)s::text[])
)
ORDER BY
    p.season DESC,
    p.competition ASC,
    p.gameday_index ASC,
    p.match_id ASC;
"""


def pending_stubs(
    connection: Connection[Any],
    *,
    seasons: Sequence[str] | None = None,
) -> list[PendingStub]:
    """Return empty finished TTBL ties waiting for a click-TT report."""
    rows = connection.execute(
        _PENDING_STUBS_SQL,
        {"seasons": list(seasons) if seasons is not None else None},
    ).fetchall()
    return [
        PendingStub(
            match_id=str(row["match_id"]),
            competition=str(row["competition"]),
            season=str(row["season"]),
            gameday_index=int(row["gameday_index"]),
            home_team_name=row["home_team_name"],
            away_team_name=row["away_team_name"],
            start_unix_seconds=(
                int(row["start_unix_seconds"])
                if row["start_unix_seconds"] is not None
                else None
            ),
        )
        for row in rows
    ]


_GERMAN_FOLDS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_NON_ALNUM_RE = re.compile(r"[^0-9a-z]+")


def normalize_team_name(name: str) -> str:
    """Fold case, umlauts, accents, spaces and punctuation for team pairing.

    ``"1. FC Saarbrücken-TT"`` and ``"1.FC Saarbruecken TT"`` both become
    ``"1fcsaarbrueckentt"``.
    """
    folded = name.casefold().translate(_GERMAN_FOLDS)
    decomposed = unicodedata.normalize("NFKD", folded)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM_RE.sub("", stripped)


def berlin_date_from_unix(seconds: int) -> date:
    """Return the Europe/Berlin calendar date of a Unix timestamp."""
    return datetime.fromtimestamp(seconds, tz=BERLIN_TZ).date()


def _parse_meeting_start(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _meeting_id_text(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _team_text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def parse_schedule_meetings(payload: object) -> list[ClickTtMeeting]:
    """Return every usable meeting in a click-TT group schedule payload.

    Raises:
        PayloadShapeError: If the payload is not a click-TT schedule.
    """
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected schedule JSON object, got {type(payload).__name__}"
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PayloadShapeError("missing 'data' object in schedule payload")
    buckets = data.get("meetings")
    if not isinstance(buckets, list):
        raise PayloadShapeError("missing 'data.meetings' list in schedule payload")

    meetings: list[ClickTtMeeting] = []
    skipped = 0
    for bucket_idx, bucket in enumerate(buckets):
        if not isinstance(bucket, dict):
            raise PayloadShapeError(
                f"expected bucket object at data.meetings[{bucket_idx}], "
                f"got {type(bucket).__name__}"
            )
        for bucket_key, entries in bucket.items():
            rows = object_rows(entries, what=f"meetings in bucket {bucket_key!r}")
            for row in rows:
                meeting_id = _meeting_id_text(row.get("meeting_id"))
                start = _parse_meeting_start(row.get("date"))
                home = _team_text(row.get("team_home"))
                away = _team_text(row.get("team_away"))
                if meeting_id is None or start is None or home is None or away is None:
                    skipped += 1
                    continue
                meetings.append(ClickTtMeeting(meeting_id, start, home, away))

    if skipped:
        logger.warning(
            "ttbl_clicktt_schedule_meetings_skipped",
            extra={"skipped": skipped, "usable": len(meetings)},
        )
    return meetings


def _pairing_key(when: date, home: str, away: str) -> tuple[date, str, str]:
    return when, normalize_team_name(home), normalize_team_name(away)


def pair_stubs_to_meetings(
    stubs: Sequence[PendingStub],
    meetings: Sequence[ClickTtMeeting],
    *,
    group: ClickTtGroupSpec,
) -> list[ClickTtMatchKey]:
    """Pair each stub strictly 1:1 with a click-TT meeting.

    The pairing key is ``(Berlin date, home team, away team)`` with normalized
    team names. Kick-off time is not used: two 2023-2024 semi-finals share
    2024-05-23 17:00 UTC and only the teams tell them apart.

    Raises:
        ValueError: If any stub has no usable date or team names, matches zero
            or several meetings, or two stubs claim the same meeting.
    """
    index: dict[tuple[date, str, str], list[ClickTtMeeting]] = defaultdict(list)
    for meeting in meetings:
        local_date = meeting.start.astimezone(BERLIN_TZ).date()
        index[
            _pairing_key(local_date, meeting.home_team_name, meeting.away_team_name)
        ].append(meeting)

    problems: list[str] = []
    keys: list[ClickTtMatchKey] = []
    claimed: dict[str, str] = {}
    for stub in stubs:
        if (
            stub.start_unix_seconds is None
            or not stub.home_team_name
            or not stub.away_team_name
        ):
            problems.append(f"{stub.match_id}: missing start time or team names")
            continue
        key = _pairing_key(
            berlin_date_from_unix(stub.start_unix_seconds),
            stub.home_team_name,
            stub.away_team_name,
        )
        candidates = index.get(key, [])
        if len(candidates) != 1:
            problems.append(
                f"{stub.match_id}: {len(candidates)} click-TT meetings for "
                f"{key[0].isoformat()} {stub.home_team_name!r} v "
                f"{stub.away_team_name!r} in group {group.group_id}"
            )
            continue
        meeting = candidates[0]
        if meeting.meeting_id in claimed:
            problems.append(
                f"{stub.match_id}: click-TT meeting {meeting.meeting_id} already "
                f"paired with {claimed[meeting.meeting_id]}"
            )
            continue
        claimed[meeting.meeting_id] = stub.match_id
        keys.append(
            ClickTtMatchKey(
                meeting_id=meeting.meeting_id,
                ttbl_match_id=stub.match_id,
                competition=stub.competition,
                season=stub.season,
                gameday_index=stub.gameday_index,
                group_id=group.group_id,
                group_path=group.group_path,
            )
        )

    if problems:
        raise ValueError("click-TT pairing failed: " + "; ".join(problems))
    return keys


def _int_or_zero(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def _is_played(rubber: Mapping[str, Any]) -> bool:
    matches = _int_or_zero(rubber.get("matches_home")) + _int_or_zero(
        rubber.get("matches_guest")
    )
    sets = _int_or_zero(rubber.get("sets_home")) + _int_or_zero(
        rubber.get("sets_guest")
    )
    return matches > 0 or sets > 0


def check_payload(key: ClickTtMatchKey, payload: object) -> Checked:
    """Validate one click-TT match report and count its played rubbers.

    Unplayed rubber slots stay in the payload, but only played rubbers count,
    so a report with no played rubber fails and is never landed.
    """
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected match report JSON object, got {type(payload).__name__}"
        )
    report = payload.get("meetingReport")
    if not isinstance(report, dict):
        raise PayloadShapeError("missing 'meetingReport' object in match report")
    rubbers = object_rows(report.get("match"), what="rubber rows")
    if not rubbers:
        raise PayloadShapeError("'meetingReport.match' has no rubber rows")

    problems: list[str] = []
    meeting_id = payload.get("meetingId")
    if meeting_id is not None and _meeting_id_text(meeting_id) != key.meeting_id:
        problems.append(
            f"meetingId mismatch: expected {key.meeting_id!r}, got {meeting_id!r}"
        )

    played = sum(1 for rubber in rubbers if _is_played(rubber))
    if played == 0:
        problems.append(f"no played rubbers among {len(rubbers)} rows")

    return Checked(played, error=rows_error(problems))


def clicktt_matches_endpoint(
    groups: Mapping[tuple[str, str], ClickTtGroupSpec] = CLICKTT_FALLBACK_GROUPS,
) -> Endpoint[ClickTtMatchKey, TtblDamenClient]:
    """Return the match-report endpoint for keys built from ``groups``."""
    by_path = {spec.group_path: spec for spec in groups.values()}

    async def fetch(client: TtblDamenClient, key: ClickTtMatchKey) -> ApiResponse:
        spec = by_path.get(key.group_path)
        if spec is None:
            raise ValueError(f"no curated click-TT group for {key.group_path!r}")
        return await client.fetch_match_report(
            spec.season_slug,
            spec.competition_type,
            spec.group_slug,
            spec.group_id,
            key.meeting_id,
        )

    return Endpoint[ClickTtMatchKey, TtblDamenClient](
        name="ttbl_clicktt_matches",
        endpoint=ENDPOINT_TTBL_CLICKTT_MATCH,
        unit="match",
        found_label="rubbers",
        fetch=fetch,
        check=check_payload,
        raw_table="ingest_ttbl.clicktt_matches_raw",
        entity_key=lambda key: key.ttbl_match_id,
    )


CLICKTT_MATCHES = clicktt_matches_endpoint()


def configured_stubs(
    stubs: Sequence[PendingStub],
    groups: Mapping[tuple[str, str], ClickTtGroupSpec] = CLICKTT_FALLBACK_GROUPS,
) -> list[PendingStub]:
    """Keep only stubs whose ``(competition, season)`` has a curated group."""
    return [stub for stub in stubs if (stub.competition, stub.season) in groups]


async def build_match_keys(
    client: TtblDamenClient,
    stubs: Sequence[PendingStub],
    groups: Mapping[tuple[str, str], ClickTtGroupSpec] = CLICKTT_FALLBACK_GROUPS,
) -> list[ClickTtMatchKey]:
    """Fetch each needed group schedule once and pair its stubs to meetings.

    Raises:
        ValueError: If a stub has no curated group or cannot be paired 1:1.
        PayloadShapeError: If a schedule payload has the wrong shape.
    """
    by_group: dict[tuple[str, str], list[PendingStub]] = defaultdict(list)
    for stub in stubs:
        group_key = (stub.competition, stub.season)
        if group_key not in groups:
            raise ValueError(f"no curated click-TT group for {group_key!r}")
        by_group[group_key].append(stub)

    keys: list[ClickTtMatchKey] = []
    for group_key, group_stubs in by_group.items():
        spec = groups[group_key]
        response = await client.fetch_group_schedule(
            spec.season_slug,
            spec.competition_type,
            spec.group_slug,
            spec.group_id,
        )
        meetings = parse_schedule_meetings(response.data)
        keys.extend(pair_stubs_to_meetings(group_stubs, meetings, group=spec))
    return keys


async def run_fallback(
    client: TtblDamenClient,
    stubs: Sequence[PendingStub],
    *,
    land_chunk: Callable[
        [Sequence[tuple[FetchSummary[ClickTtMatchKey], Any]]],
        Sequence[ClickTtMatchKey] | None,
    ],
    record: Callable[[Sequence[RunRecord]], None] | None,
    limit: int | None = None,
    chunk_size: int | None = None,
    groups: Mapping[tuple[str, str], ClickTtGroupSpec] = CLICKTT_FALLBACK_GROUPS,
) -> list[FetchSummary[ClickTtMatchKey]]:
    """Pair stubs, then fetch, check, land and record each click-TT report."""
    keys = (await build_match_keys(client, stubs, groups))[:limit]
    logger.info("ttbl_clicktt_fallback_paired", extra={"matches": len(keys)})
    return await collect(
        clicktt_matches_endpoint(groups),
        keys,
        client=client,
        land_chunk=land_chunk,
        record=record,
        chunk_size=chunk_size,
        reasons=dict.fromkeys(keys, "missing_rubbers"),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-clicktt-fallback-collect``."""
    parser = argparse.ArgumentParser(
        description=(
            "Fill finished TTBL ties that ttbl.de serves without rubbers from "
            "official DTTB click-TT match reports into "
            "ingest_ttbl.clicktt_matches_raw."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        default=None,
        help="Limit to empty TTBL ties in these seasons (e.g. 2023-2024).",
    )
    add_queue_arguments(parser, unit="match")
    args = parser.parse_args(argv)
    validate_queue_arguments(parser, args)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)
    started_at = datetime.now(tz=UTC)
    chunk_size: int = args.chunk_size or settings.chunk_size

    with get_connection(autocommit=True) as connection:
        stubs = pending_stubs(connection, seasons=args.seasons)
        eligible = configured_stubs(stubs)
        unconfigured = Counter(
            f"{stub.competition}:{stub.season}"
            for stub in stubs
            if stub not in eligible
        )
        if unconfigured:
            logger.warning(
                "ttbl_clicktt_fallback_unconfigured",
                extra={"matches_by_season": dict(unconfigured)},
            )
        logger.info(
            "ttbl_clicktt_fallback_queue",
            extra={"pending": len(stubs), "eligible": len(eligible)},
        )
        if not eligible:
            logger.info("ttbl_clicktt_fallback_nothing_pending")
            print(  # noqa: T201
                "Nothing pending: no empty TTBL tie has a curated click-TT group."
            )
            return 0

        async def run() -> list[FetchSummary[ClickTtMatchKey]]:
            async with TtblDamenClient(settings=settings) as client:
                return await run_fallback(
                    client,
                    eligible,
                    land_chunk=lambda items: land_clicktt_matches_chunk(
                        connection, items
                    ),
                    record=lambda runs: record_runs(
                        connection, runs, schema=_INGEST_SCHEMA
                    ),
                    limit=args.limit,
                    chunk_size=chunk_size,
                )

        try:
            results = asyncio.run(run())
        except (ValueError, ApiRequestError, ApiPayloadError) as error:
            # Pairing or schedule problems need a human, not a cooldown, so
            # nothing is recorded and the run fails loudly.
            logger.error("ttbl_clicktt_fallback_failed", extra={"error": str(error)})
            return 1

    return report_collect_run(
        results,
        started_at=started_at,
        chunks_total=chunk_count(len(results), chunk_size),
        event="ttbl_clicktt_matches",
        unit="match",
        found_label="rubbers",
        raw_table="ingest_ttbl.clicktt_matches_raw",
    )


if __name__ == "__main__":
    raise SystemExit(main())
