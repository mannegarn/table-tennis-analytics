"""Pure-stdlib HTML parsers for ``ttstat.se`` (Pingisligan Herrar & Damer).

Every parser validates page-specific markers and raises
:class:`tt_stats.core.clients.http.ApiPayloadError` on soft-404 or missing-shell
responses so empty or broken pages never overwrite landed data.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

from tt_stats.core.clients.http import ApiPayloadError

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
_SKIP_TEXT_TAGS = frozenset({"script", "style", "svg", "noscript"})

_SEASON_LINK_RE = re.compile(r"^/seasons/(\d+)/team-matches(?:\?.*)?$")
_TEAM_MATCH_ROW_RE = re.compile(r"^team-match-row-(\d+)$")
_PLAYER_HREF_RE = re.compile(r"^/players/(\d+)(?:/.*)?$")
_PAGER_RE = re.compile(r"\bSida\s+(\d+)\s+av\s+(\d+)\b", re.IGNORECASE)
_TIE_SCORE_RE = re.compile(r"^(\d+)\s*[-\u2013]\s*(\d+)$")
_TIE_WO_SCORE_RE = re.compile(
    r"^(\d+)\s*[-\u2013]\s*(\d+)\s*\(?w\.?\s*o\.?\)?$",
    re.IGNORECASE,
)
_RUBBER_SCORE_RE = re.compile(
    r"^(\d+)\s*[-\u2013]\s*(\d+)(?:\s*(w\.?o\.?|wo|ret|inj))?$",
    re.IGNORECASE,
)
_GAME_PAIR_RE = re.compile(r"(\d+)\s*[-\u2013]\s*(\d+)")
_WO_TOKEN_RE = re.compile(r"\b(?:w\.?\s*o\.?|walkover)\b", re.IGNORECASE)
_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:\s+(\d{2}:\d{2}))?$")


def _collapse_ws(value: str) -> str:
    """Collapse all whitespace (including ``&nbsp;`` / ``\\xa0``) to single spaces."""
    return " ".join(value.split())


@dataclass
class _Node:
    tag: str
    attrs: dict[str, str]
    children: list[_Node | str] = field(default_factory=list)

    def classes(self) -> set[str]:
        raw = self.attrs.get("class", "")
        return {tok for tok in raw.split() if tok}

    def has_class(self, name: str) -> bool:
        return name in self.classes()

    def text(self) -> str:
        parts: list[str] = []
        self._collect_text(parts)
        return _collapse_ws(" ".join(parts))

    def _collect_text(self, parts: list[str]) -> None:
        if self.tag in _SKIP_TEXT_TAGS:
            return
        for child in self.children:
            if isinstance(child, str):
                stripped = child.strip()
                if stripped:
                    parts.append(stripped)
            else:
                child._collect_text(parts)

    def iter_elements(self, tag: str | None = None) -> list[_Node]:
        out: list[_Node] = []
        stack: list[_Node] = [self]
        while stack:
            node = stack.pop()
            if tag is None or node.tag == tag:
                out.append(node)
            for child in reversed(node.children):
                if isinstance(child, _Node):
                    stack.append(child)
        return out


class _TreeBuilder(HTMLParser):
    """Lightweight stdlib HTML tree builder ignoring script/style bodies."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node(tag="document", attrs={})
        self._stack: list[_Node] = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_low = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        node = _Node(tag=tag_low, attrs=attr_map)
        self._stack[-1].children.append(node)
        if tag_low not in _VOID_HTML_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_low = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        node = _Node(tag=tag_low, attrs=attr_map)
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag_low = tag.lower()
        if tag_low in _VOID_HTML_TAGS:
            return
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx].tag == tag_low:
                del self._stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if self._stack[-1].tag in _SKIP_TEXT_TAGS:
            return
        if data:
            self._stack[-1].children.append(data)


def _parse_html(html: str) -> _Node:
    if not isinstance(html, str) or not html.strip():
        raise ApiPayloadError("Empty HTML document from ttstat.se", status_code=200)
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


