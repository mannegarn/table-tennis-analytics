"""Pure-stdlib HTML parsers for All-Japan Championships (``japantabletennis.com/AJ/``).

All parsers raise :class:`tt_stats.core.clients.http.ApiPayloadError` when
required page markers are missing, malformed, or belong to the wrong edition or
category, so broken responses can never land as empty or corrupt data.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlparse

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.jtta_routes import (
    MAX_JTTA_FISCAL_YEAR,
    MIN_JTTA_FISCAL_YEAR,
    JttaCategory,
    validate_jtta_category,
    validate_jtta_fiscal_year,
    validate_jtta_timetable_file,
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
_CLOSES_P_TAGS = frozenset(
    {
        "div",
        "dl",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "nav",
        "ol",
        "p",
        "table",
        "ul",
    }
)
_IGNORED_TEXT_TAGS = frozenset({"script", "style"})
_TABLE_SECTION_TAGS = frozenset({"thead", "tbody", "tfoot"})
_TABLE_CELL_TAGS = frozenset({"td", "th"})

# Full-width ASCII digits/punctuation normalization used on headings, times,
# round labels, scores, and affiliations.
_FULLWIDTH_ASCII_TABLE = str.maketrans(
    "\uff10\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19"
    "\uff1a\uff0d\uff0f\uff08\uff09",
    "0123456789:-/()",
)

_RESULT_DIR_RE = re.compile(r"^result([1-9][0-9]{3})/?$", re.ASCII)
_NAV_DATE_RE = re.compile(r"([0-9]{1,2})\s*/\s*([0-9]{1,2})", re.ASCII)
_HEADING_DATE_RE = re.compile(r"([0-9]{1,2})\s*月\s*([0-9]{1,2})\s*日")
_TIME_HHMM_RE = re.compile(r"\b([01]?[0-9]|2[0-3]):([0-5][0-9])\b", re.ASCII)
# Enforce matching category prefix/end via backreferences so cross-category
# hrefs like show.cgi?WS+MS1101 or show.cgi?MS1701-WS1704 are rejected.
_SINGLE_MATCH_HREF_RE = re.compile(
    r"^show\.cgi\?(?:(?P<prefix>MS|WS)\+)?(?P<code>(?P<cat>MS|WS)(?P<num>[0-9]{4}))$",
    re.ASCII,
)
_RANGE_MATCH_HREF_RE = re.compile(
    r"^show\.cgi\?(?:(?P<prefix>MS|WS)\+)?"
    r"(?P<start_code>(?P<cat>MS|WS)(?P<start_num>[0-9]{4}))-"
    r"(?P<end_cat>MS|WS)?(?P<end_num>[0-9]{4})$",
    re.ASCII,
)
_MATCH_HEADER_RE = re.compile(
    r"^(男子シングルス|女子シングルス)\s+(.+?)\s*:\s*試合番号\s*([0-9]{4})$"
)
_AFFILIATION_PREF_RE = re.compile(r"^(.*?)\(([^()]+)\)$")
_WINNER_PREFIX_RE = re.compile(r"^勝者\s*[:\uff1a]\s*(.*)$")
_POSITIVE_INT_RE = re.compile(r"^[1-9][0-9]*$", re.ASCII)
_MAX_RANGE_EXPANSION = 200


@dataclass
class _Node:
    """Minimal HTML DOM node preserving element hierarchy and text fragments."""

    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[_Node | str] = field(default_factory=list)

    def classes(self) -> set[str]:
        raw = self.attrs.get("class", "")
        return {tok for tok in raw.split() if tok}

    def has_class(self, name: str) -> bool:
        return name in self.classes()

    def text(self, *, sep: str = " ", preserve_br: bool = False) -> str:
        parts: list[str] = []

        def _walk(node: _Node) -> None:
            for child in node.children:
                if isinstance(child, str):
                    parts.append(child)
                elif child.tag in _IGNORED_TEXT_TAGS:
                    continue
                elif child.tag == "br":
                    parts.append("\n" if preserve_br else sep)
                else:
                    _walk(child)

        _walk(self)
        joined = "".join(parts)
        if preserve_br:
            lines = [
                _collapse_ws(line) for line in joined.splitlines() if _collapse_ws(line)
            ]
            return "\n".join(lines)
        return _collapse_ws(joined)

    def find_all(
        self,
        tag: str,
        *,
        stop_inside_tags: frozenset[str] = frozenset(),
    ) -> list[_Node]:
        out: list[_Node] = []

        def _walk(node: _Node) -> None:
            for child in node.children:
                if not isinstance(child, _Node):
                    continue
                if child.tag == tag:
                    out.append(child)
                if child.tag in stop_inside_tags:
                    continue
                _walk(child)

        _walk(self)
        return out

    def find_by_id(self, element_id: str) -> _Node | None:
        for child in self.children:
            if not isinstance(child, _Node):
                continue
            if child.attrs.get("id") == element_id:
                return child
            found = child.find_by_id(element_id)
            if found is not None:
                return found
        return None


class _Html4TreeBuilder(HTMLParser):
    """HTML 4.01 tolerant tree builder handling omitted closing tags.

    ``japantabletennis.com/AJ/`` pages are authored in legacy HTML 4.01 and
    routinely omit ``</li>``, ``</dt>``, ``</dd>``, ``</td>``, ``</option>``,
    and even close ``<tr>`` with another ``<tr>``. Implicit closes unwind up
    to the outermost matching element within the enclosing scope so omitted
    ``</td>`` before ``<tr>`` never nests rows inside prior rows.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node(tag="document")
        self._stack: list[_Node] = [self.root]

    def _close_if_top(self, tags: frozenset[str]) -> None:
        while len(self._stack) > 1 and self._stack[-1].tag in tags:
            self._stack.pop()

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
        if lower in _CLOSES_P_TAGS:
            self._close_if_top(frozenset({"p"}))
        if lower == "li":
            self._close_inside_scope(frozenset({"li"}), frozenset({"ul", "ol"}))
        elif lower in {"dt", "dd"}:
            self._close_inside_scope(frozenset({"dt", "dd"}), frozenset({"dl"}))
        elif lower == "option":
            self._close_if_top(frozenset({"option"}))
        elif lower in _TABLE_CELL_TAGS:
            self._close_inside_scope(
                _TABLE_CELL_TAGS,
                frozenset({"tr", "table"}),
            )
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
        node = _Node(tag=lower, attrs=attr_map)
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
        self._stack[-1].children.append(_Node(tag=lower, attrs=attr_map))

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


