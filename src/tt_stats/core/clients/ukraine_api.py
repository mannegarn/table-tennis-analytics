"""Async HTTP client, sitemap parser, and classifiers for ``ua-tabletennis.com``."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.ukraine_routes import (
    UKRAINE_BASE_URL,
    _build_headers,
    get_ukraine_player_overview_route,
    get_ukraine_series_sitemap_route,
    get_ukraine_tournament_route,
    get_ukraine_tournaments_sitemap_route,
    validate_ukraine_slug,
    validate_ukraine_start_year,
)
from tt_stats.core.config import Settings, get_settings

KYIV_TZ = ZoneInfo("Europe/Kyiv")

#: Verified Core Tier senior competition series slugs on ``ua-tabletennis.com``.
CORE_UKRAINE_SERIES: frozenset[str] = frozenset(
    {
        "super-league",
        "women-super-league",
        "men-championship",
        "women-championship",
        "men-teams-championship",
        "women-teams-championship",
        "men-cup",
        "women-cup",
        "team-men-cup",
        "team-women-cup",
        "supercup",
        "qualification-matches",
    }
)

_SITEMAP_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
_UNSAFE_XML_RE = re.compile(r"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)

_YEAR_4_RE = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
_EXCLUDED_SLUG_RE = re.compile(
    r"(?:^|-)(?:"
    r"under-\d+|u\d{2}|cadet|cadets|junior|juniors|mini|minicadet|"
    r"children|youth|veteran|veterans|doubles|mixed|"
    r"top-league|first-league|regional-league|"
    r"preliminary|universiade|top-12|top-16|top-24|"
    r"setka|win-cup|wincup|tt-cup|ttcup"
    r")(?:$|-)",
    re.IGNORECASE,
)
_INCLUDED_SLUG_RE = re.compile(
    r"(?:super-league|superliha|superliga|supercup|super-cup|superkubok|"
    r"championship|chempionat|cup|kubok|qualification-matches)",
    re.IGNORECASE,
)
_BETTING_TEXT_RE = re.compile(
    r"(?:setka\s*cup|win\s*cup|tt\s*cup)",
    re.IGNORECASE,
)
_SUPER_LEAGUE_QUALIFIER_RE = re.compile(
    r"(?:super[- ]?league|superliha|superliga)",
    re.IGNORECASE,
)
_ITTF_ID_URL_RE = re.compile(
    r"(?:playerId=|profile/|/)([1-9][0-9]{4,5})(?:[^0-9]|$)",
    re.ASCII,
)
_ISO_DATE_PREFIX_RE = re.compile(
    r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])",
    re.ASCII,
)


def serialize_ukraine_json_bytes(payload: Any) -> bytes:
    """Serialize Ukraine JSON deterministically for SHA-256 hashing."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def parse_ukraine_kyiv_date(raw: Any) -> date | None:
    """Parse an ISO timestamp from ``ua-tabletennis.com`` into a Kyiv local date.

    ``ua-tabletennis.com`` stores tournament start/end dates as Kyiv local
    midnight converted to UTC (e.g. ``2025-10-23T21:00:00Z`` = ``2025-10-24``
    in ``Europe/Kyiv``). Returns ``None`` for null/blank or unparseable values.
    """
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
        parsed_dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if parsed_dt.tzinfo is None:
        return parsed_dt.date()
    return parsed_dt.astimezone(KYIV_TZ).date()


def parse_sitemap_slugs(
    xml_text: str,
    *,
    section: str,
    status_code: int | None = None,
) -> list[str]:
    """Parse ``<loc>`` URLs from a ``ua-tabletennis.com`` sitemap XML document.

    ``section`` must be ``'tournaments'`` or ``'series'``. Rejects DTD/entity
    declarations, unexpected hosts, and malformed XML.
    """
    if section not in ("tournaments", "series"):
        raise ValueError(f"Unsupported sitemap section: {section!r}")
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ApiPayloadError(
            f"Empty XML body from Ukraine {section} sitemap",
            status_code=status_code,
        )
    if _UNSAFE_XML_RE.search(xml_text) is not None:
        raise ApiPayloadError(
            f"Unsafe DTD/ENTITY declaration in Ukraine {section} sitemap",
            status_code=status_code,
        )
    try:
        root = ET.fromstring(xml_text)  # noqa: S314
    except ET.ParseError as error:
        raise ApiPayloadError(
            f"Malformed XML in Ukraine {section} sitemap: {error}",
            status_code=status_code,
        ) from error

    if not root.tag.endswith("urlset"):
        raise ApiPayloadError(
            f"Unexpected root element {root.tag!r} in Ukraine {section} sitemap",
            status_code=status_code,
        )

    expected_host = urlsplit(UKRAINE_BASE_URL).netloc
    prefix = f"/{section}/"
    alt_prefix = f"/en/{section}/"
    slugs: set[str] = set()

    for loc_el in root.findall(".//s:loc", _SITEMAP_NS):
        raw_url = (loc_el.text or "").strip()
        if not raw_url:
            continue
        parsed = urlsplit(raw_url)
        if parsed.scheme != "https" or parsed.netloc != expected_host:
            raise ApiPayloadError(
                f"Unexpected sitemap URL host/scheme in {section} sitemap: {raw_url!r}",
                status_code=status_code,
            )
        path = parsed.path.rstrip("/")
        if path.startswith(prefix):
            raw_slug = path[len(prefix) :]
        elif path.startswith(alt_prefix):
            raw_slug = path[len(alt_prefix) :]
        else:
            continue
        try:
            slugs.add(validate_ukraine_slug(raw_slug, name=f"{section}_slug"))
        except ValueError:
            # Skip non-slug nested paths if upstream ever adds sub-pages.
            continue

    return sorted(slugs)


