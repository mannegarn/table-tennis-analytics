"""HTML parsers and signed-score helpers for USA Omnipong (``www.omnipong.com``)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.usa_routes import (
    KNOWN_USA_TOURNAMENTS,
    MIN_USA_YEAR,
    UsaCategory,
    UsaEventFamily,
    validate_usa_category,
    validate_usa_event_id,
    validate_usa_stage_id,
    validate_usa_tournament_id,
    validate_usa_year,
)

# IIS / classic ASP / proxy error page patterns that can occasionally arrive
# inside an HTTP 200 shell.
_ERROR_HTML_RE = re.compile(
    r"(?:500\s*-\s*internal\s+server\s+error"
    r"|404\s*-\s*file\s+or\s+directory\s+not\s+found"
    r"|server\s+error\s+in\s+['\"/]"
    r"|microsoft\s+vbscript\s+runtime\s+error"
    r"|microsoft\s+ole\s+db\s+provider"
    r"|adodb\."
    r"|access\s+denied"
    r"|service\s+unavailable)",
    re.IGNORECASE | re.ASCII,
)

_WHITESPACE_RE = re.compile(r"\s+")
_FOUR_DIGIT_YEAR_RE = re.compile(r"\b(20[0-9]{2})\b", re.ASCII)
_OPEN_WINDOW_RE = re.compile(
    r"open_window\(\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE | re.ASCII,
)
_DATE_TOKEN_RE = re.compile(
    r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{2,4})",
    re.ASCII,
)
_CITY_STATE_RE = re.compile(r"^(.+?),\s*([A-Z]{2})$", re.ASCII)
_ASCII_INT_RE = re.compile(r"^[0-9]{1,9}$", re.ASCII)
_SIGNED_TOKEN_RE = re.compile(r"^([+-])?([0-9]{1,3})$", re.ASCII)
_RATINGS_PAIR_RE = re.compile(
    r"^\s*([0-9]{1,5})\s*/\s*([0-9]{1,5})\s*$",
    re.ASCII,
)
_RR_GROUP_HEADER_RE = re.compile(
    r"Group\s*-\s*([0-9]{1,4})",
    re.IGNORECASE | re.ASCII,
)
_RR_TABLE_RE = re.compile(
    r"Table\s*-\s*([0-9A-Za-z_-]{1,12})",
    re.IGNORECASE | re.ASCII,
)
_RR_TIME_RE = re.compile(
    r"\b([0-9]{1,2}:[0-9]{2}\s*[AP]M?)\b",
    re.IGNORECASE | re.ASCII,
)
_RR_PLAYER_ROW_RE = re.compile(
    r"^([A-Z]):\s*(.+?)(?:\s*\(([0-9]{1,5})\))?$",
    re.ASCII,
)
_KO_MATCH_LABEL_RE = re.compile(
    r"^(?:Match|Quarter|Semi|Final|Bronze|Playoff)\s*-\s*([0-9]{1,4})$",
    re.IGNORECASE | re.ASCII,
)
_KO_SEED_PREFIX_RE = re.compile(r"^\[\s*([0-9]{1,4})\s*\]\s*", re.ASCII)
_KO_RATING_SUFFIX_RE = re.compile(r"\s*\(([0-9]{1,5})\)\s*$", re.ASCII)
_STAGE_NUMBER_RE = re.compile(r"stage\s*([0-9]{1,2})", re.IGNORECASE | re.ASCII)

# Strict title filters for discovering 2027+ US National Championships and US Open.
_EXCLUDED_TOURNEY_TITLE_RE = re.compile(
    r"\b(?:"
    r"ranking|junior|juniors|youth|team|teams|para|wheelchair|trials|trial|"
    r"regional|regionals|state|collegiate|college|hardbat|hard\s+bat|sandpaper|"
    r"veteran|veterans|all-?stars?|giant\s+rr|giant\s+round\s+robin|charity|"
    r"butterfly\s+open|feeder|contender|pan\s+american|pan\s+am"
    r")\b",
    re.IGNORECASE | re.ASCII,
)
_US_NATIONALS_TITLE_RE = re.compile(
    r"\bu\.?\s*s\.?\s+national(?:s|\s+table\s+tennis)?\s+championships?\b",
    re.IGNORECASE | re.ASCII,
)
_US_OPEN_TITLE_RE = re.compile(
    r"\bu\.?\s*s\.?\s+open(?:\s+table\s+tennis)?\s+championships?\b",
    re.IGNORECASE | re.ASCII,
)

# Senior singles event selectors on t=103 summary pages (sponsors may appear as
# either prefixes like "Hsing Family Men's Singles" or suffixes).
_SENIOR_MS_RE = re.compile(r"\bmen'?s\s+singles\b", re.IGNORECASE | re.ASCII)
_SENIOR_WS_RE = re.compile(r"\bwomen'?s\s+singles\b", re.IGNORECASE | re.ASCII)
_EXCLUDED_EVENT_LABEL_RE = re.compile(
    r"(?:\b(?:"
    r"doubles?|mixed|hardbat|sandpaper|para|wheelchair|standing|junior|boys?|girls?|"
    r"cadet|mini|under|over|consolation|giant|rating|parkinson|generational|"
    r"veterans?|masters?|class\s*[0-9]+|team|u[0-9]{2,4}"
    r")\b|[0-9]{2}\s*\+|[0-9]{2}\s*&)",
    re.IGNORECASE | re.ASCII,
)

_KO_ROUND_MAP: tuple[tuple[re.Pattern[str], tuple[str, str, int]], ...] = (
    (
        re.compile(r"round\s+of\s+256\b", re.IGNORECASE | re.ASCII),
        ("R256", "Round of 256", 25),
    ),
    (
        re.compile(r"round\s+of\s+128\b", re.IGNORECASE | re.ASCII),
        ("R128", "Round of 128", 30),
    ),
    (
        re.compile(r"round\s+of\s+64\b", re.IGNORECASE | re.ASCII),
        ("R64", "Round of 64", 40),
    ),
    (
        re.compile(r"round\s+of\s+32\b", re.IGNORECASE | re.ASCII),
        ("R32", "Round of 32", 50),
    ),
    (
        re.compile(r"round\s+of\s+16\b", re.IGNORECASE | re.ASCII),
        ("R16", "Round of 16", 60),
    ),
    (
        re.compile(r"quarter[\s-]*finals?\b", re.IGNORECASE | re.ASCII),
        ("QF", "Quarterfinal", 70),
    ),
    (
        re.compile(r"semi[\s-]*finals?\b", re.IGNORECASE | re.ASCII),
        ("SF", "Semifinal", 80),
    ),
    (
        re.compile(r"(?:3rd|third|bronze)", re.IGNORECASE | re.ASCII),
        ("BRONZE", "Bronze Medal Match", 85),
    ),
    (
        re.compile(r"^finals?$", re.IGNORECASE | re.ASCII),
        ("F", "Final", 90),
    ),
)

_US_STATE_CODES = frozenset(
    {
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "DC",
    }
)


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    return _WHITESPACE_RE.sub(" ", raw.replace("\xa0", " ")).strip()


def check_omnipong_html_errors(html: str) -> None:
    """Raise :class:`ApiPayloadError` when an Omnipong HTML reply is an error shell."""
    if not isinstance(html, str) or not html.strip():
        raise ApiPayloadError("Empty Omnipong HTML payload")
    soup = BeautifulSoup(html, "html.parser")
    title = _clean_text(soup.title.string if soup.title and soup.title.string else "")
    head_sample = title or html[:2000]
    if _ERROR_HTML_RE.search(head_sample) or (
        len(html) < 4000 and _ERROR_HTML_RE.search(html)
    ):
        raise ApiPayloadError(
            f"Omnipong returned an IIS/ASP error shell (title={title!r})"
        )


def _extract_query_int(url: str, param: str) -> int | None:
    parsed = urlsplit(url)
    qs = parse_qs(parsed.query, keep_blank_values=False)
    for key, values in qs.items():
        if key.lower() == param.lower() and values:
            raw = values[0].strip()
            if _ASCII_INT_RE.fullmatch(raw):
                return int(raw)
    return None


def _extract_row_urls(row: Tag) -> list[str]:
    urls: list[str] = []
    for a_tag in row.find_all("a"):
        href = a_tag.get("href")
        if isinstance(href, str) and href.strip():
            urls.append(href.strip())
    for elem in row.find_all(["input", "button", "a"]):
        onclick = elem.get("onclick")
        if isinstance(onclick, str):
            for match in _OPEN_WINDOW_RE.finditer(onclick):
                urls.append(match.group(1).strip())
    return urls


def normalize_omnipong_player_name(raw_name: str) -> tuple[str, str]:
    """Normalize an Omnipong player name to ``(raw_clean, full_name)``.

    Omnipong roster rows prefix names with ``'-'`` for JS ``window.find`` and
    format names as ``'Family, Given'``. We strip any leading hyphen and convert
    ``'Family, Given'`` to ``'Given Family'`` on the first comma only.
    """
    cleaned = _clean_text(raw_name)
    if cleaned.startswith("-"):
        cleaned = cleaned[1:].strip()
    if "," in cleaned:
        family, given = (part.strip() for part in cleaned.split(",", 1))
        if family and given:
            return cleaned, _clean_text(f"{given} {family}")
    return cleaned, cleaned


def _parse_date_token(token: str) -> date | None:
    match = _DATE_TOKEN_RE.fullmatch(token.strip())
    if match is None:
        return None
    month = int(match.group(1))
    day = int(match.group(2))
    year_raw = match.group(3)
    year = int(year_raw)
    if len(year_raw) == 2:
        year = 2000 + year if year <= 79 else 1900 + year
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date_range(raw: str) -> tuple[date | None, date | None]:
    """Parse an Omnipong date or range (e.g. ``'06/28/25 - 07/04/25'``)."""
    cleaned = _clean_text(raw)
    if not cleaned:
        return None, None
    tokens = [m.group(0) for m in _DATE_TOKEN_RE.finditer(cleaned)]
    if not tokens:
        return None, None
    start_dt = _parse_date_token(tokens[0])
    if start_dt is None:
        return None, None
    if len(tokens) >= 2:
        end_dt = _parse_date_token(tokens[1])
        return start_dt, end_dt or start_dt
    return start_dt, start_dt


def _parse_city_state(raw: str) -> tuple[str | None, str | None]:
    cleaned = _clean_text(raw)
    if not cleaned:
        return None, None
    match = _CITY_STATE_RE.fullmatch(cleaned)
    if match is not None and match.group(2) in _US_STATE_CODES:
        return match.group(1).strip(), match.group(2)
    return cleaned, None


def classify_tournament(
    tournament_id: int,
    tournament_name: str,
    *,
    fallback_year: int,
) -> tuple[UsaEventFamily, int] | None:
    """Return ``(event_family, event_year)`` for in-scope Nationals/US Open events."""
    known = KNOWN_USA_TOURNAMENTS.get(tournament_id)
    if known is not None:
        return known

    cleaned = _clean_text(tournament_name)
    if not cleaned or _EXCLUDED_TOURNEY_TITLE_RE.search(cleaned):
        return None

    family: UsaEventFamily | None = None
    if _US_NATIONALS_TITLE_RE.search(cleaned) and not re.search(
        r"\bopen\b", cleaned, re.IGNORECASE | re.ASCII
    ):
        family = "us_nationals"
    elif _US_OPEN_TITLE_RE.search(cleaned):
        family = "us_open"

    if family is None:
        return None

    year_match = _FOUR_DIGIT_YEAR_RE.search(cleaned)
    event_year = fallback_year
    if year_match is not None:
        candidate = int(year_match.group(1))
        if abs(candidate - fallback_year) <= 1:
            event_year = candidate
    return family, event_year


def parse_listing_years(html: str) -> list[int]:
    """Parse available 4-digit calendar year options from ``T-tourney.asp?e=0``."""
    check_omnipong_html_errors(html)
    soup = BeautifulSoup(html, "html.parser")
    select = soup.find("select", attrs={"name": re.compile(r"^year$", re.IGNORECASE)})
    if not isinstance(select, Tag):
        raise ApiPayloadError("Omnipong listing index missing <select name='Year'>")
    years: set[int] = set()
    for option in select.find_all("option"):
        val = option.get("value")
        if isinstance(val, str) and re.fullmatch(r"20[0-9]{2}", val.strip(), re.ASCII):
            parsed = int(val.strip())
            if parsed >= MIN_USA_YEAR:
                years.add(parsed)
    return sorted(years)


def parse_year_listing(html: str, *, year: int) -> list[dict[str, Any]]:
    """Parse all in-scope US Nationals and US Open rows from a yearly listing POST.

    Omnipong lists premier tournaments twice: once under ``USATT Premier Events``
    with ``City, ST`` and once under their host state table with ``City`` only.
    We deduplicate by ``tournament_id`` preferring the row that carries a US
    state code and results button.
    """
    validated_year = validate_usa_year(year)
    check_omnipong_html_errors(html)
    soup = BeautifulSoup(html, "html.parser")

    by_tid: dict[int, dict[str, Any]] = {}
    for tr in soup.find_all("tr"):
        if tr.find("table") is not None:
            continue
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 5:
            continue

        row_urls = _extract_row_urls(tr)
        tid: int | None = None
        has_results_link = False
        has_players_link = False
        for url in row_urls:
            t_val = _extract_query_int(url, "t")
            r_val = _extract_query_int(url, "r")
            if r_val is not None and r_val > 0:
                if tid is None:
                    tid = r_val
                if t_val == 103:
                    has_results_link = True
                    tid = r_val
                elif t_val == 100:
                    has_players_link = True

        if tid is None:
            continue

        name_cell = tds[2]
        first_link = name_cell.find("a")
        if isinstance(first_link, Tag):
            name_raw = _clean_text(first_link.get_text(" ", strip=True))
        else:
            first_segment = next(iter(name_cell.stripped_strings), "")
            name_raw = _clean_text(first_segment)
        if not name_raw:
            continue

        start_dt, end_dt = parse_date_range(tds[4].get_text(" ", strip=True))
        if start_dt is None or end_dt is None:
            continue

        classification = classify_tournament(
            tid,
            name_raw,
            fallback_year=start_dt.year or validated_year,
        )
        if classification is None:
            continue
        event_family, event_year = classification

        city, state = _parse_city_state(tds[3].get_text(" ", strip=True))
        ball_info = (
            _clean_text(tds[6].get_text(" ", strip=True)) if len(tds) > 6 else ""
        )
        usatt_level = (
            _clean_text(tds[7].get_text(" ", strip=True)) if len(tds) > 7 else ""
        )

        candidate: dict[str, Any] = {
            "tournament_id": tid,
            "event_family": event_family,
            "event_year": event_year,
            "tournament_name": name_raw,
            "city": city,
            "state": state,
            "start_date": start_dt.isoformat(),
            "end_date": end_dt.isoformat(),
            "ball_info": ball_info or None,
            "usatt_level": usatt_level or None,
            "has_results_link": has_results_link,
            "has_players_link": has_players_link,
            "listing_year": validated_year,
        }

        existing = by_tid.get(tid)
        if existing is None:
            by_tid[tid] = candidate
        else:
            # Prefer row with US state code (USATT Premier Events) and keep
            # true flags / non-null metadata from either duplicate row.
            existing_score = (
                int(existing["state"] is not None),
                int(existing["has_results_link"]),
                int(existing["ball_info"] is not None),
            )
            cand_score = (
                int(candidate["state"] is not None),
                int(candidate["has_results_link"]),
                int(candidate["ball_info"] is not None),
            )
            winner = candidate if cand_score > existing_score else existing
            other = existing if winner is candidate else candidate
            by_tid[tid] = {
                **winner,
                "city": winner["city"] or other["city"],
                "state": winner["state"] or other["state"],
                "ball_info": winner["ball_info"] or other["ball_info"],
                "usatt_level": winner["usatt_level"] or other["usatt_level"],
                "has_results_link": bool(
                    winner["has_results_link"] or other["has_results_link"]
                ),
                "has_players_link": bool(
                    winner["has_players_link"] or other["has_players_link"]
                ),
            }

    return sorted(
        by_tid.values(),
        key=lambda item: (
            item["event_year"],
            item["start_date"],
            item["tournament_id"],
        ),
    )


def _classify_senior_singles_label(label: str) -> UsaCategory | None:
    cleaned = _clean_text(label)
    if not cleaned or _EXCLUDED_EVENT_LABEL_RE.search(cleaned):
        return None
    if _SENIOR_MS_RE.search(cleaned):
        return "MS"
    if _SENIOR_WS_RE.search(cleaned):
        return "WS"
    return None


def parse_summary_page(html: str, *, tournament_id: int) -> dict[str, Any]:
    """Parse a tournament ``t=103`` summary for senior singles and medalists."""
    validated_tid = validate_usa_tournament_id(tournament_id)
    check_omnipong_html_errors(html)
    soup = BeautifulSoup(html, "html.parser")

    headings = [_clean_text(h.get_text(" ", strip=True)) for h in soup.find_all("h3")]
    title = next((h for h in headings if h), "")

    senior_events: list[dict[str, Any]] = []
    seen_ev_st: set[tuple[int, int]] = set()
    total_events_found = 0

    for tr in soup.find_all("tr"):
        if tr.find("table") is not None:
            continue
        tds = tr.find_all("td", recursive=False)
        if not tds:
            continue
        link = tds[0].find("a")
        if not isinstance(link, Tag):
            continue
        href = link.get("href")
        if not isinstance(href, str) or "t=112" not in href.lower():
            continue
        r_val = _extract_query_int(href, "r")
        ev_val = _extract_query_int(href, "ev")
        st_val = _extract_query_int(href, "st")
        dv_val = _extract_query_int(href, "dv")
        if r_val != validated_tid or ev_val is None or st_val is None:
            continue

        total_events_found += 1
        event_label = _clean_text(link.get_text(" ", strip=True))
        category = _classify_senior_singles_label(event_label)
        if category is None:
            continue
        if (ev_val, st_val) in seen_ev_st:
            continue
        seen_ev_st.add((ev_val, st_val))

        medalists = [
            _clean_text(td.get_text(" ", strip=True))
            for td in tds[1:]
            if _clean_text(td.get_text(" ", strip=True))
        ]
        senior_events.append(
            {
                "category": category,
                "ev": validate_usa_event_id(ev_val),
                "st": validate_usa_stage_id(st_val),
                "dv": dv_val if dv_val is not None and dv_val >= 0 else 0,
                "event_label": event_label,
                "first_place": medalists[0] if len(medalists) >= 1 else None,
                "second_place": medalists[1] if len(medalists) >= 2 else None,
                "third_places": medalists[2:] if len(medalists) >= 3 else [],
            }
        )

    senior_events.sort(key=lambda item: (item["category"], item["ev"], item["st"]))
    return {
        "tournament_id": validated_tid,
        "title": title,
        "total_events_found": total_events_found,
        "senior_singles_events": senior_events,
    }


def parse_roster_page(html: str, *, tournament_id: int) -> dict[str, Any]:
    """Parse a tournament ``t=100`` players-by-name roster page."""
    validated_tid = validate_usa_tournament_id(tournament_id)
    check_omnipong_html_errors(html)
    soup = BeautifulSoup(html, "html.parser")

    headings = [_clean_text(h.get_text(" ", strip=True)) for h in soup.find_all("h3")]
    title = next((h for h in headings if h), "")

    roster_table: Tag | None = None
    for tbl in soup.find_all("table"):
        if tbl.find("table") is not None:
            continue
        first_tr = tbl.find("tr")
        if not isinstance(first_tr, Tag):
            continue
        headers = [
            _clean_text(c.get_text(" ", strip=True)).lower()
            for c in first_tr.find_all(["th", "td"], recursive=False)
        ]
        if any("player" in h for h in headers) and any("state" in h for h in headers):
            roster_table = tbl
            break

    players: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    if roster_table is not None:
        for tr in roster_table.find_all("tr")[1:]:
            tds = tr.find_all("td", recursive=False)
            if len(tds) < 4:
                continue
            link = tds[0].find("a")
            if not isinstance(link, Tag):
                continue
            href = link.get("href")
            if not isinstance(href, str):
                continue
            pid = _extract_query_int(href, "p")
            if pid is None or pid <= 0 or pid in seen_ids:
                continue
            seen_ids.add(pid)

            name_raw, full_name = normalize_omnipong_player_name(
                link.get_text(" ", strip=True)
            )
            if not full_name:
                continue

            state_raw = _clean_text(tds[1].get_text(" ", strip=True)) or None
            club_raw = _clean_text(tds[2].get_text(" ", strip=True))
            club_name = club_raw if club_raw and club_raw.lower() != "none" else None

            ratings_raw = _clean_text(tds[3].get_text(" ", strip=True))
            seed_rating: int | None = None
            elig_rating: int | None = None
            rating_match = _RATINGS_PAIR_RE.fullmatch(ratings_raw)
            if rating_match is not None:
                sr = int(rating_match.group(1))
                er = int(rating_match.group(2))
                seed_rating = sr if sr > 0 else None
                elig_rating = er if er > 0 else None

            events_text = (
                _clean_text(tds[4].get_text(" ", strip=True)) if len(tds) > 4 else ""
            )
            events_list = [tok for tok in events_text.split(" ") if tok]

            players.append(
                {
                    "omnipong_player_id": pid,
                    "name_raw": name_raw,
                    "full_name": full_name,
                    "state_code_raw": state_raw,
                    "club_name": club_name,
                    "seed_rating": seed_rating,
                    "elig_rating": elig_rating,
                    "events_raw": events_list,
                }
            )

    players.sort(key=lambda item: item["omnipong_player_id"])
    return {
        "tournament_id": validated_tid,
        "title": title,
        "players": players,
    }


def expand_signed_game_scores(
    tokens: list[str],
    *,
    winner_side: int | None,
    best_of: int = 5,
) -> tuple[list[tuple[int, int]], bool, bool]:
    """Expand Omnipong signed loser-point tokens into ``(p1, p2)`` game pairs.

    Omnipong records each game from the match winner's perspective as the loser's
    points, with a leading ``'-'`` when the match winner lost that game:

    * ``'7'`` -> winner won ``11-7``; ``'14'`` -> winner won ``16-14``.
    * ``'-7'`` -> winner lost ``7-11``; ``'-10'`` -> winner lost ``10-12``.
    * ``'-0'`` -> explicit winner loss ``0-11``; ``'+0'`` -> explicit win ``11-0``.
    * Bare ``'0'`` -> ASP prints ``-0`` as ``0``, so we disambiguate using
      ``target_wins = (best_of + 1) // 2``:
      - if ``target_wins - pos_wins == bare_zeros``: every ``'0'`` is ``11-0``.
      - if ``target_wins - pos_wins == 0``: every ``'0'`` is ``0-11``.
      - otherwise: marks ``has_ambiguous_zero = True`` while defaulting ``'0'``
        to ``11-0`` so downstream anomaly tests surface it cleanly.

    Returns ``(games, has_malformed_token, has_ambiguous_zero)``.
    """
    if winner_side not in {1, 2} or not tokens:
        return [], bool(tokens), False

    target_wins = (best_of + 1) // 2
    parsed_tokens: list[tuple[str | None, int]] = []
    has_malformed = False
    pos_wins = 0
    bare_zeros = 0

    for raw_tok in tokens:
        cleaned = raw_tok.strip()
        match = _SIGNED_TOKEN_RE.fullmatch(cleaned)
        if match is None:
            has_malformed = True
            continue
        sign = match.group(1)
        mag = int(match.group(2))
        if mag > 99:
            has_malformed = True
            continue
        if mag == 0 and sign is None:
            bare_zeros += 1
        elif sign == "-":
            pass
        else:
            pos_wins += 1
        parsed_tokens.append((sign, mag))

    needed_zero_wins = target_wins - pos_wins
    has_ambiguous_zero = False
    zero_means_winner_won = True
    if bare_zeros > 0:
        if needed_zero_wins == bare_zeros:
            zero_means_winner_won = True
        elif needed_zero_wins == 0:
            zero_means_winner_won = False
        elif 0 < needed_zero_wins < bare_zeros:
            has_ambiguous_zero = True
            zero_means_winner_won = True
        else:
            # Unexpected game count (e.g. retirement or typo) with bare zero:
            # treat 0 as winner-won and let match-level anomaly rules flag it.
            zero_means_winner_won = True

    games: list[tuple[int, int]] = []
    for sign, mag in parsed_tokens:
        win_pts = 11 if mag <= 9 else mag + 2
        if mag == 0 and sign is None:
            winner_won_game = zero_means_winner_won
        elif sign == "-":
            winner_won_game = False
        else:
            winner_won_game = True

        w_pts, l_pts = (win_pts, mag) if winner_won_game else (mag, win_pts)
        p1_pts, p2_pts = (w_pts, l_pts) if winner_side == 1 else (l_pts, w_pts)
        games.append((p1_pts, p2_pts))

    return games, has_malformed, has_ambiguous_zero


def _split_score_tokens(raw_scores: str) -> tuple[list[str], bool, bool]:
    cleaned = _clean_text(raw_scores)
    if not cleaned:
        return [], False, False
    raw_parts = [part.strip() for part in cleaned.split(",") if part.strip()]
    tokens: list[str] = []
    has_zero = False
    has_malformed = False
    for part in raw_parts:
        match = _SIGNED_TOKEN_RE.fullmatch(part)
        if match is None or int(match.group(2)) > 99:
            has_malformed = True
            tokens.append(part)
            continue
        if int(match.group(2)) == 0:
            has_zero = True
        tokens.append(part)
    return tokens, has_zero, has_malformed


def _extract_stage_buttons(
    soup: BeautifulSoup,
    *,
    tournament_id: int,
    ev: int,
) -> list[dict[str, Any]]:
    stages: list[dict[str, Any]] = []
    seen_st: set[int] = set()
    for elem in soup.find_all(["input", "button", "a"]):
        onclick = elem.get("onclick")
        href = elem.get("href")
        urls: list[str] = []
        if isinstance(onclick, str):
            urls.extend(m.group(1) for m in _OPEN_WINDOW_RE.finditer(onclick))
        if isinstance(href, str):
            urls.append(href)
        label = _clean_text(
            str(elem.get("value") or elem.get_text(" ", strip=True) or "")
        )
        for url in urls:
            if "t=112" not in url.lower():
                continue
            r_val = _extract_query_int(url, "r")
            ev_val = _extract_query_int(url, "ev")
            st_val = _extract_query_int(url, "st")
            dv_val = _extract_query_int(url, "dv")
            if r_val != tournament_id or ev_val != ev or st_val is None:
                continue
            if st_val in seen_st:
                continue
            seen_st.add(st_val)
            stage_num_match = _STAGE_NUMBER_RE.search(label)
            stage_order = (
                int(stage_num_match.group(1))
                if stage_num_match is not None
                else len(stages) + 1
            )
            stages.append(
                {
                    "ev": ev_val,
                    "st": st_val,
                    "dv": dv_val if dv_val is not None and dv_val >= 0 else 0,
                    "stage_label": label or f"Stage {stage_order}",
                    "stage_order": stage_order,
                }
            )
    stages.sort(key=lambda item: (item["stage_order"], item["st"]))
    return stages


def _parse_rr_cell(raw_text: str) -> tuple[str, str | None, list[str], bool, bool]:
    """Classify one RR matrix cell into ``(kind, wl, tokens, has_zero, malformed)``."""
    cleaned = _clean_text(raw_text)
    if not cleaned:
        return "empty", None, [], False, False
    lower = cleaned.lower()
    if "skipped" in lower:
        return "skipped", None, [], False, False
    if lower in {"w default", "w def", "w walkover", "w wo"}:
        return "default", "W", [], False, False
    if lower in {"l default", "l def", "l walkover", "l wo"}:
        return "default", "L", [], False, False
    if lower == "default":
        return "default", None, [], False, False

    wl_match = re.match(r"^([WL])\s+(.+)$", cleaned, re.ASCII)
    if wl_match is not None:
        wl = wl_match.group(1)
        body = wl_match.group(2).strip()
        if "default" in body.lower():
            return "default", wl, [], False, False
        tokens, has_zero, has_malformed = _split_score_tokens(body)
        if tokens:
            return "played", wl, tokens, has_zero, has_malformed
    return "unknown", None, [cleaned], False, True


def _parse_rr_tables(
    rr_tables: list[Tag],
    *,
    category: UsaCategory,
    st: int,
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for tbl in rr_tables:
        rows = tbl.find_all("tr")
        if len(rows) < 2:
            continue
        header_cells = rows[0].find_all(["th", "td"], recursive=False)
        if len(header_cells) < 4:
            continue
        grp_hdr = _clean_text(header_cells[0].get_text(" ", strip=True))
        grp_match = _RR_GROUP_HEADER_RE.search(grp_hdr)
        if grp_match is None:
            continue
        group_number = int(grp_match.group(1))
        table_match = _RR_TABLE_RE.search(grp_hdr)
        table_label = table_match.group(1) if table_match is not None else None
        time_match = _RR_TIME_RE.search(grp_hdr)
        time_raw = time_match.group(1) if time_match is not None else None

        entrants: list[dict[str, Any]] = []
        matrix: list[list[str]] = []
        for tr in rows[1:]:
            tds = tr.find_all("td", recursive=False)
            if len(tds) < 4:
                continue
            p_cell = tds[0]
            p_text = _clean_text(p_cell.get_text(" ", strip=True))
            row_match = _RR_PLAYER_ROW_RE.fullmatch(p_text)
            letter = (
                row_match.group(1)
                if row_match is not None
                else chr(ord("A") + len(entrants))
            )
            raw_label = row_match.group(2) if row_match is not None else p_text
            rating = (
                int(row_match.group(3))
                if row_match is not None and row_match.group(3)
                else None
            )
            link = p_cell.find("a")
            pid: int | None = None
            if isinstance(link, Tag) and isinstance(link.get("href"), str):
                pid = _extract_query_int(str(link.get("href")), "p")
                link_txt = _clean_text(link.get_text(" ", strip=True))
                if link_txt:
                    raw_label = link_txt

            name_raw, full_name = normalize_omnipong_player_name(raw_label)
            entrants.append(
                {
                    "letter": letter,
                    "omnipong_player_id": pid,
                    "name_raw": name_raw,
                    "full_name": full_name,
                    "rating": rating if rating and rating > 0 else None,
                }
            )
            matrix.append([_clean_text(td.get_text(" ", strip=True)) for td in tds[3:]])

        n = len(entrants)
        for i in range(n):
            for j in range(i + 1, n):
                p1 = entrants[i]
                p2 = entrants[j]
                c_ij = matrix[i][j] if j < len(matrix[i]) else ""
                c_ji = matrix[j][i] if i < len(matrix[j]) else ""
                kind_ij, wl_ij, tok_ij, z_ij, mal_ij = _parse_rr_cell(c_ij)
                kind_ji, wl_ji, tok_ji, z_ji, mal_ji = _parse_rr_cell(c_ji)

                match_key = (
                    f"{category}:ST{st}:G{group_number}:{p1['letter']}-{p2['letter']}"
                )
                base_row: dict[str, Any] = {
                    "match_key": match_key,
                    "category": category,
                    "stage_type": "rr",
                    "round_label_raw": "Stage 1 Round Robin",
                    "round_code": "QUAL",
                    "round_order": 10,
                    "group_number": group_number,
                    "match_number_in_round": None,
                    "table_number": table_label,
                    "scheduled_time_raw": time_raw,
                    "p1_omnipong_player_id": p1["omnipong_player_id"],
                    "p1_name_raw": p1["name_raw"],
                    "p1_full_name": p1["full_name"],
                    "p1_seed": None,
                    "p1_rating": p1["rating"],
                    "p2_omnipong_player_id": p2["omnipong_player_id"],
                    "p2_name_raw": p2["name_raw"],
                    "p2_full_name": p2["full_name"],
                    "p2_seed": None,
                    "p2_rating": p2["rating"],
                    "is_bye": False,
                    "is_skipped": False,
                    "is_default": False,
                    "is_double_default": False,
                    "game_state": "Scheduled",
                    "winner_side": None,
                    "raw_score_str": None,
                    "winner_score_tokens": [],
                    "has_zero_token": False,
                    "has_malformed_token": False,
                    "mirror_consistent": True,
                }

                if kind_ij == "empty" and kind_ji == "empty":
                    matches.append(base_row)
                    continue

                if kind_ij == "skipped" or kind_ji == "skipped":
                    base_row["is_skipped"] = True
                    base_row["game_state"] = "Skipped"
                    base_row["raw_score_str"] = "Skipped Match"
                    matches.append(base_row)
                    continue

                if kind_ij == "default" or kind_ji == "default":
                    base_row["is_default"] = True
                    base_row["game_state"] = "Finished"
                    base_row["raw_score_str"] = "Default"
                    if wl_ij == "W" and wl_ji != "W":
                        base_row["winner_side"] = 1
                    elif wl_ji == "W" and wl_ij != "W":
                        base_row["winner_side"] = 2
                    elif wl_ij == "L" and wl_ji == "L":
                        base_row["is_double_default"] = True
                        base_row["winner_side"] = None
                    else:
                        base_row["mirror_consistent"] = False
                    matches.append(base_row)
                    continue

                if kind_ij == "played" or kind_ji == "played":
                    base_row["game_state"] = "Finished"
                    if wl_ij == "W":
                        base_row["winner_side"] = 1
                        base_row["winner_score_tokens"] = tok_ij
                        base_row["raw_score_str"] = ",".join(tok_ij)
                        base_row["has_zero_token"] = z_ij
                        base_row["has_malformed_token"] = mal_ij
                    elif wl_ji == "W":
                        base_row["winner_side"] = 2
                        base_row["winner_score_tokens"] = tok_ji
                        base_row["raw_score_str"] = ",".join(tok_ji)
                        base_row["has_zero_token"] = z_ji
                        base_row["has_malformed_token"] = mal_ji
                    else:
                        base_row["has_malformed_token"] = True
                        base_row["raw_score_str"] = c_ij or c_ji

                    if (
                        kind_ij == "played"
                        and kind_ji == "played"
                        and wl_ij != wl_ji
                        and not mal_ij
                        and not mal_ji
                        and (
                            len(tok_ij) != len(tok_ji)
                            or any(
                                int(a) != -int(b)
                                for a, b in zip(tok_ij, tok_ji, strict=True)
                            )
                        )
                    ):
                        base_row["mirror_consistent"] = False
                    matches.append(base_row)
                    continue

                # Unrecognized non-empty score text: retain so dbt flags it.
                base_row["game_state"] = "Finished"
                base_row["raw_score_str"] = c_ij or c_ji
                base_row["has_malformed_token"] = True
                matches.append(base_row)

    return matches


def _classify_ko_round(header: str) -> tuple[str, str, int] | None:
    cleaned = _clean_text(header)
    for pattern, mapped in _KO_ROUND_MAP:
        if pattern.search(cleaned):
            return mapped
    return None


def _parse_ko_player_cell(td: Tag) -> dict[str, Any] | None:
    txt = _clean_text(td.get_text(" ", strip=True))
    if not txt:
        return None
    link = td.find("a")
    pid: int | None = None
    link_name: str | None = None
    if isinstance(link, Tag):
        href = link.get("href")
        if isinstance(href, str):
            pid = _extract_query_int(href, "p")
        link_name = _clean_text(link.get_text(" ", strip=True))

    seed: int | None = None
    seed_match = _KO_SEED_PREFIX_RE.match(txt)
    if seed_match is not None:
        seed = int(seed_match.group(1))
        txt = txt[seed_match.end() :].strip()

    rating: int | None = None
    rating_match = _KO_RATING_SUFFIX_RE.search(txt)
    if rating_match is not None:
        r_val = int(rating_match.group(1))
        rating = r_val if r_val > 0 else None
        txt = txt[: rating_match.start()].strip()

    raw_label = link_name or txt
    if not raw_label:
        return None
    name_raw, full_name = normalize_omnipong_player_name(raw_label)
    return {
        "omnipong_player_id": pid,
        "name_raw": name_raw,
        "full_name": full_name,
        "seed": seed,
        "rating": rating,
    }


def _parse_ko_tables(
    ko_tables: list[Tag],
    *,
    category: UsaCategory,
    st: int,
) -> list[dict[str, Any]]:
    # Each leaf table represents one round column, ending in 'Champion'.
    rounds: list[tuple[str, list[Tag], list[tuple[int, int]]]] = []
    for tbl in ko_tables:
        th = tbl.find("th")
        if not isinstance(th, Tag):
            continue
        hdr = _clean_text(th.get_text(" ", strip=True))
        tds: list[Tag] = []
        match_rows: list[tuple[int, int]] = []
        for tr in tbl.find_all("tr")[1:]:
            td = tr.find("td")
            if not isinstance(td, Tag):
                continue
            idx = len(tds)
            txt = _clean_text(td.get_text(" ", strip=True))
            lbl_match = _KO_MATCH_LABEL_RE.fullmatch(txt)
            if lbl_match is not None:
                match_rows.append((idx, int(lbl_match.group(1))))
            tds.append(td)
        rounds.append((hdr, tds, match_rows))

    matches: list[dict[str, Any]] = []
    for ri in range(len(rounds) - 1):
        rnd_hdr, tds, match_rows = rounds[ri]
        next_hdr, next_tds, next_match_rows = rounds[ri + 1]
        rnd_info = _classify_ko_round(rnd_hdr)
        if rnd_info is None:
            continue
        round_code, _round_name, round_order = rnd_info

        # Extract advancement outcomes (winner + score) from round ri + 1.
        advances: list[tuple[dict[str, Any] | None, str]] = []
        if next_hdr.lower() == "champion":
            winner_info = (
                _parse_ko_player_cell(next_tds[0]) if len(next_tds) >= 1 else None
            )
            score_text = (
                _clean_text(next_tds[1].get_text(" ", strip=True))
                if len(next_tds) >= 2
                else ""
            )
            advances.append((winner_info, score_text))
        else:
            for m_idx, _ in next_match_rows:
                top_w = (
                    _parse_ko_player_cell(next_tds[m_idx - 2]) if m_idx >= 2 else None
                )
                top_s = (
                    _clean_text(next_tds[m_idx - 1].get_text(" ", strip=True))
                    if m_idx >= 1
                    else ""
                )
                bot_w = (
                    _parse_ko_player_cell(next_tds[m_idx + 1])
                    if m_idx + 1 < len(next_tds)
                    else None
                )
                bot_s = (
                    _clean_text(next_tds[m_idx + 2].get_text(" ", strip=True))
                    if m_idx + 2 < len(next_tds)
                    else ""
                )
                advances.append((top_w, top_s))
                advances.append((bot_w, bot_s))

        for pair_idx, (m_idx, match_num) in enumerate(match_rows):
            if ri == 0:
                p1 = _parse_ko_player_cell(tds[m_idx - 1]) if m_idx >= 1 else None
                p2 = (
                    _parse_ko_player_cell(tds[m_idx + 1])
                    if m_idx + 1 < len(tds)
                    else None
                )
            else:
                p1 = _parse_ko_player_cell(tds[m_idx - 2]) if m_idx >= 2 else None
                p2 = (
                    _parse_ko_player_cell(tds[m_idx + 1])
                    if m_idx + 1 < len(tds)
                    else None
                )

            adv_winner, adv_score = (
                advances[pair_idx] if pair_idx < len(advances) else (None, "")
            )
            adv_score_lower = adv_score.lower()

            match_key = f"{category}:ST{st}:{round_code}:M{match_num}"
            row: dict[str, Any] = {
                "match_key": match_key,
                "category": category,
                "stage_type": "ko",
                "round_label_raw": rnd_hdr,
                "round_code": round_code,
                "round_order": round_order,
                "group_number": None,
                "match_number_in_round": match_num,
                "table_number": None,
                "scheduled_time_raw": None,
                "p1_omnipong_player_id": p1["omnipong_player_id"] if p1 else None,
                "p1_name_raw": p1["name_raw"] if p1 else None,
                "p1_full_name": p1["full_name"] if p1 else None,
                "p1_seed": p1["seed"] if p1 else None,
                "p1_rating": p1["rating"] if p1 else None,
                "p2_omnipong_player_id": p2["omnipong_player_id"] if p2 else None,
                "p2_name_raw": p2["name_raw"] if p2 else None,
                "p2_full_name": p2["full_name"] if p2 else None,
                "p2_seed": p2["seed"] if p2 else None,
                "p2_rating": p2["rating"] if p2 else None,
                "is_bye": False,
                "is_skipped": False,
                "is_default": False,
                "is_double_default": False,
                "game_state": "Scheduled",
                "winner_side": None,
                "raw_score_str": adv_score or None,
                "winner_score_tokens": [],
                "has_zero_token": False,
                "has_malformed_token": False,
                "mirror_consistent": True,
            }

            # Match winner against p1/p2 strictly by omnipong_player_id (or exact name).
            winner_side: int | None = None
            if adv_winner is not None:
                w_pid = adv_winner["omnipong_player_id"]
                w_name = adv_winner["full_name"]
                if p1 is not None and (
                    (w_pid is not None and w_pid == p1["omnipong_player_id"])
                    or (w_pid is None and w_name == p1["full_name"])
                ):
                    winner_side = 1
                elif p2 is not None and (
                    (w_pid is not None and w_pid == p2["omnipong_player_id"])
                    or (w_pid is None and w_name == p2["full_name"])
                ):
                    winner_side = 2

            # Exact cell check for "Bye" (never substring match player names).
            if adv_score_lower == "bye" or (
                (p1 is None) != (p2 is None) and not adv_score
            ):
                row["is_bye"] = True
                row["game_state"] = "Bye"
                row["winner_side"] = winner_side
                matches.append(row)
                continue

            if p1 is None and p2 is None:
                # Unpopulated future bracket slot or double-bye cascade.
                if adv_score_lower in {"bye", "default", "skipped match"}:
                    row["is_bye"] = True
                    row["game_state"] = "Bye"
                matches.append(row)
                continue

            if not adv_score and adv_winner is None:
                # Ongoing or future unplayed knockout match.
                matches.append(row)
                continue

            if "skipped" in adv_score_lower:
                row["is_skipped"] = True
                row["game_state"] = "Skipped"
                matches.append(row)
                continue

            if adv_score_lower in {"default", "def", "walkover", "wo", "w/o"}:
                row["is_default"] = True
                row["game_state"] = "Finished"
                row["winner_side"] = winner_side
                row["is_double_default"] = winner_side is None
                matches.append(row)
                continue

            tokens, has_zero, has_malformed = _split_score_tokens(adv_score)
            row["game_state"] = "Finished"
            row["winner_side"] = winner_side
            row["winner_score_tokens"] = tokens
            row["has_zero_token"] = has_zero
            row["has_malformed_token"] = (
                has_malformed or (winner_side is None) or (not tokens)
            )
            matches.append(row)

    return matches


def count_finished_matches(matches: list[dict[str, Any]]) -> int:
    """Count Finished 2-player matches (played or default, excluding Byes/Skipped)."""
    count = 0
    for match in matches:
        if match.get("is_bye") or match.get("is_skipped"):
            continue
        if match.get("game_state") != "Finished":
            continue
        if (
            match.get("p1_omnipong_player_id") is None
            or match.get("p2_omnipong_player_id") is None
        ):
            continue
        if match.get("is_default"):
            count += 1
            continue
        tokens = match.get("winner_score_tokens")
        if isinstance(tokens, list) and len(tokens) > 0:
            count += 1
    return count


def parse_draw_page(
    html: str,
    *,
    tournament_id: int,
    ev: int,
    st: int,
    category: UsaCategory,
) -> dict[str, Any]:
    """Parse one Omnipong ``t=112`` draw page (Stage 1 RR or Stage 2 KO)."""
    validated_tid = validate_usa_tournament_id(tournament_id)
    validated_ev = validate_usa_event_id(ev)
    validated_st = validate_usa_stage_id(st)
    validated_cat = validate_usa_category(category)
    check_omnipong_html_errors(html)
    soup = BeautifulSoup(html, "html.parser")

    headings = [_clean_text(h.get_text(" ", strip=True)) for h in soup.find_all("h3")]
    title = headings[0] if len(headings) >= 1 else ""
    event_label = headings[1] if len(headings) >= 2 else ""

    stages = _extract_stage_buttons(soup, tournament_id=validated_tid, ev=validated_ev)

    leaf_tables = [
        tbl
        for tbl in soup.find_all("table")
        if tbl.find("table") is None and tbl.find("th") is not None
    ]
    rr_tables = [
        tbl
        for tbl in leaf_tables
        if _RR_GROUP_HEADER_RE.search(
            _clean_text(tbl.find("th").get_text(" ", strip=True))  # type: ignore[union-attr]
        )
    ]
    ko_tables = [
        tbl
        for tbl in leaf_tables
        if (
            _classify_ko_round(_clean_text(tbl.find("th").get_text(" ", strip=True)))  # type: ignore[union-attr]
            is not None
            or _clean_text(tbl.find("th").get_text(" ", strip=True)).lower()  # type: ignore[union-attr]
            == "champion"
        )
    ]

    stage_type: str
    matches: list[dict[str, Any]]
    if rr_tables:
        stage_type = "rr"
        matches = _parse_rr_tables(rr_tables, category=validated_cat, st=validated_st)
    elif len(ko_tables) >= 2:
        stage_type = "ko"
        matches = _parse_ko_tables(ko_tables, category=validated_cat, st=validated_st)
    else:
        stage_type = "empty"
        matches = []

    return {
        "tournament_id": validated_tid,
        "ev": validated_ev,
        "st": validated_st,
        "category": validated_cat,
        "title": title,
        "event_label": event_label,
        "stage_type": stage_type,
        "stages": stages,
        "matches": matches,
        "finished_matches_count": count_finished_matches(matches),
    }