def _parse_dom(html: str) -> _Node:
    if not isinstance(html, str) or not html.strip():
        raise ApiPayloadError("Empty HTML string passed to JTTA parser")
    builder = _Html4TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def _collapse_ws(text: str) -> str:
    return " ".join(text.replace("\u3000", " ").split())


def _direct_table_rows(table: _Node) -> list[_Node]:
    """Return direct ``<tr>`` rows of ``table``, skipping nested ``<table>``s."""
    rows: list[_Node] = []
    for child in table.children:
        if not isinstance(child, _Node):
            continue
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in _TABLE_SECTION_TAGS:
            for sub in child.children:
                if isinstance(sub, _Node) and sub.tag == "tr":
                    rows.append(sub)
    return rows


def _direct_row_cells(row: _Node) -> list[_Node]:
    """Return direct ``<td>`` / ``<th>`` cells of ``row``."""
    return [
        child
        for child in row.children
        if isinstance(child, _Node) and child.tag in _TABLE_CELL_TAGS
    ]


def _parse_span(raw: str | None) -> int:
    if not raw:
        return 1
    cleaned = raw.strip()
    if _POSITIVE_INT_RE.fullmatch(cleaned):
        val = int(cleaned)
        return val if val <= 50 else 1
    return 1


def _resolve_jtta_date(*, fiscal_year: int, month: int, day: int) -> dt.date:
    """Resolve an All-Japan month/day against ``fiscal_year``.

    Japanese fiscal years run April through March; All-Japan Championships take
    place in January (and early February for split doubles), i.e.
    ``fiscal_year + 1``. Months April..December map to ``fiscal_year``.
    """
    calendar_year = fiscal_year + 1 if month <= 3 else fiscal_year
    try:
        return dt.date(calendar_year, month, day)
    except ValueError as error:
        raise ApiPayloadError(
            f"Invalid calendar date {calendar_year}-{month:02d}-{day:02d} "
            f"for fiscal_year={fiscal_year}"
        ) from error


