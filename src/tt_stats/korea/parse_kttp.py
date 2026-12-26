"""Pure-stdlib HTML/JSON parsers for KTTP (``https://www.kttp.kr/``)."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.korea_routes import (
    KoreaGender,
    KttpCompetitionType,
    KttpGenderType,
    format_kttp_competition_key,
    validate_korea_gender,
    validate_korea_year,
    validate_kttp_competition_type,
    validate_kttp_gender_type,
    validate_kttp_positive_id,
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
_IGNORED_TEXT_TAGS = frozenset({"script", "style"})
_TABLE_SECTION_TAGS = frozenset({"thead", "tbody", "tfoot"})
_TABLE_CELL_TAGS = frozenset({"td", "th"})

_BO_LIST_TOTAL_RE = re.compile(r"Total\s*([0-9,]+)\s*건", re.IGNORECASE)
_GO_GAME_URL_RE = re.compile(r"go_game\(\s*['\"]([^'\"]+)['\"]\s*\)")
_NAME_TEAM_RE = re.compile(r"^(.*?)\(([^()]+)\)\s*$")
_INT_RE = re.compile(r"^[0-9]+$", re.ASCII)
_HEIGHT_CM_RE = re.compile(r"([12][0-9]{2})")
_COACH_LABEL_RE = re.compile(r"\((?:감독|코치|트레이너|주무)\)\s*$")
_TEST_COMP_RE = re.compile(r"(?:테스트|\btest\b)", re.IGNORECASE)


@dataclass
class _HtmlNode:
    """Minimal HTML DOM node for KTTP Gnuboard pages."""

    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[_HtmlNode | str] = field(default_factory=list)

    def classes(self) -> set[str]:
        raw = self.attrs.get("class", "")
        return {tok for tok in raw.split() if tok}

    def has_class(self, name: str) -> bool:
        return name in self.classes()

    def text(self, *, sep: str = " ") -> str:
        parts: list[str] = []

        def _walk(node: _HtmlNode) -> None:
            for child in node.children:
                if isinstance(child, str):
                    parts.append(child)
                elif child.tag in _IGNORED_TEXT_TAGS:
                    continue
                elif child.tag == "br":
                    parts.append(sep)
                else:
                    _walk(child)

        _walk(self)
        return sanitize_kttp_text("".join(parts))

    def find_all(self, tag: str) -> list[_HtmlNode]:
        out: list[_HtmlNode] = []

        def _walk(node: _HtmlNode) -> None:
            for child in node.children:
                if not isinstance(child, _HtmlNode):
                    continue
                if child.tag == tag:
                    out.append(child)
                _walk(child)

        _walk(self)
        return out

    def find_by_id(self, element_id: str) -> _HtmlNode | None:
        for child in self.children:
            if not isinstance(child, _HtmlNode):
                continue
            if child.attrs.get("id") == element_id:
                return child
            found = child.find_by_id(element_id)
            if found is not None:
                return found
        return None


class _KttpHtmlTreeBuilder(HTMLParser):
    """Tolerant HTML tree builder for KTTP Gnuboard pages."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _HtmlNode(tag="document")
        self._stack: list[_HtmlNode] = [self.root]

    def _close_inside_scope(
        self,
        target_tags: frozenset[str],
        scope_tags: frozenset[str],
    ) -> None:
        close_idx: int | None = None
        for idx in range(len(self._stack) - 1, 0, -1):
            tag = self._stack[idx].tag
            if tag in scope_tags:
                break
            if tag in target_tags:
                close_idx = idx
        if close_idx is not None:
            del self._stack[close_idx:]

    def _apply_implicit_closes(self, lower: str) -> None:
        if lower == "li":
            self._close_inside_scope(frozenset({"li"}), frozenset({"ul", "ol"}))
        elif lower == "option":
            self._close_inside_scope(frozenset({"option"}), frozenset({"select"}))
        elif lower in _TABLE_CELL_TAGS:
            self._close_inside_scope(_TABLE_CELL_TAGS, frozenset({"tr", "table"}))
        elif lower == "tr":
            self._close_inside_scope(
                frozenset({"tr", "td", "th"}),
                frozenset({"table", "thead", "tbody", "tfoot"}),
            )
        elif lower in _TABLE_SECTION_TAGS:
            self._close_inside_scope(
                _TABLE_SECTION_TAGS | frozenset({"tr", "td", "th"}),
                frozenset({"table"}),
            )

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        lower = tag.lower()
        self._apply_implicit_closes(lower)
        attr_map = {k.lower(): (v if v is not None else "") for k, v in attrs}
        node = _HtmlNode(tag=lower, attrs=attr_map)
        self._stack[-1].children.append(node)
        if lower not in _VOID_HTML_TAGS:
            self._stack.append(node)

    def handle_startendtag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        lower = tag.lower()
        self._apply_implicit_closes(lower)
        attr_map = {k.lower(): (v if v is not None else "") for k, v in attrs}
        self._stack[-1].children.append(_HtmlNode(tag=lower, attrs=attr_map))

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in _VOID_HTML_TAGS:
            return
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx].tag == lower:
                del self._stack[idx:]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self._stack[-1].children.append(data)


