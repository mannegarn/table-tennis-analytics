"""Async HTTP client and event scope classifier for ``results.ittf.com``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.results_ittf_routes import (
    get_results_ittf_champ_route,
    get_results_ittf_day_matches_route,
    get_results_ittf_year_index_route,
    validate_champ_code,
)
from tt_stats.core.config import Settings, get_settings

RESULTS_ITTF_COMPETITION_FAMILIES: tuple[str, ...] = (
    "continental_championships",
    "continental_cup",
    "regional_championships",
    "olympic_qualification",
    "wttc_qualification",
    "multi_sport_games",
    "international_open",
)

# Events on results.ittf.com (2021-2023) that already have complete senior
# singles draws in ingest_wtt / marts_wtt (zero-overlap guard).
# TTE5244 (2021 African Championships) has partial overlap with WTT 2473 and
# stays excluded in Wave 1 for strict zero-overlap with WTT.
EXCLUDED_WTT_OVERLAP_CHAMPS: frozenset[str] = frozenset(
    {
        "TTE5277",  # 2021 WTT Contender Doha
        "TTE5278",  # 2021 WTT Star Contender Doha
        "TTE5244",  # 2021 ITTF African Championships (WTT 2473)
        "TTE5275",  # 2021 ITTF Pan American Championships (WTT 2234)
        "TTE5321",  # 2021 ITTF Ecuador International Open (WTT 2510)
        "TTE5328",  # 2021 ITTF Finlandia International Open (WTT 2479)
        "TTE2789",  # 2023 ITTF Pan American Championships (WTT 2789)
    }
)

# Duplicate, abandoned, or overwritten Bornan folders paired with a complete
# sibling folder (or non-competitive exhibition shells).
EXCLUDED_DUPLICATE_SHELL_CHAMPS: frozenset[str] = frozenset(
    {
        "TTE",  # 2023 ITTF Competition Management training shell
        "TTE5402",  # Partial 2-day shell; complete event is TTE05402
        "TTE2896",  # Partial 15-match shell; complete event is TTE02896
        "TTE2924",  # Overwritten by 2018 U15 Cadet; 2024 East Africa is TTE02924
        "TTE03115",  # Empty shell; complete event is TTE3115
        "TTE3104",  # Incomplete team rubbers; complete event is TTE3265
        "TTE3403",  # Empty shell; complete event is TTE34031
        "TTE9898",  # Paris 2024 Non-Olympic TTE (X.SINGLES exhibition)
    }
)

_EXPLICIT_WTT_EVENT_IDS: dict[str, int] = {
    "TTE34031": 3403,
}

_UNICODE_DASH_RE = re.compile(r"[\u2010-\u2015\u2212]")
_UNICODE_APOSTROPHE_RE = re.compile(r"[\u2018\u2019]")

# Negative title guard run before positive classification so youth, para,
# veteran, club, and training/test events can never leak into senior scope.
_EXCLUDED_EVENT_NAME_RE = re.compile(
    r"(?<![a-z])test(?:ing|s)?(?![a-z])"
    r"|\b("
    r"youth|cadets?|juniors?|hopes|minichamps|mini\s+champs?|circle\s+10|"
    r"u[-\s]?(?:11|13|15|17|19|21)|under[-\s]?(?:11|13|15|17|19|21)|"
    r"para|ptt|wpc|paralympic|wheelchair|virtus|ability\s+games|"
    r"veterans?|wvt|masters?|parkinson|health\s+festival|"
    r"competition\s+management|training\s+camp|club\s+championships?"
    r")\b",
    re.IGNORECASE,
)

# Structural ODF key guard: senior able-bodied singles or teams only.
# Keeps regional Olympic qualification keys like M.SINGLES----CA----- while
# rejecting Para (MS1..11, WS1..11, MTPARA, WTPARA), Youth (U11..U21),
# Veteran (O40+), and Doubles-only events.
_SENIOR_ODF_PREFIX_RE = re.compile(r"^[MW]\.(?:SINGLES|TEAM)\b")
_NON_SENIOR_OR_PARA_KEY_RE = re.compile(
    r"(?:MS\d|WS\d|MT\d|WT\d|PARA|U\d{2}|O\d{2}|C\d{2}|S\d{2})",
    re.IGNORECASE,
)

_OLYMPIC_QUAL_RE = re.compile(
    r"\b(?:olympic\s+qualif\w*|world\s+singles\s+qualif\w*|"
    r"latin\s+american\s+singles\s+and\s+mixed\s+doubles\s+qualif\w*)\b",
    re.IGNORECASE,
)
_WTTC_QUAL_RE = re.compile(r"\b(?:wttc|continental\s+stage)\b", re.IGNORECASE)
_MULTI_SPORT_RE = re.compile(
    r"\b(?:games|odesur|universiade|fisu)\b",
    re.IGNORECASE,
)
_CUP_RE = re.compile(r"\bcup\b", re.IGNORECASE)
_REGIONAL_RE = re.compile(
    r"\b(?:"
    r"regional|caribbean|central\s+america(?:n)?|south\s+america(?:n)?|"
    r"north\s+america(?:n)?|north(?:ern)?\s+africa|east(?:ern)?\s+africa|"
    r"west(?:ern)?\s+africa|central\s+africa|south(?:ern)?\s+africa|"
    r"west\s+asia(?:n)?|central\s+asia(?:n)?|south\s+asia(?:n)?|"
    r"southeast\s+asia(?:n)?|south\s+east\s+asia(?:n)?"
    r")\b",
    re.IGNORECASE,
)
_CHAMPIONSHIPS_RE = re.compile(r"\bchampionships?\b", re.IGNORECASE)
_OPEN_RE = re.compile(r"\bopen\b", re.IGNORECASE)

_LOGO_IOC_RE = re.compile(r"/([A-Z]{3})(?:_\d+)?\.png$")
_WTT_EVENT_ID_RE = re.compile(r"^TTE0*(\d{4})$")


def normalize_event_name(name: str | None) -> str:
    """Normalize whitespace, NBSP, dashes, and apostrophes in a Bornan title."""
    if not isinstance(name, str):
        return ""
    cleaned = name.replace("\xa0", " ")
    cleaned = _UNICODE_APOSTROPHE_RE.sub("'", _UNICODE_DASH_RE.sub("-", cleaned))
    return " ".join(cleaned.split())


def is_excluded_event_name(name: str | None) -> bool:
    """Return True if ``name`` clearly marks a youth, para, veteran, or test event."""
    normalized = normalize_event_name(name)
    if not normalized:
        return True
    return _EXCLUDED_EVENT_NAME_RE.search(normalized) is not None


def is_senior_able_bodied_event_key(event_key: str) -> bool:
    """Return True when an ODF event key represents senior able-bodied singles/team."""
    if not isinstance(event_key, str):
        return False
    cleaned = event_key.strip()
    if not _SENIOR_ODF_PREFIX_RE.match(cleaned):
        return False
    return _NON_SENIOR_OR_PARA_KEY_RE.search(cleaned) is None


def is_denylisted_champ(champ_code: str) -> bool:
    """Return True when ``champ_code`` is a known WTT overlap or duplicate shell."""
    return (
        champ_code in EXCLUDED_WTT_OVERLAP_CHAMPS
        or champ_code in EXCLUDED_DUPLICATE_SHELL_CHAMPS
    )


def classify_results_ittf_event(
    champ_code: str,
    name: str | None,
    event_keys: Sequence[str],
) -> str | None:
    """Classify one ``results.ittf.com`` event into a senior family, or ``None``.

    Fail-closed: requires a valid non-denylisted ``champ_code``, a non-excluded
    title, at least one senior able-bodied ODF event key, and an explicit
    competition-family match.
    """
    try:
        validated_code = validate_champ_code(champ_code)
    except ValueError:
        return None
    if is_denylisted_champ(validated_code):
        return None
    if not any(is_senior_able_bodied_event_key(key) for key in event_keys):
        return None

    normalized = normalize_event_name(name)
    if not normalized or _EXCLUDED_EVENT_NAME_RE.search(normalized):
        return None

    if _OLYMPIC_QUAL_RE.search(normalized):
        return "olympic_qualification"
    if _WTTC_QUAL_RE.search(normalized):
        return "wttc_qualification"
    if _MULTI_SPORT_RE.search(normalized):
        return "multi_sport_games"
    if _CUP_RE.search(normalized):
        return "continental_cup"
    if _REGIONAL_RE.search(normalized):
        return "regional_championships"
    if _CHAMPIONSHIPS_RE.search(normalized):
        return "continental_championships"
    if _OPEN_RE.search(normalized):
        return "international_open"
    return None


def extract_logo_country_code(logo: str | None) -> str | None:
    """Extract an uppercase 3-letter IOC code from a Bornan logo path, if present."""
    if not isinstance(logo, str):
        return None
    match = _LOGO_IOC_RE.search(logo.strip())
    if not match:
        return None
    return match.group(1)


def parse_wtt_event_id(champ_code: str) -> int | None:
    """Extract a WTT calendar ``event_id`` when ``champ_code`` uses the 2022+ scheme.

    Bornan folders numbered ``5000+`` use legacy pre-WTT tournament IDs that do
    not match ``marts_wtt.dim_events.source_event_id``, so only ``2000..4999``
    and explicit overrides are mapped here.
    """
    if champ_code in _EXPLICIT_WTT_EVENT_IDS:
        return _EXPLICIT_WTT_EVENT_IDS[champ_code]
    match = _WTT_EVENT_ID_RE.fullmatch(champ_code)
    if not match:
        return None
    parsed = int(match.group(1))
    if 2000 <= parsed <= 4999:
        return parsed
    return None


class ResultsIttfClient(RetryingHttpClient):
    """Bounded async HTTP client for ``results.ittf.com`` static JSON endpoints."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
    ) -> None:
        resolved = settings or get_settings()
        limit = (
            max_concurrent_requests
            if max_concurrent_requests is not None
            else resolved.results_ittf_max_concurrent_requests
        )
        super().__init__(
            settings=resolved,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=True,
            verify=resolved.verify_ssl,
            persist_cookies=False,
        )
        self._user_agent = resolved.user_agent or resolved.results_ittf_user_agent

    async def fetch_year_index(self, year: int) -> ApiResponse:
        """Fetch ``champs_d{year}.json`` and verify it is a JSON list of dicts."""
        route = get_results_ittf_year_index_route(year, user_agent=self._user_agent)
        response = await self.get_json(url=route["url"], headers=route["headers"])
        if not isinstance(response.data, list) or not all(
            isinstance(item, dict) for item in response.data
        ):
            raise ApiPayloadError(
                f"results.ittf.com champs_d{year}.json is not a list of objects",
                status_code=response.status_code,
            )
        return response

    async def fetch_champ(self, champ_code: str) -> ApiResponse:
        """Fetch ``{champ_code}/champ.json`` and verify it is a JSON object."""
        route = get_results_ittf_champ_route(champ_code, user_agent=self._user_agent)
        response = await self.get_json(url=route["url"], headers=route["headers"])
        if not isinstance(response.data, dict):
            raise ApiPayloadError(
                f"results.ittf.com {champ_code}/champ.json is not a JSON object",
                status_code=response.status_code,
            )
        dates = response.data.get("dates")
        events = response.data.get("events")
        if not isinstance(dates, list) or not isinstance(events, list):
            raise ApiPayloadError(
                f"results.ittf.com {champ_code}/champ.json missing dates/events lists",
                status_code=response.status_code,
            )
        return response

    async def fetch_day_matches(
        self, champ_code: str, match_date: date | str
    ) -> ApiResponse:
        """Fetch ``{champ_code}/match/d{date}.json`` and verify it is a list."""
        route = get_results_ittf_day_matches_route(
            champ_code, match_date, user_agent=self._user_agent
        )
        response = await self.get_json(url=route["url"], headers=route["headers"])
        if not isinstance(response.data, list) or not all(
            isinstance(item, dict) for item in response.data
        ):
            raise ApiPayloadError(
                f"results.ittf.com {champ_code}/match/d{match_date}.json "
                "is not a list of objects",
                status_code=response.status_code,
            )
        return response
