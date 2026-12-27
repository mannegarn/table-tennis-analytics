"""Nested-brace MediaWiki wikitext parser for multisport table tennis pages.

Supports Wikipedia brackets (``2TeamBracket``..``32TeamBracket``,
``8TeamBracket-Compact-Byes``, ``Turnierplan16``, ``Turnierplan64``),
teamboxes (``AsianGamesTeambox``, ``Tabletennisbox``, ``EuropeanGamesTeambox``),
and group tables (2022 CWG dual wikitables, 2022 Euros ``#invoke:Sports table``,
2025 Universiade cross-tables).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Any

from tt_stats.core.logging_config import get_logger
from tt_stats.multisport.catalog import MultisportPageSpec

logger = get_logger(__name__)

PARSER_VERSION = "1.0"

_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_REF_PAIR_RE = re.compile(r"<ref\b[^>]*>.*?</ref\s*>", re.IGNORECASE | re.DOTALL)
_REF_SELF_RE = re.compile(r"<ref\b[^>]*/>", re.IGNORECASE)
_HEADING_RE = re.compile(r"^(={2,6})\s*(.*?)\s*\1\s*$", re.MULTILINE)
_BRACKET_PARAM_RE = re.compile(r"^(RD\d+|3rd)-(team|score|seed)0?(\d+)(?:-(\d+))?$")
_GAME_SCORE_RE = re.compile(r"(\d+)\s*[-\u2013\u2015\u2212\u2014]\s*(\d+)")
_PAIR_SCORE_RE = re.compile(r"^\s*(\d+)\s*[-\u2013\u2015\u2212\u2014]\s*(\d+)\s*$")
_DATE_DM_RE = re.compile(
    r"(\d{1,2})\s+"
    r"(January|February|March|April|May|June|July|August|September|October|November|December)"
    r"(?:\s+(\d{4}))?",
    re.IGNORECASE,
)
_TIME_HM_RE = re.compile(r"\b(\d{1,2}:\d{2})\b")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_DISAMBIG_SUFFIX_RE = re.compile(r"\s*\([^()]+\)\s*$")
_SLUG_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_WO_TOKEN_RE = re.compile(r"^(?:w/?o|walkover)$", re.IGNORECASE)
_RET_TOKEN_RE = re.compile(r"^(?:ret\.?|retired|r)$", re.IGNORECASE)
_DQ_TOKEN_RE = re.compile(r"^(?:dq|dsq|default|def\.?)$", re.IGNORECASE)
_DASH_ONLY_RE = re.compile(r"^[-\u2013\u2015\u2212\u2014]+$")
_ROWSPAN_RE = re.compile(r'\browspan\s*=\s*"?(\d+)"?', re.IGNORECASE)
_COLSPAN_RE = re.compile(r'\bcolspan\s*=\s*"?(\d+)"?', re.IGNORECASE)
_THREE_LETTER_CODE_RE = re.compile(r"^[A-Z]{3}$")

_MONTH_NUM: dict[str, int] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

_SKIP_LINK_PREFIXES: tuple[str, ...] = (
    "file:",
    "image:",
    "datei:",
    "bild:",
    "category:",
    "kategorie:",
    "special:",
    "spezial:",
    "template:",
    "vorlage:",
    "wikipedia:",
    "help:",
    "hilfe:",
    "portal:",
    "module:",
    "modul:",
)

_SUPPORTED_BRACKETS: dict[str, int] = {
    "2teambracket": 2,
    "4teambracket": 4,
    "8teambracket": 8,
    "8teambracket-compact-byes": 8,
    "16teambracket": 16,
    "32teambracket": 32,
    "turnierplan16": 16,
    "turnierplan64": 64,
}

_SKIPPED_BRACKETS: frozenset[str] = frozenset({"turnierplan32-kompakt"})

_SUPPORTED_TEAMBOXES: frozenset[str] = frozenset(
    {"asiangamesteambox", "tabletennisbox", "europeangamesteambox"}
)

_ATHLETE_FLAG_TEMPLATES: frozenset[str] = frozenset(
    {"flagioc2athlete", "flagcgfathlete", "flagathlete"}
)
_TEAM_FLAG_TEMPLATES: frozenset[str] = frozenset(
    {
        "flagioc2",
        "flagioc2-rt",
        "flagioc2team",
        "flagcgf",
        "flagicon",
        "flag",
        "flagu",
    }
)
_NON_FLAG_TEMPLATES: frozenset[str] = frozenset(
    {"gold1", "silver2", "bronze3", "bronze03", "rdseed", "abbr", "tooltip", "small"}
)

_ROUNDS_TO_FINAL_CODE: dict[int, str] = {
    0: "F",
    1: "SF",
    2: "QF",
    3: "R16",
    4: "R32",
    5: "R64",
    6: "R128",
}


@dataclass(frozen=True, slots=True)
class _HeadingSpan:
    pos: int
    level: int
    title: str


@dataclass(frozen=True, slots=True)
class _ParsedPlayer:
    player_id: str
    full_name: str
    wiki_title: str | None
    is_wikilinked: bool
    is_disambiguation_fallback: bool
    country_code_raw: str | None


@dataclass(frozen=True, slots=True)
class _BracketBlock:
    start: int
    template_name: str
    team_count: int
    headings: tuple[str, ...]
    gender: str
    params: dict[str, str]
    section_slug: str
    is_section: bool
    is_prelim: bool


def _preclean_wikitext(wikitext: str) -> str:
    """Strip HTML comments and <ref> tags before template/table tokenization."""
    cleaned = _COMMENT_RE.sub("", wikitext)
    # Strip self-closing <ref .../> first so it cannot pair with a later </ref>.
    cleaned = _REF_SELF_RE.sub("", cleaned)
    return _REF_PAIR_RE.sub("", cleaned)


def _normalize_wiki_title(raw_title: str) -> str:
    """Normalize a Wikipedia target title (spaces, strip fragment, cap first char)."""
    cleaned = raw_title.split("#", 1)[0].replace("_", " ").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    return cleaned[0].upper() + cleaned[1:]


def _strip_disambiguator(title: str) -> str:
    """Remove trailing parenthetical disambiguator from display names only."""
    return _DISAMBIG_SUFFIX_RE.sub("", title).strip()


def _slugify(text: str) -> str:
    """Produce a deterministic ASCII slug for fallback keys and IDs."""
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = _SLUG_NON_ALNUM_RE.sub("-", ascii_text).strip("-")
    return slug or "unknown"


def _strip_bold_italic(text: str) -> str:
    """Remove MediaWiki bold/italic quotes and non-breaking spaces."""
    out = text.replace("&nbsp;", " ").replace("\u00a0", " ")
    out = out.replace("'''", "").replace("''", "")
    return out.strip()


def _is_bolded(text: str) -> bool:
    """Return True when a cell or score value is explicitly bolded."""
    return "'''" in text


def _is_valid_11pt_game(pts_a: int, pts_b: int) -> bool:
    """Validate a single standard 11-point table tennis game score."""
    if pts_a < 0 or pts_b < 0:
        return False
    high = max(pts_a, pts_b)
    low = min(pts_a, pts_b)
    if high == 11:
        return low <= 9
    if high > 11:
        return high - low == 2
    return False


def _iter_top_level_templates(text: str) -> list[tuple[int, int, str]]:
    """Scan balanced top-level ``{{ ... }}`` blocks using real depth tracking."""
    blocks: list[tuple[int, int, str]] = []
    n = len(text)
    i = 0
    while i < n - 1:
        if text[i : i + 2] == "{{":
            start = i
            tpl_depth = 1
            link_depth = 0
            i += 2
            while i < n and tpl_depth > 0:
                two = text[i : i + 2]
                if two == "[[":
                    link_depth += 1
                    i += 2
                elif two == "]]" and link_depth > 0:
                    link_depth -= 1
                    i += 2
                elif two == "{{":
                    tpl_depth += 1
                    i += 2
                elif two == "}}":
                    tpl_depth -= 1
                    i += 2
                else:
                    i += 1
            if tpl_depth == 0:
                blocks.append((start, i, text[start:i]))
        else:
            i += 1
    return blocks


def _iter_nested_templates(text: str) -> list[str]:
    """Return all top-level ``{{ ... }}`` templates inside a smaller fragment."""
    return [raw for _, _, raw in _iter_top_level_templates(text)]


def _split_at_depth_zero(inner: str, sep: str = "|") -> list[str]:
    """Split a string on ``sep`` only outside ``{{...}}``, ``[[...]]``, ``[...]``."""
    parts: list[str] = []
    buf: list[str] = []
    tpl_depth = 0
    link_depth = 0
    ext_depth = 0
    i = 0
    n = len(inner)
    sep_len = len(sep)
    while i < n:
        two = inner[i : i + 2]
        ch = inner[i]
        if two == "{{":
            tpl_depth += 1
            buf.append(two)
            i += 2
            continue
        if two == "}}" and tpl_depth > 0:
            tpl_depth -= 1
            buf.append(two)
            i += 2
            continue
        if two == "[[":
            link_depth += 1
            buf.append(two)
            i += 2
            continue
        if two == "]]" and link_depth > 0:
            link_depth -= 1
            buf.append(two)
            i += 2
            continue
        if ch == "[" and link_depth == 0:
            ext_depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch == "]" and ext_depth > 0:
            ext_depth -= 1
            buf.append(ch)
            i += 1
            continue
        if (
            tpl_depth == 0
            and link_depth == 0
            and ext_depth == 0
            and inner[i : i + sep_len] == sep
        ):
            parts.append("".join(buf))
            buf = []
            i += sep_len
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _find_top_level_equals(part: str) -> int:
    """Return index of first ``=`` at depth 0, or -1 if none exists."""
    tpl_depth = 0
    link_depth = 0
    ext_depth = 0
    i = 0
    n = len(part)
    while i < n:
        two = part[i : i + 2]
        ch = part[i]
        if two == "{{":
            tpl_depth += 1
            i += 2
            continue
        if two == "}}" and tpl_depth > 0:
            tpl_depth -= 1
            i += 2
            continue
        if two == "[[":
            link_depth += 1
            i += 2
            continue
        if two == "]]" and link_depth > 0:
            link_depth -= 1
            i += 2
            continue
        if ch == "[" and link_depth == 0:
            ext_depth += 1
            i += 1
            continue
        if ch == "]" and ext_depth > 0:
            ext_depth -= 1
            i += 1
            continue
        if tpl_depth == 0 and link_depth == 0 and ext_depth == 0 and ch == "=":
            return i
        i += 1
    return -1


def _parse_template(raw_block: str) -> tuple[str, list[str], dict[str, str]]:
    """Parse a balanced ``{{name|...}}`` block into (name, positional, named)."""
    inner = raw_block[2:-2]
    parts = _split_at_depth_zero(inner, "|")
    name = parts[0].strip() if parts else ""
    positional: list[str] = []
    named: dict[str, str] = {}
    for part in parts[1:]:
        eq_idx = _find_top_level_equals(part)
        if eq_idx != -1:
            key = part[:eq_idx].strip()
            val = part[eq_idx + 1 :].strip()
            if key:
                named[key] = val
        else:
            positional.append(part.strip())
    return name, positional, named


def _extract_wikilinks(fragment: str) -> list[tuple[str, str]]:
    """Extract balanced ``[[target|display]]`` pairs from a wikitext fragment."""
    links: list[tuple[str, str]] = []
    n = len(fragment)
    i = 0
    while i < n - 1:
        if fragment[i : i + 2] == "[[":
            start = i + 2
            depth = 1
            i += 2
            while i < n and depth > 0:
                two = fragment[i : i + 2]
                if two == "[[":
                    depth += 1
                    i += 2
                elif two == "]]":
                    depth -= 1
                    if depth == 0:
                        inner = fragment[start:i]
                        pipe_parts = _split_at_depth_zero(inner, "|")
                        target = pipe_parts[0].strip()
                        display = (
                            pipe_parts[-1].strip() if len(pipe_parts) > 1 else target
                        )
                        links.append((target, display))
                    i += 2
                else:
                    i += 1
        else:
            i += 1
    return links


def _iter_wikitables(text: str) -> list[tuple[int, int, str]]:
    """Scan balanced top-level ``{| ... |}`` wikitables."""
    tables: list[tuple[int, int, str]] = []
    n = len(text)
    i = 0
    while i < n - 1:
        if text[i : i + 2] == "{|":
            start = i
            depth = 1
            i += 2
            while i < n - 1 and depth > 0:
                two = text[i : i + 2]
                if two == "{|":
                    depth += 1
                    i += 2
                elif two == "|}":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            if depth == 0:
                tables.append((start, i, text[start:i]))
        else:
            i += 1
    return tables


def _extract_headings(text: str) -> list[_HeadingSpan]:
    """Return all MediaWiki section headings with byte offsets."""
    spans: list[_HeadingSpan] = []
    for match in _HEADING_RE.finditer(text):
        spans.append(
            _HeadingSpan(
                pos=match.start(),
                level=len(match.group(1)),
                title=match.group(2).strip(),
            )
        )
    return spans


def _heading_stack_at(headings: list[_HeadingSpan], offset: int) -> tuple[str, ...]:
    """Compute the active ancestor heading path immediately before ``offset``."""
    stack: list[tuple[int, str]] = []
    for h in headings:
        if h.pos >= offset:
            break
        while stack and stack[-1][0] >= h.level:
            stack.pop()
        stack.append((h.level, h.title))
    return tuple(title for _, title in stack)


def _is_excluded_section(headings: tuple[str, ...]) -> bool:
    """Return True for Doubles or Mixed sections that must be skipped."""
    for h in headings:
        low = h.lower()
        if any(tok in low for tok in ("doppel", "doubles", "mixed")):
            return True
    return False


def _resolve_gender(spec: MultisportPageSpec, headings: tuple[str, ...]) -> str | None:
    """Determine 'M' or 'F' from page_role or heading stack for both_singles pages."""
    if spec.page_role in ("ms", "mt"):
        return "M"
    if spec.page_role in ("ws", "wt"):
        return "F"
    for h in reversed(headings):
        low = h.lower()
        if any(tok in low for tok in ("women", "frauen", "damen")):
            return "F"
        if any(tok in low for tok in ("men", "männer", "herren")):
            return "M"
    return None


def _is_article_wikilink(target: str) -> bool:
    """Return True if a wikilink target points to a real article (not File/anchor)."""
    stripped = target.strip()
    if not stripped or stripped.startswith("#"):
        return False
    low = stripped.lower()
    return not any(low.startswith(prefix) for prefix in _SKIP_LINK_PREFIXES)


def _extract_country_from_cell(cell: str) -> str | None:
    """Extract IOC/ISO country code from a flag template, ignoring medals/seeds."""
    for raw_tpl in _iter_nested_templates(cell):
        tpl_name, positional, _ = _parse_template(raw_tpl)
        low = tpl_name.lower()
        if low in _NON_FLAG_TEMPLATES:
            continue
        if low in _ATHLETE_FLAG_TEMPLATES:
            if len(positional) >= 2 and positional[1].strip():
                return positional[1].strip().upper()
            continue
        if low in _TEAM_FLAG_TEMPLATES:
            if positional and positional[0].strip():
                return positional[0].strip().upper()
            continue
        if _THREE_LETTER_CODE_RE.match(tpl_name.strip()):
            return tpl_name.strip().upper()
    return None


def _extract_player_fragment_from_cell(cell: str) -> str:
    """Return the player portion of a cell (unwrapping athlete flag templates)."""
    for raw_tpl in _iter_nested_templates(cell):
        tpl_name, positional, _ = _parse_template(raw_tpl)
        if tpl_name.lower() in _ATHLETE_FLAG_TEMPLATES and positional:
            return positional[0]
    return cell


def _split_doubles_sides(cell: str) -> list[str]:
    """Split a teambox player cell on top-level ``/`` outside links/templates."""
    parts = _split_at_depth_zero(cell, "/")
    cleaned = [p.strip() for p in parts if p.strip()]
    return cleaned if cleaned else [cell.strip()]


def _parse_single_player(
    cell: str,
    *,
    lang: str,
    event_key: str,
    gender: str,
    country_override: str | None,
    redirect_map: Mapping[str, str],
    disambiguation_titles: AbstractSet[str],
) -> _ParsedPlayer | None:
    """Parse one player from a wikitext cell into a resolved ``_ParsedPlayer``."""
    country = country_override or _extract_country_from_cell(cell)
    player_frag = _extract_player_fragment_from_cell(cell)

    article_links = [
        (target, display)
        for target, display in _extract_wikilinks(player_frag)
        if _is_article_wikilink(target)
    ]
    if not article_links:
        article_links = [
            (target, display)
            for target, display in _extract_wikilinks(cell)
            if _is_article_wikilink(target)
        ]

    if article_links:
        raw_target = _normalize_wiki_title(article_links[0][0])
        resolved = _normalize_wiki_title(redirect_map.get(raw_target, raw_target))
        full_name = _strip_disambiguator(resolved)
        is_disambig = (
            resolved in disambiguation_titles or raw_target in disambiguation_titles
        )
        if is_disambig:
            player_id = (
                f"{lang}_scoped:{event_key}:{gender}:"
                f"{country or 'UNK'}:{_slugify(full_name)}"
            )
            return _ParsedPlayer(
                player_id=player_id,
                full_name=full_name,
                wiki_title=resolved,
                is_wikilinked=True,
                is_disambiguation_fallback=True,
                country_code_raw=country,
            )
        return _ParsedPlayer(
            player_id=f"{lang}:{resolved}",
            full_name=full_name,
            wiki_title=resolved,
            is_wikilinked=True,
            is_disambiguation_fallback=False,
            country_code_raw=country,
        )

    # Unlinked player fallback: strip templates and formatting.
    plain = player_frag
    for raw_tpl in _iter_nested_templates(plain):
        plain = plain.replace(raw_tpl, " ")
    plain = _HTML_TAG_RE.sub(" ", plain)
    plain = _strip_bold_italic(plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    if not plain or plain.lower() in {"bye", "freilos", "-", "\u2013", "\u2014"}:
        return None
    player_id = (
        f"{lang}_unlinked:{event_key}:{gender}:{country or 'UNK'}:{_slugify(plain)}"
    )
    return _ParsedPlayer(
        player_id=player_id,
        full_name=plain,
        wiki_title=None,
        is_wikilinked=False,
        is_disambiguation_fallback=False,
        country_code_raw=country,
    )


def _is_bye_cell(cell: str) -> bool:
    """Return True when a bracket team cell is blank or a bye placeholder."""
    stripped = _strip_bold_italic(_HTML_TAG_RE.sub("", cell))
    if not stripped:
        return True
    low = stripped.lower()
    return low in {"bye", "freilos", "''bye''", "-", "\u2013", "\u2014"}


def _parse_date_in_window(raw_date: str, spec: MultisportPageSpec) -> str | None:
    """Parse a date string (with or without year) if inside the event date window."""
    match = _DATE_DM_RE.search(raw_date)
    if not match:
        return None
    day = int(match.group(1))
    month = _MONTH_NUM[match.group(2).lower()]
    if match.group(3):
        year = int(match.group(3))
        candidate = f"{year:04d}-{month:02d}-{day:02d}"
        if spec.event_start_date <= candidate <= spec.event_end_date:
            return candidate
        return None

    start_year = int(spec.event_start_date[:4])
    end_year = int(spec.event_end_date[:4])
    for year in range(start_year, end_year + 1):
        candidate = f"{year:04d}-{month:02d}-{day:02d}"
        if spec.event_start_date <= candidate <= spec.event_end_date:
            return candidate
    return None


def _parse_time_local(raw_time: str) -> str | None:
    """Extract HH:MM local time, stripping any trailing ``<br>`` report links."""
    head = re.split(r"<br\s*/?>", raw_time, maxsplit=1, flags=re.IGNORECASE)[0]
    match = _TIME_HM_RE.search(head)
    if not match:
        return None
    hh, mm = match.group(1).split(":")
    return f"{int(hh):02d}:{mm}"


def _parse_int_score(raw: str) -> int | None:
    """Parse an integer score after stripping bold/italic and stray trailing quotes."""
    cleaned = _strip_bold_italic(raw).strip().rstrip("'").strip()
    if cleaned.isdigit():
        return int(cleaned)
    return None


def _round_code_from_heading(headings: tuple[str, ...]) -> tuple[str, str, str | None]:
    """Map teambox heading stack to (round_code, round_label_raw, group_label)."""
    raw_label = headings[-1] if headings else ""
    for h in reversed(headings):
        low = h.lower().strip()
        if low.startswith("group "):
            return "GROUP", h.strip(), h.strip()
        if "preliminary" in low and not any(
            x in low for x in ("round of", "quarter", "semi", "final", "bronze")
        ):
            return "GROUP", h.strip(), None
        if "gold medal" in low or low == "final" or low == "finals":
            return "F", h.strip(), None
        if "bronze" in low or "3rd" in low or "third" in low:
            return "BRONZE", h.strip(), None
        if "semi" in low:
            return "SF", h.strip(), None
        if "quarter" in low:
            return "QF", h.strip(), None
        if "round of 16" in low:
            return "R16", h.strip(), None
        if "round of 32" in low:
            return "R32", h.strip(), None
        if "round of 64" in low:
            return "R64", h.strip(), None
    return "GROUP", raw_label, None


def _section_slug_from_headings(
    headings: tuple[str, ...], bracket_idx: int
) -> tuple[str, bool, bool]:
    """Return (section_slug, is_section, is_prelim) from heading stack."""
    for h in reversed(headings):
        low = h.lower().strip()
        sec_match = re.match(r"^section\s+(\d+)$", low)
        if sec_match:
            return f"sec{sec_match.group(1)}", True, False
        if "preliminary" in low:
            return "prelim", False, True
        if low in {"finals", "final"}:
            return "finals", False, False
        if "main draw" in low:
            return "main", False, False
        if any(tok in low for tok in ("männereinzel", "fraueneinzel")):
            return "main", False, False
        if low in {"männer", "frauen"}:
            return "main", False, False
    return f"b{bracket_idx}", False, False


def _infer_single_section_anchor(params: dict[str, str], total_rounds: int) -> int:
    """Fallback rounds-to-final anchor for isolated single-section test snippets."""
    last_label = params.get(f"RD{total_rounds}", "").lower().strip()
    if (
        "final" in last_label
        and "semi" not in last_label
        and "quarter" not in last_label
    ):
        return 0
    if "gold" in last_label:
        return 0
    if "semi" in last_label or "halbfinale" in last_label:
        return 1
    if (
        "quarter" in last_label
        or "viertelfinale" in last_label
        or "fourth round" in last_label
    ):
        return 2
    if "round of 16" in last_label or "achtelfinale" in last_label:
        return 3
    return 2


def _compute_bracket_round_code(
    block: _BracketBlock,
    round_key: str,
    section_count_for_gender: int,
) -> str:
    """Derive canonical round_code from bracket structure (rounds-to-final)."""
    if round_key == "3rd":
        return "BRONZE"
    if block.team_count == 2 or block.is_prelim:
        return "QUAL"
    rd_num = int(round_key[2:])
    total_rounds = int(math.log2(block.team_count))
    if block.is_section:
        if section_count_for_gender > 1 and (
            section_count_for_gender & (section_count_for_gender - 1) == 0
        ):
            anchor = int(math.log2(section_count_for_gender))
        else:
            anchor = _infer_single_section_anchor(block.params, total_rounds)
    else:
        anchor = 0
    rounds_to_final = anchor + (total_rounds - rd_num)
    return _ROUNDS_TO_FINAL_CODE.get(rounds_to_final, "QUAL")


def _bracket_game_cap(params: dict[str, str], round_key: str) -> int:
    """Compute per-round game cap: per-round ``sets``, else ``legs``, else 7."""
    sets_raw = params.get("sets", "").strip()
    if sets_raw:
        parts = [p.strip() for p in sets_raw.split("/") if p.strip()]
        if round_key.startswith("RD"):
            rd_idx = int(round_key[2:]) - 1
            if 0 <= rd_idx < len(parts) and parts[rd_idx].isdigit():
                return int(parts[rd_idx])
        if parts and parts[0].isdigit():
            return int(parts[0])
    legs_raw = params.get("legs", "").strip()
    if legs_raw.isdigit():
        return int(legs_raw)
    return 7


def _split_wikitable_rows(table_text: str) -> list[str]:
    """Split a wikitable into raw row strings on top-level ``|-``."""
    lines = table_text.splitlines()
    # Drop opening {| line and closing |} line.
    if lines and lines[0].lstrip().startswith("{|"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("|}"):
        lines = lines[:-1]
    rows: list[str] = []
    current: list[str] = []
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("|-"):
            if current:
                rows.append("\n".join(current))
                current = []
        else:
            current.append(line)
    if current:
        rows.append("\n".join(current))
    return rows


def _extract_wikitable_cells(row_text: str) -> list[tuple[str, str]]:
    """Extract (attrs, value) cells from one wikitable row."""
    cells: list[tuple[str, str]] = []
    for line in row_text.splitlines():
        stripped = line.lstrip()
        if not stripped or stripped.startswith("|+"):
            continue
        if stripped.startswith("!"):
            body = stripped[1:]
            raw_cells = _split_at_depth_zero(body, "!!")
        elif stripped.startswith("|"):
            body = stripped[1:]
            raw_cells = _split_at_depth_zero(body, "||")
        else:
            if cells:
                prev_attrs, prev_val = cells[-1]
                cells[-1] = (prev_attrs, f"{prev_val}\n{line}")
            continue
        for rc in raw_cells:
            # Check for single top-level '|' separating cell attributes from value.
            sub_parts = _split_at_depth_zero(rc, "|")
            if len(sub_parts) >= 2:
                attrs = sub_parts[0].strip()
                val = "|".join(sub_parts[1:]).strip()
            else:
                attrs = ""
                val = rc.strip()
            cells.append((attrs, val))
    return cells


def _is_cwg_match_table(table_text: str) -> bool:
    """Detect 2022 CWG group match tables (Player 1, Player 2, Set 1..7)."""
    first_chunk = table_text[:700].lower()
    return (
        "player 1" in first_chunk
        and "player 2" in first_chunk
        and "set 1" in first_chunk
    )


def _is_universiade_group_table(table_text: str) -> bool:
    """Detect 2025 Universiade group cross-tables (Rank, Athlete, W/L, cross-matrix)."""
    first_chunk = table_text[:700].lower()
    return (
        "!rank" in first_chunk
        and "athlete" in first_chunk
        and ("matches won" in first_chunk or "|w|" in first_chunk)
    )


def _is_wl_sports_table(
    tpl_name: str, positional: list[str], named: dict[str, str]
) -> bool:
    """Detect 2022 Euros ``#invoke:Sports table`` with ``style=WL`` and matches."""
    if tpl_name.lower() != "#invoke:sports table":
        return False
    if named.get("style", "").strip().upper() != "WL":
        return False
    return any(k.startswith("match_") for k in named)


