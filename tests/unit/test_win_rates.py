"""Unit tests for Win Rates binomial models, logistic fit, aggregations, and UI."""

from __future__ import annotations

import numpy as np
import polars as pl
import pytest
from app.lib.win_rates import (
    binomial_match_probability,
    binomial_point_to_match_probability,
    build_combined_point_set_stats,
    build_delta_extremes,
    build_format_win_rates,
    build_match_point_share_bins,
    build_match_point_share_chart,
    build_win_rate_scatter,
    compute_binomial_expected,
    filter_win_rate_rows,
    fit_logistic_curve,
    win_set_probability,
)
from streamlit.testing.v1 import AppTest

from tt_stats.core.config import project_root


def test_binomial_boundary_and_symmetry_invariants() -> None:
    grid = np.array([0.0, 0.25, 0.4, 0.5, 0.6, 0.75, 1.0], dtype=np.float64)

    set_probs = win_set_probability(grid)
    bo5_from_set = binomial_match_probability(grid, 5)
    bo7_from_set = binomial_match_probability(grid, 7)
    bo5_from_pt = binomial_point_to_match_probability(grid, 5)
    bo7_from_pt = binomial_point_to_match_probability(grid, 7)

    # Exact endpoints and 50/50 symmetry point
    for arr in (set_probs, bo5_from_set, bo7_from_set, bo5_from_pt, bo7_from_pt):
        assert arr[0] == pytest.approx(0.0, abs=1e-12)
        assert arr[3] == pytest.approx(0.5, abs=1e-12)
        assert arr[-1] == pytest.approx(1.0, abs=1e-12)
        # Symmetry: f(1 - p) == 1 - f(p)
        assert np.allclose(arr + arr[::-1], 1.0, atol=1e-12)

    # Leverage ordering for p > 0.5: Bo7 > Bo5 > Set > Point
    p_hi = 0.55
    s_hi = float(win_set_probability(p_hi))
    m5_hi = float(binomial_point_to_match_probability(p_hi, 5))
    m7_hi = float(binomial_point_to_match_probability(p_hi, 7))
    assert p_hi < s_hi < m5_hi < m7_hi < 1.0

    # Rule-aware set probabilities: standard 11-pt > 10-10 sudden death > 6-6 deciders
    s_sd = float(win_set_probability(p_hi, margin=1, sudden_death_point=11))
    s_6_6_po = float(win_set_probability(p_hi, starting_points=6, margin=2))
    s_6_6_sd = float(
        win_set_probability(p_hi, starting_points=6, margin=1, sudden_death_point=11)
    )
    assert p_hi < s_6_6_sd < s_6_6_po < s_sd < s_hi < 1.0
    for kwargs in (
        {"margin": 1, "sudden_death_point": 11},
        {"starting_points": 6, "margin": 2},
        {"starting_points": 6, "margin": 1, "sudden_death_point": 11},
        {"margin": 2, "sudden_death_point": 15},
    ):
        vals = win_set_probability(grid, **kwargs)
        assert vals[0] == pytest.approx(0.0, abs=1e-12)
        assert vals[3] == pytest.approx(0.5, abs=1e-12)
        assert vals[-1] == pytest.approx(1.0, abs=1e-12)
        assert np.allclose(vals + vals[::-1], 1.0, atol=1e-12)


def test_binomial_match_probability_rejects_even_best_of() -> None:
    with pytest.raises(ValueError, match="positive odd integer"):
        binomial_match_probability(0.5, 4)


def test_fit_logistic_curve_bounded_and_monotonic() -> None:
    xs = np.linspace(35.0, 65.0, 40, dtype=np.float64)
    ys = compute_binomial_expected(xs, mode="point_to_set")
    fit = fit_logistic_curve(xs, ys)

    assert fit is not None
    assert fit.rmse < 1.0
    assert np.all((fit.curve_y > 0.0) & (fit.curve_y < 100.0))
    assert np.all(np.diff(fit.curve_y) > 0.0)

    # Too few points returns None cleanly
    assert fit_logistic_curve(xs[:3], ys[:3]) is None