def sanitize_kttp_text(value: str) -> str:
    """Strip ``|``, NBSP, and ASCII control chars, then collapse whitespace."""
    if not isinstance(value, str):
        return ""
    cleaned = value.replace("\xa0", " ").replace("\u3000", " ").replace("|", " ")
    cleaned = "".join(ch for ch in cleaned if ord(ch) >= 32 and ord(ch) != 127)
    return " ".join(cleaned.split())


def _parse_dom(html_text: str) -> _HtmlNode:
    if not isinstance(html_text, str) or not html_text.strip():
        raise ApiPayloadError("Empty HTML passed to KTTP parser")
    builder = _KttpHtmlTreeBuilder()
    builder.feed(html_text)
    builder.close()
    return builder.root


def _direct_table_rows(table: _HtmlNode) -> list[_HtmlNode]:
    rows: list[_HtmlNode] = []
    for child in table.children:
        if not isinstance(child, _HtmlNode):
            continue
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in _TABLE_SECTION_TAGS:
            for sub in child.children:
                if isinstance(sub, _HtmlNode) and sub.tag == "tr":
                    rows.append(sub)
    return rows


def _direct_row_cells(row: _HtmlNode) -> list[_HtmlNode]:
    return [
        child
        for child in row.children
        if isinstance(child, _HtmlNode) and child.tag in _TABLE_CELL_TAGS
    ]


def parse_kttp_competitions(
    payload: Any,
    *,
    competition_year: int,
) -> list[dict[str, Any]]:
    """Parse ``/bbs/get_competition.php?competition_year=<YYYY>`` JSON array."""
    year = validate_korea_year(competition_year, name="competition_year")
    if not isinstance(payload, list):
        raise ApiPayloadError(
            f"Expected JSON array from KTTP get_competition.php ({year}), "
            f"got {type(payload).__name__}"
        )

    competitions: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for idx, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ApiPayloadError(
                f"Expected object at index {idx} in KTTP get_competition.php ({year})"
            )
        raw_id = item.get("wr_id")
        if isinstance(raw_id, bool):
            raise ApiPayloadError(f"Invalid boolean wr_id at index {idx}")
        if (
            isinstance(raw_id, str)
            and raw_id.strip().isascii()
            and raw_id.strip().isdigit()
        ):
            comp_num = validate_kttp_positive_id(
                int(raw_id.strip()), name="competition_num"
            )
        elif isinstance(raw_id, int):
            comp_num = validate_kttp_positive_id(raw_id, name="competition_num")
        else:
            raise ApiPayloadError(
                f"Invalid wr_id in KTTP competition[{idx}]: {raw_id!r}"
            )

        raw_type = item.get("competition_type")
        if not isinstance(raw_type, str):
            raise ApiPayloadError(
                f"Missing competition_type in KTTP competition[{idx}]"
            )
        comp_type = validate_kttp_competition_type(raw_type)
        comp_key = format_kttp_competition_key(comp_num, comp_type)
        if comp_key in seen_keys:
            continue
        seen_keys.add(comp_key)

        raw_name = item.get("wr_subject")
        comp_name = sanitize_kttp_text(raw_name if isinstance(raw_name, str) else "")
        if not comp_name:
            raise ApiPayloadError(f"Blank wr_subject for KTTP competition {comp_key}")

        if _TEST_COMP_RE.search(comp_name) is not None:
            is_active = False
            exclusion_reason: str | None = "test_competition"
        else:
            is_active = True
            exclusion_reason = None

        competitions.append(
            {
                "competition_key": comp_key,
                "competition_num": comp_num,
                "competition_type": comp_type,
                "competition_year": year,
                "competition_name_ko": comp_name,
                "is_active": is_active,
                "exclusion_reason": exclusion_reason,
                "raw_competition": item,
            }
        )
    return competitions


