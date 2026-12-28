"""Strict HTML and XML parsers for DTTB MKTT German National Championships."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from tt_stats.core.clients.germany_dm_routes import (
    GERMANY_DM_TYPE_FOR_CATEGORY,
    GermanyDmCategory,
    validate_germany_dm_category,
    validate_germany_dm_draw_file,
    validate_germany_dm_mktt_id,
    validate_germany_dm_subdir,
    validate_germany_dm_year,
)
from tt_stats.core.clients.http import ApiPayloadError

BERLIN_TZ = ZoneInfo("Europe/Berlin")

_ERROR_TITLE_TOKENS = (
    "404",
    "403",
    "500",
    "502",
    "503",
    "not found",
    "nicht gefunden",
    "seite wurde nicht gefunden",
    "wartung",
    "maintenance",
    "service unavailable",
    "forbidden",
    "bad gateway",
    "internal server error",
    "access denied",
)

_SENIOR_DM_TITLE_RE = re.compile(
    r"^(?:(?P<edition>[1-9][0-9]{0,2})\.\s*)?nationale\s+deutsche\s+meisterschaften\b",
    re.IGNORECASE,
)
_SENIOR_DM_INCLUDE_RE = re.compile(
    r"\b(?:damen|herren|erwachsene)\b",
    re.IGNORECASE,
)
_SENIOR_DM_EXCLUDE_RE = re.compile(
    r"\b(?:jugend|schüler|schueler|senioren|seniorinnen|leistungsklassen|"
    r"mannschaft|mannschaftsmeisterschaft|pokal|mitteldeutsche|norddeutsche|"
    r"südwestdeutsche|suedwestdeutsche|rangliste|u1[13589]|ak\s*\d+)\b",
    re.IGNORECASE,
)

_DE_DATE_FULL_RE = re.compile(r"^([0-3][0-9])\.([01][0-9])\.([12][0-9]{3})$", re.ASCII)
_DE_DATE_SHORT_RE = re.compile(r"^([0-3][0-9])\.([01][0-9])\.?$", re.ASCII)
_DE_DATETIME_RE = re.compile(
    r"^([0-3][0-9])\.([01][0-9])\.([12][0-9]{3})\s+"
    r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])$",
    re.ASCII,
)
_TIME_HHMM_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$", re.ASCII)
_POS_INT_RE = re.compile(r"^[1-9][0-9]{0,5}$", re.ASCII)
_QTTR_RE = re.compile(r"^[1-9][0-9]{2,4}$", re.ASCII)
_SCORE_PAIR_RE = re.compile(r"^([0-9]{1,3})\s*[:\-]\s*([0-9]{1,3})$", re.ASCII)
_GROUP_LINK_RE = re.compile(r"^(?:\./)?(group_[0-9A-Za-z_-]+\.html)$", re.ASCII)
_KO_LINK_RE = re.compile(r"^(?:\./)?(ko_type_([12])_0_0\.html)$", re.ASCII)
_GROUP_HEADING_RE = re.compile(r"gruppe\s+([A-Za-z0-9]+)", re.IGNORECASE | re.ASCII)
_BROKEN_TR_TD_RE = re.compile(r"</tr\s*>\s*<td\b", re.IGNORECASE | re.ASCII)
_XML_DANGEROUS_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE | re.ASCII)
_WS_RE = re.compile(r"\s+")
_GROUP_SAN_RE = re.compile(r"[^0-9A-Za-z]+", re.ASCII)

_BYE_TOKENS = frozenset(
    {
        "",
        "-",
        "--",
        "freilos",
        "bye",
        "unbekannt",
        "spielfrei",
        "n.n.",
        "nn",
        "tbd",
    }
)

_WALKOVER_RE = re.compile(
    r"(?:\bkampflos\b|\bnicht\s+angetreten\b|\bverzicht\b|"
    r"\bw\.?\s*/?\s*o\.?\b|\bk\.?\s*a\.?\b|\bn\.?\s*a\.?\b|"
    r"\bo\.?\s*k\.?\b|\bo\.?\s*sp\.?\b)",
    re.IGNORECASE,
)
_RETIREMENT_RE = re.compile(
    r"(?:\baufgabe\b|\baufg\.?\b|\bret\.?\b|\bretired\b)",
    re.IGNORECASE,
)
_INJURY_RE = re.compile(
    r"(?:\bverletzt\b|\bverletzung\b|\binj\.?\b|\binjury\b)",
    re.IGNORECASE,
)
_DISQ_RE = re.compile(
    r"(?:\bdisq\.?\b|\bdsq\b|\bdisqualifiziert\b)",
    re.IGNORECASE,
)

_KO_ROUND_BY_FROM_FINAL: dict[int, tuple[str, str, int, str]] = {
    0: ("F", "Final", 90, "Finale"),
    1: ("SF", "Semifinal", 80, "Halbfinale"),
    2: ("QF", "Quarterfinal", 70, "Viertelfinale"),
    3: ("R16", "Round of 16", 60, "Achtelfinale"),
    4: ("R32", "Round of 32", 50, "32er Runde"),
    5: ("R64", "Round of 64", 40, "64er Runde"),
}


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return _WS_RE.sub(" ", value.replace("\xa0", " ")).strip()


def _check_not_error_page(html: str, *, context: str) -> BeautifulSoup:
    """Parse HTML and fail loudly on localized German/English error shells."""
    if not isinstance(html, str) or not html.strip():
        raise ApiPayloadError(f"Empty HTML document while parsing {context}")
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.find("title")
    title_text = _clean_text(title_tag.get_text(" ") if title_tag else "").lower()
    for token in _ERROR_TITLE_TOKENS:
        if token in title_text:
            raise ApiPayloadError(
                f"Unexpected error/maintenance HTML page while parsing {context}: "
                f"title={title_text!r}"
            )
    return soup


def _parse_de_date_full(raw: str) -> date | None:
    match = _DE_DATE_FULL_RE.fullmatch(_clean_text(raw))
    if match is None:
        return None
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_de_date_short(raw: str, *, reference_date: date) -> date | None:
    cleaned = _clean_text(raw)
    full = _parse_de_date_full(cleaned)
    if full is not None:
        return full
    match = _DE_DATE_SHORT_RE.fullmatch(cleaned)
    if match is None:
        return None
    day, month = int(match.group(1)), int(match.group(2))
    candidates: list[date] = []
    for year in (reference_date.year - 1, reference_date.year, reference_date.year + 1):
        try:
            candidates.append(date(year, month, day))
        except ValueError:
            continue
    if not candidates:
        return None
    return min(candidates, key=lambda d: abs((d - reference_date).days))


def _parse_time_hhmm(raw: str) -> str | None:
    cleaned = _clean_text(raw)
    match = _TIME_HHMM_RE.fullmatch(cleaned)
    if match is None:
        return None
    return f"{match.group(1)}:{match.group(2)}"


def _parse_positive_int(raw: str) -> int | None:
    cleaned = _clean_text(raw)
    if not _POS_INT_RE.fullmatch(cleaned):
        return None
    return int(cleaned)


def _is_bye_name(raw: str) -> bool:
    return _clean_text(raw).lower() in _BYE_TOKENS


def _normalize_score_pair(raw: str) -> tuple[str | None, int | None, int | None]:
    cleaned = _clean_text(raw)
    match = _SCORE_PAIR_RE.fullmatch(cleaned)
    if match is None:
        return None, None, None
    p1 = int(match.group(1))
    p2 = int(match.group(2))
    return f"{p1}-{p2}", p1, p2


def is_nonzero_score_token(value: object) -> bool:
    """Return True only for a non-zero integer or numeric score string."""
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value > 0
    if isinstance(value, str):
        cleaned = _clean_text(value)
        if not cleaned or cleaned == "0":
            return False
        if _POS_INT_RE.fullmatch(cleaned):
            return int(cleaned) > 0
        norm, p1, p2 = _normalize_score_pair(cleaned)
        if norm is not None and p1 is not None and p2 is not None:
            return (p1 > 0) or (p2 > 0)
        return False
    return False


def has_nonzero_overall_score(value: object) -> bool:
    """Return True when an overall match score holds at least one non-zero side."""
    if not isinstance(value, str):
        return False
    norm, p1, p2 = _normalize_score_pair(value)
    return norm is not None and p1 is not None and p2 is not None and (p1 > 0 or p2 > 0)


def has_nonzero_game_score(value: object) -> bool:
    """Return True when a game score token holds at least one non-zero point."""
    return has_nonzero_overall_score(value)


def count_decided_matches(payload: Mapping[str, Any]) -> int:
    """Count decided non-bye matches in a parsed draw payload for overwrite guards.

    Treats ``None``, ``""``, ``"0"``, ``0``, and ``"0-0"`` uniformly as
    unscored so blank schedule stubs never overwrite landed results.
    """
    matches = payload.get("matches")
    if not isinstance(matches, list):
        return 0
    count = 0
    for item in matches:
        if not isinstance(item, Mapping):
            continue
        if item.get("is_bye") is True:
            continue
        if item.get("game_state") != "Finished":
            continue
        if item.get("is_walkover") is True:
            count += 1
            continue
        if item.get("result_hint") in {"WO", "RET", "INJ", "DSQ", "DNS"}:
            count += 1
            continue
        if has_nonzero_overall_score(item.get("overall_score_raw")):
            count += 1
            continue
        raw_games = item.get("game_scores_raw")
        if isinstance(raw_games, list) and any(
            has_nonzero_game_score(tok) for tok in raw_games
        ):
            count += 1
    return count


def _detect_result_hint(text: str) -> str | None:
    if not text:
        return None
    if _DISQ_RE.search(text):
        return "DSQ"
    if _INJURY_RE.search(text):
        return "INJ"
    if _RETIREMENT_RE.search(text):
        return "RET"
    if _WALKOVER_RE.search(text):
        return "WO"
    return None


def _classify_klasse(raw_klasse: str) -> GermanyDmCategory | None:
    """Map MKTT German class label to senior singles ``'MS'`` or ``'WS'``."""
    cleaned = _clean_text(raw_klasse).lower()
    if "doppel" in cleaned or "mixed" in cleaned:
        return None
    if cleaned in {"erwachsene", "herren", "herren einzel", "erwachsene einzel"}:
        return "MS"
    if cleaned in {"damen", "damen einzel"}:
        return "WS"
    return None


def _map_schedule_round_code(raw_round: str) -> str | None:
    """Map an MKTT German KO round label from ``zeitplan.html`` to round_code."""
    cleaned = _clean_text(raw_round).lower()
    if not cleaned:
        return None
    if "64" in cleaned:
        return "R64"
    if "32" in cleaned or "sechzehntelfinale" in cleaned or cleaned == "1. runde":
        return "R32"
    if "achtelfinale" in cleaned or "16er" in cleaned:
        return "R16"
    if "viertelfinale" in cleaned:
        return "QF"
    if "halbfinale" in cleaned:
        return "SF"
    if "platz 3" in cleaned or "3. platz" in cleaned:
        return "BRONZE"
    if "finale" in cleaned:
        return "F"
    return None


def _sanitize_group_token(label: str) -> str:
    cleaned = _GROUP_SAN_RE.sub("", _clean_text(label).upper())
    return cleaned or "X"


def is_senior_dm_title(title: str) -> bool:
    """Return True only for senior Nationale Deutsche Meisterschaften titles."""
    cleaned = _clean_text(title)
    if not cleaned:
        return False
    if _SENIOR_DM_TITLE_RE.search(cleaned) is None:
        return False
    if _SENIOR_DM_INCLUDE_RE.search(cleaned) is None:
        return False
    return _SENIOR_DM_EXCLUDE_RE.search(cleaned) is None


def parse_archive_index(html: str) -> list[dict[str, Any]]:
    """Parse senior German National Championships rows from ``index.php``."""
    soup = _check_not_error_page(html, context="mktt/index.php")
    tables = soup.find_all("table", class_="mktt_turnierliste")
    if not tables:
        raise ApiPayloadError("No mktt_turnierliste tables found on mktt/index.php")

    editions: list[dict[str, Any]] = []
    seen_mktt_ids: set[str] = set()
    seen_years: dict[int, str] = {}

    for table in tables:
        for tr in table.find_all("tr"):
            tds = tr.find_all("td", recursive=False)
            if len(tds) < 3:
                continue
            raw_date = _clean_text(tds[0].get_text(" "))
            link = tds[1].find("a", href=True)
            if link is None:
                continue
            title = _clean_text(link.get_text(" "))
            if not is_senior_dm_title(title):
                continue

            start_dt = _parse_de_date_full(raw_date)
            if start_dt is None:
                raise ApiPayloadError(
                    f"Invalid start date {raw_date!r} for DM edition {title!r}"
                )

            href = str(link["href"])
            qs = parse_qs(urlparse(href).query)
            raw_ids = qs.get("mkttid")
            if not raw_ids:
                raise ApiPayloadError(
                    f"Missing mkttid query parameter in link {href!r} for {title!r}"
                )
            try:
                mktt_id = validate_germany_dm_mktt_id(raw_ids[0].strip())
            except ValueError as error:
                raise ApiPayloadError(str(error)) from error

            if mktt_id in seen_mktt_ids:
                continue
            seen_mktt_ids.add(mktt_id)

            event_year = validate_germany_dm_year(start_dt.year)
            if event_year in seen_years:
                raise ApiPayloadError(
                    f"Duplicate Germany DM event_year {event_year} on index.php: "
                    f"{seen_years[event_year]!r} and {mktt_id!r}"
                )
            seen_years[event_year] = mktt_id

            title_match = _SENIOR_DM_TITLE_RE.search(title)
            edition_number = (
                int(title_match.group("edition"))
                if title_match is not None and title_match.group("edition")
                else None
            )
            city = _clean_text(tds[2].get_text(" "))
            if not city:
                raise ApiPayloadError(
                    f"Missing city for DM edition {event_year} ({mktt_id})"
                )

            editions.append(
                {
                    "event_year": event_year,
                    "mktt_id": mktt_id,
                    "edition_number": edition_number,
                    "edition_label": title,
                    "city": city,
                    "start_date": start_dt.isoformat(),
                }
            )

    if not editions:
        raise ApiPayloadError("No senior German National Championships found on index")

    editions.sort(key=lambda item: int(item["event_year"]))
    return editions


def parse_subdir_response(text: str, *, mktt_id: str) -> str:
    """Parse and strictly validate the subdirectory returned by ``getSubdir.php``."""
    cleaned = _clean_text(text)
    if not cleaned:
        raise ApiPayloadError(f"Empty getSubdir.php response for mktt_id={mktt_id!r}")
    lowered = cleaned.lower()
    if "<html" in lowered or any(tok in lowered for tok in _ERROR_TITLE_TOKENS):
        raise ApiPayloadError(
            f"Unexpected HTML/error body from getSubdir.php for mktt_id={mktt_id!r}"
        )
    try:
        return validate_germany_dm_subdir(cleaned)
    except ValueError as error:
        raise ApiPayloadError(
            f"Invalid subdir from getSubdir.php for mktt_id={mktt_id!r}: {error}"
        ) from error


def parse_turnierinfo_xml(xml_text: str) -> dict[str, Any]:
    """Parse ``turnierinfo.xml`` safely without DTD or entity expansion."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ApiPayloadError("Empty turnierinfo.xml response")
    if _XML_DANGEROUS_RE.search(xml_text) is not None:
        raise ApiPayloadError("Rejected turnierinfo.xml containing DOCTYPE or ENTITY")
    try:
        # DTD/ENTITY declarations are rejected above on allowlisted static XML.
        root = ET.fromstring(xml_text.strip())  # noqa: S314
    except ET.ParseError as error:
        raise ApiPayloadError(f"Malformed turnierinfo.xml: {error}") from error

    def _tag_text(name: str) -> str:
        child = root.find(name)
        return _clean_text(child.text if child is not None else "")

    raw_id = _tag_text("id")
    turniername = _tag_text("turniername")
    raw_datum = _tag_text("datum")
    ort = _tag_text("ort")
    raw_update = _tag_text("update")

    if not turniername:
        raise ApiPayloadError("turnierinfo.xml missing <turniername>")
    if not raw_datum:
        raise ApiPayloadError("turnierinfo.xml missing <datum>")
    try:
        start_dt = date.fromisoformat(raw_datum)
    except ValueError as error:
        raise ApiPayloadError(
            f"Invalid ISO <datum> in turnierinfo.xml: {raw_datum!r}"
        ) from error

    last_updated_iso: str | None = None
    last_updated_date: str | None = None
    if raw_update:
        upd_match = _DE_DATETIME_RE.fullmatch(raw_update)
        if upd_match is not None:
            try:
                local_dt = datetime(
                    int(upd_match.group(3)),
                    int(upd_match.group(2)),
                    int(upd_match.group(1)),
                    int(upd_match.group(4)),
                    int(upd_match.group(5)),
                    int(upd_match.group(6)),
                    tzinfo=BERLIN_TZ,
                )
            except ValueError:
                local_dt = None
            if local_dt is not None:
                last_updated_iso = local_dt.isoformat()
                last_updated_date = local_dt.date().isoformat()

    return {
        "xml_id": raw_id or None,
        "edition_label": turniername,
        "start_date": start_dt.isoformat(),
        "city": ort or None,
        "update_raw": raw_update or None,
        "last_updated_at": last_updated_iso,
        "last_updated_date": last_updated_date,
    }


