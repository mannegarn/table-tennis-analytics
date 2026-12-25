"""Transactional PostgreSQL landers and shared keys for ``ingest_sweden``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.sweden_api import SwedenGenderScope, SwedenPingisliganPhase
from tt_stats.core.clients.sweden_routes import validate_sweden_positive_id
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

MIN_SWEDEN_YEAR = 2020
MAX_SWEDEN_YEAR = 2100
MAX_PG_INT32 = 2_147_483_647

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_VALID_GENDERS: frozenset[str] = frozenset({"M", "F"})
_VALID_SM_GENDERS: frozenset[str] = frozenset({"men", "women"})
_VALID_PHASES: frozenset[str] = frozenset(
    {
        "regular",
        "championship_group",
        "relegation_group",
        "playoffs",
        "relegation_playoffs",
    }
)


@dataclass(frozen=True, slots=True)
class TtstatSeasonTarget:
    """One discovered Pingisligan season-phase bucket on ``ttstat.se``."""

    season_id: int
    season: str
    season_start_year: int
    gender_scope: SwedenGenderScope
    phase: SwedenPingisliganPhase
    event_label: str
    part_label: str
    is_current_season: bool
    expected_ties_count: int | None = None


@dataclass(frozen=True, slots=True)
class TtstatSeasonKey:
    """Natural key for one Pingisligan season schedule fetch."""

    season_id: int
    season: str
    season_start_year: int
    gender_scope: SwedenGenderScope
    phase: SwedenPingisliganPhase
    event_label: str
    part_label: str
    expected_ties_count: int | None = None


@dataclass(frozen=True, slots=True)
class TtstatMatchKey:
    """Natural key for one expanded Pingisligan tie fetch."""

    tie_id: int
    season_id: int
    season: str
    season_start_year: int
    gender_scope: SwedenGenderScope
    phase: SwedenPingisliganPhase
    schedule_home_score: int | None = None
    schedule_away_score: int | None = None


@dataclass(frozen=True, slots=True)
class SbtfEventTarget:
    """One discovered senior Bordtennis-SM edition on Stupa SBTF."""

    event_id: int
    event_year: int
    event_name: str
    start_date: date
    end_date: date
    event_status: int
    raw_event: dict[str, Any]


@dataclass(frozen=True, slots=True)
class SbtfCategoryTarget:
    """One discovered senior singles category (HS/DS) for Bordtennis-SM."""

    event_category_id: int
    event_id: int
    category_name: str
    category_abbr: str
    gender_category: str
    raw_category: dict[str, Any]


@dataclass(frozen=True, slots=True)
class SbtfCategoryKey:
    """Natural key for one Bordtennis-SM category matches fetch."""

    event_category_id: int
    event_id: int
    event_year: int
    gender_category: str


def _validate_positive_int32(value: Any, *, name: str) -> int:
    validated = validate_sweden_positive_id(value, name=name)
    if validated > MAX_PG_INT32:
        raise ValueError(f"{name} exceeds 32-bit integer maximum: {value!r}")
    return validated


def _validate_non_negative_int32(value: Any, *, name: str) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        or value > MAX_PG_INT32
    ):
        raise ValueError(f"{name} must be a non-negative 32-bit int, got {value!r}")
    return value


def _validate_optional_non_negative_int32(value: Any, *, name: str) -> int | None:
    if value is None:
        return None
    return _validate_non_negative_int32(value, name=name)


def _validate_season_pair(season: Any, start_year: Any) -> tuple[str, int]:
    if (
        isinstance(start_year, bool)
        or not isinstance(start_year, int)
        or not (MIN_SWEDEN_YEAR <= start_year <= MAX_SWEDEN_YEAR)
    ):
        raise ValueError(f"invalid season_start_year: {start_year!r}")
    expected = f"{start_year}-{start_year + 1}"
    if not isinstance(season, str) or season != expected:
        raise ValueError(
            f"season {season!r} does not match season_start_year {start_year}"
        )
    return season, start_year


def _validate_gender_scope(value: Any) -> SwedenGenderScope:
    if not isinstance(value, str) or value not in _VALID_GENDERS:
        raise ValueError(f"invalid gender_scope: {value!r}")
    return value  # type: ignore[return-value]


def _validate_phase(value: Any) -> SwedenPingisliganPhase:
    if not isinstance(value, str) or value not in _VALID_PHASES:
        raise ValueError(f"invalid phase: {value!r}")
    return value  # type: ignore[return-value]


def _validate_summary(
    summary: FetchSummary[Any],
    *,
    expected_count: int,
) -> tuple[int, int, str, datetime]:
    if summary.error is not None:
        raise ValueError(f"cannot land failed FetchSummary: {summary.error}")
    status = summary.status_code
    if (
        isinstance(status, bool)
        or not isinstance(status, int)
        or not (100 <= status <= 599)
    ):
        raise ValueError(f"invalid http_status: {status!r}")
    received = summary.received_count
    if isinstance(received, bool) or not isinstance(received, int) or received < 0:
        raise ValueError(f"invalid received_count: {received!r}")
    if received != expected_count:
        raise ValueError(
            f"received_count mismatch: summary={received} payload={expected_count}"
        )
    sha = summary.payload_sha256
    if not isinstance(sha, str) or _SHA256_RE.fullmatch(sha) is None:
        raise ValueError(f"invalid payload_sha256: {sha!r}")
    if (
        not isinstance(summary.fetched_at, datetime)
        or summary.fetched_at.tzinfo is None
    ):
        raise ValueError(f"fetched_at must be timezone-aware: {summary.fetched_at!r}")
    return status, received, sha, summary.fetched_at


# --- SQL statements ---------------------------------------------------------

_UPSERT_TTSTAT_SEASON_TARGET_SQL = """
INSERT INTO ingest_sweden.ttstat_season_targets (
    season_id,
    season,
    season_start_year,
    gender_scope,
    phase,
    event_label,
    part_label,
    is_current_season,
    expected_ties_count,
    last_seen_at
)
VALUES (
    %(season_id)s,
    %(season)s,
    %(season_start_year)s,
    %(gender_scope)s,
    %(phase)s,
    %(event_label)s,
    %(part_label)s,
    %(is_current_season)s,
    %(expected_ties_count)s,
    now()
)
ON CONFLICT (season_id) DO UPDATE SET
    season = EXCLUDED.season,
    season_start_year = EXCLUDED.season_start_year,
    gender_scope = EXCLUDED.gender_scope,
    phase = EXCLUDED.phase,
    event_label = EXCLUDED.event_label,
    part_label = EXCLUDED.part_label,
    is_current_season = EXCLUDED.is_current_season,
    expected_ties_count = COALESCE(
        EXCLUDED.expected_ties_count,
        ingest_sweden.ttstat_season_targets.expected_ties_count
    ),
    last_seen_at = now();
