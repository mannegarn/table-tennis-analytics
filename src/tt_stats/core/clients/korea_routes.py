"""Route builders and strict validators for South Korea (KSOC + KTTP)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

KSOC_HOST = "result.sports.or.kr"
KTTP_HOST = "www.kttp.kr"

KSOC_BASE_URL = f"https://{KSOC_HOST}"
KSOC_TT_BASE = f"{KSOC_BASE_URL}/TT"
KSOC_INF201_URL = f"{KSOC_TT_BASE}/INF201.do"
KSOC_INF202_URL = f"{KSOC_TT_BASE}/INF202.do"
KSOC_DETAIL_CLASS_AJAX_URL = f"{KSOC_TT_BASE}/code/selectDetailClassCdListAjax.do"
KSOC_INF301_URL = f"{KSOC_TT_BASE}/INF301.do"
KSOC_INF302_URL = f"{KSOC_TT_BASE}/INF302.do"
KSOC_INF306_URL = f"{KSOC_TT_BASE}/INF306.do"
KSOC_CLASS_CD = "09"

KTTP_BASE_URL = f"https://{KTTP_HOST}"
KTTP_GET_COMPETITION_URL = f"{KTTP_BASE_URL}/bbs/get_competition.php"
KTTP_BOARD_URL = f"{KTTP_BASE_URL}/bbs/board.php"

MIN_KOREA_YEAR = 2021
MAX_KOREA_YEAR = 2100
KTTP_FIRST_YEAR = 2025
MAX_KTTP_INT_ID = 999_999_999

KSOC_SENIOR_SINGLES_DETAIL_CODES: frozenset[str] = frozenset(
    {"09A11", "09B11", "09311", "09611"}
)
KSOC_DETAIL_CODE_GENDER: dict[str, Literal["M", "F"]] = {
    "09A11": "M",
    "09311": "M",
    "09B11": "F",
    "09611": "F",
}

DEFAULT_KOREA_USER_AGENT = (
    "PingPongStats/1.0 (+https://github.com/mdannegarn/table-tennis-analytics)"
)

KsocGubun = Literal["T", "L"]
KsocPcntGbn = Literal["I", "T"]
KttpCompetitionType = Literal["L", "T"]
KttpGenderType = Literal[1, 2]
KoreaGender = Literal["M", "F"]

_TO_CD_RE = re.compile(r"^[A-Za-z0-9]{4,16}$", re.ASCII)
_KIND_CD_RE = re.compile(r"^[A-Za-z0-9]{1,8}$", re.ASCII)
_DETAIL_CLASS_CD_RE = re.compile(r"^[A-Za-z0-9]{3,16}$", re.ASCII)
_SLOT_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$", re.ASCII)
_KTTP_COMP_KEY_RE = re.compile(r"^([1-9][0-9]{0,8})-([LT])$", re.ASCII)

_KSOC_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

_KSOC_AJAX_HEADERS = {
    "accept": "application/json, text/javascript, */*; q=0.01",
    "accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "x-requested-with": "XMLHttpRequest",
}

_KTTP_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "connection": "close",
}

_KTTP_JSON_HEADERS = {
    "accept": "application/json, text/javascript, */*; q=0.01",
    "accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "connection": "close",
    "referer": f"{KTTP_BOARD_URL}?bo_table=cp_result",
}


def validate_korea_year(year: int, *, name: str = "year") -> int:
    """Validate a 4-digit calendar year for Korea competitions (rejecting bools)."""
    if (
        isinstance(year, bool)
        or not isinstance(year, int)
        or not (MIN_KOREA_YEAR <= year <= MAX_KOREA_YEAR)
    ):
        raise ValueError(f"Invalid Korea {name}: {year!r}")
    return year


def validate_ksoc_to_cd(value: str) -> str:
    """Validate a KSOC tournament code (e.g. ``'202514180'``)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid KSOC to_cd: {value!r}")
    cleaned = value.strip()
    if _TO_CD_RE.fullmatch(cleaned) is None:
        raise ValueError(f"Invalid KSOC to_cd: {value!r}")
    return cleaned