def parse_type_navigation(
    html: str,
    *,
    category: GermanyDmCategory,
) -> dict[str, Any]:
    """Extract linked senior singles group and KO HTML files from a type/KO page."""
    validated_category = validate_germany_dm_category(category)
    expected_type = GERMANY_DM_TYPE_FOR_CATEGORY[validated_category]
    soup = _check_not_error_page(html, context=f"type_{expected_type}.html")

    content = soup.find(id="mktt_Content_up")
    scope: Tag | BeautifulSoup = content if isinstance(content, Tag) else soup

    groups: list[dict[str, str]] = []
    seen_groups: set[str] = set()
    ko_files: list[str] = []
    seen_ko: set[str] = set()

    for link in scope.find_all("a", href=True):
        href = str(link["href"]).strip()
        group_match = _GROUP_LINK_RE.fullmatch(href)
        if group_match is not None:
            fname = validate_germany_dm_draw_file(group_match.group(1))
            if fname in seen_groups:
                continue
            seen_groups.add(fname)
            link_text = _clean_text(link.get_text(" "))
            heading_match = _GROUP_HEADING_RE.search(link_text)
            label = (
                heading_match.group(1).upper()
                if heading_match is not None
                else fname.removesuffix(".html").removeprefix("group_").upper()
            )
            groups.append({"draw_file": fname, "group_label": label})
            continue

        ko_match = _KO_LINK_RE.fullmatch(href)
        if ko_match is not None and int(ko_match.group(2)) == expected_type:
            fname = validate_germany_dm_draw_file(ko_match.group(1))
            if fname not in seen_ko:
                seen_ko.add(fname)
                ko_files.append(fname)

    if not ko_files:
        ko_files.append(f"ko_type_{expected_type}_0_0.html")

    return {
        "category": validated_category,
        "groups": groups,
        "ko_files": ko_files,
    }