"""

_UPSERT_TTSTAT_SEASON_TARGET_PRESERVE_CURRENT_SQL = """
INSERT INTO ingest_sweden.ttstat_season_targets (
    season_id,
    season,
    season_start_year,
    gender_scope,
    phase,
    event_label,
    part_label,
    is_current_season,
    expected_ties_count,
    last_seen_at
)
VALUES (
    %(season_id)s,
    %(season)s,
    %(season_start_year)s,
    %(gender_scope)s,
    %(phase)s,
    %(event_label)s,
    %(part_label)s,
    %(is_current_season)s,
    %(expected_ties_count)s,
    now()
)
ON CONFLICT (season_id) DO UPDATE SET
    season = EXCLUDED.season,
    season_start_year = EXCLUDED.season_start_year,
    gender_scope = EXCLUDED.gender_scope,
    phase = EXCLUDED.phase,
    event_label = EXCLUDED.event_label,
    part_label = EXCLUDED.part_label,
    expected_ties_count = COALESCE(
        EXCLUDED.expected_ties_count,
        ingest_sweden.ttstat_season_targets.expected_ties_count
    ),
    last_seen_at = now();
"""

_UPSERT_TTSTAT_SCHEDULE_SQL = """
INSERT INTO ingest_sweden.ttstat_schedules_raw (
    season_id,
    season,
    season_start_year,
    gender_scope,
    phase,
    payload,
    http_status,
    received_count,
    finished_count,
    total_pages,
    discovered_pages,
    payload_sha256,
    fetched_at,
    ingested_at
)
VALUES (
    %(season_id)s,
    %(season)s,
    %(season_start_year)s,
    %(gender_scope)s,
    %(phase)s,
    %(payload)s,
    %(http_status)s,
    %(received_count)s,
    %(finished_count)s,
    %(total_pages)s,
    %(discovered_pages)s,
    %(payload_sha256)s,
    %(fetched_at)s,
    now()
)
ON CONFLICT (season_id) DO UPDATE SET
    season = EXCLUDED.season,
    season_start_year = EXCLUDED.season_start_year,
    gender_scope = EXCLUDED.gender_scope,
    phase = EXCLUDED.phase,
    payload = EXCLUDED.payload,
    http_status = EXCLUDED.http_status,
    received_count = EXCLUDED.received_count,
    finished_count = EXCLUDED.finished_count,
    total_pages = EXCLUDED.total_pages,
    discovered_pages = EXCLUDED.discovered_pages,
    payload_sha256 = EXCLUDED.payload_sha256,
    fetched_at = EXCLUDED.fetched_at,
    ingested_at = now()
