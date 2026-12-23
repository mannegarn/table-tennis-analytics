"""Pure-stdlib HTML parsers for Polish table tennis leagues (``pzts.pl``).

All parsers raise :class:`tt_stats.core.clients.http.ApiPayloadError` when
required page markers are missing (for example on HTTP 200 empty shells for
invalid IDs or wrong-league/wrong-season pages), so broken responses can never
land as empty data.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.pl_superliga_api import classify_pl_superliga_division
from tt_stats.core.clients.pl_superliga_routes import (
    MAX_PL_SUPERLIGA_SEASON_YEAR,
    MIN_PL_SUPERLIGA_SEASON_YEAR,
    PL_SUPERLIGA_BASE_URL,
)

_VOID_HTML_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

_CLOSES_P_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "div",
        "dl",
        "fieldset",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "ul",
    }
)

_TABLE_SECTION_TAGS = frozenset({"thead", "tbody", "tfoot"})
_TABLE_CELL_TAGS = frozenset({"td", "th"})

_SIDEBAR_CLASSES = frozenset({"td-main-sidebar"})
_SIDEBAR_TAGS = frozenset({"aside"})

_ALLOWED_PZTS_HOSTS = frozenset({"www.pzts.pl", "pzts.pl"})
_ALLOWED_LINK_KINDS = frozenset(
    {"sezon", "liga", "mecz", "druzyna", "zawodnik", "sedzia"}
)

_PL_DIACRITICS_TABLE = str.maketrans(
    "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ",
    "acelnoszzacelnoszz",
)

_ASCII_POSITIVE_INT_RE = re.compile(r"^[1-9][0-9]*$", re.ASCII)
_SEASON_RE = re.compile(
    r"(?<!\d)(20\d{2})\s*[-\u2010-\u2015\u2212/]\s*(20\d{2})(?!\d)",
)
_EXACT_SEASON_LINK_RE = re.compile(
    r"^(?:sezon\s+)?(20\d{2})\s*[-\u2010-\u2015\u2212/]\s*(20\d{2})$",
    re.IGNORECASE,
)
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b", re.ASCII)
_TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b", re.ASCII)
_SCORE_PAIR_RE = re.compile(r"^(\d{1,3})\s*:\s*(\d{1,3})$", re.ASCII)
_LEADING_SCORE_PAIR_RE = re.compile(r"^(\d{1,3})\s*:\s*(\d{1,3})(?!\d)", re.ASCII)
_BLANK_SCORE_PLACEHOLDER_RE = re.compile(r"^[-\u2010-\u2015\u2212:\s]+$")
_TIE_ROUND_RE = re.compile(
    r"^([^\s(]+)(?:\s*\(\s*kolejka\s+([^)]+)\s*\))?$",
    re.IGNORECASE,
)
_SLOT_MATCH_ORDER_RE = re.compile(r"\bmecz\s+(\d+)\b", re.IGNORECASE)
_SLOT_TABLE_RE = re.compile(r"\bst[oó]ł\s+(\d+)\b", re.IGNORECASE)
_BIRTH_YEAR_RE = re.compile(r"\bur\.\s*(\d{4})\b", re.IGNORECASE | re.ASCII)
_AGE_DISPLAYED_RE = re.compile(r"\(\s*(\d{1,3})\s*l\.\s*\)", re.IGNORECASE)
_WIN_RATE_PCT_RE = re.compile(r"^(\d{1,3})\s*%$", re.ASCII)
_RANK_RE = re.compile(r"^(\d+)\.?$", re.ASCII)
_TEAM_AVATAR_ID_RE = re.compile(r"/gfx/herby/([1-9][0-9]*)\.", re.IGNORECASE)
_PLAYER_AVATAR_ID_RE = re.compile(r"/gfx/zawodnicy/([1-9][0-9]*)\.", re.IGNORECASE)

_MIN_BIRTH_YEAR = 1920
_MAX_BIRTH_YEAR = 2030

# Strict allowlist for team info/equipment blocks so club manager personal PII
# (Osoba odpowiedzialna, Numer telefonu, Adres e-mail) is never persisted.
_TEAM_INFO_ALLOWLIST: dict[str, str] = {
    "adres hali": "venue_address",
    "adres hali rezerwowej": "reserve_venue_address",
    "strona internetowa": "website_url",
    "podloze": "flooring",
    "stoly": "table_model",
    "pilki": "ball_model",
}


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Serialize parsed JSONB payloads deterministically for hashing and landing."""
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


@dataclass
class _Node:
    """Minimal HTML DOM node built with :mod:`html.parser`."""

    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[_Node | str] = field(default_factory=list)

    def classes(self) -> frozenset[str]:
        raw = self.attrs.get("class", "")
        return frozenset(raw.split()) if raw else frozenset()

    def has_class(self, name: str) -> bool:
        return name in self.classes()

    def element_children(self) -> list[_Node]:
        return [child for child in self.children if isinstance(child, _Node)]

    def iter_elements(
        self,
        tag: str | None = None,
        *,
        include_self: bool = False,
        exclude_classes: frozenset[str] = frozenset(),
        exclude_tags: frozenset[str] = frozenset(),
        stop_inside_tags: frozenset[str] = frozenset(),
    ) -> list[_Node]:
        found: list[_Node] = []
        start = [self] if include_self else list(reversed(self.element_children()))
        stack: list[_Node] = start
        while stack:
            node = stack.pop()
            if node.tag in exclude_tags:
                continue
            if exclude_classes and (node.classes() & exclude_classes):
                continue
            if tag is None or node.tag == tag:
                found.append(node)
            if node.tag in stop_inside_tags:
                continue
            for child in reversed(node.element_children()):
                stack.append(child)
        return found

    def text(
        self,
        *,
        exclude_tags: frozenset[str] = frozenset(),
        exclude_nodes: frozenset[int] = frozenset(),
    ) -> str:
        parts: list[str] = []
        skip_tags = exclude_tags | {"script", "style"}
        stack: list[_Node | str] = list(reversed(self.children))
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                parts.append(item)
            elif item.tag not in skip_tags and id(item) not in exclude_nodes:
                if item.tag == "br":
                    parts.append(" ")
                for child in reversed(item.children):
                    stack.append(child)
        return " ".join("".join(parts).split())


