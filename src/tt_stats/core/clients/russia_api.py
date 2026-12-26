"""Async HTTP client, shared rate limiter, and classifiers for Russia (PLNT + FNTR)."""
# ruff: noqa: RUF001, RUF002, RUF003

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from datetime import date, datetime
from typing import Any, Literal

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.russia_routes import (
    DEFAULT_FNTR_MEETINGS_LIMIT,
    MAX_FNTR_MEETINGS_LIMIT,
    FntrStageType,
    _build_headers,
    get_fntr_championship_detail_route,
    get_fntr_championships_route,
    get_fntr_game_page_route,
    get_fntr_participants_route,
    get_fntr_player_meetings_route,
    get_fntr_player_route,
    get_fntr_schedule_route,
    get_plnt_calendar_filters_route,
    get_plnt_results_route,
    validate_plnt_sex_id,
    validate_russia_positive_id,
    validate_russia_year,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

FntrEventFamily = Literal[
    "russian_championships",
    "russian_cup",
    "top_16",
    "top_24",
    "supercup",
    "spartakiad",
    "sco_open",
    "zakharov_cup",
]

FntrDisciplineKind = Literal[
    "mens_singles",
    "womens_singles",
    "mens_team",
    "womens_team",
    "mens_doubles",
    "womens_doubles",
    "mixed_doubles",
    "mixed_team",
    "other",
]

_ALLOWED_RUSSIA_HOSTS = frozenset({"plnt.ttfr.ru", "ttfr.ru"})
_DEFAULT_429_PAUSE_SECONDS = 15.0
_MAX_429_PAUSE_SECONDS = 300.0
_LOW_REMAINING_THRESHOLD = 4
_LOW_REMAINING_PAUSE_SECONDS = 10.0

_SEASON_SPAN_RE = re.compile(r"^(\d{4})\s*[-/]\s*(\d{4})$", re.ASCII)
_ISO_DATE_PREFIX_RE = re.compile(
    r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])",
    re.ASCII,
)

# Normalized (lowercase, ё->е) non-senior / non-flagship exclusion patterns.
_NON_SENIOR_AGE_RE = re.compile(
    r"(?:"
    r"юниор|юнош|девуш|мальчик|девоч|детск|кадет|молодеж|школьник|учащих|"
    r"до\s+\d+\s*(?:лет|г)|\bu[- ]?\d{2}\b|junior|youth|cadet|"
    r"студент|студенческ|слнтр|универсиад|"
    r"ветеран|любител|veteran|"
    r"пода|\bлин\b|глух|слеп|инвалид|паралимп|спорт\s+лиц|адаптив|\bpara\b"
    r")",
    re.IGNORECASE,
)

_EXCLUDED_EVENT_TITLE_RE = re.compile(
    r"(?:"
    r"первенств|юниор|юнош|девуш|мальчик|девоч|детск|кадет|молодеж|"
    r"школьник|учащих|до\s+\d+\s*(?:лет|г)|\bu[- ]?\d{2}\b|"
    r"студент|студенческ|слнтр|универсиад|"
    r"ветеран|любител|"
    r"пода|\bлин\b|глух|слеп|инвалид|паралимп|спорт\s+лиц|адаптив|"
    r"отборочн|квалификац|клубн\w*\s+чемпионат|\bкчр\b|"
    r"премьер[- ]?лиг|супер\s*лиг|высш\w*\s+лиг|"
    r"федеральн\w*\s+округ|\b(?:цфо|сзфо|юфо|скфо|пфо|уфо|сфо|дфо)\b|"
    r"богатые\s+сабы|пояс\s+и\s+путь|belt\s*(?:&|and)\s*road|"
    r"минск|беларус|казахстан|китай"
    r")",
    re.IGNORECASE,
)

_REGIONAL_COMP_TITLE_RE = re.compile(
    r"\b(?:чемпионат|кубок|суперкубок|топ[\s-]*(?:16|24))\s+"
    r"(?:[а-я-]+\s+)?(?:област\w*|кра[яй]\w*|республик\w*|москв\w*|"
    r"санкт-петербург\w*|спб|городск\w*|муниципальн\w*|"
    r"татарстан\w*|башкортостан\w*)\b",
    re.IGNORECASE,
)

