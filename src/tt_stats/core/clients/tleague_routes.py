"""Route builders for Japan Nojima T.League (``tleague.jp``) HTML pages."""

from typing import Any

TLEAGUE_BASE_URL = "https://tleague.jp"
TLEAGUE_SCHEDULE_URL = f"{TLEAGUE_BASE_URL}/schedule/"
TLEAGUE_MATCH_DETAIL_URL = f"{TLEAGUE_BASE_URL}/schedule/detail.php"
TLEAGUE_PLAYERS_URL = f"{TLEAGUE_BASE_URL}/player/"
TLEAGUE_PLAYER_DETAIL_URL = f"{TLEAGUE_BASE_URL}/player/detail.php"

MIN_TLEAGUE_SEASON_YEAR = 2018
MAX_TLEAGUE_SEASON_YEAR = 2100

DEFAULT_TLEAGUE_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36"
)

_TLEAGUE_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "ja,en-US;q=0.9,en;q=0.8",
    "referer": f"{TLEAGUE_BASE_URL}/",
}


def _validate_season_year(season_year: int) -> str:
    """Validate a T.League season start year (e.g. ``2026`` for ``2026-2027``)."""
    if (
        isinstance(season_year, bool)
        or not isinstance(season_year, int)
        or not (MIN_TLEAGUE_SEASON_YEAR <= season_year <= MAX_TLEAGUE_SEASON_YEAR)
    ):
        raise ValueError(
            f"Invalid season_year {season_year!r}; expected an int between "
            f"{MIN_TLEAGUE_SEASON_YEAR} and {MAX_TLEAGUE_SEASON_YEAR}"
        )
    return str(season_year)


def _validate_positive_int_id(value: int | str, *, name: str) -> str:
    """Validate a positive integer ID (e.g. ``tie_id`` or ``player_id``)."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError(f"Invalid {name} query parameter: {value!r}")
        return str(value)
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or not value.isascii()
        or not value.isdigit()
        or int(value) <= 0
    ):
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    return str(int(value))


def get_tleague_schedule_route(
    season_year: int | None = None,
    *,
    user_agent: str = DEFAULT_TLEAGUE_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the T.League schedule page.

    When ``season_year`` is ``None``, requests the default ``/schedule/`` page
    which selects the active season in the dropdown.
    """
    route: dict[str, Any] = {
        "method": "GET",
        "url": TLEAGUE_SCHEDULE_URL,
        "headers": {
            **_TLEAGUE_HTML_HEADERS,
            "user-agent": user_agent,
        },
    }
    if season_year is not None:
        route["params"] = {"season": _validate_season_year(season_year)}
    return route


def get_tleague_match_route(
    tie_id: int | str,
    *,
    user_agent: str = DEFAULT_TLEAGUE_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one T.League tie detail page."""
    validated_id = _validate_positive_int_id(tie_id, name="tie_id")
    return {
        "method": "GET",
        "url": TLEAGUE_MATCH_DETAIL_URL,
        "params": {"id": validated_id},
        "headers": {
            **_TLEAGUE_HTML_HEADERS,
            "user-agent": user_agent,
        },
    }


def get_tleague_players_route(
    *,
    user_agent: str = DEFAULT_TLEAGUE_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the T.League current-season player roster page."""
    return {
        "method": "GET",
        "url": TLEAGUE_PLAYERS_URL,
        "headers": {
            **_TLEAGUE_HTML_HEADERS,
            "user-agent": user_agent,
        },
    }


def get_tleague_player_route(
    player_id: int | str,
    season_year: int,
    *,
    user_agent: str = DEFAULT_TLEAGUE_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one T.League player profile page for a season."""
    validated_player_id = _validate_positive_int_id(player_id, name="player_id")
    validated_year = _validate_season_year(season_year)
    return {
        "method": "GET",
        "url": TLEAGUE_PLAYER_DETAIL_URL,
        "params": {"player": validated_player_id, "year": validated_year},
        "headers": {
            **_TLEAGUE_HTML_HEADERS,
            "user-agent": user_agent,
        },
    }