def _split_kttp_player_name(raw_name: str) -> tuple[str, str]:
    """Split ``'장우진(세아)'`` into ``('장우진', '세아')`` with pipe/NBSP sanitized."""
    cleaned = sanitize_kttp_text(raw_name)
    if not cleaned:
        return ("", "")
    match = _NAME_TEAM_RE.fullmatch(cleaned)
    if match is None:
        return (cleaned, "")
    return (sanitize_kttp_text(match.group(1)), sanitize_kttp_text(match.group(2)))


def _parse_kttp_player_side(
    side_node: _HtmlNode,
) -> tuple[str, str, str, str, bool, list[int]]:
    """Parse one player side div on a KTTP ``cp_result`` card."""
    name_nodes = [d for d in side_node.find_all("div") if d.has_class("player_name")]
    name_raw = name_nodes[0].text() if name_nodes else ""
    name_ko, team_ko = _split_kttp_player_name(name_raw)

    total_nodes = [
        s for s in side_node.find_all("span") if s.has_class("player_score_total")
    ]
    sets_raw = total_nodes[0].text() if total_nodes else ""
    is_winner = bool(
        (total_nodes and total_nodes[0].has_class("win_total_game"))
        or any(d.has_class("player_win") for d in side_node.find_all("div"))
    )

    game_points: list[int] = []
    score_game_divs = [
        d for d in side_node.find_all("div") if d.has_class("player_score_game")
    ]
    if score_game_divs:
        for span in score_game_divs[0].find_all("span"):
            txt = span.text()
            if not txt or txt == "-":
                continue
            if _INT_RE.fullmatch(txt):
                game_points.append(int(txt))
            else:
                raise ApiPayloadError(
                    f"Non-integer KTTP game score token {txt!r} for player {name_raw!r}"
                )

    return (name_raw, name_ko, team_ko, sets_raw, is_winner, game_points)


def _derive_kttp_gender(division_label_ko: str) -> KoreaGender | None:
    if "남자" in division_label_ko and "여자" not in division_label_ko:
        return "M"
    if "여자" in division_label_ko and "남자" not in division_label_ko:
        return "F"
    return None


