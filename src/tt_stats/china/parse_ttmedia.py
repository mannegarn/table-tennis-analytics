"""Parser for ``tabletennis.media`` Chinese domestic tournament pages.

Supports all four HTML layouts verified live on ``tabletennis.media``:
1. ``div.tt-playoff`` bracket blocks (2026 All-China Men's Singles, Tier A).
2. ``div.tt-team-game`` structured team cards with ``.tt-set-row`` game scores
   (2026 CTTSL Men's Finals, Tier A).
3. ``<p>`` blocks using ``img[data-image-title="Set-*-W/L"]`` and optional
   ``Points-*-W/L`` icons (2025 CTTSL Finals Tier A; 2026 CTTSL 15-game Tier B).
4. ``<p>`` blocks using ``<br>``-separated club tie lines and rubber lines with
   optional inline ``(11-8, ...)`` game scores (2025 CTTSL Regular Season Tier A;
   2021-2024 CTTSL Tier B).
"""

from __future__ import annotations

import hashlib
import html
import re
from typing import Any

from bs4 import BeautifulSoup, Tag

from tt_stats.china.parse_ttmedia_player import (
    _ERROR_TITLE_RE,
    map_nationality_to_ioc,
)
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

_IMG_TAG_RE = re.compile(
    r'<img[^>]*data-image-title=["\']([^"\']+)["\'][^>]*/?>',
    re.I,
)
_PLAYER_LINK_RE = re.compile(
    r'<a[^>]*href=["\'](?:https?://(?:www\.)?tabletennis\.media)?/players/([a-z0-9-]+)/?["\'][^>]*>(.*?)</a>',
    re.I | re.S,
)
_SET_IMG_RE = re.compile(r"\[IMG:Set-(\d+)(?:-[A-Za-z]+)?\]")
_PTS_IMG_RE = re.compile(r"\[IMG:Points-(\d+)-([WL])\]")
_ANY_IMG_RE = re.compile(r"\[IMG:([^\]]+)\]")
_PLAYER_TOKEN_RE = re.compile(r"\{([a-z0-9-]+)\}")
_CLUB_LINE_RE = re.compile(r"^(\d+)\s*[\u2013\-]\s*(.+)$")
_RUBBER_SCORE_RE = re.compile(
    r"^(.*?)\s+[\u2013\-]\s+(.*?)\s+([0-4])[-\u2013]([0-4])(?:\s*\(([^)]+)\))?\s*$"
)
_GAME_PAIR_RE = re.compile(r"(\d{1,2})\s*[-\u2013:]\s*(\d{1,2})")
_ROUND_NUM_RE = re.compile(r"\bROUND\s+(\d+)\b", re.I)
_STAGE_HDR_RE = re.compile(
    r"\b(FINALS?|1/2\s+FINALS?|SEMI-?FINALS?|ROUND\s+\d+|ROUND ROBIN)\b",
    re.I,
)
_INLINE_DEFAULT_RE = re.compile(
    r"\(\s*(W/?O|WALKOVER|INJ|INJURY|RET|RETIRED|DNS|DSQ)\s*\)",
    re.I,
)

_DECORATIVE_IMAGES = frozenset(
    {
        "Playoff",
        "Gold Medal",
        "Silver Medal",
        "Bronze Medal",
        "Relegation",
        "Score-Empty",
        "BLANK",
        "No Change",
    }
)


def _slugify_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower().strip()).strip("-")
    if slug:
        return slug
    digest = hashlib.sha256(name.strip().encode("utf-8")).hexdigest()[:10]
    return f"id-{digest}"


def _make_player_id(
    name: str,
    slug: str | None,
    *,
    event_key: str,
    gender_category: str,
) -> str:
    if slug:
        return f"ttm:{slug}"
    return f"ttm_name:{event_key}:{gender_category}:{_slugify_name(name)}"


def _normalize_round(raw_label: str) -> tuple[str, int | None]:
    upper = " ".join(raw_label.upper().split())
    rm = _ROUND_NUM_RE.search(upper)
    if rm:
        return "RR", int(rm.group(1))
    if "ROUND ROBIN" in upper:
        return "RR", None
    if "1/2" in upper or "SEMI" in upper:
        return "SF", None
    if "1/4" in upper or "QUARTER" in upper:
        return "QF", None
    if "ROUND OF 16" in upper or "1/8" in upper:
        return "R16", None
    if "ROUND OF 32" in upper or "1/16" in upper:
        return "R32", None
    if "ROUND OF 64" in upper or "1/32" in upper:
        return "R64", None
    if "BRONZE" in upper or "3RD" in upper:
        return "BRONZE", None
    if "FINAL" in upper:
        return "F", None
    return "RR", None


def _tokenize_paragraph_lines(p_tag: Tag) -> list[str]:
    """Convert one ``<p>`` tag into ``<br>``-split tokenized text lines."""
    raw = str(p_tag)
    raw = _IMG_TAG_RE.sub(r" [IMG:\1] ", raw)

    def _replace_player_link(match: re.Match[str]) -> str:
        slug = match.group(1).lower()
        raw_inner = match.group(2)
        # Strip any [IMG:...] placeholders inside stray <a> wrappers around icons
        # (observed in 2026 CTTSL where <a href="/players/xue-fei/"> wrapped the
        # Playoff icon or whitespace after another player's name).
        inner_no_img = _ANY_IMG_RE.sub("", raw_inner)
        inner_text = BeautifulSoup(inner_no_img, "html.parser").get_text("", strip=True)
        imgs = re.findall(r"\[IMG:[^\]]+\]", raw_inner)
        img_prefix = (" " + " ".join(imgs) + " ") if imgs else " "
        if sum(1 for ch in inner_text if ch.isalpha()) < 2:
            # Keep any embedded [IMG:...] tokens, drop the stray player slug.
            return img_prefix
        return f"{img_prefix}{inner_text}{{{slug}}} "

    raw = _PLAYER_LINK_RE.sub(_replace_player_link, raw)
    parts = re.split(r"<br\s*/?>", raw, flags=re.I)
    lines: list[str] = []
    for part in parts:
        raw_text = BeautifulSoup(part, "html.parser").get_text(" ", strip=True)
        txt = html.unescape(raw_text)
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt:
            lines.append(txt)
    return lines


