"""Read-only API smoke test for all 20 PingPongStats sources plus YouTube.

Designed to run on a fresh machine or cloud VPS without PostgreSQL or a local
``.env`` file. Makes 68 polite read-only checks across every scraped host:

* WTT (5 checks across all 4 Azure Frontdoor hosts): calendar (current year),
  match entries, matchcentre details, archived minimal match list fallback,
  and TTU Connect player details.
* TTBL: Bundesliga schedule HTML (``__NEXT_DATA__``), match detail, and player
  ``_next/data`` profile.
* TTBL Damen: ``dttb.click-tt.de`` home page, ``groupPage?displayTyp=gesamt``
  schedule, and ``groupMeetingReport`` match report.
* T.League: schedule HTML, match detail HTML, and players roster HTML.
* ETTU: Stupa OTT ``get_events``, ``get_events_categories``, and ``matches``.
* PL Superliga: ``pzts.pl`` league index HTML, league schedule HTML, and match
  protocol HTML.
* MLTT: ``web.mltt.com`` ``/api/seasons``, ``/api/schedules/{id}/matches``, and
  ``/api/results``.
* JTTA (All-Japan Championships): ``japantabletennis.com/AJ/`` archive index,
  edition index, and ``show.cgi`` Final match sheet.
* UK (British Clubs League Premier & English Senior National Championships):
  ``british.ttleagues.com`` TTLeagues API competitions and match card, plus
  licensed-results-api English Nationals match card.
* China (6 checks across all 5 hosts): ``zh.wikipedia.org`` MediaWiki Parse API
  (15th National Games), ``tabletennis.media`` tournament and player profile
  pages, ``takkyu-topic.com`` Women's CTTSL HTML, ``www.xaviru.com`` Women's
  CTTSL HTML, and ``eleventabletennis.com`` 2026 All-China HTML.
* Sweden (Pingisligan & Bordtennis-SM): ``ttstat.se`` season schedule HTML,
  ``ttstat.se`` player profile HTML, and SBTF Stupa OTT ``get_events``.
* ITTF Results (Continental & Regional Championships, Cups & Multi-Sport
  Games): ``results.ittf.com`` year index, ``champ.json``, and day matches
  JSON.
* UTT (India Ultimate Table Tennis): ``ultimatetabletennis.in``
  ``/api/seasons``, ``/api/fixtures``, and ``/api/utt/match-center``.
* Ukraine (Ukrainian Super League, Championships & Cup): ``ua-tabletennis.com``
  ``/sitemap/tournaments.xml``, ``/en/api/tournaments/{slug}``, and
  ``/en/api/players/{slug}/overview``.
* Russia (PLNT Premier & Super League and FNTR Senior National Events):
  ``plnt.ttfr.ru`` ``/api/v2/calendar/filters``, ``/api/results/get``, and
  ``ttfr.ru`` ``/api/fntr/player/{id}``.
* Korea (KSOC National Events and KTTP Pro Table Tennis League):
  ``result.sports.or.kr`` ``/TT/INF201.do``, ``/TT/INF302.do`` (with session
  cookies), and ``www.kttp.kr`` ``/bbs/get_competition.php`` plus athlete
  profile DOB-presence check.
* Spain (RFETM Superdivisión Masculina & Femenina): ``resultados.rfetm.es``
  root ``/`` current-season redirect, ``/{season}/`` landing page, and
  ``view.php`` Superdivisión jornada match sheet.
* Multi-Sport & Euro Majors (Wikipedia MediaWiki API): ``en.wikipedia.org``
  ``action=parse``, ``de.wikipedia.org`` ``action=parse``, and
  ``en.wikipedia.org`` ``action=query`` title/redirect resolution.
* Germany DM (DTTB MKTT archive): ``www.tischtennis.de`` ``/fileadmin/mktt/``
  ``index.php``, ``getSubdir.php``, and ``turnierinfo.xml``.
* USA (US Nationals & US Open on Omnipong): ``www.omnipong.com``
  ``T-tourney.asp`` index, ``t=103`` summary, and ``t=100`` roster.
* YouTube (event-sponsors video lookup): ``yt-dlp`` flat search, ``yt-dlp``
  ``<=720p`` stream URL resolution, and a 1 KiB HTTP range fetch from the
  resolved stream host.

Prints a pass/fail table to stdout, saves a copy under ``vm_tests/output/``,
and exits non-zero if any check fails.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import socket
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yt_dlp

from tt_stats.china.parse_eleven import parse_eleven_event
from tt_stats.china.parse_takkyu_topic import parse_takkyu_topic_cttsl
from tt_stats.china.parse_ttmedia import parse_ttmedia_event
from tt_stats.china.parse_ttmedia_player import parse_ttmedia_player_profile
from tt_stats.china.parse_xaviru import parse_xaviru_cttsl
from tt_stats.china.parse_zhwiki import parse_zhwiki_national_games
from tt_stats.core.clients.china_api import ChinaClient
from tt_stats.core.clients.china_routes import (
    ELEVEN_BASE_URL,
    TAKKYU_TOPIC_BASE_URL,
    TTMEDIA_BASE_URL,
    XAVIRU_BASE_URL,
    ZHWIKI_API_URL,
)
from tt_stats.core.clients.ettu_api import (
    ETTU_EVENT_STATUS_COMPLETED,
    EttuClient,
    classify_ettu_competition,
)
from tt_stats.core.clients.ettu_routes import ETTU_EVENTS_URL
from tt_stats.core.clients.germany_dm_api import GermanyDmClient
from tt_stats.core.clients.germany_dm_routes import GERMANY_DM_HOST
from tt_stats.core.clients.http import (
    ApiError,
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
)
from tt_stats.core.clients.jtta_api import JttaClient
from tt_stats.core.clients.jtta_routes import JTTA_ARCHIVE_INDEX_URL
from tt_stats.core.clients.mltt_api import MlttClient, parse_mltt_season_number
from tt_stats.core.clients.mltt_routes import MLTT_SEASONS_URL, validate_mltt_uuid
from tt_stats.core.clients.multisport_api import MultisportClient
from tt_stats.core.clients.multisport_routes import MULTISPORT_HOSTS
from tt_stats.core.clients.pl_superliga_api import PlSuperligaClient
from tt_stats.core.clients.pl_superliga_routes import PL_SUPERLIGA_INDEX_URL
from tt_stats.core.clients.results_ittf_api import ResultsIttfClient
from tt_stats.core.clients.results_ittf_routes import RESULTS_ITTF_BASE_URL
from tt_stats.core.clients.russia_api import (
    RussiaClient,
    parse_plnt_season_span,
)
from tt_stats.core.clients.russia_routes import (
    FNTR_BASE_URL,
    PLNT_BASE_URL,
    validate_russia_positive_id,
)
from tt_stats.core.clients.spain_api import SpainClient
from tt_stats.core.clients.spain_routes import SPAIN_HOST
from tt_stats.core.clients.sweden_api import (
    SwedenClient,
    classify_sbtf_sm_event,
)
from tt_stats.core.clients.sweden_routes import (
    SBTF_EVENTS_URL,
    TTSTAT_BASE_URL,
)
from tt_stats.core.clients.tleague_api import TleagueClient, parse_tleague_seasons
from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.core.clients.ttbl_damen_api import (
    TtblDamenClient,
    parse_dttb_championships,
)
from tt_stats.core.clients.ttbl_damen_clicktt_parser import (
    parse_clicktt_group_page,
    parse_clicktt_meeting_report,
)
from tt_stats.core.clients.ttbl_damen_routes import (
    CLICK_TT_BASE_URL,
    clicktt_championship_name,
)
from tt_stats.core.clients.uk_api import (
    UkClient,
    UkNationalsClient,
    parse_uk_premier_competition,
)
from tt_stats.core.clients.uk_routes import (
    UK_API_BASE_URL,
    UK_NATIONALS_HOST,
)
from tt_stats.core.clients.ukraine_api import (
    UkraineClient,
    classify_ukraine_tournament,
    extract_ukraine_ittf_id,
    is_candidate_tournament_slug,
    parse_sitemap_slugs,
)
from tt_stats.core.clients.ukraine_routes import (
    UKRAINE_BASE_URL,
    get_ukraine_tournaments_sitemap_route,
    validate_ukraine_slug,
)
from tt_stats.core.clients.usa_api import UsaClient
from tt_stats.core.clients.usa_routes import USA_HOST
from tt_stats.core.clients.utt_api import UttClient, parse_utt_season_title
from tt_stats.core.clients.utt_routes import UTT_SEASONS_URL, validate_utt_slug
from tt_stats.core.clients.wtt_api import WttClient
from tt_stats.core.clients.wtt_routes import (
    WTT_CALENDAR_URL,
    WTT_MATCH_DETAILS_URL_PREFIX,
    WTT_MATCH_ENTRIES_MINIMAL_URL_PREFIX,
    WTT_MATCH_ENTRIES_URL,
    WTT_PLAYER_DETAILS_URL,
)
from tt_stats.core.config import Settings, project_root
from tt_stats.event_sponsors.video_identify import DEFAULT_FORMAT_SELECTOR
from tt_stats.germany_dm.parse import (
    parse_archive_index as parse_germany_dm_archive_index,
)
from tt_stats.germany_dm.parse import (
    parse_subdir_response as parse_germany_dm_subdir,
)
from tt_stats.germany_dm.parse import (
    parse_turnierinfo_xml as parse_germany_dm_turnierinfo,
)
from tt_stats.jtta.parse import (
    parse_archive_index,
    parse_edition_index,
    parse_matches_page,
)
from tt_stats.pl_superliga.parse import (
    parse_index_page,
    parse_league_page,
    parse_match_page,
)
from tt_stats.spain.parse import (
    parse_jornada_page,
    parse_season_dropdown,
    parse_season_landing_divisions,
)
from tt_stats.sweden.parse_ttstat import (
    parse_ttstat_player_html,
    parse_ttstat_season_page_html,
)
from tt_stats.tleague.parse import parse_schedule_html
from tt_stats.usa.parse import (
    parse_listing_years as parse_usa_listing_years,
)
from tt_stats.usa.parse import (
    parse_roster_page as parse_usa_roster_page,
)
from tt_stats.usa.parse import (
    parse_summary_page as parse_usa_summary_page,
)

_WTT_CALENDAR_HOST = urlparse(WTT_CALENDAR_URL).hostname or "wtt-calendar"
_WTT_MATCH_ENTRIES_HOST = urlparse(WTT_MATCH_ENTRIES_URL).hostname or "wtt-liveevents"
_WTT_MATCH_DETAILS_HOST = (
    urlparse(WTT_MATCH_DETAILS_URL_PREFIX).hostname or "wtt-web-frontdoor"
)
_WTT_MATCH_ENTRIES_MINIMAL_HOST = (
    urlparse(WTT_MATCH_ENTRIES_MINIMAL_URL_PREFIX).hostname
    or "wtt-web-frontdoor-withoutcache"
)
_WTT_PLAYER_HOST = urlparse(WTT_PLAYER_DETAILS_URL).hostname or "wtt-ttu-connect"
_CLICK_TT_HOST = urlparse(CLICK_TT_BASE_URL).hostname or "dttb.click-tt.de"
_ETTU_HOST = urlparse(ETTU_EVENTS_URL).hostname or "api-eu.stupaevents.com"
_PL_SUPERLIGA_HOST = urlparse(PL_SUPERLIGA_INDEX_URL).hostname or "www.pzts.pl"
_MLTT_HOST = urlparse(MLTT_SEASONS_URL).hostname or "web.mltt.com"
_JTTA_HOST = urlparse(JTTA_ARCHIVE_INDEX_URL).hostname or "www.japantabletennis.com"
_UK_HOST = urlparse(UK_API_BASE_URL).hostname or "ttleagues-api"
_UK_NATIONALS_HOST = UK_NATIONALS_HOST
_CHINA_ZHWIKI_HOST = urlparse(ZHWIKI_API_URL).hostname or "zh.wikipedia.org"
_CHINA_TTMEDIA_HOST = urlparse(TTMEDIA_BASE_URL).hostname or "tabletennis.media"
_CHINA_TAKKYU_TOPIC_HOST = (
    urlparse(TAKKYU_TOPIC_BASE_URL).hostname or "takkyu-topic.com"
)
_CHINA_XAVIRU_HOST = urlparse(XAVIRU_BASE_URL).hostname or "www.xaviru.com"
_CHINA_ELEVEN_HOST = urlparse(ELEVEN_BASE_URL).hostname or "eleventabletennis.com"
_SWEDEN_TTSTAT_HOST = urlparse(TTSTAT_BASE_URL).hostname or "www.ttstat.se"
_SWEDEN_SBTF_HOST = urlparse(SBTF_EVENTS_URL).hostname or "api-eu.stupaevents.com"
_RESULTS_ITTF_HOST = urlparse(RESULTS_ITTF_BASE_URL).hostname or "results.ittf.com"
_UTT_HOST = urlparse(UTT_SEASONS_URL).hostname or "ultimatetabletennis.in"
_UKRAINE_HOST = urlparse(UKRAINE_BASE_URL).hostname or "www.ua-tabletennis.com"
_RUSSIA_PLNT_HOST = urlparse(PLNT_BASE_URL).hostname or "plnt.ttfr.ru"
_RUSSIA_FNTR_HOST = urlparse(FNTR_BASE_URL).hostname or "ttfr.ru"
_KOREA_KSOC_BASE_URL = "https://result.sports.or.kr/TT"
_KOREA_KTTP_BASE_URL = "https://www.kttp.kr/bbs"
_KOREA_KSOC_HOST = urlparse(_KOREA_KSOC_BASE_URL).hostname or "result.sports.or.kr"
_KOREA_KTTP_HOST = urlparse(_KOREA_KTTP_BASE_URL).hostname or "www.kttp.kr"
_SPAIN_HOST = SPAIN_HOST
_MULTISPORT_EN_HOST = MULTISPORT_HOSTS["en"]
_MULTISPORT_DE_HOST = MULTISPORT_HOSTS["de"]
_YOUTUBE_HOST = "www.youtube.com"
_KOREA_SMOKE_USER_AGENT = (
    "PingPongStats/1.0 (+https://github.com/mdannegarn/table-tennis-analytics)"
)
_KSOC_TO_CD_RE = re.compile(r"""fn[A-Za-z0-9_]*\([^)]*?['"](20\d{7})['"]""")
_KSOC_ATHLETE_ID_RE = re.compile(r"""fnViewHistory\(\s*['"](\d{8,16})['"]\s*\)""")
_KTTP_DOB_ROW_RE = re.compile(r"생년월일.*?\b\d{4}[-.]\d{2}[-.]\d{2}\b", re.DOTALL)

# Verified fallback IDs used only if dynamic extraction from an earlier step
# fails or yields no usable ID.
FALLBACK_WTT_EVENT_ID = 3256  # WTT Star Contender Muscat 2026
FALLBACK_WTT_DOCUMENT_CODE = "TTEMSINGLES-----------8FNL000100----------"
FALLBACK_WTT_PLAYER_ID = 100271334

FALLBACK_TTBL_MATCH_ID = "008c09e9-a01d-46ee-a2d5-1ff881fd62aa"
FALLBACK_TTBL_PLAYER_ID = "a37d0eee-533a-49b0-8f2f-fffe679320fa"

