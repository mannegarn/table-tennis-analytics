"""Sets-level Glicko-2 leaderboard, fair-odds predictor, and accuracy analytics.

Pure Python + Polars + Plotly with no Streamlit UI calls so all calculations
and chart builders can be unit-tested directly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import plotly.graph_objects as go
import polars as pl

from .binomial_eval import (
    BestOfFilter,
    BestOfFormat,
    ExactScoreOutcome,
    SetProbEvalItem,
    binomial_exact_score_probs,
    binomial_match_win_prob,
    build_binomial_calibration_chart,
    build_binomial_calibration_frame,
    build_binomial_score_dist_frame,
    build_exact_score_chart,
    build_score_distribution_chart,
    build_volume_glicko_leaderboard,
    clip_prob,
    exact_score_prob,
    implied_decimal_odds,
    sum_direct_pair_totals,
)
from .glicko import (
    DEFAULT_INITIAL_RD,
    DEFAULT_RD_DECAY_DAYS,
    build_head_to_head,
)
from .upsets import attach_prior_match_counts

__all__ = [
    "AccuracyEvaluationResult",
    "BestOfFilter",
    "BestOfFormat",
    "ExactScoreOutcome",
    "FormatAccuracyMetrics",
    "SetMatchupPrediction",
    "binomial_exact_score_probs",
    "binomial_match_win_prob",
    "build_calibration_chart",
    "build_exact_score_chart",
    "build_score_distribution_chart",
    "build_set_glicko_leaderboard",
    "build_set_matchup_prediction",
    "evaluate_set_vs_match_accuracy",
    "implied_decimal_odds",
]

SETS_MODEL_LABEL = "Sets Glicko-2 (Binomial)"


@dataclass(frozen=True)
class SetMatchupPrediction:
    """Combined Sets Glicko-2 binomial predictor and Match Glicko-2 comparison."""

    p1_player_sk: int
    p2_player_sk: int
    p1_name: str
    p2_name: str
    best_of: BestOfFormat
    p1_set_rating: float | None
    p1_set_rd: float | None
    p2_set_rating: float | None
    p2_set_rd: float | None
    p1_set_win_prob: float | None
    p2_set_win_prob: float | None
    p1_match_win_prob_bo5: float | None
    p1_match_win_prob_bo7: float | None
    p1_match_win_prob: float | None
    p2_match_win_prob: float | None
    p1_fair_odds: float | None
    p2_fair_odds: float | None
    match_glicko_p1_rating: float | None
    match_glicko_p2_rating: float | None
    match_glicko_p1_win_prob: float | None
    match_glicko_p2_win_prob: float | None
    match_glicko_p1_fair_odds: float | None
    match_glicko_p2_fair_odds: float | None
    exact_scores: list[ExactScoreOutcome]
    h2h_total_matches: int
    h2h_p1_wins: int
    h2h_p2_wins: int
    h2h_draws: int
    h2h_p1_sets: int
    h2h_p2_sets: int
    h2h_matches_df: pl.DataFrame


@dataclass(frozen=True)
class FormatAccuracyMetrics:
    """Out-of-sample predictive accuracy metrics comparing Sets vs Match Glicko-2."""

    label: str
    matches: int
    set_match_log_loss: float
    match_glicko_log_loss: float
    set_match_brier: float
    match_glicko_brier: float
    set_match_accuracy: float
    match_glicko_accuracy: float
    set_log_loss: float
    exact_score_log_loss: float


@dataclass(frozen=True)
class AccuracyEvaluationResult:
    """Full backtest summary, calibration curve table, and exact-score frequencies."""

    overall: FormatAccuracyMetrics | None
    by_format: list[FormatAccuracyMetrics]
    calibration_df: pl.DataFrame
    score_dist_df: pl.DataFrame


def build_set_glicko_leaderboard(
    set_ratings: pl.DataFrame,
    players: pl.DataFrame,
    *,
    gender: Literal["men", "women"],
    as_of_date: date | None = None,
    max_rd: float | None = None,
    min_matches: int = 1,
    trend_days: int = 90,
    rd_decay_days: float | None = DEFAULT_RD_DECAY_DAYS,
    initial_rd: float = DEFAULT_INITIAL_RD,
    theme: Literal["dark", "light"] = "dark",
    placeholders_dir: Path | None = None,
) -> pl.DataFrame:
    """Build a ranked Sets Glicko-2 leaderboard with set win/loss totals."""
    return build_volume_glicko_leaderboard(
        set_ratings,
        players,
        gender=gender,
        won_p1_col="games_won_p1",
        won_p2_col="games_won_p2",
        won_alias="sets_won",
        lost_alias="sets_lost",
        played_alias="sets_played",
        pct_alias="set_win_pct",
        as_of_date=as_of_date,
        max_rd=max_rd,
        min_matches=min_matches,
        trend_days=trend_days,
        rd_decay_days=rd_decay_days,
        initial_rd=initial_rd,
        theme=theme,
        placeholders_dir=placeholders_dir,
    )


def build_set_matchup_prediction(
    set_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    p1_player_sk: int,
    p2_player_sk: int,
    *,
    best_of: BestOfFormat = 5,
    as_of_date: date | None = None,
    rd_decay_days: float | None = DEFAULT_RD_DECAY_DAYS,
    initial_rd: float = DEFAULT_INITIAL_RD,
) -> SetMatchupPrediction:
    """Compute Sets Glicko-2 binomial odds, exact scores, and Match comparison."""
    set_h2h = build_head_to_head(
        set_ratings,
        players,
        events,
        matches,
        p1_player_sk,
        p2_player_sk,
        as_of_date=as_of_date,
        rd_decay_days=rd_decay_days,
        initial_rd=initial_rd,
    )
    match_h2h = build_head_to_head(
        match_ratings,
        players,
        events,
        matches,
        p1_player_sk,
        p2_player_sk,
        as_of_date=as_of_date,
        rd_decay_days=rd_decay_days,
        initial_rd=initial_rd,
    )

    p1_set_prob = set_h2h.p1_win_prob
    p2_set_prob = (1.0 - p1_set_prob) if p1_set_prob is not None else None
    p1_bo5 = (
        binomial_match_win_prob(p1_set_prob, 5) if p1_set_prob is not None else None
    )
    p1_bo7 = (
        binomial_match_win_prob(p1_set_prob, 7) if p1_set_prob is not None else None
    )
    p1_match_prob = p1_bo5 if best_of == 5 else p1_bo7
    p2_match_prob = (1.0 - p1_match_prob) if p1_match_prob is not None else None

    exact_scores = (
        binomial_exact_score_probs(
            p1_set_prob,
            best_of,
            p1_name=set_h2h.p1_name,
            p2_name=set_h2h.p2_name,
        )
        if p1_set_prob is not None
        else []
    )
    scoped_sets = (
        set_ratings.filter(
            pl.col("rating_date").is_not_null() & (pl.col("rating_date") <= as_of_date)
        )
        if as_of_date is not None
        else set_ratings
    )
    h2h_p1_sets, h2h_p2_sets = sum_direct_pair_totals(
        scoped_sets,
        p1_player_sk,
        p2_player_sk,
        p1_col="games_won_p1",
        p2_col="games_won_p2",
    )

    return SetMatchupPrediction(
        p1_player_sk=p1_player_sk,
        p2_player_sk=p2_player_sk,
        p1_name=set_h2h.p1_name,
        p2_name=set_h2h.p2_name,
        best_of=best_of,
        p1_set_rating=set_h2h.p1_rating,
        p1_set_rd=set_h2h.p1_rd,
        p2_set_rating=set_h2h.p2_rating,
        p2_set_rd=set_h2h.p2_rd,
        p1_set_win_prob=p1_set_prob,
        p2_set_win_prob=p2_set_prob,
        p1_match_win_prob_bo5=p1_bo5,
        p1_match_win_prob_bo7=p1_bo7,
        p1_match_win_prob=p1_match_prob,
        p2_match_win_prob=p2_match_prob,
        p1_fair_odds=implied_decimal_odds(p1_match_prob),
        p2_fair_odds=implied_decimal_odds(p2_match_prob),
        match_glicko_p1_rating=match_h2h.p1_rating,
        match_glicko_p2_rating=match_h2h.p2_rating,
        match_glicko_p1_win_prob=match_h2h.p1_win_prob,
        match_glicko_p2_win_prob=match_h2h.p2_win_prob,
        match_glicko_p1_fair_odds=implied_decimal_odds(match_h2h.p1_win_prob),
        match_glicko_p2_fair_odds=implied_decimal_odds(match_h2h.p2_win_prob),
        exact_scores=exact_scores,
        h2h_total_matches=match_h2h.total_matches,
        h2h_p1_wins=match_h2h.p1_wins,
        h2h_p2_wins=match_h2h.p2_wins,
        h2h_draws=match_h2h.draws,
        h2h_p1_sets=h2h_p1_sets,
        h2h_p2_sets=h2h_p2_sets,
        h2h_matches_df=match_h2h.matches_df,
    )


def _compute_metrics_for_rows(
    rows: list[SetProbEvalItem],
    label: str,
) -> FormatAccuracyMetrics | None:
    if not rows:
        return None

    n = len(rows)
    n_sets = 0
    set_match_ll = 0.0
    match_glicko_ll = 0.0
    set_match_brier = 0.0
    match_glicko_brier = 0.0
    set_correct = 0
    match_correct = 0
    set_ll = 0.0
    exact_score_ll = 0.0

    for row in rows:
        bo = row.best_of
        g1 = row.games_won_p1
        g2 = row.games_won_p2
        y = 1.0 if row.winner_side == 1 else 0.0

        p_set = clip_prob(row.p1_set_prob)
        p_set_match = clip_prob(binomial_match_win_prob(p_set, bo))
        p_match_glicko = clip_prob(row.match_p1_prob)

        set_match_ll += -(
            y * math.log(p_set_match) + (1.0 - y) * math.log(1.0 - p_set_match)
        )
        match_glicko_ll += -(
            y * math.log(p_match_glicko) + (1.0 - y) * math.log(1.0 - p_match_glicko)
        )
        set_match_brier += (y - p_set_match) ** 2
        match_glicko_brier += (y - p_match_glicko) ** 2

        if (p_set_match >= 0.5 and y == 1.0) or (p_set_match < 0.5 and y == 0.0):
            set_correct += 1
        if (p_match_glicko >= 0.5 and y == 1.0) or (p_match_glicko < 0.5 and y == 0.0):
            match_correct += 1

        n_sets += g1 + g2
        set_ll += -(g1 * math.log(p_set) + g2 * math.log(1.0 - p_set))
        p_exact = clip_prob(exact_score_prob(p_set, g1, g2, bo))
        exact_score_ll += -math.log(p_exact)

    return FormatAccuracyMetrics(
        label=label,
        matches=n,
        set_match_log_loss=set_match_ll / n,
        match_glicko_log_loss=match_glicko_ll / n,
        set_match_brier=set_match_brier / n,
        match_glicko_brier=match_glicko_brier / n,
        set_match_accuracy=100.0 * set_correct / n,
        match_glicko_accuracy=100.0 * match_correct / n,
        set_log_loss=(set_ll / n_sets) if n_sets > 0 else 0.0,
        exact_score_log_loss=exact_score_ll / n,
    )


def evaluate_set_vs_match_accuracy(
    set_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    matches: pl.DataFrame,
    *,
    gender: Literal["men", "women"],
    best_of_filter: BestOfFilter = "all",
    min_prior_matches: int = 5,
) -> AccuracyEvaluationResult:
    """Evaluate Sets Glicko-2 (Binomial) vs Match Glicko-2 on Bo5 and Bo7 matches."""
    scoped_sets = set_ratings.filter(pl.col("gender_category") == gender)
    scoped_matches_r = match_ratings.filter(pl.col("gender_category") == gender)

    if scoped_sets.is_empty() or scoped_matches_r.is_empty() or matches.is_empty():
        return AccuracyEvaluationResult(
            overall=None,
            by_format=[],
            calibration_df=build_binomial_calibration_frame(
                [], lead_model_name=SETS_MODEL_LABEL
            ),
            score_dist_df=build_binomial_score_dist_frame([]),
        )

    with_prior = attach_prior_match_counts(scoped_sets).select(
        pl.col("match_sk").cast(pl.Int64),
        pl.col("games_won_p1").cast(pl.Int64),
        pl.col("games_won_p2").cast(pl.Int64),
        pl.col("p1_expected_win_prob").cast(pl.Float64).alias("set_p1_prob"),
        pl.col("p1_prior_matches").cast(pl.Int64),
        pl.col("p2_prior_matches").cast(pl.Int64),
    )

    joined = (
        with_prior.join(
            scoped_matches_r.select(
                pl.col("match_sk").cast(pl.Int64),
                pl.col("p1_expected_win_prob").cast(pl.Float64).alias("match_p1_prob"),
            ),
            on="match_sk",
            how="inner",
        )
        .join(
            matches.select(
                pl.col("match_sk").cast(pl.Int64),
                pl.col("best_of").cast(pl.Int64),
                pl.col("winner_side").cast(pl.Int64),
            ),
            on="match_sk",
            how="inner",
        )
        .filter(
            pl.col("best_of").is_in([5, 7])
            & pl.col("winner_side").is_in([1, 2])
            & (pl.col("p1_prior_matches") >= min_prior_matches)
            & (pl.col("p2_prior_matches") >= min_prior_matches)
        )
    )
    if best_of_filter in (5, 7):
        joined = joined.filter(pl.col("best_of") == best_of_filter)

    rows = [
        SetProbEvalItem(
            best_of=5 if int(bo) == 5 else 7,
            games_won_p1=int(g1),
            games_won_p2=int(g2),
            winner_side=int(ws),
            p1_set_prob=float(sp),
            match_p1_prob=float(mp),
        )
        for bo, g1, g2, ws, sp, mp in joined.select(
            "best_of",
            "games_won_p1",
            "games_won_p2",
            "winner_side",
            "set_p1_prob",
            "match_p1_prob",
        ).iter_rows()
    ]
    overall_label = (
        f"Best of {best_of_filter}" if best_of_filter in (5, 7) else "All (Bo5 & Bo7)"
    )
    overall = _compute_metrics_for_rows(rows, overall_label)
    by_format: list[FormatAccuracyMetrics] = []
    formats: tuple[BestOfFormat, ...] = (5, 7)
    for bo in formats:
        m = _compute_metrics_for_rows(
            [r for r in rows if r.best_of == bo],
            f"Best of {bo}",
        )
        if m is not None:
            by_format.append(m)

    return AccuracyEvaluationResult(
        overall=overall,
        by_format=by_format,
        calibration_df=build_binomial_calibration_frame(
            rows, lead_model_name=SETS_MODEL_LABEL
        ),
        score_dist_df=build_binomial_score_dist_frame(rows),
    )


def build_calibration_chart(
    calibration_df: pl.DataFrame,
    *,
    show_title: bool = True,
) -> go.Figure:
    """Plot predicted vs actual favorite win rate against the y=x diagonal."""
    return build_binomial_calibration_chart(
        calibration_df,
        lead_model_name=SETS_MODEL_LABEL,
        show_title=show_title,
    )
