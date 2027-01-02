"""Lossless HTML parsers for ``dttb.click-tt.de`` group pages and match reports."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, NavigableString, Tag

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

BERLIN_TZ = ZoneInfo("Europe/Berlin")
SCHEMA_VERSION = 1
SOURCE_NAME = "click_tt"

_SCORE_PAIR_RE = re.compile(r"^(\d+):(\d+)$")
_SIGNED_INT_RE = re.compile(r"^[+-]?\d+$")
_DATE_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")
_TIME_CELL_RE = re.compile(r"^(?P<hhmm>\d{1,2}:\d{2})(?:\s+(?P<flag>.+))?$")
_H1_DATETIME_RE = re.compile(
    r",\s*(?P<date>\d{2}\.\d{2}\.\d{4})\s*,\s*(?P<time>\d{1,2}:\d{2})\s*Uhr\s*$"
)
_SPIELBEGINN_RE = re.compile(r"Spielbeginn:\s*(\d{1,2}:\d{2})\s*Uhr")
_SPIELENDE_RE = re.compile(r"Spielende:\s*(\d{1,2}:\d{2})\s*Uhr")
_ZUSCHAUER_RE = re.compile(r"^Zuschauer-Anzahl:\s*(\d+)\b")
_BAELLE_RE = re.compile(r"Bälle:\s*(\d+):(\d+)")


def _clean_text(value: str | None) -> str:
    """Normalize NBSPs and collapse runs of whitespace."""
    if not value:
        return ""
    return " ".join(value.replace("\xa0", " ").split())


def _clean_optional_text(value: str | None) -> str | None:
    cleaned = _clean_text(value)
    return cleaned or None


def _attr_str(tag: Tag, name: str) -> str | None:
    raw = tag.get(name)
    if isinstance(raw, str):
        return _clean_optional_text(raw)
    return None


def _parse_int(value: str | None) -> int | None:
    cleaned = _clean_text(value)
    if not cleaned or not _SIGNED_INT_RE.match(cleaned):
        return None
    return int(cleaned)


def _parse_score_pair(value: str | None) -> tuple[int, int] | None:
    cleaned = _clean_text(value)
    match = _SCORE_PAIR_RE.match(cleaned)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def _parse_german_date(value: str | None) -> date | None:
    cleaned = _clean_text(value)
    match = _DATE_RE.match(cleaned)
    if match is None:
        return None
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_hhmm(value: str | None) -> time | None:
    cleaned = _clean_text(value)
    if not cleaned or ":" not in cleaned:
        return None
    parts = cleaned.split(":", 1)
    if not (parts[0].isdigit() and parts[1].isdigit()):
        return None
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour, minute)


def _berlin_iso_pair(
    local_date: date | None, local_time: time | None
) -> tuple[str | None, str | None]:
    """Return ``(start_date_local, start_date_utc)`` ISO strings for Berlin time."""
    if local_date is None or local_time is None:
        return None, None
    naive = datetime.combine(local_date, local_time)
    aware_berlin = naive.replace(tzinfo=BERLIN_TZ)
    aware_utc = aware_berlin.astimezone(UTC)
    return naive.isoformat(), aware_utc.isoformat()


def _query_param(href: str | None, key: str) -> str | None:
    if not href:
        return None
    values = parse_qs(urlparse(href).query).get(key)
    if not values:
        return None
    return _clean_optional_text(values[0])


def _is_schedule_table(table: Tag) -> bool:
    """Return True if any header row in ``table`` has home and away columns."""
    for tr in table.find_all("tr"):
        ths = [_clean_text(th.get_text(" ", strip=True)) for th in tr.find_all("th")]
        if "Heimmannschaft" in ths and "Gastmannschaft" in ths:
            return True
    return False


def _is_teams_table(table: Tag) -> bool:
    """Return True if ``table`` is a teams/standings table on ``groupPage``."""
    if _is_schedule_table(table):
        return False
    if table.find("a", href=lambda h: isinstance(h, str) and "teamPortrait" in h):
        return True
    for tr in table.find_all("tr"):
        ths = [_clean_text(th.get_text(" ", strip=True)) for th in tr.find_all("th")]
        if "Mannschaft" in ths:
            return True
    return False


def _parse_teams_table(table: Tag) -> list[dict[str, Any]]:
    """Parse teams and optional standings metrics from a ``groupPage`` table."""
    col_map: dict[str, int] = {}
    teams: list[dict[str, Any]] = []

    for tr in table.find_all("tr"):
        ths = tr.find_all("th")
        if ths:
            col_map = {
                _clean_text(th.get_text(" ", strip=True)): idx
                for idx, th in enumerate(ths)
                if _clean_text(th.get_text(" ", strip=True))
            }
            continue

        tds = tr.find_all("td")
        if not tds:
            continue

        team_cell_idx = col_map.get("Mannschaft")
        team_cell = (
            tds[team_cell_idx]
            if team_cell_idx is not None and team_cell_idx < len(tds)
            else None
        )
        anchor: Tag | None = None
        if team_cell is not None:
            found = team_cell.find(
                "a", href=lambda h: isinstance(h, str) and "teamPortrait" in h
            )
            if isinstance(found, Tag):
                anchor = found
        if anchor is None:
            found = tr.find(
                "a", href=lambda h: isinstance(h, str) and "teamPortrait" in h
            )
            if isinstance(found, Tag):
                anchor = found

        team_name = (
            _clean_optional_text(anchor.get_text(" ", strip=True))
            if anchor is not None
            else (
                _clean_optional_text(team_cell.get_text(" ", strip=True))
                if team_cell is not None
                else None
            )
        )
        if not team_name:
            continue

        href = _attr_str(anchor, "href") if anchor is not None else None
        teamtable_id = _query_param(href, "teamtable")
        page_state = _query_param(href, "pageState")

        def _cell_text(
            header: str,
            row_tds: list[Tag] = tds,
            headers: dict[str, int] = col_map,
        ) -> str | None:
            idx = headers.get(header)
            if idx is None or idx >= len(row_tds):
                return None
            return _clean_optional_text(row_tds[idx].get_text(" ", strip=True))

        rubbers_pair = _parse_score_pair(_cell_text("Spiele"))
        points_pair = _parse_score_pair(_cell_text("Punkte"))

        teams.append(
            {
                "teamtable_id": teamtable_id,
                "team_name": team_name,
                "rank": _parse_int(_cell_text("Rang")),
                "meetings_played": _parse_int(_cell_text("Begegnungen")),
                "wins": _parse_int(_cell_text("S")),
                "draws": _parse_int(_cell_text("U")),
                "losses": _parse_int(_cell_text("N")),
                "rubbers_for": rubbers_pair[0] if rubbers_pair else None,
                "rubbers_against": rubbers_pair[1] if rubbers_pair else None,
                "rubbers_diff": _parse_int(_cell_text("+/-")),
                "points_for": points_pair[0] if points_pair else None,
                "points_against": points_pair[1] if points_pair else None,
                "page_state": page_state,
                "team_portrait_href": href,
            }
        )

    return teams


def _parse_schedule_table(
    table: Tag,
    *,
    teamtable_by_name: dict[str, str],
) -> list[dict[str, Any]]:
    """Parse all ties (played + scheduled) from a ``groupPage`` schedule table."""
    col_map: dict[str, int] = {}
    current_round_name: str | None = None
    last_weekday: str | None = None
    last_date_raw: str | None = None
    meetings: list[dict[str, Any]] = []
    row_index = 0

    for tr in table.find_all("tr"):
        ths = tr.find_all("th")
        if ths:
            col_map = {
                _clean_text(th.get_text(" ", strip=True)): idx
                for idx, th in enumerate(ths)
                if _clean_text(th.get_text(" ", strip=True))
            }
            continue

        tds = tr.find_all("td")
        if not tds:
            continue

        # PlayOff section subheader rows use a single wide colspan cell
        # (e.g. <td colspan="12">Finale</td>). Ignore blank/NBSP spacer rows.
        if len(tds) == 1:
            colspan_val = _parse_int(_attr_str(tds[0], "colspan")) or 1
            section_text = _clean_optional_text(tds[0].get_text(" ", strip=True))
            if colspan_val >= 5 and section_text is not None:
                current_round_name = section_text
                last_weekday = None
                last_date_raw = None
            continue

        home_idx = col_map.get("Heimmannschaft")
        away_idx = col_map.get("Gastmannschaft")
        spiele_idx = col_map.get("Spiele")
        if (
            home_idx is None
            or away_idx is None
            or spiele_idx is None
            or max(home_idx, away_idx, spiele_idx) >= len(tds)
        ):
            continue

        home_team_name = _clean_optional_text(tds[home_idx].get_text(" ", strip=True))
        away_team_name = _clean_optional_text(tds[away_idx].get_text(" ", strip=True))
        if not home_team_name and not away_team_name:
            continue

        row_index += 1

        # Weekday and date carryover across same-date tabelle-rowspan rows.
        tag_idx = col_map.get("Tag")
        datum_idx = col_map.get("Datum")
        raw_weekday = (
            _clean_optional_text(tds[tag_idx].get_text(" ", strip=True))
            if tag_idx is not None and tag_idx < len(tds)
            else None
        )
        raw_date = (
            _clean_optional_text(tds[datum_idx].get_text(" ", strip=True))
            if datum_idx is not None and datum_idx < len(tds)
            else None
        )
        if raw_date is not None:
            last_date_raw = raw_date
            last_weekday = raw_weekday
        elif raw_weekday is not None:
            last_weekday = raw_weekday

        date_raw = last_date_raw
        weekday_raw = last_weekday
        parsed_date = _parse_german_date(date_raw)
        date_iso = parsed_date.isoformat() if parsed_date is not None else None

        # Kickoff time and optional relocation suffix (v, h, h/v, t/v).
        zeit_idx = col_map.get("Zeit")
        time_raw: str | None = None
        reschedule_flag: str | None = None
        reschedule_title: str | None = None
        if zeit_idx is not None and zeit_idx < len(tds):
            zeit_td = tds[zeit_idx]
            zeit_text = _clean_text(zeit_td.get_text(" ", strip=True))
            reschedule_title = _attr_str(zeit_td, "title") or _attr_str(zeit_td, "alt")
            if zeit_text:
                time_match = _TIME_CELL_RE.match(zeit_text)
                if time_match is not None:
                    time_raw = time_match.group("hhmm")
                    reschedule_flag = _clean_optional_text(time_match.group("flag"))
                else:
                    time_raw = zeit_text

        parsed_time = _parse_hhmm(time_raw)
        start_date_local, start_date_utc = _berlin_iso_pair(parsed_date, parsed_time)

        # Venue / home club cell (Ort).
        ort_idx = col_map.get("Ort")
        hall_label: str | None = None
        home_club_id: str | None = None
        neutral_venue: str | None = None
        if ort_idx is not None and ort_idx < len(tds):
            ort_td = tds[ort_idx]
            club_anchor = ort_td.find(
                "a", href=lambda h: isinstance(h, str) and "clubInfoDisplay" in h
            )
            if isinstance(club_anchor, Tag):
                hall_label = _clean_optional_text(club_anchor.get_text(" ", strip=True))
                home_club_id = _query_param(_attr_str(club_anchor, "href"), "club")
            else:
                neutral_span = ort_td.find("span", attrs={"title": True})
                if isinstance(neutral_span, Tag):
                    hall_label = _clean_optional_text(
                        neutral_span.get_text(" ", strip=True)
                    )
                    neutral_venue = _attr_str(neutral_span, "title")
                else:
                    hall_label = _clean_optional_text(ort_td.get_text(" ", strip=True))

        # Optional match number column (PlayOff Nr.).
        nr_idx = col_map.get("Nr.")
        match_number = (
            _clean_optional_text(tds[nr_idx].get_text(" ", strip=True))
            if nr_idx is not None and nr_idx < len(tds)
            else None
        )

        # Score and groupMeetingReport link.
        spiele_td = tds[spiele_idx]
        report_anchor = spiele_td.find(
            "a", href=lambda h: isinstance(h, str) and "groupMeetingReport" in h
        )
        if isinstance(report_anchor, Tag):
            report_href = _attr_str(report_anchor, "href")
            meeting_id = _query_param(report_href, "meeting")
            score_raw = _clean_optional_text(report_anchor.get_text(" ", strip=True))
        else:
            report_href = None
            meeting_id = None
            score_raw = _clean_optional_text(spiele_td.get_text(" ", strip=True))

        score_pair = _parse_score_pair(score_raw)
        matches_home = score_pair[0] if score_pair else None
        matches_away = score_pair[1] if score_pair else None

        # Trailing unnamed columns relative to Spiele: +1 status, +2 note, +3 approved.
        status_flag: str | None = None
        status_title: str | None = None
        if spiele_idx + 1 < len(tds):
            status_td = tds[spiele_idx + 1]
            status_flag = _clean_optional_text(status_td.get_text(" ", strip=True))
            status_title = _attr_str(status_td, "title") or _attr_str(status_td, "alt")

        note_raw: str | None = None
        if spiele_idx + 2 < len(tds):
            note_raw = _clean_optional_text(
                tds[spiele_idx + 2].get_text(" ", strip=True)
            )

        is_approved = False
        if spiele_idx + 3 < len(tds):
            for img in tds[spiele_idx + 3].find_all("img"):
                alt_or_title = _attr_str(img, "alt") or _attr_str(img, "title") or ""
                if "genehmigt" in alt_or_title.lower():
                    is_approved = True
                    break

        is_forfeit_or_ruling = status_flag in {"NA", "W"}
        team_home_wo = status_flag == "NA" and matches_home == 0
        team_guest_wo = status_flag == "NA" and matches_away == 0

        is_done = (
            matches_home is not None
            and matches_away is not None
            and (
                (matches_home + matches_away) > 0
                or status_flag is not None
                or meeting_id is not None
            )
        )
        state = "done" if is_done else "scheduled"

        home_teamtable_id = (
            teamtable_by_name.get(home_team_name) if home_team_name else None
        )
        away_teamtable_id = (
            teamtable_by_name.get(away_team_name) if away_team_name else None
        )

        meetings.append(
            {
                "meeting_id": meeting_id,
                "row_index": row_index,
                "round_name": current_round_name,
                "match_number": match_number,
                "weekday_raw": weekday_raw,
                "date_raw": date_raw,
                "date_iso": date_iso,
                "time_raw": time_raw,
                "start_date_local": start_date_local,
                "start_date_utc": start_date_utc,
                "reschedule_flag": reschedule_flag,
                "reschedule_title": reschedule_title,
                "hall_label": hall_label,
                "home_club_id": home_club_id,
                "neutral_venue": neutral_venue,
                "home_team_name": home_team_name,
                "away_team_name": away_team_name,
                "home_teamtable_id": home_teamtable_id,
                "away_teamtable_id": away_teamtable_id,
                "score_raw": score_raw,
                "matches_home": matches_home,
                "matches_away": matches_away,
                "report_href": report_href,
                "status_flag": status_flag,
                "status_title": status_title,
                "team_home_wo": team_home_wo,
                "team_guest_wo": team_guest_wo,
                "is_forfeit_or_ruling": is_forfeit_or_ruling,
                "note_raw": note_raw,
                "is_approved": is_approved,
                "state": state,
                "is_meeting_complete": is_done,
            }
        )

    return meetings


def parse_clicktt_group_page(
    html: str,
    *,
    season: str,
    competition_type: str,
    group_id: str,
    championship: str,
) -> dict[str, Any]:
    """Parse a ``dttb.click-tt.de`` ``groupPage`` HTML page into JSON payload form.

    Uses a two-pass table scan (teams first, then meetings) so PlayOff pages where
    the schedule table precedes the teams table still resolve ``teamtable_id``s.
    """
    soup = BeautifulSoup(html, "html.parser")
    content = soup.find(id="content")
    if not isinstance(content, Tag):
        raise ApiPayloadError("Missing #content element in click-TT groupPage HTML")
    h1 = content.find("h1")
    if not isinstance(h1, Tag):
        raise ApiPayloadError("Missing <h1> heading in click-TT groupPage HTML")

    title = _clean_optional_text(h1.get_text(" ", strip=True))
    if not title:
        raise ApiPayloadError("Empty <h1> heading in click-TT groupPage HTML")

    result_tables = [
        t for t in content.find_all("table", class_="result-set") if isinstance(t, Tag)
    ]

    # Pass 1: parse teams/standings tables first to build team_name -> teamtable_id map.
    teams: list[dict[str, Any]] = []
    teamtable_by_name: dict[str, str] = {}
    for table in result_tables:
        if _is_teams_table(table):
            parsed_teams = _parse_teams_table(table)
            teams.extend(parsed_teams)
            for team in parsed_teams:
                name = team["team_name"]
                tid = team["teamtable_id"]
                if isinstance(name, str) and isinstance(tid, str):
                    teamtable_by_name[name] = tid

    # Pass 2: parse schedule tables using the populated teamtable lookup.
    meetings: list[dict[str, Any]] = []
    for table in result_tables:
        if _is_schedule_table(table):
            meetings.extend(
                _parse_schedule_table(table, teamtable_by_name=teamtable_by_name)
            )

    return {
        "schema_version": SCHEMA_VERSION,
        "source": SOURCE_NAME,
        "season": season,
        "competition_type": competition_type,
        "group_id": group_id,
        "championship": championship,
        "title": title,
        "teams": teams,
        "meetings": meetings,
    }


def _split_br_lines(tag: Tag) -> list[str]:
    """Split a tag's text content into cleaned lines separated by ``<br>`` tags."""
    lines: list[str] = []
    chunks: list[str] = []
    for child in tag.children:
        if isinstance(child, Tag) and child.name == "br":
            line = _clean_text("".join(chunks))
            if line:
                lines.append(line)
            chunks = []
        elif isinstance(child, NavigableString):
            chunks.append(str(child))
        elif isinstance(child, Tag):
            chunks.append(child.get_text(" ", strip=True))
    tail = _clean_text("".join(chunks))
    if tail:
        lines.append(tail)
    return lines