FALLBACK_DAMEN_SEASON = "2026-2027"
FALLBACK_DAMEN_COMP_TYPE = "ligen"
FALLBACK_DAMEN_CHAMPIONSHIP = clicktt_championship_name(
    FALLBACK_DAMEN_SEASON, FALLBACK_DAMEN_COMP_TYPE
)
FALLBACK_DAMEN_GROUP_ID = "518223"
FALLBACK_DAMEN_MEETING_ID = "16050605"

FALLBACK_TLEAGUE_TIE_ID = "1278"

FALLBACK_ETTU_EVENT_ID = 70  # 2025 CCB EUROPE TOP 16
FALLBACK_ETTU_CATEGORY_ID = 295  # Men's Singles in event 70

FALLBACK_PL_SUPERLIGA_LEAGUE_ID = 73  # 2025-2026 LOTTO Superliga Men
FALLBACK_PL_SUPERLIGA_MATCH_ID = 7331  # Verified played 2025-2026 tie

FALLBACK_MLTT_SCHEDULE_ID = (
    "c54b8ec5-aac1-4d61-a7ec-a66dbc0a9572"  # Season 3 Championship
)
FALLBACK_MLTT_MATCH_ID = (
    "42551701-d229-4ec2-bfff-5da5b8db499d"  # Princeton vs Chicago (2026-04-19)
)
FALLBACK_MLTT_TEAM1_ID = "f534c2f7-3843-49e3-8ac0-bd376e8bc453"
FALLBACK_MLTT_TEAM2_ID = "dbbec1ed-2aa1-446e-816a-04a569ce9970"

FALLBACK_JTTA_FISCAL_YEAR = 2025  # All-Japan Championships Jan 2026
FALLBACK_JTTA_MATCH_ID = "1901"  # Men's Singles Final (MS1901)

FALLBACK_UK_DIVISION_ID = 8606  # Senior British Clubs League Premier 2025/26
FALLBACK_UK_MATCH_ID = 892922  # Verified finished Senior Premier tie (2026-04-12)
FALLBACK_UK_NATIONALS_EVENT_ID = 6014  # English Senior National Championships 2026
FALLBACK_UK_NATIONALS_DOCUMENT_CODE = (
    "TTEMSINGLES-----------FNL-000100----------"  # 2026 Men's Singles Final
)

FALLBACK_CHINA_ZHWIKI_TITLE = "中华人民共和国第十五届运动会乒乓球比赛 (成年组)"
FALLBACK_CHINA_TTMEDIA_EVENT_KEY = "2025_cttsl_men"
FALLBACK_CHINA_TTMEDIA_EVENT_SLUG = "2025-chinese-super-league"
FALLBACK_CHINA_TTMEDIA_PLAYER_SLUG = "fan-zhendong"
FALLBACK_CHINA_TAKKYU_TOPIC_SLUG = "2024-first-stage-result"
FALLBACK_CHINA_XAVIRU_SLUG = "superleague2025-result"
FALLBACK_CHINA_ELEVEN_PATH = "events/chinese-national-championships-2026"

FALLBACK_SWEDEN_TTSTAT_SEASON_ID = 773  # 2026-2027 Pingisligan Herrar Grundserien
FALLBACK_SWEDEN_TTSTAT_PLAYER_ID = 24790  # Nomin Baasan (verified ttstat bio)

FALLBACK_RESULTS_ITTF_YEAR = 2026
FALLBACK_RESULTS_ITTF_CHAMP_CODE = "TTE3471"  # ITTF-ATTU Asian Cup Haikou 2026
FALLBACK_RESULTS_ITTF_MATCH_DATE = "2026-02-08"  # Finals day

FALLBACK_UTT_SEASON = 7  # UTT Season 7 (July 2026)
FALLBACK_UTT_TIE_SLUG = "7-dempo-goa-challengers-vs-u-mumba-tt-58d932"  # S7 Final

FALLBACK_UKRAINE_TOURNAMENT_SLUG = "men-championship-2026"
FALLBACK_UKRAINE_PLAYER_SLUG = "tretiak-nazar-2004"

FALLBACK_RUSSIA_PLNT_SEASON_ID = 34  # 2025-2026 PLNT season
FALLBACK_RUSSIA_PLNT_LEAGUE_ID = 1  # PLNT Premier League
FALLBACK_RUSSIA_PLNT_SEX_ID = 1  # Men
FALLBACK_RUSSIA_FNTR_PLAYER_ID = 9  # Global FNTR player profile

FALLBACK_KOREA_KSOC_TO_CD = "202514178"  # 79th Korean National Championships
FALLBACK_KOREA_KTTP_YEAR = 2026
FALLBACK_KOREA_KTTP_TEAM_ID = 163  # SeAH (Men)
FALLBACK_KOREA_KTTP_PLAYER_WR_ID = 643  # Verified KTTP athlete profile

FALLBACK_SPAIN_SEASON = "2026-2027"
FALLBACK_SPAIN_JORNADA_SEASON = "2024-2025"  # Completed jornada-mode Superdivision
FALLBACK_SPAIN_LIGA_CODE = "MQ=="
FALLBACK_SPAIN_JORNADA = 1

FALLBACK_MULTISPORT_EN_TITLE = (
    "Table tennis at the 2022 Asian Games \u2013 Men's singles"
)
FALLBACK_MULTISPORT_DE_TITLE = "Europe Top 16 Cup 2024 (Tischtennis)"
FALLBACK_MULTISPORT_QUERY_TITLES: tuple[str, ...] = (
    "Wang Chuqin",
    "Fan Zhendong",
)

FALLBACK_GERMANY_DM_MKTT_ID = "9bcfb68a"  # 94th Deutsche Meisterschaften 2026 Erfurt
FALLBACK_USA_TOURNAMENT_ID = 4625  # 2025 US National Championships
FALLBACK_YOUTUBE_SEARCH_QUERY = "WTT Star Contender Muscat 2026 table tennis"