def validate_ksoc_kind_cd(value: str) -> str:
    """Validate a KSOC ``kindCd`` token (e.g. ``'A'``, ``'B'``, ``'3'``, ``'6'``)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid KSOC kind_cd: {value!r}")
    cleaned = value.strip()
    if _KIND_CD_RE.fullmatch(cleaned) is None:
        raise ValueError(f"Invalid KSOC kind_cd: {value!r}")
    return cleaned


def validate_ksoc_detail_class_cd(value: str) -> str:
    """Validate a KSOC ``detailClassCd`` token (e.g. ``'09A11'``)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid KSOC detail_class_cd: {value!r}")
    cleaned = value.strip()
    if _DETAIL_CLASS_CD_RE.fullmatch(cleaned) is None:
        raise ValueError(f"Invalid KSOC detail_class_cd: {value!r}")
    return cleaned


def validate_ksoc_gubun(value: str) -> KsocGubun:
    """Validate KSOC match format flag (``'T'`` knockout or ``'L'`` league)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid KSOC gubun: {value!r}")
    cleaned = value.strip().upper()
    if cleaned == "T":
        return "T"
    if cleaned == "L":
        return "L"
    raise ValueError(f"Invalid KSOC gubun (expected 'T' or 'L'): {value!r}")


def validate_ksoc_pcnt_gbn(value: str) -> KsocPcntGbn:
    """Validate KSOC participant count flag (``'I'`` individual or ``'T'`` team)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid KSOC pcnt_gbn: {value!r}")
    cleaned = value.strip().upper()
    if cleaned == "I":
        return "I"
    if cleaned == "T":
        return "T"
    raise ValueError(f"Invalid KSOC pcnt_gbn (expected 'I' or 'T'): {value!r}")


def validate_ksoc_slot_token(value: str, *, name: str = "slot_token") -> str:
    """Validate a KSOC ``rhCd`` / ``nslRound`` / ``groupCd`` / ``gameCd`` token."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid KSOC {name}: {value!r}")
    cleaned = value.strip()
    if _SLOT_TOKEN_RE.fullmatch(cleaned) is None:
        raise ValueError(f"Invalid KSOC {name}: {value!r}")
    return cleaned


def validate_kttp_positive_id(value: int, *, name: str = "id") -> int:
    """Validate a positive 32-bit-safe KTTP integer ID (rejecting bools)."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not (1 <= value <= MAX_KTTP_INT_ID)
    ):
        raise ValueError(f"Invalid KTTP {name}: {value!r}")
    return value


def validate_kttp_competition_type(value: str) -> KttpCompetitionType:
    """Validate KTTP competition type (``'L'`` league or ``'T'`` tournament)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid KTTP competition_type: {value!r}")
    cleaned = value.strip().upper()
    if cleaned == "L":
        return "L"
    if cleaned == "T":
        return "T"
    raise ValueError(f"Invalid KTTP competition_type (expected 'L' or 'T'): {value!r}")


def validate_kttp_gender_type(value: int) -> KttpGenderType:
    """Validate KTTP ``gender_type`` query param (``1`` Men, ``2`` Women)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Invalid KTTP gender_type (expected 1 or 2): {value!r}")
    if value == 1:
        return 1
    if value == 2:
        return 2
    raise ValueError(f"Invalid KTTP gender_type (expected 1 or 2): {value!r}")


def validate_korea_gender(value: str) -> KoreaGender:
    """Validate canonical gender code (``'M'`` or ``'F'``)."""
    if value == "M":
        return "M"
    if value == "F":
        return "F"
    raise ValueError(f"Invalid Korea gender (expected 'M' or 'F'): {value!r}")