def _extract_side_from_tokens(
    segment: str,
) -> tuple[str, str | None, str | None, str | None]:
    """Extract ``(name, slug, partner_name, country_code)`` from one side."""
    # Extract country flag image titles before stripping [IMG:...].
    imgs = _ANY_IMG_RE.findall(segment)
    country_code: str | None = None
    for title in imgs:
        if title in _DECORATIVE_IMAGES or title.startswith(("Set-", "Points-")):
            continue
        mapped = map_nationality_to_ioc(title)
        if mapped:
            country_code = mapped
            break

    cleaned = _ANY_IMG_RE.sub(" ", segment)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if "/" in cleaned:
        parts = [p.strip() for p in cleaned.split("/", maxsplit=1)]
        p1_slug_m = _PLAYER_TOKEN_RE.search(parts[0])
        p1_name = _PLAYER_TOKEN_RE.sub("", parts[0]).strip(" ,;-")
        p2_name = _PLAYER_TOKEN_RE.sub("", parts[1]).strip(" ,;-")
        p1_slug = p1_slug_m.group(1) if p1_slug_m else None
        return p1_name, p1_slug, p2_name, country_code

    slug_m = _PLAYER_TOKEN_RE.search(cleaned)
    name = _PLAYER_TOKEN_RE.sub("", cleaned).strip(" ,;-")
    return name, (slug_m.group(1) if slug_m else None), None, country_code


def _extract_club_name(segment: str) -> str:
    cleaned = _ANY_IMG_RE.sub(" ", segment)
    cleaned = _PLAYER_TOKEN_RE.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip(" ,;-\u2013")


def _normalize_default_token(token: str) -> str | None:
    upper = token.strip().upper()
    if upper in {"WO", "W/O", "WALKOVER"}:
        return "WO"
    if upper in {"INJ", "INJURY"}:
        return "INJ"
    if upper in {"RET", "RETIRED"}:
        return "RET"
    if upper in {"DNS", "DSQ"}:
        return upper
    return None


def _parse_suffix(paren_text: str | None) -> tuple[list[dict[str, int]], str | None]:
    """Parse ``(11-8, 9-11, ...)`` or ``(INJ)`` / ``(WO)`` / ``(RET)``."""
    if not paren_text:
        return [], None
    direct = _normalize_default_token(paren_text)
    if direct is not None:
        return [], direct
    mixed_default = re.search(
        r"\b(W/O|WO|WALKOVER|INJURY|INJ|RETIRED|RET|DNS|DSQ)\b",
        paren_text,
        re.I,
    )
    if mixed_default:
        return [], _normalize_default_token(mixed_default.group(1))

    games: list[dict[str, int]] = []
    for a, b in _GAME_PAIR_RE.findall(paren_text):
        games.append(
            {
                "game_number": len(games) + 1,
                "p1_points": int(a),
                "p2_points": int(b),
            }
        )
    return games, None


def _strip_inline_default(text: str) -> tuple[str, str | None]:
    match = _INLINE_DEFAULT_RE.search(text)
    if not match:
        return text, None
    suffix = _normalize_default_token(match.group(1))
    cleaned = _INLINE_DEFAULT_RE.sub(" ", text)
    return re.sub(r"\s+", " ", cleaned).strip(), suffix


def _register_player(
    players_by_id: dict[str, dict[str, Any]],
    *,
    source_player_id: str,
    player_name: str,
    player_slug: str | None,
    gender_category: str,
    country_code: str | None,
    team_name: str | None,
) -> None:
    existing = players_by_id.get(source_player_id)
    if existing is None:
        players_by_id[source_player_id] = {
            "source_player_id": source_player_id,
            "player_name": player_name,
            "player_name_zh": None,
            "player_slug": player_slug,
            "gender_category": gender_category,
            "country_code": country_code,
            "team_name": team_name,
        }
    else:
        if existing["country_code"] is None and country_code is not None:
            existing["country_code"] = country_code
        if existing["team_name"] is None and team_name is not None:
            existing["team_name"] = team_name