def test_aggregations_exclude_walkovers_and_separate_formats() -> None:
    players = pl.DataFrame(
        {
            "player_sk": [1, 2],
            "player_name": ["Alice CHEN", "Bob MULLER"],
            "organization_code": ["CHN", "GER"],
            "gender": ["F", "M"],
            "style": ["Defender", None],
            "grip": ["Shakehand", "Penhold"],
            "hand": ["Right", None],
        }
    )
    matches = pl.DataFrame(
        {
            "match_sk": [10, 11, 12, 13, 14, 15],
            "p1_player_sk": [1, 1, 1, 1, 1, 1],
            "p2_player_sk": [2, 2, 2, 2, 2, 2],
            "winner_side": [1, 2, 1, 1, 1, 1],
            "best_of": [5, 7, 5, 5, 5, 5],
            "result_type": [
                "played",
                "played",
                "walkover",
                "injury",
                "retired",
                "played",
            ],
            "is_default_result": [False, False, True, True, True, False],
            "is_rating_eligible": [True, True, False, False, False, False],
            "has_result": [True, True, True, True, True, True],
            # Match 10 simulates a 6-6 decider adjustment (-6 each from 33-27 -> 27-21)
            "points_won_p1": [27, 20, 0, 0, 0, 33],
            "points_won_p2": [21, 44, 0, 0, 0, 0],
        }
    )
    games = pl.DataFrame(
        {
            "match_sk": [10, 10, 10, 11, 11, 11, 11, 15, 15, 15],
            "p1_points": [11, 11, 11, 5, 5, 5, 5, 11, 11, 11],
            "p2_points": [9, 9, 9, 11, 11, 11, 11, 0, 0, 0],
            "winner_side": [1, 1, 1, 2, 2, 2, 2, 1, 1, 1],
            "is_valid_game_score": [True] * 10,
        }
    )

    combined = build_combined_point_set_stats(matches, games, players)
    by_format = build_format_win_rates(matches, games, players)

    # Walkover, injury, retired, and non-rating-eligible handicap matches excluded -> 2
    # Points use adjusted points_won_p1/p2 (27+20=47 won, 48+64=112 played)
    alice_comb = combined.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert alice_comb["Matches"] == 2
    assert alice_comb["Sets Played"] == 7
    assert alice_comb["Sets Won"] == 3
    assert alice_comb["Points Won"] == 47
    assert alice_comb["Points Played"] == 112
    assert alice_comb["Style"] == "Defender"

    bob_comb = combined.filter(pl.col("player_sk") == 2).row(0, named=True)
    assert bob_comb["Style"] == "Unknown"
    assert bob_comb["Hand"] == "Unknown"

    # By-format keeps Bo5 and Bo7 strictly separate
    alice_bo5 = by_format.filter(
        (pl.col("player_sk") == 1) & (pl.col("Best Of") == 5)
    ).row(0, named=True)
    alice_bo7 = by_format.filter(
        (pl.col("player_sk") == 1) & (pl.col("Best Of") == 7)
    ).row(0, named=True)
    assert alice_bo5["Matches"] == 1
    assert alice_bo5["Win %"] == 100.0
    assert alice_bo7["Matches"] == 1
    assert alice_bo7["Win %"] == 0.0

    # Scatter builder runs cleanly and highlights Defender on top
    filtered = filter_win_rate_rows(by_format, best_of=5, min_matches=1)
    fig, metrics = build_win_rate_scatter(
        filtered,
        mode="set_to_match",
        title="Set vs Match",
        best_of=5,
        show_logistic_fit=False,
        highlight_player="Alice CHEN",
    )
    assert metrics.n_players == 2
    assert metrics.n_defenders == 1
    assert len(fig.data) >= 3
    assert not any("Unknown" in (trace.name or "") for trace in fig.data)

    above, below = build_delta_extremes(
        filtered, mode="set_to_match", best_of=5, top_n=1
    )
    assert above.height == 1
    assert below.height == 1
    assert above["Delta (pp)"][0] >= below["Delta (pp)"][0]