def parse_starters_page(html: str, *, event_year: int) -> dict[str, Any]:
    """Parse senior singles entrants (MS and WS) from ``starters.html``."""
    validated_year = validate_germany_dm_year(event_year)
    soup = _check_not_error_page(html, context=f"{validated_year}/starters.html")

    players: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int]] = set()
    found_singles_sections: set[str] = set()

    for span in soup.find_all("span", class_="mktt_grouptype"):
        heading = _clean_text(span.get_text(" "))
        section_label = heading.split(":", 1)[0].strip()
        category = _classify_klasse(section_label)
        if category is None:
            continue
        found_singles_sections.add(category)
        gender = "M" if category == "MS" else "F"

        table = span.find_next_sibling("table", class_="mktt_active_tables")
        if table is None:
            continue

        for tr in table.find_all("tr"):
            tds = tr.find_all("td", recursive=False)
            if len(tds) != 5:
                continue
            starter_no = _parse_positive_int(tds[0].get_text(" "))
            if starter_no is None:
                raise ApiPayloadError(
                    f"Invalid starter number {tds[0].get_text(' ')!r} in "
                    f"{validated_year}/starters.html ({category})"
                )
            surname = _clean_text(tds[1].get_text(" "))
            given_name = _clean_text(tds[2].get_text(" "))
            if not surname and not given_name:
                continue
            club_raw = _clean_text(tds[3].get_text(" "))
            club_name = club_raw if club_raw and club_raw not in {"-", "--"} else None
            qttr_raw = _clean_text(tds[4].get_text(" "))
            qttr_value = int(qttr_raw) if _QTTR_RE.fullmatch(qttr_raw) else None

            if (category, starter_no) in seen_keys:
                raise ApiPayloadError(
                    f"Duplicate starter ({category}, {starter_no}) in "
                    f"{validated_year}/starters.html"
                )
            seen_keys.add((category, starter_no))

            display_name_comma = (
                f"{surname}, {given_name}"
                if surname and given_name
                else surname or given_name
            )
            full_name = (
                f"{given_name} {surname}"
                if given_name and surname
                else surname or given_name
            )
            players.append(
                {
                    "player_id": f"{validated_year}:{gender}:{starter_no}",
                    "starter_no": starter_no,
                    "category": category,
                    "gender": gender,
                    "surname": surname or None,
                    "given_name": given_name or None,
                    "display_name_comma": display_name_comma,
                    "full_name": full_name,
                    "club_name": club_name,
                    "qttr_value": qttr_value,
                }
            )

    if not found_singles_sections:
        raise ApiPayloadError(
            f"No senior singles sections found in {validated_year}/starters.html"
        )

    return {
        "event_year": validated_year,
        "players": players,
    }