class _TreeBuilder(HTMLParser):
    """Build a lightweight :class:`_Node` tree with HTML5 implicit closing."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node(tag="document")
        self._stack: list[_Node] = [self.root]

    def _close_if_open(
        self, targets: frozenset[str], *, stop_at: frozenset[str]
    ) -> None:
        for idx in range(len(self._stack) - 1, 0, -1):
            open_tag = self._stack[idx].tag
            if open_tag in targets:
                del self._stack[idx:]
                return
            if open_tag in stop_at:
                return

    def _apply_implicit_closes(self, lowered: str) -> None:
        if lowered in _CLOSES_P_TAGS:
            self._close_if_open(
                frozenset({"p"}),
                stop_at=frozenset({"div", "table", "td", "th", "li", "section"}),
            )
        if lowered in _TABLE_CELL_TAGS:
            self._close_if_open(_TABLE_CELL_TAGS, stop_at=frozenset({"tr", "table"}))
        elif lowered == "tr":
            self._close_if_open(
                frozenset({"tr", "td", "th"}),
                stop_at=frozenset({"table", "thead", "tbody", "tfoot"}),
            )
        elif lowered in _TABLE_SECTION_TAGS:
            self._close_if_open(
                _TABLE_SECTION_TAGS | frozenset({"tr", "td", "th"}),
                stop_at=frozenset({"table"}),
            )
        elif lowered == "li":
            self._close_if_open(frozenset({"li"}), stop_at=frozenset({"ul", "ol"}))
        elif lowered in {"dt", "dd"}:
            self._close_if_open(frozenset({"dt", "dd"}), stop_at=frozenset({"dl"}))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        self._apply_implicit_closes(lowered)
        attr_map = {
            key.lower(): ("" if value is None else value) for key, value in attrs
        }
        node = _Node(tag=lowered, attrs=attr_map)
        self._stack[-1].children.append(node)
        if lowered not in _VOID_HTML_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        self._apply_implicit_closes(lowered)
        attr_map = {
            key.lower(): ("" if value is None else value) for key, value in attrs
        }
        node = _Node(tag=lowered, attrs=attr_map)
        self._stack[-1].children.append(node)

    def handle_data(self, data: str) -> None:
        if data:
            self._stack[-1].children.append(data)

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx].tag == lowered:
                del self._stack[idx:]
                break


def _parse_dom(html: str) -> _Node:
    if not isinstance(html, str) or not html.strip():
        raise ApiPayloadError("Empty HTML response from pzts.pl")
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def _validate_expected_id(value: int | None, *, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"Invalid {name}: {value!r}")
    return value


def _fold_pl(text: str) -> str:
    return " ".join(text.translate(_PL_DIACRITICS_TABLE).lower().split())


def _is_placeholder_text(text: str | None) -> bool:
    return not text or not text.strip(" -\u2010\u2011\u2012\u2013\u2014\u2015\u2212")


def _is_blank_score_placeholder(text: str | None) -> bool:
    if text is None:
        return True
    cleaned = text.strip()
    return not cleaned or _BLANK_SCORE_PLACEHOLDER_RE.match(cleaned) is not None


def _extract_pzts_id(href: str | None, kind: str) -> int | None:
    """Extract a positive PZTS integer ID from query (``?id=N``) or path (``/N/``)."""
    if kind not in _ALLOWED_LINK_KINDS:
        raise ValueError(f"Unsupported PZTS link kind: {kind!r}")
    if not isinstance(href, str):
        return None
    cleaned = href.strip()
    if not cleaned or cleaned.startswith(("#", "javascript:", "mailto:")):
        return None

    lowered = cleaned.lower()
    if "blackhole" in lowered or "/wp-admin/" in lowered:
        return None

    try:
        resolved = urljoin(PL_SUPERLIGA_BASE_URL, cleaned)
        parsed = urlparse(resolved)
        port = parsed.port
    except ValueError:
        return None

    if parsed.scheme not in {"http", "https"}:
        return None
    if parsed.username or parsed.password:
        return None
    if port not in {None, 80, 443}:
        return None
    hostname = (parsed.hostname or "").lower()
    if hostname not in _ALLOWED_PZTS_HOSTS:
        return None
    if "blackhole" in parsed.query.lower() or "/wp-admin/" in parsed.path.lower():
        return None

    path = parsed.path.rstrip("/")
    prefix = f"/rozgrywki-ligowe/{kind}"
    if path == prefix:
        values = parse_qs(parsed.query, keep_blank_values=True).get("id")
        if not values or len(values) != 1:
            return None
        candidate = values[0].strip()
        if _ASCII_POSITIVE_INT_RE.match(candidate):
            return int(candidate)
        return None

    if path.startswith(f"{prefix}/"):
        rest = path[len(prefix) + 1 :]
        if "/" not in rest and _ASCII_POSITIVE_INT_RE.match(rest):
            return int(rest)

    return None


def _validate_season_years(start_year: int, end_year: int) -> tuple[str, int] | None:
    if end_year != start_year + 1:
        return None
    if not (MIN_PL_SUPERLIGA_SEASON_YEAR <= start_year <= MAX_PL_SUPERLIGA_SEASON_YEAR):
        return None
    return f"{start_year}-{end_year}", start_year


def _parse_season_label(text: str) -> tuple[str, int] | None:
    match = _SEASON_RE.search(text)
    if match is None:
        return None
    return _validate_season_years(int(match.group(1)), int(match.group(2)))


def _parse_exact_season_link_label(text: str) -> tuple[str, int] | None:
    match = _EXACT_SEASON_LINK_RE.match(" ".join(text.split()))
    if match is None:
        return None
    return _validate_season_years(int(match.group(1)), int(match.group(2)))


def _parse_iso_date(text: str) -> str | None:
    match = _DATE_RE.search(text)
    if match is None:
        return None
    candidate = match.group(1)
    try:
        return dt.date.fromisoformat(candidate).isoformat()
    except ValueError:
        return None


def _parse_local_time(text: str) -> str | None:
    match = _TIME_RE.search(text)
    if match is None:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def _parse_int_or_none(text: str) -> int | None:
    cleaned = text.strip()
    if cleaned.isascii() and cleaned.isdigit():
        return int(cleaned)
    return None


def _parse_score_pair(text: str) -> tuple[int, int] | None:
    match = _SCORE_PAIR_RE.match(text.strip())
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def _parse_leading_score_pair(text: str) -> tuple[int, int] | None:
    match = _LEADING_SCORE_PAIR_RE.match(text.strip())
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def _direct_table_rows(table: _Node) -> list[_Node]:
    """Return only ``<tr>`` rows belonging directly to ``table`` (not nested tables)."""
    rows: list[_Node] = []
    for child in table.element_children():
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in _TABLE_SECTION_TAGS:
            for sub in child.element_children():
                if sub.tag == "tr":
                    rows.append(sub)
    return rows


def _parse_pzts_person_name(node: _Node) -> tuple[str | None, str | None, str | None]:
    """Extract ``(surname, given_name, full_name)`` from a PZTS name element.

    PZTS wraps family names in ``<span class="uppercase">`` (including
    multi-word and hyphenated surnames like ``Coelho Da Silva`` or
    ``Grzybowska-Franc``). Excluding the exact uppercase node by object ID
    preserves repeated tokens like ``Kim Kim``.
    """
    full_name = node.text(exclude_tags=frozenset({"small"}))
    if not full_name:
        return None, None, None

    uppercase_spans = [
        span
        for span in node.iter_elements(
            "span",
            exclude_tags=frozenset({"small"}),
        )
        if span.has_class("uppercase") and span.text()
    ]
    if len(uppercase_spans) == 1:
        surname_node = uppercase_spans[0]
        surname = surname_node.text()
        given_name = (
            node.text(
                exclude_tags=frozenset({"small"}),
                exclude_nodes=frozenset({id(surname_node)}),
            )
            or None
        )
        return surname, given_name, full_name

    return None, None, full_name


def _find_main_content(root: _Node) -> _Node | None:
    for div in root.iter_elements("div"):
        if div.has_class("td-main-content"):
            return div
    return None


def _find_page_content(main_content: _Node) -> _Node:
    for div in main_content.iter_elements("div"):
        if div.has_class("td-page-content"):
            return div
    return main_content


def _find_first_h1(node: _Node) -> _Node | None:
    for h1 in node.iter_elements("h1"):
        if h1.has_class("entry-title") or h1.has_class("td-page-title"):
            return h1
    headings = node.iter_elements("h1")
    return headings[0] if headings else None


def _parse_leagues_navbar(root: _Node) -> dict[str, Any]:
    """Parse ``.pzts-leagues-navbar`` season, league list, and active league."""
    navbar: _Node | None = None
    for div in root.iter_elements("div"):
        if div.has_class("pzts-leagues-navbar"):
            navbar = div
            break

    if navbar is None:
        return {
            "found": False,
            "season": None,
            "season_start_year": None,
            "leagues": [],
            "active_league_id": None,
            "active_league_name": None,
        }

    # Find .td-pb-row blocks anywhere under .pzts-leagues-navbar (tolerant of
    # an intermediate .td-container wrapper, without nesting into sub-rows).
    rows: list[_Node] = []
    stack: list[_Node] = list(reversed(navbar.element_children()))
    while stack:
        elem = stack.pop()
        if elem.tag == "div" and elem.has_class("td-pb-row"):
            rows.append(elem)
            continue
        for child in reversed(elem.element_children()):
            stack.append(child)
    if not rows:
        rows = [navbar]

    season: str | None = None
    season_start_year: int | None = None
    leagues: list[dict[str, Any]] = []
    seen_league_ids: set[int] = set()

    first_row = rows[0]
    first_h5s = first_row.iter_elements("h5")
    if first_h5s:
        parsed_season = _parse_season_label(first_h5s[0].text())
        if parsed_season is not None:
            season, season_start_year = parsed_season

    for anchor in first_row.iter_elements("a"):
        league_id = _extract_pzts_id(anchor.attrs.get("href"), "liga")
        if league_id is None or league_id in seen_league_ids:
            continue
        league_name = anchor.text()
        if not league_name:
            continue
        seen_league_ids.add(league_id)
        leagues.append(
            {
                "league_id": league_id,
                "league_name": league_name,
                "division": classify_pl_superliga_division(league_name),
            }
        )

    active_league_id: int | None = None
    active_league_name: str | None = None
    if len(rows) >= 2:
        second_row = rows[1]
        second_h5s = second_row.iter_elements("h5")
        if second_h5s:
            active_league_name = second_h5s[0].text() or None
        for anchor in second_row.iter_elements("a"):
            lid = _extract_pzts_id(anchor.attrs.get("href"), "liga")
            if lid is not None:
                active_league_id = lid
                break

    return {
        "found": True,
        "season": season,
        "season_start_year": season_start_year,
        "leagues": leagues,
        "active_league_id": active_league_id,
        "active_league_name": active_league_name,
    }


def _extract_team_cell(td: _Node) -> tuple[int | None, str | None]:
    """Extract ``(team_id, team_name)`` from a PZTS team table cell."""
    preferred_anchors: list[_Node] = []
    fallback_anchors: list[_Node] = []
    for div in td.iter_elements("div"):
        if div.has_class("pzts-leagues-team__details") or div.has_class("team-details"):
            preferred_anchors.extend(div.iter_elements("a"))
    fallback_anchors.extend(td.iter_elements("a"))

    team_id: int | None = None
    team_name: str | None = None
    for anchor in preferred_anchors + fallback_anchors:
        candidate_id = _extract_pzts_id(anchor.attrs.get("href"), "druzyna")
        if candidate_id is None:
            continue
        if team_id is None:
            team_id = candidate_id
        candidate_name = anchor.text()
        if candidate_name and team_name is None:
            team_name = candidate_name
            team_id = candidate_id
            break

    if team_name is None:
        team_name = td.text() or None
    return team_id, team_name


def _extract_tie_number_and_round(td: _Node) -> tuple[str | None, str | None]:
    """Parse ``101<br/>1`` or ``673`` before child status ``<div>`` elements."""
    segments: list[str] = []
    current: list[str] = []
    for child in td.children:
        if isinstance(child, str):
            current.append(child)
        elif child.tag == "br":
            token = " ".join("".join(current).split())
            if token:
                segments.append(token)
            current = []
        elif child.tag == "div":
            break
        elif child.tag not in {"script", "style"}:
            text = child.text()
            if text:
                current.append(f" {text} ")
    tail = " ".join("".join(current).split())
    if tail:
        segments.append(tail)

    tie_number = segments[0] if segments else None
    round_number = segments[1] if len(segments) >= 2 else None
    return tie_number, round_number


def _has_verified_badge(td: _Node) -> bool:
    for div in td.iter_elements("div"):
        style = div.attrs.get("style", "").lower()
        if "#16a30b" in style:
            return True
    return False


def _extract_tippy_notes(td: _Node) -> str | None:
    notes: list[str] = []
    for elem in td.iter_elements():
        content = " ".join(elem.attrs.get("data-tippy-content", "").split())
        if content and content not in notes:
            notes.append(content)
    return " | ".join(notes) if notes else None


def _extract_avatar_id(header_node: _Node, pattern: re.Pattern[str]) -> int | None:
    for img in header_node.iter_elements("img"):
        src = img.attrs.get("src", "")
        match = pattern.search(src)
        if match is not None:
            return int(match.group(1))
    return None


def _extract_rubber_side_players(td: _Node) -> list[dict[str, Any]]:
    """Extract all unique players on one rubber side, preserving partner order.

    Groups every ``/zawodnik/`` anchor in ``td`` by ``player_id`` (preferring
    anchors inside ``.player-details`` with visible text over avatar links),
    so doubles cells missing ``.pzts-leagues-player`` wrappers never lose the
    second partner.
    """
    detail_anchor_ids: set[int] = set()
    for div in td.iter_elements("div"):
        if div.has_class("player-details"):
            for anchor in div.iter_elements("a"):
                detail_anchor_ids.add(id(anchor))

    player_order: list[int] = []
    best_by_id: dict[int, tuple[int, _Node]] = {}

    for anchor in td.iter_elements("a"):
        pid = _extract_pzts_id(anchor.attrs.get("href"), "zawodnik")
        if pid is None:
            continue
        has_text = bool(anchor.text())
        in_details = id(anchor) in detail_anchor_ids
        rank = 2 if (in_details and has_text) else (1 if has_text else 0)
        if pid not in best_by_id:
            player_order.append(pid)
            best_by_id[pid] = (rank, anchor)
        elif rank > best_by_id[pid][0]:
            best_by_id[pid] = (rank, anchor)

    players: list[dict[str, Any]] = []
    for pid in player_order:
        _, chosen_anchor = best_by_id[pid]
        surname, given_name, full_name = _parse_pzts_person_name(chosen_anchor)
        players.append(
            {
                "player_id": pid,
                "surname": surname,
                "given_name": given_name,
                "full_name": full_name,
            }
        )
    return players


def _parse_rubber_games(
    small_node: _Node,
) -> tuple[str | None, list[dict[str, int]], bool, int | None, int | None, str | None]:
    """Parse game scores and optional ``<small>(mecz X, stół Y)</small>`` metadata."""
    slot_meta_parts = [
        node.text() for node in small_node.iter_elements("small") if node.text()
    ]
    slot_meta_raw = " ".join(slot_meta_parts) or None

    match_order_number: int | None = None
    table_number: int | None = None
    if slot_meta_raw is not None:
        order_match = _SLOT_MATCH_ORDER_RE.search(slot_meta_raw)
        if order_match is not None:
            match_order_number = int(order_match.group(1))
        table_match = _SLOT_TABLE_RE.search(slot_meta_raw)
        if table_match is not None:
            table_number = int(table_match.group(1))

    games_raw = small_node.text(exclude_tags=frozenset({"small"})) or None
    games: list[dict[str, int]] = []
    has_malformed_game_score = False

    if games_raw is not None and not _is_blank_score_placeholder(games_raw):
        tokens = games_raw.split(",")
        for game_number, raw_token in enumerate(tokens, start=1):
            token = raw_token.strip()
            if not token:
                has_malformed_game_score = True
                continue
            pair = _parse_score_pair(token)
            if pair is None:
                has_malformed_game_score = True
                continue
            games.append(
                {
                    "game_number": game_number,
                    "home_points": pair[0],
                    "away_points": pair[1],
                }
            )

    return (
        games_raw,
        games,
        has_malformed_game_score,
        match_order_number,
        table_number,
        slot_meta_raw,
    )


def _extract_roster_country_after_br(detail_div: _Node) -> str | None:
    """Extract country text appearing after ``<br>`` in a team roster row."""
    seen_br = False
    parts: list[str] = []
    for child in detail_div.children:
        if isinstance(child, _Node) and child.tag == "br":
            if seen_br:
                parts.append(" ")
            seen_br = True
            continue
        if not seen_br:
            continue
        if isinstance(child, str):
            parts.append(child)
        elif child.tag not in {"script", "style"}:
            parts.append(child.text())
    cleaned = " ".join("".join(parts).split())
    return cleaned or None


def _table_first_header_text(table: _Node) -> str:
    for tr in _direct_table_rows(table):
        ths = [child for child in tr.element_children() if child.tag == "th"]
        if ths:
            return ths[0].text()
    return ""


# --- Public page parsers ----------------------------------------------------


def parse_index_page(html: str) -> dict[str, Any]:
    """Parse ``https://www.pzts.pl/rozgrywki-ligowe/`` for active + past seasons."""
    root = _parse_dom(html)
    main_content = _find_main_content(root)
    if main_content is None:
        raise ApiPayloadError("Index page missing .td-main-content")

    h1 = _find_first_h1(main_content)
    if h1 is None:
        raise ApiPayloadError("Index page missing h1.entry-title")

    h1_title = h1.text(exclude_tags=frozenset({"small"}))
    if "rozgrywki ligowe" not in _fold_pl(h1_title):
        raise ApiPayloadError(f"Index page unexpected heading: {h1_title!r}")

    small_nodes = h1.iter_elements("small")
    parsed_h1_season = (
        _parse_season_label(small_nodes[0].text()) if small_nodes else None
    )
    if parsed_h1_season is None:
        raise ApiPayloadError(f"Index page missing valid season in h1: {h1.text()!r}")
    current_season, current_season_start_year = parsed_h1_season

    navbar = _parse_leagues_navbar(root)
    if not navbar["found"] or not navbar["leagues"]:
        raise ApiPayloadError(
            "Index page missing .pzts-leagues-navbar with active leagues"
        )
    if navbar["season"] is not None and navbar["season"] != current_season:
        raise ApiPayloadError(
            f"Index page season mismatch: h1={current_season!r}, "
            f"navbar={navbar['season']!r}"
        )

    seasons_by_id: dict[int, dict[str, Any]] = {}
    for anchor in root.iter_elements(
        "a",
        exclude_classes=_SIDEBAR_CLASSES,
        exclude_tags=_SIDEBAR_TAGS,
    ):
        season_id = _extract_pzts_id(anchor.attrs.get("href"), "sezon")
        if season_id is None:
            continue
        parsed_season = _parse_exact_season_link_label(anchor.text())
        if parsed_season is None:
            continue
        season_label, start_year = parsed_season
        existing = seasons_by_id.get(season_id)
        if existing is not None:
            if existing["season"] != season_label:
                raise ApiPayloadError(
                    f"Conflicting season labels for season_id={season_id}: "
                    f"{existing['season']!r} vs {season_label!r}"
                )
            continue
        seasons_by_id[season_id] = {
            "season_id": season_id,
            "season": season_label,
            "season_start_year": start_year,
        }

    seasons = sorted(
        seasons_by_id.values(),
        key=lambda row: (row["season_start_year"], row["season_id"]),
        reverse=True,
    )

    return {
        "current_season": current_season,
        "current_season_start_year": current_season_start_year,
        "current_leagues": navbar["leagues"],
        "seasons": seasons,
    }


