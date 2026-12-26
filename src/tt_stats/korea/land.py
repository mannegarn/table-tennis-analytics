"""Transactional PostgreSQL landers and payload counters for ``ingest_korea``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.korea_routes import (
    KSOC_SENIOR_SINGLES_DETAIL_CODES,
    KoreaGender,
    KsocGubun,
    KsocPcntGbn,
    KttpCompetitionType,
    format_kttp_competition_key,
    parse_kttp_competition_key,
    validate_korea_gender,
    validate_korea_year,
    validate_ksoc_detail_class_cd,
    validate_ksoc_gubun,
    validate_ksoc_kind_cd,
    validate_ksoc_slot_token,
    validate_ksoc_to_cd,
    validate_kttp_competition_type,
    validate_kttp_positive_id,
)
from tt_stats.core.logging_config import get_logger
from tt_stats.korea.parse_ksoc import KsocFamily

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


@dataclass(frozen=True, slots=True)
class KsocEventTarget:
    """One discovered KSOC tournament from ``INF201.do``."""

    to_cd: str
    event_name_ko: str
    competition_family: KsocFamily
    edition_number: int | None
    is_finals_split: bool
    start_date: date | None
    end_date: date | None
    venue_ko: str | None
    is_active: bool
    exclusion_reason: str | None
    raw_row: dict[str, Any]


@dataclass(frozen=True, slots=True)
class KsocEventKey:
    """Natural key for one KSOC tournament (divisions or roster fetch)."""

    to_cd: str
    effective_end_date: date | None = None

    @property
    def entity_key(self) -> str:
        return self.to_cd


@dataclass(frozen=True, slots=True)
class KsocDivisionKey:
    """Natural key for one KSOC senior singles division schedule fetch."""

    to_cd: str
    kind_cd: str
    detail_class_cd: str

    @property
    def entity_key(self) -> str:
        return f"{self.to_cd}:{self.kind_cd}:{self.detail_class_cd}"


@dataclass(frozen=True, slots=True)
class KsocMatchKey:
    """Natural key and ``INF306.do`` POST coordinates for one KSOC match."""

    to_cd: str
    kind_cd: str
    detail_class_cd: str
    gubun: KsocGubun
    match_slot_key: str
    pcnt_gbn: KsocPcntGbn = "I"
    rh_cd: str | None = None
    nsl_round: str | None = None
    group_cd: str | None = None
    game_cd: str | None = None
    round_label_ko: str | None = None
    search_vo: tuple[tuple[str, str], ...] = ()

    @property
    def entity_key(self) -> str:
        return f"{self.to_cd}:{self.detail_class_cd}:{self.gubun}:{self.match_slot_key}"

    def search_vo_dict(self) -> dict[str, str]:
        return dict(self.search_vo)


@dataclass(frozen=True, slots=True)
class KttpCompetitionTarget:
    """One discovered KTTP competition from ``get_competition.php``."""

    competition_key: str
    competition_num: int
    competition_type: KttpCompetitionType
    competition_year: int
    competition_name_ko: str
    is_active: bool
    exclusion_reason: str | None
    raw_competition: dict[str, Any]


@dataclass(frozen=True, slots=True)
class KttpCompetitionKey:
    """Natural key and query metadata for one KTTP ``cp_result`` fetch."""

    competition_key: str
    competition_num: int
    competition_type: KttpCompetitionType
    competition_year: int
    competition_name_ko: str

    @property
    def entity_key(self) -> str:
        return self.competition_key


@dataclass(frozen=True, slots=True)
class KttpTeamRosterRecord:
    """One yearly KTTP team roster snapshot ready for ``kttp_team_rosters_raw``."""

    snapshot_year: int
    team_id: int
    gender: KoreaGender
    team_name_ko: str
    payload: dict[str, Any]
    payload_sha256: str
    received_count: int
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class KttpPlayerKey:
    """Natural key and lookup coordinates for one KTTP athlete profile fetch."""

    wr_id: int
    team_id: int
    gender: KoreaGender

    @property
    def entity_key(self) -> str:
        return str(self.wr_id)


# --- Shared payload counters ------------------------------------------------


_DASH_PLACEHOLDERS = frozenset({"-", "\u2014", "\u2013"})


def has_nonzero_score(value: Any) -> bool:
    """Treat ``None``, ``""``, dashes, all-zero strings, and ``0`` as unscored."""
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or cleaned in _DASH_PLACEHOLDERS:
            return False
        return not (cleaned.isascii() and cleaned.isdigit() and int(cleaned) == 0)
    return False


def _optional_clean_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def count_ksoc_divisions_items(payload: Any) -> int:
    """Count active senior singles divisions in a ``fetch_event_divisions`` payload."""
    if not isinstance(payload, dict):
        return 0
    divisions = payload.get("divisions")
    if not isinstance(divisions, list):
        return 0
    return sum(
        1
        for div in divisions
        if isinstance(div, dict)
        and div.get("is_active") is True
        and div.get("detail_class_cd") in KSOC_SENIOR_SINGLES_DETAIL_CODES
    )


def count_ksoc_schedule_matches(payload: Any) -> int:
    """Count parsed schedule rows in a ``ksoc_schedules_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    matches = payload.get("matches")
    if not isinstance(matches, list):
        return 0
    return sum(1 for item in matches if isinstance(item, dict))