def _deduce_wo_winner_from_wl(
    code_a: str,
    code_b: str,
    totals_w: Mapping[str, int],
    totals_l: Mapping[str, int],
    played_w: Mapping[str, int],
    played_l: Mapping[str, int],
) -> int | None:
    """Deduce walkover winner from residual (total W/L minus played W/L)."""
    rem_w_a = totals_w.get(code_a, 0) - played_w.get(code_a, 0)
    rem_l_a = totals_l.get(code_a, 0) - played_l.get(code_a, 0)
    rem_w_b = totals_w.get(code_b, 0) - played_w.get(code_b, 0)
    rem_l_b = totals_l.get(code_b, 0) - played_l.get(code_b, 0)
    if rem_w_a > 0 and rem_l_b > 0 and not (rem_w_b > 0 and rem_l_a > 0):
        return 1
    if rem_w_b > 0 and rem_l_a > 0 and not (rem_w_a > 0 and rem_l_b > 0):
        return 2
    if totals_w.get(code_a, 0) > totals_w.get(code_b, 0):
        return 1
    if totals_w.get(code_b, 0) > totals_w.get(code_a, 0):
        return 2
    return None


def extract_linked_titles(wikitext: str) -> list[str]:
    """Extract distinct article wikilink targets from match and player blocks.

    Strips HTML comments and ``<ref>`` tags first, skips Doubles/Mixed sections
    and ``Turnierplan32-kompakt``, normalizes spaces/underscores, drops
    ``#fragment``, and skips non-article namespaces (File, Category, etc.).
    """
    cleaned = _preclean_wikitext(wikitext)
    headings = _extract_headings(cleaned)
    titles: set[str] = set()

    def _collect_from_fragment(fragment: str) -> None:
        for target, _ in _extract_wikilinks(fragment):
            if _is_article_wikilink(target):
                norm = _normalize_wiki_title(target)
                if norm:
                    titles.add(norm)

    for start, _, raw_tpl in _iter_top_level_templates(cleaned):
        h_stack = _heading_stack_at(headings, start)
        if _is_excluded_section(h_stack):
            continue
        tpl_name, positional, named = _parse_template(raw_tpl)
        low_name = tpl_name.lower()

        if low_name in _SKIPPED_BRACKETS:
            continue
        if low_name in _SUPPORTED_BRACKETS:
            for key, val in named.items():
                m = _BRACKET_PARAM_RE.match(key)
                if m and m.group(2) == "team":
                    _collect_from_fragment(val)
        elif low_name in _SUPPORTED_TEAMBOXES:
            for r in range(1, 6):
                for side in (1, 2):
                    val = named.get(f"player{side}-{r}", "")
                    if val:
                        _collect_from_fragment(val)
        elif _is_wl_sports_table(tpl_name, positional, named):
            for key, val in named.items():
                if key.startswith("name_"):
                    _collect_from_fragment(val)

    for start, _, table_text in _iter_wikitables(cleaned):
        h_stack = _heading_stack_at(headings, start)
        if _is_excluded_section(h_stack):
            continue
        if _is_cwg_match_table(table_text) or _is_universiade_group_table(table_text):
            for row in _split_wikitable_rows(table_text)[1:]:
                for _, cell_val in _extract_wikitable_cells(row):
                    _collect_from_fragment(cell_val)

    return sorted(titles)