def is_candidate_tournament_slug(
    slug: str,
    *,
    start_year: int = 2021,
) -> bool:
    """Permissive sitemap pre-filter for Core Tier senior Ukrainian tournaments.

    Never hardcodes season slug spellings (accepts variants like
    ``women-super-league-sezon-2026-2027``). Final scope verification always
    happens against the fetched tournament JSON (``series.slug`` and Kyiv
    ``start`` date).
    """
    validate_ukraine_start_year(start_year)
    if not isinstance(slug, str) or not slug.strip():
        return False
    cleaned = slug.strip().lower()
    if _EXCLUDED_SLUG_RE.search(cleaned) is not None:
        return False
    if _INCLUDED_SLUG_RE.search(cleaned) is None:
        return False
    years = [int(match) for match in _YEAR_4_RE.findall(cleaned)]
    return not (years and max(years) < start_year)


def classify_ukraine_tournament(
    payload: Any,
    *,
    start_year: int = 2021,
) -> tuple[bool, str]:
    """Verify whether a fetched tournament JSON belongs to Core Tier scope.

    Returns ``(is_in_scope, reason)``. Enforces:
    - ``series.slug`` in ``CORE_UKRAINE_SERIES``
    - ``series.isAgeRestricted`` is strictly ``False`` (or ``None``)
    - No commercial betting circuit tokens
    - ``qualification-matches`` restricted to Super League qualifiers
    - Kyiv local ``start`` date ``>= date(start_year, 1, 1)``
    """
    validate_ukraine_start_year(start_year)
    if not isinstance(payload, dict):
        return False, "payload_not_object"

    series = payload.get("series")
    if not isinstance(series, dict):
        return False, "missing_series"

    raw_series_slug = series.get("slug")
    if not isinstance(raw_series_slug, str) or not raw_series_slug.strip():
        return False, "missing_series_slug"
    series_slug = raw_series_slug.strip().lower()

    is_age_restricted = series.get("isAgeRestricted")
    if is_age_restricted is not False and is_age_restricted is not None:
        return False, f"age_restricted:{is_age_restricted!r}"

    slug = str(payload.get("slug") or "").strip()
    name = str(payload.get("name") or "").strip()
    series_name = str(series.get("name") or "").strip()
    combined_text = f"{slug} {name} {series_name}"
    if _BETTING_TEXT_RE.search(combined_text) is not None:
        return False, "excluded_betting_circuit"

    if series_slug not in CORE_UKRAINE_SERIES:
        return False, f"out_of_scope_series:{series_slug}"

    if (
        series_slug == "qualification-matches"
        and _SUPER_LEAGUE_QUALIFIER_RE.search(f"{slug} {name}") is None
    ):
        return False, "non_super_league_qualifier"

    start_date = parse_ukraine_kyiv_date(payload.get("start"))
    if start_date is None:
        start_date = parse_ukraine_kyiv_date(payload.get("end"))
    if start_date is None:
        return False, "missing_start_date"

    if start_date < date(start_year, 1, 1):
        return False, f"before_start_year:{start_date.isoformat()}"

    return True, "ok"


def extract_ukraine_ittf_id(payload: Any) -> str | None:
    """Extract the canonical ITTF ID from a player overview ``ratings[]`` list.

    Checks ``type == 'ittf'`` first, then falls back to ``type == 'ittf_youth'``,
    handling both ``ranking.ittf.com/#/players/profile/{id}/stats`` and
    ``worldtabletennis.com/playerDescription?playerId={id}``.
    """
    if not isinstance(payload, dict):
        return None
    ratings = payload.get("ratings")
    if not isinstance(ratings, list):
        return None

    youth_candidate: str | None = None
    for entry in ratings:
        if not isinstance(entry, dict):
            continue
        rating_type = entry.get("type")
        if rating_type not in ("ittf", "ittf_youth"):
            continue
        raw_key = entry.get("key")
        if not isinstance(raw_key, str):
            continue
        match = _ITTF_ID_URL_RE.search(raw_key.strip())
        if match is None:
            continue
        found_id = match.group(1)
        if rating_type == "ittf":
            return found_id
        if youth_candidate is None:
            youth_candidate = found_id
    return youth_candidate


