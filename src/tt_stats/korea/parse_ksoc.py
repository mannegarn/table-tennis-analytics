"""Pure-stdlib HTML parsers and classifiers for KSOC (``result.sports.or.kr/TT/``)."""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from typing import Any, Literal

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.korea_routes import (
    KSOC_DETAIL_CODE_GENDER,
    KSOC_SENIOR_SINGLES_DETAIL_CODES,
    validate_korea_year,
    validate_ksoc_detail_class_cd,
    validate_ksoc_gubun,
    validate_ksoc_kind_cd,
    validate_ksoc_pcnt_gbn,
    validate_ksoc_slot_token,
    validate_ksoc_to_cd,
)

KsocFamily = Literal[
    "nationals",
    "jongbyeol",
    "presidents_cup",
    "national_sports_festival",
    "trials",
    "corporate",
    "excluded",
]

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

_TOTAL_COUNT_RE = re.compile(r"총게시물\s*([0-9,]+)\s*건")
_PAGE_RATIO_RE = re.compile(r"페이지\s*:\s*([0-9,]+)\s*/\s*([0-9,]+)")
_LINK_PAGE_RE = re.compile(r"linkPage\(\s*([0-9]+)\s*\)", re.ASCII)
_FN_EVENT_INFO_RE = re.compile(
    r"fnEventInfo\(\s*['\"]([0-9]+)['\"]\s*,\s*['\"]([A-Za-z0-9]{4,16})['\"]\s*\)",
    re.ASCII,
)
_FN_EVENT_SCHEDULE_RE = re.compile(
    r"fnEventSchedule\(\s*['\"]([A-Za-z0-9]{1,8})['\"]\s*,\s*['\"]([A-Za-z0-9]{3,16})['\"]\s*\)",
    re.ASCII,
)
_FN_TOURNAMENT_RESULT_RE = re.compile(
    r"fnEventTournamentResult\(\s*"
    r"['\"]([^'\"]+)['\"]\s*,\s*"
    r"['\"]([^'\"]+)['\"]\s*,\s*"
    r"['\"]([^'\"]+)['\"]\s*,\s*"
    r"['\"]([^'\"]+)['\"]\s*\)",
)
_FN_LEAGUE_RESULT_RE = re.compile(
    r"fnEventLeagueResult\(\s*"
    r"['\"]([^'\"]+)['\"]\s*,\s*"
    r"['\"]([^'\"]+)['\"]\s*,\s*"
    r"['\"]([^'\"]+)['\"]\s*,\s*"
    r"['\"]([^'\"]+)['\"]\s*,\s*"
    r"['\"]([^'\"]+)['\"]\s*,\s*"
    r"['\"]([^'\"]+)['\"]\s*\)",
)
_FN_PLAYER_HISTORY_RE = re.compile(
    r"fnEventPlayerHistory\(\s*['\"]([0-9]{6,20})['\"]\s*\)",
    re.ASCII,
)
_FN_GAME_COMPAIR_RE = re.compile(
    r"fnEventGameCompair\(\s*['\"]([0-9]{6,20})['\"]\s*,\s*['\"]([0-9]{6,20})['\"]",
    re.ASCII,
)
_FN_VIEW_HISTORY_RE = re.compile(
    r"fnViewHistory\(\s*['\"]([0-9]{6,20})['\"]\s*\)",
    re.ASCII,
)
_EDITION_RE = re.compile(r"제\s*([0-9]{1,4})\s*회")
_FULL_DATE_RE = re.compile(
    r"^([0-9]{4})[.\-/]([0-9]{1,2})[.\-/]([0-9]{1,2})$", re.ASCII
)
_SHORT_DATE_RE = re.compile(r"^([0-9]{1,2})[.\-/]([0-9]{1,2})$", re.ASCII)
_RESULT_TAG_RE = re.compile(r"\((승|패|무)\)")
_SET_NUMBER_RE = re.compile(r"^([0-9]+)\s*세트$")
_INT_RE = re.compile(r"^[0-9]+$", re.ASCII)
_ROSTER_NAME_GENDER_RE = re.compile(r"^(.*?)\s*\((남|여)\)\s*$")
_BIRTH_YEAR_RE = re.compile(r"([12][0-9]{3})")
_AFFILIATION_SUFFIX_RE = re.compile(r"\s*\((?:[0-9]{1,2}|남|여)\)\s*$")
_SOFT_REDIRECT_ONLOAD_RE = re.compile(
    r"<body\b[^>]*\bonload\s*=\s*['\"]?pageInit\(\s*\)['\"]?",
    re.IGNORECASE | re.ASCII,
)
_SOFT_REDIRECT_ACTION_RE = re.compile(
    r"frm\.action\s*=\s*['\"]/TT/INF201\.do['\"]",
    re.IGNORECASE | re.ASCII,
)

_TRIALS_YOUTH_EXCLUSION_TOKENS = (
    "호프스",
    "u12",
    "주니어",
    "카데트",
    "유스",
    "청소년",
    "유니버시아드",
    "대학",
    "초등",
    "중고",
)
_PRESIDENTS_YOUTH_EXCLUSION_TOKENS = ("초등", "꿈나무", "중고", "대학")


