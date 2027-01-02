"""Parser for ``eleventabletennis.com`` Chinese domestic tournament pages.

Supports two verified static HTML layouts on ``eleventabletennis.com``:
1. Event match-card pages (``/events/<slug>``), e.g. 2026 All-China
   Championships Men's/Women's Team (``li.mc-row.done.mc-team`` +
   ``li.mc-rubs-wrap``) and Singles (``li.mc-row.done``).
2. China Super League Finals review pages (``/news/<slug>``), e.g. 2026
   Women's CTTSL Semi-Finals and Final (``section.scoreboard`` primary
   ``.sb-top``/``.sb-detail`` pairs and ``.sb-more`` secondary ties).

Every payload normalizes into the shared ``ingest_china.events_raw`` JSONB
contract. Corrupted upstream rubber wrappers whose ``data-g`` disagrees with
their parent tie or whose rubber wins contradict the tie score are rejected
cleanly rather than emitted with wrong gender or scores.
"""

from __future__ import annotations

import hashlib
import html
import re
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

_CHINA_TZ = ZoneInfo("Asia/Shanghai")
_ERROR_TITLE_RE = re.compile(
    r"\b(?:404|not found|page not found|access denied|just a moment|cloudflare)\b",
    re.I,
)
_DASH_CLASS = r"[-\u2010\u2013\u2212]"
_SCORE_PAIR_RE = re.compile(rf"^\s*(\d+)\s*{_DASH_CLASS}\s*(\d+)\s*$")
_ROUND_NUM_RE = re.compile(r"\bround\s+(\d+)\b", re.I)
_BARE_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_QF_RE = re.compile(r"\b(?:quarter[-\s]?finals?|1/4\s+finals?)\b", re.I)
_SF_RE = re.compile(r"\b(?:semi[-\s]?finals?|1/2\s+finals?)\b", re.I)
_R16_RE = re.compile(r"\b(?:last\s+16|round\s+of\s+16|1/8\s+finals?)\b", re.I)
_FINAL_RE = re.compile(r"\bfinals?\b", re.I)
_BYLINE_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+"
    r"(January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(20\d{2})\b",
    re.I,
)


def _slugify_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower().strip()).strip("-")
    if slug:
        return slug
    digest = hashlib.sha256(name.strip().encode("utf-8")).hexdigest()[:10]
    return f"id-{digest}"


def _clean_text(node: Tag | None) -> str:
    if node is None:
        return ""
    raw = html.unescape(node.get_text(" ", strip=True))
    return re.sub(r"\s+", " ", raw).strip()


def _extract_name_without_small(node: Tag | None) -> tuple[str, str | None]:
    """Return ``(player_or_pair_text, small_team_text)`` from a scoreboard cell."""
    if node is None:
        return "", None
    small = node.find("small")
    team_name = _clean_text(small) if small is not None else None
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, Tag) and child.name == "small":
            continue
        txt = child.get_text(" ", strip=True) if isinstance(child, Tag) else str(child)
        cleaned = re.sub(r"\s+", " ", html.unescape(txt)).strip()
        if cleaned:
            parts.append(cleaned)
    return " ".join(parts).strip(), (team_name or None)


def _split_side_name(raw_name: str) -> tuple[str, str | None]:
    """Split ``'Player A / Player B'`` into ``('Player A', 'Player B')``."""
    cleaned = re.sub(r"\s+", " ", raw_name).strip()
    if "/" not in cleaned:
        return cleaned, None
    left, right = cleaned.split("/", maxsplit=1)
    return left.strip(), right.strip() or None


def _make_eleven_player_id(
    name: str,
    *,
    event_key: str,
    gender_category: str,
) -> str:
    return f"elv:{event_key}:{gender_category}:{_slugify_name(name)}"


def _register_player(
    players_by_id: dict[str, dict[str, Any]],
    *,
    source_player_id: str,
    player_name: str,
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
            "player_slug": None,
            "gender_category": gender_category,
            "country_code": country_code,
            "team_name": team_name,
        }
    else:
        if existing["country_code"] is None and country_code is not None:
            existing["country_code"] = country_code
        if existing["team_name"] is None and team_name is not None:
            existing["team_name"] = team_name