def parse_season_page(
    html: str,
    *,
    expected_season_id: int | None = None,
) -> dict[str, Any]:
    """Parse ``/rozgrywki-ligowe/sezon/{id}/`` for that season's league list."""
    validated_season_id = _validate_expected_id(
        expected_season_id, name="expected_season_id"
    )
    root = _parse_dom(html)
    main_content = _find_main_content(root)
    if main_content is None:
        raise ApiPayloadError("Season page missing .td-main-content")

    h1 = _find_first_h1(main_content)
    if h1 is None:
        raise ApiPayloadError("Season page missing h1.entry-title")

    h1_title = h1.text(exclude_tags=frozenset({"small"}))
    if "rozgrywki ligowe" not in _fold_pl(h1_title):
        raise ApiPayloadError(f"Season page unexpected heading: {h1_title!r}")

    small_nodes = h1.iter_elements("small")
    parsed_season = _parse_season_label(small_nodes[0].text()) if small_nodes else None
    if parsed_season is None:
        raise ApiPayloadError(
            f"Season page missing valid <small>YYYY/YYYY</small> season "
            f"(h1={h1.text()!r})"
        )
    season, season_start_year = parsed_season

    navbar = _parse_leagues_navbar(root)
    if navbar["season"] is not None and navbar["season"] != season:
        raise ApiPayloadError(
            f"Season page season mismatch: h1={season!r}, navbar={navbar['season']!r}"
        )

    page_content = _find_page_content(main_content)
    leagues: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    # Prefer league titles in h3.td-module-title; fall back to any non-empty
    # /liga/ link inside .td_module_wrap cards, excluding sidebars.
    title_anchors: list[_Node] = []
    for h3 in page_content.iter_elements(
        "h3",
        exclude_classes=_SIDEBAR_CLASSES,
        exclude_tags=_SIDEBAR_TAGS,
    ):
        if h3.has_class("td-module-title") or h3.has_class("entry-title"):
            title_anchors.extend(h3.iter_elements("a"))

    fallback_anchors: list[_Node] = []
    for module in page_content.iter_elements(
        "div",
        exclude_classes=_SIDEBAR_CLASSES,
        exclude_tags=_SIDEBAR_TAGS,
    ):
        if module.has_class("td_module_wrap"):
            fallback_anchors.extend(module.iter_elements("a"))

    for anchor in title_anchors + fallback_anchors:
        league_id = _extract_pzts_id(anchor.attrs.get("href"), "liga")
        if league_id is None or league_id in seen_ids:
            continue
        league_name = anchor.text()
        if not league_name:
            continue
        seen_ids.add(league_id)
        leagues.append(
            {
                "league_id": league_id,
                "league_name": league_name,
                "division": classify_pl_superliga_division(league_name),
            }
        )

    if not leagues:
        raise ApiPayloadError(f"Season page for {season} contained no league cards")

    return {
        "season_id": validated_season_id,
        "season": season,
        "season_start_year": season_start_year,
        "leagues": leagues,
    }


