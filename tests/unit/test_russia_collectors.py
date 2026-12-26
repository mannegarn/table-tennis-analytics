"""Unit tests for ``russia`` discovery, payload checks, and landing counters."""

from __future__ import annotations

from datetime import date

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.collector import PayloadShapeError
from tt_stats.russia.discover import (
    build_fntr_event_targets,
    build_plnt_targets,
    parse_positive_int_arg,
    parse_season_arg,
)
from tt_stats.russia.fntr_details import check_payload as check_details_payload
from tt_stats.russia.fntr_game_pages import check_payload as check_game_page_payload
from tt_stats.russia.fntr_meetings import check_payload as check_meetings_payload
from tt_stats.russia.fntr_participants import (
    check_payload as check_participants_payload,
)
from tt_stats.russia.fntr_players import check_payload as check_player_payload
from tt_stats.russia.fntr_schedules import check_payload as check_schedule_payload
from tt_stats.russia.land import (
    FntrDisciplineKey,
    FntrEventKey,
    FntrGamePageKey,
    FntrMeetingsKey,
    FntrScheduleKey,
    PlntKey,
    count_fntr_game_page_sets,
    count_fntr_schedule_items,
    count_plnt_results_items,
    extract_fntr_senior_disciplines,
)
from tt_stats.russia.plnt_results import check_payload as check_plnt_payload


def test_build_plnt_targets_scope_and_current_season_preservation() -> None:
    filters = {
        "season_filter": {
            "selected_id": 35,
            "items": [
                {"id": 35, "name": "2026-2027"},
                {"id": 34, "name": "2025-2026"},
                {"id": 24, "name": "2024-2025"},
                {"id": 23, "name": "2023-2024"},
                {"id": 16, "name": "2022-2023"},
                {"id": 14, "name": "2021-2022"},
                {"id": 13, "name": "2020-2021"},
                {"id": 3, "name": "2019-2020"},
            ],
        },
        "league_filter": {
            "selected_id": 1,
            "items": [
                {"id": 1, "name": "Премьер-лига"},
                {"id": 2, "name": "Супер лига"},
                {"id": 3, "name": 'Высшая лига "A"'},
            ],
        },
        "gender_filter": {
            "selected_id": 1,
            "items": [
                {"id": 1, "name": "Мужской"},
                {"id": 2, "name": "Женский"},
            ],
        },
    }

    targets = build_plnt_targets(filters, start_year=2021, league_ids=(1, 2))
    # 6 seasons (14,16,23,24,34,35) x 2 leagues x 2 sexes = 24 targets
    assert len(targets) == 24
    assert {t.season_id for t in targets} == {14, 16, 23, 24, 34, 35}
    assert {t.league_id for t in targets} == {1, 2}
    assert {t.season_id for t in targets if t.is_current_season} == {35}

    # Filtered run must NOT mark historical season 2022-2023 as current
    filtered = build_plnt_targets(
        filters,
        start_year=2021,
        league_ids=(1, 2),
        seasons_filter=["2022-2023"],
    )
    assert len(filtered) == 4
    assert all(not t.is_current_season for t in filtered)

    # Partial typo in --seasons must fail loudly rather than silently dropping it
    with pytest.raises(ValueError, match="2099-2100"):
        build_plnt_targets(
            filters,
            start_year=2021,
            league_ids=(1, 2),
            seasons_filter=["2022-2023", "2099-2100"],
        )

    assert parse_season_arg("2025-2026") == "2025-2026"
    assert parse_season_arg("34") == "34"
    assert parse_positive_int_arg("738") == 738


def test_build_fntr_event_targets_filters_and_validates() -> None:
    catalog = [
        {
            "id": 738,
            "title": "Чемпионат России 2025",
            "start_date": "2025-03-17",
            "finish_date": "2025-03-23",
            "city": "Казань",
            "level": "Всероссийский",
            "age_groups": [{"name": "Мужчины, женщины"}],
        },
        {
            "id": 628,
            "title": "Премьер-лига 4 тур",
            "start_date": "2026-03-12",
            "is_kc_champ": True,
        },
    ]
    events = build_fntr_event_targets(catalog, start_year=2021)
    assert [ev.championship_id for ev in events] == [738]
    assert events[0].event_family == "russian_championships"

    with pytest.raises(ValueError, match="Unknown or out-of-scope"):
        build_fntr_event_targets(catalog, start_year=2021, event_ids=[9999])

    # Duplicate id fails loudly
    with pytest.raises(ApiPayloadError, match="duplicate id=738"):
        build_fntr_event_targets([catalog[0], catalog[0]], start_year=2021)