_CLUB_SUPERCUP_RE = re.compile(
    r"\bсуперкубок\s+(?:[а-я-]+\s+)?(?:угмк|клуб\w*|лиг\w*)\b",
    re.IGNORECASE,
)

_FOREIGN_CITY_RE = re.compile(
    r"(?:минск|беларус|казахстан|астан|алмат|китай|пекин|шанхай|"
    r"узбекистан|ташкент|бишкек|душанбе|ереван|баку|тбилиси|minsk|kazakhstan|china)",
    re.IGNORECASE,
)

_EXCLUDED_LEVELS = frozenset({"региональный", "межрегиональный"})

# Positive senior national flagship patterns (checked in priority order).
_FAMILY_PATTERNS: tuple[tuple[FntrEventFamily, re.Pattern[str]], ...] = (
    ("russian_championships", re.compile(r"\bчемпионат\s+россии\b", re.IGNORECASE)),
    ("supercup", re.compile(r"\bсуперкубок\b", re.IGNORECASE)),
    ("russian_cup", re.compile(r"\bкубок\s+россии\b", re.IGNORECASE)),
    ("top_24", re.compile(r"(?:\bтоп|\btop)[\s-]*24\b", re.IGNORECASE)),
    ("top_16", re.compile(r"(?:\bтоп|\btop)[\s-]*16\b", re.IGNORECASE)),
    (
        "spartakiad",
        re.compile(
            r"(?:\bспартакиад\w*\b.*\bсильнейш\w*\b|\bсильнейш\w*\b.*\bспартакиад\w*\b)",
            re.IGNORECASE,
        ),
    ),
    ("sco_open", re.compile(r"\bкубок\s+шос\b", re.IGNORECASE)),
    (
        "zakharov_cup",
        re.compile(
            r"(?:(?:кубок|памят\w*|международн\w*|соревнован\w*).*\bзахаров\w*|"
            r"\bзахаров\w*.*(?:кубок|памят\w*|международн\w*|соревнован\w*))",
            re.IGNORECASE,
        ),
    ),
)


def _norm_ru(value: Any) -> str:
    """Collapse whitespace, lowercase, and normalize ``ё`` -> ``е``."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).lower().replace("ё", "е")


def serialize_russia_json_bytes(payload: Any) -> bytes:
    """Serialize normalized Russia JSON deterministically for SHA-256 hashing."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def parse_plnt_season_span(name: str | None) -> tuple[int, int] | None:
    """Parse a PLNT season label like ``'2025-2026'`` into ``(2025, 2026)``."""
    if not isinstance(name, str):
        return None
    cleaned = " ".join(name.split())
    match = _SEASON_SPAN_RE.fullmatch(cleaned)
    if match is None:
        return None
    start_year = int(match.group(1))
    end_year = int(match.group(2))
    if end_year != start_year + 1:
        return None
    try:
        validate_russia_year(start_year, name="season_start_year")
        validate_russia_year(end_year, name="season_end_year")
    except ValueError:
        return None
    return (start_year, end_year)