def _split_player_name(raw_name: str) -> tuple[str | None, str]:
    """Split click-TT ``'Lastname, Firstname'`` on the first comma."""
    normalized = _clean_text(raw_name)
    if "," in normalized:
        last_part, first_part = normalized.split(",", 1)
        lastname = _clean_text(last_part)
        firstname = _clean_optional_text(first_part)
        return firstname, lastname
    return None, normalized


def _parse_player_cell(cell: Tag) -> list[dict[str, Any]]:
    """Parse singles or doubles player slots from one table cell in DOM order.

    Segments separated by ``<br>`` preserve slot 1 vs slot 2 order even when
    ``nicht anwesend`` appears in either position. An empty/NBSP cell returns ``[]``.
    """
    segments: list[list[Tag | NavigableString]] = [[]]
    for child in cell.children:
        if isinstance(child, Tag) and child.name == "br":
            segments.append([])
        elif isinstance(child, Tag | NavigableString):
            segments[-1].append(child)

    players: list[dict[str, Any]] = []
    for segment in segments:
        anchor: Tag | None = None
        text_parts: list[str] = []
        for node in segment:
            if isinstance(node, Tag):
                if node.name == "a" and anchor is None:
                    anchor = node
                elif anchor is None:
                    nested = node.find("a", href=True)
                    if isinstance(nested, Tag):
                        anchor = nested
                text_parts.append(node.get_text(" ", strip=True))
            else:
                text_parts.append(str(node))

        if anchor is not None:
            href = _attr_str(anchor, "href")
            raw_name = _clean_text(anchor.get_text(" ", strip=True))
            if not raw_name:
                continue
            firstname, lastname = _split_player_name(raw_name)
            is_absent = lastname.lower() == "nicht anwesend"
            players.append(
                {
                    "person_id": None if is_absent else _query_param(href, "person"),
                    "club_id": None if is_absent else _query_param(href, "club"),
                    "firstname": None if is_absent else firstname,
                    "lastname": "nicht anwesend" if is_absent else lastname,
                    "raw_name": raw_name,
                    "is_absent": is_absent,
                }
            )
            continue

        plain_text = _clean_text("".join(text_parts))
        if not plain_text:
            continue
        if plain_text.lower() == "nicht anwesend":
            players.append(
                {
                    "person_id": None,
                    "club_id": None,
                    "firstname": None,
                    "lastname": "nicht anwesend",
                    "raw_name": plain_text,
                    "is_absent": True,
                }
            )
        else:
            logger.warning(
                "clicktt_meeting_report_unlinked_player_text",
                extra={"raw_name": plain_text},
            )
            firstname, lastname = _split_player_name(plain_text)
            players.append(
                {
                    "person_id": None,
                    "club_id": None,
                    "firstname": firstname,
                    "lastname": lastname,
                    "raw_name": plain_text,
                    "is_absent": False,
                }
            )

    return players