class KsocSessionExpiredError(ApiPayloadError):
    """KSOC returned an HTTP 200 session-expiry or soft-redirect page."""


@dataclass
class _HtmlNode:
    """Minimal HTML DOM node for KSOC pages."""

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
        return _clean_ws("".join(parts))

    def find_all(
        self,
        tag: str,
        *,
        stop_inside_tags: frozenset[str] = frozenset(),
    ) -> list[_HtmlNode]:
        out: list[_HtmlNode] = []

        def _walk(node: _HtmlNode) -> None:
            for child in node.children:
                if not isinstance(child, _HtmlNode):
                    continue
                if child.tag == tag:
                    out.append(child)
                if child.tag in stop_inside_tags:
                    continue
                _walk(child)

        _walk(self)
        return out


class _KsocHtmlTreeBuilder(HTMLParser):
    """Tolerant HTML tree builder for KSOC JSP pages."""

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


def _clean_ws(value: str) -> str:
    cleaned = value.replace("\xa0", " ").replace("\u3000", " ")
    cleaned = "".join(ch for ch in cleaned if ord(ch) >= 32 and ord(ch) != 127)
    return " ".join(cleaned.split())


def _parse_dom(html_text: str) -> _HtmlNode:
    if not isinstance(html_text, str) or not html_text.strip():
        raise ApiPayloadError("Empty HTML passed to KSOC parser")
    builder = _KsocHtmlTreeBuilder()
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


_DASH_PLACEHOLDERS = frozenset({"-", "\u2014", "\u2013"})


def _normalize_ksoc_placeholder(raw: str) -> str:
    """Normalize dash placeholders to empty string."""
    cleaned = _clean_ws(raw)
    if cleaned in _DASH_PLACEHOLDERS:
        return ""
    return cleaned


def _is_ksoc_unscored(raw: str) -> bool:
    """Return True for empty, dash placeholders, or all-zero score tokens."""
    cleaned = _normalize_ksoc_placeholder(raw)
    if not cleaned:
        return True
    return cleaned.isascii() and cleaned.isdigit() and int(cleaned) == 0


def _verify_search_vo_to_cd(
    search_vo: dict[str, str],
    expected_to_cd: str,
    *,
    page_name: str,
) -> None:
    """Reject cross-event session drift when ``SearchVO.toCd`` disagrees."""
    actual = _clean_ws(search_vo.get("toCd", ""))
    if actual and actual != expected_to_cd:
        raise ApiPayloadError(
            f"KSOC {page_name} toCd mismatch: expected {expected_to_cd!r}, "
            f"got {actual!r}"
        )


def is_ksoc_session_expired_html(html_text: str) -> bool:
    """Return True when KSOC returned its HTTP-200 ``pageInit()`` redirect shell."""
    if not isinstance(html_text, str) or not html_text.strip():
        return False
    if (
        _SOFT_REDIRECT_ONLOAD_RE.search(html_text) is not None
        and _SOFT_REDIRECT_ACTION_RE.search(html_text) is not None
    ):
        return True
    return "세션이 만료" in html_text or "잘못된 접근입니다" in html_text


def parse_ksoc_search_vo(html_text: str) -> dict[str, str]:
    """Extract all named ``<input>`` fields from ``form#SearchVO``."""
    doc = _parse_dom(html_text)
    for form in doc.find_all("form"):
        form_id = form.attrs.get("id", "")
        form_name = form.attrs.get("name", "")
        if form_id == "SearchVO" or form_name == "SearchVO":
            vo: dict[str, str] = {}
            for inp in form.find_all("input"):
                name = inp.attrs.get("name", "").strip()
                if name:
                    vo[name] = inp.attrs.get("value", "")
            return vo
    return {}


def parse_ksoc_date_token(
    raw: str,
    *,
    default_year: int | None = None,
) -> date | None:
    """Parse ``YYYY.MM.DD`` (or ``MM.DD``), returning ``None`` on ``0000.00.00``."""
    cleaned = _clean_ws(raw)
    if not cleaned:
        return None
    full = _FULL_DATE_RE.fullmatch(cleaned)
    if full is not None:
        y, m, d = int(full.group(1)), int(full.group(2)), int(full.group(3))
        if y < 1900 or y > 2100:
            return None
        try:
            return date(y, m, d)
        except ValueError:
            return None
    short = _SHORT_DATE_RE.fullmatch(cleaned)
    if short is not None and default_year is not None:
        m, d = int(short.group(1)), int(short.group(2))
        try:
            return date(default_year, m, d)
        except ValueError:
            return None
    return None