def _clean_href(raw_href: str | None) -> str:
    if not raw_href:
        return ""
    return raw_href.strip()


def _parse_single_match_href(href: str) -> str | None:
    """Return validated ``MS####``/``WS####`` code from a single-match href."""
    match = _SINGLE_MATCH_HREF_RE.fullmatch(href)
    if match is None:
        return None
    prefix = match.group("prefix")
    cat = match.group("cat")
    if prefix is not None and prefix != cat:
        return None
    return match.group("code")


def _parse_affiliation(raw_aff: str) -> tuple[str | None, str | None]:
    """Split ``'木下グループ(神奈川)'`` into ``('木下グループ', '神奈川')``."""
    cleaned = _collapse_ws(raw_aff)
    if not cleaned:
        return None, None
    # Normalize full-width parentheses across the affiliation string.
    normalized = cleaned.replace("\uff08", "(").replace("\uff09", ")")
    match = _AFFILIATION_PREF_RE.fullmatch(normalized)
    if match is None:
        return cleaned, None
    club = match.group(1).strip() or None
    pref = match.group(2).strip() or None
    return club, pref


# --- 1. Archive root index (/AJ/) -------------------------------------------


def parse_archive_index(html: str) -> list[dict[str, Any]]:
    """Parse ``https://www.japantabletennis.com/AJ/`` into fiscal-year editions."""
    doc = _parse_dom(html)
    editions_by_fy: dict[int, str | None] = {}

    for anchor in doc.find_all("a"):
        href = _clean_href(anchor.attrs.get("href"))
        if not href:
            continue
        try:
            parsed_url = urlparse(href)
        except ValueError:
            continue
        if (
            parsed_url.scheme
            or parsed_url.netloc
            or parsed_url.params
            or parsed_url.query
        ):
            continue
        match = _RESULT_DIR_RE.fullmatch(parsed_url.path)
        if match is None:
            continue
        fy = int(match.group(1))
        if not (MIN_JTTA_FISCAL_YEAR <= fy <= MAX_JTTA_FISCAL_YEAR):
            continue
        label = anchor.text() or None
        if fy not in editions_by_fy:
            editions_by_fy[fy] = label
            continue
        existing = editions_by_fy[fy]
        if existing is None:
            editions_by_fy[fy] = label
        elif label is not None and existing != label:
            raise ApiPayloadError(
                f"Conflicting archive labels for result{fy}/: {existing!r} vs {label!r}"
            )

    if not editions_by_fy:
        raise ApiPayloadError(
            "No result{YYYY}/ edition links found on JTTA archive index page"
        )

    return [
        {
            "fiscal_year": fy,
            "event_year": fy + 1,
            "edition_label": editions_by_fy[fy] or f"{fy + 1} 年 ({fy} 年度)",
        }
        for fy in sorted(editions_by_fy)
    ]


# --- 2. Edition index (/AJ/result{YYYY}/) -----------------------------------


