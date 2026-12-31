"""Sets Glicko-2 Ratings, Binomial Fair-Odds Predictor & Accuracy Page.

Experimental ratings built from fractional set shares (sets_won / total_sets),
paired with Best-of-5 / Best-of-7 binomial match & exact-score projections,
zero-vig fair decimal odds, and calibration benchmarks against Match Glicko-2.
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
    load_glicko_set_ratings,
    load_players,
    load_senior_matches,
    load_snapshot_timestamp,
)
from lib.glicko import build_as_of_event_options
from lib.glicko_ui import (
    ExperimentalAccuracySummaryView,
    ExperimentalMatchupView,
    RecordColumnSpec,
    render_experimental_accuracy_tab,
    render_experimental_predictor_tab,
    render_glicko_leaderboard_section,
    render_pool_selector,
)
from lib.sets_glicko import (
    AccuracyEvaluationResult,
    BestOfFilter,
    BestOfFormat,
    build_calibration_chart,
    build_set_glicko_leaderboard,
    build_set_matchup_prediction,
    evaluate_set_vs_match_accuracy,
)
from lib.theme import ensure_standalone_shell

ensure_standalone_shell(load_snapshot_timestamp())

SET_RECORD_COLUMNS: tuple[RecordColumnSpec, ...] = (
    RecordColumnSpec("matches", "Matches", "%d"),
    RecordColumnSpec("sets_won", "Sets W", "%d"),
    RecordColumnSpec("sets_lost", "Sets L", "%d"),
    RecordColumnSpec("set_win_pct", "Set %", "%.1f%%"),
)


@st.cache_data(show_spinner=False)
def _cached_set_leaderboard(
    set_ratings_height: int,
    players_height: int,
    gender: Literal["men", "women"],
    as_of_date: date | None,
    min_matches: int,
) -> pl.DataFrame:
    """Compute and cache the Sets Glicko-2 leaderboard for active filters."""
    _ = (set_ratings_height, players_height)
    return build_set_glicko_leaderboard(
        load_glicko_set_ratings(),
        load_players(),
        gender=gender,
        as_of_date=as_of_date,
        max_rd=None,
        min_matches=min_matches,
        trend_days=90,
    )


@st.cache_data(show_spinner=False)
def _cached_event_options(
    set_ratings_height: int,
    events_height: int,
    gender: Literal["men", "women"],
) -> list[tuple[str, date | None]]:
    """Build and cache chronological as-of tournament options."""
    _ = (set_ratings_height, events_height)
    return build_as_of_event_options(
        load_glicko_set_ratings(),
        load_events(),
        gender=gender,
    )


@st.cache_data(show_spinner=False)
def _cached_accuracy_eval(
    set_ratings_height: int,
    match_ratings_height: int,
    matches_height: int,
    gender: Literal["men", "women"],
    best_of_filter: BestOfFilter,
    min_prior_matches: int,
) -> AccuracyEvaluationResult:
    """Compute and cache out-of-sample Sets vs Match Glicko-2 accuracy metrics."""
    _ = (set_ratings_height, match_ratings_height, matches_height)
    return evaluate_set_vs_match_accuracy(
        load_glicko_set_ratings(),
        load_glicko_match_ratings(),
        load_senior_matches(),
        gender=gender,
        best_of_filter=best_of_filter,
        min_prior_matches=min_prior_matches,
    )


def _build_matchup_view(
    set_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    p1_sk: int,
    p2_sk: int,
    best_of: BestOfFormat,
) -> ExperimentalMatchupView:
    pred = build_set_matchup_prediction(
        set_ratings,
        match_ratings,
        players,
        events,
        matches,
        p1_sk,
        p2_sk,
        best_of=best_of,
    )
    return ExperimentalMatchupView(
        p1_name=pred.p1_name,
        p2_name=pred.p2_name,
        p1_unit_metric_label=f"{pred.p1_name} Set Win %",
        p1_unit_prob=pred.p1_set_win_prob,
        p1_unit_subtitle=(
            f"Set Rating {pred.p1_set_rating:.1f}"
            if pred.p1_set_rating is not None
            else None
        ),
        p2_unit_metric_label=f"{pred.p2_name} Set Win %",
        p2_unit_prob=pred.p2_set_win_prob,
        p2_unit_subtitle=(
            f"Set Rating {pred.p2_set_rating:.1f}"
            if pred.p2_set_rating is not None
            else None
        ),
        p1_match_win_prob=pred.p1_match_win_prob,
        p2_match_win_prob=pred.p2_match_win_prob,
        p1_fair_odds=pred.p1_fair_odds,
        p2_fair_odds=pred.p2_fair_odds,
        p1_match_win_prob_bo5=pred.p1_match_win_prob_bo5,
        p1_match_win_prob_bo7=pred.p1_match_win_prob_bo7,
        binomial_short_label="Sets Binomial",
        match_glicko_p1_win_prob=pred.match_glicko_p1_win_prob,
        match_glicko_p2_win_prob=pred.match_glicko_p2_win_prob,
        match_glicko_p1_fair_odds=pred.match_glicko_p1_fair_odds,
        match_glicko_p2_fair_odds=pred.match_glicko_p2_fair_odds,
        exact_scores=pred.exact_scores,
        h2h_total_matches=pred.h2h_total_matches,
        h2h_p1_wins=pred.h2h_p1_wins,
        h2h_p2_wins=pred.h2h_p2_wins,
        h2h_draws=pred.h2h_draws,
        h2h_volume_summary=f"**Sets:** {pred.h2h_p1_sets}-{pred.h2h_p2_sets}",
        h2h_matches_df=pred.h2h_matches_df,
    )


def _build_accuracy_view(
    set_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    matches: pl.DataFrame,
    gender: Literal["men", "women"],
    best_of_filter: BestOfFilter,
    min_prior: int,
) -> ExperimentalAccuracySummaryView | None:
    res = _cached_accuracy_eval(
        set_ratings.height,
        match_ratings.height,
        matches.height,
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
                "Sets Log-Loss": m.set_match_log_loss,
                "Match Log-Loss": m.match_glicko_log_loss,
                "Sets Brier": m.set_match_brier,
                "Match Brier": m.match_glicko_brier,
                "Sets Pick %": m.set_match_accuracy,
                "Match Pick %": m.match_glicko_accuracy,
                "Per-Set LL": m.set_log_loss,
                "Exact Score LL": m.exact_score_log_loss,
            }
            for m in ([ov, *res.by_format] if len(res.by_format) > 1 else res.by_format)
        ]
        if res.by_format
        else []
    )
    return ExperimentalAccuracySummaryView(
        short_label="Sets",
        matches=ov.matches,
        lead_log_loss=ov.set_match_log_loss,
        match_log_loss=ov.match_glicko_log_loss,
        lead_brier=ov.set_match_brier,
        match_brier=ov.match_glicko_brier,
        lead_accuracy=ov.set_match_accuracy,
        match_accuracy=ov.match_glicko_accuracy,
        evaluated_subtitle=(
            f"Set LL: {ov.set_log_loss:.4f} | Score LL: {ov.exact_score_log_loss:.4f}"
        ),
        summary_rows=rows,
        summary_column_formats={
            "Matches": "%d",
            "Sets Log-Loss": "%.4f",
            "Match Log-Loss": "%.4f",
            "Sets Brier": "%.4f",
            "Match Brier": "%.4f",
            "Sets Pick %": "%.2f%%",
            "Match Pick %": "%.2f%%",
            "Per-Set LL": "%.4f",
            "Exact Score LL": "%.4f",
        },
        calibration_fig=build_calibration_chart(res.calibration_df, show_title=False),
        score_dist_df=res.score_dist_df,
        predicted_bar_name="Sets Binomial Predicted",
    )


def _render_page() -> None:
    st.title("Sets Glicko-2")
    st.caption(
        "Experimental fractional set-share Glicko-2 ratings, Best-of-5 / Best-of-7 "
        "binomial fair odds, and calibration benchmarks vs. Match Glicko-2."
    )

    if not data_files_exist():
        st.warning(
            "Parquet snapshots are missing in `app/data/`. "
            "Run `make glicko-run && make app-refresh` to generate them."
        )
        return

    set_ratings = load_glicko_set_ratings()
    match_ratings = load_glicko_match_ratings()
    players = load_players()
    events = load_events()
    matches = load_senior_matches()

    _, gender = render_pool_selector("sets_glicko_pool_choice")
    event_options = _cached_event_options(set_ratings.height, events.height, gender)

    tab_lb, tab_pred, tab_acc = st.tabs(
        [
            "Leaderboard",
            "Matchup & Fair Odds Predictor",
            "Model Accuracy vs Match Glicko-2",
        ]
    )

    with tab_lb:
        render_glicko_leaderboard_section(
            ratings=set_ratings,
            gender=gender,
            key_prefix="sets_glicko",
            event_options=event_options,
            load_leaderboard=lambda as_of_date, min_matches: _cached_set_leaderboard(
                set_ratings.height, players.height, gender, as_of_date, min_matches
            ),
            rating_col_label="Set Rating",
            rating_col_help="Current fractional set-share Glicko-2 rating",
            median_metric_label="Median Set Rating",
            unit_name="Set",
            record_toggle_label="Set record (Matches, Sets W, Sets L, Set %)",
            record_columns=SET_RECORD_COLUMNS,
            as_of_help="Pick any tournament to view historical Set ratings as of then",
        )

    with tab_pred:
        pool_lb = _cached_set_leaderboard(
            set_ratings.height, players.height, gender, None, 1
        )
        render_experimental_predictor_tab(
            pool_lb=pool_lb,
            gender=gender,
            key_prefix="sets",
            build_view=lambda p1_sk, p2_sk, best_of: _build_matchup_view(
                set_ratings,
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
            key_prefix="sets",
            evaluate=lambda best_of_filter, min_prior: _build_accuracy_view(
                set_ratings,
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
            "- **Fractional set-share Glicko-2:** Each completed match with valid "
            "set counts updates ratings using `S = games_won_p1 / (games_won_p1 + "
            "games_won_p2)` (`3-0` -> `1.00`, `3-1` -> `0.75`, `3-2` -> `0.60`), "
            "preserving margin-of-victory signal lost by binary `1/0` outcomes.\n"
            "- **Shared pool & inactivity RD decay:** Uses the same unified "
            "WTT + ITTF-hosted tournaments + German domestic (TTBL, DTTB-Pokal "
            "Herren, 1. Bundesliga "
            "Damen, DTTB-Pokal Damen & German National Championships) + Japan "
            "T.League + ETTU + Polish LOTTO "
            "Superliga & Ekstraklasa + US competitions (MLTT, US National "
            "Championships & US Open) + All-Japan Championships + "
            "UK competitions (British League Premier & English Senior National "
            "Championships) + Chinese domestic competitions + "
            "Swedish competitions (Pingisligan & Bordtennis-SM) + "
            "Ultimate Table Tennis (UTT) + Ukrainian competitions "
            "(Super League & Super Cup) + "
            "Russian competitions (PLNT Premier League, Top-16 & "
            "FNTR Supercup) + Korean competitions (KTTP Pro Table Tennis "
            "League, President's Cup & Jongbyeol) + Spanish leagues "
            "(Superdivisión Masculina & Femenina) + Multi-Sport & European "
            "Majors senior "
            "singles pools (Men's and Women's rated separately) and base "
            "Glicko-2 parameters (`1500.0`, RD `350.0`, volatility `0.06`, `τ = 0.5`) "
            "with **30-day inactivity RD decay** (`rd_decay_days = 30.0`, capped at "
            "`350.0`), decayed forward to the anchor date on both leaderboards and "
            "the Matchup Predictor.\n"
            "- **Format-aware binomial projection:** Given pre-match expected set "
            "share `p_set`, Best-of-5 and Best-of-7 match and exact-score "
            "probabilities follow negative-binomial series expansion (`3` or `4` "
            "sets needed to win), converted to zero-vig fair odds (`1 / p`).\n"
            "- **Out-of-sample evaluation:** Every match in the accuracy tab uses "
            "strictly **pre-match** ratings (`p1_expected_win_prob`) before that "
            "match's sets are observed."
        )


_render_page()