def test_extract_fntr_senior_disciplines_and_details_shell_deactivation() -> None:
    payload_1333 = {
        "id": 1333,
        "start_date": "2026-04-27",
        "finish_date": "2026-05-03",
        "age_group_disciplines": [
            {
                "id": 1,
                "name": "Мужчины, женщины",
                "participants": [
                    {"id": 2957, "name": "Командный разряд"},
                    {"id": 2958, "name": "Мужчины Одиночный"},
                    {"id": 2959, "name": "Женщины Одиночный"},
                    {"id": 2960, "name": "Мужчины Парный"},
                ],
                "group_stage": [
                    {"id": 2958, "name": "Мужчины Одиночный"},
                ],
                "final_stage": [
                    {
                        "id": 2957,
                        "name": "Командный разряд",
                        "stages": [
                            {
                                "id": 6187,
                                "name": "Командные соревнования",
                                "place_from": 1,
                                "place_to": 16,
                                "order": 1,
                                "is_group_stage": False,
                            }
                        ],
                    },
                    {
                        "id": 2958,
                        "name": "Мужчины Одиночный",
                        "stages": [
                            {
                                "id": 6200,
                                "name": "Финал",
                                "place_from": 1,
                                "place_to": 32,
                                "order": 1,
                                "is_group_stage": False,
                            },
                            {
                                "id": 6201,
                                "name": "Утешительный",
                                "place_from": 33,
                                "place_to": 64,
                                "order": 2,
                                "is_group_stage": False,
                            },
                        ],
                    },
                ],
            },
            # Youth age group must be completely ignored
            {
                "id": 2,
                "name": "Юниоры до 20 лет",
                "participants": [{"id": 9999, "name": "Мужчины Одиночный"}],
            },
        ],
    }

    disciplines = extract_fntr_senior_disciplines(1333, payload_1333)
    by_id = {d.discipline_id: d for d in disciplines}
    assert set(by_id) == {2957, 2958, 2959, 2960}
    assert by_id[2957].discipline_kind == "mixed_team"
    assert by_id[2957].is_active is False
    assert by_id[2957].exclusion_reason == "mixed_team_excluded"
    assert by_id[2958].discipline_kind == "mens_singles"
    assert by_id[2958].is_active is True
    assert by_id[2958].has_group_stage is True
    assert [s["stage_id"] for s in by_id[2958].final_stages] == [6200, 6201]
    assert by_id[2960].is_active is False
    assert by_id[2960].exclusion_reason == "doubles_excluded"

    # Historical empty shell (2023 id=116) -> deactivated when finish_date < today - 30
    empty_116 = {
        "id": 116,
        "start_date": "2023-08-19",
        "finish_date": "2023-08-22",
        "age_group_disciplines": [],
    }
    checked_116 = check_details_payload(
        FntrEventKey(116, date(2023, 8, 22)),
        empty_116,
        today_utc=date(2026, 12, 26),
    )
    assert checked_116.received_count == 0
    assert checked_116.facts["deactivate_reason"] == "empty_historical_shell"

    # Future 2027 event (id=1847) -> MUST NOT be deactivated!
    empty_1847 = {
        "id": 1847,
        "start_date": "2027-11-08",
        "finish_date": "2027-11-11",
        "age_group_disciplines": [],
    }
    checked_1847 = check_details_payload(
        FntrEventKey(1847, date(2027, 11, 11)),
        empty_1847,
        today_utc=date(2026, 12, 26),
    )
    assert checked_1847.received_count == 0
    assert "deactivate_reason" not in checked_1847.facts

    # Soft-error JSON without id or age_group_disciplines MUST raise PayloadShapeError
    # and never deactivate a real historical championship.
    with pytest.raises(PayloadShapeError, match="missing or does not match"):
        check_details_payload(
            FntrEventKey(738, date(2025, 3, 23)),
            {"message": "temporarily unavailable"},
            today_utc=date(2026, 12, 26),
        )
    with pytest.raises(PayloadShapeError, match="age_group_disciplines"):
        check_details_payload(
            FntrEventKey(738, date(2025, 3, 23)),
            {"id": 738},
            today_utc=date(2026, 12, 26),
        )