def parse_edition_index(html: str, *, fiscal_year: int) -> dict[str, Any]:
    """Parse one edition index page into edition date bounds and timetable files."""
    fy = validate_jtta_fiscal_year(fiscal_year)
    doc = _parse_dom(html)

    title_nodes = doc.find_all("title")
    page_title = title_nodes[0].text() if title_nodes else None

    nav = doc.find_by_id("navigation")
    if nav is None:
        nav_nodes = doc.find_all("nav")
        nav = nav_nodes[0] if nav_nodes else doc

    raw_links: list[dict[str, Any]] = []
    grouped: dict[str, dict[str, Any]] = {}

    for anchor in nav.find_all("a"):
        href = _clean_href(anchor.attrs.get("href"))
        if not href:
            continue
        try:
            parsed_url = urlparse(href)
        except ValueError:
            continue
        if (
            parsed_url.scheme
            or parsed_url.netloc
            or parsed_url.params
            or parsed_url.query
        ):
            continue
        # Use removeprefix (never lstrip) so ../timetable1.shtml or
        # /timetable1.shtml cannot bypass validate_jtta_timetable_file.
        filename = parsed_url.path.removeprefix("./")
        try:
            validated_file = validate_jtta_timetable_file(filename)
        except ValueError:
            continue

        label_text = anchor.text()
        ascii_label = label_text.translate(_FULLWIDTH_ASCII_TABLE)
        date_match = _NAV_DATE_RE.search(ascii_label)
        if date_match is None:
            raise ApiPayloadError(
                f"Timetable link {validated_file!r} in result{fy}/ has no M/D date: "
                f"{label_text!r}"
            )
        day_date = _resolve_jtta_date(
            fiscal_year=fy,
            month=int(date_match.group(1)),
            day=int(date_match.group(2)),
        )
        raw_links.append(
            {
                "timetable_file": validated_file,
                "label": label_text,
                "date": day_date.isoformat(),
            }
        )
        entry = grouped.get(validated_file)
        if entry is None:
            grouped[validated_file] = {
                "timetable_file": validated_file,
                "labels": [label_text],
                "dates": [day_date],
            }
        else:
            if label_text not in entry["labels"]:
                entry["labels"].append(label_text)
            entry["dates"].append(day_date)

    if not grouped:
        raise ApiPayloadError(
            f"No linked timetable*.shtml pages found on JTTA result{fy}/ index"
        )

    timetables: list[dict[str, Any]] = []
    all_dates: list[dt.date] = []
    for entry in grouped.values():
        dates: list[dt.date] = entry["dates"]
        all_dates.extend(dates)
        timetables.append(
            {
                "timetable_file": entry["timetable_file"],
                "day_label": " / ".join(entry["labels"]),
                "first_date": min(dates).isoformat(),
                "last_date": max(dates).isoformat(),
            }
        )

    timetables.sort(key=lambda item: (item["first_date"], item["timetable_file"]))
    return {
        "fiscal_year": fy,
        "event_year": fy + 1,
        "page_title": page_title,
        "start_date": min(all_dates).isoformat(),
        "end_date": max(all_dates).isoformat(),
        "timetables": timetables,
        "raw_timetable_links": raw_links,
    }


# --- 3. Daily timetable page (/AJ/result{YYYY}/timetable*.shtml) ------------