WHERE ingest_sweden.ttstat_schedules_raw.received_count = 0
   OR EXCLUDED.received_count > 0
RETURNING season_id;
"""

_UPSERT_TTSTAT_MATCH_SQL = """
INSERT INTO ingest_sweden.ttstat_matches_raw (
    tie_id,
    season_id,
    season,
    season_start_year,
    gender_scope,
    phase,
    schedule_home_score,
    schedule_away_score,
    payload,
    http_status,
    received_count,
    payload_sha256,
    fetched_at,
    ingested_at
)
VALUES (
    %(tie_id)s,
    %(season_id)s,
    %(season)s,
    %(season_start_year)s,
    %(gender_scope)s,
    %(phase)s,
    %(schedule_home_score)s,
    %(schedule_away_score)s,
    %(payload)s,
    %(http_status)s,
    %(received_count)s,
    %(payload_sha256)s,
    %(fetched_at)s,
    now()
)
ON CONFLICT (tie_id) DO UPDATE SET
    season_id = EXCLUDED.season_id,
    season = EXCLUDED.season,
    season_start_year = EXCLUDED.season_start_year,
    gender_scope = EXCLUDED.gender_scope,
    phase = EXCLUDED.phase,
    schedule_home_score = EXCLUDED.schedule_home_score,
    schedule_away_score = EXCLUDED.schedule_away_score,
    payload = EXCLUDED.payload,
    http_status = EXCLUDED.http_status,
    received_count = EXCLUDED.received_count,
    payload_sha256 = EXCLUDED.payload_sha256,
    fetched_at = EXCLUDED.fetched_at,
    ingested_at = now()
WHERE ingest_sweden.ttstat_matches_raw.received_count = 0
   OR EXCLUDED.received_count > 0
RETURNING tie_id;
"""

_UPSERT_TTSTAT_PLAYER_SQL = """
INSERT INTO ingest_sweden.ttstat_players_raw (
    player_id,
    payload,
    http_status,
    received_count,
    payload_sha256,
    fetched_at,
    ingested_at
)
VALUES (
    %(player_id)s,
    %(payload)s,
    %(http_status)s,
    %(received_count)s,
    %(payload_sha256)s,
    %(fetched_at)s,
    now()
)
ON CONFLICT (player_id) DO UPDATE SET
    payload = EXCLUDED.payload,
    http_status = EXCLUDED.http_status,
    received_count = EXCLUDED.received_count,
    payload_sha256 = EXCLUDED.payload_sha256,
    fetched_at = EXCLUDED.fetched_at,
    ingested_at = now()