def _validate_page_not_error(soup: BeautifulSoup, *, context: str) -> None:
    title_el = soup.select_one("title, h1")
    title_txt = _clean_text(title_el)
    if title_txt and _ERROR_TITLE_RE.search(title_txt):
        raise ValueError(
            f"Error page returned by eleventabletennis.com ({context}): {title_txt!r}"
        )


def _parse_iso_to_china_date(raw_dt: str) -> str | None:
    """Parse an ISO date or timestamp into a China (``Asia/Shanghai``) local date."""
    val = raw_dt.strip()
    if not val:
        return None
    if _BARE_DATE_RE.match(val):
        try:
            return date.fromisoformat(val).isoformat()
        except ValueError:
            return None
    try:
        parsed = datetime.fromisoformat(val)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(_CHINA_TZ).date().isoformat()
    return parsed.date().isoformat()


def _extract_iso_date_from_time(row: Tag) -> str | None:
    time_el = row.select_one("time[datetime]")
    if time_el is None:
        return None
    return _parse_iso_to_china_date(str(time_el.get("datetime") or ""))


def _extract_article_date(soup: BeautifulSoup) -> str | None:
    for meta in soup.select(
        'meta[property="article:published_time"], meta[name="date"], time[datetime]'
    ):
        val = str(meta.get("content") or meta.get("datetime") or "").strip()
        parsed = _parse_iso_to_china_date(val)
        if parsed is not None:
            return parsed
    main = soup.select_one("main, article") or soup.body
    if main is not None:
        snippet = main.get_text(" ", strip=True)[:1200]
        bm = _BYLINE_DATE_RE.search(snippet)
        if bm is not None:
            try:
                dt = datetime.strptime(
                    f"{bm.group(1)} {bm.group(2)} {bm.group(3)}",
                    "%d %B %Y",
                ).date()
                return dt.isoformat()
            except ValueError:
                pass
    return None


def _parse_event_round(
    label: str,
    *,
    is_team: bool,
) -> tuple[str, int | None, int]:
    """Map an Eleven CNC ``.mc-label`` to ``(round_code, round_number, best_of)``."""
    lower = label.lower()
    if "group" in lower:
        rm = _ROUND_NUM_RE.search(lower)
        return "GROUP", (int(rm.group(1)) if rm else None), 5
    if _QF_RE.search(lower):
        return "QF", None, (5 if is_team else 7)
    if _SF_RE.search(lower):
        return "SF", None, (5 if is_team else 7)
    if _R16_RE.search(lower):
        return "R16", None, (5 if is_team else 7)
    if "bronze" in lower or "third" in lower or "3rd" in lower:
        return "BRONZE", None, (5 if is_team else 7)
    if _FINAL_RE.search(lower):
        return "F", None, (5 if is_team else 7)
    if "last 32" in lower or "round of 32" in lower:
        return "R32", None, 5
    if "round 2" in lower or "last 64" in lower or "round of 64" in lower:
        return "R64", None, 5
    if "round 1" in lower or "last 128" in lower or "round of 128" in lower:
        return "R128", None, 5
    return ("GROUP" if is_team else "R64"), None, 5


def _parse_mc_sets(row: Tag) -> tuple[int, int] | None:
    vals = [_clean_text(b) for b in row.select(".mc-sets b")]
    if len(vals) != 2 or not all(v.isascii() and v.isdigit() for v in vals):
        return None
    return int(vals[0]), int(vals[1])


def _parse_mc_games(row: Tag, *, g1_won: int, g2_won: int) -> list[dict[str, int]]:
    games: list[dict[str, int]] = []
    for sp in row.select(".mc-games > span"):
        pts = [_clean_text(i_el) for i_el in sp.select("i")]
        if len(pts) != 2 or not all(p.isascii() and p.isdigit() for p in pts):
            return []
        games.append(
            {
                "game_number": len(games) + 1,
                "p1_points": int(pts[0]),
                "p2_points": int(pts[1]),
            }
        )
    if not games:
        return []
    derived_1 = sum(1 for g in games if g["p1_points"] > g["p2_points"])
    derived_2 = sum(1 for g in games if g["p2_points"] > g["p1_points"])
    if (derived_1, derived_2) != (g1_won, g2_won):
        raise ValueError(
            f"Eleven game scores {games!r} disagree with set score {g1_won}-{g2_won}"
        )
    return games