def format_kttp_competition_key(
    competition_num: int,
    competition_type: str,
) -> str:
    """Format a pipe-free KTTP ``competition_key`` like ``'23-T'`` or ``'16-L'``."""
    num = validate_kttp_positive_id(competition_num, name="competition_num")
    ctype = validate_kttp_competition_type(competition_type)
    return f"{num}-{ctype}"


def parse_kttp_competition_key(key: str) -> tuple[int, KttpCompetitionType]:
    """Parse ``'23-T'`` into ``(23, 'T')``, rejecting pipe-delimited keys."""
    if not isinstance(key, str):
        raise ValueError(f"Invalid KTTP competition_key: {key!r}")
    cleaned = key.strip()
    match = _KTTP_COMP_KEY_RE.fullmatch(cleaned)
    if match is None:
        raise ValueError(
            f"Invalid KTTP competition_key (expected '<num>-<L|T>'): {key!r}"
        )
    num = validate_kttp_positive_id(int(match.group(1)), name="competition_num")
    ctype = validate_kttp_competition_type(match.group(2))
    return (num, ctype)


def _validate_user_agent(user_agent: str) -> str:
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return user_agent


def _build_ksoc_headers(
    user_agent: str,
    *,
    referer: str | None = None,
    ajax: bool = False,
) -> dict[str, str]:
    ua = _validate_user_agent(user_agent)
    base = _KSOC_AJAX_HEADERS if ajax else _KSOC_HTML_HEADERS
    headers = {**base, "user-agent": ua}
    if referer is not None:
        headers["referer"] = referer
    return headers


def _build_kttp_headers(
    user_agent: str,
    *,
    is_json: bool = False,
    referer: str | None = None,
) -> dict[str, str]:
    ua = _validate_user_agent(user_agent)
    base = _KTTP_JSON_HEADERS if is_json else _KTTP_HTML_HEADERS
    headers = {**base, "user-agent": ua}
    if referer is not None:
        headers["referer"] = referer
    return headers


# --- KSOC routes ------------------------------------------------------------