def _parse_schedule_table(
    table: Tag,
    *,
    event_year: int,
    reference_date: date,
    slot_source: str,
    category_filter: GermanyDmCategory | None = None,
) -> list[dict[str, Any]]:
    slots: list[dict[str, Any]] = []
    for tr in table.find_all("tr"):
        tds = tr.find_all("td", recursive=False)
        if len(tds) not in {7, 8}:
            continue
        raw_date = _clean_text(tds[0].get_text(" "))
        raw_time = _clean_text(tds[1].get_text(" "))
        raw_klasse = _clean_text(tds[2].get_text(" "))
        category = _classify_klasse(raw_klasse)
        if category is None:
            continue
        if category_filter is not None and category != category_filter:
            continue

        match_dt = _parse_de_date_short(raw_date, reference_date=reference_date)
        if match_dt is None:
            continue
        start_time = _parse_time_hhmm(raw_time)

        if len(tds) == 8:
            group_label = _clean_text(tds[3].get_text(" ")).upper()
            round_label_de = _clean_text(tds[4].get_text(" "))
            p1_name = _clean_text(tds[5].get_text(" "))
            p2_name = _clean_text(tds[6].get_text(" "))
            table_num = _parse_positive_int(tds[7].get_text(" "))
            if group_label:
                stage = "group"
                round_code = "GROUP"
            else:
                stage = "ko"
                round_code = _map_schedule_round_code(round_label_de) or ""
        else:
            group_label = ""
            round_label_de = _clean_text(tds[3].get_text(" "))
            p1_name = _clean_text(tds[4].get_text(" "))
            p2_name = _clean_text(tds[5].get_text(" "))
            table_num = _parse_positive_int(tds[6].get_text(" "))
            stage = "ko"
            round_code = _map_schedule_round_code(round_label_de) or ""

        if not round_code or _is_bye_name(p1_name) or _is_bye_name(p2_name):
            continue

        slots.append(
            {
                "event_year": event_year,
                "category": category,
                "stage": stage,
                "group_label": group_label or None,
                "round_label_de": round_label_de or None,
                "round_code": round_code,
                "p1_name_raw": p1_name,
                "p2_name_raw": p2_name,
                "match_date": match_dt.isoformat(),
                "start_time_local": start_time,
                "table_number": table_num,
                "slot_source": slot_source,
            }
        )
    return slots