def parse_ksoc_date_range(raw: str) -> tuple[date | None, date | None]:
    """Parse ``YYYY.MM.DD ~ YYYY.MM.DD`` (or single date) safely without crashing."""
    cleaned = _clean_ws(raw)
    if not cleaned:
        return (None, None)
    if "~" in cleaned:
        left, right = [part.strip() for part in cleaned.split("~", 1)]
        start = parse_ksoc_date_token(left)
        end = parse_ksoc_date_token(
            right,
            default_year=start.year if start is not None else None,
        )
        if (
            start is not None
            and end is not None
            and _SHORT_DATE_RE.fullmatch(right) is not None
            and end < start
        ):
            try:
                end = date(start.year + 1, end.month, end.day)
            except ValueError:
                end = None
        return (start, end)
    single = parse_ksoc_date_token(cleaned)
    return (single, single)


def strip_ksoc_affiliation_suffix(raw: str) -> str:
    """Strip trailing grade/gender tags like ``(1)``/``(남)``/``(여)``."""
    cleaned = _clean_ws(raw)
    while cleaned:
        updated = _AFFILIATION_SUFFIX_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned


def classify_ksoc_tournament(
    event_name_ko: str,
    *,
    start_date: date | None,
    end_date: date | None,
    start_year: int = 2021,
) -> tuple[KsocFamily, int | None, bool, bool, str | None]:
    """Classify a KSOC tournament into family, edition, finals-split, and active flag.

    Filters by ``GREATEST(start_date, end_date)`` year >= ``start_year`` (never by
    the ``toCd`` year prefix, because Jan 2022/2023/2026 Nationals carry prior-year
    ``toCd`` prefixes).
    """
    validate_korea_year(start_year, name="start_year")
    name = _clean_ws(event_name_ko)
    ed_match = _EDITION_RE.search(name)
    parsed_ed = int(ed_match.group(1)) if ed_match is not None else None
    edition_number = parsed_ed if (parsed_ed is not None and parsed_ed > 0) else None
    is_finals_split = ("본선" in name) or ("단식결선" in name)

    dated = [d for d in (start_date, end_date) if d is not None]
    if not dated:
        return ("excluded", edition_number, is_finals_split, False, "missing_date")
    effective_date = max(dated)
    if effective_date.year < start_year:
        return (
            "excluded",
            edition_number,
            is_finals_split,
            False,
            f"before_start_year:{effective_date.year}",
        )

    lower = name.lower()
    if "전국남녀종합탁구선수권" in name:
        return ("nationals", edition_number, is_finals_split, True, None)

    if (
        "전국남녀종별탁구선수권" in name
        and "학생종별" not in name
        and "중고학생" not in name
    ):
        return ("jongbyeol", edition_number, is_finals_split, True, None)

    if "대통령기" in name and not any(
        tok in name for tok in _PRESIDENTS_YOUTH_EXCLUSION_TOKENS
    ):
        return ("presidents_cup", edition_number, is_finals_split, True, None)

    if "전국체육대회" in name:
        return (
            "national_sports_festival",
            edition_number,
            is_finals_split,
            True,
            None,
        )

    if "국가대표" in name and not any(
        tok in lower for tok in _TRIALS_YOUTH_EXCLUSION_TOKENS
    ):
        return ("trials", edition_number, is_finals_split, True, None)

    if "실업" in name:
        return ("corporate", edition_number, is_finals_split, True, None)

    return (
        "excluded",
        edition_number,
        is_finals_split,
        False,
        "non_senior_or_out_of_scope",
    )