def _parse_tt_playoff_blocks(
    content: Tag,
    *,
    event_key: str,
    gender_category: str,
    best_of: int,
    players_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Parse ``div.tt-playoff`` singles brackets (e.g. 2026 All-China Men's Singles)."""
    matches: list[dict[str, Any]] = []
    # Only read playoff blocks inside the SINGLES EVENT section (stop before DOUBLES).
    in_singles = False
    has_singles_header = any(
        "SINGLES EVENT" in el.get_text(" ", strip=True).upper()
        for el in content.find_all(["p", "h2", "h3"], recursive=False)
    )
    if not has_singles_header:
        in_singles = True

    round_match_counts: dict[str, int] = {}

    for child in content.children:
        if not isinstance(child, Tag):
            continue
        text_upper = child.get_text(" ", strip=True).upper()
        if child.name in {"p", "h2", "h3"}:
            if "SINGLES EVENT" in text_upper:
                in_singles = True
                continue
            if "DOUBLES EVENT" in text_upper or "TEAM EVENT" in text_upper:
                in_singles = False
                continue

        if not in_singles:
            continue
        raw_classes = child.get("class")
        classes = list(raw_classes) if isinstance(raw_classes, list) else []
        if "tt-playoff" not in classes:
            continue

        title_el = child.select_one(".playoff-title")
        round_label = (
            " ".join(title_el.get_text(" ", strip=True).split())
            if title_el
            else "PLAYOFF"
        )
        round_code, round_num = _normalize_round(round_label)

        for bracket in child.select("div.bracket"):
            entrants = bracket.select("div.entrant")
            if len(entrants) != 2:
                continue

            parsed_sides: list[
                tuple[str, str | None, str | None, int | None, list[int]]
            ] = []
            for ent in entrants:
                score_el = ent.select_one(".score")
                score_txt = score_el.get_text("", strip=True) if score_el else ""
                sets_won = (
                    int(score_txt)
                    if score_txt.isascii() and score_txt.isdigit()
                    else None
                )

                flag_el = ent.select_one("img.flag")
                flag_alt = str(flag_el.get("alt") or "") if flag_el else ""
                ioc = map_nationality_to_ioc(flag_alt)

                name_el = ent.select_one(".name")
                link_el = (
                    name_el.select_one("a[href*='/players/']") if name_el else None
                )
                slug: str | None = None
                if link_el:
                    href = str(link_el.get("href") or "")
                    sm = re.search(r"/players/([a-z0-9-]+)/?", href)
                    if sm:
                        slug = sm.group(1).lower()
                pname = (
                    " ".join(name_el.get_text(" ", strip=True).split())
                    if name_el
                    else ""
                )

                pts_el = ent.select_one(".set-scores")
                pts_txt = pts_el.get_text(" ", strip=True) if pts_el else ""
                pts = [int(x) for x in re.findall(r"\d+", pts_txt)]
                parsed_sides.append((pname, slug, ioc, sets_won, pts))

            side1, side2 = parsed_sides
            p1_name_raw, p1_slug, p1_ioc, s1, pts1 = side1
            p2_name_raw, p2_slug, p2_ioc, s2, pts2 = side2
            p1_name, sfx1 = _strip_inline_default(p1_name_raw)
            p2_name, sfx2 = _strip_inline_default(p2_name_raw)
            result_suffix = sfx1 or sfx2
            if not p1_name or not p2_name or "/" in p1_name or "/" in p2_name:
                continue
            if s1 is None or s2 is None:
                continue

            games: list[dict[str, int]] = []
            if result_suffix is None and pts1 and len(pts1) == len(pts2):
                for idx, (a, b) in enumerate(zip(pts1, pts2, strict=True), start=1):
                    games.append({"game_number": idx, "p1_points": a, "p2_points": b})

            p1_id = _make_player_id(
                p1_name, p1_slug, event_key=event_key, gender_category=gender_category
            )
            p2_id = _make_player_id(
                p2_name, p2_slug, event_key=event_key, gender_category=gender_category
            )
            _register_player(
                players_by_id,
                source_player_id=p1_id,
                player_name=p1_name,
                player_slug=p1_slug,
                gender_category=gender_category,
                country_code=p1_ioc,
                team_name=None,
            )
            _register_player(
                players_by_id,
                source_player_id=p2_id,
                player_name=p2_name,
                player_slug=p2_slug,
                gender_category=gender_category,
                country_code=p2_ioc,
                team_name=None,
            )

            seq = round_match_counts.get(round_code, 0) + 1
            round_match_counts[round_code] = seq
            inferred_best_of = (
                5
                if (
                    result_suffix is None
                    and max(s1, s2) == 3
                    and min(s1, s2) <= 2
                    and (round_code in {"R64", "R32"} or not games)
                )
                else best_of
            )
            overall_raw = (
                f"{s1}-{s2} {result_suffix}" if result_suffix else f"{s1}-{s2}"
            )
            match_id = f"{event_key}:{gender_category}:{round_code}:M{seq:02d}"
            matches.append(
                {
                    "source_match_id": match_id,
                    "tie_key": None,
                    "is_team_rubber": False,
                    "rubber_number": None,
                    "discipline": "singles",
                    "gender_category": gender_category,
                    "round_code": round_code,
                    "round_label": round_label,
                    "round_number": round_num,
                    "match_format": f"best_of_{inferred_best_of}",
                    "best_of": inferred_best_of,
                    "scheduled_games": None,
                    "p1_source_player_id": p1_id,
                    "p1_player_name": p1_name,
                    "p1_player_slug": p1_slug,
                    "p1_country_code": p1_ioc,
                    "p1_team_name": None,
                    "p2_source_player_id": p2_id,
                    "p2_player_name": p2_name,
                    "p2_player_slug": p2_slug,
                    "p2_country_code": p2_ioc,
                    "p2_team_name": None,
                    "p1_partner_name": None,
                    "p2_partner_name": None,
                    "games_won_p1": s1,
                    "games_won_p2": s2,
                    "overall_score_raw": overall_raw,
                    "result_suffix": result_suffix,
                    "games": games,
                }
            )
    return matches


def _extract_img_or_text_score(line: str) -> int | None:
    """Extract a tie/set score from ``[IMG:Set-N-W/L]`` or fallback ``N - ...``."""
    m_img = _SET_IMG_RE.search(line)
    if m_img:
        return int(m_img.group(1))
    plain = _ANY_IMG_RE.sub(" ", line).strip()
    m_txt = _CLUB_LINE_RE.match(plain)
    if m_txt:
        return int(m_txt.group(1))
    return None


_CLUB_CUE_RE = re.compile(
    r"\b(TTC|CLUB|TEAM|BANK|BASE|REAL ESTATE|LUNENG|WEIQIAO|MINGRUN|ZHONGXING|"
    r"SHANDONG|SHANGHAI|SHENZHEN|HUANGSHI|SHANTOU|SICHUAN|JIANGSU|GUANGDONG|"
    r"LESHAN|ANHUI|ZHEJIANG|FUJIAN|HEBEI|HUBEI|HUNAN|BEIJING|TIANJIN)\b",
    re.I,
)


def _has_club_or_tie_cue(line1: str, line2: str) -> bool:
    for line in (line1, line2):
        imgs = set(_ANY_IMG_RE.findall(line))
        if imgs & {
            "Playoff",
            "Gold Medal",
            "Silver Medal",
            "Bronze Medal",
            "Relegation",
        }:
            return True
        plain = _ANY_IMG_RE.sub(" ", line).strip()
        if _CLUB_LINE_RE.match(plain) or _CLUB_CUE_RE.search(plain):
            return True
    return False


def _is_tie_header_pair(
    line1: str,
    line2: str,
    *,
    is_first_to_8_games: bool,
    in_active_tie: bool = False,
) -> bool:
    """Return True when two consecutive lines are a club-vs-club tie header."""
    s1 = _extract_img_or_text_score(line1)
    s2 = _extract_img_or_text_score(line2)
    if s1 is None or s2 is None:
        return False
    # Never a tie header if Points-* images are present (those belong to rubbers).
    if _PTS_IMG_RE.search(line1) or _PTS_IMG_RE.search(line2):
        return False
    # Never a tie header if either side links to a player profile or has doubles '/'.
    if _PLAYER_TOKEN_RE.search(line1) or _PLAYER_TOKEN_RE.search(line2):
        return False
    if "/" in _ANY_IMG_RE.sub("", line1) or "/" in _ANY_IMG_RE.sub("", line2):
        return False

    if is_first_to_8_games:
        return max(s1, s2) == 8
    # Standard Olympic best-of-5 team tie: one club wins 3 rubbers, loser has 0..2.
    if not (max(s1, s2) == 3 and min(s1, s2) <= 2):
        return False
    # Inside an active best-of-5 tie, avoid mistaking an unlinked Tier B singles
    # rubber for a new club tie unless a club/tie cue is present.
    return not (in_active_tie and not _has_club_or_tie_cue(line1, line2))


def _parse_img_set_paragraph(
    p_tag: Tag,
    *,
    event_key: str,
    gender_category: str,
    is_first_to_8_games: bool,
    ties: list[dict[str, Any]],
    matches: list[dict[str, Any]],
    players_by_id: dict[str, dict[str, Any]],
    seen_tie_keys: set[str],
    state: dict[str, Any],
) -> None:
    """Parse a ``<p>`` block formatted with ``[IMG:Set-*-W/L]`` rows."""
    lines = _tokenize_paragraph_lines(p_tag)
    current_round_label = str(state["round_label"])
    current_round_code = str(state["round_code"])
    current_round_num: int | None = state["round_number"]
    current_tie_key: str | None = None
    current_team_a: str | None = None
    current_team_b: str | None = None
    expected_rubbers = 0
    rubber_num = 0

    idx = 0
    while idx < len(lines):
        line = lines[idx]
        next_line = lines[idx + 1] if idx + 1 < len(lines) else None
        is_header_pair = next_line is not None and _is_tie_header_pair(
            line,
            next_line,
            is_first_to_8_games=is_first_to_8_games,
            in_active_tie=current_tie_key is not None and rubber_num < expected_rubbers,
        )
        if not _SET_IMG_RE.search(line) and not is_header_pair:
            clean_hdr = _ANY_IMG_RE.sub(" ", line).strip()
            if _STAGE_HDR_RE.search(clean_hdr):
                current_round_label = clean_hdr
                current_round_code, current_round_num = _normalize_round(clean_hdr)
                state["round_label"] = current_round_label
                state["round_code"] = current_round_code
                state["round_number"] = current_round_num
            idx += 1
            continue

        if next_line is None:
            idx += 1
            continue
        if not _SET_IMG_RE.search(next_line) and not is_header_pair:
            idx += 1
            continue

        line1, line2 = line, next_line
        idx += 2

        if is_header_pair:
            s1 = _extract_img_or_text_score(line1)
            s2 = _extract_img_or_text_score(line2)
            if s1 is None or s2 is None:
                continue
            # Strip leading text score like "2 - " if line2 lacked a Set-* icon.
            clean1 = _CLUB_LINE_RE.sub(r"\2", _ANY_IMG_RE.sub(" ", line1).strip())
            clean2 = _CLUB_LINE_RE.sub(r"\2", _ANY_IMG_RE.sub(" ", line2).strip())
            team_a = _extract_club_name(clean1)
            team_b = _extract_club_name(clean2)
            base_key = (
                f"{event_key}:{current_round_code}"
                f"{f'-R{current_round_num:02d}' if current_round_num else ''}"
                f":{_slugify_name(team_a)}_vs_{_slugify_name(team_b)}"
            )
            tie_key = base_key
            suffix_n = 2
            while tie_key in seen_tie_keys:
                tie_key = f"{base_key}_{suffix_n}"
                suffix_n += 1
            seen_tie_keys.add(tie_key)

            current_tie_key = tie_key
            current_team_a = team_a
            current_team_b = team_b
            expected_rubbers = 0 if is_first_to_8_games else (s1 + s2)
            rubber_num = 0
            ties.append(
                {
                    "tie_key": tie_key,
                    "stage_label": current_round_label,
                    "round_code": current_round_code,
                    "round_label": current_round_label,
                    "round_number": current_round_num,
                    "gender_category": gender_category,
                    "team_a_name": team_a,
                    "team_b_name": team_b,
                    "team_a_score": s1,
                    "team_b_score": s2,
                    "is_first_to_8_games": is_first_to_8_games,
                }
            )
            continue

        if current_tie_key is None:
            continue

        m1 = _SET_IMG_RE.search(line1)
        m2 = _SET_IMG_RE.search(line2)
        if m1 is None or m2 is None:
            continue
        g1_won, g2_won = int(m1.group(1)), int(m2.group(1))

        line1_clean, sfx1 = _strip_inline_default(line1)
        line2_clean, sfx2 = _strip_inline_default(line2)
        result_suffix = sfx1 or sfx2

        pts1 = [int(p) for p, _ in _PTS_IMG_RE.findall(line1_clean)]
        pts2 = [int(p) for p, _ in _PTS_IMG_RE.findall(line2_clean)]
        games: list[dict[str, int]] = []
        if result_suffix is None and pts1 and len(pts1) == len(pts2):
            for gidx, (a, b) in enumerate(zip(pts1, pts2, strict=True), start=1):
                games.append({"game_number": gidx, "p1_points": a, "p2_points": b})

        p1_name, p1_slug, p1_partner, p1_ioc = _extract_side_from_tokens(line1_clean)
        p2_name, p2_slug, p2_partner, p2_ioc = _extract_side_from_tokens(line2_clean)
        if not p1_name or not p2_name:
            continue

        rubber_num += 1
        is_doubles = p1_partner is not None or p2_partner is not None
        discipline = "doubles" if is_doubles else "singles"

        p1_id = _make_player_id(
            p1_name, p1_slug, event_key=event_key, gender_category=gender_category
        )
        p2_id = _make_player_id(
            p2_name, p2_slug, event_key=event_key, gender_category=gender_category
        )
        if not is_doubles:
            _register_player(
                players_by_id,
                source_player_id=p1_id,
                player_name=p1_name,
                player_slug=p1_slug,
                gender_category=gender_category,
                country_code=p1_ioc,
                team_name=current_team_a,
            )
            _register_player(
                players_by_id,
                source_player_id=p2_id,
                player_name=p2_name,
                player_slug=p2_slug,
                gender_category=gender_category,
                country_code=p2_ioc,
                team_name=current_team_b,
            )

        overall_raw = (
            f"{g1_won}-{g2_won} {result_suffix}"
            if result_suffix
            else f"{g1_won}-{g2_won}"
        )
        matches.append(
            {
                "source_match_id": f"{current_tie_key}:R{rubber_num}",
                "tie_key": current_tie_key,
                "is_team_rubber": True,
                "rubber_number": rubber_num,
                "discipline": discipline,
                "gender_category": gender_category,
                "round_code": current_round_code,
                "round_label": current_round_label,
                "round_number": current_round_num,
                "match_format": "fixed_3_games" if is_first_to_8_games else "best_of_5",
                "best_of": None if is_first_to_8_games else 5,
                "scheduled_games": 3 if is_first_to_8_games else None,
                "p1_source_player_id": p1_id,
                "p1_player_name": p1_name,
                "p1_player_slug": p1_slug,
                "p1_country_code": p1_ioc,
                "p1_team_name": current_team_a,
                "p2_source_player_id": p2_id,
                "p2_player_name": p2_name,
                "p2_player_slug": p2_slug,
                "p2_country_code": p2_ioc,
                "p2_team_name": current_team_b,
                "p1_partner_name": p1_partner,
                "p2_partner_name": p2_partner,
                "games_won_p1": g1_won,
                "games_won_p2": g2_won,
                "overall_score_raw": overall_raw,
                "result_suffix": result_suffix,
                "games": games,
            }
        )


def _is_valid_inline_tie_pair(
    s1: int,
    team_a: str,
    s2: int,
    team_b: str,
    *,
    is_first_to_8_games: bool,
) -> bool:
    """Return True when two inline club lines have valid club names and tie scores."""
    if not (any(ch.isalpha() for ch in team_a) and any(ch.isalpha() for ch in team_b)):
        return False
    if is_first_to_8_games:
        return max(s1, s2) == 8 and min(s1, s2) <= 7
    return max(s1, s2) == 3 and min(s1, s2) <= 2


def _parse_inline_text_paragraph(
    p_tag: Tag,
    *,
    event_key: str,
    gender_category: str,
    is_first_to_8_games: bool,
    ties: list[dict[str, Any]],
    matches: list[dict[str, Any]],
    players_by_id: dict[str, dict[str, Any]],
    seen_tie_keys: set[str],
    state: dict[str, Any],
) -> None:
    """Parse classic ``<p>`` blocks (2021-2024 CTTSL Tier B and 2025 CTTSL Tier A)."""
    lines = _tokenize_paragraph_lines(p_tag)
    if not lines:
        return

    current_tie_key: str | None = None
    current_team_a: str | None = None
    current_team_b: str | None = None
    rubber_num = 0

    idx = 0
    while idx < len(lines):
        line = lines[idx]
        plain = _ANY_IMG_RE.sub(" ", line).strip()

        # Round/Stage header line (e.g. "ROUND 1", "SEMI-FINALS", "FINAL").
        if re.fullmatch(
            r"(?:ROUND\s+\d+|SEMI-?FINALS?|1/2\s+FINALS?|FINALS?|PLAY-?OFFS?)",
            plain,
            re.I,
        ):
            r_code, r_num = _normalize_round(plain)
            state["round_label"] = plain
            state["round_code"] = r_code
            state["round_number"] = r_num
            idx += 1
            continue

        # Club tie header: two consecutive lines starting with "<score> - <Club>".
        m1 = _CLUB_LINE_RE.match(plain)
        if m1 and idx + 1 < len(lines):
            next_plain = _ANY_IMG_RE.sub(" ", lines[idx + 1]).strip()
            m2 = _CLUB_LINE_RE.match(next_plain)
            if m2 and not _RUBBER_SCORE_RE.match(plain):
                s1, team_a = int(m1.group(1)), _extract_club_name(m1.group(2))
                s2, team_b = int(m2.group(1)), _extract_club_name(m2.group(2))
                if not _is_valid_inline_tie_pair(
                    s1,
                    team_a,
                    s2,
                    team_b,
                    is_first_to_8_games=is_first_to_8_games,
                ):
                    idx += 1
                    continue
                r_code = state["round_code"]
                r_num = state["round_number"]
                r_label = state["round_label"]
                base_key = (
                    f"{event_key}:{r_code}"
                    f"{f'-R{r_num:02d}' if r_num else ''}"
                    f":{_slugify_name(team_a)}_vs_{_slugify_name(team_b)}"
                )
                tie_key = base_key
                suffix_n = 2
                while tie_key in seen_tie_keys:
                    tie_key = f"{base_key}_{suffix_n}"
                    suffix_n += 1
                seen_tie_keys.add(tie_key)

                current_tie_key = tie_key
                current_team_a = team_a
                current_team_b = team_b
                rubber_num = 0
                ties.append(
                    {
                        "tie_key": tie_key,
                        "stage_label": r_label,
                        "round_code": r_code,
                        "round_label": r_label,
                        "round_number": r_num,
                        "gender_category": gender_category,
                        "team_a_name": team_a,
                        "team_b_name": team_b,
                        "team_a_score": s1,
                        "team_b_score": s2,
                        "is_first_to_8_games": False,
                    }
                )
                idx += 2
                continue

        # Rubber line: "Player 1 - Player 2 3-1 (11-8, 9-11, 11-7, 11-5)" or "... 3-1"
        rm = _RUBBER_SCORE_RE.match(line)
        if rm and current_tie_key is not None:
            left_raw, right_raw, s1_str, s2_str, paren_raw = rm.groups()
            g1_won, g2_won = int(s1_str), int(s2_str)
            games, result_suffix = _parse_suffix(paren_raw)

            p1_name, p1_slug, p1_partner, p1_ioc = _extract_side_from_tokens(left_raw)
            p2_name, p2_slug, p2_partner, p2_ioc = _extract_side_from_tokens(right_raw)
            if p1_name and p2_name:
                rubber_num += 1
                is_doubles = p1_partner is not None or p2_partner is not None
                discipline = "doubles" if is_doubles else "singles"
                p1_id = _make_player_id(
                    p1_name,
                    p1_slug,
                    event_key=event_key,
                    gender_category=gender_category,
                )
                p2_id = _make_player_id(
                    p2_name,
                    p2_slug,
                    event_key=event_key,
                    gender_category=gender_category,
                )

                if not is_doubles:
                    _register_player(
                        players_by_id,
                        source_player_id=p1_id,
                        player_name=p1_name,
                        player_slug=p1_slug,
                        gender_category=gender_category,
                        country_code=p1_ioc,
                        team_name=current_team_a,
                    )
                    _register_player(
                        players_by_id,
                        source_player_id=p2_id,
                        player_name=p2_name,
                        player_slug=p2_slug,
                        gender_category=gender_category,
                        country_code=p2_ioc,
                        team_name=current_team_b,
                    )

                overall_raw = (
                    f"{g1_won}-{g2_won} {result_suffix}"
                    if result_suffix
                    else f"{g1_won}-{g2_won}"
                )
                matches.append(
                    {
                        "source_match_id": f"{current_tie_key}:R{rubber_num}",
                        "tie_key": current_tie_key,
                        "is_team_rubber": True,
                        "rubber_number": rubber_num,
                        "discipline": discipline,
                        "gender_category": gender_category,
                        "round_code": state["round_code"],
                        "round_label": state["round_label"],
                        "round_number": state["round_number"],
                        "match_format": "best_of_5",
                        "best_of": 5,
                        "scheduled_games": None,
                        "p1_source_player_id": p1_id,
                        "p1_player_name": p1_name,
                        "p1_player_slug": p1_slug,
                        "p1_country_code": p1_ioc,
                        "p1_team_name": current_team_a,
                        "p2_source_player_id": p2_id,
                        "p2_player_name": p2_name,
                        "p2_player_slug": p2_slug,
                        "p2_country_code": p2_ioc,
                        "p2_team_name": current_team_b,
                        "p1_partner_name": p1_partner,
                        "p2_partner_name": p2_partner,
                        "games_won_p1": g1_won,
                        "games_won_p2": g2_won,
                        "overall_score_raw": overall_raw,
                        "result_suffix": result_suffix,
                        "games": games,
                    }
                )
        idx += 1


def _extract_tt_game_side(
    side_el: Tag | None,
) -> tuple[str, str | None, str | None]:
    """Extract ``(p1_name, p1_slug, partner_name)`` from one ``tt-team-game`` side."""
    if side_el is None:
        return "", None, None
    name_spans = side_el.select("span.tt-game-name")
    if not name_spans:
        return "", None, None

    names: list[str] = []
    slugs: list[str | None] = []
    for sp in name_spans:
        txt = " ".join(sp.get_text(" ", strip=True).split())
        if not txt:
            continue
        link = sp.select_one("a[href*='/players/']")
        slug: str | None = None
        if link is not None:
            href = str(link.get("href") or "")
            sm = re.search(r"/players/([a-z0-9]+(?:-[a-z0-9]+)*)/?$", href, re.I)
            if sm is not None:
                slug = sm.group(1).lower()
        names.append(txt)
        slugs.append(slug)

    if not names:
        return "", None, None
    if len(names) >= 2:
        return names[0], slugs[0], names[1]
    return names[0], slugs[0], None


def _parse_tt_team_game_div(
    card: Tag,
    *,
    event_key: str,
    gender_category: str,
    is_first_to_8_games: bool,
    ties: list[dict[str, Any]],
    matches: list[dict[str, Any]],
    players_by_id: dict[str, dict[str, Any]],
    seen_tie_keys: set[str],
    state: dict[str, Any],
) -> None:
    """Parse one ``div.tt-team-game`` card (e.g. 2026 CTTSL Finals, Tier A)."""
    team_row = card.select_one("div.tt-game-row.tt-teams")
    if team_row is None:
        return
    left_team_el = team_row.select_one(".tt-side-left .tt-game-name")
    right_team_el = team_row.select_one(".tt-side-right .tt-game-name")
    score_els = team_row.select("span.tt-game-score")
    if left_team_el is None or right_team_el is None or len(score_els) != 2:
        return
    s1_txt = score_els[0].get_text("", strip=True)
    s2_txt = score_els[1].get_text("", strip=True)
    if not (
        s1_txt.isascii() and s1_txt.isdigit() and s2_txt.isascii() and s2_txt.isdigit()
    ):
        return

    team_a = " ".join(left_team_el.get_text(" ", strip=True).split())
    team_b = " ".join(right_team_el.get_text(" ", strip=True).split())
    t_score_a, t_score_b = int(s1_txt), int(s2_txt)
    if not team_a or not team_b:
        return

    r_code = str(state["round_code"])
    r_label = str(state["round_label"])
    r_num: int | None = state["round_number"]
    base_key = (
        f"{event_key}:{r_code}"
        f"{f'-R{r_num:02d}' if r_num else ''}"
        f":{_slugify_name(team_a)}_vs_{_slugify_name(team_b)}"
    )
    tie_key = base_key
    suffix_n = 2
    while tie_key in seen_tie_keys:
        tie_key = f"{base_key}_{suffix_n}"
        suffix_n += 1

    children = [ch for ch in card.children if isinstance(ch, Tag)]
    rubber_num = 0
    tie_matches: list[dict[str, Any]] = []
    idx = 0
    while idx < len(children):
        child = children[idx]
        cls = set(child.get("class") or [])
        if "tt-player-row" not in cls:
            idx += 1
            continue

        set_row: Tag | None = None
        if idx + 1 < len(children) and "tt-set-row" in set(
            children[idx + 1].get("class") or []
        ):
            set_row = children[idx + 1]
            idx += 2
        else:
            idx += 1

        p1_raw, p1_slug, p1_partner = _extract_tt_game_side(
            child.select_one(".tt-side-left")
        )
        p2_raw, p2_slug, p2_partner = _extract_tt_game_side(
            child.select_one(".tt-side-right")
        )
        r_scores = child.select("span.tt-game-score")
        if not p1_raw or not p2_raw or len(r_scores) != 2:
            continue
        rs1_txt = r_scores[0].get_text("", strip=True)
        rs2_txt = r_scores[1].get_text("", strip=True)
        if not (
            rs1_txt.isascii()
            and rs1_txt.isdigit()
            and rs2_txt.isascii()
            and rs2_txt.isdigit()
        ):
            continue

        p1_name, sfx1 = _strip_inline_default(p1_raw)
        p2_name, sfx2 = _strip_inline_default(p2_raw)
        result_suffix = sfx1 or sfx2
        g1_won, g2_won = int(rs1_txt), int(rs2_txt)

        games: list[dict[str, int]] = []
        if result_suffix is None and set_row is not None:
            left_pts_el = set_row.select_one(".tt-set-left")
            right_pts_el = set_row.select_one(".tt-set-right")
            pts1 = (
                [
                    int(x)
                    for x in re.findall(
                        r"\d+", left_pts_el.get_text(" ", strip=True), re.ASCII
                    )
                ]
                if left_pts_el is not None
                else []
            )
            pts2 = (
                [
                    int(x)
                    for x in re.findall(
                        r"\d+", right_pts_el.get_text(" ", strip=True), re.ASCII
                    )
                ]
                if right_pts_el is not None
                else []
            )
            if pts1 and len(pts1) == len(pts2):
                for gidx, (a, b) in enumerate(zip(pts1, pts2, strict=True), start=1):
                    games.append({"game_number": gidx, "p1_points": a, "p2_points": b})

        rubber_num += 1
        is_doubles = (
            "tt-doubles-row" in cls or p1_partner is not None or p2_partner is not None
        )
        discipline = "doubles" if is_doubles else "singles"
        p1_id = _make_player_id(
            p1_name, p1_slug, event_key=event_key, gender_category=gender_category
        )
        p2_id = _make_player_id(
            p2_name, p2_slug, event_key=event_key, gender_category=gender_category
        )
        if not is_doubles:
            _register_player(
                players_by_id,
                source_player_id=p1_id,
                player_name=p1_name,
                player_slug=p1_slug,
                gender_category=gender_category,
                country_code=None,
                team_name=team_a,
            )
            _register_player(
                players_by_id,
                source_player_id=p2_id,
                player_name=p2_name,
                player_slug=p2_slug,
                gender_category=gender_category,
                country_code=None,
                team_name=team_b,
            )

        overall_raw = (
            f"{g1_won}-{g2_won} {result_suffix}"
            if result_suffix
            else f"{g1_won}-{g2_won}"
        )
        tie_matches.append(
            {
                "source_match_id": f"{tie_key}:R{rubber_num}",
                "tie_key": tie_key,
                "is_team_rubber": True,
                "rubber_number": rubber_num,
                "discipline": discipline,
                "gender_category": gender_category,
                "round_code": r_code,
                "round_label": r_label,
                "round_number": r_num,
                "match_format": "fixed_3_games" if is_first_to_8_games else "best_of_5",
                "best_of": None if is_first_to_8_games else 5,
                "scheduled_games": 3 if is_first_to_8_games else None,
                "p1_source_player_id": p1_id,
                "p1_player_name": p1_name,
                "p1_player_slug": p1_slug,
                "p1_country_code": None,
                "p1_team_name": team_a,
                "p2_source_player_id": p2_id,
                "p2_player_name": p2_name,
                "p2_player_slug": p2_slug,
                "p2_country_code": None,
                "p2_team_name": team_b,
                "p1_partner_name": p1_partner,
                "p2_partner_name": p2_partner,
                "games_won_p1": g1_won,
                "games_won_p2": g2_won,
                "overall_score_raw": overall_raw,
                "result_suffix": result_suffix,
                "games": games,
            }
        )

    if not tie_matches:
        return
    seen_tie_keys.add(tie_key)
    ties.append(
        {
            "tie_key": tie_key,
            "stage_label": r_label,
            "round_code": r_code,
            "round_label": r_label,
            "round_number": r_num,
            "gender_category": gender_category,
            "team_a_name": team_a,
            "team_b_name": team_b,
            "team_a_score": t_score_a,
            "team_b_score": t_score_b,
            "is_first_to_8_games": is_first_to_8_games,
        }
    )
    matches.extend(tie_matches)


def parse_ttmedia_event(
    html_text: str,
    *,
    event_key: str,
    competition_type: str,
    gender_category: str = "M",
    is_first_to_8_games: bool = False,
    singles_best_of: int = 7,
) -> dict[str, Any]:
    """Parse one ``tabletennis.media`` Chinese tournament page into normalized JSON.

    Args:
        html_text: Raw HTML returned by ``tabletennis.media/tournaments/<slug>/``.
        event_key: Stable event key (e.g. ``2025_cttsl_men``, ``2026_all_china_men``).
        competition_type: ``'cttsl'`` or ``'national_championships'``.
        gender_category: ``'M'`` or ``'F'``.
        is_first_to_8_games: ``True`` for 2026 CTTSL 15-game format.
        singles_best_of: Best-of format for individual brackets (default ``7``).
    """
    soup = BeautifulSoup(html_text, "html.parser")
    title_el = soup.select_one("h1.entry-title, h1, title")
    page_title = title_el.get_text(" ", strip=True) if title_el else None
    if page_title and _ERROR_TITLE_RE.search(page_title):
        raise ValueError(
            f"Error page title {page_title!r} on tabletennis.media page {event_key}"
        )
    content = soup.select_one(".entry-content")
    if content is None:
        raise ValueError(
            f"Missing .entry-content on tabletennis.media page {event_key}"
        )

    ties: list[dict[str, Any]] = []
    matches: list[dict[str, Any]] = []
    players_by_id: dict[str, dict[str, Any]] = {}
    seen_tie_keys: set[str] = set()

    if competition_type == "national_championships":
        matches.extend(
            _parse_tt_playoff_blocks(
                content,
                event_key=event_key,
                gender_category=gender_category,
                best_of=singles_best_of,
                players_by_id=players_by_id,
            )
        )
    else:
        state: dict[str, Any] = {
            "round_label": "ROUND 1",
            "round_code": "RR",
            "round_number": 1,
        }
        set_title_re = re.compile(r"^Set-")
        for node in content.find_all(["h2", "h3", "h4", "p", "div"]):
            if node.name == "div":
                raw_cls = node.get("class")
                cls_set = set(raw_cls) if isinstance(raw_cls, list) else set()
                if "tt-playoff" in cls_set:
                    title_el = node.select_one(".playoff-title")
                    hdr_txt = (
                        " ".join(title_el.get_text(" ", strip=True).split())
                        if title_el is not None
                        else ""
                    )
                    if hdr_txt and _STAGE_HDR_RE.search(hdr_txt):
                        r_code, r_num = _normalize_round(hdr_txt)
                        state["round_label"] = hdr_txt
                        state["round_code"] = r_code
                        state["round_number"] = r_num
                elif "tt-team-game" in cls_set:
                    _parse_tt_team_game_div(
                        node,
                        event_key=event_key,
                        gender_category=gender_category,
                        is_first_to_8_games=is_first_to_8_games,
                        ties=ties,
                        matches=matches,
                        players_by_id=players_by_id,
                        seen_tie_keys=seen_tie_keys,
                        state=state,
                    )
                continue
            if node.find_parent("div", class_="tt-team-game") is not None:
                continue
            if node.name in {"h2", "h3", "h4"}:
                hdr_txt = " ".join(node.get_text(" ", strip=True).split())
                if _STAGE_HDR_RE.search(hdr_txt):
                    r_code, r_num = _normalize_round(hdr_txt)
                    state["round_label"] = hdr_txt
                    state["round_code"] = r_code
                    state["round_number"] = r_num
                continue
            has_set_img = (
                node.find("img", attrs={"data-image-title": set_title_re}) is not None
            )
            if has_set_img:
                _parse_img_set_paragraph(
                    node,
                    event_key=event_key,
                    gender_category=gender_category,
                    is_first_to_8_games=is_first_to_8_games,
                    ties=ties,
                    matches=matches,
                    players_by_id=players_by_id,
                    seen_tie_keys=seen_tie_keys,
                    state=state,
                )
            else:
                _parse_inline_text_paragraph(
                    node,
                    event_key=event_key,
                    gender_category=gender_category,
                    is_first_to_8_games=is_first_to_8_games,
                    ties=ties,
                    matches=matches,
                    players_by_id=players_by_id,
                    seen_tie_keys=seen_tie_keys,
                    state=state,
                )

    # Drop any tie header that produced no rubbers (guards against standings
    # or W/L summary blocks being mistaken for empty club ties).
    matched_tie_keys = {m["tie_key"] for m in matches if m.get("tie_key")}
    ties = [t for t in ties if t["tie_key"] in matched_tie_keys]

    linked_slugs = sorted(
        {
            p["player_slug"]
            for p in players_by_id.values()
            if isinstance(p.get("player_slug"), str) and p["player_slug"]
        }
    )

    return {
        "upstream_source": "tabletennis_media",
        "parser_version": 1,
        "ties": ties,
        "matches": matches,
        "players": sorted(players_by_id.values(), key=lambda p: p["source_player_id"]),
        "linked_player_slugs": linked_slugs,
    }