def parse_schedule_page(
    html: str,
    *,
    event_year: int,
    reference_date: date,
) -> dict[str, Any]:
    """Parse senior singles schedule slots from ``zeitplan.html``."""
    validated_year = validate_germany_dm_year(event_year)
    repaired = _BROKEN_TR_TD_RE.sub("</tr><tr><td", html)
    soup = _check_not_error_page(repaired, context=f"{validated_year}/zeitplan.html")

    schedule_tables: list[Tag] = []
    for table in soup.find_all("table", class_="mktt_group_single_results"):
        headers = {_clean_text(th.get_text(" ")).lower() for th in table.find_all("th")}
        if "datum" in headers and "klasse" in headers:
            schedule_tables.append(table)

    if not schedule_tables:
        raise ApiPayloadError(
            f"No Zeitplan schedule table found in {validated_year}/zeitplan.html"
        )

    slots: list[dict[str, Any]] = []
    for table in schedule_tables:
        slots.extend(
            _parse_schedule_table(
                table,
                event_year=validated_year,
                reference_date=reference_date,
                slot_source="zeitplan",
            )
        )

    return {
        "event_year": validated_year,
        "slots": slots,
    }


def _parse_game_score_tokens(raw_tokens: list[str]) -> tuple[list[str], str | None]:
    """Normalize per-game score tokens and capture any embedded default hint."""
    normalized: list[str] = []
    hint: str | None = None
    for raw in raw_tokens:
        cleaned = _clean_text(raw)
        if not cleaned or cleaned in {"-", "--"}:
            continue
        token_hint = _detect_result_hint(cleaned)
        if token_hint is not None:
            if hint is None:
                hint = token_hint
            normalized.append(cleaned)
            continue
        norm, _p1, _p2 = _normalize_score_pair(cleaned)
        if norm is not None:
            normalized.append(norm)
        else:
            normalized.append(cleaned)
    return normalized, hint


