"""Points-level Glicko-2 leaderboard, fair-odds predictor, and accuracy analytics.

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
from .win_rates import win_set_probability

POINTS_MODEL_LABEL = "Points Glicko-2 (Binomial)"
ETTU_CLUB_EVENT_TYPE = "European Club Competition"


@dataclass(frozen=True)
class PointMatchupPrediction:
    """Combined Points Glicko-2 -> Set -> Match predictor and Match comparison."""

    p1_player_sk: int
    p2_player_sk: int
    p1_name: str
    p2_name: str
    best_of: BestOfFormat
    p1_point_rating: float | None
    p1_point_rd: float | None
    p2_point_rating: float | None
    p2_point_rd: float | None
    p1_point_win_prob: float | None
    p2_point_win_prob: float | None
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
    h2h_p1_points: int
    h2h_p2_points: int
    h2h_matches_df: pl.DataFrame


@dataclass(frozen=True)
class PointFormatAccuracyMetrics:
    """Out-of-sample predictive accuracy metrics comparing Points vs Match Glicko-2."""

    label: str
    matches: int
    point_match_log_loss: float
    match_glicko_log_loss: float
    point_match_brier: float
    match_glicko_brier: float
    point_match_accuracy: float
    match_glicko_accuracy: float
    point_log_loss: float
    set_log_loss: float
    exact_score_log_loss: float


@dataclass(frozen=True)
class PointAccuracyEvaluationResult:
    """Full backtest summary, calibration curve table, and exact-score frequencies."""

    overall: PointFormatAccuracyMetrics | None
    by_format: list[PointFormatAccuracyMetrics]
    calibration_df: pl.DataFrame
    score_dist_df: pl.DataFrame


def point_to_set_win_prob(
    p_point: float,
    *,
    target: int = 11,
    margin: int = 2,
    starting_points: int = 0,
    sudden_death_point: int | None = None,
) -> float:
    """Convert single-point probability into set probability under match rules."""
    p = min(max(p_point, 0.0), 1.0)
    return float(
        win_set_probability(
            p,
            target=target,
            margin=margin,
            starting_points=starting_points,
            sudden_death_point=sudden_death_point,
        )
    )


def build_point_glicko_leaderboard(
    point_ratings: pl.DataFrame,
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
    """Build a ranked Points Glicko-2 leaderboard with point win/loss totals."""
    return build_volume_glicko_leaderboard(
        point_ratings,
        players,
        gender=gender,
        won_p1_col="points_won_p1",
        won_p2_col="points_won_p2",
        won_alias="points_won",
        lost_alias="points_lost",
        played_alias="points_played",
        pct_alias="point_win_pct",
        as_of_date=as_of_date,
        max_rd=max_rd,
        min_matches=min_matches,
        trend_days=trend_days,
        rd_decay_days=rd_decay_days,
        initial_rd=initial_rd,
        theme=theme,
        placeholders_dir=placeholders_dir,
    )


def build_point_matchup_prediction(
    point_ratings: pl.DataFrame,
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
) -> PointMatchupPrediction:
    """Compute Points Glicko-2 -> Set -> Match binomial odds and Match comparison."""
    point_h2h = build_head_to_head(
        point_ratings,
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

    p1_pt_prob = point_h2h.p1_win_prob
    p2_pt_prob = (1.0 - p1_pt_prob) if p1_pt_prob is not None else None

    p1_set_prob = point_to_set_win_prob(p1_pt_prob) if p1_pt_prob is not None else None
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
            p1_name=point_h2h.p1_name,
            p2_name=point_h2h.p2_name,
        )
        if p1_set_prob is not None
        else []
    )
    scoped_points = (
        point_ratings.filter(
            pl.col("rating_date").is_not_null() & (pl.col("rating_date") <= as_of_date)
        )
        if as_of_date is not None
        else point_ratings
    )
    h2h_p1_points, h2h_p2_points = sum_direct_pair_totals(
        scoped_points,
        p1_player_sk,
        p2_player_sk,
        p1_col="points_won_p1",
        p2_col="points_won_p2",
    )

    return PointMatchupPrediction(
        p1_player_sk=p1_player_sk,
        p2_player_sk=p2_player_sk,
        p1_name=point_h2h.p1_name,
        p2_name=point_h2h.p2_name,
        best_of=best_of,
        p1_point_rating=point_h2h.p1_rating,
        p1_point_rd=point_h2h.p1_rd,
        p2_point_rating=point_h2h.p2_rating,
        p2_point_rd=point_h2h.p2_rd,
        p1_point_win_prob=p1_pt_prob,
        p2_point_win_prob=p2_pt_prob,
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
        h2h_p1_points=h2h_p1_points,
        h2h_p2_points=h2h_p2_points,
        h2h_matches_df=match_h2h.matches_df,
    )


@dataclass(frozen=True, slots=True)
class _PointEvalRow:
    best_of: BestOfFormat
    games_won_p1: int
    games_won_p2: int
    points_won_p1: int
    points_won_p2: int
    winner_side: int
    point_p1_prob: float
    p1_set_prob: float
    p1_decider_set_prob: float
    match_p1_prob: float


def _compute_metrics_for_rows(
    rows: list[_PointEvalRow],
    label: str,
) -> PointFormatAccuracyMetrics | None:
    if not rows:
        return None

    n = len(rows)
    n_pts = 0
    n_sets = 0
    point_match_ll = 0.0
    match_glicko_ll = 0.0
    point_match_brier = 0.0
    match_glicko_brier = 0.0
    point_correct = 0
    match_correct = 0
    point_ll = 0.0
    set_ll = 0.0
    exact_score_ll = 0.0

    for row in rows:
        bo = row.best_of
        g1 = row.games_won_p1
        g2 = row.games_won_p2
        pt1 = row.points_won_p1
        pt2 = row.points_won_p2
        y = 1.0 if row.winner_side == 1 else 0.0

        p_pt = clip_prob(row.point_p1_prob)
        p_set = clip_prob(row.p1_set_prob)
        p_dec = clip_prob(row.p1_decider_set_prob)
        p_pt_match = clip_prob(binomial_match_win_prob(p_set, bo, p_decider_set=p_dec))
        p_match_glicko = clip_prob(row.match_p1_prob)

        point_match_ll += -(
            y * math.log(p_pt_match) + (1.0 - y) * math.log(1.0 - p_pt_match)
        )
        match_glicko_ll += -(
            y * math.log(p_match_glicko) + (1.0 - y) * math.log(1.0 - p_match_glicko)
        )
        point_match_brier += (y - p_pt_match) ** 2
        match_glicko_brier += (y - p_match_glicko) ** 2

        if (p_pt_match >= 0.5 and y == 1.0) or (p_pt_match < 0.5 and y == 0.0):
            point_correct += 1
        if (p_match_glicko >= 0.5 and y == 1.0) or (p_match_glicko < 0.5 and y == 0.0):
            match_correct += 1

        n_pts += pt1 + pt2
        n_sets += g1 + g2
        point_ll += -(pt1 * math.log(p_pt) + pt2 * math.log(1.0 - p_pt))
        if g1 + g2 == bo:
            k_minus_1 = bo // 2
            set_ll += -(
                k_minus_1 * math.log(p_set)
                + k_minus_1 * math.log(1.0 - p_set)
                + y * math.log(p_dec)
                + (1.0 - y) * math.log(1.0 - p_dec)
            )
        else:
            set_ll += -(g1 * math.log(p_set) + g2 * math.log(1.0 - p_set))
        p_exact = clip_prob(exact_score_prob(p_set, g1, g2, bo, p_decider_set=p_dec))
        exact_score_ll += -math.log(p_exact)

    return PointFormatAccuracyMetrics(
        label=label,
        matches=n,
        point_match_log_loss=point_match_ll / n,
        match_glicko_log_loss=match_glicko_ll / n,
        point_match_brier=point_match_brier / n,
        match_glicko_brier=match_glicko_brier / n,
        point_match_accuracy=100.0 * point_correct / n,
        match_glicko_accuracy=100.0 * match_correct / n,
        point_log_loss=(point_ll / n_pts) if n_pts > 0 else 0.0,
        set_log_loss=(set_ll / n_sets) if n_sets > 0 else 0.0,
        exact_score_log_loss=exact_score_ll / n,
    )


def evaluate_point_vs_match_accuracy(
    point_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    matches: pl.DataFrame,
    *,
    gender: Literal["men", "women"],
    best_of_filter: BestOfFilter = "all",
    min_prior_matches: int = 5,
    events: pl.DataFrame | None = None,
) -> PointAccuracyEvaluationResult:
    """Evaluate Points Glicko-2 (Set -> Match Binomial) vs Match Glicko-2."""
    scoped_pts = point_ratings.filter(pl.col("gender_category") == gender)
    scoped_matches_r = match_ratings.filter(pl.col("gender_category") == gender)

    if scoped_pts.is_empty() or scoped_matches_r.is_empty() or matches.is_empty():
        return PointAccuracyEvaluationResult(
            overall=None,
            by_format=[],
            calibration_df=build_binomial_calibration_frame(
                [], lead_model_name=POINTS_MODEL_LABEL
            ),
            score_dist_df=build_binomial_score_dist_frame([]),
        )

    pts_has_event_sk = "event_sk" in scoped_pts.columns
    with_prior_exprs: list[pl.Expr] = [
        pl.col("match_sk").cast(pl.Int64),
        pl.col("points_won_p1").cast(pl.Int64),
        pl.col("points_won_p2").cast(pl.Int64),
        pl.col("p1_expected_win_prob").cast(pl.Float64).alias("point_p1_prob"),
        pl.col("p1_prior_matches").cast(pl.Int64),
        pl.col("p2_prior_matches").cast(pl.Int64),
    ]
    if pts_has_event_sk:
        with_prior_exprs.append(pl.col("event_sk").cast(pl.Int64))
    with_prior = attach_prior_match_counts(scoped_pts).select(with_prior_exprs)

    match_select_exprs: list[pl.Expr] = [
        pl.col("match_sk").cast(pl.Int64),
        pl.col("best_of").cast(pl.Int64),
        pl.col("winner_side").cast(pl.Int64),
        pl.col("games_won_p1").cast(pl.Int64),
        pl.col("games_won_p2").cast(pl.Int64),
        (
            pl.col("source_system").cast(pl.String)
            if "source_system" in matches.columns
            else pl.lit(None, dtype=pl.String).alias("source_system")
        ),
        (
            pl.col("max_points_per_game").cast(pl.Int64)
            if "max_points_per_game" in matches.columns
            else pl.lit(None, dtype=pl.Int64).alias("max_points_per_game")
        ),
        (
            pl.col("advantage_per_game").cast(pl.Int64)
            if "advantage_per_game" in matches.columns
            else pl.lit(None, dtype=pl.Int64).alias("advantage_per_game")
        ),
        (
            pl.col("sudden_death_point").cast(pl.Int64)
            if "sudden_death_point" in matches.columns
            else pl.lit(None, dtype=pl.Int64).alias("sudden_death_point")
        ),
    ]
    if not pts_has_event_sk:
        match_select_exprs.append(
            pl.col("event_sk").cast(pl.Int64)
            if "event_sk" in matches.columns
            else pl.lit(None, dtype=pl.Int64).alias("event_sk")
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
            matches.select(match_select_exprs),
            on="match_sk",
            how="inner",
        )
        .filter(
            pl.col("best_of").is_in([5, 7])
            & pl.col("winner_side").is_in([1, 2])
            & pl.col("games_won_p1").is_not_null()
            & pl.col("games_won_p2").is_not_null()
            & (pl.col("p1_prior_matches") >= min_prior_matches)
            & (pl.col("p2_prior_matches") >= min_prior_matches)
        )
    )
    if (
        events is not None
        and not events.is_empty()
        and "event_sk" in events.columns
        and "event_type" in events.columns
    ):
        event_types = events.select(
            pl.col("event_sk").cast(pl.Int64),
            pl.col("event_type").cast(pl.String),
        ).unique(subset=["event_sk"])
        joined = joined.join(event_types, on="event_sk", how="left")
    else:
        joined = joined.with_columns(pl.lit(None, dtype=pl.String).alias("event_type"))

    if best_of_filter in (5, 7):
        joined = joined.filter(pl.col("best_of") == best_of_filter)

    rows: list[_PointEvalRow] = []
    for (
        bo,
        g1,
        g2,
        pt1,
        pt2,
        ws,
        pp,
        mp,
        src,
        max_pts,
        adv_pts,
        sd_pt,
        event_type,
    ) in joined.select(
        "best_of",
        "games_won_p1",
        "games_won_p2",
        "points_won_p1",
        "points_won_p2",
        "winner_side",
        "point_p1_prob",
        "match_p1_prob",
        "source_system",
        "max_points_per_game",
        "advantage_per_game",
        "sudden_death_point",
        "event_type",
    ).iter_rows():
        bo_fmt: BestOfFormat = 5 if int(bo) == 5 else 7
        target = int(max_pts) if max_pts is not None and int(max_pts) > 0 else 11
        margin = int(adv_pts) if adv_pts is not None and int(adv_pts) > 0 else 2
        sd = int(sd_pt) if sd_pt is not None else None
        p_set = point_to_set_win_prob(
            float(pp),
            target=target,
            margin=margin,
            sudden_death_point=sd,
        )
        if src == "tleague" and bo_fmt == 5 and target > 6:
            # All Japan T.League Bo5 Game 5 deciders (both Regular Season and
            # Playoffs) start at 6-6 and are played win-by-2 with no sudden death.
            p_dec = point_to_set_win_prob(
                float(pp),
                target=target,
                margin=2,
                starting_points=6,
                sudden_death_point=None,
            )
        elif (
            src == "ettu"
            and bo_fmt == 5
            and event_type == ETTU_CLUB_EVENT_TYPE
            and target > 6
        ):
            # ETTU Champions League and Europe Cup Bo5 Game 5 deciders are played
            # first to 6 points with sudden death at 5-5.
            p_dec = point_to_set_win_prob(
                float(pp),
                target=6,
                margin=1,
                starting_points=0,
                sudden_death_point=6,
            )
        else:
            p_dec = p_set
        rows.append(
            _PointEvalRow(
                best_of=bo_fmt,
                games_won_p1=int(g1),
                games_won_p2=int(g2),
                points_won_p1=int(pt1),
                points_won_p2=int(pt2),
                winner_side=int(ws),
                point_p1_prob=float(pp),
                p1_set_prob=p_set,
                p1_decider_set_prob=p_dec,
                match_p1_prob=float(mp),
            )
        )

    shared_items = [
        SetProbEvalItem(
            best_of=r.best_of,
            games_won_p1=r.games_won_p1,
            games_won_p2=r.games_won_p2,
            winner_side=r.winner_side,
            p1_set_prob=r.p1_set_prob,
            match_p1_prob=r.match_p1_prob,
            p1_decider_set_prob=r.p1_decider_set_prob,
        )
        for r in rows
    ]

    overall_label = (
        f"Best of {best_of_filter}" if best_of_filter in (5, 7) else "All (Bo5 & Bo7)"
    )
    overall = _compute_metrics_for_rows(rows, overall_label)
    by_format: list[PointFormatAccuracyMetrics] = []
    formats: tuple[BestOfFormat, ...] = (5, 7)
    for bo in formats:
        m = _compute_metrics_for_rows(
            [r for r in rows if r.best_of == bo],
            f"Best of {bo}",
        )
        if m is not None:
            by_format.append(m)

    return PointAccuracyEvaluationResult(
        overall=overall,
        by_format=by_format,
        calibration_df=build_binomial_calibration_frame(
            shared_items, lead_model_name=POINTS_MODEL_LABEL
        ),
        score_dist_df=build_binomial_score_dist_frame(shared_items),
    )


def build_point_calibration_chart(
    calibration_df: pl.DataFrame,
    *,
    show_title: bool = True,
) -> go.Figure:
    """Plot predicted vs actual favorite win rate against the y=x diagonal."""
    return build_binomial_calibration_chart(
        calibration_df,
        lead_model_name=POINTS_MODEL_LABEL,
        show_title=show_title,
    )