DEFAULT_OUTPUT_DIR = project_root() / "vm_tests" / "output"
DEFAULT_REQUEST_PAUSE_SECONDS = 0.25


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Outcome of a single read-only API smoke check."""

    source: str
    check: str
    host: str
    ok: bool
    status_code: int | None
    response_bytes: int
    elapsed_ms: int
    detail: str


def build_dummy_settings() -> Settings:
    """Build read-only Settings without needing PostgreSQL or a ``.env`` file."""
    return Settings(
        postgres_password="dummy",  # noqa: S106
        log_to_file=False,
        max_retry_attempts=2,
        request_timeout_seconds=30.0,
    )


def _extract_wtt_event_id(calendar_payload: Any) -> int | None:
    """Pick the most recently finished WTT Series event ID from a calendar."""
    if not isinstance(calendar_payload, list):
        return None
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")
    candidates: list[tuple[bool, bool, str, int]] = []
    for block in calendar_payload:
        if not isinstance(block, dict):
            continue
        rows = block.get("rows")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            event_id = row.get("EventId")
            if isinstance(event_id, bool) or not isinstance(event_id, int):
                continue
            is_series = row.get("Event_Tier_Name") == "WTT Series"
            end_raw = str(row.get("EndDateTime") or row.get("StartDateTime") or "")
            date_prefix = end_raw[:10]
            is_finished = bool(date_prefix) and date_prefix <= today_iso
            candidates.append((is_series, is_finished, date_prefix, event_id))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][3]


_WTT_DOCUMENT_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$", re.ASCII)
_YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$", re.ASCII)
_HOSTNAME_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$",
    re.ASCII,
)
_YOUTUBE_STREAM_MAX_BYTES = 1024


def _extract_wtt_document_code(entries_payload: Any) -> str | None:
    """Pick a safe match ``documentCode``, preferring ``OFFICIAL`` matches."""
    if not isinstance(entries_payload, list):
        return None
    fallback_code: str | None = None
    for entry in entries_payload:
        if not isinstance(entry, dict):
            continue
        raw_code = entry.get("documentCode") or entry.get("DocumentCode")
        if not isinstance(raw_code, str):
            continue
        code = raw_code.strip()
        if not _WTT_DOCUMENT_CODE_RE.fullmatch(code):
            continue
        status = str(
            entry.get("resultStatus")
            or entry.get("fullResults")
            or entry.get("ResultStatus")
            or ""
        ).upper()
        if status == "OFFICIAL":
            return code
        if fallback_code is None:
            fallback_code = code
    return fallback_code


def _extract_wtt_player_id(entries_payload: Any) -> int | None:
    """Pick a numeric player ID from a WTT match-entries list if present."""
    if not isinstance(entries_payload, list):
        return None
    for entry in entries_payload:
        if not isinstance(entry, dict):
            continue
        competitors = entry.get("competitior") or entry.get("competitiors")
        if not isinstance(competitors, list):
            continue
        for comp in competitors:
            if not isinstance(comp, dict):
                continue
            raw_id = comp.get("competitiorId") or comp.get("playerId")
            if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
                return raw_id
            if isinstance(raw_id, str) and raw_id.strip().isdigit():
                parsed = int(raw_id.strip())
                if parsed > 0:
                    return parsed
    return None


def _extract_ttbl_match_id(schedule_data: Any) -> str | None:
    """Pick a finished match ID from a TTBL schedule ``__NEXT_DATA__`` dict."""
    if not isinstance(schedule_data, dict):
        return None
    page_props = schedule_data.get("pageProps")
    if not isinstance(page_props, dict):
        return None
    matches = page_props.get("matches")
    if not isinstance(matches, list):
        return None
    first_id: str | None = None
    for match in matches:
        if not isinstance(match, dict):
            continue
        match_id = match.get("id")
        if not isinstance(match_id, str) or not match_id.strip():
            continue
        if first_id is None:
            first_id = match_id.strip()
        if str(match.get("matchState", "")).lower() == "finished":
            return match_id.strip()
    return first_id


def _extract_ttbl_player_id(match_payload: Any) -> str | None:
    """Pick a ``leaguePlayerId`` from a TTBL match detail JSON payload."""
    if not isinstance(match_payload, dict):
        return None
    games = match_payload.get("games")
    if not isinstance(games, list):
        return None
    for game in games:
        if not isinstance(game, dict):
            continue
        for key in ("homePlayer", "awayPlayer"):
            player = game.get(key)
            if not isinstance(player, dict):
                continue
            player_id = player.get("id")
            if isinstance(player_id, str) and player_id.strip():
                return player_id.strip()
    return None


def _extract_damen_meeting_id(schedule_payload: Any) -> str | None:
    """Pick a finished meeting ID from a parsed click-TT schedule payload."""
    if not isinstance(schedule_payload, dict):
        return None
    meetings = schedule_payload.get("meetings")
    if not isinstance(meetings, list):
        return None
    first_id: str | None = None
    for meeting in meetings:
        if not isinstance(meeting, dict):
            continue
        raw_id = meeting.get("meeting_id")
        if not isinstance(raw_id, str):
            continue
        meeting_id = raw_id.strip()
        if not meeting_id:
            continue
        if first_id is None:
            first_id = meeting_id
        if meeting.get("state") == "done":
            return meeting_id
    return first_id


def _extract_tleague_tie_id(schedule_html: str) -> str | None:
    """Pick a finished tie ID from a T.League schedule HTML page."""
    seasons = parse_tleague_seasons(schedule_html)
    current = next((s for s in seasons if s.is_current_season), None)
    chosen = current or (seasons[0] if seasons else None)
    if chosen is None:
        return None
    try:
        parsed = parse_schedule_html(
            schedule_html,
            season=chosen.season,
            season_start_year=chosen.season_start_year,
        )
    except ApiError:
        return None
    ties = parsed.get("ties")
    if not isinstance(ties, list):
        return None
    first_id: str | None = None
    for tie in ties:
        if not isinstance(tie, dict):
            continue
        tie_id = tie.get("tie_id")
        if not isinstance(tie_id, str) or not tie_id.strip():
            continue
        if first_id is None:
            first_id = tie_id.strip()
        if tie.get("is_finished") is True:
            return tie_id.strip()
    return first_id


def _extract_ettu_event_id(events_payload: Any) -> int | None:
    """Pick an in-scope senior ETTU event ID from a ``get_events`` payload."""
    if not isinstance(events_payload, dict):
        return None
    items = events_payload.get("data")
    if not isinstance(items, list):
        return None
    candidates: list[tuple[bool, str, int]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            continue
        family = classify_ettu_competition(
            item.get("name") if isinstance(item.get("name"), str) else None,
            published=item.get("published"),
            is_deleted=item.get("is_deleted"),
        )
        if family is None:
            continue
        is_completed = item.get("event_status") == ETTU_EVENT_STATUS_COMPLETED
        date_key = str(item.get("end_date") or item.get("start_date") or "")[:10]
        candidates.append((is_completed, date_key, raw_id))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][2]


def _extract_ettu_category_id(categories_payload: Any) -> int | None:
    """Pick a valid ``event_category_id`` from ``get_events_categories``."""
    if not isinstance(categories_payload, dict):
        return None
    items = categories_payload.get("data")
    if not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if raw_id is None:
            raw_id = item.get("event_category_id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            continue
        return raw_id
    return None


async def _run_check(
    *,
    source: str,
    check: str,
    host: str,
    call: Callable[[], Awaitable[ApiResponse]],
    validate: Callable[[ApiResponse], str],
    pause_seconds: float,
) -> tuple[CheckResult, ApiResponse | None]:
    """Execute one HTTP check, catching errors so the full table always prints."""
    started = time.perf_counter()
    try:
        response = await call()
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        detail = validate(response)
        result = CheckResult(
            source=source,
            check=check,
            host=host,
            ok=True,
            status_code=response.status_code,
            response_bytes=len(response.content),
            elapsed_ms=elapsed_ms,
            detail=detail,
        )
    except ApiError as error:
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        status_code = getattr(error, "status_code", None)
        result = CheckResult(
            source=source,
            check=check,
            host=host,
            ok=False,
            status_code=status_code if isinstance(status_code, int) else None,
            response_bytes=0,
            elapsed_ms=elapsed_ms,
            detail=_truncate(str(error), 70),
        )
        response = None
    except Exception as error:
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        result = CheckResult(
            source=source,
            check=check,
            host=host,
            ok=False,
            status_code=None,
            response_bytes=0,
            elapsed_ms=elapsed_ms,
            detail=_truncate(f"{type(error).__name__}: {error}", 70),
        )
        response = None

    if pause_seconds > 0:
        await asyncio.sleep(pause_seconds)
    return result, response


def _truncate(text: str, limit: int) -> str:
    """Keep error/detail strings single-line and table-safe."""
    cleaned = " ".join(text.replace("|", "/").split())
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[: limit - 3]}..."


async def run_wtt_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 5 read-only checks covering all 4 WTT Azure Frontdoor hosts."""
    year = datetime.now(UTC).year
    results: list[CheckResult] = []
    async with WttClient(settings=settings, transport=transport) as client:
        r1, resp1 = await _run_check(
            source="WTT",
            check="calendar",
            host=_WTT_CALENDAR_HOST,
            call=lambda: client.fetch_events_by_year(year),
            validate=lambda resp: _validate_wtt_calendar(resp, year),
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        event_id = (
            _extract_wtt_event_id(resp1.data) if resp1 is not None else None
        ) or FALLBACK_WTT_EVENT_ID

        r2, resp2 = await _run_check(
            source="WTT",
            check="match_entries",
            host=_WTT_MATCH_ENTRIES_HOST,
            call=lambda: client.fetch_match_entries(event_id),
            validate=lambda resp: _validate_wtt_entries(resp, event_id),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        extracted_doc_code = (
            _extract_wtt_document_code(resp2.data) if resp2 is not None else None
        )
        if extracted_doc_code is not None:
            details_event_id = event_id
            details_doc_code = extracted_doc_code
        else:
            details_event_id = FALLBACK_WTT_EVENT_ID
            details_doc_code = FALLBACK_WTT_DOCUMENT_CODE

        r3, _ = await _run_check(
            source="WTT",
            check="match_details",
            host=_WTT_MATCH_DETAILS_HOST,
            call=lambda: client.fetch_match_details(details_event_id, details_doc_code),
            validate=lambda resp: _validate_wtt_match_details(
                resp, details_event_id, details_doc_code
            ),
            pause_seconds=pause_seconds,
        )
        results.append(r3)

        r4, _ = await _run_check(
            source="WTT",
            check="match_entries_minimal",
            host=_WTT_MATCH_ENTRIES_MINIMAL_HOST,
            call=lambda: client.fetch_match_entries_minimal(FALLBACK_WTT_EVENT_ID),
            validate=lambda resp: _validate_wtt_minimal_entries(
                resp, FALLBACK_WTT_EVENT_ID
            ),
            pause_seconds=pause_seconds,
        )
        results.append(r4)

        player_id = (
            _extract_wtt_player_id(resp2.data) if resp2 is not None else None
        ) or FALLBACK_WTT_PLAYER_ID

        r5, _ = await _run_check(
            source="WTT",
            check="player_details",
            host=_WTT_PLAYER_HOST,
            call=lambda: client.fetch_player_details(player_id),
            validate=lambda resp: _validate_non_empty_json(
                resp, f"player_id={player_id}"
            ),
            pause_seconds=0.0,
        )
        results.append(r5)
    return results


def _validate_wtt_calendar(resp: ApiResponse, year: int) -> str:
    if not isinstance(resp.data, list) or not resp.data:
        raise ValueError("empty WTT calendar payload")
    rows = resp.data[0].get("rows") if isinstance(resp.data[0], dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("missing rows in WTT calendar payload")
    return f"year={year}, events={len(rows)}"


def _validate_wtt_match_details(
    resp: ApiResponse, event_id: int, document_code: str
) -> str:
    if not isinstance(resp.data, dict) or not resp.data:
        raise ValueError(f"empty match details payload for {event_id}/{document_code}")
    return f"event_id={event_id}, doc={document_code.rstrip('-')}"


def _validate_wtt_entries(resp: ApiResponse, event_id: int) -> str:
    if not isinstance(resp.data, list):
        raise ValueError(f"expected list, got {type(resp.data).__name__}")
    return f"event_id={event_id}, entries={len(resp.data)}"


def _validate_wtt_minimal_entries(resp: ApiResponse, event_id: int) -> str:
    if not isinstance(resp.data, list) or not resp.data:
        raise ValueError(f"empty archived minimal entries list for event_id={event_id}")
    return f"event_id={event_id}, entries={len(resp.data)}"


def _validate_non_empty_json(resp: ApiResponse, label: str) -> str:
    if not resp.data:
        raise ValueError(f"empty JSON payload for {label}")
    return label


async def run_ttbl_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against TTBL (``www.ttbl.de``)."""
    results: list[CheckResult] = []
    async with TtblClient(settings=settings, transport=transport) as client:
        r1, resp1 = await _run_check(
            source="TTBL",
            check="schedule_page",
            host="www.ttbl.de",
            call=lambda: client.fetch_schedule_page(competition="bundesliga"),
            validate=_validate_ttbl_schedule,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        build_id: str | None = None
        if resp1 is not None and isinstance(resp1.data, dict):
            raw_bid = resp1.data.get("buildId")
            if isinstance(raw_bid, str) and raw_bid.strip():
                build_id = raw_bid.strip()

        match_id = (
            _extract_ttbl_match_id(resp1.data) if resp1 is not None else None
        ) or FALLBACK_TTBL_MATCH_ID

        r2, resp2 = await _run_check(
            source="TTBL",
            check="match_detail",
            host="www.ttbl.de",
            call=lambda: client.fetch_match(match_id),
            validate=lambda resp: _validate_ttbl_match(resp, match_id),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        player_id = (
            _extract_ttbl_player_id(resp2.data) if resp2 is not None else None
        ) or FALLBACK_TTBL_PLAYER_ID

        if build_id is None:
            results.append(
                CheckResult(
                    source="TTBL",
                    check="player_profile",
                    host="www.ttbl.de",
                    ok=False,
                    status_code=None,
                    response_bytes=0,
                    elapsed_ms=0,
                    detail="skipped: no buildId from schedule_page",
                )
            )
        else:
            r3, _ = await _run_check(
                source="TTBL",
                check="player_profile",
                host="www.ttbl.de",
                call=lambda: client.fetch_player(build_id, player_id),
                validate=lambda resp: _validate_ttbl_player(resp, player_id),
                pause_seconds=0.0,
            )
            results.append(r3)
    return results


def _validate_ttbl_schedule(resp: ApiResponse) -> str:
    if not isinstance(resp.data, dict):
        raise ValueError("expected __NEXT_DATA__ dict")
    build_id = resp.data.get("buildId")
    if not isinstance(build_id, str) or not build_id.strip():
        raise ValueError("missing buildId in __NEXT_DATA__")
    return f"buildId={build_id[:12]}..."


def _validate_ttbl_match(resp: ApiResponse, match_id: str) -> str:
    if not isinstance(resp.data, dict):
        raise ValueError("expected match JSON object")
    games = resp.data.get("games")
    count = len(games) if isinstance(games, list) else 0
    return f"match={match_id[:8]}..., games={count}"


def _validate_ttbl_player(resp: ApiResponse, player_id: str) -> str:
    if not isinstance(resp.data, dict) or not isinstance(
        resp.data.get("pageProps"), dict
    ):
        raise ValueError("missing pageProps in TTBL player payload")
    return f"player={player_id[:8]}..."


async def run_ttbl_damen_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against TTBL Damen on ``dttb.click-tt.de``."""
    results: list[CheckResult] = []
    parsed_schedules: list[dict[str, Any]] = []
    async with TtblDamenClient(settings=settings, transport=transport) as client:
        r1, _ = await _run_check(
            source="TTBL Damen",
            check="click_tt_home",
            host=_CLICK_TT_HOST,
            call=client.fetch_click_tt_home,
            validate=_validate_click_tt_home,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, _ = await _run_check(
            source="TTBL Damen",
            check="group_schedule",
            host=_CLICK_TT_HOST,
            call=lambda: client.fetch_clicktt_group_page(
                FALLBACK_DAMEN_CHAMPIONSHIP,
                FALLBACK_DAMEN_GROUP_ID,
            ),
            validate=lambda resp: _validate_damen_schedule(resp, parsed_schedules),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        meeting_id = (
            _extract_damen_meeting_id(parsed_schedules[0]) if parsed_schedules else None
        ) or FALLBACK_DAMEN_MEETING_ID

        r3, _ = await _run_check(
            source="TTBL Damen",
            check="match_report",
            host=_CLICK_TT_HOST,
            call=lambda: client.fetch_clicktt_meeting_report(
                FALLBACK_DAMEN_CHAMPIONSHIP,
                FALLBACK_DAMEN_GROUP_ID,
                meeting_id,
            ),
            validate=lambda resp: _validate_damen_match(resp, meeting_id),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_click_tt_home(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str) or not resp.data.strip():
        raise ValueError("empty click-TT HTML")
    champs = parse_dttb_championships(resp.data, is_current_season=True)
    if not champs:
        raise ValueError("no DTTB championships parsed from click-TT home")
    return f"championships={len(champs)}"


def _validate_damen_schedule(
    resp: ApiResponse,
    parsed_out: list[dict[str, Any]],
) -> str:
    if not isinstance(resp.data, str) or not resp.data.strip():
        raise ValueError("empty click-TT groupPage HTML")
    parsed = parse_clicktt_group_page(
        resp.data,
        season=FALLBACK_DAMEN_SEASON,
        competition_type=FALLBACK_DAMEN_COMP_TYPE,
        group_id=FALLBACK_DAMEN_GROUP_ID,
        championship=FALLBACK_DAMEN_CHAMPIONSHIP,
    )
    meetings = parsed.get("meetings")
    if not isinstance(meetings, list) or not meetings:
        raise ValueError("no ties parsed from click-TT groupPage")
    parsed_out.append(parsed)
    done_count = sum(
        1 for m in meetings if isinstance(m, dict) and m.get("state") == "done"
    )
    return f"group={FALLBACK_DAMEN_GROUP_ID}, ties={len(meetings)}, done={done_count}"


def _validate_damen_match(resp: ApiResponse, meeting_id: str) -> str:
    if not isinstance(resp.data, str) or not resp.data.strip():
        raise ValueError("empty click-TT groupMeetingReport HTML")
    parsed = parse_clicktt_meeting_report(
        resp.data,
        meeting_id=meeting_id,
        season=FALLBACK_DAMEN_SEASON,
        competition_type=FALLBACK_DAMEN_COMP_TYPE,
        group_id=FALLBACK_DAMEN_GROUP_ID,
        championship=FALLBACK_DAMEN_CHAMPIONSHIP,
    )
    if parsed.get("is_login_gated"):
        raise ValueError("click-TT match report is login-gated")
    if parsed.get("is_stub_unplayed"):
        raise ValueError("click-TT match report is an unplayed stub")
    if not parsed.get("has_rubber_table"):
        raise ValueError("click-TT match report missing rubber table")
    rubbers = parsed.get("rubbers")
    if not isinstance(rubbers, list) or not rubbers:
        raise ValueError("click-TT match report has 0 rubbers")
    return f"meeting={meeting_id}, rubbers={len(rubbers)}"


async def run_tleague_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against Japan T.League (``tleague.jp``)."""
    results: list[CheckResult] = []
    async with TleagueClient(settings=settings, transport=transport) as client:
        r1, resp1 = await _run_check(
            source="T.League",
            check="schedule",
            host="tleague.jp",
            call=client.fetch_schedule,
            validate=_validate_tleague_schedule,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        tie_id = (
            _extract_tleague_tie_id(resp1.data)
            if resp1 is not None and isinstance(resp1.data, str)
            else None
        ) or FALLBACK_TLEAGUE_TIE_ID

        r2, _ = await _run_check(
            source="T.League",
            check="match_detail",
            host="tleague.jp",
            call=lambda: client.fetch_match_detail(tie_id),
            validate=lambda resp: _validate_non_empty_html(resp, f"tie_id={tie_id}"),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        r3, _ = await _run_check(
            source="T.League",
            check="players_index",
            host="tleague.jp",
            call=client.fetch_players_index,
            validate=lambda resp: _validate_non_empty_html(resp, "roster page"),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_tleague_schedule(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str) or not resp.data.strip():
        raise ValueError("empty T.League schedule HTML")
    seasons = parse_tleague_seasons(resp.data)
    if not seasons:
        raise ValueError("no seasons parsed from T.League schedule")
    return f"seasons={len(seasons)}"


def _validate_non_empty_html(resp: ApiResponse, label: str) -> str:
    if not isinstance(resp.data, str) or not resp.data.strip():
        raise ValueError(f"empty HTML payload for {label}")
    return label


async def run_ettu_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against ETTU's Stupa OTT API (``ettu.tv``)."""
    results: list[CheckResult] = []
    async with EttuClient(settings=settings, transport=transport) as client:
        r1, resp1 = await _run_check(
            source="ETTU",
            check="events",
            host=_ETTU_HOST,
            call=lambda: client.fetch_events(page=1, limit=100),
            validate=_validate_ettu_events,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        event_id = (
            _extract_ettu_event_id(resp1.data) if resp1 is not None else None
        ) or FALLBACK_ETTU_EVENT_ID

        r2, resp2 = await _run_check(
            source="ETTU",
            check="event_categories",
            host=_ETTU_HOST,
            call=lambda: client.fetch_event_categories(event_id),
            validate=lambda resp: _validate_ettu_categories(resp, event_id),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        category_id = (
            _extract_ettu_category_id(resp2.data) if resp2 is not None else None
        ) or FALLBACK_ETTU_CATEGORY_ID

        r3, _ = await _run_check(
            source="ETTU",
            check="matches",
            host=_ETTU_HOST,
            call=lambda: client.fetch_matches(category_id),
            validate=lambda resp: _validate_ettu_matches(resp, category_id),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_ettu_events(resp: ApiResponse) -> str:
    if not isinstance(resp.data, dict) or not isinstance(resp.data.get("data"), list):
        raise ValueError("missing data list in ETTU get_events payload")
    items = resp.data["data"]
    if not items:
        raise ValueError("empty ETTU events list")
    return f"events={len(items)}"


def _validate_ettu_categories(resp: ApiResponse, event_id: int) -> str:
    if not isinstance(resp.data, dict) or not isinstance(resp.data.get("data"), list):
        raise ValueError("missing data list in ETTU categories payload")
    return f"event_id={event_id}, categories={len(resp.data['data'])}"


def _validate_ettu_matches(resp: ApiResponse, category_id: int) -> str:
    if not isinstance(resp.data, list):
        raise ValueError(f"expected list, got {type(resp.data).__name__}")
    return f"category_id={category_id}, matches={len(resp.data)}"


def _extract_pl_superliga_league_id(html: Any) -> int | None:
    if not isinstance(html, str):
        return None
    try:
        parsed = parse_index_page(html)
    except (ValueError, ApiError):
        return None
    for league in parsed.get("current_leagues", []):
        raw_id = league.get("league_id")
        if (
            league.get("division") == "men_superliga"
            and isinstance(raw_id, int)
            and not isinstance(raw_id, bool)
            and raw_id > 0
        ):
            return raw_id
    for league in parsed.get("current_leagues", []):
        raw_id = league.get("league_id")
        if (
            league.get("division") in {"men_superliga", "women_ekstraklasa"}
            and isinstance(raw_id, int)
            and not isinstance(raw_id, bool)
            and raw_id > 0
        ):
            return raw_id
    return None


def _extract_pl_superliga_match_id(html: Any) -> int | None:
    if not isinstance(html, str):
        return None
    try:
        parsed = parse_league_page(html)
    except (ValueError, ApiError):
        return None
    matches = parsed.get("matches", [])
    for tie in matches:
        raw_id = tie.get("match_id")
        if (
            tie.get("is_completed")
            and isinstance(raw_id, int)
            and not isinstance(raw_id, bool)
            and raw_id > 0
        ):
            return raw_id
    for tie in matches:
        raw_id = tie.get("match_id")
        if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
            return raw_id
    return None


async def run_pl_superliga_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against PZTS Polish league pages (``pzts.pl``)."""
    results: list[CheckResult] = []
    async with PlSuperligaClient(settings=settings, transport=transport) as client:
        r1, resp1 = await _run_check(
            source="PL Superliga",
            check="index",
            host=_PL_SUPERLIGA_HOST,
            call=lambda: client.fetch_index(),
            validate=_validate_pl_superliga_index,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        league_id = (
            _extract_pl_superliga_league_id(resp1.data) if resp1 is not None else None
        ) or FALLBACK_PL_SUPERLIGA_LEAGUE_ID

        r2, resp2 = await _run_check(
            source="PL Superliga",
            check="league_schedule",
            host=_PL_SUPERLIGA_HOST,
            call=lambda: client.fetch_league(league_id),
            validate=lambda resp: _validate_pl_superliga_league(resp, league_id),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        match_id = (
            _extract_pl_superliga_match_id(resp2.data) if resp2 is not None else None
        ) or FALLBACK_PL_SUPERLIGA_MATCH_ID

        r3, _ = await _run_check(
            source="PL Superliga",
            check="match_protocol",
            host=_PL_SUPERLIGA_HOST,
            call=lambda: client.fetch_match(match_id),
            validate=lambda resp: _validate_pl_superliga_match(resp, match_id),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_pl_superliga_index(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str):
        raise ValueError(f"expected HTML str, got {type(resp.data).__name__}")
    parsed = parse_index_page(resp.data)
    in_scope = [
        item
        for item in parsed.get("current_leagues", [])
        if item.get("division") in {"men_superliga", "women_ekstraklasa"}
    ]
    if not in_scope:
        raise ValueError("no in-scope Superliga/Ekstraklasa links found on pzts.pl")
    return f"season={parsed.get('current_season')}, in_scope={len(in_scope)}"


def _validate_pl_superliga_league(resp: ApiResponse, league_id: int) -> str:
    if not isinstance(resp.data, str):
        raise ValueError(f"expected HTML str, got {type(resp.data).__name__}")
    parsed = parse_league_page(resp.data)
    league_name = str(parsed.get("league_name") or "").strip()
    matches = parsed.get("matches", [])
    standings = parsed.get("standings", [])
    if not league_name and not matches and not standings:
        raise ValueError(f"empty league page for pzts league_id={league_id}")
    return f"league_id={league_id}, ties={len(matches)}"


def _validate_pl_superliga_match(resp: ApiResponse, match_id: int) -> str:
    if not isinstance(resp.data, str):
        raise ValueError(f"expected HTML str, got {type(resp.data).__name__}")
    parsed = parse_match_page(resp.data)
    rubbers = parsed.get("rubbers", [])
    return f"match_id={match_id}, rubbers={len(rubbers)}"


def _extract_mltt_tie_triplet(payload: Any) -> tuple[str, str, str] | None:
    """Pick a played ``(match_id, team1_id, team2_id)`` from schedule matches."""
    if not isinstance(payload, list):
        return None
    first_triplet: tuple[str, str, str] | None = None
    for item in payload:
        if not isinstance(item, dict):
            continue
        raw_match = item.get("id")
        team1 = item.get("team1")
        team2 = item.get("team2")
        raw_t1 = item.get("team1Id") or (
            team1.get("id") if isinstance(team1, dict) else None
        )
        raw_t2 = item.get("team2Id") or (
            team2.get("id") if isinstance(team2, dict) else None
        )
        if not (
            isinstance(raw_match, str)
            and isinstance(raw_t1, str)
            and isinstance(raw_t2, str)
        ):
            continue
        try:
            match_id = validate_mltt_uuid(raw_match.strip(), name="match_id")
            team1_id = validate_mltt_uuid(raw_t1.strip(), name="team1_id")
            team2_id = validate_mltt_uuid(raw_t2.strip(), name="team2_id")
        except ValueError:
            continue
        if team1_id == team2_id:
            continue
        triplet = (match_id, team1_id, team2_id)
        if first_triplet is None:
            first_triplet = triplet
        pts1 = team1.get("points") if isinstance(team1, dict) else None
        pts2 = team2.get("points") if isinstance(team2, dict) else None
        if (
            isinstance(pts1, int)
            and isinstance(pts2, int)
            and not isinstance(pts1, bool)
            and not isinstance(pts2, bool)
            and (pts1 + pts2) > 0
        ):
            return triplet
    return first_triplet


async def run_mltt_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against MLTT (``web.mltt.com``)."""
    results: list[CheckResult] = []
    async with MlttClient(settings=settings, transport=transport) as client:
        r1, _ = await _run_check(
            source="MLTT",
            check="seasons",
            host=_MLTT_HOST,
            call=client.fetch_seasons,
            validate=_validate_mltt_seasons,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, resp2 = await _run_check(
            source="MLTT",
            check="schedule_matches",
            host=_MLTT_HOST,
            call=lambda: client.fetch_schedule_matches(FALLBACK_MLTT_SCHEDULE_ID),
            validate=lambda resp: _validate_mltt_schedule_matches(
                resp, FALLBACK_MLTT_SCHEDULE_ID
            ),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        match_id, team1_id, team2_id = (
            _extract_mltt_tie_triplet(resp2.data) if resp2 is not None else None
        ) or (
            FALLBACK_MLTT_MATCH_ID,
            FALLBACK_MLTT_TEAM1_ID,
            FALLBACK_MLTT_TEAM2_ID,
        )

        r3, _ = await _run_check(
            source="MLTT",
            check="match_results",
            host=_MLTT_HOST,
            call=lambda: client.fetch_match_result(match_id, team1_id, team2_id),
            validate=lambda resp: _validate_mltt_results(resp, match_id),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_mltt_seasons(resp: ApiResponse) -> str:
    if not isinstance(resp.data, list) or not resp.data:
        raise ValueError("empty MLTT seasons list")
    in_scope = [
        item
        for item in resp.data
        if isinstance(item, dict)
        and (parse_mltt_season_number(item.get("seasonName")) or 0) >= 2
    ]
    if not in_scope:
        raise ValueError("no in-scope MLTT seasons (Season 2+) found")
    return f"seasons={len(resp.data)}, in_scope={len(in_scope)}"


def _validate_mltt_schedule_matches(resp: ApiResponse, schedule_id: str) -> str:
    if not isinstance(resp.data, list) or not resp.data:
        raise ValueError(f"empty MLTT schedule_matches list for {schedule_id}")
    return f"schedule={schedule_id[:8]}..., ties={len(resp.data)}"


def _validate_mltt_results(resp: ApiResponse, match_id: str) -> str:
    if not isinstance(resp.data, dict):
        raise ValueError("expected MLTT results JSON object")
    team_a = resp.data.get("teamA")
    team_b = resp.data.get("teamB")
    if not isinstance(team_a, dict) or not isinstance(team_b, dict):
        raise ValueError("missing teamA/teamB in MLTT results payload")
    score_a = team_a.get("team_score")
    score_b = team_b.get("team_score")
    return f"match={match_id[:8]}..., score={score_a}-{score_b}"


def _extract_jtta_fiscal_year(html: Any) -> int | None:
    if not isinstance(html, str) or not html:
        return None
    try:
        editions = parse_archive_index(html)
    except (ValueError, ApiError):
        return None
    in_scope = [
        int(e["fiscal_year"])
        for e in editions
        if isinstance(e.get("fiscal_year"), int)
        and not isinstance(e.get("fiscal_year"), bool)
        and int(e["fiscal_year"]) >= 2020
    ]
    return max(in_scope) if in_scope else None


async def run_jtta_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against JTTA (``www.japantabletennis.com/AJ/``)."""
    results: list[CheckResult] = []
    async with JttaClient(settings=settings, transport=transport) as client:
        r1, resp1 = await _run_check(
            source="JTTA",
            check="archive_index",
            host=_JTTA_HOST,
            call=client.fetch_archive_index,
            validate=_validate_jtta_archive_index,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        fiscal_year = (
            _extract_jtta_fiscal_year(resp1.data) if resp1 is not None else None
        ) or FALLBACK_JTTA_FISCAL_YEAR

        r2, _ = await _run_check(
            source="JTTA",
            check="edition_index",
            host=_JTTA_HOST,
            call=lambda: client.fetch_edition_index(fiscal_year),
            validate=lambda resp: _validate_jtta_edition_index(resp, fiscal_year),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        # Query the Men's Singles Final against the verified completed fallback
        # edition so smoke checks do not false-fail on Days 1 to 5 of a live
        # January tournament before the Final has been played.
        r3, _ = await _run_check(
            source="JTTA",
            check="matches",
            host=_JTTA_HOST,
            call=lambda: client.fetch_matches(
                FALLBACK_JTTA_FISCAL_YEAR, "MS", id_range=FALLBACK_JTTA_MATCH_ID
            ),
            validate=lambda resp: _validate_jtta_matches(
                resp, FALLBACK_JTTA_FISCAL_YEAR
            ),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_jtta_archive_index(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError("empty JTTA archive index HTML")
    editions = parse_archive_index(resp.data)
    in_scope = [e for e in editions if int(e["fiscal_year"]) >= 2020]
    if not in_scope:
        raise ValueError("no in-scope JTTA editions (result2020+) found")
    latest = max(int(e["fiscal_year"]) for e in in_scope)
    return f"editions={len(editions)}, in_scope={len(in_scope)}, latest=result{latest}"


def _validate_jtta_edition_index(resp: ApiResponse, fiscal_year: int) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError(f"empty JTTA edition index HTML for result{fiscal_year}")
    parsed = parse_edition_index(resp.data, fiscal_year=fiscal_year)
    timetables = parsed.get("timetables") or []
    if not timetables:
        raise ValueError(f"no timetable links found in result{fiscal_year}")
    return f"edition=result{fiscal_year}, timetables={len(timetables)}"


def _validate_jtta_matches(resp: ApiResponse, fiscal_year: int) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError(f"empty JTTA matches HTML for result{fiscal_year}")
    parsed = parse_matches_page(resp.data, fiscal_year=fiscal_year, category="MS")
    matches = parsed.get("matches") or []
    if not matches:
        raise ValueError(
            f"no MS matches parsed from result{fiscal_year}/show.cgi "
            f"(ID={FALLBACK_JTTA_MATCH_ID})"
        )
    return f"edition=result{fiscal_year}, matches={len(matches)}"


def _extract_uk_match_id(payload: Any) -> int | None:
    """Pick a finished tie match ID from a TTLeagues division matches payload."""
    items = (
        payload.get("matches")
        if isinstance(payload, dict)
        else (payload if isinstance(payload, list) else None)
    )
    if not isinstance(items, list):
        return None
    first_id: int | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            continue
        home = item.get("home")
        away = item.get("away")
        if not (isinstance(home, dict) and isinstance(away, dict)):
            continue
        if home.get("teamId") is None or away.get("teamId") is None:
            continue
        if first_id is None:
            first_id = raw_id
        if item.get("hasResults") is True:
            return raw_id
    return first_id


async def run_uk_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against British Clubs League and English Nationals."""
    results: list[CheckResult] = []
    async with UkClient(settings=settings, transport=transport) as client:
        r1, _ = await _run_check(
            source="UK",
            check="competitions",
            host=_UK_HOST,
            call=client.fetch_competitions,
            validate=_validate_uk_competitions,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, _ = await _run_check(
            source="UK",
            check="match_card",
            host=_UK_HOST,
            call=lambda: client.fetch_match_card(FALLBACK_UK_MATCH_ID),
            validate=lambda resp: _validate_uk_match_card(resp, FALLBACK_UK_MATCH_ID),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

    async with UkNationalsClient(settings=settings, transport=transport) as nat_client:
        r3, _ = await _run_check(
            source="UK",
            check="nationals_match_card",
            host=_UK_NATIONALS_HOST,
            call=lambda: nat_client.fetch_match_card_details(
                FALLBACK_UK_NATIONALS_EVENT_ID,
                FALLBACK_UK_NATIONALS_DOCUMENT_CODE,
            ),
            validate=lambda resp: _validate_uk_nationals_match_card(
                resp, FALLBACK_UK_NATIONALS_EVENT_ID
            ),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_uk_competitions(resp: ApiResponse) -> str:
    if not isinstance(resp.data, list) or not resp.data:
        raise ValueError("empty UK TTLeagues competitions list")
    in_scope = [
        c
        for c in resp.data
        if isinstance(c, dict)
        and (
            parsed := parse_uk_premier_competition(
                c.get("name") if isinstance(c.get("name"), str) else None
            )
        )
        is not None
        and parsed[1] >= 2021
    ]
    if not in_scope:
        raise ValueError("no in-scope UK British League Premier competitions found")
    return f"competitions={len(resp.data)}, in_scope={len(in_scope)}"


def _validate_uk_division_matches(resp: ApiResponse, division_id: int) -> str:
    items = (
        resp.data.get("matches")
        if isinstance(resp.data, dict)
        else (resp.data if isinstance(resp.data, list) else None)
    )
    if not isinstance(items, list) or not items:
        raise ValueError(
            f"empty UK division matches list for division_id={division_id}"
        )
    return f"division_id={division_id}, ties={len(items)}"


def _validate_uk_match_card(resp: ApiResponse, match_id: int) -> str:
    if not isinstance(resp.data, dict):
        raise ValueError("expected UK match card JSON object")
    sets = resp.data.get("sets")
    if not isinstance(sets, list):
        raise ValueError(f"missing sets list in UK match card match_id={match_id}")
    return f"match_id={match_id}, rubbers={len(sets)}"


def _validate_uk_nationals_match_card(resp: ApiResponse, event_id: int) -> str:
    if not isinstance(resp.data, dict):
        raise ValueError("expected UK Nationals match card JSON object")
    competitors = resp.data.get("competitiors")
    if not isinstance(competitors, list) or len(competitors) < 2:
        raise ValueError(
            f"missing competitiors list in UK Nationals match card event_id={event_id}"
        )
    overall = str(resp.data.get("resultOverallScores") or "-")
    return f"event_id={event_id}, score={overall}"


def _extract_china_player_slug(event_html: Any) -> str | None:
    if not isinstance(event_html, str) or not event_html:
        return None
    try:
        parsed = parse_ttmedia_event(
            event_html,
            event_key=FALLBACK_CHINA_TTMEDIA_EVENT_KEY,
            competition_type="cttsl",
            gender_category="M",
            is_first_to_8_games=False,
        )
    except ValueError:
        return None
    players = parsed.get("players") or []
    for player in players:
        if isinstance(player, dict):
            slug = player.get("player_slug")
            if isinstance(slug, str) and slug.strip():
                return slug.strip()
    return None


async def run_china_checks(
    settings: Settings,
    *,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[CheckResult]:
    """Run 6 China checks covering all 5 hosts."""
    results: list[CheckResult] = []
    async with ChinaClient(settings=settings, transport=transport) as client:
        r1, _ = await _run_check(
            source="China",
            check="zhwiki_page",
            host=_CHINA_ZHWIKI_HOST,
            call=lambda: client.fetch_zhwiki_page(FALLBACK_CHINA_ZHWIKI_TITLE),
            validate=_validate_china_zhwiki_page,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, resp2 = await _run_check(
            source="China",
            check="ttmedia_event",
            host=_CHINA_TTMEDIA_HOST,
            call=lambda: client.fetch_ttmedia_event(FALLBACK_CHINA_TTMEDIA_EVENT_SLUG),
            validate=_validate_china_ttmedia_event,
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        player_slug = (
            _extract_china_player_slug(resp2.data) if resp2 is not None else None
        ) or FALLBACK_CHINA_TTMEDIA_PLAYER_SLUG

        r3, _ = await _run_check(
            source="China",
            check="ttmedia_player",
            host=_CHINA_TTMEDIA_HOST,
            call=lambda: client.fetch_ttmedia_player(player_slug),
            validate=lambda resp: _validate_china_ttmedia_player(resp, player_slug),
            pause_seconds=pause_seconds,
        )
        results.append(r3)

        r4, _ = await _run_check(
            source="China",
            check="takkyu_topic_event",
            host=_CHINA_TAKKYU_TOPIC_HOST,
            call=lambda: client.fetch_takkyu_topic_cttsl(
                FALLBACK_CHINA_TAKKYU_TOPIC_SLUG
            ),
            validate=_validate_china_takkyu_topic_event,
            pause_seconds=pause_seconds,
        )
        results.append(r4)

        r5, _ = await _run_check(
            source="China",
            check="xaviru_event",
            host=_CHINA_XAVIRU_HOST,
            call=lambda: client.fetch_xaviru_event(FALLBACK_CHINA_XAVIRU_SLUG),
            validate=_validate_china_xaviru_event,
            pause_seconds=pause_seconds,
        )
        results.append(r5)

        r6, _ = await _run_check(
            source="China",
            check="eleven_event",
            host=_CHINA_ELEVEN_HOST,
            call=lambda: client.fetch_eleven_page(FALLBACK_CHINA_ELEVEN_PATH),
            validate=_validate_china_eleven_event,
            pause_seconds=0.0,
        )
        results.append(r6)
    return results


def _validate_china_zhwiki_page(resp: ApiResponse) -> str:
    if not isinstance(resp.data, dict):
        raise ValueError("expected JSON object from zh.wikipedia parse API")
    parsed = parse_zhwiki_national_games(
        resp.data, event_key="2025_national_games_adult"
    )
    matches = parsed.get("matches") or []
    if not matches:
        raise ValueError("no National Games matches parsed from zh.wikipedia page")
    return f"matches={len(matches)}, players={len(parsed.get('players') or [])}"


def _validate_china_ttmedia_event(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError("empty tabletennis.media event HTML")
    parsed = parse_ttmedia_event(
        resp.data,
        event_key=FALLBACK_CHINA_TTMEDIA_EVENT_KEY,
        competition_type="cttsl",
        gender_category="M",
        is_first_to_8_games=False,
    )
    matches = parsed.get("matches") or []
    if not matches:
        raise ValueError(
            "no matches parsed from tabletennis.media/"
            f"{FALLBACK_CHINA_TTMEDIA_EVENT_SLUG}"
        )
    return (
        f"slug={FALLBACK_CHINA_TTMEDIA_EVENT_SLUG}, "
        f"ties={len(parsed.get('ties') or [])}, matches={len(matches)}"
    )


def _validate_china_ttmedia_player(resp: ApiResponse, player_slug: str) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError(f"empty tabletennis.media player HTML for {player_slug}")
    parsed = parse_ttmedia_player_profile(resp.data, player_slug=player_slug)
    name = parsed.get("player_name")
    if not name:
        raise ValueError(f"player_name missing in profile for {player_slug}")
    return (
        f"slug={player_slug}, name={name}, "
        f"country={parsed.get('country_code') or '-'}, "
        f"has_dob={bool(parsed.get('dob'))}"
    )


def _validate_china_takkyu_topic_event(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError("empty takkyu-topic.com HTML")
    parsed = parse_takkyu_topic_cttsl(
        [resp.data],
        event_key="2024_cttsl_women",  # gitleaks:allow
        gender_category="F",
    )
    matches = parsed.get("matches") or []
    if not matches:
        raise ValueError(
            "no matches parsed from takkyu-topic.com/"
            f"{FALLBACK_CHINA_TAKKYU_TOPIC_SLUG}"
        )
    return (
        f"slug={FALLBACK_CHINA_TAKKYU_TOPIC_SLUG}, "
        f"ties={len(parsed.get('ties') or [])}, matches={len(matches)}"
    )


def _validate_china_xaviru_event(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError("empty xaviru.com HTML")
    parsed = parse_xaviru_cttsl(
        [resp.data],
        event_key="2025_cttsl_women",  # gitleaks:allow
        gender_category="F",
    )
    matches = parsed.get("matches") or []
    if not matches:
        raise ValueError(
            f"no matches parsed from xaviru.com/{FALLBACK_CHINA_XAVIRU_SLUG}"
        )
    return (
        f"slug={FALLBACK_CHINA_XAVIRU_SLUG}, "
        f"ties={len(parsed.get('ties') or [])}, matches={len(matches)}"
    )


def _validate_china_eleven_event(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError("empty eleventabletennis.com HTML")
    parsed = parse_eleven_event(
        resp.data,
        event_key="2026_all_china_team",
        mode="team",
        gender_scope="BOTH",
    )
    matches = parsed.get("matches") or []
    if not matches:
        raise ValueError(
            "no team matches parsed from eleventabletennis.com/"
            f"{FALLBACK_CHINA_ELEVEN_PATH}"
        )
    return (
        f"path={FALLBACK_CHINA_ELEVEN_PATH}, "
        f"ties={len(parsed.get('ties') or [])}, matches={len(matches)}"
    )


async def run_sweden_checks(
    settings: Settings,
    *,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[CheckResult]:
    """Run the 3 Sweden smoke checks (ttstat.se schedule/player + SBTF Stupa)."""
    results: list[CheckResult] = []
    async with SwedenClient(settings=settings, transport=transport) as client:
        r1, _ = await _run_check(
            source="Sweden",
            check="ttstat_season",
            host=_SWEDEN_TTSTAT_HOST,
            call=lambda: client.fetch_ttstat_season_matches(
                FALLBACK_SWEDEN_TTSTAT_SEASON_ID
            ),
            validate=_validate_sweden_ttstat_season,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, _ = await _run_check(
            source="Sweden",
            check="ttstat_player",
            host=_SWEDEN_TTSTAT_HOST,
            call=lambda: client.fetch_ttstat_player(FALLBACK_SWEDEN_TTSTAT_PLAYER_ID),
            validate=lambda resp: _validate_sweden_ttstat_player(
                resp, FALLBACK_SWEDEN_TTSTAT_PLAYER_ID
            ),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        r3, _ = await _run_check(
            source="Sweden",
            check="sbtf_events",
            host=_SWEDEN_SBTF_HOST,
            call=lambda: client.fetch_sbtf_events(),
            validate=_validate_sweden_sbtf_events,
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_sweden_ttstat_season(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError("empty ttstat.se season HTML")
    page = parse_ttstat_season_page_html(resp.data)
    if not page.ties:
        raise ValueError(
            f"no ties parsed for ttstat season {FALLBACK_SWEDEN_TTSTAT_SEASON_ID}"
        )
    return (
        f"season_id={FALLBACK_SWEDEN_TTSTAT_SEASON_ID}, "
        f"season={page.season_label}, ties={len(page.ties)}"
    )


def _validate_sweden_ttstat_player(resp: ApiResponse, player_id: int) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError(f"empty ttstat.se player HTML for {player_id}")
    parsed = parse_ttstat_player_html(resp.data, player_id=player_id)
    if not parsed.full_name:
        raise ValueError(f"full_name missing in ttstat profile {player_id}")
    return (
        f"player_id={player_id}, name={parsed.full_name}, "
        f"country={parsed.country_raw or '-'}, "
        f"has_dob={bool(parsed.dob)}"
    )


def _validate_sweden_sbtf_events(resp: ApiResponse) -> str:
    payload = resp.data
    events = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(events, list) or not events:
        raise ValueError("empty SBTF Stupa events list")
    sm_events = [
        ev
        for ev in events
        if isinstance(ev, dict) and classify_sbtf_sm_event(ev) is not None
    ]
    if not sm_events:
        raise ValueError("no Bordtennis-SM events found in SBTF Stupa catalog")
    return f"events={len(events)}, sm_events={len(sm_events)}"


async def run_results_ittf_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Check ``results.ittf.com`` year index, champ metadata, and day matches."""
    results: list[CheckResult] = []
    async with ResultsIttfClient(settings=settings, transport=transport) as client:
        r1, _ = await _run_check(
            source="ITTF Results",
            check="year_index",
            host=_RESULTS_ITTF_HOST,
            call=lambda: client.fetch_year_index(FALLBACK_RESULTS_ITTF_YEAR),
            validate=_validate_results_ittf_year_index,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, _ = await _run_check(
            source="ITTF Results",
            check="champ_meta",
            host=_RESULTS_ITTF_HOST,
            call=lambda: client.fetch_champ(FALLBACK_RESULTS_ITTF_CHAMP_CODE),
            validate=_validate_results_ittf_champ,
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        r3, _ = await _run_check(
            source="ITTF Results",
            check="day_matches",
            host=_RESULTS_ITTF_HOST,
            call=lambda: client.fetch_day_matches(
                FALLBACK_RESULTS_ITTF_CHAMP_CODE,
                FALLBACK_RESULTS_ITTF_MATCH_DATE,
            ),
            validate=_validate_results_ittf_day_matches,
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_results_ittf_year_index(resp: ApiResponse) -> str:
    items = resp.data
    if not isinstance(items, list) or not items:
        raise ValueError("empty results.ittf.com year index")
    return f"year={FALLBACK_RESULTS_ITTF_YEAR}, champs={len(items)}"


def _validate_results_ittf_champ(resp: ApiResponse) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError("results.ittf.com champ.json is not a dict")
    dates = payload.get("dates")
    events = payload.get("events")
    if not isinstance(dates, list) or not dates or not isinstance(events, list):
        raise ValueError("results.ittf.com champ.json missing dates/events")
    return (
        f"champ={FALLBACK_RESULTS_ITTF_CHAMP_CODE}, "
        f"dates={len(dates)}, events={len(events)}"
    )


def _validate_results_ittf_day_matches(resp: ApiResponse) -> str:
    rows = resp.data
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty results.ittf.com day matches array")
    return (
        f"champ={FALLBACK_RESULTS_ITTF_CHAMP_CODE}, "
        f"date={FALLBACK_RESULTS_ITTF_MATCH_DATE}, matches={len(rows)}"
    )


def _extract_utt_season(payload: Any, *, min_season: int) -> int | None:
    """Pick the active (or latest) UTT season number >= ``min_season``."""
    if not isinstance(payload, dict):
        return None
    items = payload.get("data")
    if not isinstance(items, list):
        return None
    active: list[int] = []
    in_scope: list[int] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        season_num = parse_utt_season_title(item.get("title"))
        if season_num is None or season_num < min_season:
            continue
        in_scope.append(season_num)
        if item.get("activeSeason") is True:
            active.append(season_num)
    if active:
        return max(active)
    if in_scope:
        return max(in_scope)
    return None


def _parse_utt_nonneg_score(value: Any) -> int:
    """Parse a non-negative integer tie score from JSON int or ASCII string."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value >= 0 else 0
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned and cleaned.isascii() and cleaned.isdigit():
            return int(cleaned)
    return 0


def _extract_utt_tie_slug(payload: Any) -> str | None:
    """Pick a played/completed fixture slug from a UTT ``/api/fixtures`` response.

    Prefers the first valid slug with ``showMatchCenter=True`` that is scored or
    marked ``Completed`` (so a live future season does not pick an unplayed
    upcoming tie), falling back to the first ``showMatchCenter=True`` tie and
    finally any valid slug.
    """
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    fixtures = data.get("fixturesAndResults")
    if not isinstance(fixtures, list):
        return None
    first_valid: str | None = None
    first_shown: str | None = None
    for item in fixtures:
        if not isinstance(item, dict):
            continue
        raw_slug = item.get("slug")
        if not isinstance(raw_slug, str):
            continue
        cleaned = raw_slug.strip()
        try:
            slug = validate_utt_slug(cleaned)
        except ValueError:
            continue
        if first_valid is None:
            first_valid = slug
        if item.get("showMatchCenter") is True:
            if first_shown is None:
                first_shown = slug
            status = item.get("eventStatus")
            is_completed = (
                isinstance(status, str) and status.strip().lower() == "completed"
            )
            has_score = (
                _parse_utt_nonneg_score(item.get("team1Score"))
                + _parse_utt_nonneg_score(item.get("team2Score"))
            ) > 0
            if is_completed or has_score:
                return slug
    return first_shown or first_valid


async def run_utt_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against UTT (``ultimatetabletennis.in``)."""
    results: list[CheckResult] = []
    min_season = settings.utt_start_season
    async with UttClient(settings=settings, transport=transport) as client:
        r1, resp1 = await _run_check(
            source="UTT",
            check="seasons",
            host=_UTT_HOST,
            call=client.fetch_seasons,
            validate=lambda resp: _validate_utt_seasons(resp, min_season=min_season),
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        season_number = (
            _extract_utt_season(resp1.data, min_season=min_season)
            if resp1 is not None
            else None
        ) or FALLBACK_UTT_SEASON

        r2, resp2 = await _run_check(
            source="UTT",
            check="fixtures",
            host=_UTT_HOST,
            call=lambda: client.fetch_fixtures(season_number),
            validate=lambda resp: _validate_utt_fixtures(resp, season_number),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        tie_slug = (
            _extract_utt_tie_slug(resp2.data) if resp2 is not None else None
        ) or FALLBACK_UTT_TIE_SLUG

        r3, _ = await _run_check(
            source="UTT",
            check="match_center",
            host=_UTT_HOST,
            call=lambda: client.fetch_match_center(tie_slug),
            validate=lambda resp: _validate_utt_match_center(resp, tie_slug),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_utt_seasons(resp: ApiResponse, *, min_season: int) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError("UTT seasons response is not a JSON object")
    items = payload.get("data")
    if not isinstance(items, list) or not items:
        raise ValueError("empty UTT seasons list")
    in_scope = sorted(
        {
            season_num
            for item in items
            if isinstance(item, dict)
            and (season_num := parse_utt_season_title(item.get("title"))) is not None
            and season_num >= min_season
        }
    )
    if not in_scope:
        raise ValueError(f"no in-scope UTT seasons (>={min_season}) found")
    return f"seasons={len(items)}, in_scope={len(in_scope)}, latest=S{in_scope[-1]}"


def _validate_utt_fixtures(resp: ApiResponse, season_number: int) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError("UTT fixtures response is not a JSON object")
    data = payload.get("data")
    fixtures = data.get("fixturesAndResults") if isinstance(data, dict) else None
    if not isinstance(fixtures, list) or not fixtures:
        raise ValueError(f"empty UTT fixtures list for season {season_number}")
    slug_count = sum(
        1
        for item in fixtures
        if isinstance(item, dict)
        and isinstance(item.get("slug"), str)
        and item["slug"].strip()
    )
    if slug_count == 0:
        raise ValueError(f"no fixture slugs found for UTT season {season_number}")
    return f"season=S{season_number}, fixtures={len(fixtures)}, with_slug={slug_count}"


def _validate_utt_match_center(resp: ApiResponse, slug: str) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError(f"UTT match-center response for {slug} is not a JSON object")
    data = payload.get("data")
    matches = data.get("matches") if isinstance(data, dict) else None
    if not isinstance(matches, list) or not matches:
        raise ValueError(f"no rubbers found in UTT match-center for {slug}")
    game_count = sum(
        len(m["games"])
        for m in matches
        if isinstance(m, dict) and isinstance(m.get("games"), list)
    )
    return f"slug={slug}, rubbers={len(matches)}, games={game_count}"


def _extract_ukraine_tournament_slug(
    xml_data: Any,
    *,
    start_year: int,
) -> str | None:
    """Pick a recent Core Tier Ukrainian tournament slug from the sitemap XML."""
    if not isinstance(xml_data, str) or not xml_data.strip():
        return None
    try:
        slugs = parse_sitemap_slugs(xml_data, section="tournaments")
    except Exception:
        return None
    candidates = [
        slug
        for slug in slugs
        if is_candidate_tournament_slug(slug, start_year=start_year)
    ]
    if not candidates:
        return None
    # Prefer a recent individual championship (compact payload with player slugs).
    preferred = [slug for slug in candidates if slug.startswith("men-championship-")]
    if preferred:
        return sorted(preferred)[-1]
    return sorted(candidates)[-1]


def _extract_ukraine_player_slug(tournament_payload: Any) -> str | None:
    """Pick one valid player slug from a Ukraine tournament JSON payload."""
    if not isinstance(tournament_payload, dict):
        return None
    competitors = tournament_payload.get("competitors")
    if not isinstance(competitors, list):
        return None
    for comp in competitors:
        if not isinstance(comp, dict):
            continue
        raw_players: list[Any] = []
        if isinstance(comp.get("player"), dict):
            raw_players.append(comp["player"])
        if isinstance(comp.get("players"), list):
            raw_players.extend(comp["players"])
        for player in raw_players:
            if not isinstance(player, dict):
                continue
            raw_slug = player.get("slug")
            if not isinstance(raw_slug, str):
                continue
            cleaned = raw_slug.strip()
            if not cleaned:
                continue
            try:
                return validate_ukraine_slug(cleaned, name="player_slug")
            except ValueError:
                continue
    return None


async def run_ukraine_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against Ukraine (``www.ua-tabletennis.com``)."""
    results: list[CheckResult] = []
    start_year = settings.ukraine_start_year
    user_agent = settings.user_agent or settings.ukraine_user_agent
    sitemap_route = get_ukraine_tournaments_sitemap_route(user_agent=user_agent)

    async with UkraineClient(settings=settings, transport=transport) as client:
        r1, resp1 = await _run_check(
            source="Ukraine",
            check="tournaments_sitemap",
            host=_UKRAINE_HOST,
            call=lambda: client.get_text(
                url=sitemap_route["url"],
                headers=sitemap_route["headers"],
            ),
            validate=lambda resp: _validate_ukraine_sitemap(
                resp, start_year=start_year
            ),
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        tournament_slug = (
            _extract_ukraine_tournament_slug(resp1.data, start_year=start_year)
            if resp1 is not None
            else None
        ) or FALLBACK_UKRAINE_TOURNAMENT_SLUG

        r2, resp2 = await _run_check(
            source="Ukraine",
            check="tournament",
            host=_UKRAINE_HOST,
            call=lambda: client.fetch_tournament(tournament_slug),
            validate=lambda resp: _validate_ukraine_tournament(
                resp, slug=tournament_slug, start_year=start_year
            ),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        player_slug = (
            _extract_ukraine_player_slug(resp2.data) if resp2 is not None else None
        ) or FALLBACK_UKRAINE_PLAYER_SLUG

        r3, _ = await _run_check(
            source="Ukraine",
            check="player_overview",
            host=_UKRAINE_HOST,
            call=lambda: client.fetch_player_overview(player_slug),
            validate=lambda resp: _validate_ukraine_player_overview(
                resp, slug=player_slug
            ),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_ukraine_sitemap(resp: ApiResponse, *, start_year: int) -> str:
    slugs = parse_sitemap_slugs(
        str(resp.data),
        section="tournaments",
        status_code=resp.status_code,
    )
    candidates = [
        slug
        for slug in slugs
        if is_candidate_tournament_slug(slug, start_year=start_year)
    ]
    if not candidates:
        raise ValueError(
            f"no candidate Ukrainian tournaments (>={start_year}) found in sitemap"
        )
    return f"total_slugs={len(slugs)}, candidates={len(candidates)}"


def _validate_ukraine_tournament(
    resp: ApiResponse,
    *,
    slug: str,
    start_year: int,
) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError(f"Ukraine tournament response for {slug} is not a JSON object")
    in_scope, reason = classify_ukraine_tournament(payload, start_year=start_year)
    if not in_scope:
        raise ValueError(f"Ukraine tournament {slug} failed scope check: {reason}")
    stages = payload.get("stages")
    stage_count = len(stages) if isinstance(stages, list) else 0
    competitors = payload.get("competitors")
    comp_count = len(competitors) if isinstance(competitors, list) else 0
    if stage_count == 0 or comp_count == 0:
        raise ValueError(
            f"Ukraine tournament {slug} has empty stages/competitors "
            f"({stage_count}/{comp_count})"
        )
    return f"slug={slug}, stages={stage_count}, competitors={comp_count}"


def _validate_ukraine_player_overview(resp: ApiResponse, *, slug: str) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError(f"Ukraine player overview for {slug} is not a JSON object")
    ratings = payload.get("ratings")
    ratings_count = len(ratings) if isinstance(ratings, list) else 0
    ittf_id = extract_ukraine_ittf_id(payload)
    ittf_label = ittf_id or "none"
    return f"slug={slug}, ratings={ratings_count}, ittf_id={ittf_label}"


def _extract_russia_plnt_season_id(
    filters_payload: Any,
    *,
    start_year: int,
) -> int | None:
    """Pick the latest completed in-scope PLNT season ID from calendar filters."""
    if not isinstance(filters_payload, dict):
        return None
    season_filter = filters_payload.get("season_filter")
    items = season_filter.get("items") if isinstance(season_filter, dict) else None
    if not isinstance(items, list):
        return None
    now = datetime.now(UTC)
    current_ym = (now.year, now.month)
    completed: list[tuple[int, int]] = []
    in_scope: list[tuple[int, int]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            continue
        span = parse_plnt_season_span(
            item.get("name") if isinstance(item.get("name"), str) else None
        )
        if span is None:
            continue
        s_start, s_end = span
        if s_start < start_year:
            continue
        in_scope.append((s_start, raw_id))
        if current_ym >= (s_end, 7):
            completed.append((s_start, raw_id))
    chosen = completed or in_scope
    if not chosen:
        return None
    chosen.sort(reverse=True)
    return chosen[0][1]


def _extract_russia_fntr_player_id(results_payload: Any) -> int | None:
    """Pick one valid global FNTR player ID from a PLNT results payload."""
    if not isinstance(results_payload, dict):
        return None
    results = results_payload.get("results")
    if not isinstance(results, dict):
        return None
    for ties in results.values():
        if not isinstance(ties, list):
            continue
        for tie in ties:
            if not isinstance(tie, dict):
                continue
            games = tie.get("games")
            if not isinstance(games, list):
                continue
            for game in games:
                if not isinstance(game, dict):
                    continue
                for key in ("player_a", "player_b"):
                    player = game.get(key)
                    if not isinstance(player, dict):
                        continue
                    raw_id = player.get("id")
                    if isinstance(raw_id, bool) or not isinstance(raw_id, int):
                        continue
                    try:
                        return validate_russia_positive_id(raw_id, name="player_id")
                    except ValueError:
                        continue
    return None


async def run_russia_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against Russia (``plnt.ttfr.ru`` and ``ttfr.ru``)."""
    results: list[CheckResult] = []
    start_year = settings.russia_start_year
    min_interval = 0.0 if pause_seconds <= 0.0 else None

    async with RussiaClient(
        settings=settings,
        transport=transport,
        min_request_interval_seconds=min_interval,
    ) as client:
        r1, resp1 = await _run_check(
            source="Russia",
            check="plnt_filters",
            host=_RUSSIA_PLNT_HOST,
            call=client.fetch_plnt_calendar_filters,
            validate=lambda resp: _validate_russia_plnt_filters(
                resp, start_year=start_year
            ),
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        season_id = (
            _extract_russia_plnt_season_id(resp1.data, start_year=start_year)
            if resp1 is not None
            else None
        ) or FALLBACK_RUSSIA_PLNT_SEASON_ID

        r2, resp2 = await _run_check(
            source="Russia",
            check="plnt_results",
            host=_RUSSIA_PLNT_HOST,
            call=lambda: client.fetch_plnt_results(
                season_id,
                FALLBACK_RUSSIA_PLNT_LEAGUE_ID,
                FALLBACK_RUSSIA_PLNT_SEX_ID,
            ),
            validate=lambda resp: _validate_russia_plnt_results(
                resp,
                season_id=season_id,
                league_id=FALLBACK_RUSSIA_PLNT_LEAGUE_ID,
                sex_id=FALLBACK_RUSSIA_PLNT_SEX_ID,
            ),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        player_id = (
            _extract_russia_fntr_player_id(resp2.data) if resp2 is not None else None
        ) or FALLBACK_RUSSIA_FNTR_PLAYER_ID

        r3, _ = await _run_check(
            source="Russia",
            check="fntr_player",
            host=_RUSSIA_FNTR_HOST,
            call=lambda: client.fetch_fntr_player(player_id),
            validate=lambda resp: _validate_russia_fntr_player(
                resp, player_id=player_id
            ),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_russia_plnt_filters(resp: ApiResponse, *, start_year: int) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError("PLNT calendar filters response is not a JSON object")
    season_items = (
        payload["season_filter"].get("items")
        if isinstance(payload.get("season_filter"), dict)
        else None
    )
    league_items = (
        payload["league_filter"].get("items")
        if isinstance(payload.get("league_filter"), dict)
        else None
    )
    gender_items = (
        payload["gender_filter"].get("items")
        if isinstance(payload.get("gender_filter"), dict)
        else None
    )
    if (
        not isinstance(season_items, list)
        or not season_items
        or not isinstance(league_items, list)
        or not league_items
        or not isinstance(gender_items, list)
        or not gender_items
    ):
        raise ValueError("PLNT calendar filters missing season/league/gender items")
    in_scope = [
        item
        for item in season_items
        if isinstance(item, dict)
        and (
            span := parse_plnt_season_span(
                item.get("name") if isinstance(item.get("name"), str) else None
            )
        )
        is not None
        and span[0] >= start_year
    ]
    if not in_scope:
        raise ValueError(f"no in-scope PLNT seasons (>={start_year}) found")
    return (
        f"seasons={len(season_items)}, in_scope={len(in_scope)}, "
        f"leagues={len(league_items)}"
    )


def _validate_russia_plnt_results(
    resp: ApiResponse,
    *,
    season_id: int,
    league_id: int,
    sex_id: int,
) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError("PLNT results response is not a JSON object")
    results = payload.get("results")
    if not isinstance(results, dict) or not results:
        raise ValueError(
            f"empty PLNT results for season={season_id} league={league_id} sex={sex_id}"
        )
    tie_count = 0
    rubber_count = 0
    for ties in results.values():
        if not isinstance(ties, list):
            continue
        tie_count += len(ties)
        for tie in ties:
            if isinstance(tie, dict) and isinstance(tie.get("games"), list):
                rubber_count += len(tie["games"])
    if tie_count == 0:
        raise ValueError(f"no ties in PLNT results for season={season_id}")
    return (
        f"season={season_id}, dates={len(results)}, "
        f"ties={tie_count}, rubbers={rubber_count}"
    )


def _validate_russia_fntr_player(resp: ApiResponse, *, player_id: int) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError(f"FNTR player response for {player_id} is not a JSON object")
    first_name = payload.get("first_name")
    last_name = payload.get("last_name")
    if (
        not isinstance(first_name, str)
        or not first_name.strip()
        or not isinstance(last_name, str)
        or not last_name.strip()
    ):
        raise ValueError(f"FNTR player {player_id} missing first_name or last_name")
    raw_gender = payload.get("gender")
    gender = (
        raw_gender.strip()
        if isinstance(raw_gender, str) and raw_gender.strip()
        else "unknown"
    )
    # Never log or print raw birth dates; expose boolean presence only.
    raw_birthday = payload.get("birthday")
    has_dob = isinstance(raw_birthday, str) and bool(raw_birthday.strip())
    has_region = isinstance(payload.get("region"), str) and bool(
        payload["region"].strip()
    )
    return (
        f"player_id={player_id}, gender={gender}, "
        f"has_dob={has_dob}, domestic={has_region}"
    )


def _extract_korea_ksoc_to_cd(html: Any) -> str | None:
    """Extract the first in-scope (>=2021) KSOC tournament ``toCd`` from INF201 HTML."""
    if not isinstance(html, str) or not html:
        return None
    for candidate in _KSOC_TO_CD_RE.findall(html):
        if int(candidate[:4]) >= 2021:
            return candidate
    return None


async def _guard_korea_request(
    request: httpx.Request,
    *,
    allowed_host: str,
) -> None:
    if (
        request.url.scheme != "https"
        or request.url.host != allowed_host
        or request.url.port not in (None, 443)
    ):
        raise ApiRequestError(
            f"Blocked unexpected Korea smoke request URL: {request.url.host}"
        )


async def _korea_http_get_text(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, str | int] | None = None,
    headers: dict[str, str] | None = None,
) -> ApiResponse:
    response = await client.get(url, params=params, headers=headers)
    if response.status_code != 200:
        raise ApiRequestError(
            f"HTTP {response.status_code} for {url}",
            status_code=response.status_code,
        )
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=response.text,
    )


async def _korea_http_post_form_text(
    client: httpx.AsyncClient,
    url: str,
    *,
    data: dict[str, str],
    headers: dict[str, str] | None = None,
) -> ApiResponse:
    response = await client.post(url, data=data, headers=headers)
    if response.status_code != 200:
        raise ApiRequestError(
            f"HTTP {response.status_code} for {url}",
            status_code=response.status_code,
        )
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=response.text,
    )


async def _fetch_korea_kttp_competitions_and_player(
    client: httpx.AsyncClient,
    *,
    year: int,
    team_id: int,
    player_wr_id: int,
    pause_seconds: float,
) -> ApiResponse:
    comp_url = f"{_KOREA_KTTP_BASE_URL}/get_competition.php"
    comp_resp = await client.get(comp_url, params={"competition_year": year})
    if comp_resp.status_code != 200:
        raise ApiRequestError(
            f"HTTP {comp_resp.status_code} for {comp_url}",
            status_code=comp_resp.status_code,
        )
    try:
        competitions = comp_resp.json()
    except json.JSONDecodeError as error:
        raise ValueError(
            "KTTP get_competition.php response is not valid JSON"
        ) from error

    if pause_seconds > 0:
        await asyncio.sleep(pause_seconds)

    player_url = f"{_KOREA_KTTP_BASE_URL}/board.php"
    player_resp = await client.get(
        player_url,
        params={
            "bo_table": "player",
            "teamid": team_id,
            "wr_id": player_wr_id,
        },
    )
    if player_resp.status_code != 200:
        raise ApiRequestError(
            f"HTTP {player_resp.status_code} for {player_url}",
            status_code=player_resp.status_code,
        )
    return ApiResponse(
        status_code=200,
        content=comp_resp.content + player_resp.content,
        data={
            "competitions": competitions,
            "player_html": player_resp.text,
        },
    )


async def run_korea_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against Korea (KSOC and KTTP)."""
    results: list[CheckResult] = []
    timeout = settings.request_timeout_seconds

    async def _guard_ksoc(request: httpx.Request) -> None:
        await _guard_korea_request(request, allowed_host=_KOREA_KSOC_HOST)

    async def _guard_kttp(request: httpx.Request) -> None:
        await _guard_korea_request(request, allowed_host=_KOREA_KTTP_HOST)

    user_agent = (
        settings.user_agent or settings.korea_user_agent or _KOREA_SMOKE_USER_AGENT
    )

    # Stateful KSOC client preserves JSESSIONID from INF201.do into INF302.do.
    async with httpx.AsyncClient(
        timeout=timeout,
        verify=settings.verify_ssl,
        follow_redirects=False,
        headers={"User-Agent": user_agent},
        event_hooks={"request": [_guard_ksoc]},
        transport=transport,
    ) as ksoc_client:
        r1, resp1 = await _run_check(
            source="Korea",
            check="ksoc_tournaments",
            host=_KOREA_KSOC_HOST,
            call=lambda: _korea_http_get_text(
                ksoc_client, f"{_KOREA_KSOC_BASE_URL}/INF201.do"
            ),
            validate=_validate_korea_ksoc_tournaments,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        to_cd = (
            _extract_korea_ksoc_to_cd(resp1.data) if resp1 is not None else None
        ) or FALLBACK_KOREA_KSOC_TO_CD

        r2, _ = await _run_check(
            source="Korea",
            check="ksoc_roster",
            host=_KOREA_KSOC_HOST,
            call=lambda: _korea_http_post_form_text(
                ksoc_client,
                f"{_KOREA_KSOC_BASE_URL}/INF302.do",
                data={
                    "classCd": "09",
                    "toCd": to_cd,
                    "searchKindCd": "",
                    "searchDetailClassCd": "",
                },
                headers={"Referer": f"{_KOREA_KSOC_BASE_URL}/INF201.do"},
            ),
            validate=lambda resp: _validate_korea_ksoc_roster(resp, to_cd=to_cd),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

    async with httpx.AsyncClient(
        timeout=timeout,
        verify=settings.verify_ssl,
        follow_redirects=False,
        headers={
            "User-Agent": user_agent,
            "Connection": "close",
        },
        event_hooks={"request": [_guard_kttp]},
        transport=transport,
    ) as kttp_client:
        r3, _ = await _run_check(
            source="Korea",
            check="kttp_competitions_and_player",
            host=_KOREA_KTTP_HOST,
            call=lambda: _fetch_korea_kttp_competitions_and_player(
                kttp_client,
                year=FALLBACK_KOREA_KTTP_YEAR,
                team_id=FALLBACK_KOREA_KTTP_TEAM_ID,
                player_wr_id=FALLBACK_KOREA_KTTP_PLAYER_WR_ID,
                pause_seconds=pause_seconds,
            ),
            validate=lambda resp: _validate_korea_kttp_competitions_and_player(
                resp,
                year=FALLBACK_KOREA_KTTP_YEAR,
                player_wr_id=FALLBACK_KOREA_KTTP_PLAYER_WR_ID,
            ),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_korea_ksoc_tournaments(resp: ApiResponse) -> str:
    html = resp.data
    if not isinstance(html, str) or not html:
        raise ValueError("empty KSOC INF201.do HTML")
    if "SearchVO" not in html and "INF201" not in html and "총게시물" not in html:
        raise ValueError("KSOC INF201.do HTML missing SearchVO form")
    all_to_cds = list(dict.fromkeys(_KSOC_TO_CD_RE.findall(html)))
    in_scope = [cd for cd in all_to_cds if int(cd[:4]) >= 2021]
    if not in_scope:
        raise ValueError("no in-scope KSOC tournaments (>=2021) found on INF201.do")
    return (
        f"tournaments={len(all_to_cds)}, in_scope={len(in_scope)}, sample={in_scope[0]}"
    )


def _validate_korea_ksoc_roster(resp: ApiResponse, *, to_cd: str) -> str:
    html = resp.data
    if not isinstance(html, str) or not html:
        raise ValueError(f"empty KSOC INF302.do roster HTML for to_cd={to_cd}")
    athlete_ids = set(_KSOC_ATHLETE_ID_RE.findall(html))
    if not athlete_ids:
        raise ValueError(f"no KSOC roster athlete IDs parsed for to_cd={to_cd}")
    return f"to_cd={to_cd}, unique_athletes={len(athlete_ids)}"


def _validate_korea_kttp_competitions_and_player(
    resp: ApiResponse,
    *,
    year: int,
    player_wr_id: int,
) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError("KTTP smoke payload is not a dict")
    competitions = payload.get("competitions")
    if not isinstance(competitions, list) or not competitions:
        raise ValueError(f"empty KTTP competitions list for year={year}")
    real_comps = [
        item
        for item in competitions
        if isinstance(item, dict)
        and item.get("wr_id") is not None
        and item.get("competition_type") in ("L", "T")
        and "테스트" not in str(item.get("wr_subject") or "")
    ]
    if not real_comps:
        raise ValueError(f"no non-test KTTP competitions found for year={year}")

    player_html = payload.get("player_html")
    if (
        not isinstance(player_html, str)
        or "info-table" not in player_html
        or "이름" not in player_html
    ):
        raise ValueError(
            f"KTTP player page wr_id={player_wr_id} missing info-table profile"
        )
    # Never log or print raw birth dates; expose boolean presence only.
    info_section = player_html.split("info-table", 1)[1]
    has_dob = _KTTP_DOB_ROW_RE.search(info_section) is not None
    return (
        f"year={year}, comps={len(competitions)}, real={len(real_comps)}, "
        f"wr_id={player_wr_id}, has_dob={has_dob}"
    )


async def run_spain_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only checks against Spain RFETM (``resultados.rfetm.es``)."""
    results: list[CheckResult] = []
    async with SpainClient(
        settings=settings,
        transport=transport,
        min_request_interval_seconds=0.0,
    ) as client:
        r1, resp1 = await _run_check(
            source="Spain",
            check="root_redirect",
            host=_SPAIN_HOST,
            call=client.fetch_current_season,
            validate=_validate_spain_root_redirect,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        season = (
            str(resp1.data)
            if resp1 is not None and isinstance(resp1.data, str) and resp1.data
            else FALLBACK_SPAIN_SEASON
        )

        r2, _ = await _run_check(
            source="Spain",
            check="season_landing",
            host=_SPAIN_HOST,
            call=lambda: client.fetch_season_landing(season),
            validate=lambda resp: _validate_spain_season_landing(resp, season=season),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        r3, _ = await _run_check(
            source="Spain",
            check="jornada_match_sheet",
            host=_SPAIN_HOST,
            call=lambda: client.fetch_division_jornada(
                season=FALLBACK_SPAIN_JORNADA_SEASON,
                liga_code=FALLBACK_SPAIN_LIGA_CODE,
                grupo=0,
                subgrupo="S",
                jornada=FALLBACK_SPAIN_JORNADA,
                sexo="M",
            ),
            validate=lambda resp: _validate_spain_jornada(
                resp,
                season=FALLBACK_SPAIN_JORNADA_SEASON,
                jornada=FALLBACK_SPAIN_JORNADA,
            ),
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_spain_root_redirect(resp: ApiResponse) -> str:
    season = resp.data
    if not isinstance(season, str) or not season:
        raise ValueError("missing current season from Spain root redirect")
    return f"current_season={season}"


def _validate_spain_season_landing(resp: ApiResponse, *, season: str) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError(f"empty Spain landing HTML for {season}")
    seasons = parse_season_dropdown(resp.data, current_season=season, start_season=2021)
    divisions = parse_season_landing_divisions(resp.data, season=season)
    if not divisions:
        raise ValueError(f"no Superdivision divisions parsed on {season} landing page")
    return f"season={season}, dropdown={len(seasons)}, divisions={len(divisions)}"


def _validate_spain_jornada(resp: ApiResponse, *, season: str, jornada: int) -> str:
    if not isinstance(resp.data, str) or not resp.data:
        raise ValueError(f"empty Spain jornada HTML for {season} J{jornada}")
    parsed = parse_jornada_page(
        resp.data,
        season=season,
        liga_id=1,
        liga_code=FALLBACK_SPAIN_LIGA_CODE,
        grupo=0,
        subgrupo="S",
        sexo="M",
        jornada=jornada,
    )
    ties = parsed.get("ties") or []
    rubbers = sum(len(tie.get("rubbers") or []) for tie in ties)
    if not ties or rubbers == 0:
        raise ValueError(f"no played ties/rubbers parsed on Spain {season} J{jornada}")
    return f"season={season}, jornada={jornada}, ties={len(ties)}, rubbers={rubbers}"


async def _fetch_multisport_parse_response(
    client: MultisportClient,
    *,
    lang: str,
    page_title: str,
) -> ApiResponse:
    page = await client.fetch_page_wikitext(lang, page_title)
    return ApiResponse(
        status_code=page.http_status,
        content=page.content,
        data={
            "lang": page.lang,
            "page_id": page.page_id,
            "revid": page.revid,
            "canonical_title": page.canonical_title,
            "wikitext_len": len(page.wikitext),
        },
    )


async def _fetch_multisport_query_response(
    client: MultisportClient,
    *,
    lang: str,
    titles: Sequence[str],
) -> ApiResponse:
    resolutions = await client.resolve_titles(lang, titles)
    payload = resolutions.to_dict()
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return ApiResponse(
        status_code=200,
        content=encoded,
        data=payload,
    )


async def run_multisport_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only MediaWiki API checks for Multi-Sport & Euro Majors."""
    results: list[CheckResult] = []
    async with MultisportClient(
        settings=settings,
        transport=transport,
        min_request_interval_seconds=0.0,
    ) as client:
        r1, _ = await _run_check(
            source="Multi-Sport",
            check="en_wiki_parse",
            host=_MULTISPORT_EN_HOST,
            call=lambda: _fetch_multisport_parse_response(
                client,
                lang="en",
                page_title=FALLBACK_MULTISPORT_EN_TITLE,
            ),
            validate=lambda resp: _validate_multisport_parse(resp, lang="en"),
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, _ = await _run_check(
            source="Multi-Sport",
            check="de_wiki_parse",
            host=_MULTISPORT_DE_HOST,
            call=lambda: _fetch_multisport_parse_response(
                client,
                lang="de",
                page_title=FALLBACK_MULTISPORT_DE_TITLE,
            ),
            validate=lambda resp: _validate_multisport_parse(resp, lang="de"),
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        r3, _ = await _run_check(
            source="Multi-Sport",
            check="en_wiki_query",
            host=_MULTISPORT_EN_HOST,
            call=lambda: _fetch_multisport_query_response(
                client,
                lang="en",
                titles=FALLBACK_MULTISPORT_QUERY_TITLES,
            ),
            validate=_validate_multisport_query,
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_multisport_parse(resp: ApiResponse, *, lang: str) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError(f"unexpected {lang}.wikipedia parse payload")
    page_id = payload.get("page_id")
    revid = payload.get("revid")
    wikitext_len = payload.get("wikitext_len")
    if (
        not isinstance(page_id, int)
        or page_id <= 0
        or not isinstance(revid, int)
        or revid <= 0
        or not isinstance(wikitext_len, int)
        or wikitext_len <= 0
    ):
        raise ValueError(f"incomplete {lang}.wikipedia parse metadata")
    return f"lang={lang}, page_id={page_id}, revid={revid}, chars={wikitext_len}"


def _validate_multisport_query(resp: ApiResponse) -> str:
    payload = resp.data
    if not isinstance(payload, dict):
        raise ValueError("unexpected en.wikipedia query payload")
    redirects = payload.get("redirect_map")
    disambig = payload.get("disambiguation_titles")
    if not isinstance(redirects, dict) or not isinstance(disambig, list):
        raise ValueError("missing redirect_map/disambiguation_titles in query payload")
    return (
        f"titles={len(FALLBACK_MULTISPORT_QUERY_TITLES)}, "
        f"redirects={len(redirects)}, disambig={len(disambig)}"
    )


async def run_germany_dm_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only MKTT archive checks for German National Championships."""
    results: list[CheckResult] = []
    resolved_subdir: str | None = None
    async with GermanyDmClient(
        settings=settings,
        transport=transport,
        min_request_interval_seconds=0.0,
    ) as client:
        r1, _ = await _run_check(
            source="Germany DM",
            check="mktt_index",
            host=GERMANY_DM_HOST,
            call=client.fetch_archive_index,
            validate=_validate_germany_dm_index,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, subdir_resp = await _run_check(
            source="Germany DM",
            check="mktt_subdir",
            host=GERMANY_DM_HOST,
            call=lambda: client.fetch_subdir(FALLBACK_GERMANY_DM_MKTT_ID),
            validate=_validate_germany_dm_subdir,
            pause_seconds=pause_seconds,
        )
        results.append(r2)
        if subdir_resp is not None and isinstance(subdir_resp.data, str):
            try:
                resolved_subdir = parse_germany_dm_subdir(
                    subdir_resp.data, mktt_id=FALLBACK_GERMANY_DM_MKTT_ID
                )
            except (ApiPayloadError, ValueError):
                resolved_subdir = None

        if resolved_subdir is not None:
            r3, _ = await _run_check(
                source="Germany DM",
                check="mktt_turnierinfo",
                host=GERMANY_DM_HOST,
                call=lambda: client.fetch_turnierinfo(resolved_subdir),
                validate=_validate_germany_dm_turnierinfo,
                pause_seconds=0.0,
            )
            results.append(r3)
        else:
            results.append(
                CheckResult(
                    source="Germany DM",
                    check="mktt_turnierinfo",
                    host=GERMANY_DM_HOST,
                    ok=False,
                    status_code=None,
                    response_bytes=0,
                    elapsed_ms=0,
                    detail="skipped: getSubdir did not resolve a subdir",
                )
            )
    return results


def _validate_germany_dm_index(resp: ApiResponse) -> str:
    html = resp.data
    if not isinstance(html, str):
        raise ValueError("unexpected MKTT archive index HTML")
    try:
        editions = parse_germany_dm_archive_index(html)
    except ApiPayloadError as exc:
        raise ValueError(f"unexpected MKTT archive index HTML: {exc}") from exc
    return f"editions={len(editions)}, chars={len(html)}"


def _validate_germany_dm_subdir(resp: ApiResponse) -> str:
    if not isinstance(resp.data, str):
        raise ValueError("unexpected MKTT subdir reply: non-string payload")
    try:
        subdir = parse_germany_dm_subdir(resp.data, mktt_id=FALLBACK_GERMANY_DM_MKTT_ID)
    except (ApiPayloadError, ValueError) as exc:
        raise ValueError(f"unexpected MKTT subdir reply: {exc}") from exc
    return f"id={FALLBACK_GERMANY_DM_MKTT_ID}, subdir={subdir}"


def _validate_germany_dm_turnierinfo(resp: ApiResponse) -> str:
    xml_text = resp.data
    if not isinstance(xml_text, str):
        raise ValueError("unexpected MKTT turnierinfo.xml payload")
    try:
        info = parse_germany_dm_turnierinfo(xml_text)
    except ApiPayloadError as exc:
        raise ValueError(f"unexpected MKTT turnierinfo.xml payload: {exc}") from exc
    if not info.get("edition_label") or not info.get("start_date"):
        raise ValueError("MKTT turnierinfo.xml missing edition_label or start_date")
    return f"start={info['start_date']}, chars={len(xml_text)}"


async def run_usa_checks(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only Omnipong HTML checks for USA Nationals & US Open."""
    results: list[CheckResult] = []
    async with UsaClient(
        settings=settings,
        transport=transport,
        min_request_interval_seconds=0.0,
    ) as client:
        r1, _ = await _run_check(
            source="USA",
            check="omnipong_index",
            host=USA_HOST,
            call=client.fetch_listing_index,
            validate=_validate_usa_index,
            pause_seconds=pause_seconds,
        )
        results.append(r1)

        r2, _ = await _run_check(
            source="USA",
            check="omnipong_summary",
            host=USA_HOST,
            call=lambda: client.fetch_summary(FALLBACK_USA_TOURNAMENT_ID),
            validate=_validate_usa_summary,
            pause_seconds=pause_seconds,
        )
        results.append(r2)

        r3, _ = await _run_check(
            source="USA",
            check="omnipong_roster",
            host=USA_HOST,
            call=lambda: client.fetch_roster(FALLBACK_USA_TOURNAMENT_ID),
            validate=_validate_usa_roster,
            pause_seconds=0.0,
        )
        results.append(r3)
    return results


def _validate_usa_index(resp: ApiResponse) -> str:
    html = resp.data
    if not isinstance(html, str):
        raise ValueError("unexpected Omnipong listing index HTML")
    try:
        years = parse_usa_listing_years(html)
    except ApiPayloadError as exc:
        raise ValueError(f"unexpected Omnipong listing index HTML: {exc}") from exc
    if not years:
        raise ValueError("Omnipong listing index returned 0 years")
    return f"years={len(years)}, chars={len(html)}"


def _validate_usa_summary(resp: ApiResponse) -> str:
    html = resp.data
    if not isinstance(html, str):
        raise ValueError("unexpected Omnipong t=103 summary HTML")
    try:
        parsed = parse_usa_summary_page(html, tournament_id=FALLBACK_USA_TOURNAMENT_ID)
    except ApiPayloadError as exc:
        raise ValueError(f"unexpected Omnipong t=103 summary HTML: {exc}") from exc
    events = parsed.get("senior_singles_events", [])
    if not events:
        raise ValueError("Omnipong t=103 summary returned 0 senior singles events")
    return f"r={FALLBACK_USA_TOURNAMENT_ID}, events={len(events)}, chars={len(html)}"


def _validate_usa_roster(resp: ApiResponse) -> str:
    html = resp.data
    if not isinstance(html, str):
        raise ValueError("unexpected Omnipong t=100 roster HTML")
    try:
        parsed = parse_usa_roster_page(html, tournament_id=FALLBACK_USA_TOURNAMENT_ID)
    except ApiPayloadError as exc:
        raise ValueError(f"unexpected Omnipong t=100 roster HTML: {exc}") from exc
    players = parsed.get("players", [])
    if not players:
        raise ValueError("Omnipong t=100 roster returned 0 players")
    return f"r={FALLBACK_USA_TOURNAMENT_ID}, players={len(players)}, chars={len(html)}"


def _is_allowed_youtube_stream_url(url: str) -> bool:
    """Allow only strict HTTPS ``googlevideo.com`` media stream URLs."""
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
    ):
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port not in {None, 443}:
        return False
    host = (parsed.hostname or "").lower()
    if not host or not _HOSTNAME_RE.fullmatch(host):
        return False
    return host == "googlevideo.com" or host.endswith(".googlevideo.com")


async def _guard_youtube_stream_request(request: httpx.Request) -> None:
    """Block redirects or requests to any host outside HTTPS ``googlevideo.com``."""
    if not _is_allowed_youtube_stream_url(str(request.url)):
        raise ApiRequestError(f"Blocked disallowed YouTube stream URL: {request.url}")


def _extract_youtube_candidate_id(search_info: Any) -> tuple[str | None, int]:
    """Return the first valid video ID and candidate count from flat search."""
    entries = search_info.get("entries") if isinstance(search_info, Mapping) else None
    if not isinstance(entries, list):
        return None, 0
    count = 0
    first_id: str | None = None
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        if entry.get("_type") == "playlist":
            continue
        raw_url = str(entry.get("url") or "")
        if "/channel/" in raw_url or "/@" in raw_url:
            continue
        vid = str(entry.get("id") or "").strip()
        if not _YOUTUBE_VIDEO_ID_RE.fullmatch(vid):
            continue
        count += 1
        if first_id is None:
            first_id = vid
    return first_id, count


async def run_youtube_sponsor_checks(
    settings: Settings,
    *,
    ydl_factory: Callable[[dict[str, Any]], Any] = yt_dlp.YoutubeDL,
    transport: httpx.AsyncBaseTransport | None = None,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run 3 read-only YouTube checks mirroring ``event-sponsors-identify``."""
    results: list[CheckResult] = []
    video_id: str | None = None

    started = time.perf_counter()
    try:

        def _search() -> Any:
            flat_opts: dict[str, Any] = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": True,
                "skip_download": True,
            }
            with ydl_factory(flat_opts) as ydl:
                return ydl.extract_info(
                    f"ytsearch3:{FALLBACK_YOUTUBE_SEARCH_QUERY}",
                    download=False,
                )

        search_info = await asyncio.to_thread(_search)
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        video_id, entry_count = _extract_youtube_candidate_id(search_info)
        if not video_id:
            raise ValueError("yt-dlp search returned 0 video entries")
        search_bytes = len(json.dumps(search_info, default=str).encode("utf-8"))
        results.append(
            CheckResult(
                source="YouTube",
                check="yt_dlp_search",
                host=_YOUTUBE_HOST,
                ok=True,
                status_code=200,
                response_bytes=search_bytes,
                elapsed_ms=elapsed_ms,
                detail=f"entries={entry_count}, first_id={video_id}",
            )
        )
    except Exception as error:
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        results.append(
            CheckResult(
                source="YouTube",
                check="yt_dlp_search",
                host=_YOUTUBE_HOST,
                ok=False,
                status_code=None,
                response_bytes=0,
                elapsed_ms=elapsed_ms,
                detail=_truncate(f"{type(error).__name__}: {error}", 70),
            )
        )

    if pause_seconds > 0:
        await asyncio.sleep(pause_seconds)

    stream_url: str | None = None
    stream_headers: dict[str, str] = {}
    if video_id is None:
        results.append(
            CheckResult(
                source="YouTube",
                check="yt_dlp_stream_resolve",
                host=_YOUTUBE_HOST,
                ok=False,
                status_code=None,
                response_bytes=0,
                elapsed_ms=0,
                detail="skipped: no video_id from yt_dlp_search",
            )
        )
    else:
        watch_url = f"https://www.youtube.com/watch?v={video_id}"
        started = time.perf_counter()
        try:

            def _resolve() -> Any:
                resolve_opts: dict[str, Any] = {
                    "quiet": True,
                    "no_warnings": True,
                    "skip_download": True,
                    "noplaylist": True,
                    "format": DEFAULT_FORMAT_SELECTOR,
                }
                with ydl_factory(resolve_opts) as ydl:
                    return ydl.extract_info(watch_url, download=False)

            info = await asyncio.to_thread(_resolve)
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            if not isinstance(info, Mapping):
                raise ValueError("yt-dlp stream resolve returned non-mapping info")
            resolved_url = str(info.get("url") or "").strip()
            if not resolved_url:
                raise ValueError("yt-dlp stream resolve returned empty stream url")
            if not _is_allowed_youtube_stream_url(resolved_url):
                raise ValueError("yt-dlp resolved unexpected non-YouTube stream host")
            stream_url = resolved_url
            raw_headers = info.get("http_headers")
            if isinstance(raw_headers, Mapping):
                stream_headers = {str(k): str(v) for k, v in raw_headers.items()}
            fmt_id = str(info.get("format_id") or "-")
            height = info.get("height")
            results.append(
                CheckResult(
                    source="YouTube",
                    check="yt_dlp_stream_resolve",
                    host=_YOUTUBE_HOST,
                    ok=True,
                    status_code=200,
                    response_bytes=len(resolved_url.encode("utf-8")),
                    elapsed_ms=elapsed_ms,
                    detail=f"id={video_id}, fmt={fmt_id}, h={height or '-'}",
                )
            )
        except Exception as error:
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            results.append(
                CheckResult(
                    source="YouTube",
                    check="yt_dlp_stream_resolve",
                    host=_YOUTUBE_HOST,
                    ok=False,
                    status_code=None,
                    response_bytes=0,
                    elapsed_ms=elapsed_ms,
                    detail=_truncate(f"{type(error).__name__}: {error}", 70),
                )
            )

    if pause_seconds > 0:
        await asyncio.sleep(pause_seconds)

    if stream_url is None:
        results.append(
            CheckResult(
                source="YouTube",
                check="stream_range_fetch",
                host="googlevideo.com",
                ok=False,
                status_code=None,
                response_bytes=0,
                elapsed_ms=0,
                detail="skipped: no stream_url from yt_dlp_stream_resolve",
            )
        )
    else:
        stream_host = urlparse(stream_url).hostname or "googlevideo.com"
        started = time.perf_counter()
        try:
            headers = {k: v for k, v in stream_headers.items() if k.lower() != "range"}
            headers["Range"] = f"bytes=0-{_YOUTUBE_STREAM_MAX_BYTES - 1}"
            async with (
                httpx.AsyncClient(
                    transport=transport,
                    timeout=settings.request_timeout_seconds,
                    follow_redirects=True,
                    verify=settings.verify_ssl,
                    event_hooks={"request": [_guard_youtube_stream_request]},
                ) as http_client,
                http_client.stream("GET", stream_url, headers=headers) as resp,
            ):
                if resp.status_code not in {200, 206}:
                    raise ApiRequestError(
                        f"HTTP {resp.status_code} fetching stream bytes",
                        status_code=resp.status_code,
                    )
                chunks: list[bytes] = []
                total_read = 0
                async for chunk in resp.aiter_bytes():
                    if not chunk:
                        continue
                    remaining = _YOUTUBE_STREAM_MAX_BYTES - total_read
                    if remaining <= 0:
                        break
                    chunks.append(chunk[:remaining])
                    total_read += len(chunks[-1])
                    if total_read >= _YOUTUBE_STREAM_MAX_BYTES:
                        break
                content = b"".join(chunks)
                status_code = resp.status_code
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            if not content:
                raise ApiPayloadError(
                    "empty response body from stream range request",
                    status_code=status_code,
                )
            results.append(
                CheckResult(
                    source="YouTube",
                    check="stream_range_fetch",
                    host=stream_host,
                    ok=True,
                    status_code=status_code,
                    response_bytes=len(content),
                    elapsed_ms=elapsed_ms,
                    detail=f"range_bytes={len(content)}",
                )
            )
        except ApiError as error:
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            raw_status = getattr(error, "status_code", None)
            results.append(
                CheckResult(
                    source="YouTube",
                    check="stream_range_fetch",
                    host=stream_host,
                    ok=False,
                    status_code=raw_status if isinstance(raw_status, int) else None,
                    response_bytes=0,
                    elapsed_ms=elapsed_ms,
                    detail=_truncate(str(error), 70),
                )
            )
        except Exception as error:
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            results.append(
                CheckResult(
                    source="YouTube",
                    check="stream_range_fetch",
                    host=stream_host,
                    ok=False,
                    status_code=None,
                    response_bytes=0,
                    elapsed_ms=elapsed_ms,
                    detail=_truncate(f"{type(error).__name__}: {error}", 70),
                )
            )

    return results


async def run_all_checks(
    settings: Settings | None = None,
    *,
    pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS,
) -> list[CheckResult]:
    """Run all 68 read-only smoke checks sequentially across all sources."""
    resolved = settings or build_dummy_settings()
    results: list[CheckResult] = []
    results.extend(await run_wtt_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_ttbl_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_ttbl_damen_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_tleague_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_ettu_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_pl_superliga_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_mltt_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_jtta_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_uk_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_china_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_sweden_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_results_ittf_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_utt_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_ukraine_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_russia_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_korea_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_spain_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_multisport_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_germany_dm_checks(resolved, pause_seconds=pause_seconds))
    results.extend(await run_usa_checks(resolved, pause_seconds=pause_seconds))
    results.extend(
        await run_youtube_sponsor_checks(resolved, pause_seconds=pause_seconds)
    )
    return results


def format_report(
    results: Sequence[CheckResult],
    *,
    run_at: datetime,
    hostname: str,
    total_seconds: float,
) -> str:
    """Format a clean ASCII pass/fail table and summary."""
    headers = ("Source", "Check", "Host", "Result", "HTTP", "Bytes", "Time", "Detail")
    rows = [
        (
            r.source,
            r.check,
            _truncate(r.host, 120),
            "PASS" if r.ok else "FAIL",
            str(r.status_code) if r.status_code is not None else "-",
            f"{r.response_bytes:,}",
            f"{r.elapsed_ms}ms",
            _truncate(r.detail, 70),
        )
        for r in results
    ]
    widths = [
        max((len(headers[i]), *(len(row[i]) for row in rows)))
        for i in range(len(headers))
    ]
    right_align = {4, 5, 6}

    def _fmt_row(values: Sequence[str]) -> str:
        cells = [
            value.rjust(widths[i]) if i in right_align else value.ljust(widths[i])
            for i, value in enumerate(values)
        ]
        return " | ".join(cells)

    separator = "-+-".join("-" * width for width in widths)
    passed = sum(1 for r in results if r.ok)
    failed = len(results) - passed

    lines = [
        f"PingPongStats API Smoke Test ({run_at.strftime('%Y-%m-%d %H:%M:%S UTC')})",
        f"Host: {hostname}",
        "",
        _fmt_row(headers),
        separator,
        *(_fmt_row(row) for row in rows),
        "",
        (
            f"Summary: {passed}/{len(results)} passed, "
            f"{failed} failed in {total_seconds:.2f}s"
        ),
    ]
    return "\n".join(lines) + "\n"


def save_outputs(
    output_dir: Path,
    *,
    report_text: str,
    results: Sequence[CheckResult],
    run_at: datetime,
    hostname: str,
    total_seconds: float,
) -> tuple[Path, Path]:
    """Write timestamped text report plus latest text/JSON files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = run_at.strftime("%Y%m%d_%H%M%SZ")
    timestamped_path = output_dir / f"api_smoke_test_{stamp}.txt"
    latest_txt = output_dir / "latest.txt"
    latest_json = output_dir / "latest.json"

    timestamped_path.write_text(report_text, encoding="utf-8")
    latest_txt.write_text(report_text, encoding="utf-8")

    payload = {
        "run_at_utc": run_at.isoformat(),
        "hostname": hostname,
        "total_seconds": round(total_seconds, 3),
        "passed": sum(1 for r in results if r.ok),
        "failed": sum(1 for r in results if not r.ok),
        "results": [asdict(r) for r in results],
    }
    latest_json.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return timestamped_path, latest_json


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run read-only API smoke tests across all 20 PingPongStats match "
            "sources plus YouTube event-sponsor lookup."
        )
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory where smoke test reports are written.",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=DEFAULT_REQUEST_PAUSE_SECONDS,
        help="Polite pause in seconds between requests (default: 0.25).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``make api-smoke-test``."""
    args = _parse_args(argv)
    run_at = datetime.now(UTC)
    hostname = socket.gethostname()
    started = time.perf_counter()

    results = asyncio.run(run_all_checks(pause_seconds=max(args.pause, 0.0)))
    total_seconds = time.perf_counter() - started

    report_text = format_report(
        results,
        run_at=run_at,
        hostname=hostname,
        total_seconds=total_seconds,
    )
    sys.stdout.write(report_text)

    timestamped_path, _ = save_outputs(
        args.output_dir,
        report_text=report_text,
        results=results,
        run_at=run_at,
        hostname=hostname,
        total_seconds=total_seconds,
    )
    sys.stdout.write(f"Saved report: {timestamped_path}\n")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