def parse_kttp_results_page(
    html_text: str,
    *,
    competition_year: int,
    competition_num: int,
    competition_type: KttpCompetitionType,
) -> dict[str, Any]:
    """Parse one ``bo_table=cp_result`` page filtered to a single competition.

    Verifies every card's ``go_game(...)`` ``competition_id`` matches
    ``competition_num`` so a silent Gnuboard unfiltered-500 fallback is caught
    immediately.
    """
    validate_korea_year(competition_year, name="competition_year")
    comp_num = validate_kttp_positive_id(competition_num, name="competition_num")
    comp_type = validate_kttp_competition_type(competition_type)
    comp_key = format_kttp_competition_key(comp_num, comp_type)

    doc = _parse_dom(html_text)
    total_node = doc.find_by_id("bo_list_total")
    if total_node is None:
        raise ApiPayloadError(
            f"Missing #bo_list_total on KTTP cp_result for {comp_key}"
        )
    total_m = _BO_LIST_TOTAL_RE.search(total_node.text())
    if total_m is None:
        raise ApiPayloadError(
            f"Unparseable #bo_list_total on KTTP cp_result for {comp_key}: "
            f"{total_node.text()!r}"
        )
    total_count = int(total_m.group(1).replace(",", ""))

    tournaments: dict[str, str] = {}
    select_node = doc.find_by_id("tournament_id_select")
    if select_node is not None:
        for opt in select_node.find_all("option"):
            tid = sanitize_kttp_text(opt.attrs.get("value", ""))
            label = opt.text()
            if tid and label:
                tournaments[tid] = label

    current_page = 1
    max_page = 1
    for nav in doc.find_all("nav"):
        if not nav.has_class("pg_wrap"):
            continue
        for strong in nav.find_all("strong"):
            if strong.has_class("pg_current"):
                cur_txt = strong.text()
                if _INT_RE.fullmatch(cur_txt):
                    current_page = int(cur_txt)
        for anchor in nav.find_all("a"):
            href = html.unescape(anchor.attrs.get("href", ""))
            qs = parse_qs(urlparse(href).query)
            page_vals = qs.get("page")
            if page_vals and _INT_RE.fullmatch(page_vals[0].strip()):
                p_num = int(page_vals[0].strip())
                if p_num > max_page:
                    max_page = p_num
    max_page = max(max_page, current_page)

    card_divs = [
        d
        for d in doc.find_all("div")
        if d.has_class("game-div_container") and d.has_class("result_page")
    ]
    cards: list[dict[str, Any]] = []
    for idx, card in enumerate(card_divs):
        title_nodes = [
            h for h in card.find_all("h2") if h.has_class("game-div_info_div_title")
        ]
        title_raw = title_nodes[0].text() if title_nodes else ""

        entry_nodes = [
            s
            for s in card.find_all("span")
            if s.has_class("game-div_info_div_entry_span")
        ]
        entry_label_ko = entry_nodes[0].text() if entry_nodes else ""

        table_label = ""
        status_ko = ""
        for span in card.find_all("span"):
            if not span.has_class("game-div_info_div_table_span"):
                continue
            span_id = span.attrs.get("id", "")
            if span_id.startswith("t_status_"):
                status_ko = span.text()
            elif not table_label:
                table_label = span.text()

        p1_divs = [
            d
            for d in card.find_all("div")
            if d.has_class("game-div_result_div_player1")
        ]
        p2_divs = [
            d
            for d in card.find_all("div")
            if d.has_class("game-div_result_div_player2")
        ]
        if not p1_divs or not p2_divs:
            raise ApiPayloadError(
                f"Missing player1/player2 div in KTTP card[{idx}] for {comp_key}"
            )

        (
            p1_name_raw,
            p1_name_ko,
            p1_team_ko,
            p1_sets_raw,
            p1_win,
            p1_points,
        ) = _parse_kttp_player_side(p1_divs[0])
        (
            p2_name_raw,
            p2_name_ko,
            p2_team_ko,
            p2_sets_raw,
            p2_win,
            p2_points,
        ) = _parse_kttp_player_side(p2_divs[0])

        if len(p1_points) != len(p2_points):
            raise ApiPayloadError(
                f"Mismatched KTTP per-game point counts ({len(p1_points)} vs "
                f"{len(p2_points)}) in card[{idx}] for {comp_key}"
            )
        sets = [
            {
                "game_number": g_idx + 1,
                "p1_points": p1_pt,
                "p2_points": p2_pt,
            }
            for g_idx, (p1_pt, p2_pt) in enumerate(
                zip(p1_points, p2_points, strict=True)
            )
        ]

        if p1_win and not p2_win:
            winner_side_raw: Literal[1, 2] | None = 1
        elif p2_win and not p1_win:
            winner_side_raw = 2
        else:
            winner_side_raw = None

        # Extract go_game(...) URL to verify competition_id and get tournament/slot.
        go_url: str | None = None
        for inp in card.find_all("input"):
            onclick = html.unescape(inp.attrs.get("onclick", ""))
            m = _GO_GAME_URL_RE.search(onclick)
            if m is not None:
                go_url = m.group(1)
                break
        if go_url is None:
            raise ApiPayloadError(
                f"Missing MATCH INFO go_game(...) onclick in KTTP card[{idx}] "
                f"for {comp_key}"
            )

        parsed_go = urlparse(go_url)
        go_qs = parse_qs(parsed_go.query)
        raw_card_comp_id = (go_qs.get("competition_id") or [""])[0].strip()
        if raw_card_comp_id != str(comp_num):
            raise ApiPayloadError(
                f"KTTP filter fallback detected: requested competition_id={comp_num} "
                f"({comp_key}), but card[{idx}] belongs to competition_id="
                f"{raw_card_comp_id!r}"
            )

        tournament_id = sanitize_kttp_text((go_qs.get("tournament_id") or [""])[0])
        if not tournament_id:
            raise ApiPayloadError(
                f"Missing tournament_id in KTTP go_game URL for {comp_key} card[{idx}]"
            )

        raw_slot = parsed_go.fragment or (go_qs.get("gid") or [""])[0]
        match_slot = sanitize_kttp_text(raw_slot)
        if not match_slot:
            raise ApiPayloadError(
                f"Missing match_slot in KTTP go_game URL for {comp_key} card[{idx}]"
            )

        division_label_ko = sanitize_kttp_text(tournaments.get(tournament_id, ""))
        gender = _derive_kttp_gender(division_label_ko)
        is_doubles = (
            ("복식" in division_label_ko)
            or ("/" in p1_name_raw)
            or ("/" in p2_name_raw)
        )
        card_key = f"{comp_key}:{tournament_id}:{match_slot}"
        if "|" in card_key:
            raise ApiPayloadError(
                f"Pipe character leaked into KTTP card_key: {card_key!r}"
            )

        cards.append(
            {
                "card_key": card_key,
                "tournament_id": tournament_id,
                "division_label_ko": division_label_ko,
                "gender": gender,
                "is_doubles": is_doubles,
                "match_slot": match_slot,
                "title_raw": title_raw,
                "entry_label_ko": entry_label_ko,
                "table_label": table_label,
                "status_ko": status_ko,
                "p1_name_raw": p1_name_raw,
                "p2_name_raw": p2_name_raw,
                "p1_name_ko": p1_name_ko,
                "p2_name_ko": p2_name_ko,
                "p1_team_ko": p1_team_ko,
                "p2_team_ko": p2_team_ko,
                "p1_sets_raw": p1_sets_raw,
                "p2_sets_raw": p2_sets_raw,
                "winner_side_raw": winner_side_raw,
                "sets": sets,
            }
        )

    return {
        "total_count": total_count,
        "current_page": current_page,
        "max_page": max_page,
        "tournaments": tournaments,
        "cards": cards,
    }