def parse_league_page(
    html: str,
    *,
    expected_league_id: int | None = None,
) -> dict[str, Any]:
    """Parse ``/rozgrywki-ligowe/liga/?id={id}`` standings and tie schedules."""
    validated_league_id = _validate_expected_id(
        expected_league_id, name="expected_league_id"
    )
    root = _parse_dom(html)
    main_content = _find_main_content(root)
    if main_content is None:
        raise ApiPayloadError("League page missing .td-main-content")

    h1 = _find_first_h1(main_content)
    if h1 is None:
        raise ApiPayloadError("League page missing h1.entry-title")

    league_name = h1.text(exclude_tags=frozenset({"small"}))
    if _is_placeholder_text(league_name):
        raise ApiPayloadError(
            f"League page has empty/placeholder h1 league name: {league_name!r}"
        )

    small_nodes = h1.iter_elements("small")
    parsed_season = _parse_season_label(small_nodes[0].text()) if small_nodes else None
    if parsed_season is None:
        raise ApiPayloadError(f"League page {league_name!r} missing valid season in h1")
    season, season_start_year = parsed_season

    navbar = _parse_leagues_navbar(root)
    if navbar["season"] is not None and navbar["season"] != season:
        raise ApiPayloadError(
            f"League page season mismatch: h1={season!r}, navbar={navbar['season']!r}"
        )
    active_league_id: int | None = navbar["active_league_id"]
    if validated_league_id is not None:
        if active_league_id is None:
            raise ApiPayloadError(
                f"League page missing navbar identity marker for "
                f"league_id={validated_league_id}"
            )
        if active_league_id != validated_league_id:
            raise ApiPayloadError(
                f"League page league_id mismatch: expected {validated_league_id}, "
                f"found {active_league_id}"
            )

    resolved_league_id = (
        validated_league_id if validated_league_id is not None else active_league_id
    )

    # Walk .td-page-content in document order (without descending into nested
    # tables) so an unclosed WordPress .td-block-title-wrap <div> can never
    # mis-assign a table's section heading.
    page_content = _find_page_content(main_content)
    standings: list[dict[str, Any]] = []
    matches: list[dict[str, Any]] = []
    matches_by_id: dict[int, dict[str, Any]] = {}
    current_block_title: str | None = None

    for elem in page_content.iter_elements(
        exclude_classes=_SIDEBAR_CLASSES,
        exclude_tags=_SIDEBAR_TAGS,
        stop_inside_tags=frozenset({"table"}),
    ):
        if elem.tag == "h4" and elem.has_class("td-block-title"):
            current_block_title = elem.text() or None
            continue
        if elem.tag != "table":
            continue

        if elem.has_class("pzts-leagues-table--matches"):
            section_title = current_block_title
            for tr in _direct_table_rows(elem):
                tds = [child for child in tr.element_children() if child.tag == "td"]
                if len(tds) < 6:
                    continue

                match_id: int | None = None
                for anchor in tds[5].iter_elements("a"):
                    match_id = _extract_pzts_id(anchor.attrs.get("href"), "mecz")
                    if match_id is not None:
                        break
                if match_id is None:
                    raise ApiPayloadError(
                        f"League page {resolved_league_id} match row missing "
                        f"valid /mecz/ link: {tr.text()!r}"
                    )

                date_cell_text = tds[0].text()
                match_date = _parse_iso_date(date_cell_text)
                match_time = _parse_local_time(date_cell_text)

                tie_number, round_number = _extract_tie_number_and_round(tds[1])
                is_verified_badge = _has_verified_badge(tds[1])
                schedule_note = _extract_tippy_notes(tds[1])

                home_team_id, home_team_name = _extract_team_cell(tds[2])
                away_team_id, away_team_name = _extract_team_cell(tds[3])

                score_spans = [
                    span
                    for span in tds[4].iter_elements("span")
                    if span.has_class("pzts-leagues-result--medium")
                ]
                score_raw = (
                    score_spans[0].text() if score_spans else tds[4].text()
                ) or None
                parsed_score = (
                    _parse_score_pair(score_raw) if score_raw is not None else None
                )
                if parsed_score is not None:
                    parsed_home, parsed_away = parsed_score
                    home_score: int | None = parsed_home
                    away_score: int | None = parsed_away
                    is_completed = (
                        max(parsed_home, parsed_away) >= 3 or is_verified_badge
                    )
                else:
                    home_score = None
                    away_score = None
                    is_completed = False

                match_row: dict[str, Any] = {
                    "match_id": match_id,
                    "section_title": section_title,
                    "match_date": match_date,
                    "match_time": match_time,
                    "tie_number": tie_number,
                    "round_number": round_number,
                    "is_verified_badge": is_verified_badge,
                    "schedule_note": schedule_note,
                    "home_team_id": home_team_id,
                    "home_team_name": home_team_name,
                    "away_team_id": away_team_id,
                    "away_team_name": away_team_name,
                    "score_raw": score_raw,
                    "home_score": home_score,
                    "away_score": away_score,
                    "is_completed": is_completed,
                }
                existing_match = matches_by_id.get(match_id)
                if existing_match is not None:
                    # PZTS repeats 2023/24 'Faza o utrzymanie' ties verbatim
                    # at the bottom of 'Faza zasadnicza'. Deduplicate exact
                    # cross-section copies (keeping the first, more specific
                    # section), while still failing loudly on same-section or
                    # conflicting duplicates.
                    existing_core = {
                        k: v for k, v in existing_match.items() if k != "section_title"
                    }
                    candidate_core = {
                        k: v for k, v in match_row.items() if k != "section_title"
                    }
                    if (
                        existing_match["section_title"] != section_title
                        and existing_core == candidate_core
                    ):
                        continue
                    raise ApiPayloadError(
                        f"Duplicate match_id={match_id} on league page "
                        f"{resolved_league_id}"
                    )
                matches_by_id[match_id] = match_row
                matches.append(match_row)
            continue

        # Standings table under "Tabela" (header starts with "Poz.").
        first_header = _fold_pl(_table_first_header_text(elem))
        is_tabela = (
            current_block_title is not None
            and _fold_pl(current_block_title) == "tabela"
        )
        if first_header.startswith("poz") or is_tabela:
            for tr in _direct_table_rows(elem):
                tds = [child for child in tr.element_children() if child.tag == "td"]
                if len(tds) < 7:
                    continue
                rank_match = _RANK_RE.match(tds[0].text())
                rank = int(rank_match.group(1)) if rank_match is not None else None

                zone_label: str | None = None
                for span in tds[0].iter_elements("span"):
                    for cls in sorted(span.classes()):
                        if cls.startswith("label--") and len(cls) > len("label--"):
                            zone_label = cls[len("label--") :]
                            break
                    if zone_label is not None:
                        break

                team_id, team_name = _extract_team_cell(tds[1])
                if team_id is None or not team_name:
                    continue

                rubbers_pair = _parse_leading_score_pair(tds[5].text())
                standings.append(
                    {
                        "rank": rank,
                        "zone_label": zone_label,
                        "team_id": team_id,
                        "team_name": team_name,
                        "matches_played": _parse_int_or_none(tds[2].text()),
                        "wins": _parse_int_or_none(tds[3].text()),
                        "losses": _parse_int_or_none(tds[4].text()),
                        "rubbers_for": rubbers_pair[0] if rubbers_pair else None,
                        "rubbers_against": rubbers_pair[1] if rubbers_pair else None,
                        "points": _parse_int_or_none(tds[6].text()),
                    }
                )

    if not standings and not matches:
        raise ApiPayloadError(
            f"League page {resolved_league_id} ({league_name!r}) contained "
            "neither standings nor matches"
        )

    return {
        "league_id": resolved_league_id,
        "league_name": league_name,
        "division": classify_pl_superliga_division(league_name),
        "season": season,
        "season_start_year": season_start_year,
        "standings": standings,
        "matches": matches,
    }