def _expand_timetable_table(
    table: _Node,
    *,
    current_date: dt.date,
    current_heading: str,
) -> list[dict[str, Any]]:
    """Extract MS/WS match slots from one ``<table class="timetable">``."""
    rows = _direct_table_rows(table)
    if not rows:
        return []

    # Build a 2D cell grid respecting colspan and rowspan without overwriting
    # occupied coordinates or losing trailing rowspan cells on shorter rows.
    occupied: dict[tuple[int, int], _Node] = {}
    row_grids: list[dict[int, _Node]] = []
    for row_idx, row in enumerate(rows):
        col_idx = 0
        for cell in _direct_row_cells(row):
            while (row_idx, col_idx) in occupied:
                col_idx += 1
            colspan = _parse_span(cell.attrs.get("colspan"))
            rowspan = _parse_span(cell.attrs.get("rowspan"))
            for dr in range(rowspan):
                for dc in range(colspan):
                    coord = (row_idx + dr, col_idx + dc)
                    if coord not in occupied:
                        occupied[coord] = cell
            col_idx += colspan
        row_map = {c: node for (r, c), node in occupied.items() if r == row_idx}
        row_grids.append(row_map)

    # Row 0 holds the scheduled JST start times across columns 1..N.
    header_row = row_grids[0]
    col_times: dict[int, str | None] = {}
    for c_idx, cell in header_row.items():
        ascii_text = cell.text().translate(_FULLWIDTH_ASCII_TABLE)
        t_match = _TIME_HHMM_RE.search(ascii_text)
        if t_match is not None:
            col_times[c_idx] = f"{int(t_match.group(1)):02d}:{t_match.group(2)}"
        else:
            col_times[c_idx] = None

    # Seed seen_cell_ids with Row 0 cells so a header rowspan never re-enters body rows.
    seen_cell_ids: set[int] = {id(cell) for cell in header_row.values()}
    slots: list[dict[str, Any]] = []
    for row_idx in range(1, len(row_grids)):
        row_map = row_grids[row_idx]
        court_cell = row_map.get(0)
        court_text = (
            court_cell.text().translate(_FULLWIDTH_ASCII_TABLE)
            if court_cell is not None
            else ""
        )
        table_number = court_text if _POSITIVE_INT_RE.fullmatch(court_text) else None

        for c_idx in sorted(row_map):
            if c_idx == 0:
                continue
            cell = row_map[c_idx]
            if id(cell) in seen_cell_ids:
                continue
            seen_cell_ids.add(id(cell))
            start_time = col_times.get(c_idx)
            # Only inspect direct cell anchors (never nested mini-table text).
            for anchor in cell.find_all("a", stop_inside_tags=frozenset({"table"})):
                href = _clean_href(anchor.attrs.get("href"))
                match_code = _parse_single_match_href(href)
                if match_code is None:
                    continue
                slots.append(
                    {
                        "match_code": match_code,
                        "category": match_code[:2],
                        "match_date": current_date.isoformat(),
                        "start_time_jst": start_time,
                        "table_number": table_number,
                        "day_heading": current_heading,
                        "source": "table",
                    }
                )
    return slots


def _extract_list_range_slots(
    ul_node: _Node,
    *,
    current_date: dt.date,
    current_heading: str,
) -> list[dict[str, Any]]:
    """Extract MS/WS match-range fallback slots from a ``<ul>`` under a day heading."""
    slots: list[dict[str, Any]] = []
    for anchor in ul_node.find_all("a"):
        href = _clean_href(anchor.attrs.get("href"))
        range_match = _RANGE_MATCH_HREF_RE.fullmatch(href)
        if range_match is not None:
            prefix = range_match.group("prefix")
            category = range_match.group("cat")
            end_cat = range_match.group("end_cat")
            if (prefix is not None and prefix != category) or (
                end_cat is not None and end_cat != category
            ):
                raise ApiPayloadError(
                    f"Cross-category match range in timetable list link: {href!r}"
                )
            start_num = int(range_match.group("start_num"))
            end_num = int(range_match.group("end_num"))
            if end_num < start_num or (end_num - start_num) > _MAX_RANGE_EXPANSION:
                raise ApiPayloadError(
                    f"Invalid match range in timetable list link: {href!r}"
                )
            for num in range(start_num, end_num + 1):
                slots.append(
                    {
                        "match_code": f"{category}{num:04d}",
                        "category": category,
                        "match_date": current_date.isoformat(),
                        "start_time_jst": None,
                        "table_number": None,
                        "day_heading": current_heading,
                        "source": "list_range",
                    }
                )
            continue

        match_code = _parse_single_match_href(href)
        if match_code is not None:
            slots.append(
                {
                    "match_code": match_code,
                    "category": match_code[:2],
                    "match_date": current_date.isoformat(),
                    "start_time_jst": None,
                    "table_number": None,
                    "day_heading": current_heading,
                    "source": "list_range",
                }
            )
    return slots


