"""Async HTTP client and division classifier for Polish leagues (``pzts.pl``)."""

from __future__ import annotations

import re
from typing import Literal

import httpx

from tt_stats.core.clients.http import (
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.pl_superliga_routes import (
    _build_headers,
    get_pl_superliga_index_route,
    get_pl_superliga_league_route,
    get_pl_superliga_match_route,
    get_pl_superliga_player_route,
    get_pl_superliga_season_route,
    get_pl_superliga_team_route,
)
from tt_stats.core.config import Settings, get_settings

PlSuperligaDivision = Literal["men_superliga", "women_ekstraklasa"]

PL_SUPERLIGA_DIVISIONS: tuple[PlSuperligaDivision, ...] = (
    "men_superliga",
    "women_ekstraklasa",
)

_ALLOWED_PZTS_HOSTS = frozenset({"www.pzts.pl", "pzts.pl"})

_PL_DIACRITICS_TABLE = str.maketrans(
    "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ",
    "acelnoszzacelnoszz",
)
_UNICODE_DASH_RE = re.compile(r"[\u2010-\u2015\u2212]")

# Negative guards run before positive division matches so lower tiers, baraże,
# youth, and test labels can never enter top-flight scope. Note that Polish
# "żak" inflections are matched explicitly so valid words starting with "zak-"
# (such as "zakończona" or sponsor "Zakłady") are not false-rejected.
_EXCLUDED_DIVISION_RE = re.compile(
    r"(?<![a-z])test(?:y|ing|s|ow[aeiy])?(?![a-z])"
    r"|\b(?:gr|pln|pld)\.(?![a-z])"
    r"|\b("
    r"[1-4]\.?\s*liga|i{1,3}\.?\s*liga|"
    r"baraz\w*|play[-\s]*off|"
    r"grup\w*|polnocn\w*|poludniow\w*|"
    r"u[-\s]?\d+|under[-\s]?\d+|"
    r"mlodziez\w*|junior\w*|kadet\w*|"
    r"zak(?:a|i|ow|om|ami|ach)?|zacz(?:ek|ki|ka|kom|kami|kach)|"
    r"skrzat\w*|weteran\w*|"
    r"puchar\w*|para(?:tenis\w*|olimp\w*|sport\w*|-[a-z]\w*)?"
    r")\b",
    re.IGNORECASE,
)
_SUPERLIGA_RE = re.compile(r"\bsuperliga\b", re.IGNORECASE)
_EKSTRAKLASA_RE = re.compile(r"\bekstraklasa\b", re.IGNORECASE)
_MEN_TOKEN_RE = re.compile(r"\bmezczyzn\w*", re.IGNORECASE)
_WOMEN_TOKEN_RE = re.compile(r"\bkobiet\w*", re.IGNORECASE)


def classify_pl_superliga_division(name: str | None) -> PlSuperligaDivision | None:
    """Classify a PZTS league name into an in-scope top-flight division, or ``None``.

    Only men's ``LOTTO Superliga mężczyzn`` (``men_superliga``) and women's
    ``Ekstraklasa kobiet`` (``women_ekstraklasa``) are in scope. Lower divisions
    (``1. liga`` North/South), ``Baraże``, mixed-gender labels, and youth/test
    labels return ``None``.
    """
    if not isinstance(name, str):
        return None
    folded = _UNICODE_DASH_RE.sub("-", name).translate(_PL_DIACRITICS_TABLE).lower()
    normalized = " ".join(folded.split())
    if not normalized or _EXCLUDED_DIVISION_RE.search(normalized):
        return None

    has_men = _MEN_TOKEN_RE.search(normalized) is not None
    has_women = _WOMEN_TOKEN_RE.search(normalized) is not None
    if has_men and has_women:
        return None

    has_superliga = _SUPERLIGA_RE.search(normalized) is not None
    has_ekstraklasa = _EKSTRAKLASA_RE.search(normalized) is not None
    if has_superliga and has_ekstraklasa:
        return None

    if has_superliga and has_men and not has_women:
        return "men_superliga"
    if has_ekstraklasa and has_women and not has_men:
        return "women_ekstraklasa"
    return None


def division_gender(division: PlSuperligaDivision) -> Literal["M", "F"]:
    """Return canonical player gender code (``'M'`` or ``'F'``) for a division."""
    if division == "men_superliga":
        return "M"
    if division == "women_ekstraklasa":
        return "F"
    raise ValueError(f"Unsupported pl_superliga division: {division!r}")


async def _guard_outgoing_pzts_request(request: httpx.Request) -> None:
    """Block redirects or requests to disallowed hosts, HTTP, or robots traps.

    Runs via httpx's ``request`` event hook before every initial request and
    redirect hop, raising a non-retryable :class:`ApiRequestError` so the
    client never touches ``/?blackhole``, ``/wp-admin/``, or off-site targets.
    """
    url = request.url
    host = (url.host or "").lower()
    path = url.path.lower()
    query = url.query.decode("ascii", errors="ignore").lower()

    if url.scheme != "https" or host not in _ALLOWED_PZTS_HOSTS:
        raise ApiRequestError(f"Blocked disallowed PZTS request URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(f"Blocked non-standard port on PZTS request URL: {url}")
    if "blackhole" in path or "blackhole" in query:
        raise ApiRequestError(f"Blocked robots-disallowed blackhole URL: {url}")
    if "/wp-admin/" in path or path.endswith("/wp-admin"):
        raise ApiRequestError(f"Blocked robots-disallowed wp-admin URL: {url}")


class PlSuperligaClient(RetryingHttpClient):
    """Bounded, retrying async HTML client for PZTS Polish leagues (``pzts.pl``)."""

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
            else resolved_settings.pl_superliga_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        user_agent = (
            resolved_settings.user_agent or resolved_settings.pl_superliga_user_agent
        )
        # Validate headers before super().__init__ so invalid config never
        # allocates and leaks an unclosed httpx.AsyncClient.
        _build_headers(user_agent)

        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=True,
            verify=resolved_settings.verify_ssl,
            persist_cookies=False,
        )
        self._user_agent = user_agent
        self._http.event_hooks["request"].append(_guard_outgoing_pzts_request)

    async def fetch_index(self) -> ApiResponse:
        """Fetch the PZTS ``/rozgrywki-ligowe/`` landing page."""
        route = get_pl_superliga_index_route(user_agent=self._user_agent)
        return await self.get_text(url=route["url"], headers=route["headers"])

    async def fetch_season(self, season_id: int | str) -> ApiResponse:
        """Fetch one PZTS season overview page (``/rozgrywki-ligowe/sezon/{id}/``)."""
        route = get_pl_superliga_season_route(season_id, user_agent=self._user_agent)
        return await self.get_text(url=route["url"], headers=route["headers"])

    async def fetch_league(self, league_id: int | str) -> ApiResponse:
        """Fetch one PZTS league standings and schedule page."""
        route = get_pl_superliga_league_route(league_id, user_agent=self._user_agent)
        return await self.get_text(
            url=route["url"],
            params=route.get("params"),
            headers=route["headers"],
        )

    async def fetch_match(self, match_id: int | str) -> ApiResponse:
        """Fetch one PZTS team-tie match protocol page."""
        route = get_pl_superliga_match_route(match_id, user_agent=self._user_agent)
        return await self.get_text(
            url=route["url"],
            params=route.get("params"),
            headers=route["headers"],
        )

    async def fetch_team(self, team_id: int | str) -> ApiResponse:
        """Fetch one PZTS club roster and venue/equipment page."""
        route = get_pl_superliga_team_route(team_id, user_agent=self._user_agent)
        return await self.get_text(
            url=route["url"],
            params=route.get("params"),
            headers=route["headers"],
        )

    async def fetch_player(self, player_id: int | str) -> ApiResponse:
        """Fetch one PZTS per-season player profile page."""
        route = get_pl_superliga_player_route(player_id, user_agent=self._user_agent)
        return await self.get_text(
            url=route["url"],
            params=route.get("params"),
            headers=route["headers"],
        )