@dataclass(frozen=True, slots=True)
class DiscoveredTtstatSeason:
    """One season-phase link discovered from a club seasons or medalists page."""

    season_id: int
    season_label: str
    event_label: str
    part_label: str


def parse_ttstat_team_seasons_html(html: str) -> list[DiscoveredTtstatSeason]:
    """Parse ``/teams/{id}/seasons`` into discovered season-phase references."""
    root = _parse_html(html)
    found: dict[int, DiscoveredTtstatSeason] = {}

    for tr in root.iter_elements("tr"):
        tds = [c for c in tr.children if isinstance(c, _Node) and c.tag == "td"]
        if len(tds) < 2:
            continue
        season_label = tds[0].text()
        if not re.fullmatch(r"\d{4}/\d{4}", season_label):
            continue
        for anchor in tds[1].iter_elements("a"):
            href = anchor.attrs.get("href", "").strip()
            match = _SEASON_LINK_RE.fullmatch(href)
            if match is None:
                continue
            season_id = int(match.group(1))
            link_text = anchor.text()
            if "/" in link_text:
                event_part, phase_part = (p.strip() for p in link_text.split("/", 1))
            else:
                event_part, phase_part = link_text, ""
            found[season_id] = DiscoveredTtstatSeason(
                season_id=season_id,
                season_label=season_label,
                event_label=event_part,
                part_label=phase_part,
            )

    if not found:
        raise ApiPayloadError(
            "No season links found on ttstat.se team seasons page",
            status_code=200,
        )
    return [found[sid] for sid in sorted(found)]


def parse_ttstat_medalists_season_ids(html: str) -> list[int]:
    """Extract unique ``/seasons/{id}/team-matches`` IDs from ``/seasons/medalists``."""
    root = _parse_html(html)
    ids: set[int] = set()
    for anchor in root.iter_elements("a"):
        href = anchor.attrs.get("href", "").strip()
        match = _SEASON_LINK_RE.fullmatch(href)
        if match is not None:
            ids.add(int(match.group(1)))
    if not ids:
        raise ApiPayloadError(
            "No season links found on ttstat.se medalists page",
            status_code=200,
        )
    return sorted(ids)


@dataclass(frozen=True, slots=True)
class TtstatTieSummary:
    """One team-match row on a ``ttstat.se`` season/match page."""

    tie_id: int
    round_label: str | None
    match_datetime_raw: str | None
    match_date_local: str | None
    match_time_local: str | None
    home_team: str
    away_team: str
    tie_score_raw: str | None
    home_score: int | None
    away_score: int | None
    tie_state: str
    is_expanded: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "tie_id": self.tie_id,
            "round_label": self.round_label,
            "match_datetime_raw": self.match_datetime_raw,
            "match_date_local": self.match_date_local,
            "match_time_local": self.match_time_local,
            "home_team": self.home_team,
            "away_team": self.away_team,
            "tie_score_raw": self.tie_score_raw,
            "home_score": self.home_score,
            "away_score": self.away_score,
            "tie_state": self.tie_state,
        }


@dataclass(frozen=True, slots=True)
class TtstatRubber:
    """One individual rubber row parsed from an expanded ``detail-card-table``."""

    rubber_number: int
    discipline: str | None
    home_players: tuple[dict[str, Any], ...]
    away_players: tuple[dict[str, Any], ...]
    overall_score_raw: str | None
    home_games_won: int | None
    away_games_won: int | None
    game_scores_raw: str | None
    games: tuple[dict[str, int], ...]
    running_tie_score: str | None
    is_walkover: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "rubber_number": self.rubber_number,
            "discipline": self.discipline,
            "home_players": list(self.home_players),
            "away_players": list(self.away_players),
            "overall_score_raw": self.overall_score_raw,
            "home_games_won": self.home_games_won,
            "away_games_won": self.away_games_won,
            "game_scores_raw": self.game_scores_raw,
            "games": list(self.games),
            "running_tie_score": self.running_tie_score,
            "is_walkover": self.is_walkover,
        }