def _derive_side_club_id(
    rubbers: list[dict[str, Any]],
    *,
    side_key: str,
    meeting_id: str,
) -> str | None:
    """Derive a team's permanent click-TT ``club_id`` from its player links."""
    club_ids: list[str] = []
    for rubber in rubbers:
        for player in rubber[side_key]:
            club_id = player.get("club_id")
            if isinstance(club_id, str) and club_id not in club_ids:
                club_ids.append(club_id)
    if len(club_ids) > 1:
        logger.warning(
            "clicktt_meeting_report_multiple_club_ids",
            extra={
                "meeting_id": meeting_id,
                "side": side_key,
                "club_ids": club_ids,
            },
        )
    return club_ids[0] if club_ids else None


def _is_full_rubber_table(table: Tag) -> bool:
    for tr in table.find_all("tr"):
        ths = [_clean_text(th.get_text(" ", strip=True)) for th in tr.find_all("th")]
        if "1. Satz" in ths:
            return True
    return False


def _is_stub_summary_table(table: Tag) -> bool:
    for tr in table.find_all("tr"):
        ths = [_clean_text(th.get_text(" ", strip=True)) for th in tr.find_all("th")]
        if ths == ["Heimmannschaft", "Gastmannschaft", "Spiele"]:
            return True
    return False


