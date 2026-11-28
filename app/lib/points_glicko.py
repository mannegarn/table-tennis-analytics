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

import plotly.graph_objects as go  # type: ignore[import-untyped]
import polars as pl

from .charts import ACCENT_ORANGE, NEUTRAL_GREY, TABLE_BLUE, style_figure
from .glicko import build_glicko_leaderboard, build_head_to_head
from .sets_glicko import (
    BestOfFilter,
    BestOfFormat,
    ExactScoreOutcome,
    binomial_exact_score_probs,
    binomial_match_win_prob,
    implied_decimal_odds,
)
from .upsets import attach_prior_match_counts
from .win_rates import win_set_probability

_PROB_EPS = 1e-12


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


def _clip_prob(prob: float) -> float:
    return min(max(prob, _PROB_EPS), 1.0 - _PROB_EPS)


def point_to_set_win_prob(p_point: float) -> float:
    """Convert single-point win probability into 11-point win-by-2 set probability."""
    p = min(max(p_point, 0.0), 1.0)
    return float(win_set_probability(p))


def _exact_score_prob(
    p_set: float,
    g1: int,
    g2: int,
    best_of: BestOfFormat,
) -> float:
    p = min(max(p_set, 0.0), 1.0)
    q = 1.0 - p
    k = best_of // 2 + 1
    if g1 == k and 0 <= g2 < k:
        return math.comb(k - 1 + g2, g2) * (p**k) * (q**g2)
    if g2 == k and 0 <= g1 < k:
        return math.comb(k - 1 + g1, g1) * (q**k) * (p**g1)
    return 0.0