@dataclass(frozen=True, slots=True)
class TtstatSeasonPage:
    """Parsed ``/seasons/{id}/team-matches`` or ``/team-matches/{tie_id}`` page."""

    season_label: str
    event_label: str
    part_label: str
    current_page: int
    total_pages: int
    ties: tuple[TtstatTieSummary, ...]
    expanded_tie_id: int | None
    expanded_rubbers: tuple[TtstatRubber, ...]


def _extract_mud_select_values(root: _Node) -> list[str]:
    """Read non-empty ``value`` attributes of MudBlazor filter inputs in DOM order."""
    values: list[str] = []
    for inp in root.iter_elements("input"):
        if "mud-input-slot" not in inp.classes() and inp.attrs.get("type") == "hidden":
            continue
        val = _collapse_ws(inp.attrs.get("value", ""))
        if val:
            values.append(val)
    return values


def _extract_season_event_part(values: list[str]) -> tuple[str, str, str]:
    """Locate ``(season_label, event_label, part_label)`` from MudBlazor inputs."""
    season_idx: int | None = None
    for idx, val in enumerate(values):
        if re.fullmatch(r"\d{4}/\d{4}", val):
            season_idx = idx
            break
    if season_idx is None or season_idx + 1 >= len(values):
        raise ApiPayloadError(
            f"Missing season/event selectors on ttstat.se page (inputs={values[:6]!r})",
            status_code=200,
        )
    season_label = values[season_idx]
    event_label = values[season_idx + 1]
    raw_part = values[season_idx + 2] if season_idx + 2 < len(values) else ""
    # When a season has no explicit part dropdown (e.g. 2026/2027), the next
    # input is the view selector ('all' / 'Lagmatcher').
    if raw_part.lower() in {
        "all",
        "lagmatcher",
        "played",
        "spelade",
        "visa alla",
        "alla",
    }:
        part_label = ""
    else:
        part_label = raw_part
    return (season_label, event_label, part_label)


def _extract_pager(root: _Node) -> tuple[int, int]:
    """Extract ``(current_page, total_pages)`` from ``Sida X av Y``, or ``(1, 1)``."""
    for p in root.iter_elements("p"):
        match = _PAGER_RE.search(p.text())
        if match is not None:
            cur = int(match.group(1))
            tot = int(match.group(2))
            if cur < 1 or tot < 1 or cur > tot:
                raise ApiPayloadError(
                    f"Invalid ttstat.se pager values: Sida {cur} av {tot}",
                    status_code=200,
                )
            return (cur, tot)
    return (1, 1)


def _extract_side_players(td: _Node) -> tuple[dict[str, Any], ...]:
    """Extract player links (or fallback text) from a detail-card player cell."""
    players: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for anchor in td.iter_elements("a"):
        href = anchor.attrs.get("href", "").strip()
        match = _PLAYER_HREF_RE.fullmatch(href)
        if match is None:
            continue
        pid = int(match.group(1))
        name = anchor.text()
        if pid not in seen_ids and name:
            seen_ids.add(pid)
            players.append({"player_id": pid, "name": name})
    if not players:
        # Handle walkover/unlinked placeholder names cleanly without failing.
        fallback = td.text()
        if fallback:
            players.append({"player_id": None, "name": fallback})
    return tuple(players)