def parse_group_page(
    html: str,
    *,
    event_year: int,
    category: GermanyDmCategory,
    draw_file: str,
    reference_date: date | None = None,
    group_label_hint: str | None = None,
) -> dict[str, Any]:
    """Parse one MKTT group detail page (``group_*.html``) into matches and slots."""
    validated_year = validate_germany_dm_year(event_year)
    validated_category = validate_germany_dm_category(category)
    validated_file = validate_germany_dm_draw_file(draw_file)

    repaired = _BROKEN_TR_TD_RE.sub("</tr><tr><td", html)
    soup = _check_not_error_page(repaired, context=f"{validated_year}/{validated_file}")

    group_label: str | None = None
    group_td = soup.find("td", class_="mktt_gruppenname")
    if group_td is not None:
        m_grp = _GROUP_HEADING_RE.search(_clean_text(group_td.get_text(" ")))
        if m_grp is not None:
            group_label = m_grp.group(1).upper()
    if not group_label and group_label_hint:
        group_label = _clean_text(group_label_hint).upper()
    if not group_label:
        group_label = (
            validated_file.removesuffix(".html").removeprefix("group_").upper()
        )

    results_table: Tag | None = None
    embedded_schedule_table: Tag | None = None
    for table in soup.find_all("table", class_="mktt_group_single_results"):
        headers = {_clean_text(th.get_text(" ")).lower() for th in table.find_all("th")}
        if any("einzels" in h or "sätze" in h or "saetze" in h for h in headers):
            results_table = table
        elif "datum" in headers and "tisch" in headers:
            embedded_schedule_table = table

    if results_table is None:
        raise ApiPayloadError(
            f"No group match results table found in {validated_year}/{validated_file}"
        )

    matches: list[dict[str, Any]] = []
    match_ordinal = 0
    group_token = _sanitize_group_token(group_label)

    for tr in results_table.find_all("tr"):
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 6:
            continue
        match_ordinal += 1
        group_round = _parse_positive_int(tds[0].get_text(" "))
        result_time = _parse_time_hhmm(tds[1].get_text(" "))
        p1_raw = _clean_text(tds[2].get_text(" "))
        p2_raw = _clean_text(tds[3].get_text(" "))
        games_cell = _clean_text(tds[4].get_text(" "))
        sets_cell = _clean_text(tds[5].get_text(" "))

        is_bye = _is_bye_name(p1_raw) or _is_bye_name(p2_raw)
        raw_split = [
            part for part in re.split(r"\s*\|\s*|\n+", games_cell) if part.strip()
        ]
        game_scores_raw, game_hint = _parse_game_score_tokens(raw_split)
        overall_norm, ov1, ov2 = _normalize_score_pair(sets_cell)
        overall_score_raw = (
            overall_norm if overall_norm is not None else (sets_cell or None)
        )
        sets_hint = _detect_result_hint(sets_cell)
        result_hint = sets_hint or game_hint

        all_zero_games = bool(game_scores_raw) and all(
            tok == "0-0" for tok in game_scores_raw
        )
        has_real_overall = ov1 is not None and ov2 is not None and (ov1 > 0 or ov2 > 0)
        has_real_games = any(has_nonzero_game_score(tok) for tok in game_scores_raw)

        is_walkover = (result_hint == "WO") or (has_real_overall and all_zero_games)
        is_double_walkover = False
        if is_walkover and not has_real_overall:
            is_double_walkover = True

        if (
            is_bye
            or is_walkover
            or result_hint is not None
            or has_real_overall
            or has_real_games
        ):
            game_state = "Finished"
        else:
            game_state = "Scheduled"

        winner_side_hint: int | None = None
        if ov1 is not None and ov2 is not None and ov1 != ov2:
            winner_side_hint = 1 if ov1 > ov2 else 2

        matches.append(
            {
                "match_key": f"{validated_category}:G{group_token}:M{match_ordinal}",
                "category": validated_category,
                "stage": "group",
                "group_label": group_label,
                "group_round": group_round,
                "match_ordinal": match_ordinal,
                "round_code": "GROUP",
                "round_label_de": f"Gruppe {group_label}",
                "p1_name_raw": None if _is_bye_name(p1_raw) else p1_raw,
                "p2_name_raw": None if _is_bye_name(p2_raw) else p2_raw,
                "game_state": game_state,
                "is_bye": is_bye,
                "is_walkover": is_walkover,
                "is_double_walkover": is_double_walkover,
                "result_hint": result_hint,
                "winner_side_hint": winner_side_hint,
                "overall_score_raw": overall_score_raw,
                "game_scores_raw": game_scores_raw,
                "result_time_local": result_time,
            }
        )

    embedded_slots: list[dict[str, Any]] = []
    if embedded_schedule_table is not None and reference_date is not None:
        embedded_slots = _parse_schedule_table(
            embedded_schedule_table,
            event_year=validated_year,
            reference_date=reference_date,
            slot_source="group_page",
            category_filter=validated_category,
        )

    return {
        "event_year": validated_year,
        "category": validated_category,
        "stage": "group",
        "draw_file": validated_file,
        "group_label": group_label,
        "draw_size": None,
        "matches": matches,
        "schedule_slots": embedded_slots,
    }