def _parse_report_h1(
    h1: Tag,
) -> tuple[str, str | None, str | None, str | None, str | None, str | None, str | None]:
    """Extract metadata from ``#content-row1 > h1``.

    Returns ``(title, championship_label, group_name, h1_home, h1_away,
    date_raw, scheduled_time_raw)``.
    """
    title = _clean_text(h1.get_text(" ", strip=True))
    lines = _split_br_lines(h1)
    championship_label = lines[0] if len(lines) >= 1 else None
    group_name = lines[1] if len(lines) >= 2 else None

    tail_source = lines[-1] if lines else title
    dt_match = _H1_DATETIME_RE.search(tail_source)
    if dt_match is None:
        dt_match = _H1_DATETIME_RE.search(title)

    date_raw = dt_match.group("date") if dt_match is not None else None
    scheduled_time_raw = dt_match.group("time") if dt_match is not None else None

    h1_home: str | None = None
    h1_away: str | None = None
    if len(lines) >= 3:
        match_line = lines[2]
        line_dt = _H1_DATETIME_RE.search(match_line)
        teams_part = (
            match_line[: line_dt.start()].strip() if line_dt is not None else match_line
        )
        if " - " in teams_part:
            left, right = teams_part.split(" - ", 1)
            h1_home = _clean_optional_text(left)
            h1_away = _clean_optional_text(right)

    return (
        title,
        championship_label,
        group_name,
        h1_home,
        h1_away,
        date_raw,
        scheduled_time_raw,
    )


