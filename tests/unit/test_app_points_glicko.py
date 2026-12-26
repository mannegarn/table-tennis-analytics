"""Unit tests for Points Glicko-2 leaderboard, binomial predictor, and accuracy."""

from __future__ import annotations

from datetime import date
from typing import Literal

import polars as pl
import pytest
from app.lib.charts import MOBILE_PLOTLY_CONFIG
from app.lib.points_glicko import (
    DECIDER_RULE_FIRST_TO_6_DEUCE,
    DECIDER_RULE_FIRST_TO_6_SD,
    DECIDER_RULE_FIRST_TO_7_SD,
    DECIDER_RULE_STANDARD,
    DECIDER_RULE_START_6_6,
    build_point_calibration_chart,
    build_point_glicko_leaderboard,
    build_point_matchup_prediction,
    decider_set_win_prob,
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

    # T.League sudden death and 6-6 decider flatten set win probabilities vs standard
    p_sd = point_to_set_win_prob(0.55, margin=1, sudden_death_point=11)
    p_dec = point_to_set_win_prob(
        0.55, margin=1, starting_points=6, sudden_death_point=11
    )
    assert 0.55 < p_dec < p_sd < p_set


def test_tleague_rule_aware_binomial_evaluation() -> None:
    import math

    from app.lib.binomial_eval import binomial_match_win_prob, exact_score_prob

    p_reg = point_to_set_win_prob(0.58, margin=1, sudden_death_point=11)
    # T.League Game 5 starts at 6-6 and is played win-by-2 (no 10-10 sudden death).
    p_dec = point_to_set_win_prob(
        0.58, margin=2, starting_points=6, sudden_death_point=None
    )
    # All 6 exact Bo5 scorelines sum to 1.0 even when decider has distinct probability
    all_probs = [
        exact_score_prob(p_reg, 3, g2, 5, p_decider_set=p_dec) for g2 in range(3)
    ] + [exact_score_prob(p_reg, g1, 3, 5, p_decider_set=p_dec) for g1 in range(3)]
    assert sum(all_probs) == pytest.approx(1.0, abs=1e-12)
    assert binomial_match_win_prob(p_reg, 5, p_decider_set=p_dec) == pytest.approx(
        sum(all_probs[:3]), abs=1e-12
    )
    # Shorter 6-6 decider reduces favorite match win prob vs standard Bo5
    assert binomial_match_win_prob(
        p_reg, 5, p_decider_set=p_dec
    ) < binomial_match_win_prob(p_reg, 5)

    # Match 103 in _sample_matches is a 2-3 Bo5 (decider played, p1_expected=0.38).
    tl_reg_matches = _sample_matches().with_columns(
        pl.lit("tleague").alias("source_system"),
        pl.lit(11).alias("max_points_per_game"),
        pl.lit(1).alias("advantage_per_game"),
        pl.lit(11).alias("sudden_death_point"),
        pl.lit(DECIDER_RULE_START_6_6).alias("decider_game_rule"),
    )
    tl_playoff_matches = _sample_matches().with_columns(
        pl.lit("tleague").alias("source_system"),
        pl.lit(11).alias("max_points_per_game"),
        pl.lit(2).alias("advantage_per_game"),
        pl.lit(99).alias("sudden_death_point"),
        pl.lit(DECIDER_RULE_START_6_6).alias("decider_game_rule"),
    )
    tl_no_rule_matches = _sample_matches().with_columns(
        pl.lit("tleague").alias("source_system"),
        pl.lit(11).alias("max_points_per_game"),
        pl.lit(2).alias("advantage_per_game"),
        pl.lit(99).alias("sudden_death_point"),
    )
    null_cfg_matches = _sample_matches().with_columns(
        pl.lit("wtt").alias("source_system"),
        pl.lit(None, dtype=pl.Int64).alias("max_points_per_game"),
        pl.lit(0).alias("advantage_per_game"),
        pl.lit(None, dtype=pl.Int64).alias("sudden_death_point"),
        pl.lit(DECIDER_RULE_STANDARD).alias("decider_game_rule"),
    )

    res_std = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        _sample_matches(),
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    res_null = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        null_cfg_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    res_tl_no_rule = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        tl_no_rule_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    res_tl_reg = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        tl_reg_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    res_tl_po = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        tl_playoff_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    assert res_std.overall is not None
    assert res_null.overall is not None
    assert res_tl_no_rule.overall is not None
    assert res_tl_reg.overall is not None
    assert res_tl_po.overall is not None
    # NULL / 0 scoring config falls back cleanly to standard 11-pt win-by-2
    assert res_null.overall.point_match_log_loss == pytest.approx(
        res_std.overall.point_match_log_loss
    )
    # source_system alone does not trigger 6-6 without decider_game_rule
    assert res_tl_no_rule.overall.point_match_log_loss == pytest.approx(
        res_std.overall.point_match_log_loss
    )
    # T.League Playoff (win-by-2 Games 1-4 + 6-6 Game 5) differs from both WTT and Reg
    assert res_tl_po.overall.point_match_log_loss != pytest.approx(
        res_std.overall.point_match_log_loss
    )
    assert res_tl_reg.overall.point_match_log_loss != pytest.approx(
        res_tl_po.overall.point_match_log_loss
    )
    # Exact set_log_loss split for 2-3 match 103 (y=0, pp=0.38):
    # 2 wins + 2 losses at p_reg_103, plus 1 decider loss at p_dec_103.
    p_reg_103 = point_to_set_win_prob(0.38, margin=1, sudden_death_point=11)
    p_dec_103 = point_to_set_win_prob(
        0.38, margin=2, starting_points=6, sudden_death_point=None
    )
    expected_set_ll = (
        -(
            2 * math.log(p_reg_103)
            + 2 * math.log(1.0 - p_reg_103)
            + math.log(1.0 - p_dec_103)
        )
        / 5.0
    )
    assert res_tl_reg.overall.set_log_loss == pytest.approx(expected_set_ll, abs=1e-9)


def test_first_to_6_sd_decider_binomial_evaluation() -> None:
    import math

    six_pt_matches = _sample_matches().with_columns(
        pl.lit("pl_superliga").alias("source_system"),
        pl.lit(11).alias("max_points_per_game"),
        pl.lit(2).alias("advantage_per_game"),
        pl.lit(None, dtype=pl.Int64).alias("sudden_death_point"),
        pl.lit(DECIDER_RULE_FIRST_TO_6_SD).alias("decider_game_rule"),
    )
    std_rule_matches = _sample_matches().with_columns(
        pl.lit("ettu").alias("source_system"),
        pl.lit(11).alias("max_points_per_game"),
        pl.lit(2).alias("advantage_per_game"),
        pl.lit(None, dtype=pl.Int64).alias("sudden_death_point"),
        pl.lit(DECIDER_RULE_STANDARD).alias("decider_game_rule"),
    )

    res_std = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        _sample_matches(),
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    res_6pt = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        six_pt_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    res_ettu_std = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        std_rule_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    assert res_std.overall is not None
    assert res_6pt.overall is not None
    assert res_ettu_std.overall is not None

    # 'standard' matches default 11-pt win-by-2 regardless of source_system.
    assert res_ettu_std.overall.point_match_log_loss == pytest.approx(
        res_std.overall.point_match_log_loss
    )
    # 'first_to_6_sd' uses 6-point sudden-death Game 5 for any league.
    assert res_6pt.overall.point_match_log_loss != pytest.approx(
        res_std.overall.point_match_log_loss
    )
    p_std_103 = point_to_set_win_prob(0.38)
    p_dec_6pt = point_to_set_win_prob(
        0.38, target=6, margin=1, starting_points=0, sudden_death_point=6
    )
    expected_set_ll = (
        -(
            2 * math.log(p_std_103)
            + 2 * math.log(1.0 - p_std_103)
            + math.log(1.0 - p_dec_6pt)
        )
        / 5.0
    )
    assert res_6pt.overall.set_log_loss == pytest.approx(expected_set_ll, abs=1e-9)

    # Edge-case guards on decider_set_win_prob helper and end-to-end evaluation.
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=None,
        p_regular_set=0.72,
    ) == pytest.approx(0.72)
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_STANDARD,
        p_regular_set=0.72,
    ) == pytest.approx(0.72)
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_START_6_6,
        p_regular_set=0.72,
        target=6,
    ) == pytest.approx(0.72)
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_START_6_6,
        p_regular_set=0.72,
        target=5,
    ) == pytest.approx(0.72)
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_FIRST_TO_6_SD,
        p_regular_set=0.72,
        target=6,
    ) == pytest.approx(0.72)
    with pytest.raises(ValueError, match="Unsupported decider_game_rule"):
        decider_set_win_prob(
            0.58,
            decider_game_rule="unknown_rule",
            p_regular_set=0.72,
        )

    null_rule_matches = _sample_matches().with_columns(
        pl.lit(None, dtype=pl.String).alias("decider_game_rule"),
    )
    res_null_rule = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        null_rule_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    assert res_null_rule.overall is not None
    assert res_null_rule.overall.point_match_log_loss == pytest.approx(
        res_std.overall.point_match_log_loss
    )

    bad_rule_matches = _sample_matches().with_columns(
        pl.lit("bad_rule").alias("decider_game_rule"),
    )
    with pytest.raises(ValueError, match="Unsupported decider_game_rule"):
        evaluate_point_vs_match_accuracy(
            _sample_point_ratings(),
            _sample_match_ratings(),
            bad_rule_matches,
            gender="women",
            best_of_filter=5,
            min_prior_matches=1,
        )