def parse_ko_page(
    html: str,
    *,
    event_year: int,
    category: GermanyDmCategory,
    draw_file: str,
) -> dict[str, Any]:
    """Parse one MKTT KO bracket page (``ko_type_[12]_0_0.html``).

    Verified against live 2021 (32-draw) and 2026 (16-draw) brackets: both the
    overall score (``A : B``) and every line in the ``title="..."`` tooltip are
    ordered ``Top bracket player (P1) : Bottom bracket player (P2)``.
    """
    validated_year = validate_germany_dm_year(event_year)
    validated_category = validate_germany_dm_category(category)
    validated_file = validate_germany_dm_draw_file(draw_file)

    soup = _check_not_error_page(html, context=f"{validated_year}/{validated_file}")
    ko_div = soup.find("div", id=re.compile(r"^KO\d+$", re.IGNORECASE | re.ASCII))
    ko_table = ko_div.find("table") if isinstance(ko_div, Tag) else None
    if ko_table is None:
        for table in soup.find_all("table"):
            if table.find("span", class_="mktt_ko_ergebnisse") is not None:
                ko_table = table
                break
    if ko_table is None:
        raise ApiPayloadError(
            f"No KO bracket table found in {validated_year}/{validated_file}"
        )

    trs = ko_table.find_all("tr")
    grid: list[list[Tag]] = [tr.find_all("td", recursive=False) for tr in trs]
    if not grid:
        raise ApiPayloadError(
            f"Empty KO bracket grid in {validated_year}/{validated_file}"
        )

    ncols = max(len(row) for row in grid)
    num_rounds = ncols - 1
    if num_rounds < 1 or num_rounds > 6:
        raise ApiPayloadError(
            f"Unsupported KO bracket column count ({ncols}) in "
            f"{validated_year}/{validated_file}"
        )
    draw_size = 2**num_rounds
    expected_rows = 2 * draw_size - 1
    if len(grid) < expected_rows:
        raise ApiPayloadError(
            f"KO bracket grid has {len(grid)} rows, expected >= {expected_rows} "
            f"for {draw_size}-draw in {validated_year}/{validated_file}"
        )

    matches: list[dict[str, Any]] = []
    for col in range(num_rounds):
        rounds_from_final = num_rounds - 1 - col
        round_code, _round_name, _round_order, round_label_de = _KO_ROUND_BY_FROM_FINAL[
            rounds_from_final
        ]
        half = 2**col
        start_row = (2 ** (col + 1)) - 1
        step = 2 ** (col + 2)
        matches_in_round = 2**rounds_from_final

        for m_idx in range(matches_in_round):
            r_idx = start_row + m_idx * step
            slot_no = m_idx + 1

            p1_td = grid[r_idx - half][col] if col < len(grid[r_idx - half]) else None
            p2_td = grid[r_idx + half][col] if col < len(grid[r_idx + half]) else None
            score_td = grid[r_idx][col] if col < len(grid[r_idx]) else None
            adv_td = grid[r_idx][col + 1] if (col + 1) < len(grid[r_idx]) else None

            p1_raw = _clean_text(p1_td.get_text(" ") if p1_td is not None else "")
            p2_raw = _clean_text(p2_td.get_text(" ") if p2_td is not None else "")
            adv_raw = _clean_text(adv_td.get_text(" ") if adv_td is not None else "")

            p1_bold = (
                p1_td is not None
                and p1_td.find("span", class_="mktt_kowinner") is not None
            )
            p2_bold = (
                p2_td is not None
                and p2_td.find("span", class_="mktt_kowinner") is not None
            )

            score_span = (
                score_td.find("span", class_="mktt_ko_ergebnisse")
                if score_td is not None
                else None
            )
            raw_score_text = _clean_text(
                score_span.get_text(" ")
                if score_span is not None
                else (score_td.get_text(" ") if score_td is not None else "")
            )
            raw_title = (
                str(score_span.get("title") or "") if score_span is not None else ""
            )

            p1_is_bye = _is_bye_name(p1_raw)
            p2_is_bye = _is_bye_name(p2_raw)
            both_empty = p1_is_bye and p2_is_bye
            # Skip completely unpopulated future bracket slots in live tournaments.
            if both_empty and not raw_score_text and not adv_raw:
                continue

            is_bye = p1_is_bye or p2_is_bye
            raw_game_lines = [ln.strip() for ln in raw_title.splitlines() if ln.strip()]
            game_scores_raw, game_hint = _parse_game_score_tokens(raw_game_lines)
            overall_norm, ov1, ov2 = _normalize_score_pair(raw_score_text)
            overall_score_raw = (
                overall_norm if overall_norm is not None else (raw_score_text or None)
            )
            score_hint = _detect_result_hint(raw_score_text)
            result_hint = score_hint or game_hint

            winner_side_hint: int | None = None
            if p1_bold and not p2_bold:
                winner_side_hint = 1
            elif p2_bold and not p1_bold:
                winner_side_hint = 2
            elif adv_raw and not _is_bye_name(adv_raw):
                if not p1_is_bye and adv_raw == p1_raw:
                    winner_side_hint = 1
                elif not p2_is_bye and adv_raw == p2_raw:
                    winner_side_hint = 2
            elif ov1 is not None and ov2 is not None and ov1 != ov2:
                winner_side_hint = 1 if ov1 > ov2 else 2

            all_zero_games = bool(game_scores_raw) and all(
                tok == "0-0" for tok in game_scores_raw
            )
            has_real_overall = (
                ov1 is not None and ov2 is not None and (ov1 > 0 or ov2 > 0)
            )
            has_real_games = any(has_nonzero_game_score(tok) for tok in game_scores_raw)
            advanced_without_score = (
                not is_bye
                and not raw_score_text
                and not game_scores_raw
                and winner_side_hint is not None
            )

            is_walkover = (
                (result_hint == "WO")
                or (has_real_overall and all_zero_games)
                or advanced_without_score
            )
            is_double_walkover = (
                not is_bye
                and is_walkover
                and not has_real_overall
                and winner_side_hint is None
            )

            if is_bye:
                game_state = "Finished" if (adv_raw or raw_score_text) else "Scheduled"
            elif (
                is_walkover
                or result_hint is not None
                or has_real_overall
                or has_real_games
            ):
                game_state = "Finished"
            else:
                game_state = "Scheduled"

            matches.append(
                {
                    "match_key": f"{validated_category}:{round_code}:M{slot_no}",
                    "category": validated_category,
                    "stage": "ko",
                    "group_label": None,
                    "group_round": None,
                    "match_ordinal": slot_no,
                    "round_code": round_code,
                    "round_label_de": round_label_de,
                    "p1_name_raw": None if p1_is_bye else p1_raw,
                    "p2_name_raw": None if p2_is_bye else p2_raw,
                    "advancing_name_raw": None if _is_bye_name(adv_raw) else adv_raw,
                    "game_state": game_state,
                    "is_bye": is_bye,
                    "is_walkover": is_walkover,
                    "is_double_walkover": is_double_walkover,
                    "result_hint": result_hint,
                    "winner_side_hint": winner_side_hint,
                    "overall_score_raw": overall_score_raw,
                    "game_scores_raw": game_scores_raw,
                    "result_time_local": None,
                }
            )

    return {
        "event_year": validated_year,
        "category": validated_category,
        "stage": "ko",
        "draw_file": validated_file,
        "group_label": None,
        "draw_size": draw_size,
        "matches": matches,
        "schedule_slots": [],
    }