def test_plnt_and_fntr_collector_payload_checks_and_counters() -> None:
    # PLNT results: empty PHP array, normal games, and whole-team walkover tie
    assert check_plnt_payload(PlntKey(35, 1, 1), {"results": []}).received_count == 0
    plnt_payload = {
        "results": {
            "2 октября": [
                {"id": 1, "count_wins_a": "3", "count_wins_b": "1", "games": [{}, {}]},
                {"id": 2, "count_wins_a": "wo", "count_wins_b": "wo", "games": []},
                # Unplayed scheduled 0-0 tie with games=[] must count as 0!
                {"id": 3, "count_wins_a": "0", "count_wins_b": "0", "games": []},
                {"id": 4, "count_wins_a": 0, "count_wins_b": 0, "games": []},
            ]
        }
    }
    assert count_plnt_results_items(plnt_payload) == 3
    checked_plnt = check_plnt_payload(PlntKey(34, 2, 2), plnt_payload)
    assert checked_plnt.received_count == 3
    assert checked_plnt.error is None

    # Participants check
    checked_part = check_participants_payload(
        FntrDisciplineKey(1294, 2154),
        [{"id": 1757, "competitors": [{"id": 9}, {"id": 19}]}],
    )
    assert checked_part.received_count == 1
    assert checked_part.facts["team_competitors"] == 2
    assert checked_part.error is None

    # Schedule check tolerates empty [] round entries in sections[1].rounds
    sched_payload = [
        {
            "id": 1902,
            "table": {
                "sections": [
                    {"rounds": [{"games": [{"id": 207984}]}]},
                    {"rounds": [[], [], {"games": [{"id": 207985}]}]},
                ]
            },
        }
    ]
    assert count_fntr_schedule_items(sched_payload) == 2
    checked_sched = check_schedule_payload(
        FntrScheduleKey(738, 1064, "final", 1902),
        sched_payload,
    )
    assert checked_sched.received_count == 2
    assert checked_sched.error is None

    # Game page check (sets + walkover fallback)
    gp_payload = {
        "meta": {"game_id": 207984, "has_serie": False, "online_status": "finished"},
        "players": {"side_a": [{"id": 9}], "side_b": [{"id": 15}]},
        "score": {"score_a": "3", "score_b": "1", "sets": [{}, {}, {}, {}]},
    }
    assert count_fntr_game_page_sets(gp_payload) == 4
    checked_gp = check_game_page_payload(
        FntrGamePageKey(207984, 738, 1064, 1902), gp_payload
    )
    assert checked_gp.received_count == 4
    assert checked_gp.error is None

    wo_gp = {
        "meta": {"game_id": 207985, "has_serie": False, "online_status": "finished"},
        "players": {"side_a": [{"id": 9}], "side_b": [{"id": 15}]},
        "score": {"score_a": "3", "score_b": "0", "sets": []},
    }
    assert count_fntr_game_page_sets(wo_gp) == 1

    # Unplayed 0-0 game page with empty sets counts as 0 (never bypasses guard)
    unplayed_gp = {
        "meta": {"game_id": 207986, "has_serie": False, "online_status": "pending"},
        "players": {"side_a": [{"id": 9}], "side_b": [{"id": 15}]},
        "score": {"score_a": "0", "score_b": "0", "sets": []},
    }
    assert count_fntr_game_page_sets(unplayed_gp) == 0

    # Meetings check (complete vs truncated)
    checked_meet = check_meetings_payload(
        FntrMeetingsKey(9, 2025),
        {"data": [{"name": "Чемпионат России 2025"}], "count": 1},
    )
    assert checked_meet.received_count == 1
    assert checked_meet.error is None

    truncated_meet = check_meetings_payload(
        FntrMeetingsKey(9, 2025),
        {"data": [{"name": "Чемпионат России 2025"}], "count": 15},
    )
    assert truncated_meet.error is not None
    assert "truncated meetings payload" in truncated_meet.error

    # Player check: never leaks raw birthday into facts
    checked_pl = check_player_payload(
        9,
        {
            "id": 9,
            "first_name": "Владимир",
            "last_name": "Сидоренко",
            "birthday": "2002-04-07T00:00:00.000000Z",
            "region": "Санкт-Петербург",
            "federal_district": "Северо-Западный",
        },
    )
    assert checked_pl.received_count == 1
    assert checked_pl.error is None
    assert checked_pl.facts == {"has_dob": True, "is_domestic_rus": True}
    assert "2002" not in repr(checked_pl.facts)

    with pytest.raises(PayloadShapeError, match="missing or does not match"):
        check_player_payload(9, {"id": 999, "first_name": "X"})
    with pytest.raises(PayloadShapeError, match="missing or does not match"):
        check_player_payload(9, {"first_name": "X"})