def parse_timetable_page(
    html: str,
    *,
    fiscal_year: int,
    timetable_file: str,
) -> dict[str, Any]:
    """Parse one All-Japan ``timetable*.shtml`` page into MS/WS schedule slots.

    Handles both multi-day pages (``result2024``/``result2025``
    ``timetable5.shtml`` which carry Day 5 and Day 6 sequentially) and
    court-TBD range lists (such as ``result2024`` QF/SF ``<ul>`` links
    ``show.cgi?MS1701-MS1704``).
    """
    fy = validate_jtta_fiscal_year(fiscal_year)
    validated_file = validate_jtta_timetable_file(timetable_file)
    doc = _parse_dom(html)

    content = doc.find_by_id("content")
    if content is None:
        raise ApiPayloadError(
            f"Missing #content container in JTTA result{fy}/{validated_file}"
        )

    day_headings: list[dict[str, str]] = []
    table_count = 0
    current_date: dt.date | None = None
    current_heading: str | None = None
    slots_by_code: dict[str, dict[str, Any]] = {}

    def _record_slot(slot: dict[str, Any]) -> None:
        code = slot["match_code"]
        existing = slots_by_code.get(code)
        if existing is None:
            slots_by_code[code] = slot
            return
        # Table entries (exact court + JST start time) beat list_range fallbacks.
        if existing["source"] == "table" and slot["source"] == "list_range":
            if existing["match_date"] != slot["match_date"]:
                raise ApiPayloadError(
                    f"Conflicting dates for {code} in result{fy}/{validated_file}: "
                    f"table={existing['match_date']} vs list={slot['match_date']}"
                )
            return
        if existing["source"] == "list_range" and slot["source"] == "table":
            if existing["match_date"] != slot["match_date"]:
                raise ApiPayloadError(
                    f"Conflicting dates for {code} in result{fy}/{validated_file}: "
                    f"list={existing['match_date']} vs table={slot['match_date']}"
                )
            slots_by_code[code] = slot
            return
        if existing != slot:
            raise ApiPayloadError(
                f"Conflicting duplicate slot for {code} in "
                f"result{fy}/{validated_file}: {existing!r} vs {slot!r}"
            )

    def _walk(node: _Node) -> None:
        nonlocal current_date, current_heading, table_count
        for child in node.children:
            if not isinstance(child, _Node):
                continue
            if child.tag == "h4":
                heading_text = child.text()
                ascii_heading = heading_text.translate(_FULLWIDTH_ASCII_TABLE)
                d_match = _HEADING_DATE_RE.search(ascii_heading)
                if d_match is not None:
                    current_date = _resolve_jtta_date(
                        fiscal_year=fy,
                        month=int(d_match.group(1)),
                        day=int(d_match.group(2)),
                    )
                    current_heading = heading_text
                    day_headings.append(
                        {
                            "heading": heading_text,
                            "date": current_date.isoformat(),
                        }
                    )
                continue
            if child.tag == "table" and child.has_class("timetable"):
                table_count += 1
                if current_date is None or current_heading is None:
                    raise ApiPayloadError(
                        f"Timetable table appeared before any dated <h4> heading "
                        f"in result{fy}/{validated_file}"
                    )
                for slot in _expand_timetable_table(
                    child,
                    current_date=current_date,
                    current_heading=current_heading,
                ):
                    _record_slot(slot)
                continue
            if child.tag == "ul" and current_date is not None and current_heading:
                for slot in _extract_list_range_slots(
                    child,
                    current_date=current_date,
                    current_heading=current_heading,
                ):
                    _record_slot(slot)
                continue
            _walk(child)

    _walk(content)

    if not day_headings or table_count == 0:
        raise ApiPayloadError(
            f"Missing timetable markers (headings={len(day_headings)}, "
            f"tables={table_count}) in result{fy}/{validated_file}"
        )

    slots = sorted(
        slots_by_code.values(),
        key=lambda item: (item["match_date"], item["match_code"]),
    )
    return {
        "fiscal_year": fy,
        "event_year": fy + 1,
        "timetable_file": validated_file,
        "day_headings": day_headings,
        "slots": slots,
    }


# --- 4. Match sheet page (/AJ/result{YYYY}/show.cgi?kind=MS|WS&ID=...) ------


