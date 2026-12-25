"""Parser for ``takkyu-topic.com`` CTTSL tournament result pages.

Parses both single-gender Stage 1 pages (e.g. 2023 Women's Stage 1) and
combined Men/Women pages (e.g. 2023 Finals, 2024 Stage 1, 2024 Finals) into
the normalized ``ingest_china.events_raw`` JSONB contract.

Preserves raw per-game point scores without silently mutating anomalies so
dbt score tests and ``make review-ui`` can triage upstream typos reversibly.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from bs4 import BeautifulSoup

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
_TIE_LINE_RE = re.compile(
    rf"^[・•]\s*(.+?)\s*(?<!\d)([0-9]+)\s*{_DASH_CLASS}\s*([0-9]+)(?!\d)\s*(.+?)\s*$"
)
_ROUND_NUM_RE = re.compile(r"第\s*(\d+)\s*試合")
_GAME_PAIR_RE = re.compile(rf"(\d{{1,2}})\s*(?:{_DASH_CLASS}|:)\s*(\d{{1,2}})")
_PARENS_RE = re.compile(r"[\uff08(]([^\uff09)]+)[\uff09)]")
_RUBBER_SCORE_RE = re.compile(
    rf"^(.+?)\s*(?<!\d)([0-4])\s*{_DASH_CLASS}\s*([0-4])(?!\d)\s*(.+?)$"
)
_KNOCKOUT_HEADING_RE = re.compile(
    r"^(?:[\u3010\[\uff08(]?\s*(?:男子|女子)?\s*(?:準決勝|決勝)"
    r"[\u3011\]\uff09)]?\s*)$"
)
_INJURY_RE = re.compile(r"負傷|ケガ|けが|怪我|途中棄権|\bINJ\b|\bRET\b", re.I)
_WALKOVER_RE = re.compile(r"棄権|不戦|欠場|\bW/?O\b|\bDNS\b", re.I)
_TRAILING_DEFAULT_TOKEN_RE = re.compile(
    r"(?:\s*(?:負傷(?:のため)?棄権|途中棄権|不戦勝|不戦敗|棄権|欠場"
    r"|\b(?:INJ|RET|W/?O|DNS)\b)\s*)+$",
    re.I,
)


def _detect_default_suffix(note: str) -> str | None:
    if _INJURY_RE.search(note):
        return "INJ"
    if _WALKOVER_RE.search(note):
        return "WO"
    return None


def _strip_spans(text: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return text
    ordered = sorted(spans, reverse=True)
    result = text
    for start, end in ordered:
        result = result[:start] + " " + result[end:]
    return result


def _parse_rubber_item(
    raw_text: str,
    *,
    event_key: str,
    tie_key: str,
    rubber_number: int,
    gender_category: str,
    round_code: str,
    round_label: str,
    round_number: int | None,
    team_a_name: str,
    team_b_name: str,
    is_first_to_8_games: bool,
    players_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    cleaned = unicodedata.normalize("NFKC", html.unescape(raw_text))
    cleaned = re.sub(r"→.*$", "", cleaned).strip()
    if not cleaned:
        return None

    games: list[dict[str, int]] = []
    result_suffix: str | None = None
    spans_to_strip: list[tuple[int, int]] = []

    # Inspect all parenthetical notes from right to left so combined game scores
    # and trailing retirement/injury notes (e.g. ``(11-8,9-11)(途中棄権)``) are
    # both parsed and cleanly removed without clobbering each other.
    for match in reversed(list(_PARENS_RE.finditer(cleaned))):
        inside = match.group(1).strip()
        suffix = _detect_default_suffix(inside)
        if suffix is not None:
            if result_suffix != "INJ":
                result_suffix = suffix
            spans_to_strip.append((match.start(), match.end()))
            continue
        pairs = _GAME_PAIR_RE.findall(inside)
        if pairs and not games:
            games = [
                {
                    "game_number": idx,
                    "p1_points": int(a),
                    "p2_points": int(b),
                }
                for idx, (a, b) in enumerate(pairs, start=1)
            ]
            spans_to_strip.append((match.start(), match.end()))

    core = _strip_spans(cleaned, spans_to_strip)
    if result_suffix is None:
        outside_suffix = _detect_default_suffix(core)
        if outside_suffix is not None:
            result_suffix = outside_suffix
            core = _TRAILING_DEFAULT_TOKEN_RE.sub("", core)

    if result_suffix is not None:
        games = []

    core = re.sub(r"\s+", " ", core).strip()
    score_match = _RUBBER_SCORE_RE.match(core)
    if score_match is None:
        return None

    p1_raw = score_match.group(1).strip()
    g1 = int(score_match.group(2))
    g2 = int(score_match.group(3))
    p2_raw = score_match.group(4).strip()

    p1_name, p1_partner, p1_ioc = split_doubles_side(p1_raw)
    p2_name, p2_partner, p2_ioc = split_doubles_side(p2_raw)
    if not p1_name or not p2_name:
        return None

    is_doubles = p1_partner is not None or p2_partner is not None
    discipline = "doubles" if is_doubles else "singles"

    p1_id = f"tkt:{event_key}:{gender_category}:{p1_name}"
    p2_id = f"tkt:{event_key}:{gender_category}:{p2_name}"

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
    match_format = "fixed_3_games" if is_first_to_8_games else "best_of_5"
    best_of = None if is_first_to_8_games else 5
    scheduled_games = 3 if is_first_to_8_games else None

    return {
        "source_match_id": f"{tie_key}:R{rubber_number}",
        "tie_key": tie_key,
        "is_team_rubber": True,
        "rubber_number": rubber_number,
        "discipline": discipline,
        "gender_category": gender_category,
        "round_code": round_code,
        "round_label": round_label,
        "round_number": round_number,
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
        "games": games,
    }


def _page_gender_from_title(soup: BeautifulSoup) -> str | None:
    title_tag = soup.find("title")
    title_text = title_tag.get_text(" ", strip=True) if title_tag else ""
    if _ERROR_TITLE_RE.search(title_text):
        raise ValueError(f"takkyu-topic error page returned: {title_text!r}")
    has_women = "女子" in title_text
    has_men = "男子" in title_text
    if has_women and not has_men:
        return "F"
    if has_men and not has_women:
        return "M"
    return None


def _knockout_round_from_heading(text: str) -> tuple[str, str] | None:
    """Return ``(round_code, round_label)`` only for short knockout headings."""
    compact = unicodedata.normalize("NFKC", text).strip()
    if len(compact) > 24 or compact.startswith(("・", "•")):
        return None
    if not _KNOCKOUT_HEADING_RE.match(compact):
        return None
    if "準決勝" in compact:
        return "SF", "Semifinal"
    if "決勝" in compact:
        return "F", "Final"
    return None


def parse_takkyu_topic_cttsl(
    pages: Sequence[str],
    *,
    event_key: str,
    gender_category: str,
    is_first_to_8_games: bool = False,
) -> dict[str, Any]:
    """Parse one or more ``takkyu-topic.com`` CTTSL HTML pages into one event."""
    if gender_category not in {"M", "F"}:
        raise ValueError(f"gender_category must be 'M' or 'F', got {gender_category!r}")
    if not pages:
        raise ValueError("parse_takkyu_topic_cttsl requires at least one HTML page")

    target_token = "女子" if gender_category == "F" else "男子"
    other_token = "男子" if gender_category == "F" else "女子"

    ties: list[dict[str, Any]] = []
    matches: list[dict[str, Any]] = []
    players_by_id: dict[str, dict[str, Any]] = {}
    seen_tie_keys: set[str] = set()

    for page_idx, raw_html in enumerate(pages, start=1):
        if not isinstance(raw_html, str) or not raw_html.strip():
            raise ValueError(f"empty takkyu-topic HTML at page[{page_idx}]")
        soup = BeautifulSoup(raw_html, "html.parser")
        page_gender = _page_gender_from_title(soup)
        content = soup.find("article") or soup.find("main") or soup.body or soup

        page_matches_before = len(matches)
        in_results_h2 = False
        gender_active = False
        round_code = "RR"
        round_label = "ROUND 1"
        round_number: int | None = 1
        current_tie: dict[str, Any] | None = None

        for node in content.find_all(["h2", "h3", "p", "ol"]):
            if node.name == "h2":
                txt = node.get_text(" ", strip=True)
                current_tie = None
                if "試合結果" not in txt:
                    in_results_h2 = False
                    gender_active = False
                    continue
                in_results_h2 = True
                if target_token in txt and other_token not in txt:
                    gender_active = True
                elif other_token in txt and target_token not in txt:
                    gender_active = False
                elif page_gender == gender_category:
                    gender_active = True
                else:
                    # Wait for h3 (男子 / 女子) inside combined results section.
                    gender_active = False
                continue

            if not in_results_h2:
                continue

            if node.name == "h3":
                txt = unicodedata.normalize("NFKC", node.get_text(" ", strip=True))
                current_tie = None
                if txt == other_token or (
                    other_token in txt and target_token not in txt
                ):
                    gender_active = False
                    continue
                if txt == target_token or (
                    target_token in txt and other_token not in txt
                ):
                    gender_active = True
                if not gender_active:
                    continue
                ko = _knockout_round_from_heading(txt)
                if ko is not None:
                    round_code, round_label = ko
                    round_number = None
                    continue
                rm = _ROUND_NUM_RE.search(txt)
                if rm is not None:
                    round_code = "RR"
                    round_number = int(rm.group(1))
                    round_label = f"ROUND {round_number}"
                continue

            if not gender_active:
                continue

            if node.name == "p":
                raw_p = unicodedata.normalize(
                    "NFKC", html.unescape(node.get_text(" ", strip=True))
                ).strip()
                ko = _knockout_round_from_heading(raw_p)
                if ko is not None:
                    round_code, round_label = ko
                    round_number = None
                    current_tie = None
                    continue

                tie_match = _TIE_LINE_RE.match(raw_p)
                if tie_match is None:
                    continue

                team_a_name, team_a_slug = normalize_club(tie_match.group(1))
                t1_score = int(tie_match.group(2))
                t2_score = int(tie_match.group(3))
                team_b_name, team_b_slug = normalize_club(tie_match.group(4))

                round_tag = (
                    f"RR-R{round_number:02d}"
                    if round_code == "RR" and round_number is not None
                    else round_code
                )
                base_tie_key = f"{event_key}:{round_tag}:{team_a_slug}_vs_{team_b_slug}"
                tie_key = base_tie_key
                suffix_n = 2
                while tie_key in seen_tie_keys:
                    tie_key = f"{base_tie_key}:G{suffix_n}"
                    suffix_n += 1
                seen_tie_keys.add(tie_key)

                current_tie = {
                    "tie_key": tie_key,
                    "stage_label": round_label,
                    "round_code": round_code,
                    "round_label": round_label,
                    "round_number": round_number,
                    "gender_category": gender_category,
                    "team_a_name": team_a_name,
                    "team_b_name": team_b_name,
                    "team_a_score": t1_score,
                    "team_b_score": t2_score,
                    "is_first_to_8_games": is_first_to_8_games,
                }
                ties.append(current_tie)
                continue

            if node.name == "ol" and current_tie is not None:
                items = node.find_all("li", recursive=False)
                for rubber_idx, li in enumerate(items, 1):
                    parsed_rubber = _parse_rubber_item(
                        li.get_text(" ", strip=True),
                        event_key=event_key,
                        tie_key=current_tie["tie_key"],
                        rubber_number=rubber_idx,
                        gender_category=gender_category,
                        round_code=current_tie["round_code"],
                        round_label=current_tie["round_label"],
                        round_number=current_tie["round_number"],
                        team_a_name=current_tie["team_a_name"],
                        team_b_name=current_tie["team_b_name"],
                        is_first_to_8_games=is_first_to_8_games,
                        players_by_id=players_by_id,
                    )
                    if parsed_rubber is not None:
                        matches.append(parsed_rubber)
                current_tie = None

        if len(matches) == page_matches_before:
            raise ValueError(
                f"takkyu-topic page[{page_idx}] for {event_key!r} yielded 0 matches"
            )

    matched_tie_keys = {m["tie_key"] for m in matches if m.get("tie_key")}
    ties = [t for t in ties if t["tie_key"] in matched_tie_keys]

    return {
        "upstream_source": "takkyu_topic",
        "parser_version": 1,
        "ties": ties,
        "matches": matches,
        "players": sorted(players_by_id.values(), key=lambda p: p["source_player_id"]),
        "linked_player_slugs": [],
    }