def _parse_detail_table(table: _Node) -> tuple[TtstatRubber, ...]:
    """Parse rubbers from one expanded ``table.detail-card-table``."""
    rubbers: list[TtstatRubber] = []
    for tr in table.iter_elements("tr"):
        if tr.has_class("detail-card-header-row"):
            continue
        tds = [c for c in tr.children if isinstance(c, _Node) and c.tag == "td"]
        if len(tds) < 5:
            continue
        by_class: dict[str, _Node] = {}
        for td in tds:
            for cls in td.classes():
                if cls.startswith("detail-col-"):
                    by_class[cls] = td

        num_node = by_class.get("detail-col-num") or tds[0]
        home_node = by_class.get("detail-col-home") or tds[1]
        away_node = by_class.get("detail-col-away") or tds[3]
        result_node = by_class.get("detail-col-result") or tds[4]
        score_node = by_class.get("detail-col-score") or (
            tds[5] if len(tds) > 5 else None
        )

        num_text = num_node.text()
        if not num_text.isdigit():
            continue
        rubber_number = int(num_text)

        home_players = _extract_side_players(home_node)
        away_players = _extract_side_players(away_node)
        if len(home_players) == 1 and len(away_players) == 1:
            discipline: str | None = "singles"
        elif len(home_players) == 2 and len(away_players) == 2:
            discipline = "doubles"
        else:
            discipline = None

        # ``detail-col-result`` normally holds two <div> children:
        #   div 0: overall rubber score ("1-3" or "3-0 w.o.")
        #   div 1: comma-separated game scores ("4-11, 10-12, 13-11, 6-11")
        result_divs = [
            c for c in result_node.children if isinstance(c, _Node) and c.tag == "div"
        ]
        overall_raw: str | None = None
        games_raw: str | None = None
        if len(result_divs) >= 1:
            overall_raw = result_divs[0].text() or None
        if len(result_divs) >= 2:
            games_raw = result_divs[1].text() or None
        if overall_raw is None:
            combined = result_node.text()
            if combined:
                parts = combined.split(" ", 1)
                overall_raw = parts[0]
                if len(parts) == 2:
                    games_raw = parts[1]

        full_result_text = result_node.text()
        is_walkover = bool(
            _WO_TOKEN_RE.search(full_result_text)
            or _WO_TOKEN_RE.search(home_node.text())
            or _WO_TOKEN_RE.search(away_node.text())
        )

        home_games_won: int | None = None
        away_games_won: int | None = None
        if overall_raw is not None:
            sm = _RUBBER_SCORE_RE.fullmatch(overall_raw)
            if sm is not None:
                home_games_won = int(sm.group(1))
                away_games_won = int(sm.group(2))
                if sm.group(3) and "w" in sm.group(3).lower():
                    is_walkover = True

        games: list[dict[str, int]] = []
        if games_raw:
            for g_idx, gm in enumerate(_GAME_PAIR_RE.finditer(games_raw), start=1):
                games.append(
                    {
                        "game_number": g_idx,
                        "home_points": int(gm.group(1)),
                        "away_points": int(gm.group(2)),
                    }
                )

        running_score = score_node.text() if score_node is not None else None
        rubbers.append(
            TtstatRubber(
                rubber_number=rubber_number,
                discipline=discipline,
                home_players=home_players,
                away_players=away_players,
                overall_score_raw=overall_raw,
                home_games_won=home_games_won,
                away_games_won=away_games_won,
                game_scores_raw=games_raw,
                games=tuple(games),
                running_tie_score=running_score or None,
                is_walkover=is_walkover,
            )
        )
    return tuple(rubbers)