def _parse_chips_games(row: Tag, *, g1_won: int, g2_won: int) -> list[dict[str, int]]:
    games: list[dict[str, int]] = []
    for chip in row.select(".chips .chip"):
        m = _SCORE_PAIR_RE.match(_clean_text(chip))
        if m is None:
            return []
        games.append(
            {
                "game_number": len(games) + 1,
                "p1_points": int(m.group(1)),
                "p2_points": int(m.group(2)),
            }
        )
    if not games:
        return []
    derived_1 = sum(1 for g in games if g["p1_points"] > g["p2_points"])
    derived_2 = sum(1 for g in games if g["p2_points"] > g["p1_points"])
    if (derived_1, derived_2) != (g1_won, g2_won):
        raise ValueError(
            f"Eleven chip game scores {games!r} disagree with set score "
            f"{g1_won}-{g2_won}"
        )
    return games


def _allowed_genders(gender_scope: str) -> set[str]:
    if gender_scope == "M":
        return {"M"}
    if gender_scope == "F":
        return {"F"}
    if gender_scope == "BOTH":
        return {"M", "F"}
    raise ValueError(f"Invalid gender_scope: {gender_scope!r}")


def parse_eleven_event(
    html_text: str,
    *,
    event_key: str,
    mode: str,
    gender_scope: str = "BOTH",
    default_country_code: str | None = "CHN",
) -> dict[str, Any]:
    """Parse one ``eleventabletennis.com/events/<slug>`` page into normalized JSON.

    Args:
        html_text: Raw HTML from ``eleventabletennis.com/events/<slug>``.
        event_key: Stable ``ingest_china`` event key.
        mode: ``'singles'`` or ``'team'``.
        gender_scope: ``'M'``, ``'F'``, or ``'BOTH'``.
        default_country_code: Verified IOC country code for domestic entrants.
    """
    if not html_text or not html_text.strip():
        raise ValueError(f"Empty eleventabletennis.com HTML for {event_key!r}")
    if mode not in {"singles", "team"}:
        raise ValueError(
            f"parse_eleven_event expects mode 'singles' or 'team', got {mode!r}"
        )

    allowed = _allowed_genders(gender_scope)
    soup = BeautifulSoup(html_text, "html.parser")
    _validate_page_not_error(soup, context=event_key)

    ties: list[dict[str, Any]] = []
    matches: list[dict[str, Any]] = []
    players_by_id: dict[str, dict[str, Any]] = {}
    seen_tie_keys: set[str] = set()
    seen_match_keys: set[str] = set()

    elements = soup.select("li.mc-row, li.mc-rubs-wrap")
    idx = 0
    while idx < len(elements):
        el = elements[idx]
        raw_classes = el.get("class")
        classes = set(raw_classes) if isinstance(raw_classes, list) else set()
        if "mc-row" not in classes or "done" not in classes:
            idx += 1
            continue

        data_g = str(el.get("data-g") or "").strip().lower()
        is_team_row = "mc-team" in classes

        if mode == "singles":
            idx += 1
            if is_team_row or data_g not in {"m", "w"}:
                continue
            gender = "M" if data_g == "m" else "F"
            if gender not in allowed:
                continue

            sets = _parse_mc_sets(el)
            if sets is None:
                continue
            g1, g2 = sets
            if g1 == g2:
                continue
            names = [_clean_text(nm) for nm in el.select(".mc-p .nm")]
            if len(names) != 2 or not all(names):
                continue
            if "/" in names[0] or "/" in names[1]:
                continue

            round_label = _clean_text(el.select_one(".mc-label")) or "Singles"
            round_code, round_num, best_of = _parse_event_round(
                round_label, is_team=False
            )
            match_date = _extract_iso_date_from_time(el)
            games = _parse_mc_games(el, g1_won=g1, g2_won=g2)

            p1_id = _make_eleven_player_id(
                names[0], event_key=event_key, gender_category=gender
            )
            p2_id = _make_eleven_player_id(
                names[1], event_key=event_key, gender_category=gender
            )
            _register_player(
                players_by_id,
                source_player_id=p1_id,
                player_name=names[0],
                gender_category=gender,
                country_code=default_country_code,
                team_name=None,
            )
            _register_player(
                players_by_id,
                source_player_id=p2_id,
                player_name=names[1],
                gender_category=gender,
                country_code=default_country_code,
                team_name=None,
            )

            base_match_key = (
                f"{event_key}:{gender}:{round_code}"
                f":{_slugify_name(names[0])}_vs_{_slugify_name(names[1])}"
            )
            match_key = base_match_key
            m_suffix = 2
            while match_key in seen_match_keys:
                match_key = f"{base_match_key}_{m_suffix}"
                m_suffix += 1
            seen_match_keys.add(match_key)
            matches.append(
                {
                    "source_match_id": match_key,
                    "tie_key": None,
                    "is_team_rubber": False,
                    "rubber_number": None,
                    "discipline": "singles",
                    "gender_category": gender,
                    "round_code": round_code,
                    "round_label": round_label,
                    "round_number": round_num,
                    "match_date": match_date,
                    "match_format": f"best_of_{best_of}",
                    "best_of": best_of,
                    "scheduled_games": None,
                    "p1_source_player_id": p1_id,
                    "p1_player_name": names[0],
                    "p1_player_slug": None,
                    "p1_country_code": default_country_code,
                    "p1_team_name": None,
                    "p2_source_player_id": p2_id,
                    "p2_player_name": names[1],
                    "p2_player_slug": None,
                    "p2_country_code": default_country_code,
                    "p2_team_name": None,
                    "p1_partner_name": None,
                    "p2_partner_name": None,
                    "games_won_p1": g1,
                    "games_won_p2": g2,
                    "overall_score_raw": f"{g1}-{g2}",
                    "result_suffix": None,
                    "games": games,
                }
            )
            continue

        # Team mode: pair each li.mc-row.done.mc-team with its immediate
        # li.mc-rubs-wrap sibling (if present and gender-consistent).
        nxt = elements[idx + 1] if idx + 1 < len(elements) else None
        nxt_classes = (
            set(nxt.get("class") or [])
            if nxt is not None and isinstance(nxt.get("class"), list)
            else set()
        )
        wrap = nxt if (nxt is not None and "mc-rubs-wrap" in nxt_classes) else None
        idx += 2 if wrap is not None else 1

        if not is_team_row or data_g not in {"men-s-team", "women-s-team"}:
            continue
        gender = "M" if data_g == "men-s-team" else "F"
        if gender not in allowed:
            continue
        if wrap is None:
            continue

        wrap_g = str(wrap.get("data-g") or "").strip().lower()
        teams = [_clean_text(nm) for nm in el.select(".mc-p .nm")]
        tie_sets = _parse_mc_sets(el)
        if len(teams) != 2 or not all(teams) or tie_sets is None:
            continue
        team_a, team_b = teams
        t_score_a, t_score_b = tie_sets

        if wrap_g != data_g:
            logger.warning(
                "eleven_team_wrapper_gender_mismatch_skipped",
                extra={
                    "event_key": event_key,
                    "tie_data_g": data_g,
                    "wrap_data_g": wrap_g,
                    "team_a": team_a,
                    "team_b": team_b,
                },
            )
            continue

        summary_txt = _clean_text(wrap.select_one("summary"))
        is_partial = "known" in summary_txt.lower()
        rub_nodes = wrap.select("li.mc-rub")
        if not rub_nodes:
            continue

        round_label = _clean_text(el.select_one(".mc-label")) or "Team"
        round_code, round_num, best_of = _parse_event_round(round_label, is_team=True)
        tie_date = _extract_iso_date_from_time(el)

        parsed_rubs: list[dict[str, Any]] = []
        wins_a = 0
        wins_b = 0
        for r_idx, rub in enumerate(rub_nodes, start=1):
            r_sets = _parse_mc_sets(rub)
            if r_sets is None:
                continue
            rg1, rg2 = r_sets
            if rg1 == rg2:
                continue
            p_raw = [_clean_text(nm) for nm in rub.select(".mc-p .nm")]
            if len(p_raw) != 2 or not all(p_raw):
                continue

            p1_name, p1_partner = _split_side_name(p_raw[0])
            p2_name, p2_partner = _split_side_name(p_raw[1])
            if not p1_name or not p2_name:
                continue
            if rg1 > rg2:
                wins_a += 1
            else:
                wins_b += 1
            r_games = _parse_mc_games(rub, g1_won=rg1, g2_won=rg2)
            parsed_rubs.append(
                {
                    "rubber_number": r_idx,
                    "p1_name": p1_name,
                    "p1_partner": p1_partner,
                    "p2_name": p2_name,
                    "p2_partner": p2_partner,
                    "g1": rg1,
                    "g2": rg2,
                    "games": r_games,
                }
            )

        if not parsed_rubs:
            continue
        if wins_a > t_score_a or wins_b > t_score_b:
            logger.warning(
                "eleven_team_rubber_exceeds_tie_score_skipped",
                extra={
                    "event_key": event_key,
                    "team_a": team_a,
                    "team_b": team_b,
                    "tie_score": f"{t_score_a}-{t_score_b}",
                    "rubber_wins": f"{wins_a}-{wins_b}",
                },
            )
            continue
        if not is_partial and (wins_a, wins_b) != (t_score_a, t_score_b):
            logger.warning(
                "eleven_team_rubber_mismatch_tie_score_skipped",
                extra={
                    "event_key": event_key,
                    "team_a": team_a,
                    "team_b": team_b,
                    "tie_score": f"{t_score_a}-{t_score_b}",
                    "rubber_wins": f"{wins_a}-{wins_b}",
                },
            )
            continue

        round_tag = (
            f"{round_code}-R{round_num:02d}" if round_num is not None else round_code
        )
        base_tie_key = (
            f"{event_key}:{gender}:{round_tag}:"
            f"{_slugify_name(team_a)}_vs_{_slugify_name(team_b)}"
        )
        tie_key = base_tie_key
        suffix_n = 2
        while tie_key in seen_tie_keys:
            tie_key = f"{base_tie_key}_{suffix_n}"
            suffix_n += 1
        seen_tie_keys.add(tie_key)

        ties.append(
            {
                "tie_key": tie_key,
                "stage_label": round_label,
                "round_code": round_code,
                "round_label": round_label,
                "round_number": round_num,
                "tie_date": tie_date,
                "gender_category": gender,
                "team_a_name": team_a,
                "team_b_name": team_b,
                "team_a_score": t_score_a,
                "team_b_score": t_score_b,
                "is_first_to_8_games": False,
            }
        )

        for rub_data in parsed_rubs:
            is_doubles = (
                rub_data["p1_partner"] is not None or rub_data["p2_partner"] is not None
            )
            discipline = "doubles" if is_doubles else "singles"
            p1_id = _make_eleven_player_id(
                rub_data["p1_name"], event_key=event_key, gender_category=gender
            )
            p2_id = _make_eleven_player_id(
                rub_data["p2_name"], event_key=event_key, gender_category=gender
            )
            if not is_doubles:
                _register_player(
                    players_by_id,
                    source_player_id=p1_id,
                    player_name=rub_data["p1_name"],
                    gender_category=gender,
                    country_code=default_country_code,
                    team_name=team_a,
                )
                _register_player(
                    players_by_id,
                    source_player_id=p2_id,
                    player_name=rub_data["p2_name"],
                    gender_category=gender,
                    country_code=default_country_code,
                    team_name=team_b,
                )
            rg1 = rub_data["g1"]
            rg2 = rub_data["g2"]
            r_num = rub_data["rubber_number"]
            matches.append(
                {
                    "source_match_id": f"{tie_key}:R{r_num}",
                    "tie_key": tie_key,
                    "is_team_rubber": True,
                    "rubber_number": r_num,
                    "discipline": discipline,
                    "gender_category": gender,
                    "round_code": round_code,
                    "round_label": round_label,
                    "round_number": round_num,
                    "match_date": tie_date,
                    "match_format": f"best_of_{best_of}",
                    "best_of": best_of,
                    "scheduled_games": None,
                    "p1_source_player_id": p1_id,
                    "p1_player_name": rub_data["p1_name"],
                    "p1_player_slug": None,
                    "p1_country_code": default_country_code,
                    "p1_team_name": team_a,
                    "p2_source_player_id": p2_id,
                    "p2_player_name": rub_data["p2_name"],
                    "p2_player_slug": None,
                    "p2_country_code": default_country_code,
                    "p2_team_name": team_b,
                    "p1_partner_name": rub_data["p1_partner"],
                    "p2_partner_name": rub_data["p2_partner"],
                    "games_won_p1": rg1,
                    "games_won_p2": rg2,
                    "overall_score_raw": f"{rg1}-{rg2}",
                    "result_suffix": None,
                    "games": rub_data["games"],
                }
            )

    return {
        "upstream_source": "eleven",
        "parser_version": 1,
        "ties": ties,
        "matches": matches,
        "players": sorted(players_by_id.values(), key=lambda p: p["source_player_id"]),
        "linked_player_slugs": [],
    }


