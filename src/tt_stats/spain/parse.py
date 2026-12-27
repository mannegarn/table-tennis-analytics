"""HTML parsers for Spanish RFETM Superdivision pages (``resultados.rfetm.es``).

Every parser uses ``BeautifulSoup(..., "html.parser")`` and enforces strict
structural markers, home/away inner-table alignment, PII stripping on club
pages, and generic HTML ``rowspan`` grid expansion on player history pages.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from typing import Any
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup, Tag

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.spain_routes import (
    MAX_SPAIN_TEAM_ID,
    SPAIN_SUPERDIVISION_LIGA_IDS,
    decode_spain_liga_code,
    validate_spain_grupo,
    validate_spain_jornada,
    validate_spain_lic,
    validate_spain_liga_code,
    validate_spain_liga_id,
    validate_spain_lunes_semana,
    validate_spain_season,
    validate_spain_sexo,
    validate_spain_subgrupo,
    validate_spain_team_id,
    validate_spain_tempo_b64,
)

_DROPDOWN_SEASON_RE = re.compile(
    r"^\.\./((?:20[0-9]{2}|2100)-(?:20[0-9]{2}|210[01]))/?$",
    re.ASCII,
)
_JORNADA_HEADER_RE = re.compile(r"^Jornada\s+([0-9]{1,2})$", re.IGNORECASE)
_TEAM_HREF_ID_RE = re.compile(
    r"(?:^|[?&])(?:equipo|eqdat)=([0-9]{1,9})(?:&|$)",
    re.ASCII,
)
_TEMPO_HREF_RE = re.compile(r"(?:^|[?&])tempo=([^&#\s]+)", re.ASCII)
_JUGADOR_HREF_RE = re.compile(r"(?:^|[?&])jugador=([0-9]{1,12})(?:&|$)", re.ASCII)
_DOUBLES_HASH_LIC_RE = re.compile(r"^#([0-9]{1,12})#?$", re.ASCII)
_ACTA_REF_RE = re.compile(r"actacomp\.php\?ref=([^&#\s]+)", re.IGNORECASE)
_PARTIDO_ID_RE = re.compile(r"/partido/([0-9]{1,12})/imprimir/acta", re.IGNORECASE)
_ES_DATE_RE = re.compile(r"\b([0-3][0-9])/([01][0-9])/(20[0-9]{2})\b", re.ASCII)
_ISO_DATETIME_RE = re.compile(
    r"\b(20[0-9]{2})-([01][0-9])-([0-3][0-9])\s+"
    r"((?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9])\b",
    re.ASCII,
)
_TIME_HM_RE = re.compile(
    r"\b([01][0-9]|2[0-3]):([0-5][0-9])(?::([0-5][0-9]))?\b",
    re.ASCII,
)
_SCORE_PAIR_RE = re.compile(r"^([0-9]{1,4})\s*-\s*([0-9]{1,4})$", re.ASCII)
_ADMIN_OVERRIDE_RE = re.compile(r"\b(?:juez|resolucion|comite)\b", re.ASCII)
_CANCELLED_NOTE_RE = re.compile(
    r"\b(?:eliminad[oa]|anulad[oa]|cancelad[oa])\b", re.ASCII
)
_SEASON_TITLE_SUFFIX_RE = re.compile(
    r"\s*-\s*Temporada\s+20[0-9]{2}[-/]20[0-9]{2}\s*$",
    re.IGNORECASE,
)
_PHP_FATAL_RE = re.compile(
    r"\b(?:fatal error|parse error|mysqli_|sqlstate\[|"
    r"uncaught exception|call to undefined function)\b",
    re.IGNORECASE,
)
_ERROR_SHELL_RE = re.compile(
    r"\b(?:404 not found|error 404|error 500|500 internal server error|"
    r"502 bad gateway|503 service unavailable|pagina no encontrada|"
    r"en mantenimiento|mantenimiento|servicio no disponible|"
    r"temporalmente no disponible|acceso denegado)\b",
    re.ASCII,
)
_MAX_HTML_SPAN = 100

_ABC_SLOTS = frozenset({"A", "B", "C"})
_XYZ_SLOTS = frozenset({"X", "Y", "Z"})

_TEAM_INFO_ALLOWED_KEYS: dict[str, str] = {
    "equipo": "team_name",
    "club": "club_name",
    "pelota": "ball_model",
    "mesa": "table_model",
    "local de juego": "venue_name",
    "direccion local de juego": "venue_address",
    "poblacion": "venue_city",
    "provincia": "venue_province",
}


def canonical_json_bytes(payload: Any) -> bytes:
    """Serialize parsed Spain payloads deterministically for SHA-256 hashing."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.replace("\xa0", " ").split()).strip()


def _optional_text(value: str | None) -> str | None:
    cleaned = _clean_text(value)
    return cleaned or None


def _fold_ascii(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    stripped = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


def _normalize_team_name(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split()).casefold()


def _tag_classes(tag: Tag) -> set[str]:
    raw = tag.get("class")
    if isinstance(raw, list):
        return {str(c).strip().lower() for c in raw if isinstance(c, str)}
    if isinstance(raw, str):
        return {c.strip().lower() for c in raw.split() if c.strip()}
    return set()


def _require_main_col(soup: BeautifulSoup, *, context: str) -> Tag:
    main_col = soup.select_one("div.col-12.col-md-9")
    if main_col is None:
        raise ApiPayloadError(f"Missing div.col-12.col-md-9 on {context}")
    return main_col


def _direct_rows(table: Tag) -> list[Tag]:
    rows: list[Tag] = []
    for child in table.children:
        if not isinstance(child, Tag):
            continue
        if child.name == "tr":
            rows.append(child)
        elif child.name in {"thead", "tbody", "tfoot"}:
            for sub in child.children:
                if isinstance(sub, Tag) and sub.name == "tr":
                    rows.append(sub)
    return rows


def _direct_cells(row: Tag) -> list[Tag]:
    return [
        child
        for child in row.children
        if isinstance(child, Tag) and child.name in {"td", "th"}
    ]


def _parse_es_date(text: str) -> str | None:
    match = _ES_DATE_RE.search(text)
    if match is None:
        return None
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return date(year, month, day).isoformat()
    except ValueError as error:
        raise ApiPayloadError(f"Invalid DD/MM/YYYY date {match.group(0)!r}") from error


def _parse_time_hm(text: str) -> str | None:
    match = _TIME_HM_RE.search(text)
    if match is None:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ApiPayloadError(f"Invalid HH:MM time {match.group(0)!r}")
    return f"{hour:02d}:{minute:02d}"


def _is_ascii_digits(value: str, *, max_len: int) -> bool:
    return bool(value) and len(value) <= max_len and value.isascii() and value.isdigit()


def _reject_error_shell(html: str, soup: BeautifulSoup, *, context: str) -> None:
    """Fail loudly on PHP/SQL fatals or Spanish/English error/maintenance pages."""
    if _PHP_FATAL_RE.search(html):
        raise ApiPayloadError(f"Detected PHP/SQL error output on RFETM {context}")
    title_tag = soup.find("title")
    if title_tag is not None:
        title_folded = _fold_ascii(title_tag.get_text(" ", strip=True))
        if _ERROR_SHELL_RE.search(title_folded):
            raise ApiPayloadError(
                f"Detected RFETM error/maintenance title on {context}"
            )
    for heading in soup.find_all(["h1", "h2"]):
        h_folded = _fold_ascii(heading.get_text(" ", strip=True))
        if _ERROR_SHELL_RE.search(h_folded):
            raise ApiPayloadError(
                f"Detected RFETM error/maintenance heading on {context}"
            )
    body_text = _clean_text(soup.get_text(" ", strip=True))
    if len(body_text) < 4000 and _ERROR_SHELL_RE.search(_fold_ascii(body_text)):
        raise ApiPayloadError(f"Detected RFETM error/maintenance shell on {context}")


def _parse_optional_int(value: str, *, max_digits: int = 9) -> int | None:
    cleaned = _clean_text(value)
    if _is_ascii_digits(cleaned, max_len=max_digits):
        return int(cleaned)
    return None


def _parse_score_pair(text: str) -> tuple[int, int] | None:
    cleaned = _clean_text(text)
    if not cleaned:
        return None
    match = _SCORE_PAIR_RE.fullmatch(cleaned)
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)))