def count_ksoc_match_detail(payload: Any) -> int:
    """Return 1 when a match payload has a resolved result, else 0."""
    if not isinstance(payload, dict):
        return 0
    sets = payload.get("sets")
    if isinstance(sets, list) and any(isinstance(s, dict) for s in sets):
        return 1
    p1_tag = _optional_clean_str(payload.get("p1_result_tag"))
    p2_tag = _optional_clean_str(payload.get("p2_result_tag"))
    for tag in (p1_tag, p2_tag):
        if tag and (
            tag.endswith(("승", "패"))
            or any(tok in tag for tok in ("기권", "몰수", "부전", "실격", "부상"))
        ):
            return 1
    if has_nonzero_score(payload.get("p1_sets_raw")) or has_nonzero_score(
        payload.get("p2_sets_raw")
    ):
        return 1
    reason = _optional_clean_str(payload.get("reason_code_ko"))
    if reason is not None and reason not in _DASH_PLACEHOLDERS:
        return 1
    return 0


def count_ksoc_roster_athletes(payload: Any) -> int:
    """Count deduplicated athlete rows in a ``ksoc_rosters_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    athletes = payload.get("athletes")
    if not isinstance(athletes, list):
        return 0
    return sum(1 for item in athletes if isinstance(item, dict))


def count_kttp_results_cards(payload: Any) -> int:
    """Count parsed match cards in a ``kttp_results_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    cards = payload.get("cards")
    if not isinstance(cards, list):
        return 0
    return sum(1 for item in cards if isinstance(item, dict))


