"""Unit tests for Points Glicko-2 leaderboard, binomial predictor, and accuracy."""

from __future__ import annotations

from datetime import date
from typing import Literal

import polars as pl
import pytest
from app.lib.charts import MOBILE_PLOTLY_CONFIG
from app.lib.points_glicko import (
    build_point_calibration_chart,
    build_point_glicko_leaderboard,
    build_point_matchup_prediction,
    evaluate_point_vs_match_accuracy,
    point_to_set_win_prob,
)
from app.lib.sets_glicko import (
    build_exact_score_chart,
    build_score_distribution_chart,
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


def _sample_point_ratings() -> pl.DataFrame:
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
            "points_won_p1": [42, 60, 48],
            "points_won_p2": [30, 48, 52],
            "p1_pre_rating": [1500.0, 1545.0, 1435.0],
            "p1_pre_rd": [350.0, 230.0, 190.0],
            "p1_pre_vol": [0.06, 0.06, 0.06],
            "p1_post_rating": [1545.0, 1565.0, 1445.0],
            "p1_post_rd": [230.0, 170.0, 160.0],
            "p1_post_vol": [0.06, 0.06, 0.06],
            "p2_pre_rating": [1500.0, 1455.0, 1565.0],
            "p2_pre_rd": [350.0, 230.0, 170.0],
            "p2_pre_vol": [0.06, 0.06, 0.06],
            "p2_post_rating": [1455.0, 1435.0, 1555.0],
            "p2_post_rd": [230.0, 190.0, 145.0],
            "p2_post_vol": [0.06, 0.06, 0.06],
            "p1_expected_win_prob": [0.50, 0.59, 0.38],
            "p1_actual_score": [42.0 / 72.0, 60.0 / 108.0, 0.48],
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


def test_point_to_set_win_prob_properties() -> None:
    assert point_to_set_win_prob(0.5) == pytest.approx(0.5)
    assert point_to_set_win_prob(0.0) == pytest.approx(0.0)
    assert point_to_set_win_prob(1.0) == pytest.approx(1.0)
    p_set = point_to_set_win_prob(0.55)
    assert p_set > 0.55
    assert point_to_set_win_prob(0.45) == pytest.approx(1.0 - p_set)


def test_build_point_glicko_leaderboard_and_time_travel() -> None:
    lb = build_point_glicko_leaderboard(
        _sample_point_ratings(),
        _sample_players(),
        gender="women",
        trend_days=90,
    )
    assert lb.height == 2
    assert lb["player_sk"].to_list() == [1, 2]

    alice = lb.row(0, named=True)
    assert alice["rating"] == pytest.approx(1555.0)
    assert alice["matches"] == 3
    assert alice["points_won"] == 154
    assert alice["points_lost"] == 126
    assert alice["points_played"] == 280
    assert alice["point_win_pct"] == pytest.approx(100.0 * 154.0 / 280.0)
    assert alice["peak_display"] == "1565.0 (01/06/25)"

    lb_june = build_point_glicko_leaderboard(
        _sample_point_ratings(),
        _sample_players(),
        gender="women",
        as_of_date=date(2025, 6, 15),
    )
    alice_june = lb_june.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert alice_june["matches"] == 2
    assert alice_june["points_won"] == 102
    assert alice_june["points_lost"] == 78


def test_build_point_matchup_prediction_and_charts() -> None:
    pred = build_point_matchup_prediction(
        _sample_point_ratings(),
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
    assert pred.p1_point_win_prob is not None
    assert pred.p1_set_win_prob is not None
    assert pred.p1_match_win_prob is not None
    assert pred.p1_match_win_prob_bo7 is not None
    assert pred.p1_match_win_prob > pred.p1_set_win_prob > pred.p1_point_win_prob > 0.5
    assert pred.p1_fair_odds == pytest.approx(1.0 / pred.p1_match_win_prob)
    assert pred.h2h_total_matches == 3
    assert pred.h2h_p1_wins == 3
    assert pred.h2h_p1_points == 154
    assert pred.h2h_p2_points == 126

    fig = build_exact_score_chart(pred.exact_scores, pred.p1_name, pred.p2_name)
    assert len(fig.data) == 1


def test_evaluate_point_vs_match_accuracy_and_charts() -> None:
    res = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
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

    cal_fig = build_point_calibration_chart(res.calibration_df, show_title=False)
    assert len(cal_fig.data) >= 2
    dist_fig = build_score_distribution_chart(
        res.score_dist_df,
        "Best of 5",
        predicted_bar_name="Points Binomial Predicted",
        show_title=False,
    )
    assert len(dist_fig.data) == 2
    assert dist_fig.data[0].name == "Points Binomial Predicted"
    assert MOBILE_PLOTLY_CONFIG["displayModeBar"] is False


def test_points_glicko_smoke_on_real_parquet() -> None:
    data_dir = default_output_dir()
    point_ratings = pl.read_parquet(data_dir / "fct_glicko_point_ratings.parquet")
    match_ratings = pl.read_parquet(data_dir / "fct_glicko_match_ratings.parquet")
    players = pl.read_parquet(data_dir / "dim_players.parquet")
    matches = pl.read_parquet(data_dir / "fct_senior_singles_matches.parquet")

    genders: tuple[Literal["men", "women"], ...] = ("men", "women")
    for gender in genders:
        lb = build_point_glicko_leaderboard(
            point_ratings,
            players,
            gender=gender,
            min_matches=5,
        )
        assert lb.height > 100
        assert lb["rank"].to_list()[:3] == [1, 2, 3]
        assert lb["rating"].is_sorted(descending=True)

        eval_res = evaluate_point_vs_match_accuracy(
            point_ratings,
            match_ratings,
            matches,
            gender=gender,
            best_of_filter="all",
            min_prior_matches=5,
        )
        assert eval_res.overall is not None
        assert eval_res.overall.matches > 1000
        assert 0.0 < eval_res.overall.point_match_log_loss < 1.0
