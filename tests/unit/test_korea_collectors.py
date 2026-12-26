"""Unit tests for Korea collectors, check_payload validators, and payload counters."""

from __future__ import annotations

from datetime import date

import pytest

from tt_stats.core.collector import PayloadShapeError
from tt_stats.korea.discover import build_ksoc_event_targets
from tt_stats.korea.ksoc_divisions import check_payload as check_divisions
from tt_stats.korea.ksoc_matches import check_payload as check_match
from tt_stats.korea.ksoc_rosters import check_payload as check_roster
from tt_stats.korea.ksoc_schedules import check_payload as check_schedule
from tt_stats.korea.kttp_players import check_payload as check_kttp_player
from tt_stats.korea.kttp_results import check_payload as check_kttp_results
from tt_stats.korea.land import (
    KsocDivisionKey,
    KsocEventKey,
    KsocMatchKey,
    KttpCompetitionKey,
    KttpPlayerKey,
    count_ksoc_match_detail,
    count_kttp_player_profile,
    has_nonzero_score,
)


def test_has_nonzero_score_uniform_unscored_handling() -> None:
    for unscored in (
        None,
        "",
        "   ",
        "0",
        "00",
        "-",
        "\u2014",
        "\u2013",
        0,
        False,
        True,
    ):
        assert has_nonzero_score(unscored) is False
    for scored in ("1", "3", 3, "WO"):
        assert has_nonzero_score(scored) is True


def test_ksoc_divisions_check_payload_deactivates_zero_senior_singles_event() -> None:
    # 102nd NSF (202106461) has youth divisions only -> deactivate cleanly!
    key = KsocEventKey(to_cd="202106461", effective_end_date=date(2021, 10, 13))
    checked = check_divisions(
        key,
        {
            "to_cd": "202106461",
            "kind_codes": ["1", "4"],
            "divisions": [
                {
                    "to_cd": "202106461",
                    "kind_cd": "1",
                    "detail_class_cd": "09111",
                    "division_name_ko": "남자고등부",
                    "gender": None,
                    "is_active": False,
                    "exclusion_reason": "non_senior_or_other_division",
                }
            ],
        },
        today_utc=date(2026, 12, 26),
    )
    assert checked.received_count == 0
    assert checked.facts["deactivate_reason"] == "no_senior_singles_divisions"

    # Ongoing/upcoming event with non-senior divisions only MUST NOT be deactivated yet!
    ongoing_key = KsocEventKey(to_cd="202699999", effective_end_date=date(2026, 12, 29))
    ongoing = check_divisions(
        ongoing_key,
        {
            "to_cd": "202699999",
            "kind_codes": ["1"],
            "divisions": [
                {
                    "to_cd": "202699999",
                    "kind_cd": "1",
                    "detail_class_cd": "09111",
                    "division_name_ko": "남자고등부",
                    "gender": None,
                    "is_active": False,
                    "exclusion_reason": "non_senior_or_other_division",
                }
            ],
        },
        today_utc=date(2026, 12, 26),
    )
    assert ongoing.received_count == 0
    assert "deactivate_reason" not in ongoing.facts

    # Upcoming event with 0 divisions posted yet must NOT be deactivated!
    upcoming_key = KsocEventKey(to_cd="202700001", effective_end_date=date(2027, 1, 10))
    upcoming = check_divisions(
        upcoming_key,
        {"to_cd": "202700001", "kind_codes": [], "divisions": []},
        today_utc=date(2026, 12, 26),
    )
    assert upcoming.received_count == 0
    assert "deactivate_reason" not in upcoming.facts