def _parse_draw_number(raw: str) -> int | None:
    cleaned = _collapse_ws(raw).translate(_FULLWIDTH_ASCII_TABLE)
    if not cleaned:
        return None
    if not _POSITIVE_INT_RE.fullmatch(cleaned):
        raise ApiPayloadError(f"Invalid JTTA draw number: {raw!r}")
    return int(cleaned)


def _parse_player_slot(cell: _Node) -> dict[str, Any]:
    """Parse one player ``<td>`` containing ``<dl><dt><a>name</a><dd>affil</dl>``."""
    name_ja = ""
    dt_nodes = cell.find_all("dt")
    if dt_nodes:
        dt_anchors = dt_nodes[0].find_all("a")
        name_ja = dt_anchors[0].text() if dt_anchors else dt_nodes[0].text()
    else:
        anchors = cell.find_all("a")
        name_ja = anchors[0].text() if anchors else ""

    dd_nodes = cell.find_all("dd")
    affiliation_raw = dd_nodes[0].text() if dd_nodes else ""

    name_clean = name_ja or None
    aff_clean = affiliation_raw or None
    club_ja, prefecture_ja = _parse_affiliation(affiliation_raw)
    return {
        "name_ja": name_clean,
        "affiliation_raw": aff_clean,
        "club_ja": club_ja,
        "prefecture_ja": prefecture_ja,
    }


