"""Parser for ``tabletennis.media`` player profile pages."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from bs4 import BeautifulSoup

from tt_stats.china.parse_zhwiki import to_simplified

# Nationality adjective / country label -> IOC 3-letter code.
NATIONALITY_TO_IOC: dict[str, str] = {
    "china": "CHN",
    "chinese": "CHN",
    "hong kong": "HKG",
    "hong kong, china": "HKG",
    "hong konger": "HKG",
    "honk kong": "HKG",
    "macau": "MAC",
    "macau, china": "MAC",
    "macao": "MAC",
    "macao, china": "MAC",
    "macanese": "MAC",
    "chinese taipei": "TPE",
    "taiwan": "TPE",
    "taiwanese": "TPE",
    "japan": "JPN",
    "japanese": "JPN",
    "south korea": "KOR",
    "korea": "KOR",
    "korean": "KOR",
    "south korean": "KOR",
    "singapore": "SGP",
    "singaporean": "SGP",
    "germany": "GER",
    "german": "GER",
    "sweden": "SWE",
    "swedish": "SWE",
    "france": "FRA",
    "french": "FRA",
    "denmark": "DEN",
    "danish": "DEN",
    "brazil": "BRA",
    "brazilian": "BRA",
    "nigeria": "NGR",
    "nigerian": "NGR",
    "india": "IND",
    "indian": "IND",
    "egypt": "EGY",
    "egyptian": "EGY",
    "usa": "USA",
    "united states": "USA",
    "american": "USA",
    "slovenia": "SLO",
    "slovenian": "SLO",
    "slovakia": "SVK",
    "slovak": "SVK",
    "slovakian": "SVK",
    "portugal": "POR",
    "portuguese": "POR",
    "croatia": "CRO",
    "croatian": "CRO",
    "austria": "AUT",
    "austrian": "AUT",
    "england": "ENG",
    "english": "ENG",
    "great britain": "GBR",
    "british": "GBR",
    "poland": "POL",
    "polish": "POL",
    "belgium": "BEL",
    "belgian": "BEL",
    "romania": "ROU",
    "romanian": "ROU",
    "russia": "RUS",
    "russian": "RUS",
    "iran": "IRI",
    "iranian": "IRI",
    "kazakhstan": "KAZ",
    "kazakh": "KAZ",
    "australia": "AUS",
    "australian": "AUS",
    "malaysia": "MAS",
    "malaysian": "MAS",
    "thailand": "THA",
    "thai": "THA",
    "turkey": "TUR",
    "turkish": "TUR",
    "türkiye": "TUR",
    "north korea": "PRK",
    "north korean": "PRK",
}

_BORN_DMY_RE = re.compile(r"Born:\s*(\d{1,2})/(\d{1,2})/(\d{4})", re.I)
_BORN_ISO_RE = re.compile(r"Born:\s*(\d{4})-(\d{2})-(\d{2})", re.I)
_HEIGHT_RE = re.compile(r"Height:\s*(\d{3})\s*cm", re.I)
_NATIONALITY_RE = re.compile(
    r"Nationality:\s*([A-Za-z][A-Za-z ,.'/-]{1,40}?)"
    r"(?=\s+(?:Style|Best|Club|Height|Born|Equipment|Racket|NEWS|TABLE|$))",
    re.I,
)
_STYLE_RE = re.compile(
    r"Style:\s*([A-Za-z][A-Za-z ,/-]{2,60}?)"
    r"(?=\s+(?:Best|Club|Height|Born|Nationality|Equipment|Racket|NEWS|TABLE|$))",
    re.I,
)
_CHINESE_NAME_RE = re.compile(r"Chinese:\s*([\u4e00-\u9fff·]{2,8})")

# Explicit IOC 3-letter code allowlist so arbitrary 3-letter icon titles
# (e.g. "Win", "Cup", "Top") or 3-char CJK words are never misread as countries.
_VALID_IOC_CODES: frozenset[str] = frozenset(
    {
        *NATIONALITY_TO_IOC.values(),
        "ALG",
        "ARG",
        "AUT",
        "BLR",
        "CAN",
        "CHI",
        "COL",
        "CUB",
        "CZE",
        "ESP",
        "FIN",
        "GRE",
        "HUN",
        "INA",
        "IRL",
        "ISR",
        "ITA",
        "LUX",
        "MEX",
        "NED",
        "NOR",
        "NZL",
        "PER",
        "PHI",
        "PUR",
        "RSA",
        "SRB",
        "SUI",
        "SVK",
        "TUR",
        "UKR",
        "VIE",
    }
)
_ERROR_TITLE_RE = re.compile(
    r"\b(?:404|not found|error|access denied|forbidden|page cannot be found)\b",
    re.I,
)


def _map_single_nationality_to_ioc(cleaned: str) -> str | None:
    if cleaned in NATIONALITY_TO_IOC:
        return NATIONALITY_TO_IOC[cleaned]
    upper = cleaned.upper()
    if len(upper) == 3 and upper.isascii() and upper in _VALID_IOC_CODES:
        return upper
    return None


def map_nationality_to_ioc(raw: str | None) -> str | None:
    """Map a ``tabletennis.media`` nationality or flag label to an IOC 3-letter code.

    Handles slash-separated dual nationalities (e.g. ``Turkish/Chinese`` or
    ``Chinese/Slovak``) by preferring the non-``CHN`` ITTF association when
    present, matching how naturalized CTTSL players appear in WTT.
    """
    if not raw:
        return None
    cleaned = " ".join(raw.strip().lower().split())
    direct = _map_single_nationality_to_ioc(cleaned)
    if direct is not None:
        return direct
    if "/" in cleaned:
        codes = [
            code
            for part in cleaned.split("/")
            if (code := _map_single_nationality_to_ioc(part.strip())) is not None
        ]
        for code in codes:
            if code != "CHN":
                return code
        if codes:
            return codes[0]
    return None


def parse_ttmedia_player_profile(html_text: str, *, player_slug: str) -> dict[str, Any]:
    """Parse structured bio fields from one ``tabletennis.media`` player page."""
    soup = BeautifulSoup(html_text, "html.parser")
    content = soup.select_one(".entry-content")
    if content is None:
        raise ValueError(
            f"Missing .entry-content on tabletennis.media player page {player_slug!r}"
        )
    title_el = soup.select_one("h1.entry-title, h1")
    display_name = (
        " ".join(title_el.get_text(" ", strip=True).split()) if title_el else None
    )
    if display_name and _ERROR_TITLE_RE.search(display_name):
        raise ValueError(
            f"Error page title {display_name!r} for player profile {player_slug!r}"
        )
    text = " ".join(content.get_text(" ", strip=True).split())

    dob: str | None = None
    dmy = _BORN_DMY_RE.search(text)
    if dmy:
        day, month, year = int(dmy.group(1)), int(dmy.group(2)), int(dmy.group(3))
        if 1900 <= year <= 2100:
            try:
                dob = datetime(year, month, day).strftime("%Y-%m-%d")
            except ValueError:
                dob = None
    else:
        iso = _BORN_ISO_RE.search(text)
        if iso:
            year, month, day = int(iso.group(1)), int(iso.group(2)), int(iso.group(3))
            if 1900 <= year <= 2100:
                try:
                    dob = datetime(year, month, day).strftime("%Y-%m-%d")
                except ValueError:
                    dob = None

    height_cm: int | None = None
    hm = _HEIGHT_RE.search(text)
    if hm:
        val = int(hm.group(1))
        if 120 <= val <= 230:
            height_cm = val

    nationality_raw: str | None = None
    country_code: str | None = None
    nm = _NATIONALITY_RE.search(text)
    if nm:
        nationality_raw = nm.group(1).strip().rstrip(",.")
        country_code = map_nationality_to_ioc(nationality_raw)

    hand: str | None = None
    grip: str | None = None
    style: str | None = None
    sm = _STYLE_RE.search(text)
    if sm:
        style_raw = sm.group(1).strip().rstrip(",.")
        lower_style = style_raw.lower()
        if "left" in lower_style:
            hand = "Left"
        elif "right" in lower_style:
            hand = "Right"
        if "penhold" in lower_style:
            grip = "Penhold"
        elif "shakehand" in lower_style:
            grip = "Shakehand"
        if "defens" in lower_style or "chop" in lower_style:
            style = "Defender"
        elif "attack" in lower_style or "offens" in lower_style:
            style = "Attacker"

    zh_name: str | None = None
    zm = _CHINESE_NAME_RE.search(text)
    if zm:
        zh_name = to_simplified(zm.group(1).strip())

    has_structured_bio = any(
        val is not None
        for val in (zh_name, dob, height_cm, country_code, hand, grip, style)
    )
    if not has_structured_bio:
        raise ValueError(
            "No structured bio fields found on tabletennis.media player page "
            f"{player_slug!r}"
        )

    return {
        "upstream_source": "tabletennis_media",
        "parser_version": 1,
        "player_slug": player_slug,
        "player_name": display_name,
        "player_name_zh": zh_name,
        "dob": dob,
        "height_cm": height_cm,
        "nationality_raw": nationality_raw,
        "country_code": country_code,
        "hand": hand,
        "grip": grip,
        "style": style,
    }