def parse_match_page(
    html: str,
    *,
    expected_match_id: int | None = None,
) -> dict[str, Any]:
    """Parse ``/rozgrywki-ligowe/mecz/?id={id}`` match metadata and rubbers."""
    validated_match_id = _validate_expected_id(
        expected_match_id, name="expected_match_id"
    )
    root = _parse_dom(html)
    main_content = _find_main_content(root)
    if main_content is None:
        raise ApiPayloadError("Match page missing .td-main-content")

    h1 = _find_first_h1(main_content)
    if h1 is None:
        raise ApiPayloadError("Match page missing h1.entry-title")

    # Invalid match IDs (e.g. mecz/?id=999999) return HTTP 200 with h1='-'
    # AND an empty <table class="pzts-leagues-table--match">.
    h1_title = h1.text(exclude_tags=frozenset({"small"}))
    if _is_placeholder_text(h1_title):
        raise ApiPayloadError(
            f"Match page {validated_match_id} has empty/placeholder h1: {h1_title!r}"
        )

    small_nodes = h1.iter_elements("small")
    small_text = small_nodes[0].text() if small_nodes else ""
    parsed_season = _parse_season_label(small_text)
    if parsed_season is None:
        raise ApiPayloadError(
            f"Match page {validated_match_id} missing valid season in h1 <small>: "
            f"{small_text!r}"
        )
    season, season_start_year = parsed_season
    season_match = _SEASON_RE.search(small_text)
    league_name_from_h1 = (
        small_text[: season_match.start()].strip() if season_match is not None else ""
    ) or None

    navbar = _parse_leagues_navbar(root)
    if navbar["season"] is not None and navbar["season"] != season:
        raise ApiPayloadError(
            f"Match page {validated_match_id} season mismatch: "
            f"h1={season!r}, navbar={navbar['season']!r}"
        )
    league_id: int | None = navbar["active_league_id"]
    league_name = navbar["active_league_name"] or league_name_from_h1

    page_content = _find_page_content(main_content)

    # Parse .pzts-leagues-match__information items, excluding sidebars.
    match_datetime_local: str | None = None
    match_date: str | None = None
    match_time: str | None = None
    tie_round_raw: str | None = None
    tie_number: str | None = None
    round_label: str | None = None
    referees: list[dict[str, Any]] = []
    is_verified: bool | None = None
    verification_raw: str | None = None
    cards_raw: str | None = None
    notes: str | None = None
    extra_info: dict[str, str] = {}

    for item in page_content.iter_elements(
        "div",
        exclude_classes=_SIDEBAR_CLASSES,
        exclude_tags=_SIDEBAR_TAGS,
    ):
        if not item.has_class("pzts-leagues-match__information-item"):
            continue
        label_node: _Node | None = None
        value_node: _Node | None = None
        for child in item.iter_elements("div"):
            if label_node is None and child.has_class(
                "pzts-leagues-match__information-label"
            ):
                label_node = child
            elif value_node is None and child.has_class(
                "pzts-leagues-match__information-value"
            ):
                value_node = child
        if label_node is None or value_node is None:
            continue

        raw_label = label_node.text().rstrip(":").strip()
        folded_label = _fold_pl(raw_label)
        value_text = value_node.text()

        if folded_label == "termin":
            match_datetime_local = value_text or None
            match_date = _parse_iso_date(value_text)
            match_time = _parse_local_time(value_text)
        elif folded_label == "numer i kolejka":
            tie_round_raw = value_text or None
            if tie_round_raw is not None:
                tr_match = _TIE_ROUND_RE.match(tie_round_raw)
                if tr_match is not None:
                    tie_number = tr_match.group(1).strip() or None
                    round_label = (
                        tr_match.group(2).strip()
                        if tr_match.group(2) is not None and tr_match.group(2).strip()
                        else None
                    )
        elif folded_label == "sedziowie":
            anchors = value_node.iter_elements("a")
            if anchors:
                for anchor in anchors:
                    ref_id = _extract_pzts_id(anchor.attrs.get("href"), "sedzia")
                    surname, given_name, full_name = _parse_pzts_person_name(anchor)
                    if full_name:
                        referees.append(
                            {
                                "referee_id": ref_id,
                                "surname": surname,
                                "given_name": given_name,
                                "full_name": full_name,
                            }
                        )
            elif value_text:
                referees.append(
                    {
                        "referee_id": None,
                        "surname": None,
                        "given_name": None,
                        "full_name": value_text,
                    }
                )
        elif folded_label == "weryfikacja":
            verification_raw = value_text or None
            lowered_ver = _fold_pl(value_text)
            if lowered_ver == "tak":
                is_verified = True
            elif lowered_ver == "nie":
                is_verified = False
            else:
                is_verified = None
        elif folded_label == "kartki":
            cards_raw = value_text or None
        elif folded_label == "informacje dodatkowe":
            notes = value_text or None
        elif raw_label and value_text:
            extra_info[raw_label] = value_text

    # Locate the match protocol table and validate tr.match-header.
    match_table: _Node | None = None
    for table in page_content.iter_elements(
        "table",
        exclude_classes=_SIDEBAR_CLASSES,
        exclude_tags=_SIDEBAR_TAGS,
        stop_inside_tags=frozenset({"table"}),
    ):
        if table.has_class("pzts-leagues-table--match"):
            match_table = table
            break
    if match_table is None:
        raise ApiPayloadError(
            f"Match page {validated_match_id} missing table.pzts-leagues-table--match"
        )

    rows = _direct_table_rows(match_table)
    header_idx: int | None = None
    for idx, tr in enumerate(rows):
        if tr.has_class("match-header"):
            header_idx = idx
            break
    if header_idx is None:
        raise ApiPayloadError(
            f"Match page {validated_match_id} missing tr.match-header"
        )

    header_tds = [
        child for child in rows[header_idx].element_children() if child.tag == "td"
    ]
    if len(header_tds) < 3:
        raise ApiPayloadError(
            f"Match page {validated_match_id} tr.match-header has "
            f"{len(header_tds)} cells (expected 3)"
        )

    home_team_id, home_team_name = _extract_team_cell(header_tds[0])
    away_team_id, away_team_name = _extract_team_cell(header_tds[2])
    if (
        home_team_id is None
        or away_team_id is None
        or not home_team_name
        or not away_team_name
    ):
        raise ApiPayloadError(
            f"Match page {validated_match_id} missing home/away team links in "
            f"tr.match-header (home=({home_team_id!r}, {home_team_name!r}), "
            f"away=({away_team_id!r}, {away_team_name!r}))"
        )

    large_score_nodes = [
        span
        for span in header_tds[1].iter_elements("span")
        if span.has_class("pzts-leagues-result--large")
    ]
    tie_score_raw = (
        large_score_nodes[0].text() if large_score_nodes else header_tds[1].text()
    ) or None
    parsed_tie_score = (
        _parse_score_pair(tie_score_raw) if tie_score_raw is not None else None
    )
    home_score = parsed_tie_score[0] if parsed_tie_score is not None else None
    away_score = parsed_tie_score[1] if parsed_tie_score is not None else None

    # Parse individual rubber rows after tr.match-header.
    rubbers: list[dict[str, Any]] = []
    for tr in rows[header_idx + 1 :]:
        tds = [child for child in tr.element_children() if child.tag == "td"]
        if len(tds) < 3:
            continue

        home_players = _extract_rubber_side_players(tds[0])
        away_players = _extract_rubber_side_players(tds[2])

        medium_nodes = [
            span
            for span in tds[1].iter_elements("span")
            if span.has_class("pzts-leagues-result--medium")
        ]
        small_score_nodes = [
            span
            for span in tds[1].iter_elements("span")
            if span.has_class("pzts-leagues-result--small")
        ]

        if medium_nodes:
            rubber_score_raw: str | None = medium_nodes[0].text() or None
        else:
            small_ids = frozenset(id(n) for n in small_score_nodes)
            rubber_score_raw = tds[1].text(exclude_nodes=small_ids) or None
        parsed_rubber_score = (
            _parse_score_pair(rubber_score_raw)
            if rubber_score_raw is not None
            else None
        )

        if small_score_nodes:
            (
                games_raw,
                games,
                has_malformed_game_score,
                match_order_number,
                table_number,
                slot_meta_raw,
            ) = _parse_rubber_games(small_score_nodes[0])
        else:
            games_raw = None
            games = []
            has_malformed_game_score = False
            match_order_number = None
            table_number = None
            slot_meta_raw = None

        # Skip completely empty placeholder rows on unplayed future ties.
        if (
            not home_players
            and not away_players
            and parsed_rubber_score is None
            and not games
            and not has_malformed_game_score
            and _is_blank_score_placeholder(rubber_score_raw)
        ):
            continue

        match_type: str | None
        if len(home_players) == 1 and len(away_players) == 1:
            match_type = "singles"
        elif len(home_players) == 2 and len(away_players) == 2:
            match_type = "doubles"
        else:
            # Fail closed on unexpected 0v1, 2v1, or >2 roster dumps.
            match_type = None

        rubbers.append(
            {
                "rubber_number": len(rubbers) + 1,
                "match_type": match_type,
                "home_players": home_players,
                "away_players": away_players,
                "rubber_score_raw": rubber_score_raw,
                "home_games_won": (
                    parsed_rubber_score[0] if parsed_rubber_score is not None else None
                ),
                "away_games_won": (
                    parsed_rubber_score[1] if parsed_rubber_score is not None else None
                ),
                "games_raw": games_raw,
                "games": games,
                "has_malformed_game_score": has_malformed_game_score,
                "match_order_number": match_order_number,
                "table_number": table_number,
                "slot_meta_raw": slot_meta_raw,
            }
        )

    return {
        "match_id": validated_match_id,
        "league_id": league_id,
        "league_name": league_name,
        "division": classify_pl_superliga_division(league_name),
        "season": season,
        "season_start_year": season_start_year,
        "home_team_id": home_team_id,
        "home_team_name": home_team_name,
        "away_team_id": away_team_id,
        "away_team_name": away_team_name,
        "tie_score_raw": tie_score_raw,
        "home_score": home_score,
        "away_score": away_score,
        "match_datetime_local": match_datetime_local,
        "match_date": match_date,
        "match_time": match_time,
        "tie_round_raw": tie_round_raw,
        "tie_number": tie_number,
        "round_label": round_label,
        "referees": referees,
        "is_verified": is_verified,
        "verification_raw": verification_raw,
        "cards_raw": cards_raw,
        "notes": notes,
        "extra_info": extra_info,
        "rubbers": rubbers,
    }


