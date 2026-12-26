"""Integration tests for ``ingest_korea`` tables, views, landers, and cooldowns."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_KOREA_KSOC_DIVISIONS,
    ENDPOINT_KOREA_KSOC_MATCH,
    ENDPOINT_KOREA_KTTP_PLAYER,
    ENDPOINT_KOREA_KTTP_RESULTS,
)
from tt_stats.korea.ksoc_divisions import pending_ksoc_divisions
from tt_stats.korea.ksoc_matches import pending_ksoc_matches
from tt_stats.korea.ksoc_rosters import pending_ksoc_rosters
from tt_stats.korea.ksoc_schedules import pending_ksoc_schedules
from tt_stats.korea.kttp_players import pending_kttp_players
from tt_stats.korea.kttp_results import pending_kttp_results
from tt_stats.korea.land import (
    KsocDivisionKey,
    KsocEventKey,
    KsocEventTarget,
    KsocMatchKey,
    KttpCompetitionKey,
    KttpCompetitionTarget,
    KttpPlayerKey,
    KttpTeamRosterRecord,
    land_discovery_targets,
    land_ksoc_divisions_chunk,
    land_ksoc_matches_chunk,
    land_ksoc_rosters_chunk,
    land_ksoc_schedules_chunk,
    land_kttp_players_chunk,
    land_kttp_results_chunk,
)

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _summary[KeyT](
    key: KeyT,
    *,
    received_count: int = 1,
    sha: str = _SHA_A,
    fetched_at: datetime | None = None,
    facts: dict[str, Any] | None = None,
) -> FetchSummary[KeyT]:
    return FetchSummary(
        key=key,
        reason="new",
        status_code=200,
        received_count=received_count,
        payload_sha256=sha,
        fetched_at=fetched_at or datetime.now(tz=UTC),
        error=None,
        facts=facts or {},
    )


def _ksoc_event(
    to_cd: str,
    *,
    name: str = "제79회 전국남녀종합탁구선수권대회 본선",
    family: str = "nationals",
    start: date | None,
    end: date | None,
    is_finals_split: bool = False,
    is_active: bool = True,
    exclusion_reason: str | None = None,
) -> KsocEventTarget:
    return KsocEventTarget(
        to_cd=to_cd,
        event_name_ko=name,
        competition_family=family,  # type: ignore[arg-type]
        edition_number=79,
        is_finals_split=is_finals_split,
        start_date=start,
        end_date=end,
        venue_ko="충북, 제천",
        is_active=is_active,
        exclusion_reason=exclusion_reason,
        raw_row={"to_cd": to_cd, "event_name_ko": name},
    )


def test_ksoc_pending_views_utc_boundaries_non_utc_timezone_and_empty_guards(
    db_connection: Connection[Any],
) -> None:
    """Verify all 4 KSOC pending views, inverted dates, non-UTC TZ, and empty guards."""
    today = datetime.now(tz=UTC).date()
    now = datetime.now(tz=UTC)
    d_minus_7 = today - timedelta(days=7)
    d_minus_8 = today - timedelta(days=8)
    d_plus_30 = today + timedelta(days=30)

    events = [
        # Active event right at +7 grace boundary with INVERTED end_date < start_date!
        _ksoc_event(
            "202616188",
            name="제80회 전국남녀종합탁구선수권대회 본선",
            start=d_minus_7,
            end=d_minus_7 - timedelta(days=3),
            is_finals_split=True,
        ),
        # Settled historical event (+8 boundary)
        _ksoc_event(
            "202514180",
            name="제79회 전국남녀종합탁구선수권대회 본선",
            start=d_minus_8 - timedelta(days=3),
            end=d_minus_8,
            is_finals_split=True,
        ),
        # 102nd NSF (youth-only, will be deactivated on 0 senior singles)
        _ksoc_event(
            "202106461",
            name="제102회 전국체육대회",
            family="national_sports_festival",
            start=date(2021, 10, 9),
            end=date(2021, 10, 13),
        ),
        # Future event (>7d out) -> MUST NOT enter pending queues yet
        _ksoc_event(
            "202799999",
            name="제81회 전국남녀종합탁구선수권대회",
            start=d_plus_30,
            end=d_plus_30 + timedelta(days=4),
        ),
    ]
    land_discovery_targets(db_connection, events)

    div_q = {k.to_cd: r for k, r in pending_ksoc_divisions(db_connection)}
    assert div_q == {"202616188": "new", "202514180": "new", "202106461": "new"}
    assert "202799999" not in div_q

    roster_q = {k.to_cd: r for k, r in pending_ksoc_rosters(db_connection)}
    assert roster_q == {"202616188": "new", "202514180": "new", "202106461": "new"}

    divs_202616188 = {
        "to_cd": "202616188",
        "divisions": [
            {
                "kind_cd": "A",
                "detail_class_cd": "09A11",
                "division_name_ko": "개인전",
                "gender": "M",
                "is_active": True,
                "exclusion_reason": None,
                "raw_division": {"DETAIL_CLASS_CD": "09A11"},
            },
            {
                "kind_cd": "A",
                "detail_class_cd": "09A12",
                "division_name_ko": "개인복식",
                "gender": None,
                "is_active": False,
                "exclusion_reason": "doubles_excluded",
                "raw_division": {"DETAIL_CLASS_CD": "09A12"},
            },
        ],
    }
    divs_202514180 = {
        "to_cd": "202514180",
        "divisions": [
            {
                "kind_cd": "A",
                "detail_class_cd": "09A11",
                "division_name_ko": "개인전",
                "gender": "M",
                "is_active": True,
                "exclusion_reason": None,
                "raw_division": {"DETAIL_CLASS_CD": "09A11"},
            }
        ],
    }
    divs_202106461 = {
        "to_cd": "202106461",
        "divisions": [
            {
                "kind_cd": "1",
                "detail_class_cd": "09111",
                "division_name_ko": "남자고등부",
                "gender": None,
                "is_active": False,
                "exclusion_reason": "non_senior_or_other_division",
                "raw_division": {"DETAIL_CLASS_CD": "09111"},
            }
        ],
    }

    land_ksoc_divisions_chunk(
        db_connection,
        [
            (
                _summary(
                    KsocEventKey("202616188"),
                    received_count=1,
                    fetched_at=now - timedelta(hours=13),
                ),
                divs_202616188,
            ),
            (
                _summary(
                    KsocEventKey("202514180"),
                    received_count=1,
                    fetched_at=now,
                ),
                divs_202514180,
            ),
            (
                _summary(
                    KsocEventKey("202106461"),
                    received_count=0,
                    fetched_at=now,
                    facts={"deactivate_reason": "no_senior_singles_divisions"},
                ),
                divs_202106461,
            ),
        ],
    )

    # Empty overwrite of populated divisions MUST be blocked
    blocked_divs = land_ksoc_divisions_chunk(
        db_connection,
        [
            (
                _summary(KsocEventKey("202514180"), received_count=0, sha=_SHA_B),
                {"to_cd": "202514180", "divisions": []},
            )
        ],
    )
    assert blocked_divs == [KsocEventKey("202514180")]

    # Re-running discovery MUST keep 202106461 deactivated (post-discovery reason),
    # while a discovery-time 'missing_date' exclusion re-activates once dated!
    land_discovery_targets(
        db_connection,
        [
            *events,
            _ksoc_event(
                "202500001",
                start=None,
                end=None,
                is_active=False,
                exclusion_reason="missing_date",
            ),
        ],
    )
    land_discovery_targets(
        db_connection,
        [
            _ksoc_event(
                "202500001",
                start=date(2025, 5, 1),
                end=date(2025, 5, 5),
                is_active=True,
                exclusion_reason=None,
            )
        ],
    )
    reactivated_row = db_connection.execute(
        """
        SELECT is_active, exclusion_reason
        FROM ingest_korea.ksoc_event_targets
        WHERE to_cd = '202500001';
        """
    ).fetchone()
    assert reactivated_row == {"is_active": True, "exclusion_reason": None}

    # Recent empty succeeded division fetch throttles 'new' for 12h
    db_connection.execute(
        """
        INSERT INTO ingest_korea.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (%s, '202500001', 'succeeded', %s, %s, 200, 0);
        """,
        (
            ENDPOINT_KOREA_KSOC_DIVISIONS,
            now - timedelta(hours=1),
            now - timedelta(hours=1),
        ),
    )

    # Test under non-UTC session TimeZone!
    db_connection.execute("SET TIME ZONE 'America/Los_Angeles';")
    try:
        div_q_after = {k.to_cd: r for k, r in pending_ksoc_divisions(db_connection)}
    finally:
        db_connection.execute("SET TIME ZONE 'UTC';")
    assert div_q_after == {"202616188": "grace_window"}

    # Schedules pending only includes active senior singles (09A11),
    # never 09A12 or 09111.
    sched_q = {k for k, _ in pending_ksoc_schedules(db_connection)}
    assert sched_q == {
        KsocDivisionKey("202616188", "A", "09A11"),
        KsocDivisionKey("202514180", "A", "09A11"),
    }

    # Land schedules with 1 played T match, 1 played L match, and 1 unplayed stub
    sched_payload = {
        "to_cd": "202514180",
        "kind_cd": "A",
        "detail_class_cd": "09A11",
        "search_vo": {"classCd": "09", "toCd": "202514180"},
        "matches": [
            {
                "gubun": "T",
                "match_slot_key": "099000",
                "pcnt_gbn": "I",
                "rh_cd": "099000",
                "round_label_ko": "결승",
                "is_unplayed_stub": False,
            },
            {
                "gubun": "L",
                "match_slot_key": "1:1:1",
                "pcnt_gbn": "I",
                "nsl_round": "1",
                "group_cd": "1",
                "game_cd": "1",
                "round_label_ko": "A조",
                "is_unplayed_stub": False,
            },
            {
                "gubun": "T",
                "match_slot_key": "097004",
                "pcnt_gbn": "I",
                "rh_cd": "097004",
                "round_label_ko": "8강 4",
                "is_unplayed_stub": True,
            },
        ],
    }
    land_ksoc_schedules_chunk(
        db_connection,
        [
            (
                _summary(
                    KsocDivisionKey("202514180", "A", "09A11"),
                    received_count=3,
                    fetched_at=now,
                ),
                sched_payload,
            )
        ],
    )

    # Empty schedule overwrite blocked
    blocked_sched = land_ksoc_schedules_chunk(
        db_connection,
        [
            (
                _summary(
                    KsocDivisionKey("202514180", "A", "09A11"),
                    received_count=0,
                    sha=_SHA_B,
                ),
                {
                    "to_cd": "202514180",
                    "kind_cd": "A",
                    "detail_class_cd": "09A11",
                    "search_vo": {},
                    "matches": [],
                },
            )
        ],
    )
    assert blocked_sched == [KsocDivisionKey("202514180", "A", "09A11")]

    # ksoc_matches_pending excludes is_unplayed_stub=true (097004)
    matches_q = list(pending_ksoc_matches(db_connection))
    assert {k.entity_key for k, _ in matches_q} == {
        "202514180:09A11:T:099000",
        "202514180:09A11:L:1:1:1",
    }

    # Land match fetched BEFORE d_minus_8 + 7 -> stale_after_end!
    # Land match fetched AFTER d_minus_8 + 7 (now) -> settled!
    stale_ts = datetime(
        (d_minus_8 + timedelta(days=7)).year,
        (d_minus_8 + timedelta(days=7)).month,
        (d_minus_8 + timedelta(days=7)).day,
        23,
        0,
        tzinfo=UTC,
    )
    m_key_t = KsocMatchKey("202514180", "A", "09A11", "T", "099000", rh_cd="099000")
    m_key_l = KsocMatchKey(
        "202514180",
        "A",
        "09A11",
        "L",
        "1:1:1",
        nsl_round="1",
        group_cd="1",
        game_cd="1",
    )
    sample_match = {
        "to_cd": "202514180",
        "detail_class_cd": "09A11",
        "gubun": "T",
        "match_slot_key": "099000",
        "p1_result_tag": "승",
        "p2_result_tag": "패",
        "sets": [{"game_number": 1, "p1_points": 11, "p2_points": 8}],
    }
    land_ksoc_matches_chunk(
        db_connection,
        [
            (_summary(m_key_t, received_count=1, fetched_at=stale_ts), sample_match),
            (
                _summary(m_key_l, received_count=1, fetched_at=now),
                {**sample_match, "gubun": "L", "match_slot_key": "1:1:1"},
            ),
        ],
    )
    # Empty overwrite on match blocked
    blocked_match = land_ksoc_matches_chunk(
        db_connection,
        [(_summary(m_key_l, received_count=0, sha=_SHA_B), {"sets": []})],
    )
    assert blocked_match == [m_key_l]

    # Check exact UTC date boundary under Asia/Seoul (+9) where 23:00 UTC is next day!
    db_connection.execute("SET TIME ZONE 'Asia/Seoul';")
    try:
        matches_after = {
            k.entity_key: r for k, r in pending_ksoc_matches(db_connection)
        }
    finally:
        db_connection.execute("SET TIME ZONE 'UTC';")
    assert matches_after == {"202514180:09A11:T:099000": "stale_after_end"}

    # Roster empty overwrite guard + cooldown check
    land_ksoc_rosters_chunk(
        db_connection,
        [
            (
                _summary(KsocEventKey("202514180"), received_count=1, fetched_at=now),
                {"to_cd": "202514180", "athletes": [{"id_no": "201603007855"}]},
            )
        ],
    )
    assert land_ksoc_rosters_chunk(
        db_connection,
        [
            (
                _summary(KsocEventKey("202514180"), received_count=0, sha=_SHA_B),
                {"to_cd": "202514180", "athletes": []},
            )
        ],
    ) == [KsocEventKey("202514180")]

    # Cooldown suppresses failing match entity
    db_connection.execute(
        """
        INSERT INTO ingest_korea.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status, error
        )
        VALUES (%s, '202514180:09A11:T:099000', 'failed', %s, %s, 500, 'HTTP 500');
        """,
        (
            ENDPOINT_KOREA_KSOC_MATCH,
            now - timedelta(minutes=2),
            now - timedelta(minutes=1),
        ),
    )
    assert pending_ksoc_matches(db_connection) == []
    assert ENDPOINT_KOREA_KSOC_DIVISIONS == "korea_ksoc_divisions"


def test_kttp_pending_views_cooldowns_and_empty_guards(
    db_connection: Connection[Any],
) -> None:
    """Verify KTTP pending views, year-end settle rule, 90d refresh, and cooldowns."""
    now = datetime.now(tz=UTC)
    cur_year = now.year
    prev_year = cur_year - 1

    comps = [
        KttpCompetitionTarget(
            competition_key="23-T",
            competition_num=23,
            competition_type="T",
            competition_year=prev_year,
            competition_name_ko="Prior Year Final",
            is_active=True,
            exclusion_reason=None,
            raw_competition={"wr_id": "23"},
        ),
        KttpCompetitionTarget(
            competition_key="22-T",
            competition_num=22,
            competition_type="T",
            competition_year=prev_year,
            competition_name_ko="Prior Year Series 2",
            is_active=True,
            exclusion_reason=None,
            raw_competition={"wr_id": "22"},
        ),
        KttpCompetitionTarget(
            competition_key="35-T",
            competition_num=35,
            competition_type="T",
            competition_year=cur_year,
            competition_name_ko="Current Year Finals",
            is_active=True,
            exclusion_reason=None,
            raw_competition={"wr_id": "35"},
        ),
        KttpCompetitionTarget(
            competition_key="33-T",
            competition_num=33,
            competition_type="T",
            competition_year=cur_year,
            competition_name_ko="Current Year Series 3",
            is_active=True,
            exclusion_reason=None,
            raw_competition={"wr_id": "33"},
        ),
        KttpCompetitionTarget(
            competition_key="50-T",
            competition_num=50,
            competition_type="T",
            competition_year=cur_year,
            competition_name_ko="뉴테스트 토너먼트",
            is_active=False,
            exclusion_reason="test_competition",
            raw_competition={"wr_id": "50"},
        ),
    ]
    rosters = [
        # Older snapshot year where wr_id 643 was on team 161 (tests multi-year dedupe!)
        KttpTeamRosterRecord(
            snapshot_year=prev_year,
            team_id=161,
            gender="M",
            team_name_ko="미래에셋증권",
            payload={
                "snapshot_year": prev_year,
                "team_id": 161,
                "gender": "M",
                "team_name_ko": "미래에셋증권",
                "players": [
                    {"wr_id": 643, "name_ko": "장우진", "team_id": 161, "gender": "M"},
                ],
            },
            payload_sha256=_SHA_A,
            received_count=1,
            fetched_at=now - timedelta(days=200),
        ),
        KttpTeamRosterRecord(
            snapshot_year=cur_year,
            team_id=163,
            gender="M",
            team_name_ko="세아",
            payload={
                "snapshot_year": cur_year,
                "team_id": 163,
                "gender": "M",
                "team_name_ko": "세아",
                "players": [
                    {"wr_id": 643, "name_ko": "장우진", "team_id": 163, "gender": "M"},
                    {"wr_id": 554, "name_ko": "장한재", "team_id": 163, "gender": "M"},
                    {"wr_id": 555, "name_ko": "김병현", "team_id": 163, "gender": "M"},
                    {"wr_id": 556, "name_ko": "이승수", "team_id": 163, "gender": "M"},
                ],
            },
            payload_sha256=_SHA_A,
            received_count=4,
            fetched_at=now,
        ),
    ]
    _, _, landed_rosters = land_discovery_targets(db_connection, [], comps, rosters)
    assert landed_rosters == 2

    # Empty team roster overwrite MUST be blocked and return net landed count 0!
    _, _, blocked_rosters = land_discovery_targets(
        db_connection,
        [],
        [],
        [
            KttpTeamRosterRecord(
                snapshot_year=cur_year,
                team_id=163,
                gender="M",
                team_name_ko="세아",
                payload={"players": []},
                payload_sha256=_SHA_B,
                received_count=0,
                fetched_at=now,
            )
        ],
    )
    assert blocked_rosters == 0

    # Prior year 23-T fetched AFTER Jan 7 -> settled;
    # 22-T fetched ON Jan 7 -> stale_after_year_end.
    # Current year 35-T fetched 7h ago -> current_year_stale;
    # 33-T fetched 1h ago -> throttled. 50-T inactive -> never pending.
    on_jan_7 = datetime(cur_year, 1, 7, 23, 30, tzinfo=UTC)
    after_jan_7 = datetime(cur_year, 1, 8, 1, 0, tzinfo=UTC)
    sample_res = {"cards": [{"card_key": "23-T:83:4-1"}]}

    k23 = KttpCompetitionKey("23-T", 23, "T", prev_year, "Prior Year Final")
    k22 = KttpCompetitionKey("22-T", 22, "T", prev_year, "Prior Year Series 2")
    k35 = KttpCompetitionKey("35-T", 35, "T", cur_year, "Current Year Finals")
    k33 = KttpCompetitionKey("33-T", 33, "T", cur_year, "Current Year Series 3")

    land_kttp_results_chunk(
        db_connection,
        [
            (_summary(k23, received_count=1, fetched_at=after_jan_7), sample_res),
            (_summary(k22, received_count=1, fetched_at=on_jan_7), sample_res),
            (
                _summary(k35, received_count=1, fetched_at=now - timedelta(hours=7)),
                sample_res,
            ),
            (
                _summary(k33, received_count=1, fetched_at=now - timedelta(hours=1)),
                sample_res,
            ),
        ],
    )

    # Empty overwrite blocked on 23-T
    assert land_kttp_results_chunk(
        db_connection,
        [(_summary(k23, received_count=0, sha=_SHA_B), {"cards": []})],
    ) == [k23]

    # Verify Jan 1-7 grace-window behavior vs post-Jan-7 settle rule cleanly
    expected_22_reason = (
        "grace_window" if now.date() <= date(cur_year, 1, 7) else "stale_after_year_end"
    )
    db_connection.execute("SET TIME ZONE 'Asia/Seoul';")
    try:
        res_q = {k.competition_key: r for k, r in pending_kttp_results(db_connection)}
    finally:
        db_connection.execute("SET TIME ZONE 'UTC';")
    if now.date() <= date(cur_year, 1, 7):
        # On Jan 1-7, freshly fetched (<6h) prior-year comp is throttled!
        assert "35-T" in res_q
        assert "33-T" not in res_q
    else:
        assert res_q == {
            "22-T": expected_22_reason,
            "35-T": "current_year_stale",
        }

    # Players pending:
    # - 643 old (>90d) -> refresh_90d AND deduped to latest team_id=163 (not 161!)
    # - 554 fresh -> settled
    # - 555 unlanded -> new
    # - 556 empty fetched 25h ago -> empty_retry (while <24h stays throttled)
    land_kttp_players_chunk(
        db_connection,
        [
            (
                _summary(
                    KttpPlayerKey(643, 163, "M"),
                    received_count=1,
                    fetched_at=now - timedelta(days=95),
                ),
                {"wr_id": 643, "name_ko": "장우진", "height_cm": 173},
            ),
            (
                _summary(
                    KttpPlayerKey(554, 163, "M"),
                    received_count=1,
                    fetched_at=now,
                ),
                {"wr_id": 554, "name_ko": "장한재", "height_cm": 173},
            ),
            (
                _summary(
                    KttpPlayerKey(556, 163, "M"),
                    received_count=0,
                    fetched_at=now - timedelta(hours=25),
                ),
                {"wr_id": 556, "name_ko": None},
            ),
        ],
    )
    pending_players = list(pending_kttp_players(db_connection))
    players_q = {k.wr_id: r for k, r in pending_players}
    assert players_q == {643: "refresh_90d", 555: "new", 556: "empty_retry"}
    # Multi-year dedupe picked latest snapshot_year (team_id=163, NOT 161) for wr_id 643
    p643_keys = [k for k, _ in pending_players if k.wr_id == 643]
    assert p643_keys == [KttpPlayerKey(643, 163, "M")]

    # Cooldown backoff tiers (1h / 4h / 24h / 7d), >7d expiry, and recovery reset
    db_connection.execute(
        """
        INSERT INTO ingest_korea.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status, error
        )
        VALUES (%s, '555', 'failed', %s, %s, 503, 'old expired failure');
        """,
        (
            ENDPOINT_KOREA_KTTP_PLAYER,
            now - timedelta(days=8, minutes=1),
            now - timedelta(days=8),
        ),
    )
    assert 555 in {k.wr_id for k, _ in pending_kttp_players(db_connection)}

    expected_tiers = [
        (1, timedelta(hours=1)),
        (2, timedelta(hours=4)),
        (3, timedelta(hours=24)),
        (4, timedelta(days=7)),
    ]
    for fail_idx, expected_backoff in expected_tiers:
        mins_ago = 10 - fail_idx
        db_connection.execute(
            """
            INSERT INTO ingest_korea.ingest_runs (
                endpoint, entity_key, status, started_at,
                finished_at, http_status, error
            )
            VALUES (%s, '555', 'failed', %s, %s, 503, 'HTTP 503');
            """,
            (
                ENDPOINT_KOREA_KTTP_PLAYER,
                now - timedelta(minutes=mins_ago + 1),
                now - timedelta(minutes=mins_ago),
            ),
        )
        cd = db_connection.execute(
            """
            SELECT failure_count, retry_after - last_failed_at AS backoff
            FROM ingest_korea.ingest_run_cooldowns
            WHERE endpoint = %s AND entity_key = '555';
            """,
            (ENDPOINT_KOREA_KTTP_PLAYER,),
        ).fetchone()
        assert cd is not None
        assert cd["failure_count"] == fail_idx
        assert cd["backoff"] == expected_backoff
    assert 555 not in {k.wr_id for k, _ in pending_kttp_players(db_connection)}

    db_connection.execute(
        """
        INSERT INTO ingest_korea.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status
        )
        VALUES (%s, '555', 'succeeded', %s, %s, 200);
        """,
        (ENDPOINT_KOREA_KTTP_PLAYER, now, now),
    )
    assert 555 in {k.wr_id for k, _ in pending_kttp_players(db_connection)}
    assert ENDPOINT_KOREA_KTTP_RESULTS == "korea_kttp_results"
