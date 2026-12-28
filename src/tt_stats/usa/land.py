"""Transactional PostgreSQL landers and shared keys for ``ingest_usa``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.usa_routes import (
    UsaCategory,
    UsaEventFamily,
    validate_usa_category,
    validate_usa_division_id,
    validate_usa_event_family,
    validate_usa_event_id,
    validate_usa_stage_id,
    validate_usa_tournament_id,
    validate_usa_year,
)
from tt_stats.core.ingest_runs import (
    ENDPOINT_USA_DISCOVER as ENDPOINT_USA_DISCOVER,
)
from tt_stats.core.ingest_runs import (
    ENDPOINT_USA_DRAW as ENDPOINT_USA_DRAW,
)
from tt_stats.core.ingest_runs import (
    ENDPOINT_USA_ROSTER as ENDPOINT_USA_ROSTER,
)
from tt_stats.core.ingest_runs import (
    ENDPOINT_USA_SUMMARY as ENDPOINT_USA_SUMMARY,
)
from tt_stats.core.logging_config import get_logger
from tt_stats.usa.parse import count_finished_matches

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_VALID_STAGE_TYPES = frozenset({"rr", "ko", "empty"})


@dataclass(frozen=True, slots=True)
class TournamentTarget:
    """One discovered US Nationals / US Open row for ``tournament_targets``."""

    tournament_id: int
    event_family: UsaEventFamily
    event_year: int
    tournament_name: str
    city: str | None
    state: str | None
    start_date: date
    end_date: date
    ball_info: str | None
    has_results_link: bool
    is_current_edition: bool
    raw_listing: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TournamentKey:
    """Natural key for tournament-level Omnipong fetches (``t=103`` / ``t=100``)."""

    tournament_id: int
    effective_end_date: date | None = None


@dataclass(frozen=True, slots=True)
class DrawKey:
    """Natural key for one Omnipong ``t=112`` stage draw fetch."""

    tournament_id: int
    ev: int
    st: int
    category: UsaCategory
    dv: int = 0
    event_label: str = ""
    effective_end_date: date | None = None


def has_scored_value(value: Any) -> bool:
    """Return True only for a real non-zero score indicator.

    Treats ``None``, ``""``, ``"0"``, and ``0`` uniformly as unscored so string
    zeros never bypass empty-overwrite guards.
    """
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value > 0
    if isinstance(value, str):
        cleaned = value.strip()
        return bool(cleaned) and cleaned != "0"
    return False


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _validate_date(value: Any, *, name: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date, got {value!r}")
    return value


def _validate_non_blank_text(value: Any, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-blank string, got {value!r}")
    return value.strip()


def _validate_optional_text(value: Any, *, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string or None, got {value!r}")
    cleaned = value.strip()
    return cleaned or None


def _validate_summary[KeyT](summary: FetchSummary[KeyT], *, what: str) -> None:
    if summary.error is not None:
        raise ValueError(f"cannot land a failed {what}: {summary.error}")
    if (
        isinstance(summary.status_code, bool)
        or not isinstance(summary.status_code, int)
        or not (100 <= summary.status_code <= 599)
    ):
        raise ValueError(
            f"summary for {what} has invalid status_code: {summary.status_code!r}"
        )
    if (
        not isinstance(summary.payload_sha256, str)
        or _SHA256_RE.fullmatch(summary.payload_sha256) is None
    ):
        raise ValueError(
            f"summary for {what} has invalid payload_sha256: {summary.payload_sha256!r}"
        )
    if (
        isinstance(summary.received_count, bool)
        or not isinstance(summary.received_count, int)
        or summary.received_count < 0
    ):
        raise ValueError(
            f"summary for {what} has invalid received_count: {summary.received_count!r}"
        )
    if (
        not isinstance(summary.fetched_at, datetime)
        or summary.fetched_at.tzinfo is None
        or summary.fetched_at.utcoffset() is None
    ):
        raise ValueError(
            f"summary for {what} requires timezone-aware fetched_at, "
            f"got {summary.fetched_at!r}"
        )


def _collect_blocked[KeyT](
    cursor: Any,
    items: Sequence[tuple[FetchSummary[KeyT], Any]],
) -> list[FetchSummary[KeyT]]:
    blocked: list[FetchSummary[KeyT]] = []
    for index, (summary, _payload) in enumerate(items):
        if index > 0 and not cursor.nextset():
            break
        if cursor.fetchone() is None:
            blocked.append(summary)
    return blocked


def land_discovery_targets(
    connection: Connection[Any],
    tournaments: Sequence[TournamentTarget],
    *,
    current_event_year: int | None = None,
) -> int:
    """Upsert discovered USA tournament targets into ``ingest_usa.tournament_targets``.

    An empty batch is a safe no-op that preserves existing rows and
    ``is_current_edition`` flags. Filtered ``--years`` runs never clobber
    ``is_current_edition`` unless ``current_event_year`` is present in this
    batch or already in PostgreSQL.
    """
    if not tournaments:
        return 0

    validated_current_year: int | None = (
        validate_usa_year(current_event_year)
        if current_event_year is not None
        else None
    )

    rows: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    batch_years: set[int] = set()

    for target in tournaments:
        tid = validate_usa_tournament_id(target.tournament_id)
        if tid in seen_ids:
            raise ValueError(f"duplicate tournament_id in discovery batch: {tid}")
        seen_ids.add(tid)
        family = validate_usa_event_family(target.event_family)
        ev_year = validate_usa_year(target.event_year)
        batch_years.add(ev_year)
        name = _validate_non_blank_text(target.tournament_name, name="tournament_name")
        city = _validate_optional_text(target.city, name="city")
        state = _validate_optional_text(target.state, name="state")
        start_dt = _validate_date(target.start_date, name="start_date")
        end_dt = _validate_date(target.end_date, name="end_date")
        ball_info = _validate_optional_text(target.ball_info, name="ball_info")
        has_results = _validate_bool(target.has_results_link, name="has_results_link")
        is_current = _validate_bool(
            target.is_current_edition, name="is_current_edition"
        )
        if not isinstance(target.raw_listing, dict):
            raise ValueError(f"tournament {tid} raw_listing must be a JSON object")

        rows.append(
            (
                tid,
                family,
                ev_year,
                name,
                city,
                state,
                start_dt,
                end_dt,
                ball_info,
                has_results,
                is_current,
                Jsonb(target.raw_listing),
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        existing_years = {
            int(row["event_year"])
            for row in cursor.execute(
                "SELECT DISTINCT event_year FROM ingest_usa.tournament_targets;"
            ).fetchall()
        }
        apply_current_flag = validated_current_year is not None and (
            validated_current_year in batch_years
            or validated_current_year in existing_years
        )
        params = [(*row, apply_current_flag) for row in rows]
        cursor.executemany(
            """
            INSERT INTO ingest_usa.tournament_targets (
                tournament_id,
                event_family,
                event_year,
                tournament_name,
                city,
                state,
                start_date,
                end_date,
                ball_info,
                has_results_link,
                is_current_edition,
                raw_listing
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tournament_id) DO UPDATE SET
                event_family = EXCLUDED.event_family,
                event_year = EXCLUDED.event_year,
                tournament_name = EXCLUDED.tournament_name,
                city = COALESCE(
                    EXCLUDED.city,
                    ingest_usa.tournament_targets.city
                ),
                state = COALESCE(
                    EXCLUDED.state,
                    ingest_usa.tournament_targets.state
                ),
                start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date,
                ball_info = COALESCE(
                    EXCLUDED.ball_info,
                    ingest_usa.tournament_targets.ball_info
                ),
                has_results_link = (
                    ingest_usa.tournament_targets.has_results_link
                    OR EXCLUDED.has_results_link
                ),
                is_current_edition = CASE
                    WHEN %s THEN EXCLUDED.is_current_edition
                    ELSE ingest_usa.tournament_targets.is_current_edition
                END,
                raw_listing = EXCLUDED.raw_listing,
                last_seen_at = now();
            """,
            params,
        )
        if apply_current_flag and validated_current_year is not None:
            cursor.execute(
                """
                UPDATE ingest_usa.tournament_targets
                SET is_current_edition = (event_year = %s)
                WHERE is_current_edition IS DISTINCT FROM (event_year = %s);
                """,
                (validated_current_year, validated_current_year),
            )

    logger.info(
        "usa_discovery_targets_landed",
        extra={"tournaments": len(params)},
    )
    return len(params)


def land_summaries_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[TournamentKey], Any]],
) -> list[TournamentKey]:
    """Upsert parsed ``t=103`` summaries and seed senior singles ``draw_targets``.

    An empty summary (``received_count = 0`` senior singles events) never
    overwrites existing non-empty summary data.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    draw_target_rows_by_tid: dict[int, list[tuple[Any, ...]]] = {}
    seen_tids: set[int] = set()

    for summary, payload in items:
        _validate_summary(summary, what="summary")
        tid = validate_usa_tournament_id(summary.key.tournament_id)
        if tid in seen_tids:
            raise ValueError(f"duplicate tournament_id {tid} in summary chunk")
        seen_tids.add(tid)

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("senior_singles_events"), list)
            or not all(
                isinstance(ev_row, dict) for ev_row in payload["senior_singles_events"]
            )
        ):
            raise ValueError(
                f"summary payload for tournament {tid} must be a JSON object "
                "with a 'senior_singles_events' list of JSON objects"
            )
        actual_count = len(payload["senior_singles_events"])
        if summary.received_count != actual_count:
            raise ValueError(
                f"summary received_count ({summary.received_count}) does not "
                f"match senior_singles_events length ({actual_count}) for {tid}"
            )

        raw_params.append(
            (
                tid,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

        target_rows: list[tuple[Any, ...]] = []
        for ev_row in payload["senior_singles_events"]:
            cat = validate_usa_category(str(ev_row["category"]))
            ev = validate_usa_event_id(ev_row["ev"])
            st = validate_usa_stage_id(ev_row["st"])
            dv = validate_usa_division_id(ev_row.get("dv", 0))
            ev_label = _validate_non_blank_text(
                ev_row.get("event_label"), name="event_label"
            )
            target_rows.append(
                (tid, ev, st, cat, dv, ev_label, "Stage 1", 1, "summary")
            )
        draw_target_rows_by_tid[tid] = target_rows

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_usa.summaries_raw (
                tournament_id,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (tournament_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_usa.summaries_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)
        blocked_tids = {summary.key.tournament_id for summary in blocked}

        draw_params: list[tuple[Any, ...]] = []
        for tid, target_rows in draw_target_rows_by_tid.items():
            if tid not in blocked_tids:
                draw_params.extend(target_rows)
        if draw_params:
            cursor.executemany(
                """
                INSERT INTO ingest_usa.draw_targets (
                    tournament_id,
                    ev,
                    st,
                    category,
                    dv,
                    event_label,
                    stage_label,
                    stage_order,
                    discovered_from
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tournament_id, ev, st) DO UPDATE SET
                    category = EXCLUDED.category,
                    dv = EXCLUDED.dv,
                    event_label = EXCLUDED.event_label,
                    last_seen_at = now();
                """,
                draw_params,
            )

    for summary in blocked:
        logger.warning(
            "usa_summary_empty_overwrite_blocked",
            extra={
                "tournament_id": summary.key.tournament_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_rosters_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[TournamentKey], Any]],
) -> list[TournamentKey]:
    """Upsert parsed ``t=100`` rosters into ``ingest_usa.rosters_raw``.

    An empty roster (``received_count = 0`` players) never replaces existing
    non-empty roster data.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_tids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="roster")
        tid = validate_usa_tournament_id(summary.key.tournament_id)
        if tid in seen_tids:
            raise ValueError(f"duplicate tournament_id {tid} in roster chunk")
        seen_tids.add(tid)

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("players"), list)
            or not all(isinstance(row, dict) for row in payload["players"])
        ):
            raise ValueError(
                f"roster payload for tournament {tid} must be a JSON object "
                "with a 'players' list of JSON objects"
            )
        actual_count = len(payload["players"])
        if summary.received_count != actual_count:
            raise ValueError(
                f"roster received_count ({summary.received_count}) does not "
                f"match players length ({actual_count}) for {tid}"
            )
        raw_params.append(
            (
                tid,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_usa.rosters_raw (
                tournament_id,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (tournament_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_usa.rosters_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "usa_roster_empty_overwrite_blocked",
            extra={
                "tournament_id": summary.key.tournament_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_draws_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[DrawKey], Any]],
) -> list[DrawKey]:
    """Upsert parsed ``t=112`` draws and register any discovered follow-up stages.

    Enforces a dual overwrite guard: neither an empty match list nor an
    unscored stub (``finished_matches_count = 0``) can overwrite an existing
    row that already carries finished matches.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    discovered_stages_by_key: dict[tuple[int, int, int], list[tuple[Any, ...]]] = {}
    seen_keys: set[tuple[int, int, int]] = set()

    for summary, payload in items:
        _validate_summary(summary, what="draw")
        tid = validate_usa_tournament_id(summary.key.tournament_id)
        ev = validate_usa_event_id(summary.key.ev)
        st = validate_usa_stage_id(summary.key.st)
        cat = validate_usa_category(summary.key.category)
        if (tid, ev, st) in seen_keys:
            raise ValueError(f"duplicate draw key ({tid}, {ev}, {st}) in chunk")
        seen_keys.add((tid, ev, st))

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("matches"), list)
            or not all(isinstance(row, dict) for row in payload["matches"])
        ):
            raise ValueError(
                f"draw payload for ({tid}, {ev}, {st}) must be a JSON object "
                "with a 'matches' list of JSON objects"
            )
        stage_type = payload.get("stage_type")
        if not isinstance(stage_type, str) or stage_type not in _VALID_STAGE_TYPES:
            raise ValueError(
                f"draw payload for ({tid}, {ev}, {st}) has invalid stage_type: "
                f"{stage_type!r}"
            )
        actual_count = len(payload["matches"])
        if summary.received_count != actual_count:
            raise ValueError(
                f"draw received_count ({summary.received_count}) does not "
                f"match matches length ({actual_count}) for ({tid}, {ev}, {st})"
            )
        finished_count = count_finished_matches(payload["matches"])

        raw_params.append(
            (
                tid,
                ev,
                st,
                cat,
                stage_type,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                finished_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

        event_label = (
            _validate_optional_text(payload.get("event_label"), name="event_label")
            or summary.key.event_label
            or ("Men's Singles" if cat == "MS" else "Women's Singles")
        )
        stage_rows: list[tuple[Any, ...]] = []
        raw_stages = payload.get("stages")
        if isinstance(raw_stages, list):
            for s_row in raw_stages:
                if not isinstance(s_row, dict):
                    continue
                s_ev = validate_usa_event_id(s_row["ev"])
                s_st = validate_usa_stage_id(s_row["st"])
                s_dv = validate_usa_division_id(s_row.get("dv", 0))
                s_label = _validate_non_blank_text(
                    s_row.get("stage_label") or f"Stage {s_st}",
                    name="stage_label",
                )
                s_order = int(s_row.get("stage_order") or 1)
                if s_ev == ev:
                    stage_rows.append(
                        (
                            tid,
                            s_ev,
                            s_st,
                            cat,
                            s_dv,
                            event_label,
                            s_label,
                            max(1, s_order),
                            "draw",
                        )
                    )
        discovered_stages_by_key[(tid, ev, st)] = stage_rows

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_usa.draws_raw (
                tournament_id,
                ev,
                st,
                category,
                stage_type,
                payload,
                http_status,
                received_count,
                finished_matches_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tournament_id, ev, st) DO UPDATE SET
                category = EXCLUDED.category,
                stage_type = EXCLUDED.stage_type,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                finished_matches_count = EXCLUDED.finished_matches_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE (
                ingest_usa.draws_raw.finished_matches_count = 0
                OR EXCLUDED.finished_matches_count > 0
            )
              AND (
                ingest_usa.draws_raw.received_count = 0
                OR EXCLUDED.received_count > 0
            )
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)
        blocked_keys = {(s.key.tournament_id, s.key.ev, s.key.st) for s in blocked}

        stage_params: list[tuple[Any, ...]] = []
        for draw_tuple, stage_rows in discovered_stages_by_key.items():
            if draw_tuple not in blocked_keys:
                stage_params.extend(stage_rows)
        if stage_params:
            cursor.executemany(
                """
                INSERT INTO ingest_usa.draw_targets (
                    tournament_id,
                    ev,
                    st,
                    category,
                    dv,
                    event_label,
                    stage_label,
                    stage_order,
                    discovered_from
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tournament_id, ev, st) DO UPDATE SET
                    stage_label = EXCLUDED.stage_label,
                    stage_order = EXCLUDED.stage_order,
                    last_seen_at = now();
                """,
                stage_params,
            )

    for summary in blocked:
        logger.warning(
            "usa_draw_empty_overwrite_blocked",
            extra={
                "tournament_id": summary.key.tournament_id,
                "ev": summary.key.ev,
                "st": summary.key.st,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]