def _empty_point_leaderboard() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "rank": pl.Int64,
            "player_sk": pl.Int64,
            "photo_url": pl.String,
            "flag_url": pl.String,
            "org": pl.String,
            "continent": pl.String,
            "country_name": pl.String,
            "player_name": pl.String,
            "rating": pl.Float64,
            "rd": pl.Float64,
            "vol": pl.Float64,
            "peak_rating": pl.Float64,
            "peak_date": pl.Date,
            "peak_display": pl.String,
            "avg_rating": pl.Float64,
            "trend_delta": pl.Float64,
            "matches": pl.Int64,
            "points_won": pl.Int64,
            "points_lost": pl.Int64,
            "points_played": pl.Int64,
            "point_win_pct": pl.Float64,
            "style": pl.String,
            "grip": pl.String,
            "hand": pl.String,
            "age": pl.Int64,
            "last_match_date": pl.Date,
        }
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
    theme: Literal["dark", "light"] = "dark",
    placeholders_dir: Path | None = None,
) -> pl.DataFrame:
    """Build a ranked Points Glicko-2 leaderboard with point win/loss totals."""
    base_lb = build_glicko_leaderboard(
        point_ratings,
        players,
        gender=gender,
        as_of_date=as_of_date,
        max_rd=max_rd,
        min_matches=min_matches,
        trend_days=trend_days,
        theme=theme,
        placeholders_dir=placeholders_dir,
    )
    if base_lb.is_empty():
        return _empty_point_leaderboard()

    scoped = point_ratings.filter(pl.col("gender_category") == gender)
    if as_of_date is not None:
        scoped = scoped.filter(
            pl.col("rating_date").is_not_null() & (pl.col("rating_date") <= as_of_date)
        )

    point_tall = pl.concat(
        [
            scoped.select(
                pl.col("p1_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col("points_won_p1").cast(pl.Int64).alias("points_won"),
                pl.col("points_won_p2").cast(pl.Int64).alias("points_lost"),
            ),
            scoped.select(
                pl.col("p2_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col("points_won_p2").cast(pl.Int64).alias("points_won"),
                pl.col("points_won_p1").cast(pl.Int64).alias("points_lost"),
            ),
        ],
        how="vertical",
    )

    point_totals = (
        point_tall.group_by("player_sk")
        .agg(
            pl.col("points_won").sum().cast(pl.Int64).alias("points_won"),
            pl.col("points_lost").sum().cast(pl.Int64).alias("points_lost"),
        )
        .with_columns(
            (pl.col("points_won") + pl.col("points_lost"))
            .cast(pl.Int64)
            .alias("points_played")
        )
        .with_columns(
            pl.when(pl.col("points_played") > 0)
            .then(
                100.0
                * pl.col("points_won").cast(pl.Float64)
                / pl.col("points_played").cast(pl.Float64)
            )
            .otherwise(0.0)
            .alias("point_win_pct")
        )
    )

    return (
        base_lb.join(point_totals, on="player_sk", how="left")
        .with_columns(
            pl.col("points_won").fill_null(0).cast(pl.Int64),
            pl.col("points_lost").fill_null(0).cast(pl.Int64),
            pl.col("points_played").fill_null(0).cast(pl.Int64),
            pl.col("point_win_pct").fill_null(0.0).cast(pl.Float64),
        )
        .select(
            "rank",
            "player_sk",
            "photo_url",
            "flag_url",
            "org",
            "continent",
            "country_name",
            "player_name",
            "rating",
            "rd",
            "vol",
            "peak_rating",
            "peak_date",
            "peak_display",
            "avg_rating",
            "trend_delta",
            "matches",
            "points_won",
            "points_lost",
            "points_played",
            "point_win_pct",
            "style",
            "grip",
            "hand",
            "age",
            "last_match_date",
        )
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
) -> PointMatchupPrediction:
    """Compute Points Glicko-2 -> Set -> Match binomial odds and Match comparison."""
    point_h2h = build_head_to_head(
        point_ratings,
        players,
        events,
        matches,
        p1_player_sk,
        p2_player_sk,
    )
    match_h2h = build_head_to_head(
        match_ratings,
        players,
        events,
        matches,
        p1_player_sk,
        p2_player_sk,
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

    direct_pts = point_ratings.filter(
        (
            (pl.col("p1_player_sk") == p1_player_sk)
            & (pl.col("p2_player_sk") == p2_player_sk)
        )
        | (
            (pl.col("p1_player_sk") == p2_player_sk)
            & (pl.col("p2_player_sk") == p1_player_sk)
        )
    )
    if direct_pts.is_empty():
        h2h_p1_points = 0
        h2h_p2_points = 0
    else:
        pt_agg = direct_pts.select(
            pl.when(pl.col("p1_player_sk") == p1_player_sk)
            .then(pl.col("points_won_p1"))
            .otherwise(pl.col("points_won_p2"))
            .sum()
            .cast(pl.Int64)
            .alias("p1_pts"),
            pl.when(pl.col("p1_player_sk") == p1_player_sk)
            .then(pl.col("points_won_p2"))
            .otherwise(pl.col("points_won_p1"))
            .sum()
            .cast(pl.Int64)
            .alias("p2_pts"),
        ).row(0, named=True)
        h2h_p1_points = int(pt_agg["p1_pts"] or 0)
        h2h_p2_points = int(pt_agg["p2_pts"] or 0)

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

        p_pt = _clip_prob(row.point_p1_prob)
        p_set = _clip_prob(point_to_set_win_prob(p_pt))
        p_pt_match = _clip_prob(binomial_match_win_prob(p_set, bo))
        p_match_glicko = _clip_prob(row.match_p1_prob)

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
        set_ll += -(g1 * math.log(p_set) + g2 * math.log(1.0 - p_set))
        p_exact = _clip_prob(_exact_score_prob(p_set, g1, g2, bo))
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


def _build_calibration_frame(rows: list[_PointEvalRow]) -> pl.DataFrame:
    empty_schema = {
        "bin_idx": pl.Int64,
        "bin_label": pl.String,
        "bin_mid": pl.Float64,
        "model": pl.String,
        "n_matches": pl.Int64,
        "pred_win_pct": pl.Float64,
        "actual_win_pct": pl.Float64,
    }
    if not rows:
        return pl.DataFrame(schema=empty_schema)

    bins: dict[tuple[str, int], list[tuple[float, float]]] = {}
    for row in rows:
        y = 1.0 if row.winner_side == 1 else 0.0
        p_set = point_to_set_win_prob(row.point_p1_prob)
        p_pt_match = binomial_match_win_prob(p_set, row.best_of)
        p_match_glicko = row.match_p1_prob

        for model_name, prob in (
            ("Points Glicko-2 (Binomial)", p_pt_match),
            ("Match Glicko-2", p_match_glicko),
        ):
            fav_prob = prob if prob >= 0.5 else 1.0 - prob
            fav_won = y if prob >= 0.5 else 1.0 - y
            bin_idx = min(max(int((fav_prob * 100.0 - 50.0) // 5.0), 0), 9)
            bins.setdefault((model_name, bin_idx), []).append((fav_prob, fav_won))

    records: list[dict[str, object]] = []
    for (model_name, bin_idx), vals in sorted(
        bins.items(),
        key=lambda x: (x[0][0], x[0][1]),
    ):
        lo = 50 + bin_idx * 5
        hi = lo + 5
        n_bin = len(vals)
        records.append(
            {
                "bin_idx": bin_idx,
                "bin_label": f"{lo}-{hi}%",
                "bin_mid": lo + 2.5,
                "model": model_name,
                "n_matches": n_bin,
                "pred_win_pct": 100.0 * sum(v[0] for v in vals) / n_bin,
                "actual_win_pct": 100.0 * sum(v[1] for v in vals) / n_bin,
            }
        )
    return pl.DataFrame(records, schema=empty_schema)


def _build_score_dist_frame(rows: list[_PointEvalRow]) -> pl.DataFrame:
    empty_schema = {
        "format_label": pl.String,
        "score_label": pl.String,
        "predicted_pct": pl.Float64,
        "actual_pct": pl.Float64,
        "actual_count": pl.Int64,
    }
    if not rows:
        return pl.DataFrame(schema=empty_schema)

    records: list[dict[str, object]] = []
    formats: tuple[BestOfFormat, ...] = (5, 7)
    for bo in formats:
        fmt_rows = [r for r in rows if r.best_of == bo]
        if not fmt_rows:
            continue
        k = bo // 2 + 1
        fmt_label = f"Best of {bo}"
        n_fmt = len(fmt_rows)
        pred_sums = dict.fromkeys(range(k), 0.0)
        obs_counts = dict.fromkeys(range(k), 0)

        for r in fmt_rows:
            p_set = point_to_set_win_prob(r.point_p1_prob)
            for l_sets in range(k):
                pred_sums[l_sets] += _exact_score_prob(
                    p_set, k, l_sets, bo
                ) + _exact_score_prob(p_set, l_sets, k, bo)
            win_g = max(r.games_won_p1, r.games_won_p2)
            lose_g = min(r.games_won_p1, r.games_won_p2)
            if win_g == k and 0 <= lose_g < k:
                obs_counts[lose_g] += 1

        for l_sets in range(k):
            records.append(
                {
                    "format_label": fmt_label,
                    "score_label": f"{k}-{l_sets}",
                    "predicted_pct": 100.0 * pred_sums[l_sets] / n_fmt,
                    "actual_pct": 100.0 * obs_counts[l_sets] / n_fmt,
                    "actual_count": obs_counts[l_sets],
                }
            )
    return pl.DataFrame(records, schema=empty_schema)


def evaluate_point_vs_match_accuracy(
    point_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    matches: pl.DataFrame,
    *,
    gender: Literal["men", "women"],
    best_of_filter: BestOfFilter = "all",
    min_prior_matches: int = 5,
) -> PointAccuracyEvaluationResult:
    """Evaluate Points Glicko-2 (Set -> Match Binomial) vs Match Glicko-2."""
    scoped_pts = point_ratings.filter(pl.col("gender_category") == gender)
    scoped_matches_r = match_ratings.filter(pl.col("gender_category") == gender)

    if scoped_pts.is_empty() or scoped_matches_r.is_empty() or matches.is_empty():
        return PointAccuracyEvaluationResult(
            overall=None,
            by_format=[],
            calibration_df=_build_calibration_frame([]),
            score_dist_df=_build_score_dist_frame([]),
        )

    with_prior = attach_prior_match_counts(scoped_pts).select(
        pl.col("match_sk").cast(pl.Int64),
        pl.col("points_won_p1").cast(pl.Int64),
        pl.col("points_won_p2").cast(pl.Int64),
        pl.col("p1_expected_win_prob").cast(pl.Float64).alias("point_p1_prob"),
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
                pl.col("games_won_p1").cast(pl.Int64),
                pl.col("games_won_p2").cast(pl.Int64),
            ),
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
    if best_of_filter in (5, 7):
        joined = joined.filter(pl.col("best_of") == best_of_filter)

    rows = [
        _PointEvalRow(
            best_of=5 if int(bo) == 5 else 7,
            games_won_p1=int(g1),
            games_won_p2=int(g2),
            points_won_p1=int(pt1),
            points_won_p2=int(pt2),
            winner_side=int(ws),
            point_p1_prob=float(pp),
            match_p1_prob=float(mp),
        )
        for bo, g1, g2, pt1, pt2, ws, pp, mp in joined.select(
            "best_of",
            "games_won_p1",
            "games_won_p2",
            "points_won_p1",
            "points_won_p2",
            "winner_side",
            "point_p1_prob",
            "match_p1_prob",
        ).iter_rows()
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
        calibration_df=_build_calibration_frame(rows),
        score_dist_df=_build_score_dist_frame(rows),
    )


def build_point_calibration_chart(
    calibration_df: pl.DataFrame,
    *,
    show_title: bool = True,
) -> go.Figure:
    """Plot predicted vs actual favorite win rate against the y=x diagonal."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[50.0, 100.0],
            y=[50.0, 100.0],
            mode="lines",
            name="Perfect Calibration",
            line={"color": NEUTRAL_GREY, "dash": "dash", "width": 1.6},
            hoverinfo="skip",
        )
    )

    series_styles = (
        ("Points Glicko-2 (Binomial)", ACCENT_ORANGE, "circle"),
        ("Match Glicko-2", TABLE_BLUE, "diamond"),
    )
    for model_name, color, symbol in series_styles:
        sub = calibration_df.filter(pl.col("model") == model_name).sort("bin_mid")
        if sub.is_empty():
            continue
        fig.add_trace(
            go.Scatter(
                x=sub["pred_win_pct"].to_list(),
                y=sub["actual_win_pct"].to_list(),
                mode="lines+markers",
                name=model_name,
                line={"color": color, "width": 2.4},
                marker={"color": color, "size": 8, "symbol": symbol},
                customdata=list(
                    zip(
                        sub["bin_label"].to_list(),
                        sub["n_matches"].to_list(),
                        strict=True,
                    )
                ),
                hovertemplate=(
                    f"<b>{model_name}</b><br>"
                    "Bucket: %{customdata[0]} (n=%{customdata[1]:,})<br>"
                    "Predicted: %{x:.1f}%<br>"
                    "Actual: %{y:.1f}%<extra></extra>"
                ),
            )
        )

    layout_kwargs: dict[str, object] = {
        "xaxis_title": "Predicted Favorite Win Probability (%)",
        "yaxis_title": "Observed Favorite Win Rate (%)",
        "xaxis_range": [48.0, 101.0],
        "yaxis_range": [45.0, 101.0],
        "xaxis_ticksuffix": "%",
        "yaxis_ticksuffix": "%",
    }
    if show_title:
        layout_kwargs["title"] = "Favorite Win-Probability Calibration (5% Bins)"
    fig.update_layout(**layout_kwargs)
    return style_figure(
        fig,
        height=380,
        legend_bottom=True,
        compact_top=not show_title,
    )