def parse_team_page(
    html: str,
    *,
    expected_team_id: int | None = None,
) -> dict[str, Any]:
    """Parse ``/rozgrywki-ligowe/druzyna/?id={id}`` club equipment and roster.

    Strictly allowlists club venue and equipment fields so personal manager
    contact details (name, phone, email) are never extracted or stored.
    """
    validated_team_id = _validate_expected_id(expected_team_id, name="expected_team_id")
    root = _parse_dom(html)
    main_content = _find_main_content(root)
    if main_content is None:
        raise ApiPayloadError("Team page missing .td-main-content")

    # Require .pzts-leagues-header with .pzts-leagues-team (and never a player
    # header) so index/season/league/match/player pages cannot pass as a team.
    header_node: _Node | None = None
    for div in main_content.iter_elements("div"):
        if div.has_class("pzts-leagues-header"):
            header_node = div
            break
    if header_node is None:
        raise ApiPayloadError("Team page missing .pzts-leagues-header")

    has_team_marker = any(
        div.has_class("pzts-leagues-team") for div in header_node.iter_elements("div")
    )
    has_player_marker = any(
        div.has_class("pzts-leagues-player") for div in header_node.iter_elements("div")
    )
    if not has_team_marker or has_player_marker:
        raise ApiPayloadError("Team page header missing .pzts-leagues-team marker")

    h1 = _find_first_h1(header_node)
    if h1 is None:
        raise ApiPayloadError("Team page missing h1.entry-title")

    team_name = h1.text(exclude_tags=frozenset({"small"}))
    if _is_placeholder_text(team_name):
        raise ApiPayloadError(
            f"Team page {validated_team_id} has empty/placeholder team name: "
            f"{team_name!r}"
        )

    small_nodes = h1.iter_elements("small")
    parsed_season = _parse_season_label(small_nodes[0].text()) if small_nodes else None
    if parsed_season is None:
        raise ApiPayloadError(
            f"Team page {validated_team_id} ({team_name!r}) missing valid season"
        )
    season, season_start_year = parsed_season

    avatar_team_id = _extract_avatar_id(header_node, _TEAM_AVATAR_ID_RE)
    if (
        validated_team_id is not None
        and avatar_team_id is not None
        and avatar_team_id != validated_team_id
    ):
        raise ApiPayloadError(
            f"Team page team_id mismatch: expected {validated_team_id}, "
            f"found avatar id {avatar_team_id}"
        )

    navbar = _parse_leagues_navbar(root)
    if navbar["season"] is not None and navbar["season"] != season:
        raise ApiPayloadError(
            f"Team page {validated_team_id} season mismatch: "
            f"h1={season!r}, navbar={navbar['season']!r}"
        )
    league_id: int | None = navbar["active_league_id"]
    league_name: str | None = navbar["active_league_name"]

    page_content = _find_page_content(main_content)

    # Extract strictly allowlisted venue and equipment fields (no PII).
    info_fields: dict[str, str | None] = dict.fromkeys(_TEAM_INFO_ALLOWLIST.values())
    has_info_section = False
    for item in page_content.iter_elements(
        "div",
        exclude_classes=_SIDEBAR_CLASSES,
        exclude_tags=_SIDEBAR_TAGS,
    ):
        if item.has_class("pzts-leagues-team__information"):
            has_info_section = True
            continue
        if not item.has_class("pzts-leagues-team__information-item"):
            continue
        has_info_section = True
        label_node: _Node | None = None
        value_node: _Node | None = None
        for child in item.iter_elements("div"):
            if label_node is None and child.has_class(
                "pzts-leagues-team__information-label"
            ):
                label_node = child
            elif value_node is None and child.has_class(
                "pzts-leagues-team__information-value"
            ):
                value_node = child
        if label_node is None or value_node is None:
            continue

        folded_label = _fold_pl(label_node.text().rstrip(":"))
        target_field = _TEAM_INFO_ALLOWLIST.get(folded_label)
        value_text = value_node.text() or None
        if (
            target_field is not None
            and value_text is not None
            and info_fields[target_field] is None
        ):
            info_fields[target_field] = value_text

    # Walk .td-page-content in document order (skipping nested tables) to
    # capture only the Skład roster table and skip Terminarz.
    roster: list[dict[str, Any]] = []
    seen_player_ids: set[int] = set()
    current_block_title: str | None = None
    has_team_table = False

    for elem in page_content.iter_elements(
        exclude_classes=_SIDEBAR_CLASSES,
        exclude_tags=_SIDEBAR_TAGS,
        stop_inside_tags=frozenset({"table"}),
    ):
        if elem.tag == "h4" and elem.has_class("td-block-title"):
            current_block_title = elem.text() or None
            continue
        if elem.tag != "table":
            continue

        first_header = _fold_pl(_table_first_header_text(elem))
        folded_block = (
            _fold_pl(current_block_title) if current_block_title is not None else ""
        )
        is_roster_table = first_header.startswith("nazwisko") or folded_block == "sklad"
        if is_roster_table or folded_block == "terminarz":
            has_team_table = True
        if not is_roster_table:
            continue

        for tr in _direct_table_rows(elem):
            tds = [child for child in tr.element_children() if child.tag == "td"]
            if len(tds) < 6:
                continue

            detail_divs = [
                div
                for div in tds[0].iter_elements("div")
                if div.has_class("player-details")
            ]
            detail_node = detail_divs[0] if detail_divs else tds[0]

            player_id: int | None = None
            name_anchor: _Node | None = None
            for anchor in detail_node.iter_elements("a") + tds[0].iter_elements("a"):
                pid = _extract_pzts_id(anchor.attrs.get("href"), "zawodnik")
                if pid is None:
                    continue
                if player_id is None:
                    player_id = pid
                    name_anchor = anchor
                if anchor.text():
                    player_id = pid
                    name_anchor = anchor
                    break

            if player_id is None or name_anchor is None:
                continue
            if player_id in seen_player_ids:
                raise ApiPayloadError(
                    f"Duplicate player_id={player_id} in Skład roster for "
                    f"team_id={validated_team_id}"
                )
            seen_player_ids.add(player_id)

            surname, given_name, full_name = _parse_pzts_person_name(name_anchor)
            age_match = _AGE_DISPLAYED_RE.search(detail_node.text())
            age_displayed = int(age_match.group(1)) if age_match is not None else None
            country_name_pl = _extract_roster_country_after_br(detail_node)

            license_number = tds[1].text() or None
            pct_match = _WIN_RATE_PCT_RE.match(tds[5].text())
            win_rate_pct = int(pct_match.group(1)) if pct_match is not None else None

            roster.append(
                {
                    "player_id": player_id,
                    "surname": surname,
                    "given_name": given_name,
                    "full_name": full_name,
                    "age_displayed": age_displayed,
                    "country_name_pl": country_name_pl,
                    "license_number": license_number,
                    "matches_played": _parse_int_or_none(tds[2].text()),
                    "wins": _parse_int_or_none(tds[3].text()),
                    "losses": _parse_int_or_none(tds[4].text()),
                    "win_rate_pct": win_rate_pct,
                }
            )

    if avatar_team_id is None and not has_info_section and not has_team_table:
        raise ApiPayloadError(
            f"Team page {validated_team_id} ({team_name!r}) missing team "
            "content markers (info, roster/schedule table, or club crest)"
        )

    resolved_team_id = (
        validated_team_id if validated_team_id is not None else avatar_team_id
    )
    return {
        "team_id": resolved_team_id,
        "team_name": team_name,
        "league_id": league_id,
        "league_name": league_name,
        "division": classify_pl_superliga_division(league_name),
        "season": season,
        "season_start_year": season_start_year,
        "venue_address": info_fields["venue_address"],
        "reserve_venue_address": info_fields["reserve_venue_address"],
        "website_url": info_fields["website_url"],
        "flooring": info_fields["flooring"],
        "table_model": info_fields["table_model"],
        "ball_model": info_fields["ball_model"],
        "roster": roster,
    }


