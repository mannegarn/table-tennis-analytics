"""Points Glicko-2 Ratings, Binomial Fair-Odds Predictor & Accuracy Page.

Experimental ratings built from fractional point shares
(points_won / total_points), chained through the 11-point win-by-2 set model
and Best-of-5 / Best-of-7 binomial match & exact-score projections, with
calibration benchmarks against Match Glicko-2.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

import polars as pl
import streamlit as st
from lib.data import (
    data_files_exist,
    load_events,
    load_glicko_match_ratings,
    load_glicko_point_ratings,
    load_players,
    load_senior_matches,
    load_snapshot_timestamp,
)
from lib.glicko import build_as_of_event_options
from lib.glicko_ui import (
    ExperimentalAccuracySummaryView,
    ExperimentalMatchupView,
    RecordColumnSpec,
    format_pct,
    render_experimental_accuracy_tab,
    render_experimental_predictor_tab,
    render_glicko_leaderboard_section,
    render_pool_selector,
)
from lib.points_glicko import (
    PointAccuracyEvaluationResult,
    build_point_calibration_chart,
    build_point_glicko_leaderboard,
    build_point_matchup_prediction,
    evaluate_point_vs_match_accuracy,
)
from lib.sets_glicko import BestOfFilter, BestOfFormat
from lib.theme import ensure_standalone_shell

ensure_standalone_shell(load_snapshot_timestamp())

POINT_RECORD_COLUMNS: tuple[RecordColumnSpec, ...] = (
    RecordColumnSpec("matches", "Matches", "%d"),
    RecordColumnSpec("points_won", "Pts W", "%d"),
    RecordColumnSpec("points_lost", "Pts L", "%d"),
    RecordColumnSpec("point_win_pct", "Point %", "%.1f%%"),
)


@st.cache_data(show_spinner=False)
def _cached_point_leaderboard(
    point_ratings_height: int,
    players_height: int,
    gender: Literal["men", "women"],
    as_of_date: date | None,
    min_matches: int,
) -> pl.DataFrame:
    """Compute and cache the Points Glicko-2 leaderboard for active filters."""
    _ = (point_ratings_height, players_height)
    return build_point_glicko_leaderboard(
        load_glicko_point_ratings(),
        load_players(),
        gender=gender,
        as_of_date=as_of_date,
        max_rd=None,
        min_matches=min_matches,
        trend_days=90,
    )


@st.cache_data(show_spinner=False)
def _cached_event_options(
    point_ratings_height: int,
    events_height: int,
    gender: Literal["men", "women"],
) -> list[tuple[str, date | None]]:
    """Build and cache chronological as-of tournament options."""
    _ = (point_ratings_height, events_height)
    return build_as_of_event_options(
        load_glicko_point_ratings(),
        load_events(),
        gender=gender,
    )


@st.cache_data(show_spinner=False)
def _cached_accuracy_eval(
    point_ratings_height: int,
    match_ratings_height: int,
    matches_height: int,
    matches_columns: tuple[str, ...],
    gender: Literal["men", "women"],
    best_of_filter: BestOfFilter,
    min_prior_matches: int,
) -> PointAccuracyEvaluationResult:
    """Compute and cache out-of-sample Points vs Match Glicko-2 accuracy metrics."""
    _ = (point_ratings_height, match_ratings_height, matches_height, matches_columns)
    return evaluate_point_vs_match_accuracy(
        load_glicko_point_ratings(),
        load_glicko_match_ratings(),
        load_senior_matches(),
        gender=gender,
        best_of_filter=best_of_filter,
        min_prior_matches=min_prior_matches,
    )


def _build_matchup_view(
    point_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    p1_sk: int,
    p2_sk: int,
    best_of: BestOfFormat,
) -> ExperimentalMatchupView:
    pred = build_point_matchup_prediction(
        point_ratings,
        match_ratings,
        players,
        events,
        matches,
        p1_sk,
        p2_sk,
        best_of=best_of,
    )
    p1_sub = (
        f"Pt Rating {pred.p1_point_rating:.1f} | Set {format_pct(pred.p1_set_win_prob)}"
        if pred.p1_point_rating is not None
        else None
    )
    p2_sub = (
        f"Pt Rating {pred.p2_point_rating:.1f} | Set {format_pct(pred.p2_set_win_prob)}"
        if pred.p2_point_rating is not None
        else None
    )
    return ExperimentalMatchupView(
        p1_name=pred.p1_name,
        p2_name=pred.p2_name,
        p1_unit_metric_label=f"{pred.p1_name} Point Win %",
        p1_unit_prob=pred.p1_point_win_prob,
        p1_unit_subtitle=p1_sub,
        p2_unit_metric_label=f"{pred.p2_name} Point Win %",
        p2_unit_prob=pred.p2_point_win_prob,
        p2_unit_subtitle=p2_sub,
        p1_match_win_prob=pred.p1_match_win_prob,
        p2_match_win_prob=pred.p2_match_win_prob,
        p1_fair_odds=pred.p1_fair_odds,
        p2_fair_odds=pred.p2_fair_odds,
        p1_match_win_prob_bo5=pred.p1_match_win_prob_bo5,
        p1_match_win_prob_bo7=pred.p1_match_win_prob_bo7,
        binomial_short_label="Points Binomial",
        match_glicko_p1_win_prob=pred.match_glicko_p1_win_prob,
        match_glicko_p2_win_prob=pred.match_glicko_p2_win_prob,
        match_glicko_p1_fair_odds=pred.match_glicko_p1_fair_odds,
        match_glicko_p2_fair_odds=pred.match_glicko_p2_fair_odds,
        exact_scores=pred.exact_scores,
        h2h_total_matches=pred.h2h_total_matches,
        h2h_p1_wins=pred.h2h_p1_wins,
        h2h_p2_wins=pred.h2h_p2_wins,
        h2h_draws=pred.h2h_draws,
        h2h_volume_summary=f"**Points:** {pred.h2h_p1_points:,}-{pred.h2h_p2_points:,}",
        h2h_matches_df=pred.h2h_matches_df,
    )


def _build_accuracy_view(
    point_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    matches: pl.DataFrame,
    gender: Literal["men", "women"],
    best_of_filter: BestOfFilter,
    min_prior: int,
) -> ExperimentalAccuracySummaryView | None:
    res = _cached_accuracy_eval(
        point_ratings.height,
        match_ratings.height,
        matches.height,
        tuple(matches.columns),
        gender,
        best_of_filter,
        min_prior,
    )
    if res.overall is None:
        return None
    ov = res.overall
    rows = (
        [
            {
                "Format": m.label,
                "Matches": m.matches,
                "Points Log-Loss": m.point_match_log_loss,
                "Match Log-Loss": m.match_glicko_log_loss,
                "Points Brier": m.point_match_brier,
                "Match Brier": m.match_glicko_brier,
                "Points Pick %": m.point_match_accuracy,
                "Match Pick %": m.match_glicko_accuracy,
                "Per-Point LL": m.point_log_loss,
                "Per-Set LL": m.set_log_loss,
                "Exact Score LL": m.exact_score_log_loss,
            }
            for m in ([ov, *res.by_format] if len(res.by_format) > 1 else res.by_format)
        ]
        if res.by_format
        else []
    )
    return ExperimentalAccuracySummaryView(
        short_label="Points",
        matches=ov.matches,
        lead_log_loss=ov.point_match_log_loss,
        match_log_loss=ov.match_glicko_log_loss,
        lead_brier=ov.point_match_brier,
        match_brier=ov.match_glicko_brier,
        lead_accuracy=ov.point_match_accuracy,
        match_accuracy=ov.match_glicko_accuracy,
        evaluated_subtitle=(
            f"Pt LL: {ov.point_log_loss:.4f} | Score LL: {ov.exact_score_log_loss:.4f}"
        ),
        summary_rows=rows,
        summary_column_formats={
            "Matches": "%d",
            "Points Log-Loss": "%.4f",
            "Match Log-Loss": "%.4f",
            "Points Brier": "%.4f",
            "Match Brier": "%.4f",
            "Points Pick %": "%.2f%%",
            "Match Pick %": "%.2f%%",
            "Per-Point LL": "%.4f",
            "Per-Set LL": "%.4f",
            "Exact Score LL": "%.4f",
        },
        calibration_fig=build_point_calibration_chart(
            res.calibration_df, show_title=False
        ),
        score_dist_df=res.score_dist_df,
        predicted_bar_name="Points Binomial Predicted",
    )


def _render_page() -> None:
    st.title("Points Glicko-2")
    st.caption(
        "Experimental fractional point-share Glicko-2 ratings, 11-point set -> "
        "Bo5 / Bo7 binomial fair odds, and calibration benchmarks vs. Match Glicko-2."
    )

    if not data_files_exist():
        st.warning(
            "Parquet snapshots are missing in `app/data/`. "
            "Run `make glicko-run && make app-refresh` to generate them."
        )
        return

    point_ratings = load_glicko_point_ratings()
    match_ratings = load_glicko_match_ratings()
    players = load_players()
    events = load_events()
    matches = load_senior_matches()

    _, gender = render_pool_selector("points_glicko_pool_choice")
    event_options = _cached_event_options(point_ratings.height, events.height, gender)

    tab_lb, tab_pred, tab_acc = st.tabs(
        [
            "Leaderboard",
            "Matchup & Fair Odds Predictor",
            "Model Accuracy vs Match Glicko-2",
        ]
    )

    with tab_lb:
        render_glicko_leaderboard_section(
            ratings=point_ratings,
            gender=gender,
            key_prefix="points_glicko",
            event_options=event_options,
            load_leaderboard=lambda as_of_date, min_matches: _cached_point_leaderboard(
                point_ratings.height, players.height, gender, as_of_date, min_matches
            ),
            rating_col_label="Point Rating",
            rating_col_help="Current fractional point-share Glicko-2 rating",
            median_metric_label="Median Point Rating",
            unit_name="Point",
            record_toggle_label="Point record (Matches, Pts W, Pts L, Point %)",
            record_columns=POINT_RECORD_COLUMNS,
            as_of_help="Pick a tournament to view historical Point ratings as of then",
        )

    with tab_pred:
        pool_lb = _cached_point_leaderboard(
            point_ratings.height, players.height, gender, None, 1
        )
        render_experimental_predictor_tab(
            pool_lb=pool_lb,
            gender=gender,
            key_prefix="points",
            build_view=lambda p1_sk, p2_sk, best_of: _build_matchup_view(
                point_ratings,
                match_ratings,
                players,
                events,
                matches,
                p1_sk,
                p2_sk,
                best_of,
            ),
        )

    with tab_acc:
        render_experimental_accuracy_tab(
            gender=gender,
            key_prefix="points",
            evaluate=lambda best_of_filter, min_prior: _build_accuracy_view(
                point_ratings,
                match_ratings,
                matches,
                gender,
                best_of_filter,
                min_prior,
            ),
        )

    st.markdown("<div style='height: 1.5rem;'></div>", unsafe_allow_html=True)
    st.divider()

    with st.expander("Methodology & Rating Rules", expanded=False):
        st.markdown(
            "- **Fractional point-share Glicko-2:** Each completed match updates "
            "ratings using `S = points_won_p1 / (points_won_p1 + points_won_p2)` "
            "(Japan T.League deciding 5th games start at `6-6`, so 6 points per "
            "side are subtracted to count actual points played). "
            "Because typical matches contain 55-120 points, point shares fluctuate "
            "around `0.50` more tightly than binary match results, keeping rating "
            "spreads compact.\n"
            "- **Shared pool & inactivity RD decay:** Uses the same unified "
            "WTT + ITTF-hosted tournaments + German domestic (TTBL, DTTB-Pokal "
            "Herren, 1. Bundesliga "
            "Damen, DTTB-Pokal Damen & German National Championships) + Japan "
            "T.League + ETTU + Polish LOTTO "
            "Superliga & Ekstraklasa + US competitions (MLTT, US National "
            "Championships & US Open) + All-Japan Championships + "
            "UK competitions (British League Premier & English Senior National "
            "Championships) + Chinese domestic competitions (Tier A "
            "matches with point scores) + Swedish competitions (Pingisligan "
            "& Bordtennis-SM) + Ultimate Table Tennis (UTT) + Russian "
            "competitions (PLNT Premier League, Top-16 & FNTR "
            "Supercup) + Korean competitions (KTTP Pro Table Tennis League, "
            "President's Cup & Jongbyeol) + Spanish leagues "
            "(Superdivisión Masculina & Femenina) + Multi-Sport & European "
            "Majors (Tier A matches with point scores) senior "
            "singles pools (Men's and Women's rated separately; Tier B "
            "set-score-only matches from China, Ukraine, and Multi-Sport & "
            "European Majors are excluded from "
            "Points Glicko-2) and base "
            "Glicko-2 parameters (`1500.0`, RD `350.0`, volatility `0.06`, `τ = 0.5`) "
            "with **30-day inactivity RD decay** (`rd_decay_days = 30.0`, capped at "
            "`350.0`), decayed forward to the anchor date on both leaderboards and "
            "the Matchup Predictor.\n"
            "- **Two-step theoretical chain (`Point -> Set -> Match`):** Pre-match "
            "expected point share `p_point` maps to each match's set probability "
            "(Games 1-4 use 11-point win-by-2 for WTT, ITTF-hosted tournaments, "
            "TTBL, TTBL Damen, German National Championships, ETTU, "
            "US National Championships & US Open, "
            "JTTA All-Japan Championships (main draw), UK (British League "
            "Premier & English Senior National Championships main draw), "
            "Chinese domestic competitions, Swedish Pingisligan & Bordtennis-SM, "
            "Russian elite FNTR events (Top-16 & Supercup), "
            "Korean KTTP Pro League, President's Cup & Jongbyeol main draws, "
            "Spanish Superdivisión, "
            "Multi-Sport & European Majors, "
            "T.League Playoffs, and Polish Ekstraklasa "
            "/ pre-2026-27 Men's "
            "Superliga, or 10-10 sudden death for T.League Regular Season, "
            "2026-27+ Polish Men's Superliga, and Russian PLNT Premier "
            "League; T.League Bo5 Game 5 deciders "
            "start at 6-6 win-by-2, ETTU Champions League / Europe Cup "
            "and Polish Superliga (2023-24+) / Ekstraklasa (2025-26+) Bo5 "
            "Game 5 deciders play first to 6 with 5-5 sudden death, "
            "Russian PLNT Bo5 Game 5 deciders play first to 7 with 6-6 sudden "
            "death, and Korean KTTP Bo5 Game 5 deciders play first to 6 "
            "win-by-2 (`first_to_6_deuce`)), and then "
            "to Bo5 / Bo7 match and exact-score probabilities (MLTT and UTT "
            "fixed 3-game matches are rated in the point pool and excluded "
            "from Bo5 / Bo7 accuracy evaluation).\n"
            "- **Out-of-sample evaluation:** Every match in the accuracy tab uses "
            "strictly **pre-match** point ratings (`p1_expected_win_prob`) before "
            "that match is played."
        )


_render_page()