def _parse_footer_paragraphs(content_row1: Tag) -> dict[str, Any]:
    """Extract timing, attendance, referees, approval, PDF link, and audit notes."""
    start_time_raw: str | None = None
    end_time_raw: str | None = None
    spectators: int | None = None
    referee_raw: str | None = None
    remarks_raw: str | None = None
    is_approved: bool | None = None
    approval_text: str | None = None
    pdf_href: str | None = None
    last_modified_raw: str | None = None

    for p in content_row1.find_all("p", recursive=False):
        if not isinstance(p, Tag):
            continue
        pdf_anchor = p.find(
            "a", href=lambda h: isinstance(h, str) and "nuDokument" in h
        )
        if isinstance(pdf_anchor, Tag):
            pdf_href = _attr_str(pdf_anchor, "href")
            continue

        text = _clean_text(p.get_text(" ", strip=True))
        if not text:
            continue

        if "Spielbeginn:" in text or "Spielende:" in text:
            begin_match = _SPIELBEGINN_RE.search(text)
            end_match = _SPIELENDE_RE.search(text)
            if begin_match is not None:
                start_time_raw = begin_match.group(1)
            if end_match is not None:
                end_time_raw = end_match.group(1)
        elif text.startswith("Zuschauer-Anzahl:"):
            z_match = _ZUSCHAUER_RE.match(text)
            if z_match is not None:
                spectators = int(z_match.group(1))
        elif text.startswith("Schiedsrichter"):
            referee_raw = text
        elif text.startswith("Bemerkungen:"):
            remarks_raw = _clean_optional_text(text.removeprefix("Bemerkungen:"))
        elif "genehmigt" in text.lower():
            approval_text = text
            is_approved = "nicht genehmigt" not in text.lower()
        elif text.startswith("Letzte Änderung"):
            last_modified_raw = text

    return {
        "start_time_raw": start_time_raw,
        "end_time_raw": end_time_raw,
        "spectators": spectators,
        "referee_raw": referee_raw,
        "remarks_raw": remarks_raw,
        "is_approved": is_approved,
        "approval_text": approval_text,
        "pdf_href": pdf_href,
        "last_modified_raw": last_modified_raw,
    }


