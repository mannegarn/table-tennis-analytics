"""Async HTTP client and season-discovery parser for Japan T.League (``tleague.jp``)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

import httpx

from tt_stats.core.clients.http import ApiResponse, RetryingHttpClient
from tt_stats.core.clients.tleague_routes import (
    MAX_TLEAGUE_SEASON_YEAR,
    MIN_TLEAGUE_SEASON_YEAR,
    get_tleague_match_route,
    get_tleague_player_route,
    get_tleague_players_route,
    get_tleague_schedule_route,
)
from tt_stats.core.config import Settings, get_settings

_SEASON_LABEL_RE = re.compile(r"^(\d{4})-(\d{4})$", re.ASCII)


@dataclass(frozen=True, slots=True)
class DiscoveredSeason:
    """One T.League season option discovered on ``tleague.jp/schedule/``."""

    season: str
    season_start_year: int
    is_current_season: bool


class _SeasonSelectParser(HTMLParser):
    """Extract ``<option>`` entries from the schedule page's season dropdown."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_season_select = False
        self._in_option = False
        self._option_value: str | None = None
        self._option_selected = False
        self._text_chunks: list[str] = []
        self.options: list[tuple[str, str, bool]] = []

    def _flush_option(self) -> None:
        """Record any open ``<option>`` before moving to the next element."""
        if not self._in_option:
            return
        label = " ".join("".join(self._text_chunks).split())
        if self._option_value is not None:
            self.options.append(
                (self._option_value.strip(), label, self._option_selected)
            )
        self._in_option = False
        self._option_value = None
        self._option_selected = False
        self._text_chunks = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        attr_map = {key.lower(): value for key, value in attrs}
        if lowered == "select":
            self._flush_option()
            onchange = attr_map.get("onchange") or ""
            self._in_season_select = "season=" in onchange.lower()
            return
        if lowered == "optgroup":
            self._flush_option()
            return
        if lowered == "option" and self._in_season_select:
            self._flush_option()
            self._in_option = True
            self._option_value = attr_map.get("value")
            self._option_selected = "selected" in attr_map
            self._text_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_option:
            self._text_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered == "select" and self._in_season_select:
            self._flush_option()
            self._in_season_select = False
            return
        if lowered in {"option", "optgroup"} and self._in_option:
            self._flush_option()

    def close(self) -> None:
        super().close()
        self._flush_option()
        self._in_season_select = False


def parse_tleague_seasons(html: str) -> list[DiscoveredSeason]:
    """Parse season options from the ``tleague.jp/schedule/`` dropdown."""
    parser = _SeasonSelectParser()
    parser.feed(html)
    parser.close()

    results: list[DiscoveredSeason] = []
    index_by_year: dict[int, int] = {}
    for raw_value, label, is_selected in parser.options:
        if not (raw_value.isascii() and raw_value.isdigit()):
            continue
        start_year = int(raw_value)
        if not (MIN_TLEAGUE_SEASON_YEAR <= start_year <= MAX_TLEAGUE_SEASON_YEAR):
            continue
        match = _SEASON_LABEL_RE.match(label)
        if match is None:
            continue
        label_start = int(match.group(1))
        label_end = int(match.group(2))
        if label_start != start_year or label_end != start_year + 1:
            continue
        existing_idx = index_by_year.get(start_year)
        if existing_idx is not None:
            if is_selected and not results[existing_idx].is_current_season:
                existing = results[existing_idx]
                results[existing_idx] = DiscoveredSeason(
                    season=existing.season,
                    season_start_year=existing.season_start_year,
                    is_current_season=True,
                )
            continue
        index_by_year[start_year] = len(results)
        results.append(
            DiscoveredSeason(
                season=f"{start_year}-{start_year + 1}",
                season_start_year=start_year,
                is_current_season=is_selected,
            )
        )
    return results


class TleagueClient(RetryingHttpClient):
    """Bounded, retrying async client for Japan T.League (``tleague.jp``)."""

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
            else resolved_settings.tleague_max_concurrent_requests
        )
        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=True,
            verify=resolved_settings.verify_ssl,
            persist_cookies=False,
        )
        self._user_agent = (
            resolved_settings.user_agent or resolved_settings.tleague_user_agent
        )

    async def fetch_schedule(self, season_year: int | None = None) -> ApiResponse:
        """Fetch the T.League schedule HTML page for one season (or active default)."""
        route = get_tleague_schedule_route(season_year, user_agent=self._user_agent)
        return await self.get_text(
            url=route["url"],
            params=route.get("params"),
            headers=route["headers"],
        )

    async def fetch_match_detail(self, tie_id: int | str) -> ApiResponse:
        """Fetch one T.League tie detail HTML page."""
        route = get_tleague_match_route(tie_id, user_agent=self._user_agent)
        return await self.get_text(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_players_index(self) -> ApiResponse:
        """Fetch the T.League active-season player roster HTML page."""
        route = get_tleague_players_route(user_agent=self._user_agent)
        return await self.get_text(url=route["url"], headers=route["headers"])

    async def fetch_player_detail(
        self, player_id: int | str, season_year: int
    ) -> ApiResponse:
        """Fetch one T.League player profile HTML page for a given season."""
        route = get_tleague_player_route(
            player_id, season_year, user_agent=self._user_agent
        )
        return await self.get_text(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