WHERE ingest_sweden.ttstat_players_raw.received_count = 0
   OR EXCLUDED.received_count > 0
RETURNING player_id;
"""

_UPSERT_SBTF_EVENT_TARGET_SQL = """
INSERT INTO ingest_sweden.sbtf_event_targets (
    event_id,
    event_year,
    event_name,
    start_date,
    end_date,
    event_status,
    raw_event,
    last_seen_at
)
VALUES (
    %(event_id)s,
    %(event_year)s,
    %(event_name)s,
    %(start_date)s,
    %(end_date)s,
    %(event_status)s,
    %(raw_event)s,
    now()
)
ON CONFLICT (event_id) DO UPDATE SET
    event_year = EXCLUDED.event_year,
    event_name = EXCLUDED.event_name,
    start_date = EXCLUDED.start_date,
    end_date = EXCLUDED.end_date,
    event_status = EXCLUDED.event_status,
    raw_event = EXCLUDED.raw_event,
    last_seen_at = now();
"""

_UPSERT_SBTF_CATEGORY_TARGET_SQL = """
INSERT INTO ingest_sweden.sbtf_category_targets (
    event_category_id,
    event_id,
    category_name,
    category_abbr,
    gender_category,
    raw_category,
    last_seen_at
)
VALUES (
    %(event_category_id)s,
    %(event_id)s,
    %(category_name)s,
    %(category_abbr)s,
    %(gender_category)s,
    %(raw_category)s,
    now()
)
ON CONFLICT (event_category_id) DO UPDATE SET
    event_id = EXCLUDED.event_id,
    category_name = EXCLUDED.category_name,
    category_abbr = EXCLUDED.category_abbr,
    gender_category = EXCLUDED.gender_category,
    raw_category = EXCLUDED.raw_category,
    last_seen_at = now();
"""

_UPSERT_SBTF_CATEGORY_MATCHES_SQL = """
INSERT INTO ingest_sweden.sbtf_category_matches_raw (
    event_category_id,
    event_id,
    payload,
    http_status,
    received_count,
    payload_sha256,
    fetched_at,
    ingested_at
)
VALUES (
    %(event_category_id)s,
    %(event_id)s,
    %(payload)s,
    %(http_status)s,
    %(received_count)s,
    %(payload_sha256)s,
    %(fetched_at)s,
    now()
)
ON CONFLICT (event_category_id) DO UPDATE SET
    event_id = EXCLUDED.event_id,
    payload = EXCLUDED.payload,
    http_status = EXCLUDED.http_status,
    received_count = EXCLUDED.received_count,
    payload_sha256 = EXCLUDED.payload_sha256,
    fetched_at = EXCLUDED.fetched_at,
    ingested_at = now()
WHERE ingest_sweden.sbtf_category_matches_raw.received_count = 0
   OR EXCLUDED.received_count > 0
RETURNING event_category_id;
"""

_UPSERT_SBTF_EVENT_PARTICIPANTS_SQL = """
INSERT INTO ingest_sweden.sbtf_event_participants_raw (
    event_id,
    payload,
    http_status,
    received_count,
    payload_sha256,
    fetched_at,
    ingested_at
)
VALUES (
    %(event_id)s,
    %(payload)s,
    %(http_status)s,
    %(received_count)s,
    %(payload_sha256)s,
    %(fetched_at)s,
    now()
)
ON CONFLICT (event_id) DO UPDATE SET
    payload = EXCLUDED.payload,
    http_status = EXCLUDED.http_status,
    received_count = EXCLUDED.received_count,
    payload_sha256 = EXCLUDED.payload_sha256,
    fetched_at = EXCLUDED.fetched_at,
    ingested_at = now()
WHERE ingest_sweden.sbtf_event_participants_raw.received_count = 0
   OR EXCLUDED.received_count > 0