def parse_russia_iso_date(raw: Any) -> date | None:
    """Parse an ISO date or timestamp string into a ``date``, or ``None``."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned or _ISO_DATE_PREFIX_RE.match(cleaned) is None:
        return None
    if len(cleaned) == 10:
        try:
            return date.fromisoformat(cleaned)
        except ValueError:
            return None
    try:
        return datetime.fromisoformat(cleaned).date()
    except ValueError:
        return None


def is_senior_age_group(age_group: Any) -> bool:
    """Return True when a ``championship/{id}`` age group entry is Senior.

    Accepts ``id == 1`` or names containing ``Мужчины``/``Женщины`` while failing
    closed on any youth, junior, cadet, student, veteran, or para marker.
    """
    if not isinstance(age_group, dict):
        return False
    raw_id = age_group.get("id")
    name = _norm_ru(age_group.get("name"))
    if name and _NON_SENIOR_AGE_RE.search(name) is not None:
        return False
    if not isinstance(raw_id, bool) and raw_id == 1:
        return True
    return bool(name and ("мужчин" in name or "женщин" in name))


def classify_fntr_discipline(
    name: str | None,
) -> tuple[FntrDisciplineKind, bool, str | None]:
    """Classify a senior FNTR discipline name into kind, active flag, and exclusion.

    Doubles, Mixed Doubles, and ITTF Mixed Team (e.g. ``Командный разряд`` on
    2026 Nationals ``1333`` and 2026 Spartakiad ``1688``) are deactivated here
    so downstream participants, schedules, and game pages skip them cleanly.
    """
    norm = _norm_ru(name)
    if not norm:
        return ("other", False, "unknown_discipline_excluded")

    has_men = bool(re.search(r"(?:муж|\bmen'?s?\b|\bmale\b)", norm))
    has_women = bool(re.search(r"(?:жен|\bwomen'?s?\b|\bfemale\b)", norm))
    has_mixed = bool(re.search(r"(?:смешан|микст|\bmixed\b)", norm))
    has_doubles = bool(re.search(r"(?:парн|\bdoubles?\b)", norm))
    has_team = bool(re.search(r"(?:команд|\bteam\b)", norm))
    has_singles = bool(re.search(r"(?:одиноч|личн|\bsingles?\b)", norm))

    if has_mixed:
        if has_team:
            return ("mixed_team", False, "mixed_team_excluded")
        return ("mixed_doubles", False, "doubles_excluded")

    if has_doubles:
        if has_men and not has_women:
            return ("mens_doubles", False, "doubles_excluded")
        if has_women and not has_men:
            return ("womens_doubles", False, "doubles_excluded")
        return ("mixed_doubles", False, "doubles_excluded")

    if has_team:
        if has_men and not has_women:
            return ("mens_team", True, None)
        if has_women and not has_men:
            return ("womens_team", True, None)
        # Gender-neutral "Командный разряд" or combined "Мужчины. Женщины." is
        # ITTF Mixed Team (8-game format).
        return ("mixed_team", False, "mixed_team_excluded")

    if has_singles or norm in {"мужчины", "женщины", "men", "women"}:
        if has_men and not has_women:
            return ("mens_singles", True, None)
        if has_women and not has_men:
            return ("womens_singles", True, None)

    return ("other", False, "unknown_discipline_excluded")


def classify_fntr_championship(
    item: Any,
    *,
    start_year: int = 2021,
) -> tuple[FntrEventFamily | None, str]:
    """Classify one ``/api/fntr/championship`` item into a senior flagship family.

    Returns ``(event_family, reason)`` where ``event_family`` is ``None`` for
    excluded or out-of-scope events.
    """
    validate_russia_year(start_year, name="start_year")
    if not isinstance(item, dict):
        return (None, "item_not_object")

    if item.get("is_kc_champ") is True:
        return (None, "plnt_kc_champ")

    organizer = item.get("organizer")
    organizer_name = _norm_ru(item.get("organizer_name"))
    if (
        not isinstance(organizer, bool) and organizer == 12
    ) or "плнт" in organizer_name:
        return (None, "plnt_organizer")
    if (
        (not isinstance(organizer, bool) and organizer == 17)
        or "студент" in organizer_name
        or "слнтр" in organizer_name
    ):
        return (None, "student_organizer")

    level = _norm_ru(item.get("level"))
    if level in _EXCLUDED_LEVELS:
        return (None, f"excluded_level:{level}")

    event_date = (
        parse_russia_iso_date(item.get("start_date"))
        or parse_russia_iso_date(item.get("arrival_date"))
        or parse_russia_iso_date(item.get("finish_date"))
    )
    if event_date is None:
        return (None, "missing_date")
    if event_date.year < start_year:
        return (None, f"before_start_year:{event_date.year}")

    age_groups = item.get("age_groups")
    if isinstance(age_groups, list) and age_groups:
        has_senior_group = False
        for ag in age_groups:
            ag_name = _norm_ru(ag.get("name")) if isinstance(ag, dict) else _norm_ru(ag)
            if not ag_name:
                continue
            if _NON_SENIOR_AGE_RE.search(ag_name) is not None:
                continue
            if "мужчин" in ag_name or "женщин" in ag_name:
                has_senior_group = True
                break
        if not has_senior_group:
            return (None, "non_senior_age_group")

    city = _norm_ru(item.get("city"))
    if city and _FOREIGN_CITY_RE.search(city) is not None:
        return (None, "foreign_host_city")

    title = _norm_ru(item.get("title"))
    short_title = _norm_ru(item.get("short_title"))
    combined = f"{title} {short_title}".strip()
    if not combined:
        return (None, "missing_title")

    if _EXCLUDED_EVENT_TITLE_RE.search(combined) is not None:
        return (None, "excluded_title_token")
    if _REGIONAL_COMP_TITLE_RE.search(combined) is not None:
        return (None, "regional_title")

    for family, pattern in _FAMILY_PATTERNS:
        if pattern.search(combined) is not None:
            if family == "supercup":
                if _CLUB_SUPERCUP_RE.search(combined) is not None:
                    return (None, "club_supercup")
                if (
                    organizer is not None
                    and not isinstance(organizer, bool)
                    and organizer not in (3, 4)
                ):
                    return (None, f"non_national_supercup_organizer:{organizer}")
            return (family, "ok")

    return (None, "not_flagship")


async def _guard_outgoing_russia_request(request: httpx.Request) -> None:
    """Block any request outside HTTPS port 443 on ``plnt.ttfr.ru`` or ``ttfr.ru``."""
    url = request.url
    host = (url.host or "").lower()
    if url.scheme != "https" or host not in _ALLOWED_RUSSIA_HOSTS:
        raise ApiRequestError(f"Blocked disallowed Russia upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(
            f"Blocked non-standard port on Russia upstream URL: {url}"
        )


def _parse_header_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw.strip())
    except (AttributeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _validate_plnt_filter_match(
    filter_obj: dict[str, Any],
    *,
    key: str,
    expected_id: int,
    status_code: int,
) -> None:
    """Reject Laravel default-slice fallbacks when ``filter.<key>`` disagrees."""
    section = filter_obj.get(key)
    if section is None:
        return
    if isinstance(section, dict):
        selected_id = section.get("selected_id")
        if selected_id is not None and (
            isinstance(selected_id, bool) or selected_id != expected_id
        ):
            raise ApiPayloadError(
                f"Mismatched PLNT filter.{key}.selected_id: expected "
                f"{expected_id}, got {selected_id!r}",
                status_code=status_code,
            )
    elif isinstance(section, list):
        active_ids = [
            item.get("id")
            for item in section
            if isinstance(item, dict) and item.get("active") is True
        ]
        if active_ids and not any(
            not isinstance(aid, bool) and aid == expected_id for aid in active_ids
        ):
            raise ApiPayloadError(
                f"Mismatched PLNT filter.{key} active id(s): expected "
                f"{expected_id}, got {active_ids!r}",
                status_code=status_code,
            )


def _extract_object_list(
    response: ApiResponse,
    *,
    endpoint: str,
) -> ApiResponse:
    """Validate and normalize a JSON array (or ``{'data': [...]}``) of objects."""
    payload = response.data
    if isinstance(payload, list):
        items = payload
        normalized = False
    elif isinstance(payload, dict) and isinstance(payload.get("data"), list):
        items = payload["data"]
        normalized = True
    else:
        raise ApiPayloadError(
            f"Expected JSON array from Russia {endpoint}, got {type(payload).__name__}",
            status_code=response.status_code,
        )

    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ApiPayloadError(
                f"Expected JSON object at index {index} in Russia {endpoint}, "
                f"got {type(item).__name__}",
                status_code=response.status_code,
            )

    if not normalized:
        return response
    return ApiResponse(
        status_code=response.status_code,
        content=serialize_russia_json_bytes(items),
        data=items,
    )


class RussiaClient(RetryingHttpClient):
    """Shared-quota, paced async JSON client for ``plnt.ttfr.ru`` and ``ttfr.ru``.

    Both hosts share one 60-second upstream rate-limit bucket (effective hard
    cap 128 GET/min because each GET decrements ``X-RateLimit-Remaining`` by 2).
    Concurrency defaults to 3 with a 0.7s pacing interval (<= 85.7 req/min),
    plus a response hook that coordinates 429 ``Retry-After`` and proactive
    low-remaining pauses across all concurrent workers.
    """

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
        min_request_interval_seconds: float | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        limit = (
            max_concurrent_requests
            if max_concurrent_requests is not None
            else resolved_settings.russia_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        interval = (
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else resolved_settings.russia_min_request_interval_seconds
        )
        if (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float))
            or not math.isfinite(interval)
            or interval < 0.0
        ):
            raise ValueError(
                "min_request_interval_seconds must be a finite non-negative number"
            )

        user_agent = resolved_settings.user_agent or resolved_settings.russia_user_agent
        # Validate headers before super().__init__ so bad config fails fast
        # without allocating an unclosed httpx.AsyncClient.
        _build_headers(user_agent)

        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=False,
            verify=resolved_settings.verify_ssl,
            persist_cookies=False,
        )
        self._user_agent = user_agent
        self._min_request_interval_seconds = float(interval)
        self._pace_lock = asyncio.Lock()
        self._next_request_at = 0.0
        self._http.event_hooks["request"].append(_guard_outgoing_russia_request)
        self._http.event_hooks["response"].append(self._handle_rate_limit_response)

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum interval enforced between consecutive request starts."""
        return self._min_request_interval_seconds

    async def _handle_rate_limit_response(self, response: httpx.Response) -> None:
        """Coordinate 429 backoff and proactive low-quota pauses across workers."""
        now = time.monotonic()
        host = (response.request.url.host or "").lower()

        if response.status_code == 429:
            retry_after = _parse_header_float(response.headers.get("Retry-After"))
            delay = (
                min(
                    max(retry_after, self._min_request_interval_seconds),
                    _MAX_429_PAUSE_SECONDS,
                )
                if retry_after is not None
                else _DEFAULT_429_PAUSE_SECONDS
            )
            self._next_request_at = max(self._next_request_at, now + delay)
            logger.warning(
                "russia_rate_limit_429",
                extra={"host": host, "pause_seconds": round(delay, 2)},
            )
            return

        if response.status_code == 503:
            retry_after = _parse_header_float(response.headers.get("Retry-After"))
            if retry_after is not None:
                delay = min(
                    max(retry_after, self._min_request_interval_seconds),
                    _MAX_429_PAUSE_SECONDS,
                )
                self._next_request_at = max(self._next_request_at, now + delay)
                logger.warning(
                    "russia_rate_limit_503",
                    extra={"host": host, "pause_seconds": round(delay, 2)},
                )
            return

        remaining = _parse_header_float(response.headers.get("X-RateLimit-Remaining"))
        if remaining is not None and remaining <= _LOW_REMAINING_THRESHOLD:
            reset_hint = _parse_header_float(response.headers.get("Retry-After"))
            pause = (
                min(max(reset_hint, 1.0), 60.0)
                if reset_hint is not None
                else _LOW_REMAINING_PAUSE_SECONDS
            )
            self._next_request_at = max(self._next_request_at, now + pause)
            logger.warning(
                "russia_rate_limit_low_remaining",
                extra={
                    "host": host,
                    "remaining": remaining,
                    "pause_seconds": round(pause, 2),
                },
            )

    async def _jitter(self) -> None:
        """Re-check loop pacing every attempt (including retries) across all workers."""
        while True:
            async with self._pace_lock:
                now = time.monotonic()
                wait = self._next_request_at - now
                if wait <= 0.0:
                    self._next_request_at = now + self._min_request_interval_seconds
                    break
            await asyncio.sleep(wait)
        await super()._jitter()

    # --- PLNT endpoints -----------------------------------------------------

    async def fetch_plnt_calendar_filters(self) -> ApiResponse:
        """Fetch PLNT season/league/gender filter metadata."""
        route = get_plnt_calendar_filters_route(user_agent=self._user_agent)
        response = await self.get_json(url=route["url"], headers=route["headers"])
        payload = response.data
        if not isinstance(payload, dict):
            raise ApiPayloadError(
                "Expected JSON object from PLNT calendar filters, "
                f"got {type(payload).__name__}",
                status_code=response.status_code,
            )
        for key in ("season_filter", "league_filter", "gender_filter"):
            if not isinstance(payload.get(key), dict):
                raise ApiPayloadError(
                    f"Missing or invalid {key!r} in PLNT calendar filters",
                    status_code=response.status_code,
                )
        return response

    async def fetch_plnt_results(
        self,
        season_id: int,
        league_id: int,
        sex_id: int,
    ) -> ApiResponse:
        """Fetch PLNT ties/rubbers/sets for one ``(seasonId, leagueId, sexId)``."""
        validated_season = validate_russia_positive_id(season_id, name="season_id")
        validated_league = validate_russia_positive_id(league_id, name="league_id")
        validated_sex = validate_plnt_sex_id(sex_id)
        route = get_plnt_results_route(
            validated_season,
            validated_league,
            validated_sex,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        payload = response.data
        if not isinstance(payload, dict):
            raise ApiPayloadError(
                f"Expected JSON object from PLNT results ({validated_season}:"
                f"{validated_league}:{validated_sex}), got {type(payload).__name__}",
                status_code=response.status_code,
            )
        results = payload.get("results")
        # Laravel/PHP returns [] instead of {} when a filter slice has zero ties.
        if not isinstance(results, dict) and results != []:
            raise ApiPayloadError(
                f"Expected dict or empty list for PLNT results.results "
                f"({validated_season}:{validated_league}:{validated_sex}), "
                f"got {type(results).__name__}",
                status_code=response.status_code,
            )
        filter_obj = payload.get("filter")
        if not isinstance(filter_obj, dict):
            raise ApiPayloadError(
                f"Missing or invalid 'filter' object in PLNT results "
                f"({validated_season}:{validated_league}:{validated_sex})",
                status_code=response.status_code,
            )
        _validate_plnt_filter_match(
            filter_obj,
            key="season",
            expected_id=validated_season,
            status_code=response.status_code,
        )
        _validate_plnt_filter_match(
            filter_obj,
            key="league",
            expected_id=validated_league,
            status_code=response.status_code,
        )
        _validate_plnt_filter_match(
            filter_obj,
            key="sex",
            expected_id=validated_sex,
            status_code=response.status_code,
        )
        return response

    # --- FNTR endpoints -----------------------------------------------------

    async def fetch_fntr_championships(self) -> ApiResponse:
        """Fetch the full FNTR championship catalog (2018-present)."""
        route = get_fntr_championships_route(user_agent=self._user_agent)
        response = await self.get_json(url=route["url"], headers=route["headers"])
        return _extract_object_list(response, endpoint="fntr/championship")

    async def fetch_fntr_championship_detail(
        self,
        championship_id: int,
    ) -> ApiResponse:
        """Fetch detail metadata and stage lists for one FNTR championship."""
        validated_id = validate_russia_positive_id(
            championship_id, name="championship_id"
        )
        route = get_fntr_championship_detail_route(
            validated_id,
            user_agent=self._user_agent,
        )
        response = await self.get_json(url=route["url"], headers=route["headers"])
        payload = response.data
        if not isinstance(payload, dict):
            raise ApiPayloadError(
                f"Expected JSON object from FNTR championship {validated_id}, "
                f"got {type(payload).__name__}",
                status_code=response.status_code,
            )
        raw_id = payload.get("id")
        if isinstance(raw_id, bool) or raw_id != validated_id:
            raise ApiPayloadError(
                f"Missing or mismatched FNTR championship id: expected "
                f"{validated_id}, got {raw_id!r}",
                status_code=response.status_code,
            )
        return response

    async def fetch_fntr_participants(
        self,
        championship_id: int,
        discipline_id: int,
    ) -> ApiResponse:
        """Fetch participant list (or team rosters) for one FNTR discipline."""
        validated_champ = validate_russia_positive_id(
            championship_id, name="championship_id"
        )
        validated_disc = validate_russia_positive_id(
            discipline_id, name="discipline_id"
        )
        route = get_fntr_participants_route(
            validated_champ,
            validated_disc,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        return _extract_object_list(
            response,
            endpoint=f"fntr/championship/{validated_champ}/participants?discipline={validated_disc}",
        )

    async def fetch_fntr_schedule(
        self,
        championship_id: int,
        discipline_id: int,
        stage_type: FntrStageType,
        stage_id: int = 0,
    ) -> ApiResponse:
        """Fetch group or final bracket schedule for one FNTR discipline stage."""
        route = get_fntr_schedule_route(
            championship_id,
            discipline_id,
            stage_type,
            stage_id,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        return _extract_object_list(
            response,
            endpoint=(
                f"fntr/championship/{championship_id}/schedule"
                f"?discipline={discipline_id}&stage={stage_type}&stage_id={stage_id}"
            ),
        )

    async def fetch_fntr_game_page(self, game_id: int) -> ApiResponse:
        """Fetch ``/api/fntr/v2/game-page/{game_id}`` for a ``stage=final`` match."""
        validated_id = validate_russia_positive_id(game_id, name="game_id")
        route = get_fntr_game_page_route(validated_id, user_agent=self._user_agent)
        response = await self.get_json(url=route["url"], headers=route["headers"])
        payload = response.data
        if not isinstance(payload, dict):
            raise ApiPayloadError(
                f"Expected JSON object from FNTR game-page {validated_id}, "
                f"got {type(payload).__name__}",
                status_code=response.status_code,
            )
        meta = payload.get("meta")
        if not isinstance(meta, dict):
            raise ApiPayloadError(
                f"Missing 'meta' object in FNTR game-page {validated_id}",
                status_code=response.status_code,
            )
        raw_game_id = meta.get("game_id")
        if isinstance(raw_game_id, bool) or raw_game_id != validated_id:
            raise ApiPayloadError(
                f"Mismatched meta.game_id in FNTR game-page: expected {validated_id}, "
                f"got {raw_game_id!r}",
                status_code=response.status_code,
            )
        return response

    async def fetch_fntr_player_meetings(
        self,
        player_id: int,
        year: int,
        *,
        limit: int = DEFAULT_FNTR_MEETINGS_LIMIT,
    ) -> ApiResponse:
        """Fetch complete ``/api/fntr/player/{id}/meetings?year={Y}&limit={N}``.

        Laravel defaults to ``limit=10`` when omitted and rejects ``limit > 50``.
        We request ``limit=50`` by default, re-fetch once with ``limit=count``
        if a smaller ``limit`` was passed and ``count <= 50``, and raise
        ``ApiPayloadError`` if ``count > 50`` or the response remains truncated.
        """
        validated_player = validate_russia_positive_id(player_id, name="player_id")
        validated_year = validate_russia_year(year, name="year")

        async def _get_once(req_limit: int) -> tuple[ApiResponse, list[dict[str, Any]]]:
            route = get_fntr_player_meetings_route(
                validated_player,
                validated_year,
                limit=req_limit,
                user_agent=self._user_agent,
            )
            resp = await self.get_json(
                url=route["url"],
                params=route["params"],
                headers=route["headers"],
            )
            body = resp.data
            if not isinstance(body, dict):
                raise ApiPayloadError(
                    "Expected JSON object from FNTR meetings "
                    f"{validated_player}:{validated_year}, "
                    f"got {type(body).__name__}",
                    status_code=resp.status_code,
                )
            rows = body.get("data")
            if not isinstance(rows, list) or not all(
                isinstance(row, dict) for row in rows
            ):
                raise ApiPayloadError(
                    "Expected list of objects in FNTR meetings data for "
                    f"{validated_player}:{validated_year}",
                    status_code=resp.status_code,
                )
            return resp, rows

        response, data = await _get_once(limit)
        raw_count = response.data.get("count")
        if (
            isinstance(raw_count, int)
            and not isinstance(raw_count, bool)
            and raw_count > len(data)
        ):
            if raw_count > MAX_FNTR_MEETINGS_LIMIT:
                raise ApiPayloadError(
                    f"FNTR meetings count {raw_count} exceeds max limit "
                    f"{MAX_FNTR_MEETINGS_LIMIT} for "
                    f"{validated_player}:{validated_year}",
                    status_code=response.status_code,
                )
            response, data = await _get_once(raw_count)
            retry_count = response.data.get("count")
            expected = (
                retry_count
                if isinstance(retry_count, int) and not isinstance(retry_count, bool)
                else raw_count
            )
            if len(data) < expected:
                raise ApiPayloadError(
                    f"Truncated FNTR meetings payload for "
                    f"{validated_player}:{validated_year}: "
                    f"got {len(data)} of {expected}",
                    status_code=response.status_code,
                )
        return response

    async def fetch_fntr_player(self, player_id: int) -> ApiResponse:
        """Fetch ``/api/fntr/player/{id}`` global player profile JSON."""
        validated_player = validate_russia_positive_id(player_id, name="player_id")
        route = get_fntr_player_route(validated_player, user_agent=self._user_agent)
        response = await self.get_json(url=route["url"], headers=route["headers"])
        payload = response.data
        if not isinstance(payload, dict):
            raise ApiPayloadError(
                f"Expected JSON object from FNTR player {validated_player}, "
                f"got {type(payload).__name__}",
                status_code=response.status_code,
            )
        raw_id = payload.get("id")
        if isinstance(raw_id, bool) or raw_id != validated_player:
            raise ApiPayloadError(
                f"Missing or mismatched FNTR player id: expected "
                f"{validated_player}, got {raw_id!r}",
                status_code=response.status_code,
            )
        return response