def parse_kttp_teams_page(html_text: str) -> list[dict[str, Any]]:
    """Parse ``bo_table=team`` into Men's and Women's KTTP teams."""
    doc = _parse_dom(html_text)
    teams_by_id: dict[int, dict[str, Any]] = {}

    for ul in doc.find_all("ul"):
        if not ul.has_class("team_ul"):
            continue
        tab = ul.attrs.get("data-tab", "").strip()
        if tab == "mans_team":
            gender: KoreaGender = "M"
            gender_type: KttpGenderType = 1
        elif tab == "womans_team":
            gender = "F"
            gender_type = 2
        else:
            continue

        for li in ul.find_all("li"):
            team_id: int | None = None
            item_gender_type: KttpGenderType = gender_type
            for anchor in li.find_all("a"):
                href = html.unescape(anchor.attrs.get("href", ""))
                qs = parse_qs(urlparse(href).query)
                if (qs.get("bo_table") or [""])[0] != "player":
                    continue
                raw_tid = (qs.get("teamid") or [""])[0].strip()
                if raw_tid.isascii() and raw_tid.isdigit():
                    team_id = validate_kttp_positive_id(int(raw_tid), name="team_id")
                    raw_gt = (qs.get("gender_type") or [""])[0].strip()
                    if raw_gt in {"1", "2"}:
                        item_gender_type = validate_kttp_gender_type(int(raw_gt))
                    break
            if team_id is None:
                continue

            name_nodes = [p for p in li.find_all("p") if p.has_class("content_name")]
            team_name_ko = name_nodes[0].text() if name_nodes else ""
            if not team_name_ko:
                raise ApiPayloadError(f"Blank KTTP team_name_ko for team_id={team_id}")

            teams_by_id[team_id] = {
                "team_id": team_id,
                "gender": gender,
                "gender_type": item_gender_type,
                "team_name_ko": team_name_ko,
            }

    if not teams_by_id:
        raise ApiPayloadError("No teams parsed from KTTP bo_table=team page")

    return sorted(
        teams_by_id.values(),
        key=lambda item: (item["gender_type"], item["team_id"]),
    )


