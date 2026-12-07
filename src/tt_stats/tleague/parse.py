"""Pure-stdlib HTML parsers for Japan Nojima T.League (``tleague.jp``) pages.

All parsers raise :class:`tt_stats.core.clients.http.ApiPayloadError` when
required page markers are missing (for example on empty 200 responses or
silent redirects to the schedule/home page), so broken replies cannot land
as empty data.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.tleague_routes import TLEAGUE_BASE_URL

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

# Tags that implicitly close an open <p> per HTML5 tree construction.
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

_FULLWIDTH_COLON = "\uff1a"
_FULLWIDTH_SLASH = "\uff0f"
_FULLWIDTH_LPAREN = "\uff08"
_FULLWIDTH_RPAREN = "\uff09"

_DATE_RE = re.compile(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日", re.ASCII)
_TIME_START_RE = re.compile(r"(\d{1,2}:\d{2})\s*試合開始", re.ASCII)
_DETAIL_START_TIME_RE = re.compile(
    rf"開始時間\s*[:{_FULLWIDTH_COLON}]\s*(\d{{1,2}}:\d{{2}})", re.ASCII
)
_DETAIL_END_TIME_RE = re.compile(
    rf"終了時間\s*[:{_FULLWIDTH_COLON}]\s*(\d{{1,2}}:\d{{2}})", re.ASCII
)
_ATTENDANCE_RE = re.compile(
    rf"入場者数\s*[:{_FULLWIDTH_COLON}]\s*([0-9,]+)\s*人", re.ASCII
)
_SCORE_PAIR_RE = re.compile(r"(?<!\d)(\d{1,2})\s*-\s*(\d{1,2})(?!\d)", re.ASCII)
_RUBBER_HEADING_RE = re.compile(r"^第(\d+)マッチ$", re.ASCII)
_TEAM_SLUG_RE = re.compile(r"^/team/([^/]+)/")
_HEIGHT_CM_RE = re.compile(r"(\d{2,3})\s*cm", re.ASCII | re.IGNORECASE)
_RANK_RE = re.compile(r"(\d+)\s*位", re.ASCII)
_ASCII_POSITIVE_INT_RE = re.compile(r"^[1-9][0-9]*$", re.ASCII)
_PLAYER_ONCHANGE_ID_RE = re.compile(
    r"detail\.php\?[^'\"\s]*\bplayer=([1-9][0-9]*)\b", re.ASCII
)
_EMPTY_PLAYER_TITLE_RE = re.compile(r"^\|\s*\d{4}-\d{4}シーズン\s*選手", re.ASCII)
_NAT_SPLIT_RE = re.compile(rf"[/\s]*[{_FULLWIDTH_SLASH}/]\s*")

_PLAYOFF_SEED_RE = re.compile(
    r"(RS\d+位|SF勝者|プレーオフ|セミファイナル|ファイナル)", re.ASCII
)
_GENDER_MAP = {"男子": "M", "女子": "W"}

_KEY_NAT_BIRTH = f"国籍{_FULLWIDTH_SLASH}出身地"
_KEY_CAREER = f"経歴{_FULLWIDTH_LPAREN}過去の所属チーム{_FULLWIDTH_RPAREN}"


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

    def iter_elements(
        self, tag: str | None = None, *, include_self: bool = False
    ) -> list[_Node]:
        found: list[_Node] = []
        start = [self] if include_self else list(reversed(self.element_children()))
        stack: list[_Node] = start
        while stack:
            node = stack.pop()
            if tag is None or node.tag == tag:
                found.append(node)
            for child in reversed(node.element_children()):
                stack.append(child)
        return found

    def element_children(self) -> list[_Node]:
        return [child for child in self.children if isinstance(child, _Node)]

    def text(self) -> str:
        parts: list[str] = []
        stack: list[_Node | str] = list(reversed(self.children))
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                parts.append(item)
            elif item.tag not in {"script", "style"}:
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
        elif lowered == "option":
            self._close_if_open(
                frozenset({"option"}), stop_at=frozenset({"select", "optgroup"})
            )
        elif lowered == "optgroup":
            self._close_if_open(
                frozenset({"option", "optgroup"}), stop_at=frozenset({"select"})
            )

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
        raise ApiPayloadError("Empty HTML response from tleague.jp")
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def _extract_positive_int_param(href: str, param_name: str) -> str | None:
    parsed = urlparse(href)
    values = parse_qs(parsed.query).get(param_name)
    if not values:
        return None
    candidate = values[0].strip()
    if not _ASCII_POSITIVE_INT_RE.match(candidate):
        return None
    return candidate


def _extract_team_slug(node: _Node) -> str | None:
    for anchor in node.iter_elements("a"):
        href = anchor.attrs.get("href", "")
        match = _TEAM_SLUG_RE.match(urlparse(href).path)
        if match is not None and match.group(1):
            return match.group(1)
    return None


def _parse_jp_date(text: str) -> str | None:
    match = _DATE_RE.search(text)
    if match is None:
        return None
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return dt.date(year, month, day).isoformat()
    except ValueError:
        return None


def _extract_playoff_seed(text: str) -> str | None:
    match = _PLAYOFF_SEED_RE.search(text)
    return match.group(1) if match is not None else None


def _classify_stage_and_round(
    home_seed: str | None, away_seed: str | None
) -> tuple[str, str | None]:
    if home_seed is None and away_seed is None:
        return "RegularSeason", None
    seeds = {seed for seed in (home_seed, away_seed) if seed is not None}
    if "RS1位" in seeds or "SF勝者" in seeds or "ファイナル" in seeds:
        return "PlayOff", "F"
    if "セミファイナル" in seeds or seeds == {"RS2位", "RS3位"}:
        return "PlayOff", "SF"
    return "PlayOff", None


def _strip_seed_prefix(team_text: str, seed: str | None) -> str:
    cleaned = team_text.strip()
    if seed is not None and cleaned.startswith(seed):
        cleaned = cleaned[len(seed) :].strip()
    return cleaned


def _extract_team_display_name(td: _Node, seed: str | None) -> str | None:
    team_anchors = [
        anchor
        for anchor in td.iter_elements("a")
        if _TEAM_SLUG_RE.match(urlparse(anchor.attrs.get("href", "")).path)
    ]
    for anchor in team_anchors:
        text = anchor.text()
        if text:
            return _strip_seed_prefix(text, seed)
    for anchor in team_anchors:
        for img in anchor.iter_elements("img"):
            alt = img.attrs.get("alt", "").strip()
            if alt:
                return alt
    cleaned = _strip_seed_prefix(td.text(), seed)
    return cleaned or None


def _is_tie_score_finished(home_score: int, away_score: int, *, stage: str) -> bool:
    """Return True only when a T.League tie score represents a completed tie.

    Regular Season plays all 4 rubbers (plus an optional Victory Match at 2-2),
    so finished scores are 4-0, 3-1, 3-2, 2-3, 1-3, 0-4 (max >= 3 and sum >= 4).
    PlayOff ties stop at 3 wins (3-0, 3-1, 3-2, 2-3, 1-3, 0-3, so max >= 3).
    Live or unplayed scores (0-0, 1-0, 2-1, 2-2, or RegularSeason 3-0) stay False.
    """
    if max(home_score, away_score) < 3:
        return False
    return not (stage == "RegularSeason" and (home_score + away_score) < 4)


def parse_schedule_html(
    html: str,
    *,
    season: str,
    season_start_year: int,
) -> dict[str, Any]:
    """Parse one ``tleague.jp/schedule/?season=YYYY`` HTML page into JSONB shape."""
    root = _parse_dom(html)

    # Guard against redirects, error pages, or wrong-season responses.
    title_nodes = root.iter_elements("title")
    title_text = title_nodes[0].text() if title_nodes else ""
    detail_links = [
        a
        for a in root.iter_elements("a")
        if "/schedule/detail.php" in a.attrs.get("href", "")
    ]
    if not detail_links and "日程" not in title_text:
        raise ApiPayloadError(
            f"Schedule page for {season} missing schedule markers "
            f"(title={title_text!r})"
        )
    if season not in title_text:
        raise ApiPayloadError(
            f"Schedule page season mismatch: expected {season!r} in title "
            f"{title_text!r}"
        )

    ties: list[dict[str, Any]] = []
    seen_tie_ids: set[str] = set()
    for tr in root.iter_elements("tr"):
        tds = [child for child in tr.element_children() if child.tag == "td"]
        if len(tds) < 6:
            continue

        tie_id: str | None = None
        for anchor in tds[3].iter_elements("a"):
            href = anchor.attrs.get("href", "")
            if urlparse(href).path == "/schedule/detail.php":
                tie_id = _extract_positive_int_param(href, "id")
                if tie_id is not None:
                    break
        if tie_id is None or tie_id in seen_tie_ids:
            continue

        gender_raw = tds[1].text()
        gender = _GENDER_MAP.get(gender_raw)
        if gender is None:
            raise ApiPayloadError(
                f"Unexpected gender label {gender_raw!r} for tie_id={tie_id} "
                f"in season {season}"
            )

        date_cell_text = tds[0].text()
        date_local = _parse_jp_date(date_cell_text)
        time_match = _TIME_START_RE.search(date_cell_text)
        start_time_local = time_match.group(1) if time_match is not None else None

        home_text = tds[2].text()
        away_text = tds[4].text()
        home_seed = _extract_playoff_seed(home_text)
        away_seed = _extract_playoff_seed(away_text)
        stage, round_label = _classify_stage_and_round(home_seed, away_seed)

        score_match = _SCORE_PAIR_RE.search(tds[3].text())
        if score_match is not None:
            parsed_home = int(score_match.group(1))
            parsed_away = int(score_match.group(2))
            home_score: int | None = parsed_home
            away_score: int | None = parsed_away
            is_finished = _is_tie_score_finished(parsed_home, parsed_away, stage=stage)
        else:
            home_score = None
            away_score = None
            is_finished = False

        venue = tds[5].text() or None
        seen_tie_ids.add(tie_id)
        ties.append(
            {
                "tie_id": tie_id,
                "gender": gender,
                "date_local": date_local,
                "start_time_local": start_time_local,
                "stage": stage,
                "round_label": round_label,
                "home_team_slug": _extract_team_slug(tds[2]),
                "home_team_name": _extract_team_display_name(tds[2], home_seed),
                "home_seed_label": home_seed,
                "away_team_slug": _extract_team_slug(tds[4]),
                "away_team_name": _extract_team_display_name(tds[4], away_seed),
                "away_seed_label": away_seed,
                "home_score": home_score,
                "away_score": away_score,
                "is_finished": is_finished,
                "venue": venue,
            }
        )

    if not ties:
        raise ApiPayloadError(
            f"No tie rows parsed from tleague.jp schedule page for {season}"
        )

    return {
        "season": season,
        "season_start_year": season_start_year,
        "ties": ties,
    }


def _extract_players_from_node(node: _Node) -> list[dict[str, str]]:
    players: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for anchor in node.iter_elements("a"):
        href = anchor.attrs.get("href", "")
        if urlparse(href).path != "/player/detail.php":
            continue
        player_id = _extract_positive_int_param(href, "player")
        if player_id is None or player_id in seen_ids:
            continue
        name = anchor.text()
        if not name:
            for img in anchor.iter_elements("img"):
                alt = img.attrs.get("alt", "").strip()
                if alt:
                    name = alt
                    break
        seen_ids.add(player_id)
        players.append({"player_id": player_id, "name_ja": name})
    return players


def _parse_int_or_none(text: str) -> int | None:
    cleaned = text.strip()
    if cleaned.isascii() and cleaned.isdigit():
        return int(cleaned)
    return None


def _parse_game_table(table: _Node, *, game_number: int) -> dict[str, Any]:
    rows = table.iter_elements("tr")
    if len(rows) < 2:
        raise ApiPayloadError(
            f"Expected 2 rows in game-data-table for game {game_number}, "
            f"got {len(rows)}"
        )

    home_tds = [c for c in rows[0].element_children() if c.tag == "td"]
    away_tds = [c for c in rows[1].element_children() if c.tag == "td"]
    if not home_tds or not away_tds:
        raise ApiPayloadError(
            f"Missing score cells in game-data-table for game {game_number}"
        )

    home_points = _parse_int_or_none(home_tds[0].text())
    away_points = _parse_int_or_none(away_tds[0].text())
    if home_points is None or away_points is None:
        raise ApiPayloadError(
            f"Non-numeric final score in game {game_number}: "
            f"{home_tds[0].text()!r} vs {away_tds[0].text()!r}"
        )

    home_seq = home_tds[1:]
    away_seq = away_tds[1:]
    col_count = min(len(home_seq), len(away_seq))

    starts_at_6_6 = False
    home_timeout = False
    away_timeout = False
    seen_first_rally = False
    running_home = 0
    running_away = 0
    rallies: list[dict[str, Any]] = []

    for col_idx in range(col_count):
        h_td = home_seq[col_idx]
        a_td = away_seq[col_idx]
        h_val = h_td.text()
        a_val = a_td.text()

        if h_val.upper() == "T" or a_val.upper() == "T":
            if h_val.upper() == "T":
                home_timeout = True
                rallies.append(
                    {
                        "seq": len(rallies) + 1,
                        "type": "timeout",
                        "team_side": 1,
                    }
                )
            if a_val.upper() == "T":
                away_timeout = True
                rallies.append(
                    {
                        "seq": len(rallies) + 1,
                        "type": "timeout",
                        "team_side": 2,
                    }
                )
            continue

        h_num = _parse_int_or_none(h_val)
        a_num = _parse_int_or_none(a_val)
        if h_num is None and a_num is None:
            continue

        h_serve = h_td.has_class("serve")
        a_serve = a_td.has_class("serve")
        server_side: int | None
        if h_serve and not a_serve:
            server_side = 1
        elif a_serve and not h_serve:
            server_side = 2
        else:
            server_side = None

        if not seen_first_rally:
            seen_first_rally = True
            if h_num == 6 and a_num == 6:
                starts_at_6_6 = True
                running_home = 6
                running_away = 6
                continue
            if (h_num == 7 and a_num == 6) or (h_num == 6 and a_num == 7):
                starts_at_6_6 = True
                running_home = h_num
                running_away = a_num
                rallies.append(
                    {
                        "seq": len(rallies) + 1,
                        "type": "point",
                        "server_side": server_side,
                        "winner_side": 1 if h_num == 7 else 2,
                        "home_score": running_home,
                        "away_score": running_away,
                    }
                )
                continue
            if (h_num == 7 and a_num is None) or (a_num == 7 and h_num is None):
                starts_at_6_6 = True
                running_home = 7 if h_num == 7 else 6
                running_away = 7 if a_num == 7 else 6
                rallies.append(
                    {
                        "seq": len(rallies) + 1,
                        "type": "point",
                        "server_side": server_side,
                        "winner_side": 1 if h_num == 7 else 2,
                        "home_score": running_home,
                        "away_score": running_away,
                    }
                )
                continue

        if h_num is not None and a_num is None:
            running_home = h_num
            winner_side: int | None = 1
        elif a_num is not None and h_num is None:
            running_away = a_num
            winner_side = 2
        elif h_num is not None and a_num is not None:
            h_inc = h_num > running_home
            a_inc = a_num > running_away
            if h_inc and not a_inc:
                winner_side = 1
            elif a_inc and not h_inc:
                winner_side = 2
            else:
                winner_side = None
            running_home = h_num
            running_away = a_num
        else:
            continue

        rallies.append(
            {
                "seq": len(rallies) + 1,
                "type": "point",
                "server_side": server_side,
                "winner_side": winner_side,
                "home_score": running_home,
                "away_score": running_away,
            }
        )

    return {
        "game_number": game_number,
        "home_points": home_points,
        "away_points": away_points,
        "starts_at_6_6": starts_at_6_6,
        "home_timeout": home_timeout,
        "away_timeout": away_timeout,
        "rallies": rallies,
    }


def _find_first_display_score(node: _Node) -> int | None:
    for div in node.iter_elements("div", include_self=True):
        if div.has_class("display-4"):
            return _parse_int_or_none(div.text())
    return None


def _parse_rubber_section(
    rubber_number: int,
    section_nodes: list[_Node],
) -> dict[str, Any]:
    col5_nodes: list[_Node] = []
    col2_scores: list[tuple[int, int]] = []
    game_tables: list[_Node] = []

    for block in section_nodes:
        for div in block.iter_elements("div", include_self=True):
            classes = div.classes()
            if "col-5" in classes and "col-lg-3" not in classes:
                col5_nodes.append(div)
            elif "col-2" in classes and "d-none" not in classes:
                for line_div in div.iter_elements("div"):
                    if line_div.element_children():
                        continue
                    match = _SCORE_PAIR_RE.fullmatch(line_div.text())
                    if match is not None:
                        col2_scores.append((int(match.group(1)), int(match.group(2))))
        for tbl in block.iter_elements("table", include_self=True):
            if tbl.has_class("game-data-table"):
                game_tables.append(tbl)

    home_players = _extract_players_from_node(col5_nodes[0]) if col5_nodes else []
    away_players = (
        _extract_players_from_node(col5_nodes[1]) if len(col5_nodes) >= 2 else []
    )
    home_games_won = _find_first_display_score(col5_nodes[0]) if col5_nodes else None
    away_games_won = (
        _find_first_display_score(col5_nodes[1]) if len(col5_nodes) >= 2 else None
    )

    games: list[dict[str, Any]] = []
    for idx, tbl in enumerate(game_tables, start=1):
        games.append(_parse_game_table(tbl, game_number=idx))

    if not games and col2_scores:
        for idx, (hp, ap) in enumerate(col2_scores, start=1):
            games.append(
                {
                    "game_number": idx,
                    "home_points": hp,
                    "away_points": ap,
                    "starts_at_6_6": False,
                    "home_timeout": False,
                    "away_timeout": False,
                    "rallies": [],
                }
            )

    section_text = " ".join(block.text() for block in section_nodes)
    has_walkover_marker = any(
        marker in section_text for marker in ("不戦勝", "不戦敗", "棄権", "W.O")
    )
    has_games_won = (
        home_games_won is not None
        and away_games_won is not None
        and (home_games_won + away_games_won) > 0
    )
    is_played = bool(games) or has_games_won or has_walkover_marker

    # Match 1 in T.League is always doubles, even if a partner link is blank.
    is_doubles = rubber_number == 1 or len(home_players) > 1 or len(away_players) > 1

    return {
        "rubber_number": rubber_number,
        "is_doubles": is_doubles,
        "is_victory_match": rubber_number == 5,
        "is_played": is_played,
        "has_walkover_marker": has_walkover_marker,
        "home_games_won": home_games_won,
        "away_games_won": away_games_won,
        "home_players": home_players,
        "away_players": away_players,
        "games": games,
    }


def _parse_bench_section(section_nodes: list[_Node]) -> list[dict[str, str]]:
    bench: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    side_idx = 0
    for block in section_nodes:
        for div in block.iter_elements("div", include_self=True):
            if div.has_class("col-12") and div.has_class("col-lg-6"):
                side = "home" if side_idx == 0 else "away"
                side_idx += 1
                for player in _extract_players_from_node(div):
                    key = (side, player["player_id"])
                    if key in seen:
                        continue
                    seen.add(key)
                    bench.append(
                        {
                            "team_side": side,
                            "player_id": player["player_id"],
                            "name_ja": player["name_ja"],
                        }
                    )
    return bench


def _parse_tie_header(root: _Node) -> dict[str, Any]:
    for container in root.iter_elements("div"):
        if not container.has_class("container"):
            continue
        text = container.text()
        if "開始時間" not in text:
            continue
        date_local = _parse_jp_date(text)
        start_match = _DETAIL_START_TIME_RE.search(text)
        end_match = _DETAIL_END_TIME_RE.search(text)
        att_match = _ATTENDANCE_RE.search(text)

        venue: str | None = None
        for div in container.iter_elements("div"):
            if div.has_class("text-lg-right"):
                candidate = div.text()
                if candidate:
                    venue = candidate
                    break

        team_blocks = [
            div
            for div in container.iter_elements("div")
            if div.has_class("col-6")
            and div.has_class("col-lg-4")
            and div.has_class("col-xl-3")
        ]
        home_slug = _extract_team_slug(team_blocks[0]) if team_blocks else None
        away_slug = (
            _extract_team_slug(team_blocks[1]) if len(team_blocks) >= 2 else None
        )
        home_name = (
            _extract_team_display_name(team_blocks[0], None) if team_blocks else None
        )
        away_name = (
            _extract_team_display_name(team_blocks[1], None)
            if len(team_blocks) >= 2
            else None
        )
        home_score = _find_first_display_score(team_blocks[0]) if team_blocks else None
        away_score = (
            _find_first_display_score(team_blocks[1]) if len(team_blocks) >= 2 else None
        )

        return {
            "date_local": date_local,
            "start_time_local": start_match.group(1) if start_match else None,
            "end_time_local": end_match.group(1) if end_match else None,
            "attendance": (
                int(att_match.group(1).replace(",", "")) if att_match else None
            ),
            "venue": venue,
            "home_team_slug": home_slug,
            "home_team_name": home_name,
            "home_score": home_score,
            "away_team_slug": away_slug,
            "away_team_name": away_name,
            "away_score": away_score,
        }
    return {}


def parse_match_detail_html(
    html: str,
    *,
    tie_id: str,
    season: str,
    season_start_year: int,
    gender: str,
    stage: str,
) -> dict[str, Any]:
    """Parse one ``tleague.jp/schedule/detail.php?id=TIE_ID`` page into JSONB shape."""
    root = _parse_dom(html)
    title_nodes = root.iter_elements("title")
    title_text = title_nodes[0].text() if title_nodes else ""

    header = _parse_tie_header(root)
    if not header or header.get("date_local") is None:
        raise ApiPayloadError(
            f"Tie detail page id={tie_id} missing scoreboard header/date "
            f"(title={title_text!r})"
        )
    if season not in title_text:
        raise ApiPayloadError(
            f"Tie detail page id={tie_id} season mismatch: expected {season!r} "
            f"in title {title_text!r}"
        )

    rubbers: list[dict[str, Any]] = []
    seen_rubbers: set[int] = set()
    bench_players: list[dict[str, str]] = []
    seen_bench: set[tuple[str, str]] = set()

    for container in root.iter_elements("div"):
        if not container.has_class("container"):
            continue
        children = container.element_children()
        if not any(child.tag == "h2" for child in children):
            continue
        idx = 0
        while idx < len(children):
            child = children[idx]
            if child.tag != "h2":
                idx += 1
                continue
            heading = child.text()
            section: list[_Node] = []
            idx += 1
            while idx < len(children) and children[idx].tag != "h2":
                section.append(children[idx])
                idx += 1

            rubber_match = _RUBBER_HEADING_RE.match(heading)
            if rubber_match is not None:
                rubber_num = int(rubber_match.group(1))
                if rubber_num not in seen_rubbers:
                    seen_rubbers.add(rubber_num)
                    rubbers.append(_parse_rubber_section(rubber_num, section))
            elif "ベンチ入り選手" in heading:
                for entry in _parse_bench_section(section):
                    b_key = (entry["team_side"], entry["player_id"])
                    if b_key not in seen_bench:
                        seen_bench.add(b_key)
                        bench_players.append(entry)

    if not rubbers and "試合結果" not in title_text:
        raise ApiPayloadError(
            f"Tie detail page id={tie_id} missing match rubbers and result title "
            f"(title={title_text!r})"
        )

    return {
        "tie_id": tie_id,
        "season": season,
        "season_start_year": season_start_year,
        "gender": gender,
        "stage": stage,
        **header,
        "rubbers": rubbers,
        "bench_players": bench_players,
    }


def _normalize_asset_url(raw_src: str | None) -> str | None:
    if not raw_src:
        return None
    cleaned = raw_src.strip()
    if not cleaned:
        return None
    return urljoin(f"{TLEAGUE_BASE_URL}/player/", cleaned)


def is_player_not_found_html(html: str) -> bool:
    """Return True when T.League serves an explicit missing-player page."""
    if not isinstance(html, str) or not html.strip():
        return False
    if "選手が見つかりません" in html:
        return True
    root = _parse_dom(html)
    title_nodes = root.iter_elements("title")
    title_text = title_nodes[0].text().strip() if title_nodes else ""
    if not _EMPTY_PLAYER_TITLE_RE.match(title_text):
        return False
    for div in root.iter_elements("div"):
        if div.has_class("player-detail-name") and div.text().strip():
            return False
    return True


def parse_player_profile_html(
    html: str,
    *,
    player_id: str,
    season: str,
    season_start_year: int,
) -> dict[str, Any]:
    """Parse one ``tleague.jp/player/detail.php`` HTML page into JSONB shape."""
    root = _parse_dom(html)

    name_ja: str | None = None
    name_en: str | None = None
    for div in root.iter_elements("div"):
        if name_ja is None and div.has_class("player-detail-name"):
            name_ja = div.text() or None
        elif name_en is None and div.has_class("player-detail-roma"):
            name_en = div.text() or None

    title_nodes = root.iter_elements("title")
    title_text = title_nodes[0].text() if title_nodes else ""

    if not name_ja:
        raise ApiPayloadError(
            f"Player detail page player={player_id}&year={season_start_year} "
            f"missing .player-detail-name (title={title_text!r})"
        )
    if season not in title_text:
        raise ApiPayloadError(
            f"Player detail page player={player_id} season mismatch: expected "
            f"{season!r} in title {title_text!r}"
        )

    identity_ids: set[str] = set()
    for select in root.iter_elements("select"):
        onchange = select.attrs.get("onchange", "")
        id_match = _PLAYER_ONCHANGE_ID_RE.search(onchange)
        if id_match is not None:
            identity_ids.add(id_match.group(1))
    for anchor in root.iter_elements("a"):
        href = anchor.attrs.get("href", "")
        resolved_path = urlparse(urljoin(f"{TLEAGUE_BASE_URL}/player/", href)).path
        if resolved_path == "/ranking/player.php":
            rank_pid = _extract_positive_int_param(href, "player")
            if rank_pid is not None:
                identity_ids.add(rank_pid)

    mismatched_ids = sorted(pid for pid in identity_ids if pid != player_id)
    if mismatched_ids:
        raise ApiPayloadError(
            f"Player detail page player_id mismatch: expected {player_id!r}, "
            f"found {mismatched_ids!r}"
        )

    bio: dict[str, str] = {}
    for table in root.iter_elements("table"):
        if not (
            table.has_class("table-borderless") and table.has_class("table-striped")
        ):
            continue
        for td in table.iter_elements("td"):
            cell_text = td.text()
            if _FULLWIDTH_COLON in cell_text:
                key, value = cell_text.split(_FULLWIDTH_COLON, 1)
                bio[key.strip()] = value.strip()

    dob_raw = bio.get("生年月日") or None
    dob = _parse_jp_date(dob_raw) if dob_raw else None

    height_raw = bio.get("身長") or ""
    height_match = _HEIGHT_CM_RE.search(height_raw)
    height_cm = int(height_match.group(1)) if height_match else None

    nat_birth_raw = bio.get(_KEY_NAT_BIRTH) or ""
    nationality_ja: str | None = None
    birthplace_ja: str | None = None
    if nat_birth_raw:
        parts = _NAT_SPLIT_RE.split(nat_birth_raw, maxsplit=1)
        nationality_ja = parts[0].strip() or None
        birthplace_ja = (
            parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
        )

    world_rank_match = _RANK_RE.search(bio.get("世界ランキング") or "")
    best_rank_match = _RANK_RE.search(bio.get("過去最高世界ランク") or "")

    team_slug: str | None = None
    team_name_ja: str | None = None
    for anchor in root.iter_elements("a"):
        href = anchor.attrs.get("href", "")
        path = urlparse(href).path
        match = _TEAM_SLUG_RE.match(path)
        if match is not None and path.rstrip("/").endswith("/player"):
            text = anchor.text()
            if "所属選手" in text:
                team_slug = match.group(1)
                team_name_ja = text.split("所属選手", 1)[0].strip() or None
                break

    head_shot_url: str | None = None
    expected_token = f"/player/{player_id}_"
    for img in root.iter_elements("img"):
        src = img.attrs.get("src", "")
        if expected_token in src:
            head_shot_url = _normalize_asset_url(src)
            break

    if not identity_ids and head_shot_url is None:
        raise ApiPayloadError(
            f"Player detail page player={player_id}&year={season_start_year} "
            "missing player_id identity marker"
        )

    return {
        "player_id": player_id,
        "season": season,
        "season_start_year": season_start_year,
        "name_ja": name_ja,
        "name_en": name_en,
        "jersey_number": bio.get("背番号") or None,
        "back_name": bio.get("背ネーム") or None,
        "play_style_ja": bio.get("戦型") or None,
        "dob_raw": dob_raw,
        "dob": dob,
        "height_cm": height_cm,
        "nationality_ja": nationality_ja,
        "birthplace_ja": birthplace_ja,
        "team_slug": team_slug,
        "team_name_ja": team_name_ja,
        "career_history_ja": bio.get(_KEY_CAREER) or None,
        "world_ranking": int(world_rank_match.group(1)) if world_rank_match else None,
        "best_world_ranking": (
            int(best_rank_match.group(1)) if best_rank_match else None
        ),
        "head_shot_url": head_shot_url,
    }