def parse_ksoc_tournaments_page(html_text: str) -> dict[str, Any]:
    """Parse one ``INF201.do`` page into pagination metadata and tournament rows."""
    if is_ksoc_session_expired_html(html_text):
        raise KsocSessionExpiredError("KSOC session expired on INF201.do")
    doc = _parse_dom(html_text)
    search_vo = parse_ksoc_search_vo(html_text)

    total_match = _TOTAL_COUNT_RE.search(html_text)
    if total_match is None:
        raise ApiPayloadError("Missing '총게시물 N건' marker on KSOC INF201.do")
    total_count = int(total_match.group(1).replace(",", ""))

    page_index = 1
    total_pages = 0
    ratio_match = _PAGE_RATIO_RE.search(html_text)
    if ratio_match is not None:
        page_index = int(ratio_match.group(1).replace(",", ""))
        total_pages = int(ratio_match.group(2).replace(",", ""))

    # Cross-check paging <ul> links (active page + li.last linkPage(Y)).
    max_linked_page = 0
    for ul in doc.find_all("ul"):
        if not ul.has_class("paging"):
            continue
        for li in ul.find_all("li"):
            if li.has_class("active"):
                active_txt = li.text()
                if _INT_RE.fullmatch(active_txt):
                    page_index = int(active_txt)
            for anchor in li.find_all("a"):
                onclick = html.unescape(anchor.attrs.get("onclick", ""))
                link_m = _LINK_PAGE_RE.search(onclick)
                if link_m is not None:
                    page_num = int(link_m.group(1))
                    if page_num > max_linked_page:
                        max_linked_page = page_num
                    if li.has_class("last") and page_num > total_pages:
                        total_pages = page_num

    if total_pages == 0:
        if max_linked_page > 0:
            total_pages = max_linked_page
        else:
            total_pages = max(1, math.ceil(total_count / 10))
    elif max_linked_page > total_pages:
        total_pages = max_linked_page

    rows: list[dict[str, Any]] = []
    seen_to_cds: set[str] = set()
    for table in doc.find_all("table"):
        for tr in _direct_table_rows(table):
            onclick = html.unescape(tr.attrs.get("onclick", ""))
            fn_m = _FN_EVENT_INFO_RE.search(onclick)
            if fn_m is None:
                for elem in tr.find_all("button") + tr.find_all("a"):
                    for attr_name in ("onclick", "href"):
                        elem_attr = html.unescape(elem.attrs.get(attr_name, ""))
                        fn_m = _FN_EVENT_INFO_RE.search(elem_attr)
                        if fn_m is not None:
                            break
                    if fn_m is not None:
                        break
            if fn_m is None:
                continue

            to_cd = validate_ksoc_to_cd(fn_m.group(2))
            if to_cd in seen_to_cds:
                continue
            seen_to_cds.add(to_cd)

            cells = _direct_row_cells(tr)
            if len(cells) < 4:
                raise ApiPayloadError(
                    f"Unexpected INF201.do row cell count ({len(cells)}) for {to_cd}"
                )
            row_no = cells[0].text()
            event_name_ko = cells[1].text()
            venue_ko = cells[2].text() or None
            date_range_raw = cells[3].text()
            status_ko = cells[4].text() if len(cells) >= 5 else ""
            if not event_name_ko:
                raise ApiPayloadError(f"Blank event_name_ko on INF201.do for {to_cd}")

            start_date, end_date = parse_ksoc_date_range(date_range_raw)
            rows.append(
                {
                    "to_cd": to_cd,
                    "row_no": row_no,
                    "event_name_ko": event_name_ko,
                    "venue_ko": venue_ko,
                    "date_range_raw": date_range_raw,
                    "start_date": start_date.isoformat() if start_date else None,
                    "end_date": end_date.isoformat() if end_date else None,
                    "status_ko": status_ko,
                }
            )

    if total_count > 0 and not rows:
        raise ApiPayloadError(
            f"INF201.do reported 총게시물 {total_count}건 on page {page_index} "
            "but parsed 0 tournament rows"
        )

    return {
        "total_count": total_count,
        "page_index": page_index,
        "total_pages": total_pages,
        "search_vo": search_vo,
        "rows": rows,
    }


def parse_ksoc_event_info_kind_codes(html_text: str) -> list[str]:
    """Extract all distinct ``kindCd`` codes from one ``INF202.do`` HTML page."""
    if is_ksoc_session_expired_html(html_text):
        raise KsocSessionExpiredError("KSOC session expired on INF202.do")
    doc = _parse_dom(html_text)
    unescaped = html.unescape(html_text)
    kind_codes: list[str] = []
    seen: set[str] = set()

    for match in _FN_EVENT_SCHEDULE_RE.finditer(unescaped):
        try:
            kcd = validate_ksoc_kind_cd(match.group(1))
        except ValueError:
            continue
        if kcd not in seen:
            seen.add(kcd)
            kind_codes.append(kcd)

    # Also check any searchKindCd <select> options if present.
    for sel in doc.find_all("select"):
        if sel.attrs.get("name", "") not in {"searchKindCd", "kindCd"}:
            continue
        for opt in sel.find_all("option"):
            val = opt.attrs.get("value", "").strip()
            if not val:
                continue
            try:
                kcd = validate_ksoc_kind_cd(val)
            except ValueError:
                continue
            if kcd not in seen:
                seen.add(kcd)
                kind_codes.append(kcd)

    return kind_codes


def classify_ksoc_division(
    detail_class_cd: str,
) -> tuple[Literal["M", "F"] | None, bool, str | None]:
    """Classify a KSOC ``detailClassCd`` strictly by code (never label text).

    Senior singles are strictly ``{'09A11', '09B11', '09311', '09611'}``.
    """
    validated = validate_ksoc_detail_class_cd(detail_class_cd)
    if validated in KSOC_SENIOR_SINGLES_DETAIL_CODES:
        return (KSOC_DETAIL_CODE_GENDER[validated], True, None)
    if validated.endswith("01"):
        return (None, False, "team_event_excluded")
    if validated.endswith("12"):
        return (None, False, "doubles_excluded")
    if validated.endswith("13"):
        return (None, False, "mixed_doubles_excluded")
    return (None, False, "non_senior_or_other_division")


