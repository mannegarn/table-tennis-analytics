"""Transactional PostgreSQL landers and payload counters for ``ingest_spain``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.spain_routes import (
    SpainCollectionMode,
    SpainSexo,
    validate_spain_collection_mode,
    validate_spain_grupo,
    validate_spain_jornada,
    validate_spain_lic,
    validate_spain_liga_code,
    validate_spain_liga_id,
    validate_spain_lunes_semana,
    validate_spain_season,
    validate_spain_sexo,
    validate_spain_start_year,
    validate_spain_subgrupo,
    validate_spain_team_id,
    validate_spain_tempo_b64,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_ISO_DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$", re.ASCII)
_DASH_PLACEHOLDERS = frozenset({"-", "\u2014", "\u2013"})


# --- Target & key dataclasses -----------------------------------------------


@dataclass(frozen=True, slots=True)
class SpainDivisionTarget:
    """One discovered RFETM Superdivision division target."""

    season: str
    season_start_year: int
    liga_id: int
    liga_code: str
    grupo: int
    subgrupo: str
    sexo: SpainSexo
    tempo_b64: str
    division_name: str
    collection_mode: SpainCollectionMode
    jornada_numbers: tuple[int, ...]
    is_current_season: bool
    is_active: bool = True

    @property
    def entity_key(self) -> str:
        return f"{self.season}:{self.liga_id}:{self.grupo}:{self.subgrupo}:{self.sexo}"


@dataclass(frozen=True, slots=True)
class SpainStandingsRecord:
    """One parsed ``jornada=0`` standings payload ready for ``standings_raw``."""

    season: str
    liga_id: int
    grupo: int
    subgrupo: str
    sexo: SpainSexo
    payload: dict[str, Any]
    payload_sha256: str
    received_count: int
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class SpainTeamTarget:
    """One discovered RFETM club ``team_id`` target for a season."""

    season: str
    team_id: int
    season_start_year: int
    tempo_b64: str
    team_name: str
    is_current_season: bool
    is_active: bool = True


@dataclass(frozen=True, slots=True)
class SpainListaparWeekTarget:
    """One discovered ``lunes_semana`` Monday date target for ``listapar=par``."""

    season: str
    lunes_semana: date
    season_start_year: int
    is_current_season: bool
    is_active: bool = True


@dataclass(frozen=True, slots=True)
class SpainJornadaKey:
    """Natural key and request coordinates for one RFETM ``jornada`` fetch."""

    season: str
    liga_id: int
    liga_code: str
    grupo: int
    subgrupo: str
    sexo: SpainSexo
    jornada: int
    season_start_year: int
    tempo_b64: str
    is_current_season: bool = False

    @property
    def entity_key(self) -> str:
        return (
            f"{self.season}:{self.liga_id}:{self.grupo}:"
            f"{self.subgrupo}:{self.sexo}:j{self.jornada}"
        )


@dataclass(frozen=True, slots=True)
class SpainTeamKey:
    """Natural key and request coordinates for one RFETM ``eqdat=`` team fetch."""

    season: str
    team_id: int
    tempo_b64: str

    @property
    def entity_key(self) -> str:
        return f"{self.season}:{self.team_id}"


@dataclass(frozen=True, slots=True)
class SpainRankingsKey:
    """Natural key and request coordinates for one RFETM ``op=rk`` fetch."""

    season: str
    liga_id: int
    liga_code: str
    grupo: int
    subgrupo: str
    sexo: SpainSexo
    expect_non_empty: bool = False

    @property
    def entity_key(self) -> str:
        return f"{self.season}:{self.liga_id}:{self.grupo}:{self.subgrupo}:{self.sexo}"


@dataclass(frozen=True, slots=True)
class SpainListaparKey:
    """Natural key for one RFETM ``POST listapar=par`` week fetch."""

    season: str
    lunes_semana: date

    @property
    def entity_key(self) -> str:
        return f"{self.season}:{self.lunes_semana.isoformat()}"


@dataclass(frozen=True, slots=True)
class SpainPlayerHistoryKey:
    """Natural key and request coordinates for one RFETM ``jugador=`` fetch."""

    season: str
    lic: str
    season_start_year: int
    tempo_b64: str

    @property
    def entity_key(self) -> str:
        return f"{self.season}:{self.lic}"


# --- Shared payload counters & helpers --------------------------------------


def has_nonzero_score(value: Any) -> bool:
    """Treat ``None``, ``""``, dashes, ``"0"``, and ``0`` uniformly as unscored."""
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or cleaned in _DASH_PLACEHOLDERS:
            return False
        if cleaned.isascii() and cleaned.isdigit():
            return cleaned.strip("0") != ""
        return True
    return False


def _is_scored_rubber(rubber: dict[str, Any]) -> bool:
    """Return True only when a rubber carries non-zero sets or game points."""
    if has_nonzero_score(rubber.get("home_sets_won")) or has_nonzero_score(
        rubber.get("away_sets_won")
    ):
        return True
    games = rubber.get("games")
    if isinstance(games, list):
        for game in games:
            if (
                isinstance(game, (list, tuple))
                and len(game) >= 2
                and (has_nonzero_score(game[0]) or has_nonzero_score(game[1]))
            ):
                return True
    return False


def _optional_clean_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def _parse_optional_iso_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None
    match = _ISO_DATE_RE.fullmatch(value.strip())
    if match is None:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def count_standings_teams(payload: Any) -> int:
    """Count team rows in a ``standings_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    teams = payload.get("teams")
    if not isinstance(teams, list):
        return 0
    return sum(1 for item in teams if isinstance(item, dict))


