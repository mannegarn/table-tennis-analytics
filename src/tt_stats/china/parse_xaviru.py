"""Parser for ``xaviru.com`` CTTSL tournament result pages.

Parses multi-stage ``xaviru.com`` HTML tables (Stages 1-3 + Finals) for either
Men's or Women's CTTSL into the normalized ``ingest_china.events_raw`` JSONB
contract. Supports both best-of-5 CTTSL (2025) and first-to-8-games
``fixed_3_games`` CTTSL (2026), skipping per-game highlight sub-tables
(``第Nﾏｯﾁ`` headers) and unplayed placeholder templates (``vs`` / dash).
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from bs4 import BeautifulSoup, Tag

from tt_stats.china.parse_jp_names import (
    normalize_club,
    split_doubles_side,
)

_ERROR_TITLE_RE = re.compile(
    r"(?:\b(?:404|not found|access denied|just a moment|cloudflare)\b"
    r"|ページが見つかりません|お探しのページ|メンテナンス中|エラーが発生)",
    re.I,
)
_DASH_CLASS = r"[-\u2010\u2013\u2212\u30fc\uff0d]"
_TIE_SCORE_RE = re.compile(rf"(?<!\d)(\d+)\s*{_DASH_CLASS}\s*(\d+)(?!\d)")
_RUBBER_SCORE_RE = re.compile(rf"(?<!\d)([0-4])\s*{_DASH_CLASS}\s*([0-4])(?!\d)")
_RUBBER_NO_RE = re.compile(r"第\s*(\d+)\s*(?:ﾏｯﾁ|マッチ)")
_SUBTABLE_HEADER_RE = re.compile(r"(?:ﾏｯﾁ|マッチ)")
_RR_HEADING_RE = re.compile(
    r"(?:\d+\s*月|\d+\s*日|\d{1,2}:\d{2}|ラウンド|第\s*\d+|ROUND|\d+\s*節|\d+\s*戦)",
    re.I,
)
_INJURY_RE = re.compile(r"負傷|ケガ|けが|怪我|途中棄権|\bINJ\b|\bRET\b", re.I)
_WALKOVER_RE = re.compile(r"棄権|不戦|欠場|\bW/?O\b|\bDNS\b", re.I)


def _detect_default_suffix(text: str) -> str | None:
    if _INJURY_RE.search(text):
        return "INJ"
    if _WALKOVER_RE.search(text):
        return "WO"
    return None


def _parse_tie_table(
    table: Tag,
    *,
    event_key: str,
    gender_category: str,
    round_code: str,
    round_label: str,
    round_number: int | None,
    is_first_to_8_games: bool,
    seen_tie_keys: set[str],
    players_by_id: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    thead = table.find("thead")
    header_cells = (
        [
            unicodedata.normalize("NFKC", html.unescape(th.get_text(" ", strip=True)))
            for th in thead.find_all(["th", "td"])
        ]
        if thead is not None
        else []
    )
    if len(header_cells) < 4:
        return None
    # Skip per-game highlight sub-tables (e.g. ['第1ﾏｯﾁ', '選手A', '3-1', '選手B']).
    if _SUBTABLE_HEADER_RE.search(header_cells[0]):
        return None

    score_cell = header_cells[2]
    tie_score_match = _TIE_SCORE_RE.search(score_cell)
    if tie_score_match is None:
        return None

    # Allow header label (e.g. 準決勝① / 決勝) to refine SF/F round code.
    eff_round_code = round_code
    eff_round_label = round_label
    eff_round_number = round_number
    hdr_tag = header_cells[0]
    if "準決勝" in hdr_tag:
        eff_round_code = "SF"
        eff_round_label = "Semifinal"
        eff_round_number = None
    elif "決勝" in hdr_tag:
        eff_round_code = "F"
        eff_round_label = "Final"
        eff_round_number = None

    team_a_name, team_a_slug = normalize_club(header_cells[1])
    team_b_name, team_b_slug = normalize_club(header_cells[3])
    t1_score = int(tie_score_match.group(1))
    t2_score = int(tie_score_match.group(2))

    tbody = table.find("tbody") or table
    rows = tbody.find_all("tr")
    parsed_rubbers: list[dict[str, Any]] = []

    round_tag = (
        f"RR-R{eff_round_number:02d}"
        if eff_round_code == "RR" and eff_round_number is not None
        else eff_round_code
    )
    base_tie_key = f"{event_key}:{round_tag}:{team_a_slug}_vs_{team_b_slug}"
    tie_key = base_tie_key
    suffix_n = 2
    while tie_key in seen_tie_keys:
        tie_key = f"{base_tie_key}:G{suffix_n}"
        suffix_n += 1

    match_format = "fixed_3_games" if is_first_to_8_games else "best_of_5"
    best_of = None if is_first_to_8_games else 5
    scheduled_games = 3 if is_first_to_8_games else None

    for row in rows:
        tds = [td.get_text(" ", strip=True) for td in row.find_all("td")]
        if len(tds) < 4:
            continue
        rubber_cell = unicodedata.normalize("NFKC", html.unescape(tds[0]))
        rm = _RUBBER_NO_RE.search(rubber_cell)
        if rm is None:
            continue
        rubber_number = int(rm.group(1))
        if rubber_number < 1:
            continue
        p1_raw, sc_raw, p2_raw = tds[1], tds[2], tds[3]
        sc_norm = unicodedata.normalize("NFKC", html.unescape(sc_raw))
        score_match = _RUBBER_SCORE_RE.search(sc_norm)
        if score_match is None:
            continue

        g1 = int(score_match.group(1))
        g2 = int(score_match.group(2))
        result_suffix = _detect_default_suffix(f"{p1_raw} {sc_norm} {p2_raw}")

        p1_name, p1_partner, p1_ioc = split_doubles_side(p1_raw)
        p2_name, p2_partner, p2_ioc = split_doubles_side(p2_raw)
        if not p1_name or not p2_name:
            continue

        is_doubles = p1_partner is not None or p2_partner is not None
        discipline = "doubles" if is_doubles else "singles"

        p1_id = f"xvr:{event_key}:{gender_category}:{p1_name}"
        p2_id = f"xvr:{event_key}:{gender_category}:{p2_name}"

        for pid, pname, pioc, pteam in (
            (p1_id, p1_name, p1_ioc, team_a_name),
            (p2_id, p2_name, p2_ioc, team_b_name),
        ):
            existing = players_by_id.get(pid)
            if existing is None:
                players_by_id[pid] = {
                    "source_player_id": pid,
                    "player_name": pname,
                    "player_name_zh": pname,
                    "player_slug": None,
                    "gender_category": gender_category,
                    "country_code": pioc,
                    "team_name": pteam,
                }
            else:
                if existing["country_code"] is None and pioc is not None:
                    existing["country_code"] = pioc
                if existing["team_name"] is None and pteam is not None:
                    existing["team_name"] = pteam

        overall_score_raw = (
            f"{g1}-{g2} {result_suffix}" if result_suffix is not None else f"{g1}-{g2}"
        )
        parsed_rubbers.append(
            {
                "source_match_id": f"{tie_key}:R{rubber_number}",
                "tie_key": tie_key,
                "is_team_rubber": True,
                "rubber_number": rubber_number,
                "discipline": discipline,
                "gender_category": gender_category,
                "round_code": eff_round_code,
                "round_label": eff_round_label,
                "round_number": eff_round_number,
                "match_format": match_format,
                "best_of": best_of,
                "scheduled_games": scheduled_games,
                "p1_source_player_id": p1_id,
                "p1_player_name": p1_name,
                "p1_player_slug": None,
                "p1_country_code": p1_ioc,
                "p1_team_name": team_a_name,
                "p2_source_player_id": p2_id,
                "p2_player_name": p2_name,
                "p2_player_slug": None,
                "p2_country_code": p2_ioc,
                "p2_team_name": team_b_name,
                "p1_partner_name": p1_partner,
                "p2_partner_name": p2_partner,
                "games_won_p1": g1,
                "games_won_p2": g2,
                "overall_score_raw": overall_score_raw,
                "result_suffix": result_suffix,
                "games": [],
            }
        )

    if not parsed_rubbers:
        return None

    seen_tie_keys.add(tie_key)
    tie_obj = {
        "tie_key": tie_key,
        "stage_label": eff_round_label,
        "round_code": eff_round_code,
        "round_label": eff_round_label,
        "round_number": eff_round_number,
        "gender_category": gender_category,
        "team_a_name": team_a_name,
        "team_b_name": team_b_name,
        "team_a_score": t1_score,
        "team_b_score": t2_score,
        "is_first_to_8_games": is_first_to_8_games,
    }
    return tie_obj, parsed_rubbers


def parse_xaviru_cttsl(
    pages: Sequence[str],
    *,
    event_key: str,
    gender_category: str,
    is_first_to_8_games: bool = False,
) -> dict[str, Any]:
    """Parse one or more ``xaviru.com`` CTTSL HTML pages into one event."""
    if gender_category not in {"M", "F"}:
        raise ValueError(f"gender_category must be 'M' or 'F', got {gender_category!r}")
    if not pages:
        raise ValueError("parse_xaviru_cttsl requires at least one HTML page")

    target_token = "女子" if gender_category == "F" else "男子"
    other_token = "男子" if gender_category == "F" else "女子"
    ties: list[dict[str, Any]] = []
    matches: list[dict[str, Any]] = []
    players_by_id: dict[str, dict[str, Any]] = {}
    seen_tie_keys: set[str] = set()
    rr_counter = 0

    for page_idx, raw_html in enumerate(pages, start=1):
        if not isinstance(raw_html, str) or not raw_html.strip():
            raise ValueError(f"empty xaviru HTML at page[{page_idx}]")
        soup = BeautifulSoup(raw_html, "html.parser")
        title_tag = soup.find("title")
        title_text = title_tag.get_text(" ", strip=True) if title_tag else ""
        if _ERROR_TITLE_RE.search(title_text):
            raise ValueError(f"xaviru error page returned: {title_text!r}")

        is_finals_page = "決勝ラウンド" in title_text or "ファイナル" in title_text
        content = soup.find("article") or soup.find("main") or soup.body or soup

        page_matches_before = len(matches)
        saw_gender_results_h2 = False
        in_gender_results = False
        round_code = "SF" if is_finals_page else "RR"
        round_label = "Semifinal" if is_finals_page else "ROUND 1"
        round_number: int | None = None if is_finals_page else 1
        finals_sf_seen_on_page = False

        for node in content.find_all(["h2", "h3", "table"]):
            if node.name == "h2":
                txt = node.get_text(" ", strip=True)
                in_gender_results = (
                    target_token in txt and other_token not in txt and "試合結果" in txt
                )
                if in_gender_results:
                    saw_gender_results_h2 = True
                continue

            if not in_gender_results:
                continue

            if node.name == "h3":
                txt = unicodedata.normalize("NFKC", node.get_text(" ", strip=True))
                if "準決勝" in txt:
                    round_code = "SF"
                    round_label = "Semifinal"
                    round_number = None
                elif "決勝" in txt:
                    round_code = "F"
                    round_label = "Final"
                    round_number = None
                elif is_finals_page:
                    # On Finals pages, date-only headings (e.g. 12月27日(日)) must
                    # not reset an already-set Final round back to SF; if SF ties
                    # already appeared under an earlier date, advance to Final.
                    if round_code == "F" or finals_sf_seen_on_page:
                        round_code = "F"
                        round_label = "Final"
                    else:
                        round_code = "SF"
                        round_label = txt
                    round_number = None
                elif _RR_HEADING_RE.search(txt):
                    rr_counter += 1
                    round_code = "RR"
                    round_number = rr_counter
                    round_label = f"ROUND {rr_counter}"
                continue

            if node.name == "table":
                parsed = _parse_tie_table(
                    node,
                    event_key=event_key,
                    gender_category=gender_category,
                    round_code=round_code,
                    round_label=round_label,
                    round_number=round_number,
                    is_first_to_8_games=is_first_to_8_games,
                    seen_tie_keys=seen_tie_keys,
                    players_by_id=players_by_id,
                )
                if parsed is not None:
                    tie_obj, rubbers = parsed
                    if is_finals_page and tie_obj["round_code"] == "SF":
                        finals_sf_seen_on_page = True
                    ties.append(tie_obj)
                    matches.extend(rubbers)

        if not saw_gender_results_h2:
            raise ValueError(
                f"xaviru page[{page_idx}] for {event_key!r} is missing the "
                f"{target_token} results section"
            )
        if not is_finals_page and len(matches) == page_matches_before:
            raise ValueError(
                f"xaviru stage page[{page_idx}] for {event_key!r} yielded 0 matches"
            )

    return {
        "upstream_source": "xaviru",
        "parser_version": 1,
        "ties": ties,
        "matches": matches,
        "players": sorted(players_by_id.values(), key=lambda p: p["source_player_id"]),
        "linked_player_slugs": [],
    }