def parse_ksoc_detail_class_ajax(
    payload: Any,
    *,
    to_cd: str,
    kind_cd: str,
) -> list[dict[str, Any]]:
    """Parse ``/TT/code/selectDetailClassCdListAjax.do`` JSON response."""
    validated_to = validate_ksoc_to_cd(to_cd)
    validated_kind = validate_ksoc_kind_cd(kind_cd)
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from selectDetailClassCdListAjax.do for "
            f"{validated_to}/{validated_kind}, got {type(payload).__name__}"
        )
    result_code = payload.get("RESULT_CODE")
    if result_code is not None and str(result_code) not in {"0000000", "0", ""}:
        raise ApiPayloadError(
            f"KSOC selectDetailClassCdListAjax.do error for "
            f"{validated_to}/{validated_kind}: RESULT_CODE={result_code!r}"
        )
    raw_list = payload.get("LIST")
    if not isinstance(raw_list, list):
        raise ApiPayloadError(
            f"Missing 'LIST' array in selectDetailClassCdListAjax.do for "
            f"{validated_to}/{validated_kind}"
        )

    divisions: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    for item in raw_list:
        if not isinstance(item, dict):
            raise ApiPayloadError(
                f"Non-object item in selectDetailClassCdListAjax.do LIST for "
                f"{validated_to}/{validated_kind}"
            )
        raw_cd = item.get("DETAIL_CLASS_CD")
        raw_nm = item.get("DETAIL_CLASS_NM")
        if not isinstance(raw_cd, str) or not raw_cd.strip():
            continue
        detail_cd = validate_ksoc_detail_class_cd(raw_cd)
        if detail_cd in seen_codes:
            continue
        seen_codes.add(detail_cd)
        div_name = (
            _clean_ws(raw_nm)
            if isinstance(raw_nm, str) and _clean_ws(raw_nm)
            else detail_cd
        )
        gender, is_active, exclusion_reason = classify_ksoc_division(detail_cd)
        divisions.append(
            {
                "to_cd": validated_to,
                "kind_cd": validated_kind,
                "detail_class_cd": detail_cd,
                "division_name_ko": div_name,
                "gender": gender,
                "is_active": is_active,
                "exclusion_reason": exclusion_reason,
                "raw_division": item,
            }
        )
    return divisions


def _parse_score_span(text: str) -> tuple[str, str]:
    """Split a score span like ``'(승) 3'`` or ``'2 (패)'`` into ``(tag, score)``."""
    cleaned = _clean_ws(text)
    tag = ""
    tag_match = _RESULT_TAG_RE.search(cleaned)
    if tag_match is not None:
        tag = tag_match.group(1)
        cleaned = _clean_ws(_RESULT_TAG_RE.sub("", cleaned))
    return (tag, cleaned)


