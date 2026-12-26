"""Integration tests for ``ingest_russia`` tables, views, landers, and cooldowns."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_RUSSIA_FNTR_DETAILS,
    ENDPOINT_RUSSIA_FNTR_GAME_PAGE,
    ENDPOINT_RUSSIA_FNTR_PLAYER,
    ENDPOINT_RUSSIA_PLNT_RESULTS,
)
from tt_stats.russia.fntr_details import pending_fntr_details
from tt_stats.russia.fntr_game_pages import pending_fntr_game_pages
from tt_stats.russia.fntr_meetings import pending_fntr_meetings
from tt_stats.russia.fntr_participants import pending_fntr_participants
from tt_stats.russia.fntr_players import pending_fntr_players
from tt_stats.russia.fntr_schedules import pending_fntr_schedules
from tt_stats.russia.land import (
    FntrDisciplineKey,
    FntrEventKey,
    FntrEventTarget,
    FntrGamePageKey,
    FntrMeetingsKey,
    FntrScheduleKey,
    PlntKey,
    PlntTarget,
    land_discovery_targets,
    land_fntr_details_chunk,
    land_fntr_game_pages_chunk,
    land_fntr_meetings_chunk,
    land_fntr_participants_chunk,
    land_fntr_players_chunk,
    land_fntr_schedules_chunk,
    land_plnt_results_chunk,
)
from tt_stats.russia.plnt_results import pending_plnt_results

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


def _plnt_target(
    season_id: int,
    league_id: int,
    sex_id: int,
    start_year: int,
    *,
    is_current: bool = False,
) -> PlntTarget:
    return PlntTarget(
        season_id=season_id,
        league_id=league_id,
        sex_id=sex_id,
        season_name=f"{start_year}-{start_year + 1}",
        season_start_year=start_year,
        season_end_year=start_year + 1,
        league_name="Премьер-лига" if league_id == 1 else "Супер лига",
        sex_name="Мужской" if sex_id == 1 else "Женский",
        is_current_season=is_current,
        raw_filter_meta={"season": {"id": season_id}},
    )


def _fntr_event(
    champ_id: int,
    *,
    title: str = "Чемпионат России",
    family: str = "russian_championships",
    start: date,
    finish: date,
) -> FntrEventTarget:
    return FntrEventTarget(
        championship_id=champ_id,
        title=title,
        short_title=None,
        event_family=family,  # type: ignore[arg-type]
        arrival_date=start,
        start_date=start,
        finish_date=finish,
        city="Москва",
        region="Москва",
        raw_catalog_item={"id": champ_id, "title": title},
    )


def test_plnt_discovery_pending_timezone_and_overwrite_guard(
    db_connection: Connection[Any],
) -> None:
    """Verify PLNT pending view cadence, empty overwrite guard, and cooldowns."""
    now = datetime.now(tz=UTC)
    old_20h = now - timedelta(hours=20)
    fresh_2h = now - timedelta(hours=2)

    targets = [
        _plnt_target(35, 1, 1, 2026, is_current=True),
        _plnt_target(35, 2, 1, 2026, is_current=True),
        _plnt_target(35, 1, 2, 2026, is_current=True),
        _plnt_target(14, 1, 1, 2021, is_current=False),
        _plnt_target(14, 2, 1, 2021, is_current=False),
    ]
    land_discovery_targets(
        db_connection,
        targets,
        [],
        championships_payload=[{"id": 738}],
        championships_sha256=_SHA_A,
        championships_fetched_at=now,
    )

    sample_plnt = {
        "results": {
            "2 октября": [
                {
                    "id": 100,
                    "count_wins_a": "3",
                    "count_wins_b": "0",
                    "games": [
                        {
                            "id": 1001,
                            "player_a": {"id": 9, "name": "Сидоренко Владимир"},
                            "player_b": {"id": 15, "name": "Исмаилов Саъди"},
                        }
                    ],
                }
            ]
        }
    }
    empty_plnt: dict[str, Any] = {"results": []}

    land_plnt_results_chunk(
        db_connection,
        [
            (
                _summary(PlntKey(35, 1, 1), received_count=1, fetched_at=old_20h),
                sample_plnt,
            ),
            (
                _summary(PlntKey(35, 2, 1), received_count=1, fetched_at=fresh_2h),
                sample_plnt,
            ),
            (
                _summary(PlntKey(14, 1, 1), received_count=1, fetched_at=now),
                sample_plnt,
            ),
            (_summary(PlntKey(14, 2, 1), received_count=0, fetched_at=now), empty_plnt),
        ],
    )

    # Empty overwrite must be blocked on populated 35:1:1
    blocked = land_plnt_results_chunk(
        db_connection,
        [(_summary(PlntKey(35, 1, 1), received_count=0, sha=_SHA_B), empty_plnt)],
    )
    assert blocked == [PlntKey(35, 1, 1)]

    # Filtered discovery must preserve is_current_season on 35:1:1
    land_discovery_targets(
        db_connection,
        [_plnt_target(14, 1, 1, 2021, is_current=False)],
        [],
        reset_current_season=False,
    )

    db_connection.execute("SET TIME ZONE 'America/Los_Angeles';")
    try:
        queue = dict(pending_plnt_results(db_connection))
    finally:
        db_connection.execute("SET TIME ZONE 'UTC';")

    # 35:1:2 is new; 35:1:1 is >12h current_season_stale; 35:2:1 is fresh (<12h);
    # 14:1:1 is settled historical; 14:2:1 is old historical empty (not infinite loop).
    assert queue == {
        PlntKey(35, 1, 2): "new",
        PlntKey(35, 1, 1): "current_season_stale",
    }

    # Cooldown suppresses 35:1:2 after 1 failed run
    db_connection.execute(
        """
        INSERT INTO ingest_russia.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status, error
        )
        VALUES (%s, '35:1:2', 'failed', %s, %s, 429, 'HTTP 429');
        """,
        (
            ENDPOINT_RUSSIA_PLNT_RESULTS,
            now - timedelta(minutes=2),
            now - timedelta(minutes=1),
        ),
    )
    assert PlntKey(35, 1, 2) not in dict(pending_plnt_results(db_connection))


def test_fntr_details_disciplines_schedules_game_pages_meetings_and_players(
    db_connection: Connection[Any],
) -> None:
    """End-to-end verification of all FNTR pending views and critical guards."""
    today = datetime.now(tz=UTC).date()
    now = datetime.now(tz=UTC)
    d_minus_7 = today - timedelta(days=7)
    d_minus_8 = today - timedelta(days=8)
    d_minus_60 = today - timedelta(days=60)
    d_plus_30 = today + timedelta(days=30)

    events = [
        # Active event right at +7 grace boundary (with inverted finish < start!)
        _fntr_event(738, start=d_minus_7, finish=d_minus_7 - timedelta(days=2)),
        # Settled historical event (+8 boundary)
        _fntr_event(
            1294,
            title="Кубок России",
            family="russian_cup",
            start=d_minus_8 - timedelta(days=2),
            finish=d_minus_8,
        ),
        # Empty historical shell (>30d old)
        _fntr_event(
            116, title="TOP-16", family="top_16", start=d_minus_60, finish=d_minus_60
        ),
        # Future event (>7d ahead) -> MUST NOT enter details_pending yet
        _fntr_event(
            1847,
            title="Кубок Захарова",
            family="zakharov_cup",
            start=d_plus_30,
            finish=d_plus_30 + timedelta(days=3),
        ),
    ]
    land_discovery_targets(db_connection, [], events)

    details_q = {k.championship_id: r for k, r in pending_fntr_details(db_connection)}
    assert details_q == {738: "new", 1294: "new", 116: "new"}
    assert 1847 not in details_q

    # Land 738 (singles + mixed_team + doubles), 1294 (team), and 116 (empty shell)
    detail_738 = {
        "id": 738,
        "age_group_disciplines": [
            {
                "id": 1,
                "name": "Мужчины, женщины",
                "participants": [
                    {"id": 1064, "name": "Мужчины Одиночный"},
                    {"id": 1066, "name": "Мужчины Парный"},
                    {"id": 2957, "name": "Командный разряд"},
                ],
                "group_stage": [{"id": 1064, "name": "Мужчины Одиночный"}],
                "final_stage": [
                    {
                        "id": 1064,
                        "name": "Мужчины Одиночный",
                        "stages": [
                            {
                                "id": 1902,
                                "name": "Финал",
                                "place_from": 1,
                                "place_to": 32,
                                "order": 1,
                                "is_group_stage": False,
                            },
                            {
                                "id": 1908,
                                "name": "Утешительный",
                                "place_from": 33,
                                "place_to": 48,
                                "order": 2,
                                "is_group_stage": False,
                            },
                        ],
                    }
                ],
            }
        ],
    }
    detail_1294 = {
        "id": 1294,
        "age_group_disciplines": [
            {
                "id": 1,
                "name": "Мужчины, женщины",
                "participants": [{"id": 2154, "name": "Мужчины Командный"}],
                "group_stage": [{"id": 2154, "name": "Мужчины Командный"}],
                "final_stage": [
                    {
                        "id": 2154,
                        "name": "Мужчины Командный",
                        "stages": [
                            {
                                "id": 4221,
                                "name": "Плей-офф",
                                "place_from": 1,
                                "place_to": 8,
                                "order": 1,
                                "is_group_stage": False,
                            },
                        ],
                    }
                ],
            }
        ],
    }
    land_fntr_details_chunk(
        db_connection,
        [
            (
                _summary(
                    FntrEventKey(738),
                    received_count=3,
                    fetched_at=now - timedelta(hours=13),
                ),
                detail_738,
            ),
            (
                _summary(FntrEventKey(1294), received_count=1, fetched_at=now),
                detail_1294,
            ),
            (
                _summary(
                    FntrEventKey(116),
                    received_count=0,
                    fetched_at=now,
                    facts={"deactivate_reason": "empty_historical_shell"},
                ),
                {"id": 116, "age_group_disciplines": []},
            ),
        ],
    )

    # Re-running discovery must keep 116 inactive
    land_discovery_targets(db_connection, [], events)
    details_q_after = {
        k.championship_id: r for k, r in pending_fntr_details(db_connection)
    }
    # 738 is at exact +7 and fetched 13h ago -> grace_window; 1294 (+8) settled
    assert details_q_after == {738: "grace_window"}

    # Verify fresh grace_window fetch (<12h) is throttled (no same-day thrashing)
    land_fntr_details_chunk(
        db_connection,
        [(_summary(FntrEventKey(738), received_count=3, fetched_at=now), detail_738)],
    )
    assert pending_fntr_details(db_connection) == []

    # Only active disciplines (1064 singles, 2154 team) enter pending queues.
    # Doubles (1066) and Mixed Team (2957) MUST NOT appear!
    part_q = {k for k, _ in pending_fntr_participants(db_connection)}
    assert part_q == {FntrDisciplineKey(738, 1064), FntrDisciplineKey(1294, 2154)}

    sched_q = {k for k, _ in pending_fntr_schedules(db_connection)}
    assert sched_q == {
        FntrScheduleKey(738, 1064, "group", 0),
        FntrScheduleKey(738, 1064, "final", 1902),
        FntrScheduleKey(738, 1064, "final", 1908),
        FntrScheduleKey(1294, 2154, "group", 0),
        FntrScheduleKey(1294, 2154, "final", 4221),
    }

    # Land participants: singles has global IDs (9, 15); team has team_id=1757
    # with competitors=[19, 25] -> team_id 1757 MUST NOT enter meetings/players.
    land_fntr_participants_chunk(
        db_connection,
        [
            (
                _summary(
                    FntrDisciplineKey(738, 1064), received_count=2, fetched_at=now
                ),
                [
                    {"id": 9, "first_name": "Владимир"},
                    {"id": 15, "first_name": "Саъди"},
                ],
            ),
            (
                _summary(
                    FntrDisciplineKey(1294, 2154), received_count=1, fetched_at=now
                ),
                [
                    {
                        "id": 1757,
                        "name": "Москва",
                        "competitors": [{"id": 19}, {"id": 25}],
                    }
                ],
            ),
        ],
    )

    # Land schedules: include BOTH group (collision trap!) and final (with [] rounds,
    # tour_skipped, null player, null winner, and unplayed 0-0 team rubbers)
    group_sched_singles = [
        {"groups": [{"table": [{"id": 18026, "games": [{"id": 57996}]}]}]}
    ]
    final_sched_singles = [
        {
            "table": {
                "sections": [
                    {
                        "rounds": [
                            {
                                "games": [
                                    # Valid played game -> MUST be queued
                                    {
                                        "id": 207984,
                                        "player_a_id": 18026,
                                        "player_b_id": 18043,
                                        "winner_id": 18026,
                                        "tour_skipped": False,
                                    },
                                    # Bye / tour_skipped -> MUST skip
                                    {
                                        "id": 207985,
                                        "player_a_id": 18026,
                                        "player_b_id": 18044,
                                        "winner_id": 18026,
                                        "tour_skipped": True,
                                    },
                                    # Missing opponent -> MUST skip
                                    {
                                        "id": 207986,
                                        "player_a_id": 18026,
                                        "player_b_id": None,
                                        "winner_id": 18026,
                                        "tour_skipped": False,
                                    },
                                    # Undecided winner -> MUST skip
                                    {
                                        "id": 207987,
                                        "player_a_id": 18026,
                                        "player_b_id": 18045,
                                        "winner_id": None,
                                        "tour_skipped": False,
                                    },
                                ]
                            }
                        ]
                    },
                    # Empty list [] in sections[1].rounds (event 4) must not crash.
                    {
                        "rounds": [
                            [],
                            [],
                            {
                                "games": [
                                    {
                                        "id": 207988,
                                        "player_a_id": 18027,
                                        "player_b_id": 18028,
                                        "winner_id": 18027,
                                        "tour_skipped": False,
                                    }
                                ]
                            },
                        ]
                    },
                ]
            }
        }
    ]
    final_sched_team = [
        {
            "table": {
                "sections": [
                    {
                        "rounds": [
                            {
                                "series": [
                                    {
                                        "id": 24393,
                                        "score_a": "3",
                                        "score_b": "1",
                                        "games": [
                                            {
                                                "id": 364139,
                                                "score_a": "3",
                                                "score_b": "1",
                                            },
                                            # Unplayed 0-0 / blank rubbers -> MUST skip
                                            {
                                                "id": 364140,
                                                "score_a": "0",
                                                "score_b": "0",
                                            },
                                            {
                                                "id": 364141,
                                                "score_a": "",
                                                "score_b": " ",
                                            },
                                        ],
                                    },
                                    # Whole-team walkover series (Cyrillic P/V and wo)
                                    # must be skipped completely (migration 048)
                                    {
                                        "id": 24394,
                                        "score_a": "П    ",
                                        "score_b": "В    ",  # noqa: RUF001
                                        "games": [
                                            {
                                                "id": 364142,
                                                "score_a": "0",
                                                "score_b": "3",
                                            },
                                            {
                                                "id": 364143,
                                                "score_a": "0",
                                                "score_b": "3",
                                            },
                                        ],
                                    },
                                    {
                                        "id": 24395,
                                        "score_a": "WO",
                                        "score_b": "3",
                                        "games": [
                                            {
                                                "id": 364144,
                                                "score_a": "0",
                                                "score_b": "3",
                                            }
                                        ],
                                    },
                                ]
                            }
                        ]
                    }
                ]
            }
        }
    ]
    land_fntr_schedules_chunk(
        db_connection,
        [
            (
                _summary(
                    FntrScheduleKey(738, 1064, "group", 0),
                    received_count=1,
                    fetched_at=now,
                ),
                group_sched_singles,
            ),
            (
                _summary(
                    FntrScheduleKey(738, 1064, "final", 1902),
                    received_count=5,
                    fetched_at=now,
                ),
                final_sched_singles,
            ),
            (
                _summary(
                    FntrScheduleKey(1294, 2154, "final", 4221),
                    received_count=3,
                    fetched_at=now,
                ),
                final_sched_team,
            ),
        ],
    )

    gp_q = {k.game_id for k, _ in pending_fntr_game_pages(db_connection)}
    # Group 57996, skipped 207985, null-player/winner, unplayed 364140/364141,
    # and team walkover rubbers 364142/364143/364144 ALL excluded!
    assert gp_q == {207984, 207988, 364139}

    # Explicit --event-ids query in fntr_game_pages.py also skips team walkovers
    from tt_stats.core.config import Settings
    from tt_stats.russia.fntr_game_pages import _queue as game_pages_queue

    explicit_gp = {
        k.game_id
        for k, _ in game_pages_queue(
            db_connection,
            Settings(_env_file=None, postgres_password="test"),  # noqa: S106
            [1294],
        )
    }
    assert explicit_gp == {364139}

    # Land one game page introducing extra global player 42
    land_fntr_game_pages_chunk(
        db_connection,
        [
            (
                _summary(
                    FntrGamePageKey(207984, 738, 1064, 1902),
                    received_count=3,
                    fetched_at=now,
                ),
                {
                    "meta": {"game_id": 207984},
                    "players": {"side_a": [{"id": 9}], "side_b": [{"id": 42}]},
                    "score": {"score_a": "3", "score_b": "0", "sets": [{}, {}, {}]},
                },
            )
        ],
    )

    # Meetings: team_id 1757 excluded; competitors 19, 25 + singles 9, 15 included.
    meetings_q = {k for k, _ in pending_fntr_meetings(db_connection)}
    assert meetings_q == {
        FntrMeetingsKey(9, d_minus_7.year),
        FntrMeetingsKey(15, d_minus_7.year),
        FntrMeetingsKey(19, (d_minus_8 - timedelta(days=2)).year),
        FntrMeetingsKey(25, (d_minus_8 - timedelta(days=2)).year),
    }
    assert all(k.player_id != 1757 for k in meetings_q)

    # Test same-year multi-event staleness on meetings:
    # Land (19, year) fetched BEFORE d_minus_8 + 7 -> stale_after_end!
    # Land (25, year) fetched AFTER d_minus_8 + 7 -> settled!
    cup_year = (d_minus_8 - timedelta(days=2)).year
    stale_fetch = datetime(
        d_minus_8.year, d_minus_8.month, d_minus_8.day, 12, 0, tzinfo=UTC
    )
    land_fntr_meetings_chunk(
        db_connection,
        [
            (
                _summary(
                    FntrMeetingsKey(19, cup_year),
                    received_count=1,
                    fetched_at=stale_fetch,
                ),
                {"data": [{}], "count": 1},
            ),
            (
                _summary(
                    FntrMeetingsKey(25, cup_year), received_count=1, fetched_at=now
                ),
                {"data": [{}], "count": 1},
            ),
        ],
    )
    meetings_after = dict(pending_fntr_meetings(db_connection))
    assert meetings_after[FntrMeetingsKey(19, cup_year)] == "stale_after_end"
    assert FntrMeetingsKey(25, cup_year) not in meetings_after

    # Truncated meetings payload (count > len(data)) re-queues as truncated_retry
    # even when fetched_at is fresh (migration 049).
    land_fntr_meetings_chunk(
        db_connection,
        [
            (
                _summary(
                    FntrMeetingsKey(25, cup_year),
                    received_count=1,
                    sha=_SHA_B,
                    fetched_at=now,
                ),
                {"data": [{}], "count": 15},
            )
        ],
    )
    meetings_trunc = dict(pending_fntr_meetings(db_connection))
    assert meetings_trunc[FntrMeetingsKey(25, cup_year)] == "truncated_retry"

    # Players: unions participants (9, 15, 19, 25) + game pages (42), never 1757.
    players_q = {pid for pid, _ in pending_fntr_players(db_connection)}
    assert players_q == {9, 15, 19, 25, 42}
    assert 1757 not in players_q

    # 90-day refresh cadence for recent players vs settled for recently fetched
    land_fntr_players_chunk(
        db_connection,
        [
            (
                _summary(9, received_count=1, fetched_at=now - timedelta(days=95)),
                {"id": 9, "first_name": "Владимир"},
            ),
            (
                _summary(15, received_count=1, fetched_at=now),
                {"id": 15, "first_name": "Саъди"},
            ),
        ],
    )
    players_after = dict(pending_fntr_players(db_connection))
    assert players_after[9] == "refresh_90d"
    assert 15 not in players_after

    # Cooldown backoff tiers (1h / 4h / 24h / 7d) + recovery reset
    for mins_ago in (5, 4, 3, 2, 1):
        db_connection.execute(
            """
            INSERT INTO ingest_russia.ingest_runs (
                endpoint,
                entity_key,
                status,
                started_at,
                finished_at,
                http_status,
                error
            )
            VALUES (%s, '42', 'failed', %s, %s, 500, 'HTTP 500');
            """,
            (
                ENDPOINT_RUSSIA_FNTR_PLAYER,
                now - timedelta(minutes=mins_ago + 1),
                now - timedelta(minutes=mins_ago),
            ),
        )
    cd_row = db_connection.execute(
        """
        SELECT failure_count, retry_after - last_failed_at AS backoff
        FROM ingest_russia.ingest_run_cooldowns
        WHERE endpoint = %s AND entity_key = '42';
        """,
        (ENDPOINT_RUSSIA_FNTR_PLAYER,),
    ).fetchone()
    assert cd_row is not None
    assert cd_row["failure_count"] == 5
    assert cd_row["backoff"] == timedelta(days=7)
    assert 42 not in dict(pending_fntr_players(db_connection))

    # Subsequent success resets cooldown immediately
    db_connection.execute(
        """
        INSERT INTO ingest_russia.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status
        )
        VALUES (%s, '42', 'succeeded', %s, %s, 200);
        """,
        (ENDPOINT_RUSSIA_FNTR_PLAYER, now, now),
    )
    assert 42 in dict(pending_fntr_players(db_connection))
    assert ENDPOINT_RUSSIA_FNTR_DETAILS == "russia_fntr_details"
    assert ENDPOINT_RUSSIA_FNTR_GAME_PAGE == "russia_fntr_game_page"
