"""Unit tests for Sets Glicko-2 leaderboard, binomial predictor, and accuracy."""

from __future__ import annotations

from datetime import date
from typing import Literal

import polars as pl
import pytest
from app.lib.sets_glicko import (
    binomial_exact_score_probs,
    binomial_match_win_prob,
    build_calibration_chart,
    build_exact_score_chart,
    build_score_distribution_chart,
    build_set_glicko_leaderboard,
    build_set_matchup_prediction,
    evaluate_set_vs_match_accuracy,
    implied_decimal_odds,
)

from tt_stats.analytics.export_app_data import default_output_dir


def _sample_players() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "player_sk": [1, 2],
            "player_name": ["Alice CHEN", "Cara SATO"],
            "organization_code": ["CHN", "JPN"],
            "country_code": ["CHN", "JPN"],
            "organization_name": ["China", "Japan"],
            "country_name": ["China", "Japan"],
            "style": ["Attacker", "Defender"],
            "grip": ["Shakehand", "Shakehand"],
            "hand": ["Left", "Right"],
            "age": [24, 22],
            "head_shot": [None, None],
            "gender": ["F", "F"],
        }
    )


def _sample_events() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "event_sk": [10, 11, 12],
            "event_name": ["Doha Open", "Singapore Smash", "Yokohama Cup"],
        }
    )


def _sample_set_ratings() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "match_sk": [101, 102, 103],
            "event_sk": [10, 11, 12],
            "gender_category": ["women", "women", "women"],
            "rating_date": [
                date(2025, 1, 10),
                date(2025, 6, 1),
                date(2025, 8, 1),
            ],
            "p1_player_sk": [1, 1, 2],
            "p2_player_sk": [2, 2, 1],
            "games_won_p1": [3, 4, 2],
            "games_won_p2": [1, 2, 3],
            "p1_pre_rating": [1500.0, 1610.0, 1340.0],
            "p1_pre_rd": [350.0, 230.0, 190.0],
            "p1_pre_vol": [0.06, 0.06, 0.06],
            "p1_post_rating": [1610.0, 1660.0, 1365.0],
            "p1_post_rd": [230.0, 170.0, 160.0],
            "p1_post_vol": [0.06, 0.06, 0.06],
            "p2_pre_rating": [1500.0, 1390.0, 1660.0],
            "p2_pre_rd": [350.0, 230.0, 170.0],
            "p2_pre_vol": [0.06, 0.06, 0.06],
            "p2_post_rating": [1390.0, 1340.0, 1645.0],
            "p2_post_rd": [230.0, 190.0, 145.0],
            "p2_post_vol": [0.06, 0.06, 0.06],
            "p1_expected_win_prob": [0.50, 0.72, 0.22],
            "p1_actual_score": [0.75, 4.0 / 6.0, 0.40],
        }
    )


def _sample_match_ratings() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "match_sk": [101, 102, 103],
            "event_sk": [10, 11, 12],
            "gender_category": ["women", "women", "women"],
            "rating_date": [
                date(2025, 1, 10),
                date(2025, 6, 1),
                date(2025, 8, 1),
            ],
            "p1_player_sk": [1, 1, 2],
            "p2_player_sk": [2, 2, 1],
            "p1_pre_rating": [1500.0, 1650.0, 1350.0],
            "p1_pre_rd": [350.0, 220.0, 180.0],
            "p1_pre_vol": [0.06, 0.06, 0.06],
            "p1_post_rating": [1650.0, 1740.0, 1310.0],
            "p1_post_rd": [220.0, 150.0, 145.0],
            "p1_post_vol": [0.06, 0.06, 0.06],
            "p2_pre_rating": [1500.0, 1350.0, 1740.0],
            "p2_pre_rd": [350.0, 220.0, 150.0],
            "p2_pre_vol": [0.06, 0.06, 0.06],
            "p2_post_rating": [1350.0, 1260.0, 1780.0],
            "p2_post_rd": [220.0, 180.0, 120.0],
            "p2_post_vol": [0.06, 0.06, 0.06],
            "p1_expected_win_prob": [0.50, 0.78, 0.16],
            "p1_actual_score": [1.0, 1.0, 0.0],
        }
    )


def _sample_matches() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "match_sk": [101, 102, 103],
            "round_code": ["QF", "SF", "F"],
            "best_of": [5, 7, 5],
            "winner_side": [1, 1, 2],
            "games_won_p1": [3, 4, 2],
            "games_won_p2": [1, 2, 3],
        }
    )