def parse_kttp_team_roster_page(
    html_text: str,
    *,
    team_id: int,
    gender: KoreaGender,
    team_name_ko: str,
    snapshot_year: int,
) -> dict[str, Any]:
    """Parse one KTTP team roster, skipping coaches (``gubun=3``/``4``)."""
    tid = validate_kttp_positive_id(team_id, name="team_id")
    validated_gender = validate_korea_gender(gender)
    year = validate_korea_year(snapshot_year, name="snapshot_year")
    clean_team = sanitize_kttp_text(team_name_ko)
    if not clean_team:
        raise ValueError(f"Blank team_name_ko for KTTP team_id={tid}")

    doc = _parse_dom(html_text)
    players_by_id: dict[int, dict[str, Any]] = {}
    in_coach_section = False

    def _walk(node: _HtmlNode) -> None:
        nonlocal in_coach_section
        for child in node.children:
            if not isinstance(child, _HtmlNode):
                continue
            if child.tag == "h3" and child.has_class("section_h3"):
                heading = child.text()
                in_coach_section = ("감독" in heading) or ("코치" in heading)
                continue
            if child.tag == "li" and child.has_class("content_li"):
                if in_coach_section:
                    continue
                wr_id: int | None = None
                has_gubun = False
                for anchor in child.find_all("a"):
                    href = html.unescape(anchor.attrs.get("href", ""))
                    qs = parse_qs(urlparse(href).query)
                    if (qs.get("bo_table") or [""])[0] != "player":
                        continue
                    gubun_vals = [v.strip() for v in qs.get("gubun", []) if v.strip()]
                    if gubun_vals:
                        has_gubun = True
                        break
                    raw_wr = (qs.get("wr_id") or [""])[0].strip()
                    if raw_wr.isascii() and raw_wr.isdigit():
                        wr_id = validate_kttp_positive_id(int(raw_wr), name="wr_id")
                        break
                if has_gubun or wr_id is None:
                    continue

                name_nodes = [
                    p for p in child.find_all("p") if p.has_class("content_name")
                ]
                name_ko = name_nodes[0].text() if name_nodes else ""
                if not name_ko or _COACH_LABEL_RE.search(name_ko) is not None:
                    continue
                if wr_id not in players_by_id:
                    players_by_id[wr_id] = {
                        "wr_id": wr_id,
                        "name_ko": name_ko,
                        "team_id": tid,
                        "team_name_ko": clean_team,
                        "gender": validated_gender,
                    }
                continue
            _walk(child)

    _walk(doc)

    players = [players_by_id[pid] for pid in sorted(players_by_id)]
    return {
        "snapshot_year": year,
        "team_id": tid,
        "gender": validated_gender,
        "team_name_ko": clean_team,
        "players": players,
    }