def parse_ksoc_schedule_page(
    html_text: str,
    *,
    to_cd: str,
    kind_cd: str,
    detail_class_cd: str,
) -> dict[str, Any]:
    """Parse one ``INF301.do`` division schedule HTML page into the contract payload."""
    if is_ksoc_session_expired_html(html_text):
        raise KsocSessionExpiredError(
            f"KSOC session expired on INF301.do ({to_cd}/{detail_class_cd})"
        )
    validated_to = validate_ksoc_to_cd(to_cd)
    validated_kind = validate_ksoc_kind_cd(kind_cd)
    validated_detail = validate_ksoc_detail_class_cd(detail_class_cd)

    doc = _parse_dom(html_text)
    search_vo = parse_ksoc_search_vo(html_text)
    if not search_vo:
        raise ApiPayloadError(
            f"Missing form#SearchVO on KSOC INF301.do "
            f"({validated_to}/{validated_detail})"
        )
    _verify_search_vo_to_cd(search_vo, validated_to, page_name="INF301.do")

    tables = doc.find_all("table")
    schedule_table: _HtmlNode | None = None
    for table in tables:
        rows = _direct_table_rows(table)
        if not rows:
            continue
        header_txt = rows[0].text()
        if "라운드" in header_txt and "대진" in header_txt:
            schedule_table = table
            break
    if schedule_table is None and len(tables) >= 2:
        schedule_table = tables[1]
    if schedule_table is None:
        raise ApiPayloadError(
            f"Missing schedule table on KSOC INF301.do "
            f"({validated_to}/{validated_detail})"
        )

    matches: list[dict[str, Any]] = []
    seen_slots: set[tuple[str, str]] = set()
    for tr in _direct_table_rows(schedule_table):
        raw_onclick = tr.attrs.get("onclick", "")
        if not raw_onclick:
            continue
        onclick = html.unescape(raw_onclick)

        gubun: Literal["T", "L"]
        rh_cd: str | None = None
        nsl_round: str | None = None
        group_cd: str | None = None
        game_cd: str | None = None
        pcnt_gbn: Literal["I", "T"]
        match_slot_key: str

        t_match = _FN_TOURNAMENT_RESULT_RE.search(onclick)
        l_match = _FN_LEAGUE_RESULT_RE.search(onclick)
        if t_match is not None:
            row_detail = validate_ksoc_detail_class_cd(t_match.group(2))
            if row_detail != validated_detail:
                raise ApiPayloadError(
                    f"KSOC INF301.do division mismatch for {validated_to}: "
                    f"expected {validated_detail!r}, got {row_detail!r}"
                )
            gubun = "T"
            rh_cd = validate_ksoc_slot_token(t_match.group(3), name="rh_cd")
            pcnt_gbn = validate_ksoc_pcnt_gbn(t_match.group(4))
            match_slot_key = rh_cd
        elif l_match is not None:
            row_detail = validate_ksoc_detail_class_cd(l_match.group(2))
            if row_detail != validated_detail:
                raise ApiPayloadError(
                    f"KSOC INF301.do division mismatch for {validated_to}: "
                    f"expected {validated_detail!r}, got {row_detail!r}"
                )
            gubun = "L"
            nsl_round = validate_ksoc_slot_token(l_match.group(3), name="nsl_round")
            group_cd = validate_ksoc_slot_token(l_match.group(4), name="group_cd")
            game_cd = validate_ksoc_slot_token(l_match.group(5), name="game_cd")
            pcnt_gbn = validate_ksoc_pcnt_gbn(l_match.group(6))
            match_slot_key = f"{nsl_round}:{group_cd}:{game_cd}"
        else:
            continue

        slot_id = (gubun, match_slot_key)
        if slot_id in seen_slots:
            continue
        seen_slots.add(slot_id)

        cells = _direct_row_cells(tr)
        if len(cells) < 3:
            raise ApiPayloadError(
                f"Unexpected INF301.do row cell count ({len(cells)}) for "
                f"{validated_to}/{validated_detail}/{match_slot_key}"
            )
        division_label_ko = cells[0].text()
        round_label_ko = cells[1].text()
        match_cell = cells[2]

        team_ls = [s for s in match_cell.find_all("span") if s.has_class("teamL")]
        team_rs = [s for s in match_cell.find_all("span") if s.has_class("teamR")]

        p1_name_raw = team_ls[0].text() if len(team_ls) >= 1 else ""
        p2_name_raw = team_rs[0].text() if len(team_rs) >= 1 else ""
        p1_result_tag, p1_score_raw = (
            _parse_score_span(team_ls[1].text()) if len(team_ls) >= 2 else ("", "")
        )
        p2_result_tag, p2_score_raw = (
            _parse_score_span(team_rs[1].text()) if len(team_rs) >= 2 else ("", "")
        )
        p1_score_raw = _normalize_ksoc_placeholder(p1_score_raw)
        p2_score_raw = _normalize_ksoc_placeholder(p2_score_raw)

        # Unplayed stubs: (무):(무), blank names, or completely unscored future rows.
        is_unplayed_stub = (
            (p1_result_tag == "무" and p2_result_tag == "무")
            or (not p1_name_raw or not p2_name_raw)
            or (
                p1_result_tag not in {"승", "패"}
                and p2_result_tag not in {"승", "패"}
                and _is_ksoc_unscored(p1_score_raw)
                and _is_ksoc_unscored(p2_score_raw)
            )
        )

        matches.append(
            {
                "gubun": gubun,
                "match_slot_key": match_slot_key,
                "pcnt_gbn": pcnt_gbn,
                "rh_cd": rh_cd,
                "nsl_round": nsl_round,
                "group_cd": group_cd,
                "game_cd": game_cd,
                "division_label_ko": division_label_ko,
                "round_label_ko": round_label_ko,
                "p1_name_raw": p1_name_raw,
                "p2_name_raw": p2_name_raw,
                "p1_result_tag": p1_result_tag,
                "p2_result_tag": p2_result_tag,
                "p1_score_raw": p1_score_raw,
                "p2_score_raw": p2_score_raw,
                "is_unplayed_stub": is_unplayed_stub,
                "match_date_raw": None,
            }
        )

    return {
        "to_cd": validated_to,
        "kind_cd": validated_kind,
        "detail_class_cd": validated_detail,
        "search_vo": search_vo,
        "matches": matches,
    }


def _find_pc_view_match_container(doc: _HtmlNode) -> _HtmlNode | None:
    """Return the match ``div.pcView`` container (never ``div.mobView``)."""
    for div in doc.find_all("div"):
        if not div.has_class("pcView") or div.has_class("mobView"):
            continue
        team_divs = [d for d in div.find_all("div") if d.has_class("teamName")]
        if len(team_divs) >= 2:
            return div
    return None


def _extract_player_id_from_div(team_div: _HtmlNode) -> str | None:
    for anchor in team_div.find_all("a"):
        for attr_name in ("href", "onclick"):
            raw = html.unescape(anchor.attrs.get(attr_name, ""))
            m = _FN_PLAYER_HISTORY_RE.search(raw)
            if m is not None:
                return m.group(1)
    return None


def _normalize_result_tag(raw: str) -> str:
    cleaned = _clean_ws(raw)
    if cleaned in {"-", "\u2014", "\u2013"}:
        return ""
    if cleaned in {"승", "패", "무"}:
        return cleaned
    m = _RESULT_TAG_RE.search(cleaned)
    return m.group(1) if m is not None else cleaned