def parse_player_page(
    html: str,
    *,
    expected_player_id: int | None = None,
) -> dict[str, Any]:
    """Parse ``/rozgrywki-ligowe/zawodnik/?id={id}`` player profile metadata."""
    validated_player_id = _validate_expected_id(
        expected_player_id, name="expected_player_id"
    )
    root = _parse_dom(html)
    main_content = _find_main_content(root)
    if main_content is None:
        raise ApiPayloadError("Player page missing .td-main-content")

    header_node: _Node | None = None
    for div in main_content.iter_elements("div"):
        if div.has_class("pzts-leagues-header"):
            header_node = div
            break
    if header_node is None:
        raise ApiPayloadError("Player page missing .pzts-leagues-header")

    # Require .pzts-leagues-player (and reject .pzts-leagues-team) so a team
    # page can never be parsed as a player profile.
    has_player_marker = any(
        div.has_class("pzts-leagues-player") for div in header_node.iter_elements("div")
    )
    has_team_marker = any(
        div.has_class("pzts-leagues-team") for div in header_node.iter_elements("div")
    )
    if not has_player_marker or has_team_marker:
        raise ApiPayloadError("Player page header missing .pzts-leagues-player marker")

    h1 = _find_first_h1(header_node)
    if h1 is None:
        raise ApiPayloadError("Player page missing h1.entry-title")

    surname, given_name, full_name = _parse_pzts_person_name(h1)
    if _is_placeholder_text(full_name):
        raise ApiPayloadError(
            f"Player page {validated_player_id} has empty/placeholder h1 name: "
            f"{full_name!r}"
        )

    avatar_player_id = _extract_avatar_id(header_node, _PLAYER_AVATAR_ID_RE)
    if (
        validated_player_id is not None
        and avatar_player_id is not None
        and avatar_player_id != validated_player_id
    ):
        raise ApiPayloadError(
            f"Player page player_id mismatch: expected {validated_player_id}, "
            f"found avatar id {avatar_player_id}"
        )

    team_id: int | None = None
    team_name: str | None = None
    for small in h1.iter_elements("small"):
        for anchor in small.iter_elements("a"):
            tid = _extract_pzts_id(anchor.attrs.get("href"), "druzyna")
            if tid is not None:
                team_id = tid
                team_name = anchor.text() or None
                break
        if team_id is None and small.text():
            team_name = small.text()
        if team_id is not None or team_name is not None:
            break

    birth_year_raw: str | None = None
    birth_year: int | None = None
    age_displayed: int | None = None
    country_name_pl: str | None = None
    for div in header_node.iter_elements("div"):
        if div.has_class("pzts-leagues-header__birthdate"):
            birth_year_raw = div.text() or None
            if birth_year_raw is not None:
                by_match = _BIRTH_YEAR_RE.search(birth_year_raw)
                if by_match is not None:
                    candidate_year = int(by_match.group(1))
                    if _MIN_BIRTH_YEAR <= candidate_year <= _MAX_BIRTH_YEAR:
                        birth_year = candidate_year
                age_match = _AGE_DISPLAYED_RE.search(birth_year_raw)
                if age_match is not None:
                    age_displayed = int(age_match.group(1))
        elif div.has_class("pzts-leagues-header__nationality"):
            country_name_pl = div.text() or None

    navbar = _parse_leagues_navbar(root)
    season: str | None = navbar["season"]
    season_start_year: int | None = navbar["season_start_year"]
    league_id: int | None = navbar["active_league_id"]
    league_name: str | None = navbar["active_league_name"]

    if (
        avatar_player_id is None
        and team_id is None
        and birth_year_raw is None
        and country_name_pl is None
        and not navbar["found"]
    ):
        raise ApiPayloadError(
            f"Player page {validated_player_id} ({full_name!r}) missing player "
            "profile context markers"
        )

    return {
        "player_id": (
            validated_player_id if validated_player_id is not None else avatar_player_id
        ),
        "surname": surname,
        "given_name": given_name,
        "full_name": full_name,
        "team_id": team_id,
        "team_name": team_name,
        "league_id": league_id,
        "league_name": league_name,
        "division": classify_pl_superliga_division(league_name),
        "season": season,
        "season_start_year": season_start_year,
        "birth_year": birth_year,
        "birth_year_raw": birth_year_raw,
        "age_displayed": age_displayed,
        "country_name_pl": country_name_pl,
    }