def count_kttp_team_roster_players(payload: Any) -> int:
    """Count player entries in a ``kttp_team_rosters_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    players = payload.get("players")
    if not isinstance(players, list):
        return 0
    return sum(1 for item in players if isinstance(item, dict))


def count_kttp_player_profile(payload: Any) -> int:
    """Return 1 when a KTTP player profile has ``name_ko`` plus >=1 bio field."""
    if not isinstance(payload, dict):
        return 0
    if _optional_clean_str(payload.get("name_ko")) is None:
        return 0
    for field_name in (
        "team_name_ko",
        "dob",
        "alma_mater_ko",
        "play_style_ko",
        "racket_ko",
        "rubber_fh_ko",
        "rubber_bh_ko",
    ):
        if _optional_clean_str(payload.get(field_name)) is not None:
            return 1
    height = payload.get("height_cm")
    if isinstance(height, int) and not isinstance(height, bool) and height > 0:
        return 1
    return 0


# --- Summary validation & overwrite-guard helper ----------------------------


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


# --- Transactional landers --------------------------------------------------


def land_discovery_targets(
    connection: Connection[Any],
    ksoc_events: Sequence[KsocEventTarget],
    kttp_competitions: Sequence[KttpCompetitionTarget] = (),
    kttp_team_rosters: Sequence[KttpTeamRosterRecord] = (),
) -> tuple[int, int, int]:
    """Land KSOC event targets, KTTP competition targets, and KTTP yearly team rosters.

    Preserves ``is_active = FALSE`` on rows with an existing non-null
    ``exclusion_reason`` (such as ``no_senior_singles_divisions`` set by
    ``ksoc_divisions.py``) so re-running discovery never re-queues them.
    """
    ksoc_params: list[tuple[Any, ...]] = []
    seen_to_cds: set[str] = set()
    for ev in ksoc_events:
        to_cd = validate_ksoc_to_cd(ev.to_cd)
        if to_cd in seen_to_cds:
            raise ValueError(f"duplicate KSOC to_cd in discovery batch: {to_cd}")
        seen_to_cds.add(to_cd)
        name_ko = _optional_clean_str(ev.event_name_ko)
        if name_ko is None:
            raise ValueError(f"blank event_name_ko for KSOC {to_cd}")
        ksoc_params.append(
            (
                to_cd,
                name_ko,
                ev.competition_family,
                ev.edition_number,
                bool(ev.is_finals_split),
                ev.start_date,
                ev.end_date,
                _optional_clean_str(ev.venue_ko),
                bool(ev.is_active),
                _optional_clean_str(ev.exclusion_reason),
                Jsonb(ev.raw_row),
            )
        )

    kttp_comp_params: list[tuple[Any, ...]] = []
    seen_comp_keys: set[str] = set()
    for comp in kttp_competitions:
        num = validate_kttp_positive_id(comp.competition_num, name="competition_num")
        ctype = validate_kttp_competition_type(comp.competition_type)
        expected_key = format_kttp_competition_key(num, ctype)
        if comp.competition_key != expected_key:
            raise ValueError(
                f"KTTP competition_key {comp.competition_key!r} != {expected_key!r}"
            )
        if expected_key in seen_comp_keys:
            raise ValueError(f"duplicate KTTP competition_key: {expected_key}")
        seen_comp_keys.add(expected_key)
        year = validate_korea_year(comp.competition_year, name="competition_year")
        cname = _optional_clean_str(comp.competition_name_ko)
        if cname is None:
            raise ValueError(f"blank competition_name_ko for KTTP {expected_key}")
        kttp_comp_params.append(
            (
                expected_key,
                num,
                ctype,
                year,
                cname,
                bool(comp.is_active),
                _optional_clean_str(comp.exclusion_reason),
                Jsonb(comp.raw_competition),
            )
        )

    roster_params: list[tuple[Any, ...]] = []
    seen_rosters: set[tuple[int, int]] = set()
    for roster in kttp_team_rosters:
        s_year = validate_korea_year(roster.snapshot_year, name="snapshot_year")
        tid = validate_kttp_positive_id(roster.team_id, name="team_id")
        gender = validate_korea_gender(roster.gender)
        tname = _optional_clean_str(roster.team_name_ko)
        if tname is None:
            raise ValueError(f"blank team_name_ko for KTTP team {tid}")
        if (
            not isinstance(roster.payload_sha256, str)
            or _SHA256_RE.fullmatch(roster.payload_sha256) is None
        ):
            raise ValueError(
                f"invalid payload_sha256 for KTTP team roster {s_year}:{tid}"
            )
        if (
            not isinstance(roster.fetched_at, datetime)
            or roster.fetched_at.tzinfo is None
        ):
            raise ValueError(
                f"timezone-aware fetched_at required for KTTP roster {s_year}:{tid}"
            )
        actual_count = count_kttp_team_roster_players(roster.payload)
        if roster.received_count != actual_count:
            raise ValueError(
                f"KTTP team roster received_count ({roster.received_count}) does not "
                f"match counted players ({actual_count}) for {s_year}:{tid}"
            )
        rkey = (s_year, tid)
        if rkey in seen_rosters:
            raise ValueError(f"duplicate KTTP team roster key: {rkey}")
        seen_rosters.add(rkey)
        roster_params.append(
            (
                s_year,
                tid,
                gender,
                tname,
                Jsonb(roster.payload),
                roster.payload_sha256,
                roster.received_count,
                roster.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        if ksoc_params:
            cursor.executemany(
                """
                INSERT INTO ingest_korea.ksoc_event_targets (
                    to_cd,
                    event_name_ko,
                    competition_family,
                    edition_number,
                    is_finals_split,
                    start_date,
                    end_date,
                    venue_ko,
                    is_active,
                    exclusion_reason,
                    raw_row
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (to_cd) DO UPDATE SET
                    event_name_ko = EXCLUDED.event_name_ko,
                    competition_family = EXCLUDED.competition_family,
                    edition_number = EXCLUDED.edition_number,
                    is_finals_split = EXCLUDED.is_finals_split,
                    start_date = EXCLUDED.start_date,
                    end_date = EXCLUDED.end_date,
                    venue_ko = EXCLUDED.venue_ko,
                    is_active = CASE
                        WHEN NOT EXCLUDED.is_active THEN FALSE
                        WHEN ingest_korea.ksoc_event_targets.exclusion_reason
                             IS NOT NULL
                         AND NOT ingest_korea.ksoc_event_targets.is_active
                         AND ingest_korea.ksoc_event_targets.exclusion_reason
                             NOT IN ('missing_date', 'non_senior_or_out_of_scope')
                         AND NOT starts_with(
                             ingest_korea.ksoc_event_targets.exclusion_reason,
                             'before_start_year:'
                         )
                            THEN FALSE
                        ELSE TRUE
                    END,
                    exclusion_reason = CASE
                        WHEN NOT EXCLUDED.is_active THEN EXCLUDED.exclusion_reason
                        WHEN ingest_korea.ksoc_event_targets.exclusion_reason
                             IS NOT NULL
                         AND NOT ingest_korea.ksoc_event_targets.is_active
                         AND ingest_korea.ksoc_event_targets.exclusion_reason
                             NOT IN ('missing_date', 'non_senior_or_out_of_scope')
                         AND NOT starts_with(
                             ingest_korea.ksoc_event_targets.exclusion_reason,
                             'before_start_year:'
                         )
                            THEN ingest_korea.ksoc_event_targets.exclusion_reason
                        ELSE NULL
                    END,
                    raw_row = EXCLUDED.raw_row,
                    updated_at = now();
                """,
                ksoc_params,
            )

        if kttp_comp_params:
            cursor.executemany(
                """
                INSERT INTO ingest_korea.kttp_competition_targets (
                    competition_key,
                    competition_num,
                    competition_type,
                    competition_year,
                    competition_name_ko,
                    is_active,
                    exclusion_reason,
                    raw_competition
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (competition_key) DO UPDATE SET
                    competition_num = EXCLUDED.competition_num,
                    competition_type = EXCLUDED.competition_type,
                    competition_year = EXCLUDED.competition_year,
                    competition_name_ko = EXCLUDED.competition_name_ko,
                    is_active = CASE
                        WHEN NOT EXCLUDED.is_active THEN FALSE
                        WHEN ingest_korea.kttp_competition_targets.exclusion_reason
                             IS NOT NULL
                         AND NOT ingest_korea.kttp_competition_targets.is_active
                         AND ingest_korea.kttp_competition_targets.exclusion_reason
                             <> 'test_competition'
                            THEN FALSE
                        ELSE TRUE
                    END,
                    exclusion_reason = CASE
                        WHEN NOT EXCLUDED.is_active THEN EXCLUDED.exclusion_reason
                        WHEN ingest_korea.kttp_competition_targets.exclusion_reason
                             IS NOT NULL
                         AND NOT ingest_korea.kttp_competition_targets.is_active
                         AND ingest_korea.kttp_competition_targets.exclusion_reason
                             <> 'test_competition'
                            THEN ingest_korea.kttp_competition_targets.exclusion_reason
                        ELSE NULL
                    END,
                    raw_competition = EXCLUDED.raw_competition,
                    updated_at = now();
                """,
                kttp_comp_params,
            )

        landed_rosters = 0
        if roster_params:
            cursor.executemany(
                """
                INSERT INTO ingest_korea.kttp_team_rosters_raw (
                    snapshot_year,
                    team_id,
                    gender,
                    team_name_ko,
                    payload,
                    payload_sha256,
                    received_count,
                    fetched_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (snapshot_year, team_id) DO UPDATE SET
                    gender = EXCLUDED.gender,
                    team_name_ko = EXCLUDED.team_name_ko,
                    payload = EXCLUDED.payload,
                    payload_sha256 = EXCLUDED.payload_sha256,
                    received_count = EXCLUDED.received_count,
                    fetched_at = EXCLUDED.fetched_at
                WHERE ingest_korea.kttp_team_rosters_raw.received_count = 0
                   OR EXCLUDED.received_count > 0
                RETURNING 1;
                """,
                roster_params,
                returning=True,
            )
            for idx, roster in enumerate(kttp_team_rosters):
                if idx > 0 and not cursor.nextset():
                    break
                if cursor.fetchone() is None:
                    logger.warning(
                        "korea_kttp_team_roster_empty_overwrite_blocked",
                        extra={
                            "snapshot_year": roster.snapshot_year,
                            "team_id": roster.team_id,
                        },
                    )
                else:
                    landed_rosters += 1

    logger.info(
        "korea_discovery_targets_landed",
        extra={
            "ksoc_events": len(ksoc_params),
            "kttp_competitions": len(kttp_comp_params),
            "kttp_team_rosters": landed_rosters,
        },
    )
    return (len(ksoc_params), len(kttp_comp_params), landed_rosters)


def land_ksoc_divisions_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[KsocEventKey], Any]],
) -> list[KsocEventKey]:
    """Upsert discovered KSOC divisions and deactivate 0-senior-singles events."""
    if not items:
        return []

    validated_items: list[
        tuple[FetchSummary[KsocEventKey], str, list[dict[str, Any]]]
    ] = []
    seen_to_cds: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="ksoc divisions")
        to_cd = validate_ksoc_to_cd(summary.key.to_cd)
        if to_cd in seen_to_cds:
            raise ValueError(f"duplicate KSOC to_cd in divisions chunk: {to_cd}")
        seen_to_cds.add(to_cd)
        if not isinstance(payload, dict) or not isinstance(
            payload.get("divisions"), list
        ):
            raise ValueError(
                f"ksoc divisions payload for {to_cd} must be an object "
                "with a 'divisions' list"
            )
        actual_count = count_ksoc_divisions_items(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"ksoc divisions received_count ({summary.received_count}) does not "
                f"match counted active senior singles ({actual_count}) for {to_cd}"
            )
        validated_items.append((summary, to_cd, payload["divisions"]))

    blocked: list[KsocEventKey] = []
    with connection.transaction(), connection.cursor() as cursor:
        for summary, to_cd, divisions in validated_items:
            existing_row = cursor.execute(
                """
                SELECT COUNT(*) FILTER (WHERE is_active)::integer AS active_cnt
                FROM ingest_korea.ksoc_division_targets
                WHERE to_cd = %s;
                """,
                (to_cd,),
            ).fetchone()
            existing_active = int(existing_row["active_cnt"]) if existing_row else 0
            if existing_active > 0 and summary.received_count == 0:
                blocked.append(summary.key)
                logger.warning(
                    "korea_ksoc_divisions_empty_overwrite_blocked",
                    extra={"to_cd": to_cd, "existing_active": existing_active},
                )
                continue

            div_params: list[tuple[Any, ...]] = []
            for div in divisions:
                if not isinstance(div, dict):
                    continue
                kind_cd = validate_ksoc_kind_cd(str(div["kind_cd"]))
                detail_cd = validate_ksoc_detail_class_cd(str(div["detail_class_cd"]))
                div_name = _optional_clean_str(div.get("division_name_ko")) or detail_cd
                raw_gender = div.get("gender")
                gender = (
                    validate_korea_gender(raw_gender)
                    if isinstance(raw_gender, str) and raw_gender
                    else None
                )
                is_active = bool(
                    div.get("is_active") is True
                    and detail_cd in KSOC_SENIOR_SINGLES_DETAIL_CODES
                    and gender in {"M", "F"}
                )
                exclusion_reason = (
                    None
                    if is_active
                    else (
                        _optional_clean_str(div.get("exclusion_reason")) or "excluded"
                    )
                )
                raw_div = div.get("raw_division")
                div_params.append(
                    (
                        to_cd,
                        kind_cd,
                        detail_cd,
                        div_name,
                        gender,
                        is_active,
                        exclusion_reason,
                        Jsonb(raw_div if isinstance(raw_div, dict) else {}),
                        summary.fetched_at,
                    )
                )

            if div_params:
                cursor.executemany(
                    """
                    INSERT INTO ingest_korea.ksoc_division_targets (
                        to_cd,
                        kind_cd,
                        detail_class_cd,
                        division_name_ko,
                        gender,
                        is_active,
                        exclusion_reason,
                        raw_division,
                        updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (to_cd, kind_cd, detail_class_cd) DO UPDATE SET
                        division_name_ko = EXCLUDED.division_name_ko,
                        gender = EXCLUDED.gender,
                        is_active = EXCLUDED.is_active,
                        exclusion_reason = EXCLUDED.exclusion_reason,
                        raw_division = EXCLUDED.raw_division,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    div_params,
                )

            deactivate_reason = _optional_clean_str(
                summary.facts.get("deactivate_reason")
            )
            if summary.received_count == 0 and deactivate_reason is not None:
                cursor.execute(
                    """
                    UPDATE ingest_korea.ksoc_event_targets
                    SET is_active = FALSE,
                        exclusion_reason = %s,
                        updated_at = now()
                    WHERE to_cd = %s;
                    """,
                    (deactivate_reason, to_cd),
                )

    return blocked


def land_ksoc_schedules_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[KsocDivisionKey], Any]],
) -> list[KsocDivisionKey]:
    """Upsert a chunk of ``INF301.do`` schedules with empty-overwrite guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[KsocDivisionKey] = set()
    for summary, payload in items:
        _validate_summary(summary, what="ksoc schedule")
        key = KsocDivisionKey(
            to_cd=validate_ksoc_to_cd(summary.key.to_cd),
            kind_cd=validate_ksoc_kind_cd(summary.key.kind_cd),
            detail_class_cd=validate_ksoc_detail_class_cd(summary.key.detail_class_cd),
        )
        if key in seen_keys:
            raise ValueError(f"duplicate KSOC schedule key in chunk: {key.entity_key}")
        seen_keys.add(key)
        if not isinstance(payload, dict):
            raise ValueError(
                f"ksoc schedule payload for {key.entity_key} must be a JSON object"
            )
        actual_count = count_ksoc_schedule_matches(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"ksoc schedule received_count ({summary.received_count}) does not "
                f"match counted matches ({actual_count}) for {key.entity_key}"
            )
        params.append(
            (
                key.to_cd,
                key.kind_cd,
                key.detail_class_cd,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_korea.ksoc_schedules_raw (
                to_cd,
                kind_cd,
                detail_class_cd,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (to_cd, kind_cd, detail_class_cd) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_korea.ksoc_schedules_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "korea_ksoc_schedule_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]


def land_ksoc_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[KsocMatchKey], Any]],
) -> list[KsocMatchKey]:
    """Upsert a chunk of ``INF306.do`` match scorecards with empty-overwrite guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[str, str, str, str]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="ksoc match")
        to_cd = validate_ksoc_to_cd(summary.key.to_cd)
        detail_cd = validate_ksoc_detail_class_cd(summary.key.detail_class_cd)
        gubun = validate_ksoc_gubun(summary.key.gubun)
        slot_key = validate_ksoc_slot_token(
            summary.key.match_slot_key, name="match_slot_key"
        )
        pk = (to_cd, detail_cd, gubun, slot_key)
        if pk in seen_keys:
            raise ValueError(
                f"duplicate KSOC match key in chunk: {summary.key.entity_key}"
            )
        seen_keys.add(pk)
        if not isinstance(payload, dict):
            raise ValueError(
                f"ksoc match payload for {summary.key.entity_key} must be a JSON object"
            )
        actual_count = count_ksoc_match_detail(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"ksoc match received_count ({summary.received_count}) does not "
                f"match counted result ({actual_count}) for {summary.key.entity_key}"
            )
        params.append(
            (
                to_cd,
                detail_cd,
                gubun,
                slot_key,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_korea.ksoc_matches_raw (
                to_cd,
                detail_class_cd,
                gubun,
                match_slot_key,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (to_cd, detail_class_cd, gubun, match_slot_key) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_korea.ksoc_matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "korea_ksoc_match_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]


def land_ksoc_rosters_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[KsocEventKey], Any]],
) -> list[KsocEventKey]:
    """Upsert ``INF302.do`` full-tournament rosters with empty-overwrite guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_to_cds: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="ksoc roster")
        to_cd = validate_ksoc_to_cd(summary.key.to_cd)
        if to_cd in seen_to_cds:
            raise ValueError(f"duplicate KSOC roster to_cd in chunk: {to_cd}")
        seen_to_cds.add(to_cd)
        if not isinstance(payload, dict):
            raise ValueError(f"ksoc roster payload for {to_cd} must be a JSON object")
        actual_count = count_ksoc_roster_athletes(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"ksoc roster received_count ({summary.received_count}) does not "
                f"match counted athletes ({actual_count}) for {to_cd}"
            )
        params.append(
            (
                to_cd,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_korea.ksoc_rosters_raw (
                to_cd,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (to_cd) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_korea.ksoc_rosters_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "korea_ksoc_roster_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]


def land_kttp_results_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[KttpCompetitionKey], Any]],
) -> list[KttpCompetitionKey]:
    """Upsert a chunk of KTTP ``cp_result`` payloads with empty-overwrite guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="kttp results")
        parse_kttp_competition_key(summary.key.competition_key)
        comp_key = summary.key.competition_key
        if comp_key in seen_keys:
            raise ValueError(f"duplicate KTTP competition_key in chunk: {comp_key}")
        seen_keys.add(comp_key)
        if not isinstance(payload, dict):
            raise ValueError(
                f"kttp results payload for {comp_key} must be a JSON object"
            )
        actual_count = count_kttp_results_cards(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"kttp results received_count ({summary.received_count}) does not "
                f"match counted cards ({actual_count}) for {comp_key}"
            )
        params.append(
            (
                comp_key,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_korea.kttp_results_raw (
                competition_key,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (competition_key) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_korea.kttp_results_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "korea_kttp_results_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]


def land_kttp_players_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[KttpPlayerKey], Any]],
) -> list[KttpPlayerKey]:
    """Upsert a chunk of KTTP athlete profiles with empty-overwrite guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="kttp player")
        wr_id = validate_kttp_positive_id(summary.key.wr_id, name="wr_id")
        team_id = validate_kttp_positive_id(summary.key.team_id, name="team_id")
        gender = validate_korea_gender(summary.key.gender)
        if wr_id in seen_ids:
            raise ValueError(f"duplicate KTTP wr_id in chunk: {wr_id}")
        seen_ids.add(wr_id)
        if not isinstance(payload, dict):
            raise ValueError(
                f"kttp player payload for wr_id={wr_id} must be a JSON object"
            )
        actual_count = count_kttp_player_profile(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"kttp player received_count ({summary.received_count}) does not "
                f"match counted profile ({actual_count}) for wr_id={wr_id}"
            )
        params.append(
            (
                wr_id,
                team_id,
                gender,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_korea.kttp_players_raw (
                wr_id,
                team_id,
                gender,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (wr_id) DO UPDATE SET
                team_id = EXCLUDED.team_id,
                gender = EXCLUDED.gender,
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_korea.kttp_players_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "korea_kttp_player_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]