def count_jornada_ties(payload: Any) -> int:
    """Count tie rows in a ``jornadas_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    ties = payload.get("ties")
    if not isinstance(ties, list):
        return 0
    return sum(1 for item in ties if isinstance(item, dict))


def compute_jornada_stats(
    payload: Any,
) -> tuple[int, int, int, date | None, date | None]:
    """Compute jornada summary counts and tie date bounds from a payload.

    Returns ``(received_count, played_rubbers_count, unplayed_ties_count,
    min_unplayed_tie_date, max_tie_date)``. ``unplayed_ties_count`` counts ONLY
    ties with ``tie_state == 'Scheduled'`` (never ``'Cancelled'`` or
    ``'Walkover'``).
    """
    if not isinstance(payload, dict):
        return (0, 0, 0, None, None)
    ties = payload.get("ties")
    if not isinstance(ties, list):
        return (0, 0, 0, None, None)

    received_count = 0
    played_rubbers_count = 0
    unplayed_ties_count = 0
    unplayed_dates: list[date] = []
    all_dates: list[date] = []

    for tie in ties:
        if not isinstance(tie, dict):
            continue
        received_count += 1
        rubbers = tie.get("rubbers")
        if isinstance(rubbers, list):
            played_rubbers_count += sum(
                1 for r in rubbers if isinstance(r, dict) and _is_scored_rubber(r)
            )

        tie_date = _parse_optional_iso_date(tie.get("tie_date_local"))
        if tie_date is not None:
            all_dates.append(tie_date)

        if tie.get("tie_state") == "Scheduled":
            unplayed_ties_count += 1
            if tie_date is not None:
                unplayed_dates.append(tie_date)

    return (
        received_count,
        played_rubbers_count,
        unplayed_ties_count,
        min(unplayed_dates) if unplayed_dates else None,
        max(all_dates) if all_dates else None,
    )


def count_team_roster(payload: Any) -> int:
    """Count active license rows in a ``teams_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    roster = payload.get("roster")
    if not isinstance(roster, list):
        return 0
    return sum(1 for item in roster if isinstance(item, dict))


def count_rankings_players(payload: Any) -> int:
    """Count ranked players in a ``rankings_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    players = payload.get("players")
    if not isinstance(players, list):
        return 0
    return sum(1 for item in players if isinstance(item, dict))


def count_listapar_ties(payload: Any) -> int:
    """Count SUM/SUF ties in a ``listapar_weeks_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    ties = payload.get("ties")
    if not isinstance(ties, list):
        return 0
    return sum(1 for item in ties if isinstance(item, dict))