RETURNING event_id;
"""


# --- Transactional landers --------------------------------------------------


def land_ttstat_season_targets(
    connection: Connection[Any],
    targets: Sequence[TtstatSeasonTarget],
    *,
    preserve_current_flag: bool = False,
) -> int:
    """Upsert discovered Pingisligan season targets into ``ttstat_season_targets``."""
    if not targets:
        return 0
    rows: list[dict[str, Any]] = []
    for t in targets:
        sid = _validate_positive_int32(t.season_id, name="season_id")
        season, start_year = _validate_season_pair(t.season, t.season_start_year)
        gender = _validate_gender_scope(t.gender_scope)
        phase = _validate_phase(t.phase)
        if not isinstance(t.event_label, str) or not t.event_label.strip():
            raise ValueError(f"invalid event_label: {t.event_label!r}")
        if not isinstance(t.part_label, str):
            raise ValueError(f"invalid part_label: {t.part_label!r}")
        if not isinstance(t.is_current_season, bool):
            raise ValueError(f"invalid is_current_season: {t.is_current_season!r}")
        exp = _validate_optional_non_negative_int32(
            t.expected_ties_count, name="expected_ties_count"
        )
        rows.append(
            {
                "season_id": sid,
                "season": season,
                "season_start_year": start_year,
                "gender_scope": gender,
                "phase": phase,
                "event_label": t.event_label.strip(),
                "part_label": t.part_label.strip(),
                "is_current_season": t.is_current_season,
                "expected_ties_count": exp,
            }
        )
    sql_stmt = (
        _UPSERT_TTSTAT_SEASON_TARGET_PRESERVE_CURRENT_SQL
        if preserve_current_flag
        else _UPSERT_TTSTAT_SEASON_TARGET_SQL
    )
    with connection.transaction(), connection.cursor() as cur:
        cur.executemany(sql_stmt, rows)
    return len(rows)


def land_sbtf_discovery_targets(
    connection: Connection[Any],
    events: Sequence[SbtfEventTarget],
    categories: Sequence[SbtfCategoryTarget],
) -> tuple[int, int]:
    """Upsert discovered Bordtennis-SM events and senior singles categories."""
    ev_rows: list[dict[str, Any]] = []
    for ev in events:
        eid = _validate_positive_int32(ev.event_id, name="event_id")
        if (
            isinstance(ev.event_year, bool)
            or not isinstance(ev.event_year, int)
            or not (MIN_SWEDEN_YEAR <= ev.event_year <= MAX_SWEDEN_YEAR)
        ):
            raise ValueError(f"invalid event_year: {ev.event_year!r}")
        if not isinstance(ev.event_name, str) or not ev.event_name.strip():
            raise ValueError(f"invalid event_name: {ev.event_name!r}")
        if not isinstance(ev.start_date, date) or not isinstance(ev.end_date, date):
            raise ValueError("start_date and end_date must be date instances")
        status = _validate_non_negative_int32(ev.event_status, name="event_status")
        if not isinstance(ev.raw_event, dict):
            raise ValueError("raw_event must be a dict")
        ev_rows.append(
            {
                "event_id": eid,
                "event_year": ev.event_year,
                "event_name": ev.event_name.strip(),
                "start_date": ev.start_date,
                "end_date": ev.end_date,
                "event_status": status,
                "raw_event": Jsonb(ev.raw_event),
            }
        )

    cat_rows: list[dict[str, Any]] = []
    for cat in categories:
        cid = _validate_positive_int32(cat.event_category_id, name="event_category_id")
        eid = _validate_positive_int32(cat.event_id, name="event_id")
        if not isinstance(cat.category_name, str) or not cat.category_name.strip():
            raise ValueError(f"invalid category_name: {cat.category_name!r}")
        if not isinstance(cat.category_abbr, str) or not cat.category_abbr.strip():
            raise ValueError(f"invalid category_abbr: {cat.category_abbr!r}")
        if cat.gender_category not in _VALID_SM_GENDERS:
            raise ValueError(f"invalid gender_category: {cat.gender_category!r}")
        if not isinstance(cat.raw_category, dict):
            raise ValueError("raw_category must be a dict")
        cat_rows.append(
            {
                "event_category_id": cid,
                "event_id": eid,
                "category_name": cat.category_name.strip(),
                "category_abbr": cat.category_abbr.strip(),
                "gender_category": cat.gender_category,
                "raw_category": Jsonb(cat.raw_category),
            }
        )

    with connection.transaction(), connection.cursor() as cur:
        if ev_rows:
            cur.executemany(_UPSERT_SBTF_EVENT_TARGET_SQL, ev_rows)
        if cat_rows:
            cur.executemany(_UPSERT_SBTF_CATEGORY_TARGET_SQL, cat_rows)
    return len(ev_rows), len(cat_rows)


def land_ttstat_schedules_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[TtstatSeasonKey], Any]],
) -> list[TtstatSeasonKey]:
    """Land a chunk of full-season Pingisligan schedules; return blocked keys."""
    blocked: list[TtstatSeasonKey] = []
    if not items:
        return blocked
    with connection.transaction(), connection.cursor() as cur:
        for summary, payload in items:
            key = summary.key
            if not isinstance(payload, dict):
                raise ValueError("schedule payload must be a dict")
            ties = payload.get("ties")
            if not isinstance(ties, list):
                raise ValueError("schedule payload must contain a 'ties' list")
            status, received, sha, fetched_at = _validate_summary(
                summary, expected_count=len(ties)
            )
            finished = sum(
                1
                for t in ties
                if isinstance(t, dict) and t.get("tie_state") == "Finished"
            )
            total_pages = _validate_positive_int32(
                payload.get("total_pages"), name="total_pages"
            )
            discovered_pages = _validate_non_negative_int32(
                payload.get("discovered_pages"), name="discovered_pages"
            )
            season, start_year = _validate_season_pair(
                key.season, key.season_start_year
            )
            row = cur.execute(
                _UPSERT_TTSTAT_SCHEDULE_SQL,
                {
                    "season_id": _validate_positive_int32(
                        key.season_id, name="season_id"
                    ),
                    "season": season,
                    "season_start_year": start_year,
                    "gender_scope": _validate_gender_scope(key.gender_scope),
                    "phase": _validate_phase(key.phase),
                    "payload": Jsonb(payload),
                    "http_status": status,
                    "received_count": received,
                    "finished_count": finished,
                    "total_pages": total_pages,
                    "discovered_pages": discovered_pages,
                    "payload_sha256": sha,
                    "fetched_at": fetched_at,
                },
            ).fetchone()
            if row is None:
                blocked.append(key)
    logger.info(
        "sweden_ttstat_schedules_landed",
        extra={"landed": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return blocked


def land_ttstat_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[TtstatMatchKey], Any]],
) -> list[TtstatMatchKey]:
    """Land a chunk of expanded Pingisligan tie scorecards; return blocked keys."""
    blocked: list[TtstatMatchKey] = []
    if not items:
        return blocked
    with connection.transaction(), connection.cursor() as cur:
        for summary, payload in items:
            key = summary.key
            if not isinstance(payload, dict):
                raise ValueError("match payload must be a dict")
            rubbers = payload.get("rubbers")
            if not isinstance(rubbers, list):
                raise ValueError("match payload must contain a 'rubbers' list")
            status, received, sha, fetched_at = _validate_summary(
                summary, expected_count=len(rubbers)
            )
            season, start_year = _validate_season_pair(
                key.season, key.season_start_year
            )
            row = cur.execute(
                _UPSERT_TTSTAT_MATCH_SQL,
                {
                    "tie_id": _validate_positive_int32(key.tie_id, name="tie_id"),
                    "season_id": _validate_positive_int32(
                        key.season_id, name="season_id"
                    ),
                    "season": season,
                    "season_start_year": start_year,
                    "gender_scope": _validate_gender_scope(key.gender_scope),
                    "phase": _validate_phase(key.phase),
                    "schedule_home_score": _validate_optional_non_negative_int32(
                        key.schedule_home_score, name="schedule_home_score"
                    ),
                    "schedule_away_score": _validate_optional_non_negative_int32(
                        key.schedule_away_score, name="schedule_away_score"
                    ),
                    "payload": Jsonb(payload),
                    "http_status": status,
                    "received_count": received,
                    "payload_sha256": sha,
                    "fetched_at": fetched_at,
                },
            ).fetchone()
            if row is None:
                blocked.append(key)
    logger.info(
        "sweden_ttstat_matches_landed",
        extra={"landed": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return blocked


def land_ttstat_players_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[int], Any]],
) -> list[int]:
    """Land a chunk of ``ttstat.se`` player bio profiles; return blocked IDs."""
    blocked: list[int] = []
    if not items:
        return blocked
    with connection.transaction(), connection.cursor() as cur:
        for summary, payload in items:
            player_id = summary.key
            if not isinstance(payload, dict):
                raise ValueError("player payload must be a dict")
            full_name = payload.get("full_name")
            expected = 1 if isinstance(full_name, str) and full_name.strip() else 0
            status, received, sha, fetched_at = _validate_summary(
                summary, expected_count=expected
            )
            row = cur.execute(
                _UPSERT_TTSTAT_PLAYER_SQL,
                {
                    "player_id": _validate_positive_int32(player_id, name="player_id"),
                    "payload": Jsonb(payload),
                    "http_status": status,
                    "received_count": received,
                    "payload_sha256": sha,
                    "fetched_at": fetched_at,
                },
            ).fetchone()
            if row is None:
                blocked.append(player_id)
    logger.info(
        "sweden_ttstat_players_landed",
        extra={"landed": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return blocked


def land_sbtf_category_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[SbtfCategoryKey], Any]],
) -> list[SbtfCategoryKey]:
    """Land a chunk of Stupa SBTF category matches arrays; return blocked keys."""
    blocked: list[SbtfCategoryKey] = []
    if not items:
        return blocked
    with connection.transaction(), connection.cursor() as cur:
        for summary, payload in items:
            key = summary.key
            if not isinstance(payload, list):
                raise ValueError("sbtf category matches payload must be a list")
            status, received, sha, fetched_at = _validate_summary(
                summary, expected_count=len(payload)
            )
            row = cur.execute(
                _UPSERT_SBTF_CATEGORY_MATCHES_SQL,
                {
                    "event_category_id": _validate_positive_int32(
                        key.event_category_id, name="event_category_id"
                    ),
                    "event_id": _validate_positive_int32(key.event_id, name="event_id"),
                    "payload": Jsonb(payload),
                    "http_status": status,
                    "received_count": received,
                    "payload_sha256": sha,
                    "fetched_at": fetched_at,
                },
            ).fetchone()
            if row is None:
                blocked.append(key)
    logger.info(
        "sweden_sbtf_category_matches_landed",
        extra={"landed": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return blocked


def land_sbtf_event_participants_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[int], Any]],
) -> list[int]:
    """Land a chunk of Stupa SBTF participant bundles; return blocked event IDs."""
    blocked: list[int] = []
    if not items:
        return blocked
    with connection.transaction(), connection.cursor() as cur:
        for summary, payload in items:
            event_id = summary.key
            if not isinstance(payload, dict):
                raise ValueError("sbtf participants payload must be a dict")
            participants = payload.get("participants")
            if not isinstance(participants, list):
                raise ValueError(
                    "sbtf participants payload must contain 'participants'"
                )
            status, received, sha, fetched_at = _validate_summary(
                summary, expected_count=len(participants)
            )
            row = cur.execute(
                _UPSERT_SBTF_EVENT_PARTICIPANTS_SQL,
                {
                    "event_id": _validate_positive_int32(event_id, name="event_id"),
                    "payload": Jsonb(payload),
                    "http_status": status,
                    "received_count": received,
                    "payload_sha256": sha,
                    "fetched_at": fetched_at,
                },
            ).fetchone()
            if row is None:
                blocked.append(event_id)
    logger.info(
        "sweden_sbtf_event_participants_landed",
        extra={"landed": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return blocked