def test_match_point_share_bins_symmetry_and_chart() -> None:
    matches = pl.DataFrame(
        {
            "match_sk": [1, 2, 3, 4, 5, 6],
            "p1_player_sk": [10, 10, 10, 10, 10, 10],
            "p2_player_sk": [20, 20, 20, 20, 20, 20],
            "winner_side": [1, 1, 2, 1, 1, 1],
            "gender_category": ["men", "men", "women", "men", "men", "women"],
            "best_of": [5, 5, 5, 7, 5, 5],
            "result_type": [
                "played",
                "played",
                "played",
                "played",
                "walkover",
                "played",
            ],
            "is_default_result": [False, False, False, False, True, False],
            "is_rating_eligible": [True, True, True, True, False, False],
            "has_result": [True, True, True, True, True, True],
            # Match 1: winner p1 won <50% points (45 vs 55 -> 45%)
            # Match 2: exact 50% tie (50 vs 50 -> 50%)
            # Match 3: women's Bo5 (40 vs 60 -> winner p2 has 60%)
            # Match 4: Bo7 (60 vs 40 -> winner p1 has 60%)
            # Match 5: walkover -> must be excluded
            # Match 6: non-rating-eligible handicap match -> must be excluded
            "points_won_p1": [45, 50, 40, 60, 11, 33],
            "points_won_p2": [55, 50, 60, 40, 0, 10],
        }
    )

    with pytest.raises(ValueError, match="best_of must be 5 or 7"):
        build_match_point_share_bins(matches, best_of=3)

    bins_bo5, n_matches, won_lt50, won_at50 = build_match_point_share_bins(
        matches, best_of=5, gender="All"
    )
    assert n_matches == 3
    assert won_lt50 == 1
    assert won_at50 == 1

    # Symmetry: 50% bin has 50.0% win rate; bin 45% + bin 55% == 100.0%
    by_bin = {r["Point % Bin"]: r for r in bins_bo5.iter_rows(named=True)}
    assert by_bin[50]["Win %"] == 50.0
    assert by_bin[45]["Win %"] + by_bin[55]["Win %"] == pytest.approx(100.0)
    assert by_bin[40]["Win %"] + by_bin[60]["Win %"] == pytest.approx(100.0)

    # Gender filter isolates Women's Bo5 (1 match)
    bins_w, n_w, w_lt50, _ = build_match_point_share_bins(
        matches, best_of=5, gender="Women"
    )
    assert n_w == 1
    assert w_lt50 == 0
    assert bins_w["Point % Bin"].to_list() == [40, 60]

    # Chart builder: 4 traces (Bar + Trend + Binomial + Logistic) and focused x-span
    fig, metrics = build_match_point_share_chart(
        bins_bo5,
        best_of=5,
        n_matches=n_matches,
        won_below_50=won_lt50,
        won_at_50=won_at50,
        show_logistic_fit=True,
    )
    assert metrics.n_matches == 3
    assert metrics.binomial_rmse is not None
    assert len(fig.data) == 4
    x_range = list(fig.layout.xaxis.range)
    assert x_range[0] > 0.0
    assert x_range[1] < 100.0

    # Empty bins handled cleanly
    empty_fig, empty_metrics = build_match_point_share_chart(
        bins_bo5.head(0),
        best_of=5,
        n_matches=0,
        won_below_50=0,
        won_at_50=0,
    )
    assert empty_metrics.n_matches == 0
    assert len(empty_fig.data) == 0


def test_win_rates_edge_cases_null_fallback_and_empty() -> None:
    players = pl.DataFrame(
        {
            "player_sk": [1, 2],
            "player_name": ["Alice CHEN", "Bob MULLER"],
            "organization_code": ["CHN", "GER"],
            "gender": ["F", "M"],
            "style": ["Attacker", "Defender"],
            "grip": ["Shakehand", "Shakehand"],
            "hand": ["Right", "Left"],
        }
    )
    games = pl.DataFrame(
        {
            "match_sk": [1, 1, 1, 2, 2, 2, 3, 3, 3],
            "p1_points": [11, 11, 11, 11, 11, 11, 11, 11, 11],
            "p2_points": [5, 5, 5, 8, 8, 8, 7, 7, 7],
            "winner_side": [1] * 9,
            "is_valid_game_score": [True] * 9,
        }
    )
    # Match 1: asymmetric null points_won_p2 -> paired fallback to game sum (33 vs 15)
    # Match 2: zero points_won -> paired fallback to game sum (33 vs 24)
    # Match 3: is_rating_eligible=None -> excluded
    matches_partial = pl.DataFrame(
        {
            "match_sk": [1, 2, 3],
            "p1_player_sk": [1, 1, 1],
            "p2_player_sk": [2, 2, 2],
            "winner_side": [1, 1, 1],
            "best_of": [5, 5, 5],
            "result_type": ["played", "played", "played"],
            "is_default_result": [False, False, False],
            "is_rating_eligible": [True, True, None],
            "has_result": [True, True, True],
            "points_won_p1": [99, 0, 33],
            "points_won_p2": [None, 0, 21],
        }
    )
    comb = build_combined_point_set_stats(matches_partial, games, players)
    alice = comb.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert alice["Matches"] == 2
    assert alice["Points Won"] == 66
    assert alice["Points Played"] == 105

    # Missing points_won columns also fall back cleanly to summed game points
    comb_no_pts = build_combined_point_set_stats(
        matches_partial.drop(["points_won_p1", "points_won_p2"]),
        games,
        players,
    )
    alice_no_pts = comb_no_pts.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert alice_no_pts["Points Won"] == 66
    assert alice_no_pts["Points Played"] == 105

    # Empty matches/games return empty tables cleanly
    empty_comb = build_combined_point_set_stats(
        matches_partial.head(0), games.head(0), players
    )
    empty_fmt = build_format_win_rates(matches_partial.head(0), games.head(0), players)
    assert empty_comb.is_empty()
    assert empty_fmt.is_empty()