def _extract_team_link_id(href: str) -> int | None:
    match = _TEAM_HREF_ID_RE.search(href)
    if match is None:
        return None
    raw_id = int(match.group(1))
    return raw_id if 1 <= raw_id <= MAX_SPAIN_TEAM_ID else None


def _extract_tempo_from_href(href: str) -> str | None:
    match = _TEMPO_HREF_RE.search(href)
    if match is None:
        return None
    candidate = match.group(1).strip()
    try:
        return validate_spain_tempo_b64(candidate)
    except ValueError:
        return None


def _extract_lic_from_href(href: str) -> str | None:
    cleaned = href.strip()
    match = _JUGADOR_HREF_RE.search(cleaned)
    if match is not None:
        return validate_spain_lic(match.group(1))
    hash_match = _DOUBLES_HASH_LIC_RE.fullmatch(cleaned)
    if hash_match is not None:
        return validate_spain_lic(hash_match.group(1))
    return None


def _split_br_lines(tag: Tag) -> list[str]:
    # Parse the tag HTML into an isolated fragment so replacing <br> never
    # mutates the caller's soup tree.
    frag = BeautifulSoup(str(tag), "html.parser")
    for br in frag.find_all("br"):
        br.replace_with("\n")
    text = frag.get_text(" ")
    lines: list[str] = []
    for raw_line in text.splitlines():
        cleaned = _clean_text(raw_line)
        if cleaned:
            lines.append(cleaned)
    return lines


def _rubber_has_score(rubber: dict[str, Any]) -> bool:
    """Return True when a parsed rubber carries at least one non-zero set or game."""
    for field in ("home_sets_won", "away_sets_won"):
        val = rubber.get(field)
        if isinstance(val, int) and not isinstance(val, bool) and val > 0:
            return True
    games = rubber.get("games")
    if isinstance(games, list):
        for game in games:
            if (
                isinstance(game, list)
                and len(game) >= 2
                and (
                    (isinstance(game[0], int) and game[0] > 0)
                    or (isinstance(game[1], int) and game[1] > 0)
                )
            ):
                return True
    return False


# ---------------------------------------------------------------------------
# 1. Discovery parsers (OTRAS TEMPORADAS dropdown + season landing + overview)
# ---------------------------------------------------------------------------


def parse_season_dropdown(
    html: str,
    *,
    current_season: str,
    start_season: int = 2021,
) -> list[str]:
    """Parse ``OTRAS TEMPORADAS`` dropdown links and return in-scope seasons.

    Requires at least one ``a.dropdown-item[href^="../20"]`` link (scoped to
    ``<nav>`` when present) so error or empty HTML cannot silently return
    ``[current_season]``.
    """
    validated_current, current_start = validate_spain_season(current_season)
    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(html, soup, context=f"season dropdown {validated_current}")

    nav = soup.find("nav")
    scope: Tag | BeautifulSoup = nav if nav is not None else soup
    dropdown_anchors = scope.select('a.dropdown-item[href^="../20"]')
    if not dropdown_anchors:
        raise ApiPayloadError(
            f"Missing OTRAS TEMPORADAS season dropdown links on {validated_current}"
        )

    seasons_by_year: dict[int, str] = {}
    if current_start >= start_season:
        seasons_by_year[current_start] = validated_current

    for anchor in dropdown_anchors:
        href = anchor.get("href")
        if not isinstance(href, str):
            continue
        match = _DROPDOWN_SEASON_RE.fullmatch(href.strip())
        if match is None:
            continue
        candidate = match.group(1)
        try:
            validated, yr = validate_spain_season(candidate)
        except ValueError:
            continue
        if yr >= start_season:
            seasons_by_year[yr] = validated

    if not seasons_by_year:
        raise ApiPayloadError(
            f"No in-scope seasons (>= {start_season}) found on RFETM landing page"
        )
    return [seasons_by_year[yr] for yr in sorted(seasons_by_year)]


def parse_season_landing_divisions(
    html: str,
    *,
    season: str,
) -> list[dict[str, Any]]:
    """Parse in-scope Superdivision links from ``/{season}/`` main column only.

    Strictly scopes to ``<div class="col-12 col-md-9">`` ->
    ``<div class="container principal">`` (ignoring ``<nav class="navbar">``
    and the right sidebar ``<div class="col-12 col-md-3">``) and accepts ONLY
    relative ``view.php?liga=...`` links with ``liga_id in {1, 11, 12}``.
    """
    validated_season, start_year = validate_spain_season(season)
    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(html, soup, context=f"season landing {validated_season}")
    main_col = _require_main_col(soup, context=f"season landing {validated_season}")
    principal = main_col.select_one("div.container.principal")
    if principal is None:
        raise ApiPayloadError(
            f"Missing div.container.principal on season landing {validated_season}"
        )

    divisions: list[dict[str, Any]] = []
    seen_keys: set[tuple[int, int, str, str]] = set()

    for anchor in principal.find_all("a", href=True):
        href_raw = anchor.get("href")
        if not isinstance(href_raw, str):
            continue
        href = href_raw.strip()
        # Reject absolute URLs, cross-season ../ paths, or non-view.php links.
        if (
            "://" in href
            or href.startswith(("/", "../"))
            or not href.startswith("view.php?")
        ):
            continue

        parsed_url = urlparse(href)
        qs = parse_qs(parsed_url.query, keep_blank_values=True)
        liga_vals = qs.get("liga")
        sexo_vals = qs.get("sexo")
        if not liga_vals or not sexo_vals:
            continue

        liga_code = liga_vals[0].strip()
        liga_id = decode_spain_liga_code(liga_code)
        if liga_id not in SPAIN_SUPERDIVISION_LIGA_IDS:
            continue

        try:
            sexo = validate_spain_sexo(sexo_vals[0])
            grupo_raw = qs.get("grupo", ["0"])[0].strip()
            if not _is_ascii_digits(grupo_raw, max_len=2):
                continue
            grupo = validate_spain_grupo(int(grupo_raw))
            subgrupo = validate_spain_subgrupo(qs.get("subgrupo", [""])[0])
            validated_liga_code = validate_spain_liga_code(liga_code)
        except ValueError:
            continue

        key = (liga_id, grupo, subgrupo, sexo)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        label = _clean_text(anchor.get_text(" ", strip=True))
        if not label:
            label = f"Superdivisión ({sexo}) liga={liga_id}"

        divisions.append(
            {
                "season": validated_season,
                "season_start_year": start_year,
                "liga_id": liga_id,
                "liga_code": validated_liga_code,
                "grupo": grupo,
                "subgrupo": subgrupo,
                "sexo": sexo,
                "division_name": label,
            }
        )

    return divisions