def parse_ksoc_match_detail_page(
    html_text: str,
    *,
    to_cd: str,
    kind_cd: str,
    detail_class_cd: str,
    gubun: str,
    match_slot_key: str,
    round_label_ko: str | None = None,
) -> tuple[dict[str, Any], int]:
    """Parse one ``INF306.do`` page strictly inside ``div.pcView``."""
    if is_ksoc_session_expired_html(html_text):
        raise KsocSessionExpiredError(
            f"KSOC session expired on INF306.do "
            f"({to_cd}/{detail_class_cd}/{gubun}/{match_slot_key})"
        )
    validated_to = validate_ksoc_to_cd(to_cd)
    validated_kind = validate_ksoc_kind_cd(kind_cd)
    validated_detail = validate_ksoc_detail_class_cd(detail_class_cd)
    validated_gubun = validate_ksoc_gubun(gubun)
    validated_slot = validate_ksoc_slot_token(match_slot_key, name="match_slot_key")

    doc = _parse_dom(html_text)
    search_vo = parse_ksoc_search_vo(html_text)
    if search_vo:
        _verify_search_vo_to_cd(search_vo, validated_to, page_name="INF306.do")
        actual_detail = _clean_ws(search_vo.get("detailClassCd", ""))
        if actual_detail and actual_detail != validated_detail:
            raise ApiPayloadError(
                f"KSOC INF306.do detailClassCd mismatch for {validated_to}: "
                f"expected {validated_detail!r}, got {actual_detail!r}"
            )
    pc_view = _find_pc_view_match_container(doc)
    if pc_view is None:
        raise ApiPayloadError(
            f"Missing match div.pcView on KSOC INF306.do "
            f"({validated_to}/{validated_detail}/{validated_gubun}/{validated_slot})"
        )

    team_divs = [d for d in pc_view.find_all("div") if d.has_class("teamName")]
    p1_div, p2_div = team_divs[0], team_divs[1]
    p1_name_ko = p1_div.text()
    p2_name_ko = p2_div.text()
    p1_id_no = _extract_player_id_from_div(p1_div)
    p2_id_no = _extract_player_id_from_div(p2_div)

    if p1_id_no is None or p2_id_no is None:
        compair = _FN_GAME_COMPAIR_RE.search(html.unescape(html_text))
        if compair is not None:
            if p1_id_no is None:
                p1_id_no = compair.group(1)
            if p2_id_no is None:
                p2_id_no = compair.group(2)

    p1_result_tag = ""
    p2_result_tag = ""
    p1_sets_raw = ""
    p2_sets_raw = ""
    reason_code_ko = ""
    sets: list[dict[str, int]] = []

    for table in pc_view.find_all("table"):
        captions = table.find_all("caption")
        caption_txt = captions[0].text() if captions else ""
        rows = _direct_table_rows(table)
        table_header = rows[0].text() if rows else ""

        if "세부전적" in caption_txt or "세부전적" in table_header:
            for tr in rows:
                cells = _direct_row_cells(tr)
                if len(cells) != 3:
                    continue
                mid = cells[1].text()
                set_m = _SET_NUMBER_RE.fullmatch(mid)
                if set_m is None:
                    continue
                left_txt = cells[0].text()
                right_txt = cells[2].text()
                if not left_txt and not right_txt:
                    continue
                if _INT_RE.fullmatch(left_txt) and _INT_RE.fullmatch(right_txt):
                    sets.append(
                        {
                            "game_number": int(set_m.group(1)),
                            "p1_points": int(left_txt),
                            "p2_points": int(right_txt),
                        }
                    )
        elif "전적" in caption_txt or "전적" in table_header:
            for tr in rows:
                cells = _direct_row_cells(tr)
                if len(cells) == 3:
                    mid = cells[1].text()
                    if mid == "결과":
                        p1_result_tag = _normalize_result_tag(cells[0].text())
                        p2_result_tag = _normalize_result_tag(cells[2].text())
                    elif mid == "점수":
                        p1_sets_raw = _normalize_ksoc_placeholder(cells[0].text())
                        p2_sets_raw = _normalize_ksoc_placeholder(cells[2].text())
                elif len(cells) == 1:
                    cell_txt = cells[0].text()
                    if "사유코드" in cell_txt:
                        after_colon = (
                            cell_txt.split(":", 1)[1].strip() if ":" in cell_txt else ""
                        )
                        reason_code_ko = _normalize_ksoc_placeholder(after_colon)

    sets.sort(key=lambda item: item["game_number"])

    def _is_resolved_result_tag(tag: str | None) -> bool:
        if not tag:
            return False
        if tag.endswith(("승", "패")):
            return True
        return any(tok in tag for tok in ("기권", "몰수", "부전", "실격", "부상"))

    has_sets = bool(sets)
    has_result_tag = _is_resolved_result_tag(p1_result_tag) or _is_resolved_result_tag(
        p2_result_tag
    )
    has_nonzero_sets = not _is_ksoc_unscored(p1_sets_raw) or not _is_ksoc_unscored(
        p2_sets_raw
    )
    has_reason = bool(reason_code_ko)
    received_count = (
        1 if (has_sets or has_result_tag or has_nonzero_sets or has_reason) else 0
    )

    payload: dict[str, Any] = {
        "to_cd": validated_to,
        "kind_cd": validated_kind,
        "detail_class_cd": validated_detail,
        "gubun": validated_gubun,
        "match_slot_key": validated_slot,
        "round_label_ko": _clean_ws(round_label_ko) if round_label_ko else None,
        "p1_id_no": p1_id_no,
        "p2_id_no": p2_id_no,
        "p1_name_ko": p1_name_ko,
        "p2_name_ko": p2_name_ko,
        "p1_result_tag": p1_result_tag,
        "p2_result_tag": p2_result_tag,
        "p1_sets_raw": p1_sets_raw,
        "p2_sets_raw": p2_sets_raw,
        "reason_code_ko": reason_code_ko,
        "match_date_raw": None,
        "sets": sets,
    }
    return (payload, received_count)


