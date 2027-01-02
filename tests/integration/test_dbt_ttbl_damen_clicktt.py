"""Integration tests exercising dual-source TTBL Damen click-TT dbt SQL on Postgres.

Renders the real dbt staging/intermediate models and singular assertion tests
into session-local ``pg_temp`` tables on the isolated ``tt_stats_test`` database,
proving end-to-end dual-source unioning, scheduled-to-done transitions,
1:1 ``clicktt:<id> -> NU...`` player bridging, absent-slot handling, stub/gated
filtering, and bridge conflict detection.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jinja2
import pytest
import yaml  # type: ignore[import-untyped]
from psycopg import Connection

from tt_stats.core.clients.ttbl_damen_clicktt_parser import (
    parse_clicktt_group_page,
    parse_clicktt_meeting_report,
)
from tt_stats.core.config import project_root

pytestmark = pytest.mark.integration

_DBT_DIR = project_root() / "dbt"
_FIXTURES_DIR = project_root() / "tests" / "fixtures" / "ttbl_damen"
_MACRO_FILES = (
    "surrogate_key.sql",
    "player_sk.sql",
    "normalize_player_name.sql",
    "jsonb_field.sql",
)
_DBT_VARS: dict[str, Any] = (
    yaml.safe_load((_DBT_DIR / "dbt_project.yml").read_text(encoding="utf-8")).get(
        "vars"
    )
    or {}
)
_MACRO_BLOCK_RE = re.compile(r"\{%-?\s*macro\b.*?\{%-?\s*endmacro\s*-?%\}", re.DOTALL)


class _MacroReturn(Exception):
    def __init__(self, value: Any) -> None:
        super().__init__()
        self.value = value


def _dbt_return(value: Any) -> None:
    raise _MacroReturn(value)


def _wrap_macro(fn: Callable[..., Any]) -> Callable[..., Any]:
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except _MacroReturn as exc:
            return exc.value

    return wrapped


def _render_dbt_sql(relative_path: str) -> str:
    """Render a dbt model or singular test targeting ``pg_temp`` tables."""
    env = jinja2.Environment(autoescape=False)  # noqa: S701
    env.globals["return"] = _dbt_return
    env.globals["config"] = lambda **kwargs: ""
    env.globals["ref"] = lambda name: f"pg_temp.{name}"
    env.globals["source"] = lambda schema, table: f"pg_temp.src_{schema}__{table}"
    env.globals["var"] = lambda name, default=None: _DBT_VARS.get(name, default)

    for macro_file in _MACRO_FILES:
        macro_text = (_DBT_DIR / "macros" / macro_file).read_text(encoding="utf-8")
        for block in _MACRO_BLOCK_RE.findall(macro_text):
            module = env.from_string(block).module
            for attr in dir(module):
                obj = getattr(module, attr)
                if callable(obj) and not attr.startswith("_"):
                    env.globals[attr] = _wrap_macro(obj)

    sql_path: Path = _DBT_DIR / relative_path
    return env.from_string(sql_path.read_text(encoding="utf-8")).render()


def _create_source_tables(conn: Connection[Any]) -> None:
    """Create session-local ``pg_temp`` mirrors of ``ingest_ttbl_damen`` tables."""
    conn.execute(
        """
        create temp table pg_temp.src_ttbl_damen__group_targets (
            season text,
            group_id text,
            season_slug text,
            competition_type text,
            group_slug text,
            group_name text,
            group_type text,
            is_current_season boolean
        );
        create temp table pg_temp.src_ttbl_damen__groups_raw (
            season text,
            group_id text,
            competition_type text,
            payload jsonb,
            received_count integer,
            fetched_at timestamptz
        );
        create temp table pg_temp.src_ttbl_damen__matches_raw (
            meeting_id text,
            season text,
            group_id text,
            competition_type text,
            meeting_state text,
            payload jsonb,
            received_count integer,
            fetched_at timestamptz
        );
        create temp table pg_temp.src_ttbl_damen__clicktt_groups_raw (
            season text,
            group_id text,
            competition_type text,
            championship text,
            payload jsonb,
            raw_html text,
            received_count integer,
            fetched_at timestamptz
        );
        create temp table pg_temp.src_ttbl_damen__clicktt_matches_raw (
            meeting_id text,
            season text,
            group_id text,
            competition_type text,
            championship text,
            meeting_state text,
            payload jsonb,
            raw_html text,
            received_count integer,
            fetched_at timestamptz
        );
        create temp table pg_temp.player_identity_overrides (
            source_system text,
            source_player_id text,
            target_ittf_id text,
            target_source_system text,
            target_source_player_id text
        );
        """
    )


def _rebuild_dbt_models(conn: Connection[Any]) -> None:
    """Materialize all TTBL Damen staging & intermediate player models in order."""
    ordered_models = (
        (
            "stg_ttbl_damen__rubbers",
            "models/staging/ttbl_damen/stg_ttbl_damen__rubbers.sql",
        ),
        ("stg_ttbl_damen__ties", "models/staging/ttbl_damen/stg_ttbl_damen__ties.sql"),
        (
            "stg_ttbl_damen__teams",
            "models/staging/ttbl_damen/stg_ttbl_damen__teams.sql",
        ),
        ("stg_ttbl_damen__sets", "models/staging/ttbl_damen/stg_ttbl_damen__sets.sql"),
        (
            "stg_ttbl_damen__players",
            "models/staging/ttbl_damen/stg_ttbl_damen__players.sql",
        ),
        (
            "stg_ttbl_damen__clicktt_player_bridge",
            "models/staging/ttbl_damen/stg_ttbl_damen__clicktt_player_bridge.sql",
        ),
        (
            "int_ttbl_damen_player_id_map",
            "models/intermediate/ttbl_damen/int_ttbl_damen_player_id_map.sql",
        ),
        (
            "int_ttbl_damen_players",
            "models/intermediate/ttbl_damen/int_ttbl_damen_players.sql",
        ),
    )
    for table_name, rel_path in ordered_models:
        conn.execute(f"drop table if exists pg_temp.{table_name};")
        sql = _render_dbt_sql(rel_path)
        conn.execute(f"create temp table pg_temp.{table_name} as {sql};")


def _legacy_player(
    person_id: str,
    firstname: str,
    lastname: str,
    *,
    nationality: str | None = "GER",
    fed_rank: int | None = 2100,
) -> dict[str, Any]:
    return {
        "person_id": person_id,
        "player_id": None,
        "firstname": firstname,
        "lastname": lastname,
        "nationality": nationality,
        "fed_rank": fed_rank,
        "like_native": True,
        "foreigner_type": None,
    }


def _clicktt_player(
    person_id: str | None,
    firstname: str | None,
    lastname: str,
    *,
    club_id: str | None = "7013",
    is_absent: bool = False,
) -> dict[str, Any]:
    return {
        "person_id": person_id,
        "club_id": club_id,
        "firstname": firstname,
        "lastname": lastname,
        "raw_name": lastname if firstname is None else f"{lastname}, {firstname}",
        "is_absent": is_absent,
    }


def test_dual_source_dbt_models_bridge_flip_absent_and_conflicts(
    db_connection: Connection[Any],
) -> None:
    """Prove dual-source unioning, bridging, absent slots, and bridge assertions."""
    _create_source_tables(db_connection)
    t_old = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    t_new = datetime(2027, 1, 10, 18, 0, tzinfo=UTC)

    # 1. Group targets: 2026-2027 Liga (populated in groups_raw) + 2026-2027 Pokal
    #    (empty in groups_raw -> click-TT only) + 2025-2026 PlayOff.
    with db_connection.cursor() as cur:
        cur.executemany(
            """
            insert into pg_temp.src_ttbl_damen__group_targets
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    "2026-2027",
                    "518223",
                    "26--27",
                    "ligen",
                    "1._Bundesliga",
                    "1. Bundesliga",
                    "RegularSeason",
                    True,
                ),
                (
                    "2026-2027",
                    "518234",
                    "P_26--27",
                    "pokalspiele",
                    "Final_Four",
                    "Final Four",
                    "PokalFinalFour",
                    True,
                ),
                (
                    "2025-2026",
                    "512477",
                    "25--26",
                    "ligen",
                    "Play-Off",
                    "Play-Off",
                    "PlayOff",
                    False,
                ),
            ],
        )

    # 2. Legacy groups_raw: 2026-2027 Liga has meeting 16050605 (done) and
    #    meeting 16391166 (scheduled), plus empty Pokal 518234 (received_count=0).
    legacy_group_518223 = {
        "data": {
            "meetings": [
                {
                    "2026-09-20": [
                        {
                            "meeting_id": "16050605",
                            "state": "done",
                            "is_meeting_complete": True,
                            "date": "2026-09-20T13:00:00+00:00",
                            "team_home_id": "3080461",
                            "team_home_club_id": "11110",
                            "team_home": "ttc berlin eastside",
                            "team_away_id": "3080481",
                            "team_away_club_id": "1117",
                            "team_away": "TTC 1946 Weinheim",
                            "matches_won": 6,
                            "matches_lost": 2,
                            "location": {"label": "Halle Berlin", "city": "Berlin"},
                        },
                        {
                            "meeting_id": "16391166",
                            "state": "scheduled",
                            "is_meeting_complete": False,
                            "date": "2027-01-08T19:00:00+00:00",
                            "team_home_id": "3080461",
                            "team_home_club_id": "11110",
                            "team_home": "ttc berlin eastside",
                            "team_away_id": "3080525",
                            "team_away_club_id": "240",
                            "team_away": "TTG Bingen/Münster-Sarmsheim",
                            "location": {"label": "Halle Berlin", "city": "Berlin"},
                        },
                    ]
                }
            ]
        }
    }
    with db_connection.cursor() as cur:
        cur.executemany(
            """
            insert into pg_temp.src_ttbl_damen__groups_raw
            values (%s, %s, %s, %s::jsonb, %s, %s)
            """,
            [
                (
                    "2026-2027",
                    "518223",
                    "ligen",
                    json.dumps(legacy_group_518223),
                    2,
                    t_old,
                ),
                (
                    "2026-2027",
                    "518234",
                    "pokalspiele",
                    json.dumps({"data": {"meetings": []}}),
                    0,
                    t_old,
                ),
            ],
        )

    # 3. Legacy matches_raw: overlapping meeting 16050605 with NU... IDs,
    #    match_uuid, nationality, and Q-TTR fed_rank.
    legacy_match_16050605 = {
        "meetingId": "16050605",
        "meetingReport": {
            "start_date": "2026-09-20T13:00:00+00:00",
            "end_date": "2026-09-20T15:30:00+00:00",
            "total_attendances": 120,
            "team_home_id": "3080461",
            "team_home_club_nr": "11110",
            "team_home": "ttc berlin eastside",
            "team_guest_id": "3080481",
            "team_guest_club_nr": "1117",
            "team_guest": "TTC 1946 Weinheim",
            "team_home_wo": False,
            "team_guest_wo": False,
            "matches_home": 1,
            "matches_guest": 0,
            "match": [
                {
                    "match_uuid": "uuid-legacy-16050605-r1",
                    "match_name": "1-2",
                    "game_type": "single",
                    "home_wo": False,
                    "guest_wo": False,
                    "home_penalty": False,
                    "guest_penalty": False,
                    "matches_home": 1,
                    "matches_guest": 0,
                    "sets_home": 3,
                    "sets_guest": 0,
                    "games_home": 33,
                    "games_guest": 18,
                    "set1_home": 11,
                    "set1_guest": 6,
                    "set2_home": 11,
                    "set2_guest": 6,
                    "set3_home": 11,
                    "set3_guest": 6,
                    "mm_player11": _legacy_player(
                        "NU100001", "Xiaona", "Shan", nationality="GER", fed_rank=2250
                    ),
                    "mm_player21": _legacy_player(
                        "NU200002",
                        "Chien",
                        "Tung-Chuan",
                        nationality="TPE",
                        fed_rank=2344,
                    ),
                }
            ],
        },
    }
    db_connection.execute(
        """
        insert into pg_temp.src_ttbl_damen__matches_raw
        values (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)
        """,
        (
            "16050605",
            "2026-2027",
            "518223",
            "ligen",
            "done",
            json.dumps(legacy_match_16050605),
            1,
            t_old,
        ),
    )

    # 4. clicktt_groups_raw:
    #    - 518223: meeting 16050605 (overlap) + meeting 16391166 NOW DONE (flips
    #      scheduled -> done!) + unplayed future row (meeting_id=None).
    #    - 518234 (Pokal Final Four, click-TT only): 1 tie 17000001 with blank Zeit
    #      (exercises Europe/Berlin date_iso midnight fallback) + real parsed HTML
    #      from fixture 518223 for parser integration.
    clicktt_group_518223 = {
        "schema_version": 1,
        "source": "click_tt",
        "season": "2026-2027",
        "competition_type": "ligen",
        "group_id": "518223",
        "championship": "DTTB 26/27",
        "title": "1. Bundesliga",
        "teams": [
            {"teamtable_id": "4296947", "team_name": "ttc berlin eastside"},
            {"teamtable_id": "4296948", "team_name": "TTC 1946 Weinheim"},
            {"teamtable_id": "4296949", "team_name": "TTG Bingen/Münster-Sarmsheim"},
        ],
        "meetings": [
            {
                "meeting_id": "16050605",
                "round_name": None,
                "date_iso": "2026-09-20",
                "start_date_utc": "2026-09-20T13:00:00+00:00",
                "home_club_id": "7013",
                "home_team_name": "ttc berlin eastside",
                "away_team_name": "TTC 1946 Weinheim",
                "home_teamtable_id": "4296947",
                "away_teamtable_id": "4296948",
                "matches_home": 6,
                "matches_away": 2,
                "team_home_wo": False,
                "team_guest_wo": False,
                "state": "done",
                "is_meeting_complete": True,
            },
            {
                "meeting_id": "16391166",
                "round_name": None,
                "date_iso": "2027-01-08",
                "start_date_utc": "2027-01-08T19:00:00+00:00",
                "home_club_id": "7013",
                "home_team_name": "ttc berlin eastside",
                "away_team_name": "TTG Bingen/Münster-Sarmsheim",
                "home_teamtable_id": "4296947",
                "away_teamtable_id": "4296949",
                "matches_home": 6,
                "matches_away": 1,
                "team_home_wo": False,
                "team_guest_wo": False,
                "state": "done",
                "is_meeting_complete": True,
            },
            {
                "meeting_id": None,
                "round_name": None,
                "date_iso": "2027-03-01",
                "start_date_utc": None,
                "home_team_name": "TTC 1946 Weinheim",
                "away_team_name": "ttc berlin eastside",
                "state": "scheduled",
                "is_meeting_complete": False,
            },
        ],
    }
    clicktt_group_518234 = {
        "schema_version": 1,
        "source": "click_tt",
        "season": "2026-2027",
        "competition_type": "pokalspiele",
        "group_id": "518234",
        "championship": "DTTB Pokal 26/27",
        "title": "Final Four",
        "teams": [
            {"teamtable_id": "4990001", "team_name": "SV DJK Kolbermoor"},
            {"teamtable_id": "4990002", "team_name": "TSV Dachau 65"},
        ],
        "meetings": [
            {
                "meeting_id": "17000001",
                "round_name": "Finale",
                "date_iso": "2027-01-05",
                "start_date_utc": None,
                "home_club_id": "9001",
                "neutral_venue": "Neu-Ulm Arena",
                "home_team_name": "SV DJK Kolbermoor",
                "away_team_name": "TSV Dachau 65",
                "home_teamtable_id": "4990001",
                "away_teamtable_id": "4990002",
                "matches_home": 3,
                "matches_away": 0,
                "team_home_wo": False,
                "team_guest_wo": False,
                "state": "done",
                "is_meeting_complete": True,
            }
        ],
    }
    # Also verify real parser output on fixture 518223 parses cleanly.
    parsed_518223 = parse_clicktt_group_page(
        (_FIXTURES_DIR / "group_page_518223_2026_2027_regular.html").read_text(
            encoding="utf-8"
        ),
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    assert len(parsed_518223["meetings"]) == 56

    with db_connection.cursor() as cur:
        cur.executemany(
            """
            insert into pg_temp.src_ttbl_damen__clicktt_groups_raw
            values (%s, %s, %s, %s, %s::jsonb, %s, %s, %s)
            """,
            [
                (
                    "2026-2027",
                    "518223",
                    "ligen",
                    "DTTB 26/27",
                    json.dumps(clicktt_group_518223),
                    "<html>518223</html>",
                    3,
                    t_new,
                ),
                (
                    "2026-2027",
                    "518234",
                    "pokalspiele",
                    "DTTB Pokal 26/27",
                    json.dumps(clicktt_group_518234),
                    "<html>518234</html>",
                    1,
                    t_new,
                ),
            ],
        )

    # 5. clicktt_matches_raw:
    #    - 16050605 (overlaps matches_raw -> builds 1:1 bridge 743103 -> NU100001
    #      and 2999999 -> NU200002; matches_raw still wins in stg_ttbl_damen__rubbers).
    #    - 16391166 (new click-TT tie: bridged player clicktt:743103 vs debutant
    #      clicktt:888888, plus doubles absent slot and singles absent slot).
    #    - 18000001 (2027-2028 Liga tie with blank time + club transfer of bridged
    #      player 743103 -> updates latest_team_name while keeping nationality/QTTR).
    #    - 16391199 (real parsed future stub HTML -> must be ignored by all models).
    #    - 14907212 (real parsed login-gated HTML -> must be ignored by all models).
    clicktt_overlap_16050605 = {
        "schema_version": 1,
        "source": "click_tt",
        "meeting_id": "16050605",
        "season": "2026-2027",
        "competition_type": "ligen",
        "group_id": "518223",
        "championship": "DTTB 26/27",
        "is_login_gated": False,
        "is_stub_unplayed": False,
        "has_rubber_table": True,
        "header": {
            "home_team_name": "ttc berlin eastside",
            "away_team_name": "TTC 1946 Weinheim",
            "home_club_id": "7013",
            "away_club_id": "4361",
            "date_iso": "2026-09-20",
            "start_date_utc": "2026-09-20T13:00:00+00:00",
            "end_date_utc": "2026-09-20T15:30:00+00:00",
            "spectators": 120,
            "totals": {"matches_home": 1, "matches_guest": 0},
        },
        "rubbers": [
            {
                "rubber_index": 1,
                "match_name": "1-2",
                "game_type": "single",
                "home_players": [_clicktt_player("743103", "Xiaona", "Shan")],
                "away_players": [
                    _clicktt_player("2999999", "Tung-Chuan", "Chien", club_id="4361")
                ],
                "set1_home": 11,
                "set1_guest": 6,
                "set2_home": 11,
                "set2_guest": 6,
                "set3_home": 11,
                "set3_guest": 6,
                "sets_home": 3,
                "sets_guest": 0,
                "games_home": 33,
                "games_guest": 18,
                "matches_home": 1,
                "matches_guest": 0,
                "home_wo": False,
                "guest_wo": False,
                "is_played": True,
            }
        ],
    }

    clicktt_new_16391166 = {
        "schema_version": 1,
        "source": "click_tt",
        "meeting_id": "16391166",
        "season": "2026-2027",
        "competition_type": "ligen",
        "group_id": "518223",
        "championship": "DTTB 26/27",
        "is_login_gated": False,
        "is_stub_unplayed": False,
        "has_rubber_table": True,
        "header": {
            "home_team_name": "ttc berlin eastside",
            "away_team_name": "TTG Bingen/Münster-Sarmsheim",
            "home_club_id": "7013",
            "away_club_id": "5555",
            "date_iso": "2027-01-08",
            "start_date_utc": "2027-01-08T19:00:00+00:00",
            "end_date_utc": "2027-01-08T21:15:00+00:00",
            "spectators": 95,
            "totals": {"matches_home": 3, "matches_guest": 0},
        },
        "rubbers": [
            # R1: Singles - bridged player (743103 -> NU100001) vs debutant (888888)
            {
                "rubber_index": 1,
                "match_name": "1-2",
                "game_type": "single",
                "home_players": [_clicktt_player("743103", "Xiaona", "Shan")],
                "away_players": [
                    _clicktt_player("888888", "New", "Debutant", club_id="5555")
                ],
                "set1_home": 11,
                "set1_guest": 7,
                "set2_home": 11,
                "set2_guest": 8,
                "set3_home": 11,
                "set3_guest": 9,
                "sets_home": 3,
                "sets_guest": 0,
                "games_home": 33,
                "games_guest": 24,
                "matches_home": 1,
                "matches_guest": 0,
                "home_wo": False,
                "guest_wo": False,
                "is_played": True,
            },
            # R2: Doubles with away absent slot ("nicht anwesend" -> guest_wo=True)
            {
                "rubber_index": 2,
                "match_name": "D2-D2",
                "game_type": "double",
                "home_players": [
                    _clicktt_player("743103", "Xiaona", "Shan"),
                    _clicktt_player("2999999", "Tung-Chuan", "Chien"),
                ],
                "away_players": [
                    _clicktt_player("888888", "New", "Debutant", club_id="5555"),
                    _clicktt_player(
                        None, None, "nicht anwesend", club_id=None, is_absent=True
                    ),
                ],
                "set1_home": 11,
                "set1_guest": 4,
                "set2_home": 11,
                "set2_guest": 8,
                "set3_home": 11,
                "set3_guest": 6,
                "sets_home": 3,
                "sets_guest": 0,
                "games_home": 33,
                "games_guest": 18,
                "matches_home": 1,
                "matches_guest": 0,
                "home_wo": False,
                "guest_wo": True,
                "is_played": True,
            },
            # R3: Singles with away absent slot ("nicht anwesend" -> guest_wo=True)
            {
                "rubber_index": 3,
                "match_name": "4-3",
                "game_type": "single",
                "home_players": [_clicktt_player("743103", "Xiaona", "Shan")],
                "away_players": [
                    _clicktt_player(
                        None, None, "nicht anwesend", club_id=None, is_absent=True
                    )
                ],
                "set1_home": 11,
                "set1_guest": 0,
                "set2_home": 11,
                "set2_guest": 0,
                "set3_home": 11,
                "set3_guest": 0,
                "sets_home": 3,
                "sets_guest": 0,
                "games_home": 33,
                "games_guest": 0,
                "matches_home": 1,
                "matches_guest": 0,
                "home_wo": False,
                "guest_wo": True,
                "is_played": True,
            },
        ],
    }

    # Test real parsed fixture reports for stub & login-gated guards.
    stub_payload = parse_clicktt_meeting_report(
        (_FIXTURES_DIR / "meeting_report_16391166_future_stub.html").read_text(
            encoding="utf-8"
        ),
        meeting_id="16391199",
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    gated_payload = parse_clicktt_meeting_report(
        (_FIXTURES_DIR / "meeting_report_14907212_login_gated.html").read_text(
            encoding="utf-8"
        ),
        meeting_id="14907212",
        season="2024-2025",
        competition_type="ligen",
        group_id="490057",
        championship="DTTB 24/25",
    )
    assert stub_payload["is_stub_unplayed"] is True
    assert gated_payload["is_login_gated"] is True

    # New season 2027-2028 Liga tie for bridged player 743103 at a new club
    # (proves latest_team_name updates while preserving historical GER + 2250 Q-TTR).
    db_connection.execute(
        """
        insert into pg_temp.src_ttbl_damen__group_targets
        values (
            '2027-2028', '600001', '27--28', 'ligen',
            '1._Bundesliga', '1. Bundesliga', 'RegularSeason', true
        )
        """
    )
    db_connection.execute(
        """
        insert into pg_temp.src_ttbl_damen__clicktt_groups_raw
        values (%s, %s, %s, %s, %s::jsonb, %s, %s, %s)
        """,
        (
            "2027-2028",
            "600001",
            "ligen",
            "DTTB 27/28",
            json.dumps(
                {
                    "schema_version": 1,
                    "source": "click_tt",
                    "season": "2027-2028",
                    "competition_type": "ligen",
                    "group_id": "600001",
                    "championship": "DTTB 27/28",
                    "teams": [
                        {"teamtable_id": "5100001", "team_name": "SV DJK Kolbermoor"},
                        {"teamtable_id": "5100002", "team_name": "TSV Dachau 65"},
                    ],
                    "meetings": [
                        {
                            "meeting_id": "18000001",
                            "date_iso": "2027-09-15",
                            "start_date_utc": None,
                            "home_club_id": "9001",
                            "home_team_name": "SV DJK Kolbermoor",
                            "away_team_name": "TSV Dachau 65",
                            "home_teamtable_id": "5100001",
                            "away_teamtable_id": "5100002",
                            "matches_home": 1,
                            "matches_away": 0,
                            "team_home_wo": False,
                            "team_guest_wo": False,
                            "state": "done",
                            "is_meeting_complete": True,
                        }
                    ],
                }
            ),
            "<html>600001</html>",
            1,
            t_new,
        ),
    )
    clicktt_2027_tie = {
        "schema_version": 1,
        "source": "click_tt",
        "meeting_id": "18000001",
        "season": "2027-2028",
        "competition_type": "ligen",
        "group_id": "600001",
        "championship": "DTTB 27/28",
        "is_login_gated": False,
        "is_stub_unplayed": False,
        "has_rubber_table": True,
        "header": {
            "home_team_name": "SV DJK Kolbermoor",
            "away_team_name": "TSV Dachau 65",
            "home_club_id": "9001",
            "away_club_id": "9002",
            "date_iso": "2027-09-15",
            "start_date_utc": None,
            "end_date_utc": None,
            "spectators": 80,
            "totals": {"matches_home": 1, "matches_guest": 0},
        },
        "rubbers": [
            {
                "rubber_index": 1,
                "match_name": "1-2",
                "game_type": "single",
                "home_players": [
                    _clicktt_player("743103", "Xiaona", "Shan", club_id="9001")
                ],
                "away_players": [
                    _clicktt_player("888888", "New", "Debutant", club_id="9002")
                ],
                "set1_home": 11,
                "set1_guest": 5,
                "set2_home": 11,
                "set2_guest": 5,
                "set3_home": 11,
                "set3_guest": 5,
                "sets_home": 3,
                "sets_guest": 0,
                "games_home": 33,
                "games_guest": 15,
                "matches_home": 1,
                "matches_guest": 0,
                "home_wo": False,
                "guest_wo": False,
                "is_played": True,
            }
        ],
    }

    with db_connection.cursor() as cur:
        cur.executemany(
            """
            insert into pg_temp.src_ttbl_damen__clicktt_matches_raw
            values (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
            """,
            [
                (
                    "16050605",
                    "2026-2027",
                    "518223",
                    "ligen",
                    "DTTB 26/27",
                    "done",
                    json.dumps(clicktt_overlap_16050605),
                    "<html>16050605</html>",
                    1,
                    t_new,
                ),
                (
                    "16391166",
                    "2026-2027",
                    "518223",
                    "ligen",
                    "DTTB 26/27",
                    "done",
                    json.dumps(clicktt_new_16391166),
                    "<html>16391166</html>",
                    3,
                    t_new,
                ),
                (
                    "18000001",
                    "2027-2028",
                    "600001",
                    "ligen",
                    "DTTB 27/28",
                    "done",
                    json.dumps(clicktt_2027_tie),
                    "<html>18000001</html>",
                    1,
                    t_new,
                ),
                (
                    "16391199",
                    "2026-2027",
                    "518223",
                    "ligen",
                    "DTTB 26/27",
                    "done",
                    json.dumps(stub_payload),
                    "<html>stub</html>",
                    0,
                    t_new,
                ),
                (
                    "14907212",
                    "2024-2025",
                    "490057",
                    "ligen",
                    "DTTB 24/25",
                    "done",
                    json.dumps(gated_payload),
                    "<html>gated</html>",
                    0,
                    t_new,
                ),
            ],
        )

    _rebuild_dbt_models(db_connection)

    # (a) Scheduled tie 16391166 flipped to done; stub/gated rows excluded;
    #     blank-Zeit tie 18000001 gets Europe/Berlin midnight local date.
    ties = {
        r["meeting_id"]: r
        for r in db_connection.execute(
            "select * from pg_temp.stg_ttbl_damen__ties"
        ).fetchall()
    }
    assert set(ties) == {"16050605", "16391166", "17000001", "18000001"}
    assert ties["16391166"]["meeting_state"] == "done"
    assert ties["16391166"]["is_meeting_complete"] is True
    assert ties["16391166"]["has_match_detail"] is True
    assert ties["16391166"]["home_team_id"] == "3080461"
    assert ties["16391166"]["spectators"] == 95
    assert ties["16391166"]["winner_side"] == "Home"
    assert ties["17000001"]["home_team_id"] == "clicktt:4990001"
    assert ties["17000001"]["venue_name"] == "Neu-Ulm Arena"
    assert ties["17000001"]["start_date_local"] == datetime(2027, 1, 5, 0, 0)
    assert ties["18000001"]["start_date_local"] == datetime(2027, 9, 15, 0, 0)

    # Teams: 518223 (populated in groups_raw) did NOT duplicate clicktt:4296947/48/49;
    # Pokal 518234 & 2027-2028 600001 got their clicktt:* teams cleanly.
    team_ids = {
        r["team_id"]
        for r in db_connection.execute(
            "select team_id from pg_temp.stg_ttbl_damen__teams"
        ).fetchall()
    }
    assert "3080461" in team_ids
    assert "clicktt:4296947" not in team_ids
    assert {
        "clicktt:4990001",
        "clicktt:4990002",
        "clicktt:5100001",
        "clicktt:5100002",
    } <= team_ids

    # Rubbers: 16050605 keeps legacy match_uuid + mytischtennis; 16391166 uses clicktt
    # with absent slots nulled in both doubles (R2) and singles (R3).
    rubbers = {
        (r["meeting_id"], r["rubber_index"]): r
        for r in db_connection.execute(
            "select * from pg_temp.stg_ttbl_damen__rubbers"
        ).fetchall()
    }
    assert rubbers[("16050605", 1)]["rubber_id"] == "uuid-legacy-16050605-r1"
    assert rubbers[("16050605", 1)]["rubber_source"] == "mytischtennis"
    assert rubbers[("16391166", 1)]["rubber_id"] == "16391166:1"
    assert rubbers[("16391166", 1)]["rubber_source"] == "clicktt"
    assert rubbers[("16391166", 2)]["discipline"] == "doubles"
    assert rubbers[("16391166", 2)]["guest_wo"] is True
    assert rubbers[("16391166", 2)]["away_player_1_id"] == "clicktt:888888"
    assert rubbers[("16391166", 2)]["away_player_2_id"] is None
    assert rubbers[("16391166", 3)]["discipline"] == "singles"
    assert rubbers[("16391166", 3)]["guest_wo"] is True
    assert rubbers[("16391166", 3)]["away_player_1_id"] is None

    # (b) Overlapping tie 16050605 produces valid 1:1 clicktt -> NU bridge.
    bridge = {
        r["clicktt_person_id"]: r
        for r in db_connection.execute(
            "select * from pg_temp.stg_ttbl_damen__clicktt_player_bridge"
        ).fetchall()
    }
    assert bridge["clicktt:743103"]["nu_person_id"] == "NU100001"
    assert bridge["clicktt:743103"]["is_valid_1to1_bridge"] is True
    assert bridge["clicktt:2999999"]["nu_person_id"] == "NU200002"
    assert bridge["clicktt:2999999"]["is_valid_1to1_bridge"] is True

    # (c) Bridged player merges into NU100001, updates latest_team_name to 2027-2028
    #     club, and preserves historical nationality='GER' & latest_qttr_value=2250.
    # (d) Debutant stays clicktt:888888 (direct).
    id_map = {
        r["person_id"]: r
        for r in db_connection.execute(
            "select * from pg_temp.int_ttbl_damen_player_id_map"
        ).fetchall()
    }
    assert id_map["clicktt:743103"]["canonical_ttbl_damen_player_id"] == "NU100001"
    assert id_map["clicktt:743103"]["resolution_method"] == "clicktt_overlap_bridge"
    assert id_map["clicktt:743103"]["is_merged_person_id"] is True
    assert (
        id_map["clicktt:888888"]["canonical_ttbl_damen_player_id"] == "clicktt:888888"
    )
    assert id_map["clicktt:888888"]["resolution_method"] == "direct"
    assert id_map["clicktt:888888"]["is_merged_person_id"] is False

    players = {
        r["canonical_ttbl_damen_player_id"]: r
        for r in db_connection.execute(
            "select * from pg_temp.int_ttbl_damen_players"
        ).fetchall()
    }
    assert set(players) == {"NU100001", "NU200002", "clicktt:888888"}
    assert players["NU100001"]["latest_season"] == "2027-2028"
    assert players["NU100001"]["latest_team_name"] == "SV DJK Kolbermoor"
    assert players["NU100001"]["nationality"] == "GER"
    assert players["NU100001"]["latest_qttr_value"] == 2250
    assert players["NU100001"]["person_id_count"] == 2
    assert players["clicktt:888888"]["nationality"] is None
    assert players["clicktt:888888"]["latest_qttr_value"] is None

    # (e) All singular assertion tests pass cleanly on valid dual-source data.
    for test_rel in (
        "tests/assert_stg_ttbl_damen_clicktt_player_bridge_valid.sql",
        "tests/assert_stg_ttbl_damen_rubbers_finished_completeness.sql",
        "tests/assert_int_ttbl_damen_player_id_map_full_coverage.sql",
        "tests/assert_stg_ttbl_damen_ties_rubber_counts_valid.sql",
    ):
        failures = db_connection.execute(_render_dbt_sql(test_rel)).fetchall()
        assert failures == [], f"{test_rel} returned unexpected failures: {failures}"

    # (f) Conflicting overlap bridge (name mismatch + 1:N cardinality) fails
    #     assert_stg_ttbl_damen_clicktt_player_bridge_valid loudly AND is blocked
    #     from auto-merging in int_ttbl_damen_player_id_map.
    conflict_legacy = {
        "meetingId": "16050999",
        "meetingReport": {
            "start_date": "2026-10-01T13:00:00+00:00",
            "team_home_id": "3080461",
            "team_home": "ttc berlin eastside",
            "team_guest_id": "3080481",
            "team_guest": "TTC 1946 Weinheim",
            "match": [
                {
                    "match_uuid": "uuid-conflict-r1",
                    "match_name": "1-2",
                    "game_type": "single",
                    "matches_home": 1,
                    "matches_guest": 0,
                    "sets_home": 3,
                    "sets_guest": 0,
                    "mm_player11": _legacy_player("NU999999", "Different", "Person"),
                    "mm_player21": _legacy_player("NU200002", "Chien", "Tung-Chuan"),
                }
            ],
        },
    }
    conflict_clicktt = {
        "schema_version": 1,
        "source": "click_tt",
        "meeting_id": "16050999",
        "season": "2026-2027",
        "competition_type": "ligen",
        "group_id": "518223",
        "championship": "DTTB 26/27",
        "is_login_gated": False,
        "is_stub_unplayed": False,
        "has_rubber_table": True,
        "header": {
            "home_team_name": "ttc berlin eastside",
            "away_team_name": "TTC 1946 Weinheim",
        },
        "rubbers": [
            {
                "rubber_index": 1,
                "match_name": "1-2",
                "game_type": "single",
                "home_players": [_clicktt_player("743103", "Xiaona", "Shan")],
                "away_players": [_clicktt_player("2999999", "Tung-Chuan", "Chien")],
                "sets_home": 3,
                "sets_guest": 0,
                "matches_home": 1,
                "matches_guest": 0,
                "home_wo": False,
                "guest_wo": False,
                "is_played": True,
            }
        ],
    }
    db_connection.execute(
        """
        insert into pg_temp.src_ttbl_damen__matches_raw
        values ('16050999', '2026-2027', '518223', 'ligen', 'done', %s::jsonb, 1, %s)
        """,
        (json.dumps(conflict_legacy), t_old),
    )
    db_connection.execute(
        """
        insert into pg_temp.src_ttbl_damen__clicktt_matches_raw
        values (
            '16050999', '2026-2027', '518223', 'ligen',
            'DTTB 26/27', 'done', %s::jsonb, '<html>c</html>', 1, %s
        )
        """,
        (json.dumps(conflict_clicktt), t_new),
    )
    _rebuild_dbt_models(db_connection)

    bridge_failures = db_connection.execute(
        _render_dbt_sql("tests/assert_stg_ttbl_damen_clicktt_player_bridge_valid.sql")
    ).fetchall()
    violations = {
        (r["clicktt_person_id"], r["nu_person_id"], r["violation"])
        for r in bridge_failures
    }
    assert ("clicktt:743103", "NU999999", "bridge_name_mismatch") in violations
    assert (
        "clicktt:743103",
        "NU100001",
        "bridge_clicktt_maps_to_multiple_nu",
    ) in violations

    # Ambiguous clicktt:743103 is now blocked from auto-merging.
    id_map_after = {
        r["person_id"]: r
        for r in db_connection.execute(
            "select * from pg_temp.int_ttbl_damen_player_id_map"
        ).fetchall()
    }
    assert (
        id_map_after["clicktt:743103"]["canonical_ttbl_damen_player_id"]
        == "clicktt:743103"
    )
    assert id_map_after["clicktt:743103"]["resolution_method"] == "direct"


def test_real_absent_html_fixtures_and_slot_parity_assertion(
    db_connection: Connection[Any],
) -> None:
    """Verify real absent-slot HTML fixtures through dbt SQL and slot parity errors."""
    _create_source_tables(db_connection)
    now = datetime(2027, 1, 10, 18, 0, tzinfo=UTC)

    db_connection.execute(
        """
        insert into pg_temp.src_ttbl_damen__group_targets
        values
            (
                '2026-2027', '518223', '26--27', 'ligen',
                '1._Bundesliga', '1. Bundesliga', 'RegularSeason', true
            ),
            (
                '2025-2026', '512477', '25--26', 'ligen',
                'Play-Off', 'Play-Off', 'PlayOff', false
            )
        """
    )

    doubles_absent = parse_clicktt_meeting_report(
        (_FIXTURES_DIR / "meeting_report_16050627_doubles_absent.html").read_text(
            encoding="utf-8"
        ),
        meeting_id="16050627",
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    singles_absent = parse_clicktt_meeting_report(
        (_FIXTURES_DIR / "meeting_report_15838448_singles_absent.html").read_text(
            encoding="utf-8"
        ),
        meeting_id="15838448",
        season="2025-2026",
        competition_type="ligen",
        group_id="512477",
        championship="DTTB 25/26",
    )

    with db_connection.cursor() as cur:
        cur.executemany(
            """
            insert into pg_temp.src_ttbl_damen__clicktt_matches_raw
            values (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
            """,
            [
                (
                    "16050627",
                    "2026-2027",
                    "518223",
                    "ligen",
                    "DTTB 26/27",
                    "done",
                    json.dumps(doubles_absent),
                    "<html>16050627</html>",
                    len(doubles_absent["rubbers"]),
                    now,
                ),
                (
                    "15838448",
                    "2025-2026",
                    "512477",
                    "ligen",
                    "DTTB 25/26",
                    "done",
                    json.dumps(singles_absent),
                    "<html>15838448</html>",
                    len(singles_absent["rubbers"]),
                    now,
                ),
            ],
        )

    _rebuild_dbt_models(db_connection)

    r_doubles = db_connection.execute(
        """
        select discipline, game_state, home_wo, guest_wo,
               away_player_1_id, away_player_2_id
        from pg_temp.stg_ttbl_damen__rubbers
        where meeting_id = '16050627' and rubber_index = 2
        """
    ).fetchone()
    assert r_doubles is not None
    assert r_doubles["discipline"] == "doubles"
    assert r_doubles["game_state"] == "Finished"
    assert r_doubles["guest_wo"] is True
    assert r_doubles["away_player_1_id"] is not None
    assert r_doubles["away_player_2_id"] is None

    # No absent placeholder may ever appear in stg_ttbl_damen__players.
    absent_players = db_connection.execute(
        """
        select * from pg_temp.stg_ttbl_damen__players
        where lower(coalesce(last_name, '')) = 'nicht anwesend'
           or person_id = 'NU74837'
        """
    ).fetchall()
    assert absent_players == []

    for test_rel in (
        "tests/assert_stg_ttbl_damen_rubbers_finished_completeness.sql",
        "tests/assert_int_ttbl_damen_player_id_map_full_coverage.sql",
        "tests/assert_stg_ttbl_damen_ties_rubber_counts_valid.sql",
    ):
        assert db_connection.execute(_render_dbt_sql(test_rel)).fetchall() == []

    # Now add a legacy match where slot 1 is populated while click-TT marks it absent:
    # assert_stg_ttbl_damen_clicktt_player_bridge_valid must flag slot parity error.
    db_connection.execute(
        """
        insert into pg_temp.src_ttbl_damen__matches_raw
        values (
            '19000001', '2026-2027', '518223', 'ligen', 'done',
            %s::jsonb, 1, %s
        )
        """,
        (
            json.dumps(
                {
                    "meetingId": "19000001",
                    "meetingReport": {
                        "team_home_id": "3080461",
                        "team_home": "Home",
                        "team_guest_id": "3080481",
                        "team_guest": "Away",
                        "match": [
                            {
                                "match_name": "1-2",
                                "game_type": "single",
                                "matches_home": 1,
                                "matches_guest": 0,
                                "sets_home": 3,
                                "sets_guest": 0,
                                "mm_player11": _legacy_player(
                                    "NU100001", "Xiaona", "Shan"
                                ),
                                "mm_player21": _legacy_player(
                                    "NU200002", "Chien", "Tung-Chuan"
                                ),
                            }
                        ],
                    },
                }
            ),
            now,
        ),
    )
    db_connection.execute(
        """
        insert into pg_temp.src_ttbl_damen__clicktt_matches_raw
        values (
            '19000001', '2026-2027', '518223', 'ligen', 'DTTB 26/27', 'done',
            %s::jsonb, '<html>parity</html>', 1, %s
        )
        """,
        (
            json.dumps(
                {
                    "schema_version": 1,
                    "source": "click_tt",
                    "meeting_id": "19000001",
                    "season": "2026-2027",
                    "competition_type": "ligen",
                    "group_id": "518223",
                    "championship": "DTTB 26/27",
                    "is_login_gated": False,
                    "is_stub_unplayed": False,
                    "has_rubber_table": True,
                    "header": {"home_team_name": "Home", "away_team_name": "Away"},
                    "rubbers": [
                        {
                            "rubber_index": 1,
                            "match_name": "1-2",
                            "game_type": "single",
                            "home_players": [
                                _clicktt_player("743103", "Xiaona", "Shan")
                            ],
                            "away_players": [
                                _clicktt_player(
                                    None,
                                    None,
                                    "nicht anwesend",
                                    club_id=None,
                                    is_absent=True,
                                )
                            ],
                            "sets_home": 3,
                            "sets_guest": 0,
                            "matches_home": 1,
                            "matches_guest": 0,
                            "home_wo": False,
                            "guest_wo": True,
                            "is_played": True,
                        }
                    ],
                }
            ),
            now,
        ),
    )
    _rebuild_dbt_models(db_connection)
    parity_rows = db_connection.execute(
        _render_dbt_sql("tests/assert_stg_ttbl_damen_clicktt_player_bridge_valid.sql")
    ).fetchall()
    assert any(
        r["meeting_id"] == "19000001"
        and r["side"] == "away"
        and r["violation"] == "clicktt_absent_but_legacy_populated"
        for r in parity_rows
    )