def parse_division_overview_page(
    html: str,
    *,
    season: str,
    liga_id: int,
    liga_code: str,
    grupo: int,
    subgrupo: str,
    sexo: str,
) -> dict[str, Any]:
    """Parse one division's ``jornada=0`` overview page.

    Extracts dynamic ``tempo_b64``, standings rows, exact ``jornada_numbers``,
    and discovered ``team_targets`` (from standings or playoff tie links).
    """
    validated_season, _ = validate_spain_season(season)
    validated_liga_id = validate_spain_liga_id(liga_id)
    validated_liga_code = validate_spain_liga_code(liga_code)
    validated_grupo = validate_spain_grupo(grupo)
    validated_subgrupo = validate_spain_subgrupo(subgrupo)
    validated_sexo = validate_spain_sexo(sexo)

    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(
        html,
        soup,
        context=f"division overview {validated_season} liga={validated_liga_id}",
    )
    main_col = _require_main_col(
        soup,
        context=f"division overview {validated_season} liga={validated_liga_id}",
    )

    division_name: str | None = None
    h3 = main_col.find("h3")
    if h3 is not None:
        raw_h3 = _clean_text(h3.get_text(" ", strip=True))
        cleaned_h3 = _SEASON_TITLE_SUFFIX_RE.sub("", raw_h3).strip()
        division_name = cleaned_h3 or None

    tempo_b64: str | None = None
    discovered_teams: dict[int, str] = {}
    standings_teams: list[dict[str, Any]] = []

    # 1. Parse standings table (table-striped), when present (regular divisions).
    striped = main_col.select_one("table.table-striped")
    if striped is not None:
        rows = _direct_rows(striped)
        for row in rows[1:]:
            cells = _direct_cells(row)
            if len(cells) < 3:
                continue
            team_anchor = cells[1].find("a", href=True)
            if team_anchor is None:
                continue
            href = str(team_anchor.get("href", ""))
            tid = _extract_team_link_id(href)
            if tid is None:
                continue
            if tempo_b64 is None:
                tempo_b64 = _extract_tempo_from_href(href)

            row_text = _clean_text(row.get_text(" ", strip=True))
            is_withdrawn = "retirado" in _fold_ascii(row_text)
            raw_team_name = _clean_text(team_anchor.get_text(" ", strip=True))
            clean_team_name = re.sub(
                r"\s*\*+\s*Retirado\b.*$", "", raw_team_name, flags=re.IGNORECASE
            ).strip()
            if not clean_team_name:
                clean_team_name = raw_team_name
            discovered_teams.setdefault(tid, clean_team_name)

            rank = _parse_optional_int(cells[0].get_text(" ", strip=True))
            played_ties = _parse_optional_int(cells[2].get_text(" ", strip=True)) or 0
            won_ties = (
                _parse_optional_int(cells[3].get_text(" ", strip=True))
                if len(cells) > 3
                else None
            )
            drawn_ties = (
                _parse_optional_int(cells[4].get_text(" ", strip=True))
                if len(cells) > 4
                else None
            )
            lost_ties = (
                _parse_optional_int(cells[5].get_text(" ", strip=True))
                if len(cells) > 5
                else None
            )
            points_for = (
                _parse_optional_int(cells[6].get_text(" ", strip=True))
                if len(cells) > 6
                else None
            )
            points_against = (
                _parse_optional_int(cells[7].get_text(" ", strip=True))
                if len(cells) > 7
                else None
            )
            league_points = (
                _parse_optional_int(cells[8].get_text(" ", strip=True))
                if len(cells) > 8
                else None
            )
            standings_teams.append(
                {
                    "rank": rank,
                    "team_id": tid,
                    "team_name": clean_team_name,
                    "played_ties": played_ties,
                    "won_ties": won_ties,
                    "drawn_ties": drawn_ties,
                    "lost_ties": lost_ties,
                    "points_for": points_for,
                    "points_against": points_against,
                    "league_points": league_points,
                    "is_withdrawn": is_withdrawn,
                }
            )

    # 2. Scan main column anchors for fallback tempo_b64 (playoffs), team IDs,
    #    and jornada numbers.
    jornada_set: set[int] = set()
    for anchor in main_col.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        if tempo_b64 is None:
            tempo_b64 = _extract_tempo_from_href(href)

        tid = _extract_team_link_id(href)
        if tid is not None:
            tname = _clean_text(anchor.get_text(" ", strip=True))
            if tname:
                discovered_teams.setdefault(tid, tname)

        if "jornada=" in href and "op=rk" not in href and "equipo=" not in href:
            qs = parse_qs(urlparse(href).query)
            link_liga = (qs.get("liga") or [""])[0].strip()
            if link_liga and link_liga != validated_liga_code:
                continue
            j_raw = (qs.get("jornada") or [""])[0].strip()
            if _is_ascii_digits(j_raw, max_len=2) and 1 <= int(j_raw) <= 99:
                jornada_set.add(int(j_raw))

    # 3. Extract active '#' jornada link inside JORNADAS bar & 'Jornada N' headers.
    for table in main_col.find_all("table"):
        if table.find_parent("table") is not None:
            continue
        table_text = _clean_text(table.get_text(" ", strip=True))
        if "JORNADAS" in table_text:
            for anchor in table.find_all("a", href=True):
                href = str(anchor.get("href", "")).strip()
                txt = _clean_text(anchor.get_text(" ", strip=True))
                if href == "#" and _is_ascii_digits(txt, max_len=2):
                    j_num = int(txt)
                    if 1 <= j_num <= 99:
                        jornada_set.add(j_num)
                elif "jornada=" in href:
                    qs = parse_qs(urlparse(href).query)
                    j_raw = (qs.get("jornada") or [""])[0].strip()
                    if _is_ascii_digits(j_raw, max_len=2) and 1 <= int(j_raw) <= 99:
                        jornada_set.add(int(j_raw))
            continue

        header_match = _JORNADA_HEADER_RE.fullmatch(table_text)
        if header_match is not None:
            j_num = int(header_match.group(1))
            if 1 <= j_num <= 99:
                jornada_set.add(j_num)

    jornada_numbers = sorted(jornada_set)
    standings_payload: dict[str, Any] = {
        "season": validated_season,
        "liga_id": validated_liga_id,
        "liga_code": validated_liga_code,
        "grupo": validated_grupo,
        "subgrupo": validated_subgrupo,
        "sexo": validated_sexo,
        "tempo_b64": tempo_b64 or "",
        "teams": standings_teams,
    }
    return {
        "division_name": division_name,
        "tempo_b64": tempo_b64,
        "jornada_numbers": jornada_numbers,
        "discovered_teams": [
            {"team_id": tid, "team_name": tname}
            for tid, tname in sorted(discovered_teams.items())
        ],
        "standings_payload": standings_payload,
    }


# ---------------------------------------------------------------------------
# 2. Jornada match-sheet parser (singles + doubles + home/away orientation)
# ---------------------------------------------------------------------------


