"""The usual list of a rating (app/lib/other_ranks.py) and the places (standings.py)."""

from __future__ import annotations

from datetime import date

import polars as pl
from app.lib.other_ranks import usual_board
from app.lib.standings import list_standings, rating_standings

# (player, rating, last match). All have five matches, player 4 has one.
PLAYERS = [
    (1, 1900.0, date(2026, 5, 1)),
    (2, 2000.0, date(2026, 5, 1)),
    (3, 2500.0, date(2024, 5, 1)),
    (4, 2600.0, date(2026, 5, 1)),
]


def _ratings() -> pl.DataFrame:
    """Everyone played the same unlisted player 99."""
    rows = []
    for player, rating, day in PLAYERS:
        for number in range(1 if player == 4 else 5):
            rows.append(
                {
                    "match_sk": player * 100 + number,
                    "event_sk": 1,
                    "gender_category": "men",
                    "rating_date": day,
                    "rating_seq": player * 100 + number,
                    "p1_player_sk": player,
                    "p2_player_sk": 99,
                    "p1_pre_rating": 1500.0,
                    "p1_pre_rd": 80.0,
                    "p1_pre_vol": 0.06,
                    "p1_post_rating": rating,
                    "p1_post_rd": 80.0,
                    "p1_post_vol": 0.06,
                    "p2_pre_rating": 1500.0,
                    "p2_pre_rd": 80.0,
                    "p2_pre_vol": 0.06,
                    "p2_post_rating": 1000.0,
                    "p2_post_rd": 80.0,
                    "p2_post_vol": 0.06,
                    "p1_expected_win_prob": 0.5,
                    "p1_actual_score": 0.75,
                }
            )
    return pl.DataFrame(rows)


def _names() -> pl.DataFrame:
    sks = [*(sk for sk, _, _ in PLAYERS), 99]
    unknown = (
        "organization_code",
        "organization_name",
        "country_code",
        "country_name",
        "style",
        "grip",
        "hand",
        "head_shot",
    )
    return pl.DataFrame({"player_sk": sks}).with_columns(
        pl.format("Player {}", "player_sk").alias("player_name"),
        pl.lit("M").alias("gender"),
        pl.lit(None, dtype=pl.Int64).alias("age"),
        *(pl.lit(None, dtype=pl.String).alias(name) for name in unknown),
    )


def test_only_active_players_with_enough_matches_are_on_the_list() -> None:
    board = usual_board(_ratings(), _names(), gender="men")
    assert board["player_sk"].to_list() == [2, 1, 99]


def test_everyone_has_a_rating_but_only_the_usual_list_has_places() -> None:
    records = {1: (6, 4), 2: (5, 5), 3: (9, 1), 99: (0, 0)}
    found = rating_standings(_ratings(), _names(), records)

    assert found[2] == {
        "rating": 2000,
        "rd": found[2]["rd"],
        "rate": 50.0,
        "place": 1,
        "of": 3,
        "rate_place": 2,
    }
    assert (found[1]["place"], found[1]["rate_place"]) == (2, 1)
    # No match for over a year, so a rating without a place.
    assert found[3]["rating"] == 2500
    assert "place" not in found[3]
    # Nothing won or lost is no win rate.
    assert "rate" not in found[99]


def _row(player: int, rate: float, played: int, **more: object) -> dict[str, object]:
    return {"player": str(player), "rate": rate, "played": played, **more}


def test_a_list_has_a_place_by_rating_and_one_by_win_rate() -> None:
    rows = [
        _row(1, 90.0, 10, rating=1800, change=5),
        _row(2, 80.0, 20, rating=1900, change=-3),
        _row(3, 70.0, 30, rating=1900, change=0),
    ]
    found = list_standings("left_handers", rows)
    # As high a rating, but more matches.
    assert [found[player]["place"] for player in (3, 2, 1)] == [1, 2, 3]
    assert [found[player]["rate_place"] for player in (1, 2, 3)] == [1, 2, 3]
    assert found[1] == {
        "rating": 1800,
        "change": 5,
        "rate": 90.0,
        "place": 3,
        "rate_place": 1,
        "of": 3,
    }


def test_chinese_players_have_no_place_on_the_list_against_chinese_players() -> None:
    rows = [_row(1, 90.0, 10, own_group=True), _row(2, 80.0, 20)]
    found = list_standings("chinese", rows)
    assert found[1] == {"rate": 90.0}
    assert found[2] == {"rate": 80.0, "rate_place": 1, "of": 1}
    # The other lists start with everyone.
    assert list_standings("left_handers", rows)[2]["rate_place"] == 2