def test_first_to_7_sd_decider_binomial_evaluation() -> None:
    import math

    p_dec_6 = point_to_set_win_prob(
        0.58, target=6, margin=1, starting_points=0, sudden_death_point=6
    )
    p_dec_7 = decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_FIRST_TO_7_SD,
        p_regular_set=0.72,
        target=11,
    )
    p_sd_11 = point_to_set_win_prob(0.58, margin=1, sudden_death_point=11)
    p_std_11 = point_to_set_win_prob(0.58)
    assert p_dec_6 < p_dec_7 < p_sd_11 < p_std_11
    assert p_dec_7 == pytest.approx(
        point_to_set_win_prob(
            0.58, target=7, margin=1, starting_points=0, sudden_death_point=7
        )
    )
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_FIRST_TO_7_SD,
        p_regular_set=0.72,
        target=7,
    ) == pytest.approx(0.72)
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_FIRST_TO_7_SD,
        p_regular_set=0.72,
        target=6,
    ) == pytest.approx(0.72)

    plnt_matches = _sample_matches().with_columns(
        pl.lit("russia").alias("source_system"),
        pl.lit(11).alias("max_points_per_game"),
        pl.lit(1).alias("advantage_per_game"),
        pl.lit(11).alias("sudden_death_point"),
        pl.lit(DECIDER_RULE_FIRST_TO_7_SD).alias("decider_game_rule"),
    )
    res_std = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        _sample_matches(),
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    res_7pt = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        plnt_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    assert res_std.overall is not None
    assert res_7pt.overall is not None
    assert res_7pt.overall.point_match_log_loss != pytest.approx(
        res_std.overall.point_match_log_loss
    )
    p_reg_103 = point_to_set_win_prob(0.38, margin=1, sudden_death_point=11)
    p_dec_103 = point_to_set_win_prob(
        0.38, target=7, margin=1, starting_points=0, sudden_death_point=7
    )
    expected_set_ll = (
        -(
            2 * math.log(p_reg_103)
            + 2 * math.log(1.0 - p_reg_103)
            + math.log(1.0 - p_dec_103)
        )
        / 5.0
    )
    assert res_7pt.overall.set_log_loss == pytest.approx(expected_set_ll, abs=1e-9)