def get_ksoc_tournaments_init_route(
    *,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /TT/INF201.do`` to initialize the KSOC session and page 1."""
    return {
        "method": "GET",
        "url": KSOC_INF201_URL,
        "headers": _build_ksoc_headers(user_agent),
    }


def get_ksoc_tournaments_page_route(
    page_index: int,
    *,
    search_vo: Mapping[str, str] | None = None,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``POST /TT/INF201.do`` for tournament list page ``page_index``."""
    if (
        isinstance(page_index, bool)
        or not isinstance(page_index, int)
        or page_index < 1
    ):
        raise ValueError(f"Invalid KSOC page_index: {page_index!r}")
    data: dict[str, str] = {
        "classCd": KSOC_CLASS_CD,
        "toCd": "",
        "gubun": "",
        "pageIndex": str(page_index),
        "searchKeyword": "",
        "searchAppYn": "",
        "searchStartDt": "",
        "searchEndDt": "",
        "searchEventNm": "",
        "searchPlaceNm": "",
    }
    if search_vo:
        data.update(search_vo)
        data["classCd"] = KSOC_CLASS_CD
        data["pageIndex"] = str(page_index)
    return {
        "method": "POST",
        "url": KSOC_INF201_URL,
        "data": data,
        "headers": _build_ksoc_headers(user_agent, referer=KSOC_INF201_URL),
    }


def get_ksoc_event_info_route(
    to_cd: str,
    *,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``POST /TT/INF202.do`` for one tournament's divisions overview."""
    validated_to = validate_ksoc_to_cd(to_cd)
    return {
        "method": "POST",
        "url": KSOC_INF202_URL,
        "data": {
            "classCd": KSOC_CLASS_CD,
            "toCd": validated_to,
        },
        "headers": _build_ksoc_headers(user_agent, referer=KSOC_INF201_URL),
    }


def get_ksoc_detail_class_ajax_route(
    to_cd: str,
    kind_cd: str,
    *,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build JSON ``POST /TT/code/selectDetailClassCdListAjax.do``."""
    validated_to = validate_ksoc_to_cd(to_cd)
    validated_kind = validate_ksoc_kind_cd(kind_cd)
    return {
        "method": "POST",
        "url": KSOC_DETAIL_CLASS_AJAX_URL,
        "json": {
            "classCd": KSOC_CLASS_CD,
            "toCd": validated_to,
            "kindCd": validated_kind,
        },
        "headers": _build_ksoc_headers(
            user_agent,
            referer=KSOC_INF202_URL,
            ajax=True,
        ),
    }


def get_ksoc_schedule_route(
    to_cd: str,
    kind_cd: str,
    detail_class_cd: str,
    *,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``POST /TT/INF301.do`` for one division's match list."""
    validated_to = validate_ksoc_to_cd(to_cd)
    validated_kind = validate_ksoc_kind_cd(kind_cd)
    validated_detail = validate_ksoc_detail_class_cd(detail_class_cd)
    return {
        "method": "POST",
        "url": KSOC_INF301_URL,
        "data": {
            "classCd": KSOC_CLASS_CD,
            "toCd": validated_to,
            "kindCd": validated_kind,
            "detailClassCd": validated_detail,
            "searchKindCd": validated_kind,
            "searchDetailClassCd": validated_detail,
        },
        "headers": _build_ksoc_headers(user_agent, referer=KSOC_INF202_URL),
    }


def get_ksoc_match_detail_route(
    *,
    to_cd: str,
    kind_cd: str,
    detail_class_cd: str,
    gubun: KsocGubun,
    pcnt_gbn: KsocPcntGbn = "I",
    rh_cd: str | None = None,
    nsl_round: str | None = None,
    group_cd: str | None = None,
    game_cd: str | None = None,
    search_vo: Mapping[str, str] | None = None,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``POST /TT/INF306.do`` carrying all ``SearchVO`` inputs and Referer."""
    validated_to = validate_ksoc_to_cd(to_cd)
    validated_kind = validate_ksoc_kind_cd(kind_cd)
    validated_detail = validate_ksoc_detail_class_cd(detail_class_cd)
    validated_gubun = validate_ksoc_gubun(gubun)
    validated_pcnt = validate_ksoc_pcnt_gbn(pcnt_gbn)

    data: dict[str, str] = {
        "classCd": KSOC_CLASS_CD,
        "toCd": validated_to,
        "kindCd": validated_kind,
        "detailClassCd": validated_detail,
        "rhCd": "",
        "nslRound": "",
        "groupCd": "",
        "gameCd": "",
        "gubun": validated_gubun,
        "pcntGbn": validated_pcnt,
        "searchApprovalGb": "",
        "searchEventNmGb": "",
        "searchEntryGb": "",
        "searchEventNm": "",
        "searchStartDt": "",
        "searchEndDt": "",
        "searchPlaceNm": "",
        "pageIndex": "1",
        "searchKeyword": "",
        "searchAppYn": "",
    }
    if search_vo:
        for k, v in search_vo.items():
            if isinstance(k, str) and isinstance(v, str):
                data[k] = v

    data["classCd"] = KSOC_CLASS_CD
    data["toCd"] = validated_to
    data["kindCd"] = validated_kind
    data["detailClassCd"] = validated_detail
    data["gubun"] = validated_gubun
    data["pcntGbn"] = validated_pcnt

    if validated_gubun == "T":
        if not rh_cd:
            raise ValueError("KSOC gubun='T' match detail requires rh_cd")
        data["rhCd"] = validate_ksoc_slot_token(rh_cd, name="rh_cd")
        data["nslRound"] = ""
        data["groupCd"] = ""
        data["gameCd"] = ""
    else:
        if not nsl_round or not group_cd or not game_cd:
            raise ValueError(
                "KSOC gubun='L' match detail requires nsl_round, group_cd, game_cd"
            )
        data["rhCd"] = ""
        data["nslRound"] = validate_ksoc_slot_token(nsl_round, name="nsl_round")
        data["groupCd"] = validate_ksoc_slot_token(group_cd, name="group_cd")
        data["gameCd"] = validate_ksoc_slot_token(game_cd, name="game_cd")

    return {
        "method": "POST",
        "url": KSOC_INF306_URL,
        "data": data,
        "headers": _build_ksoc_headers(user_agent, referer=KSOC_INF301_URL),
    }


def get_ksoc_roster_route(
    to_cd: str,
    *,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``POST /TT/INF302.do`` with empty division filters (full roster)."""
    validated_to = validate_ksoc_to_cd(to_cd)
    return {
        "method": "POST",
        "url": KSOC_INF302_URL,
        "data": {
            "classCd": KSOC_CLASS_CD,
            "toCd": validated_to,
            "searchKindCd": "",
            "searchDetailClassCd": "",
        },
        "headers": _build_ksoc_headers(user_agent, referer=KSOC_INF202_URL),
    }


# --- KTTP routes ------------------------------------------------------------


def get_kttp_competitions_route(
    competition_year: int,
    *,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /bbs/get_competition.php?competition_year=<YYYY>``."""
    year = validate_korea_year(competition_year, name="competition_year")
    return {
        "method": "GET",
        "url": KTTP_GET_COMPETITION_URL,
        "params": {"competition_year": str(year)},
        "headers": _build_kttp_headers(user_agent, is_json=True),
    }


def get_kttp_results_page_route(
    *,
    competition_year: int,
    competition_num: int,
    competition_type: KttpCompetitionType,
    page: int = 1,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /bbs/board.php?bo_table=cp_result&...`` filtered to one comp."""
    year = validate_korea_year(competition_year, name="competition_year")
    num = validate_kttp_positive_id(competition_num, name="competition_num")
    ctype = validate_kttp_competition_type(competition_type)
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ValueError(f"Invalid KTTP cp_result page: {page!r}")
    return {
        "method": "GET",
        "url": KTTP_BOARD_URL,
        "params": {
            "bo_table": "cp_result",
            "competition_year": str(year),
            "competition_id": f"{num}|{ctype}",
            "hid_competition_id": str(num),
            "hid_competition_type": ctype,
            "page": str(page),
        },
        "headers": _build_kttp_headers(user_agent),
    }


def get_kttp_teams_route(
    *,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /bbs/board.php?bo_table=team``."""
    return {
        "method": "GET",
        "url": KTTP_BOARD_URL,
        "params": {"bo_table": "team"},
        "headers": _build_kttp_headers(user_agent),
    }


def get_kttp_team_roster_route(
    *,
    gender_type: KttpGenderType,
    team_id: int,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /bbs/board.php?bo_table=player&gender_type=<1|2>&teamid=<id>``."""
    gtype = validate_kttp_gender_type(gender_type)
    tid = validate_kttp_positive_id(team_id, name="team_id")
    return {
        "method": "GET",
        "url": KTTP_BOARD_URL,
        "params": {
            "bo_table": "player",
            "gender_type": str(gtype),
            "teamid": str(tid),
        },
        "headers": _build_kttp_headers(user_agent),
    }


def get_kttp_player_detail_route(
    *,
    team_id: int,
    wr_id: int,
    user_agent: str = DEFAULT_KOREA_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /bbs/board.php?bo_table=player&teamid=<id>&wr_id=<wr_id>``."""
    tid = validate_kttp_positive_id(team_id, name="team_id")
    pid = validate_kttp_positive_id(wr_id, name="wr_id")
    return {
        "method": "GET",
        "url": KTTP_BOARD_URL,
        "params": {
            "bo_table": "player",
            "teamid": str(tid),
            "wr_id": str(pid),
        },
        "headers": _build_kttp_headers(user_agent),
    }