def _classify_scoreboard_meta(meta_text: str) -> tuple[str | None, str | None, str]:
    """Extract ``(gender, round_code, round_label)`` from scoreboard metadata."""
    lower = meta_text.lower()
    gender: str | None = None
    if "women" in lower:
        gender = "F"
    elif "men" in lower:
        gender = "M"

    round_code: str | None = None
    round_label = meta_text.strip() or "Finals"
    if _SF_RE.search(lower):
        round_code = "SF"
        round_label = "Semifinal"
    elif _QF_RE.search(lower):
        round_code = "QF"
        round_label = "Quarterfinal"
    elif "bronze" in lower or "3rd" in lower:
        round_code = "BRONZE"
        round_label = "Bronze"
    elif _FINAL_RE.search(lower):
        round_code = "F"
        round_label = "Final"
    return gender, round_code, round_label


def _append_scoreboard_tie(
    *,
    event_key: str,
    gender: str,
    round_code: str,
    round_label: str,
    tie_date: str | None,
    team_a: str,
    team_b: str,
    t_score_a: int,
    t_score_b: int,
    rub_container: Tag,
    is_first_to_8_games: bool,
    default_country_code: str | None,
    ties: list[dict[str, Any]],
    matches: list[dict[str, Any]],
    players_by_id: dict[str, dict[str, Any]],
    seen_tie_keys: set[str],
) -> None:
    rub_rows = rub_container.select(".sb-row")
    parsed_rubs: list[dict[str, Any]] = []
    sum_g1 = 0
    sum_g2 = 0
    wins_a = 0
    wins_b = 0
    team_a_slug = _slugify_name(team_a)
    team_b_slug = _slugify_name(team_b)
    for r_idx, row in enumerate(rub_rows, start=1):
        sc_m = _SCORE_PAIR_RE.match(_clean_text(row.select_one(".sb-row-score")))
        if sc_m is None:
            continue
        rg1, rg2 = int(sc_m.group(1)), int(sc_m.group(2))
        if rg1 == 0 and rg2 == 0:
            continue
        if not is_first_to_8_games and rg1 == rg2:
            continue
        p1_raw, p1_team = _extract_name_without_small(row.select_one(".sb-row-a"))
        p2_raw, p2_team = _extract_name_without_small(row.select_one(".sb-row-b"))
        p1_name, p1_partner = _split_side_name(p1_raw)
        p2_name, p2_partner = _split_side_name(p2_raw)
        if not p1_name or not p2_name:
            continue
        if (
            p1_team
            and p2_team
            and team_a_slug != team_b_slug
            and _slugify_name(p1_team) == team_b_slug
            and _slugify_name(p2_team) == team_a_slug
        ):
            raise ValueError(
                f"Eleven CTTSL rubber {r_idx} side teams ({p1_team} vs {p2_team}) "
                f"are inverted relative to tie ({team_a} vs {team_b})"
            )
        r_games = _parse_chips_games(row, g1_won=rg1, g2_won=rg2)
        sum_g1 += rg1
        sum_g2 += rg2
        if rg1 > rg2:
            wins_a += 1
        elif rg2 > rg1:
            wins_b += 1
        parsed_rubs.append(
            {
                "rubber_number": r_idx,
                "p1_name": p1_name,
                "p1_partner": p1_partner,
                "p1_team": p1_team or team_a,
                "p2_name": p2_name,
                "p2_partner": p2_partner,
                "p2_team": p2_team or team_b,
                "g1": rg1,
                "g2": rg2,
                "games": r_games,
            }
        )

    if not parsed_rubs:
        return
    if is_first_to_8_games:
        if (sum_g1, sum_g2) != (t_score_a, t_score_b):
            raise ValueError(
                f"Eleven CTTSL tie {team_a} vs {team_b} game sums ({sum_g1}-{sum_g2}) "
                f"do not equal tie score ({t_score_a}-{t_score_b})"
            )
    elif wins_a > t_score_a or wins_b > t_score_b:
        raise ValueError(
            f"Eleven CTTSL tie {team_a} vs {team_b} rubber wins ({wins_a}-{wins_b}) "
            f"exceed tie score ({t_score_a}-{t_score_b})"
        )

    base_tie_key = f"{event_key}:{gender}:{round_code}:{team_a_slug}_vs_{team_b_slug}"
    tie_key = base_tie_key
    suffix_n = 2
    while tie_key in seen_tie_keys:
        tie_key = f"{base_tie_key}_{suffix_n}"
        suffix_n += 1
    seen_tie_keys.add(tie_key)

    ties.append(
        {
            "tie_key": tie_key,
            "stage_label": round_label,
            "round_code": round_code,
            "round_label": round_label,
            "round_number": None,
            "tie_date": tie_date,
            "gender_category": gender,
            "team_a_name": team_a,
            "team_b_name": team_b,
            "team_a_score": t_score_a,
            "team_b_score": t_score_b,
            "is_first_to_8_games": is_first_to_8_games,
        }
    )

    match_format = "fixed_3_games" if is_first_to_8_games else "best_of_5"
    best_of = None if is_first_to_8_games else 5
    scheduled_games = 3 if is_first_to_8_games else None

    for rub_data in parsed_rubs:
        is_doubles = (
            rub_data["p1_partner"] is not None or rub_data["p2_partner"] is not None
        )
        discipline = "doubles" if is_doubles else "singles"
        p1_id = _make_eleven_player_id(
            rub_data["p1_name"], event_key=event_key, gender_category=gender
        )
        p2_id = _make_eleven_player_id(
            rub_data["p2_name"], event_key=event_key, gender_category=gender
        )
        if not is_doubles:
            _register_player(
                players_by_id,
                source_player_id=p1_id,
                player_name=rub_data["p1_name"],
                gender_category=gender,
                country_code=default_country_code,
                team_name=rub_data["p1_team"],
            )
            _register_player(
                players_by_id,
                source_player_id=p2_id,
                player_name=rub_data["p2_name"],
                gender_category=gender,
                country_code=default_country_code,
                team_name=rub_data["p2_team"],
            )
        rg1 = rub_data["g1"]
        rg2 = rub_data["g2"]
        r_num = rub_data["rubber_number"]
        matches.append(
            {
                "source_match_id": f"{tie_key}:R{r_num}",
                "tie_key": tie_key,
                "is_team_rubber": True,
                "rubber_number": r_num,
                "discipline": discipline,
                "gender_category": gender,
                "round_code": round_code,
                "round_label": round_label,
                "round_number": None,
                "match_date": tie_date,
                "match_format": match_format,
                "best_of": best_of,
                "scheduled_games": scheduled_games,
                "p1_source_player_id": p1_id,
                "p1_player_name": rub_data["p1_name"],
                "p1_player_slug": None,
                "p1_country_code": default_country_code,
                "p1_team_name": rub_data["p1_team"],
                "p2_source_player_id": p2_id,
                "p2_player_name": rub_data["p2_name"],
                "p2_player_slug": None,
                "p2_country_code": default_country_code,
                "p2_team_name": rub_data["p2_team"],
                "p1_partner_name": rub_data["p1_partner"],
                "p2_partner_name": rub_data["p2_partner"],
                "games_won_p1": rg1,
                "games_won_p2": rg2,
                "overall_score_raw": f"{rg1}-{rg2}",
                "result_suffix": None,
                "games": rub_data["games"],
            }
        )