def test_ksoc_schedule_match_and_roster_check_payloads() -> None:
    s_key = KsocDivisionKey(to_cd="202514180", kind_cd="A", detail_class_cd="09A11")
    s_checked = check_schedule(
        s_key,
        {
            "to_cd": "202514180",
            "kind_cd": "A",
            "detail_class_cd": "09A11",
            "search_vo": {"classCd": "09"},
            "matches": [
                {"gubun": "T", "match_slot_key": "099000", "is_unplayed_stub": False},
                {"gubun": "T", "match_slot_key": "097004", "is_unplayed_stub": True},
            ],
        },
    )
    assert s_checked.error is None
    assert s_checked.received_count == 2
    assert s_checked.facts["played_matches"] == 1

    m_key = KsocMatchKey(
        to_cd="202514180",
        kind_cd="A",
        detail_class_cd="09A11",
        gubun="T",
        match_slot_key="099000",
        rh_cd="099000",
    )
    m_checked = check_match(
        m_key,
        {
            "to_cd": "202514180",
            "detail_class_cd": "09A11",
            "gubun": "T",
            "match_slot_key": "099000",
            "p1_id_no": "201307000781",
            "p2_id_no": "201203008748",
            "p1_result_tag": "승",
            "p2_result_tag": "패",
            "p1_sets_raw": "3",
            "p2_sets_raw": "0",
            "reason_code_ko": "",
            "sets": [{"game_number": 1, "p1_points": 11, "p2_points": 8}],
        },
    )
    assert m_checked.error is None
    assert m_checked.received_count == 1
    assert (
        count_ksoc_match_detail(
            {"p1_sets_raw": "-", "p2_sets_raw": "00", "reason_code_ko": "-", "sets": []}
        )
        == 0
    )

    r_key = KsocEventKey(to_cd="202514180")
    r_checked = check_roster(
        r_key,
        {
            "to_cd": "202514180",
            "athletes": [{"id_no": "201603007855", "name_ko": "이연수"}],
        },
    )
    assert r_checked.error is None
    assert r_checked.received_count == 1


def test_kttp_results_and_player_check_payloads() -> None:
    c_key = KttpCompetitionKey(
        competition_key="23-T",
        competition_num=23,
        competition_type="T",
        competition_year=2025,
        competition_name_ko="2025 Final",
    )
    c_checked = check_kttp_results(
        c_key,
        {
            "competition_key": "23-T",
            "total_count": 2,
            "cards": [
                {"card_key": "23-T:83:4-1", "is_doubles": False},
                {"card_key": "23-T:87:4-1", "is_doubles": True},
            ],
        },
    )
    assert c_checked.error is None
    assert c_checked.received_count == 2
    assert c_checked.facts == {"singles_cards": 1, "doubles_cards": 1}

    with pytest.raises(PayloadShapeError, match="len\\(cards\\)"):
        check_kttp_results(
            c_key,
            {"competition_key": "23-T", "total_count": 5, "cards": []},
        )

    p_key = KttpPlayerKey(wr_id=643, team_id=163, gender="M")
    p_payload = {
        "wr_id": 643,
        "name_ko": "장우진",
        "team_name_ko": "세아",
        "dob": "1995-09-10",
        "height_cm": 173,
    }
    p_checked = check_kttp_player(p_key, p_payload)
    assert p_checked.received_count == 1
    assert p_checked.facts == {"has_dob": True, "has_height": True}
    # Never leak exact DOB into logged facts!
    assert "1995-09-10" not in str(p_checked.facts)
    assert count_kttp_player_profile({"name_ko": "장우진"}) == 0


def test_discover_build_ksoc_event_targets_filters_2021_plus() -> None:
    targets = build_ksoc_event_targets(
        [
            {
                "to_cd": "202514180",
                "event_name_ko": "제79회 전국남녀종합탁구선수권대회 본선",
                "start_date": "2026-01-21",
                "end_date": "2026-01-27",
                "venue_ko": "충북, 제천",
            },
            {
                "to_cd": "201900001",
                "event_name_ko": "제73회 전국남녀종합탁구선수권대회",
                "start_date": "2019-12-10",
                "end_date": "2019-12-15",
                "venue_ko": "충북",
            },
        ],
        start_year=2021,
    )
    assert [t.to_cd for t in targets] == ["202514180"]
    assert targets[0].competition_family == "nationals"
    assert targets[0].is_finals_split is True
