"""Transactional PostgreSQL landers and payload counters for ``ingest_russia``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.russia_api import (
    FntrDisciplineKind,
    FntrEventFamily,
    classify_fntr_discipline,
    is_senior_age_group,
)
from tt_stats.core.clients.russia_routes import (
    FntrStageType,
    validate_plnt_sex_id,
    validate_russia_positive_id,
    validate_russia_year,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


@dataclass(frozen=True, slots=True)
class PlntTarget:
    """One discovered PLNT ``(season_id, league_id, sex_id)`` target."""

    season_id: int
    league_id: int
    sex_id: int
    season_name: str
    season_start_year: int
    season_end_year: int
    league_name: str
    sex_name: str
    is_current_season: bool
    raw_filter_meta: dict[str, Any]


@dataclass(frozen=True, slots=True)
class PlntKey:
    """Natural key for one PLNT ``results/get`` payload."""

    season_id: int
    league_id: int
    sex_id: int

    @property
    def entity_key(self) -> str:
        return f"{self.season_id}:{self.league_id}:{self.sex_id}"


@dataclass(frozen=True, slots=True)
class FntrEventTarget:
    """One discovered senior national flagship FNTR championship."""

    championship_id: int
    title: str
    short_title: str | None
    event_family: FntrEventFamily
    arrival_date: date | None
    start_date: date | None
    finish_date: date | None
    city: str | None
    region: str | None
    raw_catalog_item: dict[str, Any]


@dataclass(frozen=True, slots=True)
class FntrEventKey:
    """Natural key and effective end date for one FNTR championship detail fetch."""

    championship_id: int
    effective_end_date: date | None = None

    @property
    def entity_key(self) -> str:
        return str(self.championship_id)


@dataclass(frozen=True, slots=True)
class FntrDisciplineTarget:
    """One senior FNTR discipline extracted from ``/api/fntr/championship/{id}``."""

    championship_id: int
    discipline_id: int
    discipline_name: str
    discipline_kind: FntrDisciplineKind
    has_group_stage: bool
    final_stages: tuple[dict[str, Any], ...]
    is_active: bool
    exclusion_reason: str | None


@dataclass(frozen=True, slots=True)
class FntrDisciplineKey:
    """Natural key for one FNTR discipline participants fetch."""

    championship_id: int
    discipline_id: int

    @property
    def entity_key(self) -> str:
        return f"{self.championship_id}:{self.discipline_id}"


@dataclass(frozen=True, slots=True)
class FntrScheduleKey:
    """Natural key for one FNTR discipline stage schedule fetch."""

    championship_id: int
    discipline_id: int
    stage_type: FntrStageType
    stage_id: int

    @property
    def entity_key(self) -> str:
        return (
            f"{self.championship_id}:{self.discipline_id}:"
            f"{self.stage_type}:{self.stage_id}"
        )


@dataclass(frozen=True, slots=True)
class FntrGamePageKey:
    """Natural key and parent coordinates for one FNTR ``v2/game-page/{id}`` fetch."""

    game_id: int
    championship_id: int
    discipline_id: int
    stage_id: int

    @property
    def entity_key(self) -> str:
        return str(self.game_id)


@dataclass(frozen=True, slots=True)
class FntrMeetingsKey:
    """Natural key for one FNTR ``/player/{id}/meetings?year={Y}`` fetch."""

    player_id: int
    year: int

    @property
    def entity_key(self) -> str:
        return f"{self.player_id}:{self.year}"


# --- Shared payload counters & extractors -----------------------------------


def _has_nonzero_score(value: Any) -> bool:
    """Return True when a score value represents a played or walkover result."""
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        cleaned = value.strip()
        return bool(cleaned) and cleaned != "0"
    return False


def count_plnt_results_items(payload: Any) -> int:
    """Count rubbers (plus scored/walkover ties without games) in PLNT results."""
    if not isinstance(payload, dict):
        return 0
    results = payload.get("results")
    if not isinstance(results, dict):
        return 0

    total = 0
    for ties in results.values():
        if not isinstance(ties, list):
            continue
        for tie in ties:
            if not isinstance(tie, dict):
                continue
            games = tie.get("games")
            if isinstance(games, list) and games:
                total += sum(1 for game in games if isinstance(game, dict))
                continue
            if _has_nonzero_score(tie.get("count_wins_a")) or _has_nonzero_score(
                tie.get("count_wins_b")
            ):
                total += 1
    return total


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _optional_clean_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def extract_fntr_senior_disciplines(
    championship_id: int,
    payload: Any,
) -> list[FntrDisciplineTarget]:
    """Extract and classify Senior disciplines from a ``championship/{id}`` payload.

    Strictly filters ``age_group_disciplines`` via ``is_senior_age_group``,
    unions disciplines across ``participants``, ``group_stage``, and
    ``final_stage``, and deactivates Doubles, Mixed Doubles, and ITTF Mixed
    Team (e.g. ``Командный разряд`` on 1333 and 1688) before downstream fetches.
    """
    validated_champ = validate_russia_positive_id(
        championship_id, name="championship_id"
    )
    if not isinstance(payload, dict):
        return []
    age_groups = payload.get("age_group_disciplines")
    if not isinstance(age_groups, list):
        return []

    names_by_id: dict[int, str] = {}
    has_group_by_id: dict[int, bool] = {}
    stages_by_id: dict[int, dict[int, dict[str, Any]]] = {}

    def _register(raw_disc: Any) -> int | None:
        if not isinstance(raw_disc, dict):
            return None
        raw_id = raw_disc.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            return None
        disc_id = validate_russia_positive_id(raw_id, name="discipline_id")
        clean_name = _optional_clean_str(raw_disc.get("name"))
        if clean_name and disc_id not in names_by_id:
            names_by_id[disc_id] = clean_name
        has_group_by_id.setdefault(disc_id, False)
        stages_by_id.setdefault(disc_id, {})
        return disc_id

    for age_group in age_groups:
        if not is_senior_age_group(age_group):
            continue

        final_stage_list = age_group.get("final_stage")
        if isinstance(final_stage_list, list):
            for fs_disc in final_stage_list:
                disc_id = _register(fs_disc)
                if disc_id is None:
                    continue
                raw_stages = fs_disc.get("stages")
                if not isinstance(raw_stages, list):
                    continue
                for raw_stage in raw_stages:
                    if not isinstance(raw_stage, dict):
                        continue
                    raw_sid = raw_stage.get("id")
                    if (
                        isinstance(raw_sid, bool)
                        or not isinstance(raw_sid, int)
                        or raw_sid <= 0
                    ):
                        continue
                    stage_id = validate_russia_positive_id(raw_sid, name="stage_id")
                    stages_by_id[disc_id][stage_id] = {
                        "stage_id": stage_id,
                        "name": _optional_clean_str(raw_stage.get("name")),
                        "place_from": _optional_int(raw_stage.get("place_from")),
                        "place_to": _optional_int(raw_stage.get("place_to")),
                        "order": _optional_int(raw_stage.get("order")),
                        "is_group_stage": raw_stage.get("is_group_stage") is True,
                    }

        group_stage_list = age_group.get("group_stage")
        if isinstance(group_stage_list, list):
            for gs_disc in group_stage_list:
                disc_id = _register(gs_disc)
                if disc_id is not None:
                    has_group_by_id[disc_id] = True

        participants_list = age_group.get("participants")
        if isinstance(participants_list, list):
            for part_disc in participants_list:
                _register(part_disc)

    disciplines: list[FntrDisciplineTarget] = []
    for disc_id in sorted(has_group_by_id):
        disc_name = names_by_id.get(disc_id, f"Discipline {disc_id}")
        kind, is_active, exclusion_reason = classify_fntr_discipline(disc_name)
        ordered_stages = tuple(
            sorted(
                stages_by_id[disc_id].values(),
                key=lambda item: (
                    item["order"] if item["order"] is not None else 10**9,
                    item["stage_id"],
                ),
            )
        )
        disciplines.append(
            FntrDisciplineTarget(
                championship_id=validated_champ,
                discipline_id=disc_id,
                discipline_name=disc_name,
                discipline_kind=kind,
                has_group_stage=has_group_by_id[disc_id],
                final_stages=ordered_stages,
                is_active=is_active,
                exclusion_reason=exclusion_reason,
            )
        )
    return disciplines


def count_fntr_championship_disciplines(championship_id: int, payload: Any) -> int:
    """Count extracted Senior disciplines in one FNTR championship detail payload."""
    return len(extract_fntr_senior_disciplines(championship_id, payload))


def count_fntr_participants(payload: Any) -> int:
    """Count participant entries (players or teams) in one FNTR participants array."""
    if not isinstance(payload, list):
        return 0
    return sum(1 for item in payload if isinstance(item, dict))


def count_fntr_schedule_items(payload: Any) -> int:
    """Count games/series across final bracket sections or group tables."""
    if not isinstance(payload, list):
        return 0

    total = 0
    for elem in payload:
        if not isinstance(elem, dict):
            continue

        section_total = 0
        table = elem.get("table")
        if isinstance(table, dict) and isinstance(table.get("sections"), list):
            for section in table["sections"]:
                if not isinstance(section, dict):
                    continue
                rounds = section.get("rounds")
                if not isinstance(rounds, list):
                    continue
                for rnd in rounds:
                    if not isinstance(rnd, dict):
                        continue
                    games = rnd.get("games")
                    if isinstance(games, list):
                        section_total += sum(
                            1 for game in games if isinstance(game, dict)
                        )
                    series = rnd.get("series")
                    if isinstance(series, list):
                        section_total += sum(
                            1 for ser in series if isinstance(ser, dict)
                        )
        if section_total > 0:
            total += section_total
            continue

        groups = elem.get("groups")
        if isinstance(groups, list):
            group_total = 0
            for grp in groups:
                if not isinstance(grp, dict):
                    continue
                rows = grp.get("table")
                if not isinstance(rows, list):
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    games = row.get("games")
                    if isinstance(games, list):
                        group_total += sum(
                            1 for game in games if isinstance(game, dict)
                        )
                    series = row.get("series")
                    if isinstance(series, list):
                        group_total += sum(1 for ser in series if isinstance(ser, dict))
            if group_total > 0:
                total += group_total
                continue

        top_games = elem.get("games")
        if isinstance(top_games, list):
            total += sum(1 for game in top_games if isinstance(game, dict))

    return total


def count_fntr_game_page_sets(payload: Any) -> int:
    """Count sets on one ``v2/game-page/{id}`` payload (or 1 for a scored walkover)."""
    if not isinstance(payload, dict):
        return 0
    score = payload.get("score")
    if isinstance(score, dict):
        sets = score.get("sets")
        if isinstance(sets, list) and sets:
            return sum(1 for item in sets if isinstance(item, dict))
        meta = payload.get("meta")
        players = payload.get("players")
        if (
            isinstance(meta, dict)
            and isinstance(meta.get("game_id"), int)
            and not isinstance(meta.get("game_id"), bool)
            and isinstance(players, dict)
            and (
                _has_nonzero_score(score.get("score_a"))
                or _has_nonzero_score(score.get("score_b"))
            )
        ):
            return 1
    return 0


def count_fntr_meetings_events(payload: Any) -> int:
    """Count event blocks in one ``/player/{id}/meetings?year={Y}`` payload."""
    if not isinstance(payload, dict):
        return 0
    data = payload.get("data")
    if not isinstance(data, list):
        return 0
    return sum(1 for item in data if isinstance(item, dict))


def count_fntr_player_profile(payload: Any) -> int:
    """Return 1 for a populated ``/api/fntr/player/{id}`` profile, else 0."""
    if not isinstance(payload, dict):
        return 0
    first_name = _optional_clean_str(payload.get("first_name"))
    last_name = _optional_clean_str(payload.get("last_name"))
    if first_name or last_name:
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
    plnt_targets: Sequence[PlntTarget],
    fntr_events: Sequence[FntrEventTarget],
    *,
    championships_payload: list[dict[str, Any]] | None = None,
    championships_sha256: str | None = None,
    championships_fetched_at: datetime | None = None,
    reset_current_season: bool = True,
) -> tuple[int, int]:
    """Land discovered PLNT targets, FNTR catalog snapshot, and FNTR event targets.

    Preserves ``is_active = FALSE`` on rows with a non-null ``exclusion_reason``
    so re-running discovery never re-queues confirmed exclusions or empty
    historical shells. Only clears prior ``is_current_season`` flags on
    unfiltered runs (``reset_current_season=True``).
    """
    plnt_params: list[tuple[Any, ...]] = []
    seen_plnt: set[tuple[int, int, int]] = set()
    for target in plnt_targets:
        season_id = validate_russia_positive_id(target.season_id, name="season_id")
        league_id = validate_russia_positive_id(target.league_id, name="league_id")
        sex_id = validate_plnt_sex_id(target.sex_id)
        key = (season_id, league_id, sex_id)
        if key in seen_plnt:
            raise ValueError(f"duplicate plnt target key: {key}")
        seen_plnt.add(key)
        plnt_params.append(
            (
                season_id,
                league_id,
                sex_id,
                target.season_name.strip(),
                validate_russia_year(
                    target.season_start_year, name="season_start_year"
                ),
                validate_russia_year(target.season_end_year, name="season_end_year"),
                target.league_name.strip(),
                target.sex_name.strip(),
                bool(target.is_current_season),
                Jsonb(target.raw_filter_meta),
            )
        )

    event_params: list[tuple[Any, ...]] = []
    seen_events: set[int] = set()
    for ev in fntr_events:
        champ_id = validate_russia_positive_id(
            ev.championship_id, name="championship_id"
        )
        if champ_id in seen_events:
            raise ValueError(f"duplicate fntr championship_id: {champ_id}")
        seen_events.add(champ_id)
        event_params.append(
            (
                champ_id,
                ev.title.strip(),
                ev.short_title.strip() if ev.short_title else None,
                ev.event_family,
                ev.arrival_date,
                ev.start_date,
                ev.finish_date,
                ev.city.strip() if ev.city else None,
                ev.region.strip() if ev.region else None,
                Jsonb(ev.raw_catalog_item),
            )
        )

    if championships_payload is not None:
        if not isinstance(championships_payload, list):
            raise ValueError("championships_payload must be a list of objects")
        if (
            not isinstance(championships_sha256, str)
            or _SHA256_RE.fullmatch(championships_sha256) is None
        ):
            raise ValueError(f"invalid championships_sha256: {championships_sha256!r}")
        if (
            not isinstance(championships_fetched_at, datetime)
            or championships_fetched_at.tzinfo is None
        ):
            raise ValueError("championships_fetched_at must be timezone-aware")

    with connection.transaction(), connection.cursor() as cursor:
        if plnt_params:
            if reset_current_season:
                cursor.execute(
                    """
                    UPDATE ingest_russia.plnt_targets
                    SET is_current_season = FALSE,
                        updated_at = now()
                    WHERE is_current_season;
                    """
                )
            cursor.executemany(
                """
                INSERT INTO ingest_russia.plnt_targets (
                    season_id,
                    league_id,
                    sex_id,
                    season_name,
                    season_start_year,
                    season_end_year,
                    league_name,
                    sex_name,
                    is_current_season,
                    is_active,
                    raw_filter_meta
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE, %s)
                ON CONFLICT (season_id, league_id, sex_id) DO UPDATE SET
                    season_name = EXCLUDED.season_name,
                    season_start_year = EXCLUDED.season_start_year,
                    season_end_year = EXCLUDED.season_end_year,
                    league_name = EXCLUDED.league_name,
                    sex_name = EXCLUDED.sex_name,
                    is_current_season = CASE
                        WHEN %s THEN EXCLUDED.is_current_season
                        ELSE ingest_russia.plnt_targets.is_current_season
                    END,
                    is_active = CASE
                        WHEN ingest_russia.plnt_targets.exclusion_reason IS NOT NULL
                            THEN FALSE
                        ELSE TRUE
                    END,
                    raw_filter_meta = EXCLUDED.raw_filter_meta,
                    updated_at = now();
                """,
                [(*row, reset_current_season) for row in plnt_params],
            )

        if championships_payload is not None:
            cursor.execute(
                """
                INSERT INTO ingest_russia.fntr_championships_raw (
                    snapshot_key,
                    payload,
                    payload_sha256,
                    received_count,
                    fetched_at
                )
                VALUES ('catalog', %s, %s, %s, %s)
                ON CONFLICT (snapshot_key) DO UPDATE SET
                    payload = EXCLUDED.payload,
                    payload_sha256 = EXCLUDED.payload_sha256,
                    received_count = EXCLUDED.received_count,
                    fetched_at = EXCLUDED.fetched_at
                WHERE ingest_russia.fntr_championships_raw.received_count = 0
                   OR EXCLUDED.received_count > 0;
                """,
                (
                    Jsonb(championships_payload),
                    championships_sha256,
                    len(championships_payload),
                    championships_fetched_at,
                ),
            )

        if event_params:
            cursor.executemany(
                """
                INSERT INTO ingest_russia.fntr_event_targets (
                    championship_id,
                    title,
                    short_title,
                    event_family,
                    arrival_date,
                    start_date,
                    finish_date,
                    city,
                    region,
                    is_active,
                    raw_catalog_item
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE, %s)
                ON CONFLICT (championship_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    short_title = EXCLUDED.short_title,
                    event_family = EXCLUDED.event_family,
                    arrival_date = EXCLUDED.arrival_date,
                    start_date = EXCLUDED.start_date,
                    finish_date = EXCLUDED.finish_date,
                    city = EXCLUDED.city,
                    region = EXCLUDED.region,
                    is_active = CASE
                        WHEN ingest_russia.fntr_event_targets.exclusion_reason
                            IS NOT NULL
                            THEN FALSE
                        ELSE TRUE
                    END,
                    raw_catalog_item = EXCLUDED.raw_catalog_item,
                    updated_at = now();
                """,
                event_params,
            )

    logger.info(
        "russia_discovery_targets_landed",
        extra={
            "plnt_targets": len(plnt_params),
            "fntr_events": len(event_params),
            "catalog_rows": len(championships_payload)
            if championships_payload is not None
            else 0,
        },
    )
    return (len(plnt_params), len(event_params))


def land_plnt_results_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[PlntKey], Any]],
) -> list[PlntKey]:
    """Upsert a chunk of PLNT ``results/get`` payloads with empty-overwrite guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[PlntKey] = set()
    for summary, payload in items:
        _validate_summary(summary, what="plnt results")
        key = PlntKey(
            season_id=validate_russia_positive_id(
                summary.key.season_id, name="season_id"
            ),
            league_id=validate_russia_positive_id(
                summary.key.league_id, name="league_id"
            ),
            sex_id=validate_plnt_sex_id(summary.key.sex_id),
        )
        if key in seen_keys:
            raise ValueError(f"duplicate plnt key in chunk: {key.entity_key}")
        seen_keys.add(key)

        if not isinstance(payload, dict):
            raise ValueError(
                f"plnt results payload for {key.entity_key} must be a JSON object"
            )
        actual_count = count_plnt_results_items(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"plnt results received_count ({summary.received_count}) does not "
                f"match counted items ({actual_count}) for {key.entity_key}"
            )
        params.append(
            (
                key.season_id,
                key.league_id,
                key.sex_id,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_russia.plnt_results_raw (
                season_id,
                league_id,
                sex_id,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season_id, league_id, sex_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_russia.plnt_results_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "russia_plnt_results_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_fntr_details_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[FntrEventKey], Any]],
) -> list[FntrEventKey]:
    """Upsert FNTR championship detail payloads, discipline targets, and shell flags.

    Verifies ``summary.received_count`` against ``extract_fntr_senior_disciplines``,
    enforces empty-overwrite protection, and only deactivates empty historical
    shells when no populated detail payload already exists.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    disc_by_champ: dict[int, list[FntrDisciplineTarget]] = {}
    deactivate_candidates: list[tuple[str, int]] = []
    seen_ids: set[int] = set()

    for summary, payload in items:
        _validate_summary(summary, what="fntr championship detail")
        champ_id = validate_russia_positive_id(
            summary.key.championship_id, name="championship_id"
        )
        if champ_id in seen_ids:
            raise ValueError(f"duplicate championship_id in chunk: {champ_id}")
        seen_ids.add(champ_id)

        if not isinstance(payload, dict):
            raise ValueError(
                f"fntr championship detail payload for {champ_id} must be a JSON object"
            )
        disciplines = extract_fntr_senior_disciplines(champ_id, payload)
        actual_count = len(disciplines)
        if summary.received_count != actual_count:
            raise ValueError(
                f"fntr championship detail received_count ({summary.received_count}) "
                f"does not match extracted disciplines ({actual_count}) for {champ_id}"
            )

        raw_params.append(
            (
                champ_id,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )
        if disciplines:
            disc_by_champ[champ_id] = disciplines

        deactivate_reason = summary.facts.get("deactivate_reason")
        if deactivate_reason is not None:
            if not isinstance(deactivate_reason, str) or not deactivate_reason.strip():
                raise ValueError(
                    f"invalid deactivate_reason for {champ_id}: {deactivate_reason!r}"
                )
            deactivate_candidates.append((deactivate_reason.strip(), champ_id))

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_russia.fntr_championship_details_raw (
                championship_id,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (championship_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_russia.fntr_championship_details_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)
        blocked_ids = {summary.key.championship_id for summary in blocked}

        disc_params: list[tuple[Any, ...]] = []
        for champ_id, disciplines in disc_by_champ.items():
            if champ_id in blocked_ids:
                continue
            for disc in disciplines:
                disc_params.append(
                    (
                        disc.championship_id,
                        disc.discipline_id,
                        disc.discipline_name,
                        disc.discipline_kind,
                        disc.has_group_stage,
                        Jsonb(list(disc.final_stages)),
                        disc.is_active,
                        disc.exclusion_reason,
                    )
                )

        if disc_params:
            cursor.executemany(
                """
                INSERT INTO ingest_russia.fntr_discipline_targets (
                    championship_id,
                    discipline_id,
                    discipline_name,
                    discipline_kind,
                    has_group_stage,
                    final_stages,
                    is_active,
                    exclusion_reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (championship_id, discipline_id) DO UPDATE SET
                    discipline_name = EXCLUDED.discipline_name,
                    discipline_kind = EXCLUDED.discipline_kind,
                    has_group_stage = EXCLUDED.has_group_stage,
                    final_stages = EXCLUDED.final_stages,
                    is_active = EXCLUDED.is_active,
                    exclusion_reason = EXCLUDED.exclusion_reason,
                    updated_at = now();
                """,
                disc_params,
            )

        active_deactivations = [
            (reason, champ_id, champ_id)
            for reason, champ_id in deactivate_candidates
            if champ_id not in blocked_ids
        ]
        if active_deactivations:
            cursor.executemany(
                """
                UPDATE ingest_russia.fntr_event_targets
                SET is_active = FALSE,
                    exclusion_reason = %s,
                    updated_at = now()
                WHERE championship_id = %s
                  AND NOT EXISTS (
                      SELECT 1
                      FROM ingest_russia.fntr_championship_details_raw AS r
                      WHERE r.championship_id = %s
                        AND r.received_count > 0
                  );
                """,
                active_deactivations,
            )

    for reason, champ_id, _ in active_deactivations:
        logger.info(
            "russia_fntr_event_deactivated_empty_shell",
            extra={"championship_id": champ_id, "exclusion_reason": reason},
        )
    for summary in blocked:
        logger.warning(
            "russia_fntr_details_empty_overwrite_blocked",
            extra={
                "championship_id": summary.key.championship_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_fntr_participants_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[FntrDisciplineKey], Any]],
) -> list[FntrDisciplineKey]:
    """Upsert a chunk of FNTR discipline participant arrays."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[FntrDisciplineKey] = set()
    for summary, payload in items:
        _validate_summary(summary, what="fntr participants")
        key = FntrDisciplineKey(
            championship_id=validate_russia_positive_id(
                summary.key.championship_id, name="championship_id"
            ),
            discipline_id=validate_russia_positive_id(
                summary.key.discipline_id, name="discipline_id"
            ),
        )
        if key in seen_keys:
            raise ValueError(f"duplicate participants key in chunk: {key.entity_key}")
        seen_keys.add(key)

        if not isinstance(payload, list):
            raise ValueError(
                f"fntr participants payload for {key.entity_key} must be a JSON array"
            )
        actual_count = count_fntr_participants(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"fntr participants received_count ({summary.received_count}) does not "
                f"match payload count ({actual_count}) for {key.entity_key}"
            )
        params.append(
            (
                key.championship_id,
                key.discipline_id,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_russia.fntr_participants_raw (
                championship_id,
                discipline_id,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (championship_id, discipline_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_russia.fntr_participants_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "russia_fntr_participants_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_fntr_schedules_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[FntrScheduleKey], Any]],
) -> list[FntrScheduleKey]:
    """Upsert a chunk of FNTR group or final stage schedule arrays."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[FntrScheduleKey] = set()
    for summary, payload in items:
        _validate_summary(summary, what="fntr schedule")
        champ_id = validate_russia_positive_id(
            summary.key.championship_id, name="championship_id"
        )
        disc_id = validate_russia_positive_id(
            summary.key.discipline_id, name="discipline_id"
        )
        stage_type = summary.key.stage_type
        stage_id = summary.key.stage_id
        if stage_type == "group":
            if isinstance(stage_id, bool) or stage_id != 0:
                raise ValueError(
                    f"group schedule requires stage_id=0, got {stage_id!r}"
                )
        elif stage_type == "final":
            stage_id = validate_russia_positive_id(stage_id, name="stage_id")
        else:
            raise ValueError(f"invalid stage_type: {stage_type!r}")

        key = FntrScheduleKey(champ_id, disc_id, stage_type, stage_id)
        if key in seen_keys:
            raise ValueError(f"duplicate schedule key in chunk: {key.entity_key}")
        seen_keys.add(key)

        if not isinstance(payload, list):
            raise ValueError(
                f"fntr schedule payload for {key.entity_key} must be a JSON array"
            )
        actual_count = count_fntr_schedule_items(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"fntr schedule received_count ({summary.received_count}) does not "
                f"match counted items ({actual_count}) for {key.entity_key}"
            )
        params.append(
            (
                key.championship_id,
                key.discipline_id,
                key.stage_type,
                key.stage_id,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_russia.fntr_schedules_raw (
                championship_id,
                discipline_id,
                stage_type,
                stage_id,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (championship_id, discipline_id, stage_type, stage_id)
            DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_russia.fntr_schedules_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "russia_fntr_schedules_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_fntr_game_pages_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[FntrGamePageKey], Any]],
) -> list[FntrGamePageKey]:
    """Upsert a chunk of FNTR ``v2/game-page/{id}`` payloads."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="fntr game page")
        game_id = validate_russia_positive_id(summary.key.game_id, name="game_id")
        champ_id = validate_russia_positive_id(
            summary.key.championship_id, name="championship_id"
        )
        disc_id = validate_russia_positive_id(
            summary.key.discipline_id, name="discipline_id"
        )
        stage_id = validate_russia_positive_id(summary.key.stage_id, name="stage_id")
        if game_id in seen_ids:
            raise ValueError(f"duplicate game_id in chunk: {game_id}")
        seen_ids.add(game_id)

        if not isinstance(payload, dict):
            raise ValueError(
                f"fntr game page payload for {game_id} must be a JSON object"
            )
        actual_count = count_fntr_game_page_sets(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"fntr game page received_count ({summary.received_count}) does not "
                f"match counted sets ({actual_count}) for game_id={game_id}"
            )
        params.append(
            (
                game_id,
                champ_id,
                disc_id,
                stage_id,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_russia.fntr_game_pages_raw (
                game_id,
                championship_id,
                discipline_id,
                stage_id,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (game_id) DO UPDATE SET
                championship_id = EXCLUDED.championship_id,
                discipline_id = EXCLUDED.discipline_id,
                stage_id = EXCLUDED.stage_id,
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_russia.fntr_game_pages_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "russia_fntr_game_page_empty_overwrite_blocked",
            extra={
                "game_id": summary.key.game_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_fntr_meetings_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[FntrMeetingsKey], Any]],
) -> list[FntrMeetingsKey]:
    """Upsert a chunk of FNTR ``/player/{id}/meetings?year={Y}`` payloads."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[FntrMeetingsKey] = set()
    for summary, payload in items:
        _validate_summary(summary, what="fntr player meetings")
        key = FntrMeetingsKey(
            player_id=validate_russia_positive_id(
                summary.key.player_id, name="player_id"
            ),
            year=validate_russia_year(summary.key.year, name="year"),
        )
        if key in seen_keys:
            raise ValueError(f"duplicate meetings key in chunk: {key.entity_key}")
        seen_keys.add(key)

        if not isinstance(payload, dict):
            raise ValueError(
                f"fntr meetings payload for {key.entity_key} must be a JSON object"
            )
        actual_count = count_fntr_meetings_events(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"fntr meetings received_count ({summary.received_count}) does not "
                f"match event count ({actual_count}) for {key.entity_key}"
            )
        params.append(
            (
                key.player_id,
                key.year,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_russia.fntr_player_meetings_raw (
                player_id,
                year,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_id, year) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_russia.fntr_player_meetings_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "russia_fntr_meetings_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_fntr_players_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[int], Any]],
) -> list[int]:
    """Upsert a chunk of FNTR global player profile payloads."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="fntr player profile")
        player_id = validate_russia_positive_id(summary.key, name="player_id")
        if player_id in seen_ids:
            raise ValueError(f"duplicate player_id in chunk: {player_id}")
        seen_ids.add(player_id)

        if not isinstance(payload, dict):
            raise ValueError(
                f"fntr player payload for {player_id} must be a JSON object"
            )
        actual_count = count_fntr_player_profile(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"fntr player received_count ({summary.received_count}) does not "
                f"match payload count ({actual_count}) for {player_id}"
            )
        params.append(
            (
                player_id,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_russia.fntr_players_raw (
                player_id,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (player_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_russia.fntr_players_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "russia_fntr_player_empty_overwrite_blocked",
            extra={
                "player_id": summary.key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]