def _parse_optional_dob(raw: str) -> str | None:
    """Parse ``YYYY-MM-DD`` (or ``YYYY.MM.DD``) safely without logging it."""
    cleaned = sanitize_kttp_text(raw).replace(".", "-").replace("/", "-")
    if not cleaned:
        return None
    parts = [part.strip() for part in cleaned.split("-")]
    if len(parts) == 3 and all(p.isascii() and p.isdigit() for p in parts):
        candidate = f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    else:
        candidate = cleaned
    try:
        parsed = date.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.year < 1940 or parsed.year > 2025:
        return None
    return parsed.isoformat()


def _parse_optional_height_cm(raw: str) -> int | None:
    cleaned = sanitize_kttp_text(raw)
    if not cleaned:
        return None
    match = _HEIGHT_CM_RE.search(cleaned)
    if match is None:
        return None
    val = int(match.group(1))
    return val if 120 <= val <= 230 else None


def parse_kttp_player_detail_page(
    html_text: str,
    *,
    wr_id: int,
    team_id: int,
    gender: KoreaGender,
) -> tuple[dict[str, Any], int]:
    """Parse ``<div class="info-table">`` on a KTTP athlete profile page.

    Never includes exact DOB in raised error messages or logs.
    """
    pid = validate_kttp_positive_id(wr_id, name="wr_id")
    tid = validate_kttp_positive_id(team_id, name="team_id")
    validated_gender = validate_korea_gender(gender)

    doc = _parse_dom(html_text)
    info_divs = [d for d in doc.find_all("div") if d.has_class("info-table")]
    if not info_divs:
        raise ApiPayloadError(
            f"Missing div.info-table on KTTP player detail (wr_id={pid}, team_id={tid})"
        )

    fields: dict[str, str] = {}
    for table in info_divs[0].find_all("table"):
        for tr in _direct_table_rows(table):
            cells = _direct_row_cells(tr)
            if len(cells) < 2:
                continue
            label = cells[0].text()
            value = cells[1].text()
            if label:
                fields[label] = value

    team_name_ko = fields.get("소속팀") or None
    name_ko = fields.get("이름") or None
    dob = _parse_optional_dob(fields.get("생년월일", ""))
    height_cm = _parse_optional_height_cm(fields.get("신장", ""))
    alma_mater_ko = fields.get("최종출신학교") or None
    play_style_ko = fields.get("플레이스타일") or None
    racket_ko = fields.get("사용라켓") or None
    rubber_fh_ko = fields.get("러버(전면)") or None
    rubber_bh_ko = fields.get("러버(후면)") or None

    bio_fields = (
        team_name_ko,
        dob,
        height_cm,
        alma_mater_ko,
        play_style_ko,
        racket_ko,
        rubber_fh_ko,
        rubber_bh_ko,
    )
    received_count = 1 if (name_ko and any(v is not None for v in bio_fields)) else 0

    payload: dict[str, Any] = {
        "wr_id": pid,
        "team_id": tid,
        "gender": validated_gender,
        "team_name_ko": team_name_ko,
        "name_ko": name_ko,
        "dob": dob,
        "height_cm": height_cm,
        "alma_mater_ko": alma_mater_ko,
        "play_style_ko": play_style_ko,
        "racket_ko": racket_ko,
        "rubber_fh_ko": rubber_fh_ko,
        "rubber_bh_ko": rubber_bh_ko,
    }
    return (payload, received_count)