def test_binomial_match_and_exact_score_math() -> None:
    assert binomial_match_win_prob(0.5, 5) == pytest.approx(0.5)
    assert binomial_match_win_prob(0.5, 7) == pytest.approx(0.5)
    assert binomial_match_win_prob(0.6, 5) == pytest.approx(0.68256)
    assert binomial_match_win_prob(0.6, 7) == pytest.approx(0.710208)
    assert binomial_match_win_prob(0.6, 7) > binomial_match_win_prob(0.6, 5)
    assert binomial_match_win_prob(0.0, 5) == pytest.approx(0.0)
    assert binomial_match_win_prob(1.0, 7) == pytest.approx(1.0)

    bo5_scores = binomial_exact_score_probs(0.65, 5, p1_name="A", p2_name="B")
    assert [s.score_label for s in bo5_scores] == [
        "3-0",
        "3-1",
        "3-2",
        "2-3",
        "1-3",
        "0-3",
    ]
    assert sum(s.prob for s in bo5_scores) == pytest.approx(1.0)
    assert sum(s.prob for s in bo5_scores[:3]) == pytest.approx(
        binomial_match_win_prob(0.65, 5)
    )

    bo7_scores = binomial_exact_score_probs(0.62, 7, p1_name="A", p2_name="B")
    assert len(bo7_scores) == 8
    assert sum(s.prob for s in bo7_scores) == pytest.approx(1.0)
    assert implied_decimal_odds(0.5) == pytest.approx(2.0)
    assert implied_decimal_odds(0.0) is None
    assert implied_decimal_odds(None) is None


def test_build_set_glicko_leaderboard_and_time_travel() -> None:
    lb = build_set_glicko_leaderboard(
        _sample_set_ratings(),
        _sample_players(),
        gender="women",
        trend_days=90,
    )
    assert lb.height == 2
    assert lb["player_sk"].to_list() == [1, 2]

    alice = lb.row(0, named=True)
    assert alice["rating"] == pytest.approx(1645.0)
    assert alice["matches"] == 3
    assert alice["sets_won"] == 10
    assert alice["sets_lost"] == 5
    assert alice["sets_played"] == 15
    assert alice["set_win_pct"] == pytest.approx(100.0 * 10.0 / 15.0)
    assert alice["peak_display"] == "1660.0 (01/06/25)"

    lb_june = build_set_glicko_leaderboard(
        _sample_set_ratings(),
        _sample_players(),
        gender="women",
        as_of_date=date(2025, 6, 15),
    )
    alice_june = lb_june.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert alice_june["matches"] == 2
    assert alice_june["sets_won"] == 7
    assert alice_june["sets_lost"] == 3


def test_build_set_matchup_prediction_and_charts() -> None:
    pred = build_set_matchup_prediction(
        _sample_set_ratings(),
        _sample_match_ratings(),
        _sample_players(),
        _sample_events(),
        _sample_matches(),
        1,
        2,
        best_of=5,
    )
    assert pred.p1_name == "Alice CHEN"
    assert pred.p2_name == "Cara SATO"
    assert pred.p1_set_win_prob is not None
    assert pred.p1_match_win_prob is not None
    assert pred.p1_match_win_prob_bo7 is not None
    assert pred.p1_match_win_prob > pred.p1_set_win_prob > 0.5
    assert pred.p1_fair_odds == pytest.approx(1.0 / pred.p1_match_win_prob)
    assert pred.match_glicko_p1_win_prob is not None
    assert pred.h2h_total_matches == 3
    assert pred.h2h_p1_wins == 3
    assert pred.h2h_p1_sets == 10
    assert pred.h2h_p2_sets == 5

    fig = build_exact_score_chart(pred.exact_scores, pred.p1_name, pred.p2_name)
    assert len(fig.data) == 1


def test_evaluate_set_vs_match_accuracy_and_charts() -> None:
    res = evaluate_set_vs_match_accuracy(
        _sample_set_ratings(),
        _sample_match_ratings(),
        _sample_matches(),
        gender="women",
        best_of_filter="all",
        min_prior_matches=1,
    )
    assert res.overall is not None
    assert res.overall.matches == 2
    assert len(res.by_format) == 2
    assert not res.calibration_df.is_empty()
    assert not res.score_dist_df.is_empty()

    cal_fig = build_calibration_chart(res.calibration_df)
    assert len(cal_fig.data) >= 2
    dist_fig = build_score_distribution_chart(res.score_dist_df, "Best of 5")
    assert len(dist_fig.data) == 2


def test_sets_glicko_smoke_on_real_parquet() -> None:
    data_dir = default_output_dir()
    set_ratings = pl.read_parquet(data_dir / "fct_glicko_set_ratings.parquet")
    match_ratings = pl.read_parquet(data_dir / "fct_glicko_match_ratings.parquet")
    players = pl.read_parquet(data_dir / "dim_players.parquet")
    matches = pl.read_parquet(data_dir / "fct_senior_singles_matches.parquet")

    genders: tuple[Literal["men", "women"], ...] = ("men", "women")
    for gender in genders:
        lb = build_set_glicko_leaderboard(
            set_ratings,
            players,
            gender=gender,
            min_matches=5,
        )
        assert lb.height > 100
        assert lb["rank"].to_list()[:3] == [1, 2, 3]
        assert lb["rating"].is_sorted(descending=True)

        eval_res = evaluate_set_vs_match_accuracy(
            set_ratings,
            match_ratings,
            matches,
            gender=gender,
            best_of_filter="all",
            min_prior_matches=5,
        )
        assert eval_res.overall is not None
        assert eval_res.overall.matches > 1000
        assert 0.0 < eval_res.overall.set_match_log_loss < 1.0