def _parse_full_rubber_table(
    table: Tag,
) -> tuple[str | None, str | None, list[dict[str, Any]], dict[str, int | None] | None]:
    """Parse team headers, rubber rows, and totals row from a full report table."""
    home_team_name: str | None = None
    away_team_name: str | None = None
    rubbers: list[dict[str, Any]] = []
    totals: dict[str, int | None] | None = None
    rubber_index = 0

    for tr in table.find_all("tr"):
        ths = tr.find_all("th")
        if ths:
            if len(ths) >= 3:
                home_team_name = _clean_optional_text(ths[1].get_text(" ", strip=True))
                away_team_name = _clean_optional_text(ths[2].get_text(" ", strip=True))
            continue

        tds = tr.find_all("td")
        if not tds:
            continue

        # Divider row (<td colspan="11">&nbsp;</td>)
        if len(tds) == 1:
            continue

        # Totals row: <td colspan="3">&nbsp;</td><td colspan="5">Bälle: H:A</td>...
        row_text = _clean_text(tr.get_text(" ", strip=True))
        if "Bälle:" in row_text or (
            len(tds) < 10 and any(td.get("colspan") is not None for td in tds)
        ):
            baelle_match = _BAELLE_RE.search(row_text)
            balls_home = int(baelle_match.group(1)) if baelle_match else None
            balls_guest = int(baelle_match.group(2)) if baelle_match else None
            sets_pair = (
                _parse_score_pair(tds[-2].get_text(" ", strip=True))
                if len(tds) >= 2
                else None
            )
            matches_pair = (
                _parse_score_pair(tds[-1].get_text(" ", strip=True))
                if len(tds) >= 1
                else None
            )
            totals = {
                "balls_home": balls_home,
                "balls_guest": balls_guest,
                "sets_home": sets_pair[0] if sets_pair else None,
                "sets_guest": sets_pair[1] if sets_pair else None,
                "matches_home": matches_pair[0] if matches_pair else None,
                "matches_guest": matches_pair[1] if matches_pair else None,
            }
            continue

        if len(tds) < 10:
            continue

        match_name = _clean_optional_text(tds[0].get_text(" ", strip=True))
        if not match_name:
            continue

        rubber_index += 1
        game_type = "double" if match_name.upper().startswith("D") else "single"
        home_players = _parse_player_cell(tds[1])
        away_players = _parse_player_cell(tds[2])

        set_pairs = [
            _parse_score_pair(tds[idx].get_text(" ", strip=True)) for idx in range(3, 8)
        ]
        sets_pair = _parse_score_pair(tds[8].get_text(" ", strip=True))
        matches_pair = _parse_score_pair(tds[9].get_text(" ", strip=True))

        played_sets = [pair for pair in set_pairs if pair is not None]
        games_home = sum(pair[0] for pair in played_sets) if played_sets else None
        games_guest = sum(pair[1] for pair in played_sets) if played_sets else None

        sets_home = sets_pair[0] if sets_pair else None
        sets_guest = sets_pair[1] if sets_pair else None
        matches_home = matches_pair[0] if matches_pair else None
        matches_guest = matches_pair[1] if matches_pair else None

        is_played = ((matches_home or 0) + (matches_guest or 0)) > 0 or (
            (sets_home or 0) + (sets_guest or 0)
        ) > 0
        home_wo = any(bool(p["is_absent"]) for p in home_players)
        guest_wo = any(bool(p["is_absent"]) for p in away_players)

        rubbers.append(
            {
                "rubber_index": rubber_index,
                "match_name": match_name,
                "game_type": game_type,
                "home_players": home_players,
                "away_players": away_players,
                "set1_home": set_pairs[0][0] if set_pairs[0] else None,
                "set1_guest": set_pairs[0][1] if set_pairs[0] else None,
                "set2_home": set_pairs[1][0] if set_pairs[1] else None,
                "set2_guest": set_pairs[1][1] if set_pairs[1] else None,
                "set3_home": set_pairs[2][0] if set_pairs[2] else None,
                "set3_guest": set_pairs[2][1] if set_pairs[2] else None,
                "set4_home": set_pairs[3][0] if set_pairs[3] else None,
                "set4_guest": set_pairs[3][1] if set_pairs[3] else None,
                "set5_home": set_pairs[4][0] if set_pairs[4] else None,
                "set5_guest": set_pairs[4][1] if set_pairs[4] else None,
                "sets_home": sets_home,
                "sets_guest": sets_guest,
                "games_home": games_home,
                "games_guest": games_guest,
                "matches_home": matches_home,
                "matches_guest": matches_guest,
                "home_wo": home_wo,
                "guest_wo": guest_wo,
                "is_played": is_played,
            }
        )

    return home_team_name, away_team_name, rubbers, totals