def _validate_tournament_envelope(
    response: ApiResponse,
    *,
    slug: str,
) -> dict[str, Any]:
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object for Ukraine tournament {slug}, "
            f"got {type(payload).__name__}",
            status_code=response.status_code,
        )
    if payload.get("error") is True:
        raise ApiPayloadError(
            f"Ukraine tournament API returned error for {slug}: "
            f"{payload.get('reason')!r}",
            status_code=response.status_code,
        )
    raw_id = payload.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise ApiPayloadError(
            f"Missing tournament id for Ukraine tournament {slug}",
            status_code=response.status_code,
        )
    raw_slug = payload.get("slug")
    if not isinstance(raw_slug, str) or raw_slug.strip() != slug:
        raise ApiPayloadError(
            f"Mismatched slug in Ukraine tournament response: "
            f"expected {slug!r}, got {raw_slug!r}",
            status_code=response.status_code,
        )
    stages = payload.get("stages")
    if stages is not None and not isinstance(stages, list):
        raise ApiPayloadError(
            f"Expected list 'stages' in Ukraine tournament {slug}, "
            f"got {type(stages).__name__}",
            status_code=response.status_code,
        )
    competitors = payload.get("competitors")
    if competitors is not None and not isinstance(competitors, list):
        raise ApiPayloadError(
            f"Expected list 'competitors' in Ukraine tournament {slug}, "
            f"got {type(competitors).__name__}",
            status_code=response.status_code,
        )
    return payload


def _validate_player_overview_envelope(
    response: ApiResponse,
    *,
    slug: str,
) -> dict[str, Any]:
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object for Ukraine player {slug}, "
            f"got {type(payload).__name__}",
            status_code=response.status_code,
        )
    if payload.get("error") is True:
        raise ApiPayloadError(
            f"Ukraine player API returned error for {slug}: {payload.get('reason')!r}",
            status_code=response.status_code,
        )
    raw_slug = payload.get("slug")
    if raw_slug is not None and (
        not isinstance(raw_slug, str) or raw_slug.strip() != slug
    ):
        raise ApiPayloadError(
            f"Mismatched slug in Ukraine player overview: "
            f"expected {slug!r}, got {raw_slug!r}",
            status_code=response.status_code,
        )
    raw_name = payload.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise ApiPayloadError(
            f"Missing player name in Ukraine overview for {slug}",
            status_code=response.status_code,
        )
    ratings = payload.get("ratings")
    if ratings is not None and not isinstance(ratings, list):
        raise ApiPayloadError(
            f"Expected list 'ratings' in Ukraine player overview {slug}, "
            f"got {type(ratings).__name__}",
            status_code=response.status_code,
        )
    return payload


class UkraineClient(RetryingHttpClient):
    """Bounded, retrying async client for ``www.ua-tabletennis.com``."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        limit = (
            max_concurrent_requests
            if max_concurrent_requests is not None
            else resolved_settings.ukraine_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        user_agent = (
            resolved_settings.user_agent or resolved_settings.ukraine_user_agent
        )
        # Validate headers before super().__init__ so invalid config never
        # allocates and leaks an unclosed httpx.AsyncClient.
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

    async def fetch_tournaments_sitemap(self) -> list[str]:
        """Fetch and parse tournament slugs from ``/sitemap/tournaments.xml``."""
        route = get_ukraine_tournaments_sitemap_route(user_agent=self._user_agent)
        response = await self.get_text(
            url=route["url"],
            headers=route["headers"],
        )
        return parse_sitemap_slugs(
            str(response.data),
            section="tournaments",
            status_code=response.status_code,
        )

    async def fetch_series_sitemap(self) -> list[str]:
        """Fetch and parse series slugs from ``/sitemap/series.xml``."""
        route = get_ukraine_series_sitemap_route(user_agent=self._user_agent)
        response = await self.get_text(
            url=route["url"],
            headers=route["headers"],
        )
        return parse_sitemap_slugs(
            str(response.data),
            section="series",
            status_code=response.status_code,
        )

    async def fetch_tournament(self, slug: str) -> ApiResponse:
        """Fetch one tournament detail JSON from ``/en/api/tournaments/{slug}``."""
        validated_slug = validate_ukraine_slug(slug, name="tournament_slug")
        route = get_ukraine_tournament_route(
            validated_slug,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )
        _validate_tournament_envelope(response, slug=validated_slug)
        return response

    async def fetch_player_overview(self, slug: str) -> ApiResponse:
        """Fetch one player overview JSON from ``/en/api/players/{slug}/overview``."""
        validated_slug = validate_ukraine_slug(slug, name="player_slug")
        route = get_ukraine_player_overview_route(
            validated_slug,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )
        _validate_player_overview_envelope(response, slug=validated_slug)
        return response


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(tz=UTC)