def test_first_to_6_deuce_decider_binomial_evaluation() -> None:
    import math

    p_dec_6_sd = point_to_set_win_prob(
        0.58, target=6, margin=1, starting_points=0, sudden_death_point=6
    )
    p_dec_6_deuce = decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_FIRST_TO_6_DEUCE,
        p_regular_set=0.72,
        target=11,
    )
    p_std_11 = point_to_set_win_prob(0.58)
    assert p_dec_6_sd < p_dec_6_deuce < p_std_11
    assert p_dec_6_deuce == pytest.approx(
        point_to_set_win_prob(
            0.58, target=6, margin=2, starting_points=0, sudden_death_point=None
        )
    )
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_FIRST_TO_6_DEUCE,
        p_regular_set=0.72,
        target=6,
    ) == pytest.approx(0.72)
    assert decider_set_win_prob(
        0.58,
        decider_game_rule=DECIDER_RULE_FIRST_TO_6_DEUCE,
        p_regular_set=0.72,
        target=5,
    ) == pytest.approx(0.72)

    kttp_matches = _sample_matches().with_columns(
        pl.lit("korea").alias("source_system"),
        pl.lit(11).alias("max_points_per_game"),
        pl.lit(2).alias("advantage_per_game"),
        pl.lit(None, dtype=pl.Int64).alias("sudden_death_point"),
        pl.lit(DECIDER_RULE_FIRST_TO_6_DEUCE).alias("decider_game_rule"),
    )
    res_std = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        _sample_matches(),
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    res_6_deuce = evaluate_point_vs_match_accuracy(
        _sample_point_ratings(),
        _sample_match_ratings(),
        kttp_matches,
        gender="women",
        best_of_filter=5,
        min_prior_matches=1,
    )
    assert res_std.overall is not None
    assert res_6_deuce.overall is not None
    assert res_6_deuce.overall.point_match_log_loss != pytest.approx(
        res_std.overall.point_match_log_loss
    )
    p_reg_103 = point_to_set_win_prob(0.38)
    p_dec_103 = point_to_set_win_prob(
        0.38, target=6, margin=2, starting_points=0, sudden_death_point=None
    )
    expected_set_ll = (
        -(
            2 * math.log(p_reg_103)
            + 2 * math.log(1.0 - p_reg_103)
            + math.log(1.0 - p_dec_103)
        )
        / 5.0
    )
    assert res_6_deuce.overall.set_log_loss == pytest.approx(expected_set_ll, abs=1e-9)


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