def parse_ttstat_season_page_html(
    html: str,
    *,
    expected_tie_id: int | None = None,
) -> TtstatSeasonPage:
    """Parse ``/seasons/{id}/team-matches`` or ``/team-matches/{tie_id}`` HTML."""
    root = _parse_html(html)
    page_text = root.text()
    if "Sidan hittades inte" in page_text:
        raise ApiPayloadError(
            "ttstat.se returned soft-404 ('Sidan hittades inte')",
            status_code=200,
        )

    inputs = _extract_mud_select_values(root)
    season_label, event_label, part_label = _extract_season_event_part(inputs)
    current_page, total_pages = _extract_pager(root)

    ties: list[TtstatTieSummary] = []
    seen_tie_ids: set[int] = set()
    expanded_tie_id: int | None = None
    expanded_rubbers: tuple[TtstatRubber, ...] = ()

    # Parse ONLY desktop <table> elements so mobile-view duplicate cards
    # (<div id="team-match-row-...">) are never double-counted.
    for table in root.iter_elements("table"):
        if table.has_class("detail-card-table"):
            continue
        current_round: str | None = None
        # Walk direct rows in thead/tbody order.
        rows: list[_Node] = []
        for child in table.children:
            if isinstance(child, _Node):
                if child.tag in {"thead", "tbody"}:
                    rows.extend(
                        r
                        for r in child.children
                        if isinstance(r, _Node) and r.tag == "tr"
                    )
                elif child.tag == "tr":
                    rows.append(child)

        last_tie_id: int | None = None
        for tr in rows:
            if tr.has_class("round-card-header-row"):
                th = next(
                    (
                        c
                        for c in tr.children
                        if isinstance(c, _Node)
                        and c.tag == "th"
                        and c.has_class("col-date")
                    ),
                    None,
                )
                if th is not None:
                    current_round = th.text() or None
                continue

            row_id_attr = tr.attrs.get("id", "")
            row_match = _TEAM_MATCH_ROW_RE.fullmatch(row_id_attr)
            if row_match is not None:
                tid = int(row_match.group(1))
                last_tie_id = tid
                if tid in seen_tie_ids:
                    continue
                seen_tie_ids.add(tid)

                tds = [c for c in tr.children if isinstance(c, _Node) and c.tag == "td"]
                by_class: dict[str, _Node] = {}
                for td in tds:
                    for cls in td.classes():
                        if cls.startswith("col-"):
                            by_class[cls] = td

                date_raw = by_class["col-date"].text() if "col-date" in by_class else ""
                home_team = (
                    by_class["col-home"].text() if "col-home" in by_class else ""
                )
                away_team = (
                    by_class["col-away"].text() if "col-away" in by_class else ""
                )
                score_raw = (
                    by_class["col-score"].text() if "col-score" in by_class else ""
                )
                if not home_team or not away_team:
                    continue

                match_date_local: str | None = None
                match_time_local: str | None = None
                dm = _DATE_RE.fullmatch(date_raw)
                if dm is not None:
                    # Validate calendar date (ignore impossible upstream dates).
                    try:
                        dt.date.fromisoformat(dm.group(1))
                    except ValueError:
                        match_date_local = None
                        match_time_local = None
                    else:
                        match_date_local = dm.group(1)
                        match_time_local = dm.group(2)

                home_score: int | None = None
                away_score: int | None = None
                sm = _TIE_SCORE_RE.fullmatch(score_raw)
                if sm is not None:
                    home_score = int(sm.group(1))
                    away_score = int(sm.group(2))
                    tie_state = "Finished"
                else:
                    wo_m = _TIE_WO_SCORE_RE.fullmatch(score_raw)
                    if wo_m is not None:
                        home_score = int(wo_m.group(1))
                        away_score = int(wo_m.group(2))
                        tie_state = "Walkover"
                    elif _WO_TOKEN_RE.search(score_raw):
                        tie_state = "Walkover"
                    else:
                        tie_state = "Scheduled"

                is_expanded = tr.has_class("expanded-row")
                ties.append(
                    TtstatTieSummary(
                        tie_id=tid,
                        round_label=current_round,
                        match_datetime_raw=date_raw or None,
                        match_date_local=match_date_local,
                        match_time_local=match_time_local,
                        home_team=home_team,
                        away_team=away_team,
                        tie_score_raw=score_raw or None,
                        home_score=home_score,
                        away_score=away_score,
                        tie_state=tie_state,
                        is_expanded=is_expanded,
                    )
                )
                continue

            # Expanded rubber detail row sits directly after the expanded tie row.
            if tr.has_class("expanded-row") and last_tie_id is not None:
                detail_tables = [
                    t
                    for t in tr.iter_elements("table")
                    if t.has_class("detail-card-table")
                ]
                if detail_tables:
                    expanded_tie_id = last_tie_id
                    expanded_rubbers = _parse_detail_table(detail_tables[0])

    if not ties:
        raise ApiPayloadError(
            f"No desktop team-match rows parsed from ttstat.se page "
            f"({season_label} / {event_label})",
            status_code=200,
        )

    if expected_tie_id is not None and expanded_tie_id != expected_tie_id:
        raise ApiPayloadError(
            f"Expected expanded tie_id={expected_tie_id} on ttstat.se page, "
            f"found expanded_tie_id={expanded_tie_id!r}",
            status_code=200,
        )

    return TtstatSeasonPage(
        season_label=season_label,
        event_label=event_label,
        part_label=part_label,
        current_page=current_page,
        total_pages=total_pages,
        ties=tuple(ties),
        expanded_tie_id=expanded_tie_id,
        expanded_rubbers=expanded_rubbers,
    )