def parse_matches_page(
    html: str,
    *,
    fiscal_year: int,
    category: JttaCategory,
) -> dict[str, Any]:
    """Parse one ``show.cgi`` senior singles match sheet (``MS`` or ``WS``)."""
    fy = validate_jtta_fiscal_year(fiscal_year)
    cat = validate_jtta_category(category)
    expected_label_ja = "男子シングルス" if cat == "MS" else "女子シングルス"
    doc = _parse_dom(html)

    game_tables = [tbl for tbl in doc.find_all("table") if tbl.has_class("game")]
    has_search_form = any(
        "search.cgi" in form.attrs.get("action", "") for form in doc.find_all("form")
    )
    if not game_tables and not has_search_form:
        raise ApiPayloadError(
            f"Missing show.cgi page markers in result{fy} category={cat}"
        )

    matches: list[dict[str, Any]] = []
    seen_codes: set[str] = set()

    for tbl in game_tables:
        rows = _direct_table_rows(tbl)
        if len(rows) != 4:
            raise ApiPayloadError(
                f"Expected 4 rows in <table class='game'> for result{fy} {cat}, "
                f"got {len(rows)}"
            )

        # Row 0: "<category_ja> <round_ja>: 試合番号 <4-digit>" + anchor.
        # Normalize full-width digits/colon so round labels are ASCII-digit
        # canonical ("1回戦".."6回戦") and full-width match numbers also parse.
        hdr_text = rows[0].text().translate(_FULLWIDTH_ASCII_TABLE)
        hdr_match = _MATCH_HEADER_RE.fullmatch(hdr_text)
        if hdr_match is None:
            raise ApiPayloadError(
                f"Unrecognized match header in result{fy} {cat}: {hdr_text!r}"
            )
        cat_label_ja, round_label_ja, match_num_str = hdr_match.groups()
        if cat_label_ja != expected_label_ja:
            raise ApiPayloadError(
                f"Category mismatch in result{fy} {cat}: "
                f"expected {expected_label_ja!r}, got {cat_label_ja!r}"
            )
        match_code = f"{cat}{match_num_str}"

        hdr_anchors = rows[0].find_all("a")
        if hdr_anchors:
            href = _clean_href(hdr_anchors[0].attrs.get("href"))
            parsed_code = _parse_single_match_href(href)
            if parsed_code != match_code:
                raise ApiPayloadError(
                    f"Header anchor {href!r} disagrees with match code "
                    f"{match_code!r} in result{fy} {cat}"
                )

        if match_code in seen_codes:
            raise ApiPayloadError(
                f"Duplicate match_code {match_code!r} in result{fy} {cat}"
            )
        seen_codes.add(match_code)

        # Row 1: p1_draw, p1_dl, score_th, p2_dl, p2_draw
        r1_cells = _direct_row_cells(rows[1])
        if len(r1_cells) != 5:
            raise ApiPayloadError(
                f"Expected 5 cells in row 1 of {match_code} (result{fy}), "
                f"got {len(r1_cells)}"
            )
        p1_draw = _parse_draw_number(r1_cells[0].text())
        p1_slot = _parse_player_slot(r1_cells[1])
        score_raw = r1_cells[2].text().translate(_FULLWIDTH_ASCII_TABLE)
        p2_slot = _parse_player_slot(r1_cells[3])
        p2_draw = _parse_draw_number(r1_cells[4].text())

        if (p1_draw is None) != (p1_slot["name_ja"] is None):
            raise ApiPayloadError(
                f"Mismatched p1 draw/name presence on {match_code} (result{fy}): "
                f"draw={p1_draw!r}, name={p1_slot['name_ja']!r}"
            )
        if p1_slot["name_ja"] is None and p1_slot["affiliation_raw"] is not None:
            raise ApiPayloadError(
                f"p1 affiliation without player name on {match_code} (result{fy})"
            )
        if (p2_draw is None) != (p2_slot["name_ja"] is None):
            raise ApiPayloadError(
                f"Mismatched p2 draw/name presence on {match_code} (result{fy}): "
                f"draw={p2_draw!r}, name={p2_slot['name_ja']!r}"
            )
        if p2_slot["name_ja"] is None and p2_slot["affiliation_raw"] is not None:
            raise ApiPayloadError(
                f"p2 affiliation without player name on {match_code} (result{fy})"
            )
        if p1_slot["name_ja"] is None and p2_slot["name_ja"] is None:
            raise ApiPayloadError(
                f"Both player slots are blank on {match_code} (result{fy})"
            )
        if not score_raw:
            raise ApiPayloadError(f"Blank overall score on {match_code} (result{fy})")

        # Row 2: single cell with <br>-separated game scores or "w / o" / "--"
        r2_cells = _direct_row_cells(rows[2])
        if len(r2_cells) != 1:
            raise ApiPayloadError(
                f"Expected 1 cell in row 2 of {match_code} (result{fy}), "
                f"got {len(r2_cells)}"
            )
        r2_text = r2_cells[0].text(preserve_br=True).translate(_FULLWIDTH_ASCII_TABLE)
        game_scores_raw = [line for line in r2_text.splitlines() if line]
        if not game_scores_raw:
            raise ApiPayloadError(
                f"Empty game scores cell on {match_code} (result{fy})"
            )

        # Row 3: "勝者: <name>" (empty after colon on double walkover L-L)
        r3_text = rows[3].text()
        w_match = _WINNER_PREFIX_RE.fullmatch(r3_text)
        if w_match is None:
            raise ApiPayloadError(
                f"Unrecognized winner row on {match_code} (result{fy}): {r3_text!r}"
            )
        winner_name_ja = _collapse_ws(w_match.group(1)) or None

        matches.append(
            {
                "match_code": match_code,
                "match_number": int(match_num_str),
                "category": cat,
                "round_label_ja": round_label_ja.strip(),
                "p1_draw_number": p1_draw,
                "p1_name_ja": p1_slot["name_ja"],
                "p1_affiliation_raw": p1_slot["affiliation_raw"],
                "p1_club_ja": p1_slot["club_ja"],
                "p1_prefecture_ja": p1_slot["prefecture_ja"],
                "p2_draw_number": p2_draw,
                "p2_name_ja": p2_slot["name_ja"],
                "p2_affiliation_raw": p2_slot["affiliation_raw"],
                "p2_club_ja": p2_slot["club_ja"],
                "p2_prefecture_ja": p2_slot["prefecture_ja"],
                "overall_score_raw": score_raw,
                "game_scores_raw": game_scores_raw,
                "winner_name_ja": winner_name_ja,
            }
        )

    matches.sort(key=lambda item: item["match_number"])
    return {
        "fiscal_year": fy,
        "event_year": fy + 1,
        "category": cat,
        "matches": matches,
    }