def test_tier_b_overall_only_matches_do_not_skew_win_rate_denominators() -> None:
    """Tier B rating-eligible matches without per-game rows must be excluded
    from Match %, Set %, and Point % together so denominators never diverge.
    """
    players = pl.DataFrame(
        {
            "player_sk": [1, 2],
            "player_name": ["Fan Zhendong", "Wang Chuqin"],
            "organization_code": ["CHN", "CHN"],
            "gender": ["M", "M"],
            "style": ["Attacker", "Attacker"],
            "grip": ["Shakehand", "Shakehand"],
            "hand": ["Right", "Left"],
        }
    )
    matches = pl.DataFrame(
        {
            "match_sk": [1, 2, 3],
            "p1_player_sk": [1, 1, 1],
            "p2_player_sk": [2, 2, 2],
            "winner_side": [1, 2, 2],
            "gender_category": ["men", "men", "men"],
            "best_of": [5, 5, 5],
            "result_type": ["played", "played", "played"],
            "is_default_result": [False, False, False],
            "is_rating_eligible": [True, True, True],
            "has_result": [True, True, True],
            # Match 1: Tier A with full game scores (Fan wins 3-0)
            # Matches 2 & 3: Tier B overall-only (Wang wins 3-1, no game/point rows)
            "points_won_p1": [33, None, None],
            "points_won_p2": [18, None, None],
        }
    )
    games = pl.DataFrame(
        {
            "match_sk": [1, 1, 1],
            "p1_points": [11, 11, 11],
            "p2_points": [6, 6, 6],
            "winner_side": [1, 1, 1],
            "is_valid_game_score": [True, True, True],
        }
    )

    combined = build_combined_point_set_stats(matches, games, players)
    by_format = build_format_win_rates(matches, games, players)
    _, n_bins_matches, _, _ = build_match_point_share_bins(matches, best_of=5)

    fan_comb = combined.filter(pl.col("player_sk") == 1).row(0, named=True)
    fan_bo5 = by_format.filter(
        (pl.col("player_sk") == 1) & (pl.col("Best Of") == 5)
    ).row(0, named=True)
    assert fan_comb["Matches"] == 1
    assert fan_bo5["Matches"] == 1
    assert fan_bo5["Wins"] == 1
    assert fan_bo5["Win %"] == 100.0
    assert fan_bo5["Set %"] == 100.0
    assert n_bins_matches == 1


def test_win_rates_page_renders_and_filters_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_dir = project_root() / "app"
    monkeypatch.syspath_prepend(str(app_dir))
    page = AppTest.from_file(app_dir / "pages" / "3_Win_Rates.py").run(timeout=30)
    assert not page.exception

    # Verify all 3 per-plot Min Matches sliders exist with default 10
    assert len(page.slider) == 3
    for slider in page.slider:
        assert slider.value == 10

    # Verify section ordering: 1..3 player plots + 4 per-match histogram
    subheaders = [s.value for s in page.subheader]
    assert subheaders[:4] == [
        "1. Match Win Rate vs Point Win Rate",
        "2. Match Win Rate vs Set Win Rate",
        "3. Set Win Rate vs Point Win Rate",
        "4. Match Point Share vs Match Win Probability (Per-Match)",
    ]

    # Toggle logistic S-curve on Plot 1, adjust Plot 2, and test Plot 4 controls
    page.toggle(key="pt_vs_match_logistic").set_value(True)
    page.slider(key="set_vs_match_min_matches").set_value(5)
    page.segmented_control(key="match_pt_share_gender").set_value("Women")
    page.segmented_control(key="match_pt_share_format").set_value("Best of 7")
    page.toggle(key="match_pt_share_logistic").set_value(False)
    page.run(timeout=30)
    assert not page.exception