def count_player_history_rubbers(payload: Any) -> int:
    """Count singles rubbers in a ``player_histories_raw`` payload."""
    if not isinstance(payload, dict):
        return 0
    rubbers = payload.get("rubbers")
    if not isinstance(rubbers, list):
        return 0
    return sum(1 for item in rubbers if isinstance(item, dict))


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
    divisions: Sequence[SpainDivisionTarget],
    standings: Sequence[SpainStandingsRecord] = (),
    teams: Sequence[SpainTeamTarget] = (),
    listapar_weeks: Sequence[SpainListaparWeekTarget] = (),
    *,
    current_season: str | None = None,
    clear_other_current_seasons: bool = False,
) -> tuple[int, int, int, int]:
    """Upsert discovered Spain division, standings, team, and listapar targets.

    When ``clear_other_current_seasons`` is ``False`` (filtered ``--seasons``
    runs), existing ``is_current_season`` flags on non-targeted seasons are
    preserved untouched.
    """
    validated_current_season: str | None = None
    if current_season is not None:
        validated_current_season, _ = validate_spain_season(current_season)
    if clear_other_current_seasons and validated_current_season is None:
        raise ValueError(
            "current_season is required when clear_other_current_seasons=True"
        )

    current_seasons_flagged: set[str] = set()
    for div in divisions:
        if div.is_current_season:
            s_cur, _ = validate_spain_season(div.season)
            current_seasons_flagged.add(s_cur)
    for team in teams:
        if team.is_current_season:
            s_cur, _ = validate_spain_season(team.season)
            current_seasons_flagged.add(s_cur)
    for wk in listapar_weeks:
        if wk.is_current_season:
            s_cur, _ = validate_spain_season(wk.season)
            current_seasons_flagged.add(s_cur)
    if len(current_seasons_flagged) > 1:
        raise ValueError(
            "Discovery batch marks multiple seasons as is_current_season=True: "
            + ", ".join(sorted(current_seasons_flagged))
        )
    if (
        validated_current_season is not None
        and current_seasons_flagged
        and validated_current_season not in current_seasons_flagged
    ):
        raise ValueError(
            f"current_season={validated_current_season!r} disagrees with flagged "
            f"is_current_season={sorted(current_seasons_flagged)!r}"
        )

    div_params: list[tuple[Any, ...]] = []
    seen_divs: set[tuple[str, int, int, str, str]] = set()
    divisions_seasons: set[str] = set()
    for div in divisions:
        season, start_year = validate_spain_season(div.season)
        divisions_seasons.add(season)
        if div.season_start_year != start_year:
            raise ValueError(
                f"division season_start_year {div.season_start_year} != {start_year}"
            )
        liga_id = validate_spain_liga_id(div.liga_id)
        liga_code = validate_spain_liga_code(div.liga_code)
        grupo = validate_spain_grupo(div.grupo)
        subgrupo = validate_spain_subgrupo(div.subgrupo)
        sexo = validate_spain_sexo(div.sexo)
        tempo_b64 = validate_spain_tempo_b64(div.tempo_b64)
        mode = validate_spain_collection_mode(div.collection_mode)
        div_name = _optional_clean_str(div.division_name)
        if div_name is None:
            raise ValueError(f"blank division_name for {div.entity_key}")
        jornada_nums = [validate_spain_jornada(j) for j in div.jornada_numbers]
        pk = (season, liga_id, grupo, subgrupo, sexo)
        if pk in seen_divs:
            raise ValueError(f"duplicate Spain division target in batch: {pk}")
        seen_divs.add(pk)
        div_params.append(
            (
                season,
                liga_id,
                grupo,
                subgrupo,
                sexo,
                liga_code,
                start_year,
                tempo_b64,
                div_name,
                mode,
                jornada_nums,
                bool(div.is_current_season),
                bool(div.is_active),
            )
        )

    if (
        clear_other_current_seasons
        and validated_current_season is not None
        and validated_current_season not in divisions_seasons
    ):
        raise ValueError(
            f"clear_other_current_seasons=True requires current_season="
            f"{validated_current_season!r} to be present in divisions"
        )

    standings_params: list[tuple[Any, ...]] = []
    seen_standings: set[tuple[str, int, int, str, str]] = set()
    for st in standings:
        season, _ = validate_spain_season(st.season)
        liga_id = validate_spain_liga_id(st.liga_id)
        grupo = validate_spain_grupo(st.grupo)
        subgrupo = validate_spain_subgrupo(st.subgrupo)
        sexo = validate_spain_sexo(st.sexo)
        if (
            not isinstance(st.payload_sha256, str)
            or _SHA256_RE.fullmatch(st.payload_sha256) is None
        ):
            raise ValueError(f"invalid payload_sha256 for standings {season}:{liga_id}")
        if not isinstance(st.fetched_at, datetime) or st.fetched_at.tzinfo is None:
            raise ValueError("timezone-aware fetched_at required for standings")
        if not isinstance(st.payload, dict):
            raise ValueError("standings payload must be a JSON object")
        actual_count = count_standings_teams(st.payload)
        if st.received_count != actual_count:
            raise ValueError(
                f"standings received_count ({st.received_count}) != "
                f"counted teams ({actual_count}) for {season}:{liga_id}:{sexo}"
            )
        spk = (season, liga_id, grupo, subgrupo, sexo)
        if spk in seen_standings:
            raise ValueError(f"duplicate standings record in batch: {spk}")
        seen_standings.add(spk)
        standings_params.append(
            (
                season,
                liga_id,
                grupo,
                subgrupo,
                sexo,
                Jsonb(st.payload),
                st.payload_sha256,
                st.received_count,
                st.fetched_at,
            )
        )

    team_params: list[tuple[Any, ...]] = []
    seen_teams: set[tuple[str, int]] = set()
    for team in teams:
        season, start_year = validate_spain_season(team.season)
        if team.season_start_year != start_year:
            raise ValueError(
                f"team season_start_year {team.season_start_year} != {start_year}"
            )
        tid = validate_spain_team_id(team.team_id)
        tempo_b64 = validate_spain_tempo_b64(team.tempo_b64)
        tname = _optional_clean_str(team.team_name)
        if tname is None:
            raise ValueError(f"blank team_name for {season}:{tid}")
        tpk = (season, tid)
        if tpk in seen_teams:
            raise ValueError(f"duplicate team target in batch: {tpk}")
        seen_teams.add(tpk)
        team_params.append(
            (
                season,
                tid,
                start_year,
                tempo_b64,
                tname,
                bool(team.is_current_season),
                bool(team.is_active),
            )
        )

    week_params: list[tuple[Any, ...]] = []
    seen_weeks: set[tuple[str, date]] = set()
    for wk in listapar_weeks:
        season, start_year = validate_spain_season(wk.season)
        if wk.season_start_year != start_year:
            raise ValueError(
                f"listapar week season_start_year {wk.season_start_year} "
                f"!= {start_year}"
            )
        iso_str = validate_spain_lunes_semana(wk.lunes_semana)
        wk_date = date.fromisoformat(iso_str)
        wpk = (season, wk_date)
        if wpk in seen_weeks:
            raise ValueError(f"duplicate listapar week target in batch: {wpk}")
        seen_weeks.add(wpk)
        week_params.append(
            (
                season,
                wk_date,
                start_year,
                bool(wk.is_current_season),
                bool(wk.is_active),
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        if clear_other_current_seasons and validated_current_season is not None:
            cursor.execute(
                """
                UPDATE ingest_spain.division_targets
                SET is_current_season = FALSE,
                    updated_at = now()
                WHERE is_current_season
                  AND season <> %s;
                """,
                (validated_current_season,),
            )
            cursor.execute(
                """
                UPDATE ingest_spain.team_targets
                SET is_current_season = FALSE,
                    updated_at = now()
                WHERE is_current_season
                  AND season <> %s;
                """,
                (validated_current_season,),
            )
            cursor.execute(
                """
                UPDATE ingest_spain.listapar_week_targets
                SET is_current_season = FALSE,
                    updated_at = now()
                WHERE is_current_season
                  AND season <> %s;
                """,
                (validated_current_season,),
            )

        if div_params:
            cursor.executemany(
                """
                INSERT INTO ingest_spain.division_targets (
                    season,
                    liga_id,
                    grupo,
                    subgrupo,
                    sexo,
                    liga_code,
                    season_start_year,
                    tempo_b64,
                    division_name,
                    collection_mode,
                    jornada_numbers,
                    is_current_season,
                    is_active
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (season, liga_id, grupo, subgrupo, sexo) DO UPDATE SET
                    liga_code = EXCLUDED.liga_code,
                    season_start_year = EXCLUDED.season_start_year,
                    tempo_b64 = EXCLUDED.tempo_b64,
                    division_name = EXCLUDED.division_name,
                    collection_mode = EXCLUDED.collection_mode,
                    jornada_numbers = EXCLUDED.jornada_numbers,
                    is_current_season = EXCLUDED.is_current_season,
                    is_active = EXCLUDED.is_active,
                    updated_at = now();
                """,
                div_params,
            )

        landed_standings = 0
        if standings_params:
            cursor.executemany(
                """
                INSERT INTO ingest_spain.standings_raw (
                    season,
                    liga_id,
                    grupo,
                    subgrupo,
                    sexo,
                    payload,
                    payload_sha256,
                    received_count,
                    fetched_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (season, liga_id, grupo, subgrupo, sexo) DO UPDATE SET
                    payload = EXCLUDED.payload,
                    payload_sha256 = EXCLUDED.payload_sha256,
                    received_count = EXCLUDED.received_count,
                    fetched_at = EXCLUDED.fetched_at
                WHERE ingest_spain.standings_raw.received_count = 0
                   OR EXCLUDED.received_count > 0
                RETURNING 1;
                """,
                standings_params,
                returning=True,
            )
            for idx, st in enumerate(standings):
                if idx > 0 and not cursor.nextset():
                    break
                if cursor.fetchone() is None:
                    logger.warning(
                        "spain_standings_empty_overwrite_blocked",
                        extra={
                            "season": st.season,
                            "liga_id": st.liga_id,
                            "sexo": st.sexo,
                        },
                    )
                else:
                    landed_standings += 1

        if team_params:
            cursor.executemany(
                """
                INSERT INTO ingest_spain.team_targets (
                    season,
                    team_id,
                    season_start_year,
                    tempo_b64,
                    team_name,
                    is_current_season,
                    is_active
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (season, team_id) DO UPDATE SET
                    season_start_year = EXCLUDED.season_start_year,
                    tempo_b64 = EXCLUDED.tempo_b64,
                    team_name = EXCLUDED.team_name,
                    is_current_season = EXCLUDED.is_current_season,
                    is_active = EXCLUDED.is_active,
                    updated_at = now();
                """,
                team_params,
            )

        if week_params:
            cursor.executemany(
                """
                INSERT INTO ingest_spain.listapar_week_targets (
                    season,
                    lunes_semana,
                    season_start_year,
                    is_current_season,
                    is_active
                )
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (season, lunes_semana) DO UPDATE SET
                    season_start_year = EXCLUDED.season_start_year,
                    is_current_season = EXCLUDED.is_current_season,
                    is_active = EXCLUDED.is_active,
                    updated_at = now();
                """,
                week_params,
            )

    logger.info(
        "spain_discovery_targets_landed",
        extra={
            "divisions": len(div_params),
            "standings": landed_standings,
            "teams": len(team_params),
            "listapar_weeks": len(week_params),
        },
    )
    return (len(div_params), landed_standings, len(team_params), len(week_params))


def land_jornadas_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[SpainJornadaKey], Any]],
) -> list[SpainJornadaKey]:
    """Upsert a chunk of RFETM jornada payloads with dual overwrite guards.

    Blocks empty shells (``received_count = 0`` overwriting ``> 0``) AND blocks
    unplayed shells (``played_rubbers_count = 0`` overwriting ``> 0``). Also
    upserts any match-sheet ``team_id``s missing from ``team_targets``.
    """
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    item_teams: list[list[tuple[Any, ...]]] = []
    seen_keys: set[tuple[str, int, int, str, str, int]] = set()

    for summary, payload in items:
        _validate_summary(summary, what="spain jornada")
        key = summary.key
        season, start_year = validate_spain_season(key.season)
        liga_id = validate_spain_liga_id(key.liga_id)
        grupo = validate_spain_grupo(key.grupo)
        subgrupo = validate_spain_subgrupo(key.subgrupo)
        sexo = validate_spain_sexo(key.sexo)
        jornada = validate_spain_jornada(key.jornada)
        tempo_b64 = validate_spain_tempo_b64(key.tempo_b64)
        pk = (season, liga_id, grupo, subgrupo, sexo, jornada)
        if pk in seen_keys:
            raise ValueError(f"duplicate Spain jornada key in chunk: {key.entity_key}")
        seen_keys.add(pk)
        if not isinstance(payload, dict):
            raise ValueError(
                f"spain jornada payload for {key.entity_key} must be a JSON object"
            )
        (
            actual_count,
            played_rubbers_count,
            unplayed_ties_count,
            min_unplayed_tie_date,
            max_tie_date,
        ) = compute_jornada_stats(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"spain jornada received_count ({summary.received_count}) != "
                f"counted ties ({actual_count}) for {key.entity_key}"
            )
        params.append(
            (
                season,
                liga_id,
                grupo,
                subgrupo,
                sexo,
                jornada,
                Jsonb(payload),
                summary.payload_sha256,
                actual_count,
                played_rubbers_count,
                unplayed_ties_count,
                min_unplayed_tie_date,
                max_tie_date,
                summary.fetched_at,
            )
        )

        # Collect match-sheet team_ids to backfill missing team_targets.
        tie_teams: list[tuple[Any, ...]] = []
        ties = payload.get("ties")
        if isinstance(ties, list):
            for tie in ties:
                if not isinstance(tie, dict):
                    continue
                for id_field, name_field in (
                    ("home_team_id", "home_team_name"),
                    ("away_team_id", "away_team_name"),
                ):
                    raw_tid = tie.get(id_field)
                    raw_name = _optional_clean_str(tie.get(name_field))
                    if (
                        isinstance(raw_tid, int)
                        and not isinstance(raw_tid, bool)
                        and raw_tid > 0
                        and raw_name is not None
                    ):
                        tie_teams.append(
                            (
                                season,
                                raw_tid,
                                start_year,
                                tempo_b64,
                                raw_name,
                                bool(key.is_current_season),
                            )
                        )
        item_teams.append(tie_teams)

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_spain.jornadas_raw (
                season,
                liga_id,
                grupo,
                subgrupo,
                sexo,
                jornada,
                payload,
                payload_sha256,
                received_count,
                played_rubbers_count,
                unplayed_ties_count,
                min_unplayed_tie_date,
                max_tie_date,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season, liga_id, grupo, subgrupo, sexo, jornada) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                played_rubbers_count = EXCLUDED.played_rubbers_count,
                unplayed_ties_count = EXCLUDED.unplayed_ties_count,
                min_unplayed_tie_date = EXCLUDED.min_unplayed_tie_date,
                max_tie_date = EXCLUDED.max_tie_date,
                fetched_at = EXCLUDED.fetched_at
            WHERE (
                ingest_spain.jornadas_raw.received_count = 0
                OR EXCLUDED.received_count > 0
            )
              AND (
                ingest_spain.jornadas_raw.played_rubbers_count = 0
                OR EXCLUDED.played_rubbers_count > 0
            )
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)
        blocked_keys = {summary.key.entity_key for summary in blocked}

        # Deduplicate and backfill any match-sheet team_ids missing from team_targets.
        missing_teams: dict[tuple[str, int], tuple[Any, ...]] = {}
        for (summary, _payload), trows in zip(items, item_teams, strict=True):
            if summary.key.entity_key in blocked_keys:
                continue
            for trow in trows:
                missing_teams.setdefault((str(trow[0]), int(trow[1])), trow)
        if missing_teams:
            cursor.executemany(
                """
                INSERT INTO ingest_spain.team_targets (
                    season,
                    team_id,
                    season_start_year,
                    tempo_b64,
                    team_name,
                    is_current_season
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (season, team_id) DO NOTHING;
                """,
                list(missing_teams.values()),
            )

    for summary in blocked:
        logger.warning(
            "spain_jornada_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]


def land_teams_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[SpainTeamKey], Any]],
) -> list[SpainTeamKey]:
    """Upsert a chunk of RFETM ``eqdat=`` club pages with empty-overwrite guard.

    Valid 0-license withdrawn club shells insert cleanly; a 0-license shell can
    never overwrite a previously populated roster.
    """
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[str, int]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="spain team")
        season, _ = validate_spain_season(summary.key.season)
        team_id = validate_spain_team_id(summary.key.team_id)
        pk = (season, team_id)
        if pk in seen_keys:
            raise ValueError(f"duplicate Spain team key in chunk: {pk}")
        seen_keys.add(pk)
        if not isinstance(payload, dict):
            raise ValueError(
                f"spain team payload for {summary.key.entity_key} must be a JSON object"
            )
        actual_count = count_team_roster(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"spain team received_count ({summary.received_count}) != "
                f"counted roster ({actual_count}) for {summary.key.entity_key}"
            )
        params.append(
            (
                season,
                team_id,
                Jsonb(payload),
                summary.payload_sha256,
                actual_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_spain.teams_raw (
                season,
                team_id,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (season, team_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_spain.teams_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "spain_team_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]


def land_rankings_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[SpainRankingsKey], Any]],
) -> list[SpainRankingsKey]:
    """Upsert a chunk of RFETM ``op=rk`` rankings with empty-overwrite guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[str, int, int, str, str]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="spain rankings")
        key = summary.key
        season, _ = validate_spain_season(key.season)
        liga_id = validate_spain_liga_id(key.liga_id)
        grupo = validate_spain_grupo(key.grupo)
        subgrupo = validate_spain_subgrupo(key.subgrupo)
        sexo = validate_spain_sexo(key.sexo)
        pk = (season, liga_id, grupo, subgrupo, sexo)
        if pk in seen_keys:
            raise ValueError(f"duplicate Spain rankings key in chunk: {key.entity_key}")
        seen_keys.add(pk)
        if not isinstance(payload, dict):
            raise ValueError(
                f"spain rankings payload for {key.entity_key} must be a JSON object"
            )
        actual_count = count_rankings_players(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"spain rankings received_count ({summary.received_count}) != "
                f"counted players ({actual_count}) for {key.entity_key}"
            )
        params.append(
            (
                season,
                liga_id,
                grupo,
                subgrupo,
                sexo,
                Jsonb(payload),
                summary.payload_sha256,
                actual_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_spain.rankings_raw (
                season,
                liga_id,
                grupo,
                subgrupo,
                sexo,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season, liga_id, grupo, subgrupo, sexo) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_spain.rankings_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "spain_rankings_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]


def land_listapar_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[SpainListaparKey], Any]],
) -> list[SpainListaparKey]:
    """Upsert a chunk of RFETM ``listapar=par`` week payloads with empty guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[str, date]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="spain listapar")
        season, _ = validate_spain_season(summary.key.season)
        wk_date = date.fromisoformat(
            validate_spain_lunes_semana(summary.key.lunes_semana)
        )
        pk = (season, wk_date)
        if pk in seen_keys:
            raise ValueError(f"duplicate Spain listapar key in chunk: {pk}")
        seen_keys.add(pk)
        if not isinstance(payload, dict):
            raise ValueError(
                f"spain listapar payload for {summary.key.entity_key} "
                "must be a JSON object"
            )
        actual_count = count_listapar_ties(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"spain listapar received_count ({summary.received_count}) != "
                f"counted ties ({actual_count}) for {summary.key.entity_key}"
            )
        params.append(
            (
                season,
                wk_date,
                Jsonb(payload),
                summary.payload_sha256,
                actual_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_spain.listapar_weeks_raw (
                season,
                lunes_semana,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (season, lunes_semana) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_spain.listapar_weeks_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "spain_listapar_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]


def land_player_histories_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[SpainPlayerHistoryKey], Any]],
) -> list[SpainPlayerHistoryKey]:
    """Upsert a chunk of RFETM ``jugador=`` histories with empty-overwrite guard."""
    if not items:
        return []

    params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[str, str]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="spain player history")
        key = summary.key
        season, start_year = validate_spain_season(key.season)
        validate_spain_start_year(key.season_start_year)
        if key.season_start_year != start_year:
            raise ValueError(
                f"player history season_start_year {key.season_start_year} != "
                f"{start_year}"
            )
        lic = validate_spain_lic(key.lic)
        tempo_b64 = validate_spain_tempo_b64(key.tempo_b64)
        pk = (season, lic)
        if pk in seen_keys:
            raise ValueError(
                f"duplicate Spain player history key in chunk: {key.entity_key}"
            )
        seen_keys.add(pk)
        if not isinstance(payload, dict):
            raise ValueError(
                f"spain player history payload for {key.entity_key} "
                "must be a JSON object"
            )
        actual_count = count_player_history_rubbers(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"spain player history received_count ({summary.received_count}) != "
                f"counted rubbers ({actual_count}) for {key.entity_key}"
            )
        params.append(
            (
                season,
                lic,
                start_year,
                tempo_b64,
                Jsonb(payload),
                summary.payload_sha256,
                actual_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_spain.player_histories_raw (
                season,
                lic,
                season_start_year,
                tempo_b64,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season, lic) DO UPDATE SET
                season_start_year = EXCLUDED.season_start_year,
                tempo_b64 = EXCLUDED.tempo_b64,
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_spain.player_histories_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "spain_player_history_empty_overwrite_blocked",
            extra={
                "entity_key": summary.key.entity_key,
                "http_status": summary.status_code,
            },
        )
    return [summary.key for summary in blocked]