def _register_singles_player(
    registry: dict[str, dict[str, Any]],
    player: _ParsedPlayer,
    gender: str,
) -> None:
    """Insert or enrich a singles player in the page player registry."""
    existing = registry.get(player.player_id)
    if existing is None:
        registry[player.player_id] = {
            "player_id": player.player_id,
            "full_name": player.full_name,
            "wiki_title": player.wiki_title,
            "is_wikilinked": player.is_wikilinked,
            "is_disambiguation_fallback": player.is_disambiguation_fallback,
            "country_code_raw": player.country_code_raw,
            "gender": gender,
        }
    elif existing["country_code_raw"] is None and player.country_code_raw is not None:
        existing["country_code_raw"] = player.country_code_raw


def _parse_bracket_block(
    block: _BracketBlock,
    spec: MultisportPageSpec,
    section_count_for_gender: int,
    redirect_map: Mapping[str, str],
    disambiguation_titles: AbstractSet[str],
    players_registry: dict[str, dict[str, Any]],
    diagnostics: dict[str, Any],
) -> list[dict[str, Any]]:
    """Parse all matches from a single bracket template."""
    # Group structured params by round_key -> slot -> field.
    teams: dict[str, dict[int, str]] = {}
    single_scores: dict[str, dict[int, str]] = {}
    game_scores: dict[str, dict[int, dict[int, str]]] = {}

    for key, val in block.params.items():
        m = _BRACKET_PARAM_RE.match(key)
        if not m:
            continue
        round_key, kind, slot_str, game_str = (
            m.group(1),
            m.group(2),
            m.group(3),
            m.group(4),
        )
        slot = int(slot_str)
        if kind == "team":
            teams.setdefault(round_key, {})[slot] = val
        elif kind == "score":
            if game_str is None:
                single_scores.setdefault(round_key, {})[slot] = val
            else:
                game_scores.setdefault(round_key, {}).setdefault(slot, {})[
                    int(game_str)
                ] = val

    # Pre-resolve every slot's player so we can check next-round advancement.
    resolved_slots: dict[str, dict[int, _ParsedPlayer]] = {}
    for round_key, slot_map in teams.items():
        for slot, raw_cell in slot_map.items():
            if _is_bye_cell(raw_cell):
                continue
            parsed = _parse_single_player(
                raw_cell,
                lang=spec.lang,
                event_key=spec.event_key,
                gender=block.gender,
                country_override=None,
                redirect_map=redirect_map,
                disambiguation_titles=disambiguation_titles,
            )
            if parsed is not None:
                resolved_slots.setdefault(round_key, {})[slot] = parsed

    round_order = sorted(
        (rk for rk in teams if rk.startswith("RD")),
        key=lambda rk: int(rk[2:]),
    )
    if "3rd" in teams:
        round_order.append("3rd")

    matches: list[dict[str, Any]] = []
    # 2022 Euros prelims (32TeamBracket) are Bo5; 2023 EG 2TeamBracket and KO are Bo7.
    best_of = 5 if (block.is_prelim and block.team_count != 2) else 7
    expected_wins = (best_of // 2) + 1

    for round_key in round_order:
        slot_map = teams[round_key]
        max_slot = max(slot_map.keys(), default=0)
        round_code = _compute_bracket_round_code(
            block, round_key, section_count_for_gender
        )
        round_label_raw = block.params.get(round_key, "").strip() or (
            "Bronze medal match" if round_key == "3rd" else round_code
        )
        match_date = spec.round_dates.get(round_code, spec.event_start_date)
        cap = _bracket_game_cap(block.params, round_key)

        next_round_key = (
            f"RD{int(round_key[2:]) + 1}" if round_key.startswith("RD") else None
        )

        match_count = (max_slot + 1) // 2
        for match_idx in range(1, match_count + 1):
            s1 = 2 * match_idx - 1
            s2 = 2 * match_idx
            raw_t1 = slot_map.get(s1, "")
            raw_t2 = slot_map.get(s2, "")
            p1 = resolved_slots.get(round_key, {}).get(s1)
            p2 = resolved_slots.get(round_key, {}).get(s2)

            if p1 is None and p2 is None:
                continue
            if p1 is None or p2 is None:
                diagnostics["byes_skipped"] += 1
                continue

            gmap1 = game_scores.get(round_key, {}).get(s1, {})
            gmap2 = game_scores.get(round_key, {}).get(s2, {})
            has_multi_game = bool(gmap1 or gmap2)

            # Determine next-round advancer if present in this bracket.
            adv_winner: int | None = None
            if next_round_key is not None:
                next_p = resolved_slots.get(next_round_key, {}).get(match_idx)
                if next_p is not None:
                    if next_p.player_id == p1.player_id:
                        adv_winner = 1
                    elif next_p.player_id == p2.player_id:
                        adv_winner = 2

            bold_t1 = _is_bolded(raw_t1)
            bold_t2 = _is_bolded(raw_t2)
            bold_winner: int | None = (
                1
                if (bold_t1 and not bold_t2)
                else 2
                if (bold_t2 and not bold_t1)
                else None
            )

            result_status = "PLAYED"
            data_tier = "A" if has_multi_game else "B"
            games: list[list[int]] = []
            games_won_p1 = 0
            games_won_p2 = 0
            winner_side: int | None = None
            has_score_mismatch = False

            if has_multi_game:
                wo_side: int | None = None
                ret_side: int | None = None
                dq_side: int | None = None
                for g_idx in range(1, cap + 1):
                    v1 = _strip_bold_italic(gmap1.get(g_idx, ""))
                    v2 = _strip_bold_italic(gmap2.get(g_idx, ""))
                    if not v1 and not v2:
                        continue
                    if _WO_TOKEN_RE.match(v1) or _WO_TOKEN_RE.match(v2):
                        result_status = "WO"
                        if _WO_TOKEN_RE.match(v1) and not _WO_TOKEN_RE.match(v2):
                            wo_side = 1
                        elif _WO_TOKEN_RE.match(v2) and not _WO_TOKEN_RE.match(v1):
                            wo_side = 2
                        continue
                    if _RET_TOKEN_RE.match(v1) or _RET_TOKEN_RE.match(v2):
                        result_status = "RET"
                        if _RET_TOKEN_RE.match(v1) and not _RET_TOKEN_RE.match(v2):
                            ret_side = 1
                        elif _RET_TOKEN_RE.match(v2) and not _RET_TOKEN_RE.match(v1):
                            ret_side = 2
                        continue
                    if _DQ_TOKEN_RE.match(v1) or _DQ_TOKEN_RE.match(v2):
                        result_status = "DQ"
                        if _DQ_TOKEN_RE.match(v1) and not _DQ_TOKEN_RE.match(v2):
                            dq_side = 1
                        elif _DQ_TOKEN_RE.match(v2) and not _DQ_TOKEN_RE.match(v1):
                            dq_side = 2
                        continue
                    n1 = _parse_int_score(v1)
                    n2 = _parse_int_score(v2)
                    if n1 is not None and n2 is not None:
                        games.append([n1, n2])
                    else:
                        diagnostics["unparsed_blocks"].append(
                            {
                                "kind": "bracket_game_score",
                                "round_code": round_code,
                                "slot": match_idx,
                                "game": g_idx,
                                "raw": [v1, v2],
                            }
                        )

                if result_status == "WO":
                    data_tier = "B"
                    games = []
                    games_won_p1 = 0
                    games_won_p2 = 0
                    winner_side = adv_winner or bold_winner or wo_side
                elif result_status == "RET":
                    data_tier = "A" if games else "B"
                    games_won_p1 = sum(1 for a, b in games if a > b)
                    games_won_p2 = sum(1 for a, b in games if b > a)
                    lead_winner = (
                        1
                        if games_won_p1 > games_won_p2
                        else 2
                        if games_won_p2 > games_won_p1
                        else None
                    )
                    winner_side = adv_winner or bold_winner or lead_winner or ret_side
                elif result_status == "DQ":
                    data_tier = "A" if games else "B"
                    games_won_p1 = sum(1 for a, b in games if a > b)
                    games_won_p2 = sum(1 for a, b in games if b > a)
                    winner_side = adv_winner or bold_winner or dq_side
                else:
                    if not games:
                        # Unplayed / empty bracket pairing with no scores at all.
                        diagnostics["byes_skipped"] += 1
                        continue
                    games_won_p1 = sum(1 for a, b in games if a > b)
                    games_won_p2 = sum(1 for a, b in games if b > a)
                    raw_winner = (
                        1
                        if games_won_p1 > games_won_p2
                        else 2
                        if games_won_p2 > games_won_p1
                        else None
                    )
                    winner_side = bold_winner or adv_winner or raw_winner
                    invalid_game = any(not _is_valid_11pt_game(a, b) for a, b in games)
                    invalid_sets = (
                        max(games_won_p1, games_won_p2) != expected_wins
                        or min(games_won_p1, games_won_p2) >= expected_wins
                    )
                    has_score_mismatch = invalid_game or invalid_sets
            else:
                raw_s1 = single_scores.get(round_key, {}).get(s1, "")
                raw_s2 = single_scores.get(round_key, {}).get(s2, "")
                clean_s1 = _strip_bold_italic(raw_s1)
                clean_s2 = _strip_bold_italic(raw_s2)
                if not clean_s1 and not clean_s2:
                    diagnostics["byes_skipped"] += 1
                    continue
                if _WO_TOKEN_RE.match(clean_s1) or _WO_TOKEN_RE.match(clean_s2):
                    result_status = "WO"
                    wo_side_b = (
                        1
                        if _WO_TOKEN_RE.match(clean_s1)
                        and not _WO_TOKEN_RE.match(clean_s2)
                        else 2
                        if _WO_TOKEN_RE.match(clean_s2)
                        and not _WO_TOKEN_RE.match(clean_s1)
                        else None
                    )
                    winner_side = adv_winner or bold_winner or wo_side_b
                elif (
                    _DASH_ONLY_RE.match(clean_s1)
                    and _parse_int_score(clean_s2) is not None
                ):
                    result_status = "WO"
                    winner_side = adv_winner or bold_winner or 2
                elif (
                    _DASH_ONLY_RE.match(clean_s2)
                    and _parse_int_score(clean_s1) is not None
                ):
                    result_status = "WO"
                    winner_side = adv_winner or bold_winner or 1
                else:
                    n1 = _parse_int_score(clean_s1)
                    n2 = _parse_int_score(clean_s2)
                    if n1 is None or n2 is None:
                        diagnostics["unparsed_blocks"].append(
                            {
                                "kind": "bracket_set_score",
                                "round_code": round_code,
                                "slot": match_idx,
                                "raw": [clean_s1, clean_s2],
                            }
                        )
                        continue
                    games_won_p1 = n1
                    games_won_p2 = n2
                    score_winner = 1 if n1 > n2 else 2 if n2 > n1 else None
                    winner_side = score_winner or bold_winner or adv_winner
                    if max(n1, n2) != expected_wins or min(n1, n2) >= expected_wins:
                        has_score_mismatch = True

            if has_score_mismatch:
                diagnostics["score_mismatches"] += 1

            _register_singles_player(players_registry, p1, block.gender)
            _register_singles_player(players_registry, p2, block.gender)

            slot_tag = (
                f"{block.section_slug}_r{round_key.lower()}_m{match_idx}"
                if block.is_prelim
                else f"{block.section_slug}_m{match_idx}"
            )
            rubber_id = f"{spec.event_key}:{block.gender}:{round_code}:{slot_tag}"

            matches.append(
                {
                    "rubber_id": rubber_id,
                    "tie_id": rubber_id,
                    "rubber_number": 1,
                    "is_team_rubber": False,
                    "discipline": "singles",
                    "gender": block.gender,
                    "round_code": round_code,
                    "round_label_raw": round_label_raw,
                    "group_label": None,
                    "match_date_local": match_date,
                    "match_time_local": None,
                    "data_tier": data_tier,
                    "best_of": best_of,
                    "result_status": result_status,
                    "winner_side": winner_side,
                    "games_won_p1": games_won_p1,
                    "games_won_p2": games_won_p2,
                    "games": games,
                    "has_score_mismatch": has_score_mismatch,
                    "p1_id": p1.player_id,
                    "p1_name": p1.full_name,
                    "p1_wiki_title": p1.wiki_title,
                    "p1_country_raw": p1.country_code_raw,
                    "p1_partner_id": None,
                    "p1_partner_name": None,
                    "p2_id": p2.player_id,
                    "p2_name": p2.full_name,
                    "p2_wiki_title": p2.wiki_title,
                    "p2_country_raw": p2.country_code_raw,
                    "p2_partner_id": None,
                    "p2_partner_name": None,
                }
            )

    return matches


def _parse_teambox(
    tpl_name: str,
    named: dict[str, str],
    headings: tuple[str, ...],
    spec: MultisportPageSpec,
    gender: str,
    redirect_map: Mapping[str, str],
    disambiguation_titles: AbstractSet[str],
    players_registry: dict[str, dict[str, Any]],
    diagnostics: dict[str, Any],
    seen_tie_ids: set[str],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Parse one teambox template into (tie_dict, rubber_match_dicts)."""
    round_code, round_label_raw, group_label = _round_code_from_heading(headings)
    team_1_code = _extract_country_from_cell(named.get("team1", "")) or "UNK"
    team_2_code = _extract_country_from_cell(named.get("team2", "")) or "UNK"
    team_1_score = _parse_int_score(named.get("score1", ""))
    team_2_score = _parse_int_score(named.get("score2", ""))

    if team_1_score is None or team_2_score is None:
        diagnostics["unparsed_blocks"].append(
            {
                "kind": "teambox_missing_score",
                "template": tpl_name,
                "teams": [team_1_code, team_2_code],
            }
        )
        return None, []

    match_date = (
        _parse_date_in_window(named.get("date", ""), spec)
        or spec.round_dates.get(round_code)
        or spec.event_start_date
    )
    match_time = _parse_time_local(named.get("time", ""))

    group_or_slot = _slugify(group_label) if group_label else "ko"
    base_tie_id = (
        f"{spec.event_key}:{spec.page_role}:{round_code}:"
        f"{group_or_slot}:{team_1_code}:{team_2_code}"
    )
    tie_id = base_tie_id
    suffix = 2
    while tie_id in seen_tie_ids:
        tie_id = f"{base_tie_id}:{suffix}"
        suffix += 1
    seen_tie_ids.add(tie_id)

    tie_dict: dict[str, Any] = {
        "tie_id": tie_id,
        "gender": gender,
        "round_code": round_code,
        "round_label_raw": round_label_raw,
        "group_label": group_label,
        "match_date_local": match_date,
        "match_time_local": match_time,
        "team_1_code": team_1_code,
        "team_1_name": team_1_code,
        "team_2_code": team_2_code,
        "team_2_name": team_2_code,
        "team_1_score": team_1_score,
        "team_2_score": team_2_score,
        "tie_state": "Finished",
    }

    is_olympic_box = tpl_name.lower() in {"tabletennisbox", "europeangamesteambox"}
    rubbers: list[dict[str, Any]] = []
    seen_singles_pairs: dict[tuple[str, str], int] = {}

    for r in range(1, 6):
        raw_p1 = named.get(f"player1-{r}", "").strip()
        raw_p2 = named.get(f"player2-{r}", "").strip()
        raw_s1 = named.get(f"score1-{r}", "").strip()
        raw_s2 = named.get(f"score2-{r}", "").strip()
        raw_detail = named.get(f"detail{r}", "").strip()

        if "not played" in raw_detail.lower():
            diagnostics["not_played_skipped"] += 1
            continue
        if not raw_s1 and not raw_s2:
            if raw_p1 or raw_p2 or raw_detail:
                diagnostics["not_played_skipped"] += 1
            continue

        s1_val = _parse_int_score(raw_s1)
        s2_val = _parse_int_score(raw_s2)
        if s1_val is None or s2_val is None:
            diagnostics["unparsed_blocks"].append(
                {
                    "kind": "teambox_rubber_score",
                    "tie_id": tie_id,
                    "rubber_number": r,
                    "raw": [raw_s1, raw_s2],
                }
            )
            continue

        p1_parts = _split_doubles_sides(raw_p1)
        p2_parts = _split_doubles_sides(raw_p2)
        is_doubles = (len(p1_parts) == 2 or len(p2_parts) == 2) or (
            is_olympic_box and r == 1
        )

        p1_parsed = [
            p
            for p in (
                _parse_single_player(
                    part,
                    lang=spec.lang,
                    event_key=spec.event_key,
                    gender=gender,
                    country_override=team_1_code,
                    redirect_map=redirect_map,
                    disambiguation_titles=disambiguation_titles,
                )
                for part in p1_parts
            )
            if p is not None
        ]
        p2_parsed = [
            p
            for p in (
                _parse_single_player(
                    part,
                    lang=spec.lang,
                    event_key=spec.event_key,
                    gender=gender,
                    country_override=team_2_code,
                    redirect_map=redirect_map,
                    disambiguation_titles=disambiguation_titles,
                )
                for part in p2_parts
            )
            if p is not None
        ]

        if is_doubles:
            if len(p1_parsed) != 2 or len(p2_parsed) != 2:
                diagnostics["unparsed_blocks"].append(
                    {
                        "kind": "teambox_doubles_players",
                        "tie_id": tie_id,
                        "rubber_number": r,
                        "raw": [raw_p1, raw_p2],
                    }
                )
                continue
            discipline = "doubles"
            p1_main, p1_partner = p1_parsed[0], p1_parsed[1]
            p2_main, p2_partner = p2_parsed[0], p2_parsed[1]
        else:
            if len(p1_parsed) != 1 or len(p2_parsed) != 1:
                diagnostics["unparsed_blocks"].append(
                    {
                        "kind": "teambox_singles_players",
                        "tie_id": tie_id,
                        "rubber_number": r,
                        "raw": [raw_p1, raw_p2],
                    }
                )
                continue
            discipline = "singles"
            p1_main, p1_partner = p1_parsed[0], None
            p2_main, p2_partner = p2_parsed[0], None

        clean_detail = _strip_bold_italic(raw_detail)
        games: list[list[int]] = []
        has_score_mismatch = False
        winner_side = 1 if s1_val > s2_val else 2 if s2_val > s1_val else None
        if _WO_TOKEN_RE.match(clean_detail):
            result_status = "WO"
            data_tier = "B"
            games_won_p1 = 0
            games_won_p2 = 0
        else:
            result_status = "PLAYED"
            games_won_p1 = s1_val
            games_won_p2 = s2_val
            for m in _GAME_SCORE_RE.finditer(clean_detail):
                games.append([int(m.group(1)), int(m.group(2))])
            data_tier = "A" if games else "B"
            if games:
                derived_g1 = sum(1 for a, b in games if a > b)
                derived_g2 = sum(1 for a, b in games if b > a)
                invalid_game = any(not _is_valid_11pt_game(a, b) for a, b in games)
                if (
                    invalid_game
                    or derived_g1 != s1_val
                    or derived_g2 != s2_val
                    or max(s1_val, s2_val) != 3
                ):
                    has_score_mismatch = True
            elif max(s1_val, s2_val) != 3:
                has_score_mismatch = True

        if has_score_mismatch:
            diagnostics["score_mismatches"] += 1

        if discipline == "singles":
            _register_singles_player(players_registry, p1_main, gender)
            _register_singles_player(players_registry, p2_main, gender)
            pair_key = (p1_main.player_id, p2_main.player_id)
            if pair_key in seen_singles_pairs:
                diagnostics["duplicate_pair_ties"].append(
                    {
                        "tie_id": tie_id,
                        "first_rubber": seen_singles_pairs[pair_key],
                        "duplicate_rubber": r,
                        "p1_id": p1_main.player_id,
                        "p2_id": p2_main.player_id,
                    }
                )
            else:
                seen_singles_pairs[pair_key] = r

        rubbers.append(
            {
                "rubber_id": f"{tie_id}:r{r}",
                "tie_id": tie_id,
                "rubber_number": r,
                "is_team_rubber": True,
                "discipline": discipline,
                "gender": gender,
                "round_code": round_code,
                "round_label_raw": round_label_raw,
                "group_label": group_label,
                "match_date_local": match_date,
                "match_time_local": match_time,
                "data_tier": data_tier,
                "best_of": 5,
                "result_status": result_status,
                "winner_side": winner_side,
                "games_won_p1": games_won_p1,
                "games_won_p2": games_won_p2,
                "games": games,
                "has_score_mismatch": has_score_mismatch,
                "p1_id": p1_main.player_id,
                "p1_name": p1_main.full_name,
                "p1_wiki_title": p1_main.wiki_title,
                "p1_country_raw": p1_main.country_code_raw,
                "p1_partner_id": p1_partner.player_id if p1_partner else None,
                "p1_partner_name": p1_partner.full_name if p1_partner else None,
                "p2_id": p2_main.player_id,
                "p2_name": p2_main.full_name,
                "p2_wiki_title": p2_main.wiki_title,
                "p2_country_raw": p2_main.country_code_raw,
                "p2_partner_id": p2_partner.player_id if p2_partner else None,
                "p2_partner_name": p2_partner.full_name if p2_partner else None,
            }
        )

    return tie_dict, rubbers


def _parse_cwg_group_table(
    table_text: str,
    headings: tuple[str, ...],
    spec: MultisportPageSpec,
    gender: str,
    redirect_map: Mapping[str, str],
    disambiguation_titles: AbstractSet[str],
    players_registry: dict[str, dict[str, Any]],
    diagnostics: dict[str, Any],
) -> list[dict[str, Any]]:
    """Parse one 2022 CWG group match table with rowspan carry on Date/Time."""
    group_label = headings[-1].strip() if headings else "Group"
    group_slug = _slugify(group_label)
    rows = _split_wikitable_rows(table_text)
    if len(rows) <= 1:
        return []

    matches: list[dict[str, Any]] = []
    # active_rowspans[col_idx] = (remaining_rows, cell_value)
    active_rowspans: dict[int, tuple[int, str]] = {}
    match_idx = 0

    for raw_row in rows[1:]:
        raw_cells = _extract_wikitable_cells(raw_row)
        if not raw_cells:
            continue

        expanded: list[str] = []
        raw_iter = iter(raw_cells)
        col = 0
        # 12 columns: Date, Time, Player 1, Score, Player 2, Set 1..7
        while col < 12:
            if col in active_rowspans:
                rem, carried_val = active_rowspans[col]
                expanded.append(carried_val)
                if rem <= 1:
                    del active_rowspans[col]
                else:
                    active_rowspans[col] = (rem - 1, carried_val)
                col += 1
                continue
            try:
                attrs, val = next(raw_iter)
            except StopIteration:
                expanded.append("")
                col += 1
                continue
            rs_match = _ROWSPAN_RE.search(attrs)
            cs_match = _COLSPAN_RE.search(attrs)
            rs = int(rs_match.group(1)) if rs_match else 1
            cs = int(cs_match.group(1)) if cs_match else 1
            for offset in range(cs):
                expanded.append(val if offset == 0 else "")
                if rs > 1:
                    active_rowspans[col + offset] = (rs - 1, val if offset == 0 else "")
            col += cs

        date_raw = expanded[0]
        time_raw = expanded[1]
        p1_raw = expanded[2]
        score_raw = expanded[3]
        p2_raw = expanded[4]
        set_cells = expanded[5:12]

        p1 = _parse_single_player(
            p1_raw,
            lang=spec.lang,
            event_key=spec.event_key,
            gender=gender,
            country_override=None,
            redirect_map=redirect_map,
            disambiguation_titles=disambiguation_titles,
        )
        p2 = _parse_single_player(
            p2_raw,
            lang=spec.lang,
            event_key=spec.event_key,
            gender=gender,
            country_override=None,
            redirect_map=redirect_map,
            disambiguation_titles=disambiguation_titles,
        )
        if p1 is None or p2 is None:
            diagnostics["unparsed_blocks"].append(
                {
                    "kind": "cwg_group_players",
                    "group": group_label,
                    "raw": [p1_raw, p2_raw],
                }
            )
            continue

        match_idx += 1
        match_date = (
            _parse_date_in_window(date_raw, spec)
            or spec.round_dates.get("GROUP")
            or spec.event_start_date
        )
        match_time = _parse_time_local(time_raw)

        clean_score = _strip_bold_italic(score_raw).rstrip("'").strip()
        sc_match = _PAIR_SCORE_RE.match(clean_score)
        s1_val = int(sc_match.group(1)) if sc_match else None
        s2_val = int(sc_match.group(2)) if sc_match else None

        is_wo = any(
            _WO_TOKEN_RE.match(_strip_bold_italic(sc)) for sc in set_cells if sc.strip()
        )
        games: list[list[int]] = []
        has_score_mismatch = False

        if is_wo:
            result_status = "WO"
            data_tier = "B"
            games_won_p1 = 0
            games_won_p2 = 0
            bold_w = (
                1
                if (_is_bolded(p1_raw) and not _is_bolded(p2_raw))
                else 2
                if (_is_bolded(p2_raw) and not _is_bolded(p1_raw))
                else None
            )
            score_w = (
                1
                if (s1_val is not None and s2_val is not None and s1_val > s2_val)
                else 2
                if (s1_val is not None and s2_val is not None and s2_val > s1_val)
                else None
            )
            winner_side = bold_w or score_w
        else:
            result_status = "PLAYED"
            for sc in set_cells:
                clean_sc = _strip_bold_italic(sc)
                if not clean_sc:
                    continue
                gm = _GAME_SCORE_RE.search(clean_sc)
                if gm:
                    games.append([int(gm.group(1)), int(gm.group(2))])
            data_tier = "A" if games else "B"
            if s1_val is None or s2_val is None:
                s1_val = sum(1 for a, b in games if a > b)
                s2_val = sum(1 for a, b in games if b > a)
            games_won_p1 = s1_val
            games_won_p2 = s2_val
            winner_side = (
                1
                if games_won_p1 > games_won_p2
                else 2
                if games_won_p2 > games_won_p1
                else None
            )
            if games:
                derived_g1 = sum(1 for a, b in games if a > b)
                derived_g2 = sum(1 for a, b in games if b > a)
                invalid_game = any(not _is_valid_11pt_game(a, b) for a, b in games)
                if (
                    invalid_game
                    or derived_g1 != games_won_p1
                    or derived_g2 != games_won_p2
                    or max(games_won_p1, games_won_p2) != 4
                    or min(games_won_p1, games_won_p2) >= 4
                ):
                    has_score_mismatch = True
            elif (
                max(games_won_p1, games_won_p2) != 4
                or min(games_won_p1, games_won_p2) >= 4
            ):
                has_score_mismatch = True

        if has_score_mismatch:
            diagnostics["score_mismatches"] += 1

        _register_singles_player(players_registry, p1, gender)
        _register_singles_player(players_registry, p2, gender)

        rubber_id = f"{spec.event_key}:{gender}:GROUP:{group_slug}:m{match_idx}"
        matches.append(
            {
                "rubber_id": rubber_id,
                "tie_id": rubber_id,
                "rubber_number": 1,
                "is_team_rubber": False,
                "discipline": "singles",
                "gender": gender,
                "round_code": "GROUP",
                "round_label_raw": group_label,
                "group_label": group_label,
                "match_date_local": match_date,
                "match_time_local": match_time,
                "data_tier": data_tier,
                "best_of": 7,
                "result_status": result_status,
                "winner_side": winner_side,
                "games_won_p1": games_won_p1,
                "games_won_p2": games_won_p2,
                "games": games,
                "has_score_mismatch": has_score_mismatch,
                "p1_id": p1.player_id,
                "p1_name": p1.full_name,
                "p1_wiki_title": p1.wiki_title,
                "p1_country_raw": p1.country_code_raw,
                "p1_partner_id": None,
                "p1_partner_name": None,
                "p2_id": p2.player_id,
                "p2_name": p2.full_name,
                "p2_wiki_title": p2.wiki_title,
                "p2_country_raw": p2.country_code_raw,
                "p2_partner_id": None,
                "p2_partner_name": None,
            }
        )

    return matches


def _parse_sports_table_group(
    named: dict[str, str],
    headings: tuple[str, ...],
    spec: MultisportPageSpec,
    gender: str,
    redirect_map: Mapping[str, str],
    disambiguation_titles: AbstractSet[str],
    players_registry: dict[str, dict[str, Any]],
    diagnostics: dict[str, Any],
) -> list[dict[str, Any]]:
    """Parse one 2022 Euros ``#invoke:Sports table`` (``style=WL``) group."""
    group_label = headings[-1].strip() if headings else "Group"
    group_slug = _slugify(group_label)

    # Extract ordered teamN codes (player abbreviations, NOT country codes).
    team_slots: list[tuple[int, str]] = []
    for k, v in named.items():
        m = re.match(r"^team(\d+)$", k)
        if m and v.strip():
            team_slots.append((int(m.group(1)), v.strip()))
    team_slots.sort(key=lambda pair: pair[0])

    players_by_code: dict[str, _ParsedPlayer] = {}
    totals_w: dict[str, int] = {}
    totals_l: dict[str, int] = {}
    for _, code in team_slots:
        name_cell = named.get(f"name_{code}", "")
        parsed = _parse_single_player(
            name_cell,
            lang=spec.lang,
            event_key=spec.event_key,
            gender=gender,
            country_override=None,
            redirect_map=redirect_map,
            disambiguation_titles=disambiguation_titles,
        )
        if parsed is not None:
            players_by_code[code] = parsed
        w_val = _parse_int_score(named.get(f"win_{code}", ""))
        l_val = _parse_int_score(named.get(f"loss_{code}", ""))
        if w_val is not None:
            totals_w[code] = w_val
        if l_val is not None:
            totals_l[code] = l_val

    # First pass: collect played W/L per code so WO winner deduction is exact.
    played_w: dict[str, int] = {code: 0 for _, code in team_slots}
    played_l: dict[str, int] = {code: 0 for _, code in team_slots}
    pair_entries: list[tuple[int, int, str, str, str, str]] = []

    for i_idx in range(len(team_slots)):
        slot_i, c1 = team_slots[i_idx]
        for j_idx in range(i_idx + 1, len(team_slots)):
            slot_j, c2 = team_slots[j_idx]
            raw_fwd = _strip_bold_italic(named.get(f"match_{c1}_{c2}", ""))
            raw_rev = _strip_bold_italic(named.get(f"match_{c2}_{c1}", ""))
            if not raw_fwd and not raw_rev:
                continue
            pair_entries.append((slot_i, slot_j, c1, c2, raw_fwd, raw_rev))
            fwd_m = _PAIR_SCORE_RE.match(raw_fwd)
            if fwd_m:
                g1, g2 = int(fwd_m.group(1)), int(fwd_m.group(2))
                if g1 > g2:
                    played_w[c1] += 1
                    played_l[c2] += 1
                elif g2 > g1:
                    played_w[c2] += 1
                    played_l[c1] += 1

    match_date = spec.round_dates.get("GROUP", spec.event_start_date)
    matches: list[dict[str, Any]] = []

    for slot_i, slot_j, c1, c2, raw_fwd, raw_rev in pair_entries:
        p1 = players_by_code.get(c1)
        p2 = players_by_code.get(c2)
        if p1 is None or p2 is None:
            diagnostics["unparsed_blocks"].append(
                {
                    "kind": "sports_table_players",
                    "group": group_label,
                    "codes": [c1, c2],
                }
            )
            continue

        has_score_mismatch = False
        if _WO_TOKEN_RE.match(raw_fwd) or _WO_TOKEN_RE.match(raw_rev):
            result_status = "WO"
            games_won_p1 = 0
            games_won_p2 = 0
            winner_side = _deduce_wo_winner_from_wl(
                c1, c2, totals_w, totals_l, played_w, played_l
            )
        else:
            fwd_m = _PAIR_SCORE_RE.match(raw_fwd)
            rev_m = _PAIR_SCORE_RE.match(raw_rev)
            if fwd_m:
                games_won_p1 = int(fwd_m.group(1))
                games_won_p2 = int(fwd_m.group(2))
                if rev_m and (
                    int(rev_m.group(1)) != games_won_p2
                    or int(rev_m.group(2)) != games_won_p1
                ):
                    has_score_mismatch = True
            elif rev_m:
                games_won_p1 = int(rev_m.group(2))
                games_won_p2 = int(rev_m.group(1))
            else:
                diagnostics["unparsed_blocks"].append(
                    {
                        "kind": "sports_table_score",
                        "group": group_label,
                        "codes": [c1, c2],
                        "raw": [raw_fwd, raw_rev],
                    }
                )
                continue
            result_status = "PLAYED"
            winner_side = (
                1
                if games_won_p1 > games_won_p2
                else 2
                if games_won_p2 > games_won_p1
                else None
            )
            if (
                max(games_won_p1, games_won_p2) != 3
                or min(games_won_p1, games_won_p2) >= 3
            ):
                has_score_mismatch = True

        if has_score_mismatch:
            diagnostics["score_mismatches"] += 1

        _register_singles_player(players_registry, p1, gender)
        _register_singles_player(players_registry, p2, gender)

        rubber_id = f"{spec.event_key}:{gender}:GROUP:{group_slug}:p{slot_i}_p{slot_j}"
        matches.append(
            {
                "rubber_id": rubber_id,
                "tie_id": rubber_id,
                "rubber_number": 1,
                "is_team_rubber": False,
                "discipline": "singles",
                "gender": gender,
                "round_code": "GROUP",
                "round_label_raw": group_label,
                "group_label": group_label,
                "match_date_local": match_date,
                "match_time_local": None,
                "data_tier": "B",
                "best_of": 5,
                "result_status": result_status,
                "winner_side": winner_side,
                "games_won_p1": games_won_p1,
                "games_won_p2": games_won_p2,
                "games": [],
                "has_score_mismatch": has_score_mismatch,
                "p1_id": p1.player_id,
                "p1_name": p1.full_name,
                "p1_wiki_title": p1.wiki_title,
                "p1_country_raw": p1.country_code_raw,
                "p1_partner_id": None,
                "p1_partner_name": None,
                "p2_id": p2.player_id,
                "p2_name": p2.full_name,
                "p2_wiki_title": p2.wiki_title,
                "p2_country_raw": p2.country_code_raw,
                "p2_partner_id": None,
                "p2_partner_name": None,
            }
        )

    return matches


def _parse_universiade_group_table(
    table_text: str,
    headings: tuple[str, ...],
    spec: MultisportPageSpec,
    gender: str,
    redirect_map: Mapping[str, str],
    disambiguation_titles: AbstractSet[str],
    players_registry: dict[str, dict[str, Any]],
    diagnostics: dict[str, Any],
) -> list[dict[str, Any]]:
    """Parse one 2025 Universiade cross-table group by column position."""
    group_label = headings[-1].strip() if headings else "Group"
    group_slug = _slugify(group_label)
    rows = _split_wikitable_rows(table_text)
    if len(rows) <= 1:
        return []

    parsed_rows: list[tuple[_ParsedPlayer, int, int, list[str]]] = []
    for raw_row in rows[1:]:
        cells = [val for _, val in _extract_wikitable_cells(raw_row)]
        if len(cells) < 10:
            continue
        player = _parse_single_player(
            cells[1],
            lang=spec.lang,
            event_key=spec.event_key,
            gender=gender,
            country_override=None,
            redirect_map=redirect_map,
            disambiguation_titles=disambiguation_titles,
        )
        if player is None:
            diagnostics["unparsed_blocks"].append(
                {
                    "kind": "universiade_group_player",
                    "group": group_label,
                    "raw": cells[1],
                }
            )
            continue
        w_val = _parse_int_score(cells[2]) or 0
        l_val = _parse_int_score(cells[3]) or 0
        parsed_rows.append((player, w_val, l_val, cells))

    n_players = len(parsed_rows)
    if n_players < 2:
        return []

    # Map matrix columns strictly by position: the last n_players cells of each row.
    matrix: list[list[str]] = [
        [_strip_bold_italic(c) for c in row_cells[-n_players:]]
        for _, _, _, row_cells in parsed_rows
    ]

    totals_w = {str(i): parsed_rows[i][1] for i in range(n_players)}
    totals_l = {str(i): parsed_rows[i][2] for i in range(n_players)}
    played_w = {str(i): 0 for i in range(n_players)}
    played_l = {str(i): 0 for i in range(n_players)}

    for i in range(n_players):
        for j in range(i + 1, n_players):
            cell_ij = matrix[i][j]
            m = _PAIR_SCORE_RE.match(cell_ij)
            if m:
                g1, g2 = int(m.group(1)), int(m.group(2))
                if g1 > g2:
                    played_w[str(i)] += 1
                    played_l[str(j)] += 1
                elif g2 > g1:
                    played_w[str(j)] += 1
                    played_l[str(i)] += 1

    match_date = spec.round_dates.get("GROUP", spec.event_start_date)
    matches: list[dict[str, Any]] = []

    for i in range(n_players):
        p1 = parsed_rows[i][0]
        for j in range(i + 1, n_players):
            p2 = parsed_rows[j][0]
            cell_ij = matrix[i][j]
            cell_ji = matrix[j][i]
            if not cell_ij and not cell_ji:
                continue

            has_score_mismatch = False
            if _WO_TOKEN_RE.match(cell_ij) or _WO_TOKEN_RE.match(cell_ji):
                result_status = "WO"
                games_won_p1 = 0
                games_won_p2 = 0
                winner_side = _deduce_wo_winner_from_wl(
                    str(i), str(j), totals_w, totals_l, played_w, played_l
                )
            else:
                fwd_m = _PAIR_SCORE_RE.match(cell_ij)
                rev_m = _PAIR_SCORE_RE.match(cell_ji)
                if fwd_m:
                    games_won_p1 = int(fwd_m.group(1))
                    games_won_p2 = int(fwd_m.group(2))
                    if rev_m and (
                        int(rev_m.group(1)) != games_won_p2
                        or int(rev_m.group(2)) != games_won_p1
                    ):
                        has_score_mismatch = True
                elif rev_m:
                    games_won_p1 = int(rev_m.group(2))
                    games_won_p2 = int(rev_m.group(1))
                else:
                    diagnostics["unparsed_blocks"].append(
                        {
                            "kind": "universiade_group_score",
                            "group": group_label,
                            "pair": [p1.full_name, p2.full_name],
                            "raw": [cell_ij, cell_ji],
                        }
                    )
                    continue
                result_status = "PLAYED"
                winner_side = (
                    1
                    if games_won_p1 > games_won_p2
                    else 2
                    if games_won_p2 > games_won_p1
                    else None
                )
                if (
                    max(games_won_p1, games_won_p2) != 3
                    or min(games_won_p1, games_won_p2) >= 3
                ):
                    has_score_mismatch = True

            if has_score_mismatch:
                diagnostics["score_mismatches"] += 1

            _register_singles_player(players_registry, p1, gender)
            _register_singles_player(players_registry, p2, gender)

            rubber_id = (
                f"{spec.event_key}:{gender}:GROUP:{group_slug}:p{i + 1}_p{j + 1}"
            )
            matches.append(
                {
                    "rubber_id": rubber_id,
                    "tie_id": rubber_id,
                    "rubber_number": 1,
                    "is_team_rubber": False,
                    "discipline": "singles",
                    "gender": gender,
                    "round_code": "GROUP",
                    "round_label_raw": group_label,
                    "group_label": group_label,
                    "match_date_local": match_date,
                    "match_time_local": None,
                    "data_tier": "B",
                    "best_of": 5,
                    "result_status": result_status,
                    "winner_side": winner_side,
                    "games_won_p1": games_won_p1,
                    "games_won_p2": games_won_p2,
                    "games": [],
                    "has_score_mismatch": has_score_mismatch,
                    "p1_id": p1.player_id,
                    "p1_name": p1.full_name,
                    "p1_wiki_title": p1.wiki_title,
                    "p1_country_raw": p1.country_code_raw,
                    "p1_partner_id": None,
                    "p1_partner_name": None,
                    "p2_id": p2.player_id,
                    "p2_name": p2.full_name,
                    "p2_wiki_title": p2.wiki_title,
                    "p2_country_raw": p2.country_code_raw,
                    "p2_partner_id": None,
                    "p2_partner_name": None,
                }
            )

    return matches


def _ko_dedupe_rank(match: dict[str, Any]) -> tuple[int, int, str]:
    """Deterministic preference rank for overlapping KO matches (smaller wins).

    Prefers Tier A over Tier B, then section ``rubber_id`` (``:sec``) over
    ``:finals``, then lexicographical ``rubber_id`` so the kept ID is
    independent of template order on the page.
    """
    tier_rank = 0 if match["data_tier"] == "A" else 1
    rid = str(match["rubber_id"])
    if ":sec" in rid:
        slot_rank = 0
    elif ":finals" in rid:
        slot_rank = 1
    else:
        slot_rank = 2
    return (tier_rank, slot_rank, rid)


def _dedupe_overlapping_ko_matches(
    matches: list[dict[str, Any]],
    event_key: str,
    diagnostics: dict[str, Any],
) -> list[dict[str, Any]]:
    """Dedupe overlapping KO rounds (EC QF in Sections + Finals), preferring Tier A."""
    deduped: list[dict[str, Any]] = []
    ko_index: dict[tuple[str, str, str, tuple[str, str]], int] = {}

    for match in matches:
        if match["is_team_rubber"] or match["round_code"] == "GROUP":
            deduped.append(match)
            continue

        pair_key = (
            (match["p1_id"], match["p2_id"])
            if match["p1_id"] <= match["p2_id"]
            else (match["p2_id"], match["p1_id"])
        )
        dedupe_key = (event_key, match["gender"], match["round_code"], pair_key)
        existing_idx = ko_index.get(dedupe_key)
        if existing_idx is None:
            ko_index[dedupe_key] = len(deduped)
            deduped.append(match)
            continue

        existing = deduped[existing_idx]
        diagnostics["deduped_matches"] += 1
        if _ko_dedupe_rank(match) < _ko_dedupe_rank(existing):
            deduped[existing_idx] = match

    return deduped


_NON_PLAYER_REDIRECT_RE = re.compile(
    r"(?:"
    r"\bat\s+the\s+\d{4}\b"
    r"|\btable\s+tennis\s+at\b"
    r"|\b(?:summer|winter)\s+(?:olympics|paralympics|universiade)\b"
    r"|\b(?:asian|commonwealth|european|olympic)\s+games\b"
    r"|\bchampionships?\b"
    r"|\beurope\s+top\s+16\b"
    r"|\btischtennis-europameisterschaft\b"
    r"|\blist\s+of\b"
    r"|\bnational\b.*\bteam\b"
    r")",
    re.IGNORECASE,
)


def _is_non_player_redirect_target(title: str) -> bool:
    """Return True if a redirect target is an event/delegation page, not a bio."""
    return bool(_NON_PLAYER_REDIRECT_RE.search(title))


def parse_page_wikitext(
    spec: MultisportPageSpec,
    wikitext: str,
    *,
    redirect_map: Mapping[str, str] | None = None,
    disambiguation_titles: AbstractSet[str] | None = None,
) -> dict[str, Any]:
    """Parse one Wikipedia multisport results page into structured JSON payload."""
    norm_redirects: dict[str, str] = {}
    for raw_k, raw_v in (redirect_map or {}).items():
        k = _normalize_wiki_title(raw_k)
        v = _normalize_wiki_title(raw_v)
        if k and v and not _is_non_player_redirect_target(v):
            norm_redirects[k] = v
    norm_disambig: frozenset[str] = frozenset(
        _normalize_wiki_title(t)
        for t in (disambiguation_titles or set())
        if _normalize_wiki_title(t)
    )

    cleaned = _preclean_wikitext(wikitext)
    headings = _extract_headings(cleaned)
    is_team_page = spec.page_role in ("mt", "wt")

    diagnostics: dict[str, Any] = {
        "brackets_found": 0,
        "team_boxes_found": 0,
        "group_tables_found": 0,
        "matches_parsed": 0,
        "singles_parsed": 0,
        "doubles_parsed": 0,
        "byes_skipped": 0,
        "not_played_skipped": 0,
        "deduped_matches": 0,
        "unparsed_blocks": [],
        "score_mismatches": 0,
        "duplicate_pair_ties": [],
    }

    ties: list[dict[str, Any]] = []
    matches: list[dict[str, Any]] = []
    players_registry: dict[str, dict[str, Any]] = {}
    seen_tie_ids: set[str] = set()
    bracket_blocks: list[_BracketBlock] = []
    bracket_seq = 0

    for start, _, raw_tpl in _iter_top_level_templates(cleaned):
        h_stack = _heading_stack_at(headings, start)
        if _is_excluded_section(h_stack):
            continue
        tpl_name, positional, named = _parse_template(raw_tpl)
        low_name = tpl_name.lower()

        if low_name in _SKIPPED_BRACKETS:
            continue

        if low_name in _SUPPORTED_TEAMBOXES:
            gender = _resolve_gender(spec, h_stack)
            if gender is None:
                diagnostics["unparsed_blocks"].append(
                    {"kind": "teambox_unknown_gender", "headings": list(h_stack)}
                )
                continue
            diagnostics["team_boxes_found"] += 1
            tie_dict, rubbers = _parse_teambox(
                tpl_name,
                named,
                h_stack,
                spec,
                gender,
                norm_redirects,
                norm_disambig,
                players_registry,
                diagnostics,
                seen_tie_ids,
            )
            if tie_dict is not None:
                ties.append(tie_dict)
                matches.extend(rubbers)
            continue

        if low_name in _SUPPORTED_BRACKETS:
            if is_team_page:
                # Team pages have tie-overview brackets; rubbers live in teamboxes.
                continue
            gender = _resolve_gender(spec, h_stack)
            if gender is None:
                diagnostics["unparsed_blocks"].append(
                    {"kind": "bracket_unknown_gender", "headings": list(h_stack)}
                )
                continue
            bracket_seq += 1
            section_slug, is_section, is_prelim = _section_slug_from_headings(
                h_stack, bracket_seq
            )
            if _SUPPORTED_BRACKETS[low_name] == 2:
                # 2023 European Games First round 2TeamBracket inside Section N.
                is_prelim = True
                is_section = False
            bracket_blocks.append(
                _BracketBlock(
                    start=start,
                    template_name=tpl_name,
                    team_count=_SUPPORTED_BRACKETS[low_name],
                    headings=h_stack,
                    gender=gender,
                    params=named,
                    section_slug=section_slug,
                    is_section=is_section,
                    is_prelim=is_prelim,
                )
            )
            diagnostics["brackets_found"] += 1
            continue

        if not is_team_page and _is_wl_sports_table(tpl_name, positional, named):
            gender = _resolve_gender(spec, h_stack)
            if gender is None:
                diagnostics["unparsed_blocks"].append(
                    {"kind": "sports_table_unknown_gender", "headings": list(h_stack)}
                )
                continue
            diagnostics["group_tables_found"] += 1
            matches.extend(
                _parse_sports_table_group(
                    named,
                    h_stack,
                    spec,
                    gender,
                    norm_redirects,
                    norm_disambig,
                    players_registry,
                    diagnostics,
                )
            )

    # Count section brackets per gender so rounds-to-final is purely structural.
    section_counts: dict[str, int] = {}
    for blk in bracket_blocks:
        if blk.is_section:
            section_counts[blk.gender] = section_counts.get(blk.gender, 0) + 1

    for blk in bracket_blocks:
        matches.extend(
            _parse_bracket_block(
                blk,
                spec,
                section_counts.get(blk.gender, 0),
                norm_redirects,
                norm_disambig,
                players_registry,
                diagnostics,
            )
        )

    if not is_team_page:
        for start, _, table_text in _iter_wikitables(cleaned):
            h_stack = _heading_stack_at(headings, start)
            if _is_excluded_section(h_stack):
                continue
            if _is_cwg_match_table(table_text):
                gender = _resolve_gender(spec, h_stack)
                if gender is None:
                    diagnostics["unparsed_blocks"].append(
                        {"kind": "cwg_table_unknown_gender", "headings": list(h_stack)}
                    )
                    continue
                diagnostics["group_tables_found"] += 1
                matches.extend(
                    _parse_cwg_group_table(
                        table_text,
                        h_stack,
                        spec,
                        gender,
                        norm_redirects,
                        norm_disambig,
                        players_registry,
                        diagnostics,
                    )
                )
            elif _is_universiade_group_table(table_text):
                gender = _resolve_gender(spec, h_stack)
                if gender is None:
                    diagnostics["unparsed_blocks"].append(
                        {
                            "kind": "universiade_table_unknown_gender",
                            "headings": list(h_stack),
                        }
                    )
                    continue
                diagnostics["group_tables_found"] += 1
                matches.extend(
                    _parse_universiade_group_table(
                        table_text,
                        h_stack,
                        spec,
                        gender,
                        norm_redirects,
                        norm_disambig,
                        players_registry,
                        diagnostics,
                    )
                )

    matches = _dedupe_overlapping_ko_matches(matches, spec.event_key, diagnostics)

    singles_count = sum(1 for m in matches if m["discipline"] == "singles")
    doubles_count = sum(1 for m in matches if m["discipline"] == "doubles")
    diagnostics["matches_parsed"] = len(matches)
    diagnostics["singles_parsed"] = singles_count
    diagnostics["doubles_parsed"] = doubles_count

    return {
        "parser_version": PARSER_VERSION,
        "page_key": spec.page_key,
        "event_key": spec.event_key,
        "lang": spec.lang,
        "ties": ties,
        "matches": matches,
        "players": sorted(players_registry.values(), key=lambda p: p["player_id"]),
        "diagnostics": diagnostics,
    }