def parse_ttstat_standings_expected_ties(html: str) -> int | None:
    """Return expected played tie count from ``/seasons/{id}/standings``, or None."""
    root = _parse_html(html)
    for table in root.iter_elements("table"):
        rows = table.iter_elements("tr")
        if len(rows) < 2:
            continue
        header_cells = [c.text() for c in rows[0].iter_elements("th")]
        if "S" not in header_cells:
            continue
        played_idx = header_cells.index("S")
        played_sum = 0
        counted_rows = 0
        for tr in rows[1:]:
            tds = [c.text() for c in tr.iter_elements("td")]
            if len(tds) > played_idx and tds[played_idx].isdigit():
                played_sum += int(tds[played_idx])
                counted_rows += 1
        if counted_rows >= 2 and played_sum > 0 and played_sum % 2 == 0:
            return played_sum // 2
    return None


@dataclass(frozen=True, slots=True)
class TtstatPlayerProfile:
    """Parsed player overview profile from ``/players/{player_id}``."""

    player_id: int
    full_name: str
    gender: str | None
    country_raw: str | None
    dob: str | None
    first_club: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "player_id": self.player_id,
            "full_name": self.full_name,
            "gender": self.gender,
            "country_raw": self.country_raw,
            "dob": self.dob,
            "first_club": self.first_club,
        }


def parse_ttstat_player_html(
    html: str,
    *,
    player_id: int,
) -> TtstatPlayerProfile:
    """Parse one ``/players/{player_id}`` overview HTML page on ``ttstat.se``.

    Rejects soft-404 search shells (``<h4>Spelare</h4>`` without bio markers).
    """
    root = _parse_html(html)
    h4_nodes = [h for h in root.iter_elements("h4") if h.has_class("mud-typography-h4")]
    full_name: str | None = None
    for h4 in h4_nodes:
        txt = h4.text()
        if txt and txt.lower() not in {"spelare", "players"}:
            full_name = txt
            break

    if not full_name:
        raise ApiPayloadError(
            f"Missing player heading on ttstat.se /players/{player_id} (soft-404)",
            status_code=200,
        )

    fields: dict[str, str] = {}
    for p in root.iter_elements("p"):
        strongs = [c for c in p.children if isinstance(c, _Node) and c.tag == "strong"]
        if not strongs:
            continue
        label = strongs[0].text().rstrip(":").strip().lower()
        full_p = p.text()
        # Strip the leading "Label:" prefix cleanly.
        prefix = strongs[0].text()
        value = full_p[len(prefix) :].strip() if full_p.startswith(prefix) else ""
        if label and value:
            fields[label] = value

    has_career_summary = any(
        p.has_class("player-career-summary") for p in root.iter_elements("p")
    )
    if not fields and not has_career_summary:
        raise ApiPayloadError(
            f"Missing bio and career markers on ttstat.se /players/{player_id}",
            status_code=200,
        )

    raw_gender = (fields.get("kön") or fields.get("gender") or "").lower()
    gender: str | None = None
    if raw_gender in {"man", "male", "herr"}:
        gender = "M"
    elif raw_gender in {"kvinna", "female", "dam"}:
        gender = "F"

    raw_country = fields.get("land") or fields.get("country")
    country_raw = raw_country.upper() if raw_country else None

    raw_dob = fields.get("född") or fields.get("born")
    dob: str | None = None
    if raw_dob:
        dob_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", raw_dob)
        if dob_match is not None:
            try:
                parsed_date = dt.date.fromisoformat(dob_match.group(1))
            except ValueError:
                dob = None
            else:
                dob = parsed_date.isoformat()

    first_club = fields.get("första klubb") or fields.get("first club") or None

    return TtstatPlayerProfile(
        player_id=player_id,
        full_name=full_name,
        gender=gender,
        country_raw=country_raw,
        dob=dob,
        first_club=first_club,
    )