def parse_clicktt_meeting_report(
    html: str,
    *,
    meeting_id: str,
    season: str,
    competition_type: str,
    group_id: str,
    championship: str,
) -> dict[str, Any]:
    """Parse a click-TT ``groupMeetingReport`` HTML page into JSON payload form."""
    soup = BeautifulSoup(html, "html.parser")
    content_row1 = soup.find(id="content-row1")
    if not isinstance(content_row1, Tag):
        raise ApiPayloadError(
            "Missing #content-row1 element in click-TT groupMeetingReport HTML"
        )
    h1 = content_row1.find("h1")
    if not isinstance(h1, Tag):
        raise ApiPayloadError(
            "Missing <h1> heading in click-TT groupMeetingReport HTML"
        )

    (
        title,
        championship_label,
        group_name,
        h1_home,
        h1_away,
        date_raw,
        scheduled_time_raw,
    ) = _parse_report_h1(h1)
    if not title:
        raise ApiPayloadError("Empty <h1> heading in click-TT groupMeetingReport HTML")

    footer = _parse_footer_paragraphs(content_row1)
    result_tables = [
        t
        for t in content_row1.find_all("table", class_="result-set")
        if isinstance(t, Tag)
    ]

    full_table = next((t for t in result_tables if _is_full_rubber_table(t)), None)
    stub_table = next((t for t in result_tables if _is_stub_summary_table(t)), None)

    home_team_name = h1_home
    away_team_name = h1_away
    rubbers: list[dict[str, Any]] = []
    totals: dict[str, int | None] | None = None
    has_rubber_table = False
    is_stub_unplayed = False
    is_login_gated = False

    if full_table is not None:
        has_rubber_table = True
        tbl_home, tbl_away, rubbers, totals = _parse_full_rubber_table(full_table)
        home_team_name = tbl_home or home_team_name
        away_team_name = tbl_away or away_team_name
    elif stub_table is not None:
        data_rows = [tr for tr in stub_table.find_all("tr") if tr.find_all("td")]
        if data_rows:
            tds = data_rows[0].find_all("td")
            if len(tds) >= 3:
                home_team_name = (
                    _clean_optional_text(tds[0].get_text(" ", strip=True))
                    or home_team_name
                )
                away_team_name = (
                    _clean_optional_text(tds[1].get_text(" ", strip=True))
                    or away_team_name
                )
                stub_score = _parse_score_pair(tds[2].get_text(" ", strip=True))
                matches_home = stub_score[0] if stub_score else None
                matches_guest = stub_score[1] if stub_score else None
                totals = {
                    "balls_home": None,
                    "balls_guest": None,
                    "sets_home": None,
                    "sets_guest": None,
                    "matches_home": matches_home,
                    "matches_guest": matches_guest,
                }
                if matches_home == 0 and matches_guest == 0:
                    is_stub_unplayed = True
    else:
        is_login_gated = True

    parsed_date = _parse_german_date(date_raw)
    date_iso = parsed_date.isoformat() if parsed_date is not None else None

    effective_start_str = footer["start_time_raw"] or scheduled_time_raw
    parsed_start_time = _parse_hhmm(effective_start_str)
    start_date_local, start_date_utc = _berlin_iso_pair(parsed_date, parsed_start_time)

    parsed_end_time = _parse_hhmm(footer["end_time_raw"])
    end_date_for_calc = parsed_date
    if (
        parsed_date is not None
        and parsed_start_time is not None
        and parsed_end_time is not None
        and parsed_end_time < parsed_start_time
    ):
        end_date_for_calc = parsed_date + timedelta(days=1)
    end_date_local, end_date_utc = _berlin_iso_pair(end_date_for_calc, parsed_end_time)

    home_club_id = _derive_side_club_id(
        rubbers, side_key="home_players", meeting_id=meeting_id
    )
    away_club_id = _derive_side_club_id(
        rubbers, side_key="away_players", meeting_id=meeting_id
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "source": SOURCE_NAME,
        "meeting_id": meeting_id,
        "season": season,
        "competition_type": competition_type,
        "group_id": group_id,
        "championship": championship,
        "is_login_gated": is_login_gated,
        "is_stub_unplayed": is_stub_unplayed,
        "has_rubber_table": has_rubber_table,
        "header": {
            "title": title,
            "championship_label": championship_label,
            "group_name": group_name,
            "home_team_name": home_team_name,
            "away_team_name": away_team_name,
            "home_club_id": home_club_id,
            "away_club_id": away_club_id,
            "date_raw": date_raw,
            "date_iso": date_iso,
            "scheduled_time_raw": scheduled_time_raw,
            "start_time_raw": footer["start_time_raw"],
            "end_time_raw": footer["end_time_raw"],
            "start_date_local": start_date_local,
            "start_date_utc": start_date_utc,
            "end_date_local": end_date_local,
            "end_date_utc": end_date_utc,
            "spectators": footer["spectators"],
            "referee_raw": footer["referee_raw"],
            "remarks_raw": footer["remarks_raw"],
            "is_approved": footer["is_approved"],
            "approval_text": footer["approval_text"],
            "pdf_href": footer["pdf_href"],
            "last_modified_raw": footer["last_modified_raw"],
            "totals": totals,
        },
        "rubbers": rubbers,
    }