def parse_ksoc_roster_page(html_text: str, *, to_cd: str) -> dict[str, Any]:
    """Parse one ``INF302.do`` full-tournament roster page, deduped by ``id_no``."""
    if is_ksoc_session_expired_html(html_text):
        raise KsocSessionExpiredError(f"KSOC session expired on INF302.do ({to_cd})")
    validated_to = validate_ksoc_to_cd(to_cd)
    doc = _parse_dom(html_text)
    search_vo = parse_ksoc_search_vo(html_text)
    if search_vo:
        _verify_search_vo_to_cd(search_vo, validated_to, page_name="INF302.do")

    tables = doc.find_all("table")
    roster_table: _HtmlNode | None = None
    for table in tables:
        rows = _direct_table_rows(table)
        if not rows:
            continue
        header_txt = rows[0].text()
        if "성명" in header_txt and "출생년도" in header_txt:
            roster_table = table
            break
    if roster_table is None and len(tables) >= 2:
        roster_table = tables[1]
    if roster_table is None:
        raise ApiPayloadError(
            f"Missing roster table on KSOC INF302.do ({validated_to})"
        )

    athletes_by_id: dict[str, dict[str, Any]] = {}
    events_by_id: dict[str, list[str]] = {}

    for tr in _direct_table_rows(roster_table):
        cells = _direct_row_cells(tr)
        if len(cells) < 4:
            continue
        # Skip header row
        if all(c.tag == "th" for c in cells):
            continue

        affiliation_raw = cells[0].text()
        province_ko = cells[1].text() or None
        name_cell = cells[2]
        birth_raw = cells[3].text()
        events_raw = cells[4].text() if len(cells) >= 5 else ""

        id_no: str | None = None
        for anchor in name_cell.find_all("a"):
            for attr_name in ("href", "onclick"):
                raw_attr = html.unescape(anchor.attrs.get(attr_name, ""))
                m = _FN_VIEW_HISTORY_RE.search(raw_attr)
                if m is not None:
                    id_no = m.group(1)
                    break
            if id_no is not None:
                break
        if id_no is None:
            continue

        name_cell_text = name_cell.text()
        ng_match = _ROSTER_NAME_GENDER_RE.fullmatch(name_cell_text)
        if ng_match is not None:
            name_ko = _clean_ws(ng_match.group(1))
            gender: Literal["M", "F"] | None = "M" if ng_match.group(2) == "남" else "F"
        else:
            name_ko = name_cell_text
            gender = None
        if not name_ko:
            continue

        birth_year: int | None = None
        by_match = _BIRTH_YEAR_RE.search(birth_raw)
        if by_match is not None:
            cand = int(by_match.group(1))
            if 1920 <= cand <= 2030:
                birth_year = cand

        affiliation_clean = strip_ksoc_affiliation_suffix(affiliation_raw)
        event_tokens = [tok.strip() for tok in events_raw.split(",") if tok.strip()]

        if id_no not in athletes_by_id:
            athletes_by_id[id_no] = {
                "id_no": id_no,
                "name_ko": name_ko,
                "gender": gender,
                "birth_year": birth_year,
                "affiliation_raw": affiliation_raw,
                "affiliation_clean": affiliation_clean,
                "province_ko": province_ko,
                "events_ko": "",
            }
            events_by_id[id_no] = list(dict.fromkeys(event_tokens))
        else:
            existing = athletes_by_id[id_no]
            if existing["gender"] is None and gender is not None:
                existing["gender"] = gender
            if existing["birth_year"] is None and birth_year is not None:
                existing["birth_year"] = birth_year
            if not existing["affiliation_raw"] and affiliation_raw:
                existing["affiliation_raw"] = affiliation_raw
                existing["affiliation_clean"] = affiliation_clean
            if existing["province_ko"] is None and province_ko is not None:
                existing["province_ko"] = province_ko
            for tok in event_tokens:
                if tok not in events_by_id[id_no]:
                    events_by_id[id_no].append(tok)

    athletes: list[dict[str, Any]] = []
    for id_no in sorted(athletes_by_id):
        athlete = athletes_by_id[id_no]
        athlete["events_ko"] = ", ".join(events_by_id[id_no])
        athletes.append(athlete)

    return {
        "to_cd": validated_to,
        "athletes": athletes,
    }