def parse_eleven_cttsl_finals(
    pages: Sequence[str],
    *,
    event_key: str,
    gender_scope: str,
    is_first_to_8_games: bool = True,
    default_country_code: str | None = None,
) -> dict[str, Any]:
    """Parse one or more ``eleventabletennis.com/news/<slug>`` CTTSL Finals pages."""
    if not pages:
        raise ValueError("parse_eleven_cttsl_finals requires at least one HTML page")
    allowed = _allowed_genders(gender_scope)

    ties: list[dict[str, Any]] = []
    matches: list[dict[str, Any]] = []
    players_by_id: dict[str, dict[str, Any]] = {}
    seen_tie_keys: set[str] = set()

    for page_idx, html_text in enumerate(pages):
        if not html_text or not html_text.strip():
            raise ValueError(
                f"Empty eleventabletennis.com HTML at page[{page_idx}] "
                f"for {event_key!r}"
            )
        soup = BeautifulSoup(html_text, "html.parser")
        _validate_page_not_error(soup, context=f"{event_key}[{page_idx}]")
        article_date = _extract_article_date(soup)

        for sb in soup.select("section.scoreboard"):
            # 1. Primary ties inside .sb-heads: pairs of (.sb-top.hN, .sb-detail.hN).
            heads = sb.select_one(".sb-heads")
            if heads is not None:
                children = [ch for ch in heads.children if isinstance(ch, Tag)]
                ci = 0
                while ci < len(children):
                    top = children[ci]
                    top_cls = set(top.get("class") or [])
                    if "sb-top" not in top_cls:
                        ci += 1
                        continue
                    detail = children[ci + 1] if ci + 1 < len(children) else None
                    det_cls = (
                        set(detail.get("class") or []) if detail is not None else set()
                    )
                    ci += 2 if "sb-detail" in det_cls else 1
                    if detail is None or "sb-detail" not in det_cls:
                        continue
                    rub_box = detail.select_one(".sb-rubbers")
                    if rub_box is None:
                        continue

                    meta_txt = _clean_text(top.select_one(".sb-meta"))
                    gender, round_code, round_label = _classify_scoreboard_meta(
                        meta_txt
                    )
                    if gender is None or gender not in allowed or round_code is None:
                        continue

                    team_a = _clean_text(top.select_one(".sb-side.left .sb-name"))
                    team_b = _clean_text(top.select_one(".sb-side.right .sb-name"))
                    score_bs = [_clean_text(b) for b in top.select(".sb-score b")]
                    if (
                        not team_a
                        or not team_b
                        or len(score_bs) != 2
                        or not all(x.isascii() and x.isdigit() for x in score_bs)
                    ):
                        continue

                    _append_scoreboard_tie(
                        event_key=event_key,
                        gender=gender,
                        round_code=round_code,
                        round_label=round_label,
                        tie_date=article_date,
                        team_a=team_a,
                        team_b=team_b,
                        t_score_a=int(score_bs[0]),
                        t_score_b=int(score_bs[1]),
                        rub_container=rub_box,
                        is_first_to_8_games=is_first_to_8_games,
                        default_country_code=default_country_code,
                        ties=ties,
                        matches=matches,
                        players_by_id=players_by_id,
                        seen_tie_keys=seen_tie_keys,
                    )

            # 2. Secondary ties inside .sb-more: (.sb-row followed by .sb-rubbers).
            more = sb.select_one(".sb-more")
            if more is not None:
                m_children = [ch for ch in more.children if isinstance(ch, Tag)]
                mi = 0
                while mi < len(m_children):
                    hdr = m_children[mi]
                    hdr_cls = set(hdr.get("class") or [])
                    if "sb-row" not in hdr_cls:
                        mi += 1
                        continue
                    rub_box = m_children[mi + 1] if mi + 1 < len(m_children) else None
                    rub_cls = (
                        set(rub_box.get("class") or [])
                        if rub_box is not None
                        else set()
                    )
                    mi += 2 if "sb-rubbers" in rub_cls else 1
                    if rub_box is None or "sb-rubbers" not in rub_cls:
                        continue

                    meta_txt = _clean_text(hdr.select_one(".sb-row-label"))
                    gender, round_code, round_label = _classify_scoreboard_meta(
                        meta_txt
                    )
                    if gender is None or gender not in allowed or round_code is None:
                        continue

                    team_a, _ = _extract_name_without_small(hdr.select_one(".sb-row-a"))
                    team_b, _ = _extract_name_without_small(hdr.select_one(".sb-row-b"))
                    sc_m = _SCORE_PAIR_RE.match(
                        _clean_text(hdr.select_one(".sb-row-score"))
                    )
                    if not team_a or not team_b or sc_m is None:
                        continue

                    _append_scoreboard_tie(
                        event_key=event_key,
                        gender=gender,
                        round_code=round_code,
                        round_label=round_label,
                        tie_date=article_date,
                        team_a=team_a,
                        team_b=team_b,
                        t_score_a=int(sc_m.group(1)),
                        t_score_b=int(sc_m.group(2)),
                        rub_container=rub_box,
                        is_first_to_8_games=is_first_to_8_games,
                        default_country_code=default_country_code,
                        ties=ties,
                        matches=matches,
                        players_by_id=players_by_id,
                        seen_tie_keys=seen_tie_keys,
                    )

    return {
        "upstream_source": "eleven",
        "parser_version": 1,
        "ties": ties,
        "matches": matches,
        "players": sorted(players_by_id.values(), key=lambda p: p["source_player_id"]),
        "linked_player_slugs": [],
    }