def _parse_player_links(
    cell: Tag,
    *,
    discipline: str,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Extract player license IDs and raw names strictly from ``<a>`` links."""
    players: list[tuple[str, str]] = []
    for anchor in cell.find_all("a", href=True):
        href = str(anchor.get("href", ""))
        lic = _extract_lic_from_href(href)
        if lic is None:
            continue
        raw_name = _clean_text(anchor.get_text(" ", strip=True))
        if not raw_name:
            continue
        players.append((lic, raw_name))

    if discipline == "singles":
        if not players:
            return (None, None, None, None)
        return (players[0][0], players[0][1], None, None)

    # Doubles: up to 2 player links (e.g. jugador= + #lic# or #lic).
    p1_id, p1_name = players[0] if len(players) >= 1 else (None, None)
    p2_id, p2_name = players[1] if len(players) >= 2 else (None, None)
    return (p1_id, p1_name, p2_id, p2_name)


def _parse_tail_cells(
    tail_cells: list[Tag],
) -> tuple[str | None, str | None, str | None]:
    """Extract ``(venue_raw, umpire_raw, notes_raw)`` from trailing tie cells."""
    venue_raw: str | None = None
    umpire_raw: str | None = None
    notes_parts: list[str] = []

    for cell in tail_cells:
        lines = _split_br_lines(cell)
        for idx, line in enumerate(lines):
            folded = _fold_ascii(line)
            if folded.startswith("lugar:"):
                val = _optional_text(line.split(":", 1)[1])
                if val is not None:
                    venue_raw = val
            elif folded.startswith("arbitro:"):
                val = _optional_text(line.split(":", 1)[1])
                if val is not None:
                    umpire_raw = val
            else:
                # In 2021-2022 playoffs, venue sits inside the black font/span
                # right above "Árbitro:" without a "Lugar:" label; never steal
                # an admin/cancellation/reschedule note.
                next_is_umpire = idx + 1 < len(lines) and _fold_ascii(
                    lines[idx + 1]
                ).startswith("arbitro:")
                if (
                    venue_raw is None
                    and next_is_umpire
                    and _ADMIN_OVERRIDE_RE.search(folded) is None
                    and _CANCELLED_NOTE_RE.search(folded) is None
                    and not folded.startswith(("cambio ", "suspendido", "aplazado"))
                ):
                    venue_raw = line
                else:
                    notes_parts.append(line)

    notes_raw = " | ".join(notes_parts) if notes_parts else None
    return (venue_raw, umpire_raw, notes_raw)


def _extract_inline_tail_cell(row: Tag) -> Tag | None:
    """Return cloned tail cell with nested rubber ``<table>`` removed if non-empty."""
    frag = BeautifulSoup(str(row), "html.parser")
    for nested in frag.find_all("table"):
        nested.decompose()
    if not _clean_text(frag.get_text(" ", strip=True)):
        return None
    td = frag.find("td")
    return td if isinstance(td, Tag) else None


def _parse_inner_rubbers(
    inner_table: Tag,
    *,
    home_team_name: str,
    away_team_name: str,
    context: str,
) -> tuple[bool, bool, list[dict[str, Any]]]:
    """Parse inner rubber table, assert team alignment, and orient to (home, away)."""
    inner_rows = _direct_rows(inner_table)
    if not inner_rows:
        raise ApiPayloadError(f"Empty inner rubber table on {context}")

    header_row = inner_rows[0]
    tdactas = [td for td in _direct_cells(header_row) if "tdacta" in _tag_classes(td)]
    if len(tdactas) != 2:
        raise ApiPayloadError(
            f"Expected 2 td.tdacta team headers in inner table on {context}, "
            f"found {len(tdactas)}"
        )

    inner_left = _clean_text(tdactas[0].get_text(" ", strip=True))
    inner_right = _clean_text(tdactas[1].get_text(" ", strip=True))
    norm_left = _normalize_team_name(inner_left)
    norm_right = _normalize_team_name(inner_right)
    norm_home = _normalize_team_name(home_team_name)
    norm_away = _normalize_team_name(away_team_name)

    if not norm_left or not norm_right:
        raise ApiPayloadError(
            f"Blank inner team header(s) ({inner_left!r}, {inner_right!r}) on {context}"
        )

    if norm_left == norm_home and norm_right == norm_away:
        inner_sides_swapped = False
    elif norm_left == norm_away and norm_right == norm_home:
        inner_sides_swapped = True
    else:
        raise ApiPayloadError(
            f"Inner table teams ({inner_left!r}, {inner_right!r}) do not match "
            f"outer teams ({home_team_name!r}, {away_team_name!r}) on {context}"
        )

    abc_is_home = not inner_sides_swapped
    rubbers: list[dict[str, Any]] = []
    rubber_number = 0

    for row in inner_rows[1:]:
        cells = _direct_cells(row)
        if len(cells) < 10:
            # Summary footer row (Alineación ABC / Juegos / Puntos)
            continue

        slot_left = _clean_text(cells[0].get_text(" ", strip=True)).upper()
        slot_right = _clean_text(cells[2].get_text(" ", strip=True)).upper()

        if slot_left in _ABC_SLOTS and slot_right in _XYZ_SLOTS:
            discipline = "singles"
        elif slot_left == "D" and slot_right == "D":
            discipline = "doubles"
        else:
            raise ApiPayloadError(
                f"Unexpected rubber slot pair ({slot_left!r}, {slot_right!r}) "
                f"on {context}"
            )

        rubber_number += 1
        left_p1_id, left_p1_name, left_p2_id, left_p2_name = _parse_player_links(
            cells[1],
            discipline=discipline,
        )
        right_p1_id, right_p1_name, right_p2_id, right_p2_name = _parse_player_links(
            cells[3],
            discipline=discipline,
        )

        games_lr: list[list[int]] = []
        for game_cell in cells[4:9]:
            raw_game = _clean_text(game_cell.get_text(" ", strip=True))
            if not raw_game:
                continue
            parsed_game = _parse_score_pair(raw_game)
            if parsed_game is None:
                raise ApiPayloadError(
                    f"Malformed game score {raw_game!r} on {context} r{rubber_number}"
                )
            games_lr.append([parsed_game[0], parsed_game[1]])

        raw_sets = _clean_text(cells[9].get_text(" ", strip=True))
        if raw_sets:
            parsed_sets = _parse_score_pair(raw_sets)
            if parsed_sets is None:
                raise ApiPayloadError(
                    f"Malformed set score {raw_sets!r} on {context} r{rubber_number}"
                )
            left_sets: int | None = parsed_sets[0]
            right_sets: int | None = parsed_sets[1]
        else:
            left_sets = None
            right_sets = None

        if inner_sides_swapped:
            slot_home, slot_away = slot_right, slot_left
            h_p1_id, h_p1_name, h_p2_id, h_p2_name = (
                right_p1_id,
                right_p1_name,
                right_p2_id,
                right_p2_name,
            )
            a_p1_id, a_p1_name, a_p2_id, a_p2_name = (
                left_p1_id,
                left_p1_name,
                left_p2_id,
                left_p2_name,
            )
            home_sets_won, away_sets_won = right_sets, left_sets
            games_ha = [[g[1], g[0]] for g in games_lr]
        else:
            slot_home, slot_away = slot_left, slot_right
            h_p1_id, h_p1_name, h_p2_id, h_p2_name = (
                left_p1_id,
                left_p1_name,
                left_p2_id,
                left_p2_name,
            )
            a_p1_id, a_p1_name, a_p2_id, a_p2_name = (
                right_p1_id,
                right_p1_name,
                right_p2_id,
                right_p2_name,
            )
            home_sets_won, away_sets_won = left_sets, right_sets
            games_ha = games_lr

        rubbers.append(
            {
                "rubber_number": rubber_number,
                "discipline": discipline,
                "slot_home": slot_home,
                "slot_away": slot_away,
                "home_player_1_id": h_p1_id,
                "home_player_1_raw_name": h_p1_name,
                "home_player_2_id": h_p2_id,
                "home_player_2_raw_name": h_p2_name,
                "away_player_1_id": a_p1_id,
                "away_player_1_raw_name": a_p1_name,
                "away_player_2_id": a_p2_id,
                "away_player_2_raw_name": a_p2_name,
                "home_sets_won": home_sets_won,
                "away_sets_won": away_sets_won,
                "games": games_ha,
            }
        )

    return (inner_sides_swapped, abc_is_home, rubbers)


def parse_jornada_page(
    html: str,
    *,
    season: str,
    liga_id: int,
    liga_code: str,
    grupo: int,
    subgrupo: str,
    sexo: str,
    jornada: int,
) -> dict[str, Any]:
    """Parse all tie match sheets on one RFETM ``jornada`` page."""
    validated_season, _ = validate_spain_season(season)
    validated_liga_id = validate_spain_liga_id(liga_id)
    validated_liga_code = validate_spain_liga_code(liga_code)
    validated_grupo = validate_spain_grupo(grupo)
    validated_subgrupo = validate_spain_subgrupo(subgrupo)
    validated_sexo = validate_spain_sexo(sexo)
    validated_jornada = validate_spain_jornada(jornada)

    context = (
        f"{validated_season}:{validated_liga_id}:{validated_grupo}:"
        f"{validated_subgrupo}:{validated_sexo}:j{validated_jornada}"
    )

    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(html, soup, context=f"jornada {context}")
    main_col = _require_main_col(soup, context=f"jornada {context}")

    ties: list[dict[str, Any]] = []

    for table in main_col.find_all("table"):
        if table.find_parent("table") is not None:
            continue
        classes = _tag_classes(table)
        if "table-striped" in classes:
            continue
        table_text = table.get_text(" ", strip=True)
        if "JORNADAS" in table_text or "LICENCIAS ACTIVAS" in table_text:
            continue

        outer_rows = _direct_rows(table)
        if not outer_rows:
            continue
        header_cells = _direct_cells(outer_rows[0])
        if len(header_cells) < 4:
            continue

        # Locate the two outer team cells via equipo= or eqdat= links.
        team_positions: list[tuple[int, int, str]] = []
        for idx, cell in enumerate(header_cells):
            for anchor in cell.find_all("a", href=True):
                tid = _extract_team_link_id(str(anchor.get("href", "")))
                if tid is not None:
                    tname = _clean_text(anchor.get_text(" ", strip=True))
                    if tname:
                        team_positions.append((idx, tid, tname))
                    break
        if len(team_positions) != 2:
            continue

        home_cell_idx, home_team_id, home_team_name = team_positions[0]
        away_cell_idx, away_team_id, away_team_name = team_positions[1]

        # Date/time from cell 0 (joining <br> with space).
        dt_lines = _split_br_lines(header_cells[0])
        tie_datetime_raw = " ".join(dt_lines) if dt_lines else None
        tie_date_local = _parse_es_date(tie_datetime_raw) if tie_datetime_raw else None
        tie_time_local = _parse_time_hm(tie_datetime_raw) if tie_datetime_raw else None

        # Outer tie scores sit in the cells strictly between home and away cells.
        between_cells = header_cells[home_cell_idx + 1 : away_cell_idx]
        home_tie_score: int | None = None
        away_tie_score: int | None = None
        if len(between_cells) == 2 and "table-borderless" not in classes:
            s1 = _parse_optional_int(between_cells[0].get_text(" ", strip=True))
            s2 = _parse_optional_int(between_cells[1].get_text(" ", strip=True))
            if s1 is not None and s2 is not None:
                home_tie_score = s1
                away_tie_score = s2

        # Upstream acta reference or clubs/app partido ID from header row links.
        upstream_acta_ref: str | None = None
        upstream_partido_id: int | None = None
        for anchor in outer_rows[0].find_all("a", href=True):
            href = str(anchor.get("href", ""))
            acta_match = _ACTA_REF_RE.search(href)
            if acta_match is not None and upstream_acta_ref is None:
                upstream_acta_ref = acta_match.group(1).strip()
            partido_match = _PARTIDO_ID_RE.search(href)
            if partido_match is not None and upstream_partido_id is None:
                upstream_partido_id = int(partido_match.group(1))

        # Separate inner rubber table row from trailing venue/umpire/notes cells.
        # In 2021-2022 markup, notes/venue/umpire live in the same <td> right
        # after the nested inner </table>; in 2024-2027 they live in a separate <tr>.
        inner_table: Tag | None = None
        tail_cells: list[Tag] = []
        for row in outer_rows[1:]:
            nested = row.find("table")
            if nested is not None and (
                "table-borderer" in _tag_classes(nested)
                or "table-bordered" in _tag_classes(nested)
            ):
                inner_table = nested
                inline_tail = _extract_inline_tail_cell(row)
                if inline_tail is not None:
                    tail_cells.append(inline_tail)
            else:
                tail_cells.extend(_direct_cells(row))

        venue_raw, umpire_raw, notes_raw = _parse_tail_cells(tail_cells)

        if inner_table is not None:
            inner_sides_swapped, abc_is_home, rubbers = _parse_inner_rubbers(
                inner_table,
                home_team_name=home_team_name,
                away_team_name=away_team_name,
                context=f"{context} ({home_team_name} vs {away_team_name})",
            )
        else:
            inner_sides_swapped = None
            abc_is_home = None
            rubbers = []

        folded_notes = _fold_ascii(notes_raw) if notes_raw else ""
        is_admin_override = _ADMIN_OVERRIDE_RE.search(folded_notes) is not None
        is_cancelled_note = _CANCELLED_NOTE_RE.search(folded_notes) is not None
        has_numeric_score = home_tie_score is not None and away_tie_score is not None
        has_nonzero_tie_score = has_numeric_score and (
            (home_tie_score or 0) > 0 or (away_tie_score or 0) > 0
        )
        has_played_rubber = any(_rubber_has_score(r) for r in rubbers)

        if has_numeric_score and has_played_rubber:
            tie_state = "Finished"
        elif has_nonzero_tie_score and not has_played_rubber:
            tie_state = "Walkover"
        elif is_cancelled_note:
            tie_state = "Cancelled"
        else:
            tie_state = "Scheduled"

        ties.append(
            {
                "home_team_id": home_team_id,
                "home_team_name": home_team_name,
                "away_team_id": away_team_id,
                "away_team_name": away_team_name,
                "home_tie_score": home_tie_score,
                "away_tie_score": away_tie_score,
                "tie_state": tie_state,
                "is_admin_override": is_admin_override,
                "tie_datetime_raw": tie_datetime_raw,
                "tie_date_local": tie_date_local,
                "tie_time_local": tie_time_local,
                "upstream_acta_ref": upstream_acta_ref,
                "upstream_partido_id": upstream_partido_id,
                "venue_raw": venue_raw,
                "umpire_raw": umpire_raw,
                "notes_raw": notes_raw,
                "inner_sides_swapped": inner_sides_swapped,
                "abc_is_home": abc_is_home,
                "rubbers": rubbers,
            }
        )

    if not ties:
        folded_main = _fold_ascii(main_col.get_text(" ", strip=True))
        has_division_shell = (
            main_col.select_one("table.table-striped") is not None
            or main_col.find("h3") is not None
            or "jornadas" in folded_main
            or "ranking liga" in folded_main
            or "temporada" in folded_main
        )
        if not has_division_shell:
            raise ApiPayloadError(
                f"Missing RFETM division shell markers on empty jornada {context}"
            )

    return {
        "season": validated_season,
        "liga_id": validated_liga_id,
        "liga_code": validated_liga_code,
        "grupo": validated_grupo,
        "subgrupo": validated_subgrupo,
        "sexo": validated_sexo,
        "jornada": validated_jornada,
        "ties": ties,
    }


# ---------------------------------------------------------------------------
# 3. Team equipment, venue & roster parser (eqdat=)
# ---------------------------------------------------------------------------


def _extract_roster_name_without_sup(cell: Tag) -> str:
    """Strip ``<sup>`` tags (e.g. ``|2ª|``) before extracting a roster player name."""
    frag = BeautifulSoup(str(cell), "html.parser")
    for sup in frag.find_all("sup"):
        sup.decompose()
    anchor = frag.find("a")
    if anchor is not None:
        return _clean_text(anchor.get_text(" ", strip=True))
    return _clean_text(frag.get_text(" ", strip=True))


def parse_team_page(
    html: str,
    *,
    season: str,
    team_id: int,
) -> dict[str, Any]:
    """Parse one RFETM ``eqdat=`` club page, stripping contact/delegate PII.

    Validates the ``DATOS DEL EQUIPO`` marker (failing loudly if absent) while
    allowing 0 active licenses for withdrawn clubs.
    """
    validated_season, _ = validate_spain_season(season)
    validated_team_id = validate_spain_team_id(team_id)

    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(
        html,
        soup,
        context=f"team {validated_season}:{validated_team_id}",
    )
    main_col = _require_main_col(
        soup,
        context=f"team {validated_season}:{validated_team_id}",
    )

    if "datos del equipo" not in _fold_ascii(main_col.get_text(" ", strip=True)):
        raise ApiPayloadError(
            f"Missing DATOS DEL EQUIPO marker on team page "
            f"{validated_season}:{validated_team_id}"
        )

    info: dict[str, str | None] = {
        "team_name": None,
        "club_name": None,
        "ball_model": None,
        "table_model": None,
        "venue_name": None,
        "venue_address": None,
        "venue_city": None,
        "venue_province": None,
    }
    roster: list[dict[str, Any]] = []

    for table in main_col.find_all("table"):
        if table.find_parent("table") is not None:
            continue
        rows = _direct_rows(table)
        if not rows:
            continue

        # Identify LICENCIAS ACTIVAS table strictly by its header columns.
        header_texts = [
            _fold_ascii(cell.get_text(" ", strip=True))
            for cell in _direct_cells(rows[0])
        ]
        if (
            len(header_texts) >= 7
            and header_texts[0].startswith("lic")
            and "nombre" in header_texts[1]
            and "nacionalidad" in header_texts[6]
        ):
            for row in rows[1:]:
                cells = _direct_cells(row)
                if len(cells) < 7:
                    continue
                lic_text = _clean_text(cells[0].get_text(" ", strip=True))
                lic: str | None = None
                if _is_ascii_digits(lic_text, max_len=12):
                    lic = validate_spain_lic(lic_text)
                else:
                    anchor = cells[1].find("a", href=True)
                    if anchor is not None:
                        lic = _extract_lic_from_href(str(anchor.get("href", "")))
                if lic is None:
                    continue
                raw_name = _extract_roster_name_without_sup(cells[1])
                if not raw_name:
                    continue
                roster.append(
                    {
                        "lic": lic,
                        "raw_name": raw_name,
                        "tipo": _optional_text(cells[2].get_text(" ", strip=True)),
                        "categoria": _optional_text(cells[3].get_text(" ", strip=True)),
                        "nacionalidad_raw": _optional_text(
                            cells[6].get_text(" ", strip=True)
                        ),
                    }
                )
            continue

        # Identify DATOS DEL EQUIPO key-value table (2-column label/value rows).
        # Whitelist ONLY non-PII keys so phone/email/delegate names never enter JSONB.
        for row in rows:
            cells = _direct_cells(row)
            if len(cells) != 2:
                continue
            label = _fold_ascii(cells[0].get_text(" ", strip=True)).rstrip(":").strip()
            target_key = _TEAM_INFO_ALLOWED_KEYS.get(label)
            if target_key is not None:
                info[target_key] = _optional_text(cells[1].get_text(" ", strip=True))

    return {
        "season": validated_season,
        "team_id": validated_team_id,
        "team_name": info["team_name"] or "",
        "club_name": info["club_name"],
        "ball_model": info["ball_model"],
        "table_model": info["table_model"],
        "venue_name": info["venue_name"],
        "venue_address": info["venue_address"],
        "venue_city": info["venue_city"],
        "venue_province": info["venue_province"],
        "roster": roster,
    }


# ---------------------------------------------------------------------------
# 4. Rankings parser (op=rk)
# ---------------------------------------------------------------------------


def parse_rankings_page(
    html: str,
    *,
    season: str,
    liga_id: int,
    liga_code: str,
    grupo: int,
    subgrupo: str,
    sexo: str,
) -> dict[str, Any]:
    """Parse one RFETM ``op=rk`` division rankings page into ``rankings_raw`` JSON."""
    validated_season, _ = validate_spain_season(season)
    validated_liga_id = validate_spain_liga_id(liga_id)
    validated_liga_code = validate_spain_liga_code(liga_code)
    validated_grupo = validate_spain_grupo(grupo)
    validated_subgrupo = validate_spain_subgrupo(subgrupo)
    validated_sexo = validate_spain_sexo(sexo)

    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(
        html,
        soup,
        context=f"rankings {validated_season}:{validated_liga_id}:{validated_sexo}",
    )
    main_col = _require_main_col(
        soup,
        context=f"rankings {validated_season}:{validated_liga_id}:{validated_sexo}",
    )
    table = main_col.find("table", id="tblRK")
    if table is None:
        raise ApiPayloadError(
            f"Missing table#tblRK on rankings page "
            f"{validated_season}:{validated_liga_id}:{validated_sexo}"
        )

    rows = _direct_rows(table)
    if not rows:
        raise ApiPayloadError("Empty table#tblRK on rankings page")

    players: list[dict[str, Any]] = []
    seen_lics: set[str] = set()
    for row in rows[1:]:
        cells = _direct_cells(row)
        if len(cells) < 6:
            continue
        anchor = cells[0].find("a", href=True)
        if anchor is None:
            continue
        lic = _extract_lic_from_href(str(anchor.get("href", "")))
        if lic is None:
            continue
        raw_name = _clean_text(anchor.get_text(" ", strip=True))
        team_name = _clean_text(cells[1].get_text(" ", strip=True))
        pj = _parse_optional_int(cells[3].get_text(" ", strip=True))
        pg = _parse_optional_int(cells[4].get_text(" ", strip=True))
        pp = _parse_optional_int(cells[5].get_text(" ", strip=True))
        if not raw_name or not team_name or pj is None or pg is None or pp is None:
            raise ApiPayloadError(
                f"Malformed rankings row for lic={lic} on "
                f"{validated_season}:{validated_sexo}"
            )
        if lic in seen_lics:
            continue
        seen_lics.add(lic)
        players.append(
            {
                "rank": None,
                "lic": lic,
                "raw_name": raw_name,
                "team_name": team_name,
                "pj": pj,
                "pg": pg,
                "pp": pp,
            }
        )

    return {
        "season": validated_season,
        "liga_id": validated_liga_id,
        "liga_code": validated_liga_code,
        "grupo": validated_grupo,
        "subgrupo": validated_subgrupo,
        "sexo": validated_sexo,
        "players": players,
    }


# ---------------------------------------------------------------------------
# 5. Listapar weekly tie schedule parser (view.php?listapar=par)
# ---------------------------------------------------------------------------


def parse_listapar_weeks(html: str, *, season: str) -> list[str]:
    """Discover sorted ``lunes_semana`` ISO Monday dates from ``listapar=par``."""
    validated_season, _ = validate_spain_season(season)
    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(html, soup, context=f"listapar weeks {validated_season}")
    select = soup.find("select", attrs={"name": "lunes_semana"})
    if select is None:
        raise ApiPayloadError(
            f"Missing select[name='lunes_semana'] on listapar page {validated_season}"
        )

    weeks: set[str] = set()
    for option in select.find_all("option"):
        raw_val = option.get("value")
        label = _fold_ascii(option.get_text(" ", strip=True))
        if not isinstance(raw_val, str) or "elegir semana" in label:
            continue
        try:
            iso_week = validate_spain_lunes_semana(raw_val)
        except ValueError:
            continue
        weeks.add(iso_week)

    if not weeks:
        raise ApiPayloadError(
            f"No lunes_semana options discovered on listapar page {validated_season}"
        )
    return sorted(weeks)


def parse_listapar_page(
    html: str,
    *,
    season: str,
    lunes_semana: date | str,
) -> dict[str, Any]:
    """Parse ``SUM``/``SUF`` Superdivision ties from ``POST listapar=par``."""
    validated_season, _ = validate_spain_season(season)
    validated_week = validate_spain_lunes_semana(lunes_semana)

    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(
        html,
        soup,
        context=f"listapar {validated_season}:{validated_week}",
    )
    if soup.find("select", attrs={"name": "lunes_semana"}) is None:
        raise ApiPayloadError(
            f"Missing select[name='lunes_semana'] marker on listapar "
            f"{validated_season}:{validated_week}"
        )
    table = soup.find("table", id="tblRK")
    if table is None:
        raise ApiPayloadError(
            f"Missing table#tblRK on listapar {validated_season}:{validated_week}"
        )

    rows = _direct_rows(table)
    ties: list[dict[str, Any]] = []

    for row in rows[1:]:
        cells = _direct_cells(row)
        if len(cells) < 9:
            continue
        cat = _clean_text(cells[1].get_text(" ", strip=True)).upper()
        if cat not in {"SUM", "SUF"}:
            continue

        sexo = "M" if cat == "SUM" else "F"
        ffaa = _optional_text(cells[2].get_text(" ", strip=True))
        jornada = _parse_optional_int(cells[3].get_text(" ", strip=True))
        if jornada is None or jornada < 1:
            raise ApiPayloadError(
                f"Invalid jornada in listapar {validated_season}:{validated_week}: "
                f"{cells[3].get_text(' ', strip=True)!r}"
            )

        # Hidden <span style="display:none">YYYY-MM-DD HH:MM:SS</span> + visible text.
        date_cell = cells[0]
        hidden_span = date_cell.find("span")
        hidden_text = (
            _clean_text(hidden_span.get_text(" ", strip=True))
            if hidden_span is not None
            else ""
        )
        iso_match = _ISO_DATETIME_RE.search(hidden_text)

        date_frag = BeautifulSoup(str(date_cell), "html.parser")
        for sp in date_frag.find_all("span"):
            sp.decompose()
        visible_dt = _optional_text(date_frag.get_text(" ", strip=True))
        tie_datetime_raw = visible_dt or _optional_text(
            date_cell.get_text(" ", strip=True)
        )

        if iso_match is not None:
            try:
                tie_date_local: str | None = date(
                    int(iso_match.group(1)),
                    int(iso_match.group(2)),
                    int(iso_match.group(3)),
                ).isoformat()
            except ValueError as error:
                raise ApiPayloadError(
                    f"Invalid ISO date {iso_match.group(0)!r} in listapar "
                    f"{validated_season}:{validated_week}"
                ) from error
            tie_time_local: str | None = iso_match.group(4)
        else:
            tie_date_local = (
                _parse_es_date(tie_datetime_raw) if tie_datetime_raw else None
            )
            hm = _parse_time_hm(tie_datetime_raw) if tie_datetime_raw else None
            tie_time_local = f"{hm}:00" if hm is not None else None

        home_anchor = cells[5].find("a", href=True)
        away_anchor = cells[8].find("a", href=True)
        home_team_id = (
            _extract_team_link_id(str(home_anchor.get("href", "")))
            if home_anchor is not None
            else None
        )
        away_team_id = (
            _extract_team_link_id(str(away_anchor.get("href", "")))
            if away_anchor is not None
            else None
        )
        home_team_name = _clean_text(cells[5].get_text(" ", strip=True))
        away_team_name = _clean_text(cells[8].get_text(" ", strip=True))
        if (
            home_team_id is None
            or away_team_id is None
            or not home_team_name
            or not away_team_name
        ):
            raise ApiPayloadError(
                f"Missing team ID or name in listapar row on "
                f"{validated_season}:{validated_week}"
            )

        home_tie_score = _parse_optional_int(cells[6].get_text(" ", strip=True))
        away_tie_score = _parse_optional_int(cells[7].get_text(" ", strip=True))

        ties.append(
            {
                "cat": cat,
                "sexo": sexo,
                "liga_id": 1,
                "ffaa": ffaa,
                "jornada": jornada,
                "tie_datetime_raw": tie_datetime_raw,
                "tie_date_local": tie_date_local,
                "tie_time_local": tie_time_local,
                "home_team_id": home_team_id,
                "home_team_name": home_team_name,
                "away_team_id": away_team_id,
                "away_team_name": away_team_name,
                "home_tie_score": home_tie_score,
                "away_tie_score": away_tie_score,
            }
        )

    return {
        "season": validated_season,
        "lunes_semana": validated_week,
        "ties": ties,
    }


# ---------------------------------------------------------------------------
# 6. Player history parser (jugador=) with generic rowspan grid expansion
# ---------------------------------------------------------------------------


def _parse_positive_span(raw: Any, *, attr: str) -> int:
    if raw is None:
        return 1
    text = str(raw).strip()
    if not text:
        return 1
    if not _is_ascii_digits(text, max_len=3):
        raise ApiPayloadError(f"Invalid HTML {attr}={raw!r} on player history table")
    value = int(text)
    if not (1 <= value <= _MAX_HTML_SPAN):
        raise ApiPayloadError(
            f"Out-of-range HTML {attr}={raw!r} on player history table"
        )
    return value


def _expand_table_grid(rows: list[Tag]) -> list[list[Tag]]:
    """Expand an HTML table's ``rowspan``/``colspan`` grid generically.

    Skips pure blank horizontal divider rows (``<td colspan="13"></td>``) that
    separate ties on RFETM player history pages.
    """
    active_spans: dict[int, tuple[int, Tag]] = {}
    expanded: list[list[Tag]] = []

    for row in rows:
        raw_cells = _direct_cells(row)
        if not raw_cells:
            continue

        # Pure empty divider row separating ties (e.g. <td colspan="13"></td>).
        if (
            len(raw_cells) == 1
            and not _clean_text(raw_cells[0].get_text(" ", strip=True))
            and _parse_positive_span(raw_cells[0].get("colspan"), attr="colspan") >= 10
        ):
            # Decrement any dangling spans just in case, though RFETM dividers
            # appear strictly between completed rowspans.
            next_spans: dict[int, tuple[int, Tag]] = {}
            for col_idx, (rem, span_cell) in active_spans.items():
                if rem > 1:
                    next_spans[col_idx] = (rem - 1, span_cell)
            active_spans = next_spans
            continue

        resolved: list[Tag] = []
        next_spans = {}
        raw_idx = 0
        col = 0
        while raw_idx < len(raw_cells) or col in active_spans:
            if col in active_spans:
                rem, span_cell = active_spans[col]
                resolved.append(span_cell)
                if rem > 1:
                    next_spans[col] = (rem - 1, span_cell)
                col += 1
            else:
                cell = raw_cells[raw_idx]
                raw_idx += 1
                colspan = _parse_positive_span(cell.get("colspan"), attr="colspan")
                rowspan = _parse_positive_span(cell.get("rowspan"), attr="rowspan")
                for offset in range(colspan):
                    resolved.append(cell)
                    if rowspan > 1:
                        next_spans[col + offset] = (rowspan - 1, cell)
                col += colspan

        active_spans = next_spans
        expanded.append(resolved)

    return expanded


def _parse_div_jor_link(cell: Tag, *, context: str) -> dict[str, Any]:
    """Extract ``(liga_id, liga_code, grupo, subgrupo, sexo, jornada)``."""
    anchor = cell.find("a", href=True)
    if anchor is None:
        raise ApiPayloadError(f"Missing div_jor link on {context}")
    href = str(anchor.get("href", "")).strip()
    qs = parse_qs(urlparse(href).query, keep_blank_values=True)

    liga_vals = qs.get("liga")
    grupo_vals = qs.get("grupo")
    jornada_vals = qs.get("jornada")
    sexo_vals = qs.get("sexo")
    if not liga_vals or not grupo_vals or not jornada_vals or not sexo_vals:
        raise ApiPayloadError(f"Incomplete div_jor link {href!r} on {context}")

    liga_code = liga_vals[0].strip()
    liga_id = decode_spain_liga_code(liga_code)
    if liga_id is None:
        raise ApiPayloadError(f"Invalid base64 liga={liga_code!r} on {context}")

    grupo_raw = grupo_vals[0].strip()
    jornada_raw = jornada_vals[0].strip()
    if not _is_ascii_digits(grupo_raw, max_len=2) or not _is_ascii_digits(
        jornada_raw, max_len=2
    ):
        raise ApiPayloadError(f"Non-numeric grupo/jornada in {href!r} on {context}")

    try:
        validated_liga_code = validate_spain_liga_code(
            liga_code, require_in_scope=False
        )
        grupo = validate_spain_grupo(int(grupo_raw))
        subgrupo = validate_spain_subgrupo(qs.get("subgrupo", [""])[0])
        jornada = validate_spain_jornada(int(jornada_raw))
        sexo = validate_spain_sexo(sexo_vals[0])
    except ValueError as error:
        raise ApiPayloadError(
            f"Invalid div_jor query params in {href!r} on {context}: {error}"
        ) from error

    return {
        "liga_id": liga_id,
        "liga_code": validated_liga_code,
        "grupo": grupo,
        "subgrupo": subgrupo,
        "sexo": sexo,
        "jornada": jornada,
    }


def _find_player_history_table(main_col: Tag) -> Tag | None:
    """Locate the ``PARTIDOS INDIVIDUALES DISPUTADOS`` match table."""
    # Prefer the table immediately following the 'PARTIDOS INDIVIDUALES' heading.
    for heading in main_col.find_all(["h2", "h3", "h4"]):
        if "partidos individuales" in _fold_ascii(heading.get_text(" ", strip=True)):
            sibling_table = heading.find_next_sibling("table")
            if sibling_table is not None:
                return sibling_table
            next_table = heading.find_next("table")
            if next_table is not None and main_col in next_table.parents:
                return next_table

    # Fallback: table inside main_col containing jugador= links & score rows.
    for table in main_col.find_all("table"):
        if table.find_parent("table") is not None:
            continue
        if "table-borderer" in _tag_classes(table):
            continue
        if table.find("a", href=_JUGADOR_HREF_RE) is not None:
            return table
    return None


def parse_player_history_page(
    html: str,
    *,
    season: str,
    lic: str,
    tempo_b64: str,
) -> dict[str, Any]:
    """Parse one RFETM ``jugador=`` history page, canonicalizing to ``(abc, xyz)``."""
    validated_season, _ = validate_spain_season(season)
    validated_lic = validate_spain_lic(lic)
    validated_tempo = validate_spain_tempo_b64(tempo_b64)
    context = f"player history {validated_season}:{validated_lic}"

    soup = BeautifulSoup(html, "html.parser")
    _reject_error_shell(html, soup, context=context)
    main_col = _require_main_col(soup, context=context)

    h1 = main_col.find("h1")
    folded_body = _fold_ascii(main_col.get_text(" ", strip=True))
    if (
        "partidos individuales" not in folded_body
        and "partidos jugados" not in folded_body
    ):
        raise ApiPayloadError(f"Missing RFETM player stats/history marker on {context}")

    header_name: str | None = None
    club_name: str | None = None
    if h1 is not None:
        span = h1.find("span")
        if span is not None:
            club_name = _optional_text(span.get_text(" ", strip=True))
        h1_frag = BeautifulSoup(str(h1), "html.parser")
        for sp in h1_frag.find_all("span"):
            sp.decompose()
        header_name = _optional_text(h1_frag.get_text(" ", strip=True))

    history_table = _find_player_history_table(main_col)
    rubbers: list[dict[str, Any]] = []

    if history_table is not None:
        expanded_rows = _expand_table_grid(_direct_rows(history_table))
        for row_idx, cells in enumerate(expanded_rows, start=1):
            if all(cell.name == "th" for cell in cells):
                continue
            row_context = f"{context} row {row_idx}"
            if len(cells) < 12:
                raise ApiPayloadError(
                    f"Expected >= 12 resolved cells after rowspan expansion on "
                    f"{row_context}, got {len(cells)}"
                )

            slot_self = _clean_text(cells[0].get_text(" ", strip=True)).upper()
            slot_opp = _clean_text(cells[2].get_text(" ", strip=True)).upper()

            self_p1_id, self_p1_name, _, _ = _parse_player_links(
                cells[1], discipline="singles"
            )
            opp_p1_id, opp_p1_name, _, _ = _parse_player_links(
                cells[3], discipline="singles"
            )
            if (
                self_p1_id is None
                or self_p1_name is None
                or opp_p1_id is None
                or opp_p1_name is None
            ):
                raise ApiPayloadError(f"Missing player link on {row_context}")

            div_jor = _parse_div_jor_link(cells[11], context=row_context)

            games_self_opp: list[list[int]] = []
            for game_cell in cells[4:9]:
                raw_game = _clean_text(game_cell.get_text(" ", strip=True))
                if not raw_game:
                    continue
                parsed_game = _parse_score_pair(raw_game)
                if parsed_game is None:
                    raise ApiPayloadError(
                        f"Malformed game score {raw_game!r} on {row_context}"
                    )
                games_self_opp.append([parsed_game[0], parsed_game[1]])

            raw_sets = _clean_text(cells[9].get_text(" ", strip=True))
            parsed_sets = _parse_score_pair(raw_sets)
            if parsed_sets is None:
                raise ApiPayloadError(
                    f"Malformed or missing set score {raw_sets!r} on {row_context}"
                )
            self_sets, opp_sets = parsed_sets

            match_date_raw = _clean_text(cells[10].get_text(" ", strip=True))
            match_date_local = (
                _parse_es_date(match_date_raw) if match_date_raw else None
            )

            if slot_self in _ABC_SLOTS and slot_opp in _XYZ_SLOTS:
                slot_abc, slot_xyz = slot_self, slot_opp
                abc_lic, abc_raw_name = self_p1_id, self_p1_name
                xyz_lic, xyz_raw_name = opp_p1_id, opp_p1_name
                abc_sets_won, xyz_sets_won = self_sets, opp_sets
                games_abc_xyz = games_self_opp
            elif slot_self in _XYZ_SLOTS and slot_opp in _ABC_SLOTS:
                slot_abc, slot_xyz = slot_opp, slot_self
                abc_lic, abc_raw_name = opp_p1_id, opp_p1_name
                xyz_lic, xyz_raw_name = self_p1_id, self_p1_name
                abc_sets_won, xyz_sets_won = opp_sets, self_sets
                games_abc_xyz = [[g[1], g[0]] for g in games_self_opp]
            else:
                raise ApiPayloadError(
                    f"Unexpected player history slots ({slot_self!r}, {slot_opp!r}) "
                    f"on {row_context}"
                )

            rubbers.append(
                {
                    "liga_id": div_jor["liga_id"],
                    "liga_code": div_jor["liga_code"],
                    "grupo": div_jor["grupo"],
                    "subgrupo": div_jor["subgrupo"],
                    "sexo": div_jor["sexo"],
                    "jornada": div_jor["jornada"],
                    "match_date_local": match_date_local,
                    "slot_abc": slot_abc,
                    "slot_xyz": slot_xyz,
                    "abc_lic": abc_lic,
                    "abc_raw_name": abc_raw_name,
                    "xyz_lic": xyz_lic,
                    "xyz_raw_name": xyz_raw_name,
                    "abc_sets_won": abc_sets_won,
                    "xyz_sets_won": xyz_sets_won,
                    "games": games_abc_xyz,
                }
            )

    return {
        "season": validated_season,
        "lic": validated_lic,
        "tempo_b64": validated_tempo,
        "header_name": header_name,
        "club_name": club_name,
        "rubbers": rubbers,
    }
