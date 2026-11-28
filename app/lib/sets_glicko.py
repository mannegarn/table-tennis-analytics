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

import plotly.graph_objects as go  # type: ignore[import-untyped]
import polars as pl

from .charts import ACCENT_ORANGE, NEUTRAL_GREY, TABLE_BLUE, style_figure
from .glicko import build_glicko_leaderboard, build_head_to_head
from .upsets import attach_prior_match_counts

BestOfFormat = Literal[5, 7]
BestOfFilter = Literal["all", 5, 7]
_PROB_EPS = 1e-12


@dataclass(frozen=True)
class ExactScoreOutcome:
    """Predicted probability and fair decimal odds for one exact match score."""

    score_label: str
    winner: str
    p1_sets: int
    p2_sets: int
    prob: float
    fair_odds: float | None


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


def _clip_prob(prob: float) -> float:
    return min(max(prob, _PROB_EPS), 1.0 - _PROB_EPS)


def implied_decimal_odds(prob: float | None) -> float | None:
    """Return zero-vig fair decimal odds ``1 / prob``, or ``None`` if invalid."""
    if prob is None or prob <= 1e-9:
        return None
    return 1.0 / prob


def binomial_match_win_prob(p_set: float, best_of: BestOfFormat) -> float:
    """Return Bo5/Bo7 match win probability for constant set win prob ``p_set``."""
    p = min(max(p_set, 0.0), 1.0)
    k = best_of // 2 + 1
    q = 1.0 - p
    return sum(
        math.comb(k - 1 + losses, losses) * (p**k) * (q**losses) for losses in range(k)
    )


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


def binomial_exact_score_probs(
    p_set: float,
    best_of: BestOfFormat,
    *,
    p1_name: str = "Player 1",
    p2_name: str = "Player 2",
) -> list[ExactScoreOutcome]:
    """Return ordered exact score probabilities and fair odds for Bo5 or Bo7."""
    k = best_of // 2 + 1
    outcomes: list[ExactScoreOutcome] = []
    for opp_sets in range(k):
        prob = _exact_score_prob(p_set, k, opp_sets, best_of)
        outcomes.append(
            ExactScoreOutcome(
                score_label=f"{k}-{opp_sets}",
                winner=p1_name,
                p1_sets=k,
                p2_sets=opp_sets,
                prob=prob,
                fair_odds=implied_decimal_odds(prob),
            )
        )
    for p1_sets in range(k - 1, -1, -1):
        prob = _exact_score_prob(p_set, p1_sets, k, best_of)
        outcomes.append(
            ExactScoreOutcome(
                score_label=f"{p1_sets}-{k}",
                winner=p2_name,
                p1_sets=p1_sets,
                p2_sets=k,
                prob=prob,
                fair_odds=implied_decimal_odds(prob),
            )
        )
    return outcomes


def _empty_set_leaderboard() -> pl.DataFrame:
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
            "sets_won": pl.Int64,
            "sets_lost": pl.Int64,
            "sets_played": pl.Int64,
            "set_win_pct": pl.Float64,
            "style": pl.String,
            "grip": pl.String,
            "hand": pl.String,
            "age": pl.Int64,
            "last_match_date": pl.Date,
        }
    )


def build_set_glicko_leaderboard(
    set_ratings: pl.DataFrame,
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
    """Build a ranked Sets Glicko-2 leaderboard with set win/loss totals."""
    base_lb = build_glicko_leaderboard(
        set_ratings,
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
        return _empty_set_leaderboard()

    scoped = set_ratings.filter(pl.col("gender_category") == gender)
    if as_of_date is not None:
        scoped = scoped.filter(
            pl.col("rating_date").is_not_null() & (pl.col("rating_date") <= as_of_date)
        )

    set_tall = pl.concat(
        [
            scoped.select(
                pl.col("p1_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col("games_won_p1").cast(pl.Int64).alias("sets_won"),
                pl.col("games_won_p2").cast(pl.Int64).alias("sets_lost"),
            ),
            scoped.select(
                pl.col("p2_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col("games_won_p2").cast(pl.Int64).alias("sets_won"),
                pl.col("games_won_p1").cast(pl.Int64).alias("sets_lost"),
            ),
        ],
        how="vertical",
    )

    set_totals = (
        set_tall.group_by("player_sk")
        .agg(
            pl.col("sets_won").sum().cast(pl.Int64).alias("sets_won"),
            pl.col("sets_lost").sum().cast(pl.Int64).alias("sets_lost"),
        )
        .with_columns(
            (pl.col("sets_won") + pl.col("sets_lost"))
            .cast(pl.Int64)
            .alias("sets_played")
        )
        .with_columns(
            pl.when(pl.col("sets_played") > 0)
            .then(
                100.0
                * pl.col("sets_won").cast(pl.Float64)
                / pl.col("sets_played").cast(pl.Float64)
            )
            .otherwise(0.0)
            .alias("set_win_pct")
        )
    )

    return (
        base_lb.join(set_totals, on="player_sk", how="left")
        .with_columns(
            pl.col("sets_won").fill_null(0).cast(pl.Int64),
            pl.col("sets_lost").fill_null(0).cast(pl.Int64),
            pl.col("sets_played").fill_null(0).cast(pl.Int64),
            pl.col("set_win_pct").fill_null(0.0).cast(pl.Float64),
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
            "sets_won",
            "sets_lost",
            "sets_played",
            "set_win_pct",
            "style",
            "grip",
            "hand",
            "age",
            "last_match_date",
        )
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
) -> SetMatchupPrediction:
    """Compute Sets Glicko-2 binomial odds, exact scores, and Match comparison."""
    set_h2h = build_head_to_head(
        set_ratings,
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

    direct_sets = set_ratings.filter(
        (
            (pl.col("p1_player_sk") == p1_player_sk)
            & (pl.col("p2_player_sk") == p2_player_sk)
        )
        | (
            (pl.col("p1_player_sk") == p2_player_sk)
            & (pl.col("p2_player_sk") == p1_player_sk)
        )
    )
    if direct_sets.is_empty():
        h2h_p1_sets = 0
        h2h_p2_sets = 0
    else:
        set_agg = direct_sets.select(
            pl.when(pl.col("p1_player_sk") == p1_player_sk)
            .then(pl.col("games_won_p1"))
            .otherwise(pl.col("games_won_p2"))
            .sum()
            .cast(pl.Int64)
            .alias("p1_sets"),
            pl.when(pl.col("p1_player_sk") == p1_player_sk)
            .then(pl.col("games_won_p2"))
            .otherwise(pl.col("games_won_p1"))
            .sum()
            .cast(pl.Int64)
            .alias("p2_sets"),
        ).row(0, named=True)
        h2h_p1_sets = int(set_agg["p1_sets"] or 0)
        h2h_p2_sets = int(set_agg["p2_sets"] or 0)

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


@dataclass(frozen=True, slots=True)
class _EvalRow:
    best_of: BestOfFormat
    games_won_p1: int
    games_won_p2: int
    winner_side: int
    set_p1_prob: float
    match_p1_prob: float


def _compute_metrics_for_rows(
    rows: list[_EvalRow],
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

        p_set = _clip_prob(row.set_p1_prob)
        p_set_match = _clip_prob(binomial_match_win_prob(p_set, bo))
        p_match_glicko = _clip_prob(row.match_p1_prob)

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
        p_exact = _clip_prob(_exact_score_prob(p_set, g1, g2, bo))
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


def _build_calibration_frame(rows: list[_EvalRow]) -> pl.DataFrame:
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
        p_set_match = binomial_match_win_prob(row.set_p1_prob, row.best_of)
        p_match_glicko = row.match_p1_prob

        for model_name, prob in (
            ("Sets Glicko-2 (Binomial)", p_set_match),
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


def _build_score_dist_frame(rows: list[_EvalRow]) -> pl.DataFrame:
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
            for l_sets in range(k):
                pred_sums[l_sets] += _exact_score_prob(
                    r.set_p1_prob, k, l_sets, bo
                ) + _exact_score_prob(r.set_p1_prob, l_sets, k, bo)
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
            calibration_df=_build_calibration_frame([]),
            score_dist_df=_build_score_dist_frame([]),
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
        _EvalRow(
            best_of=5 if int(bo) == 5 else 7,
            games_won_p1=int(g1),
            games_won_p2=int(g2),
            winner_side=int(ws),
            set_p1_prob=float(sp),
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
        calibration_df=_build_calibration_frame(rows),
        score_dist_df=_build_score_dist_frame(rows),
    )


def build_exact_score_chart(
    exact_scores: list[ExactScoreOutcome],
    p1_name: str,
    p2_name: str,
    *,
    show_title: bool = True,
) -> go.Figure:
    """Build a bar chart of predicted exact match score probabilities."""
    labels = [o.score_label for o in exact_scores]
    probs_pct = [o.prob * 100.0 for o in exact_scores]
    colors = [
        TABLE_BLUE if o.p1_sets > o.p2_sets else ACCENT_ORANGE for o in exact_scores
    ]
    hover_texts = [
        (
            f"<b>{o.score_label}</b> ({o.winner} wins)<br>"
            f"Probability: {o.prob * 100.0:.2f}%<br>"
            f"Fair Odds: {o.fair_odds:.2f}"
            if o.fair_odds is not None
            else (
                f"<b>{o.score_label}</b> ({o.winner} wins)<br>"
                f"Probability: {o.prob * 100.0:.2f}%"
            )
        )
        for o in exact_scores
    ]

    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=probs_pct,
                marker_color=colors,
                text=[f"{p:.1f}%" for p in probs_pct],
                textposition="outside",
                textfont={"size": 11},
                cliponaxis=False,
                hovertext=hover_texts,
                hoverinfo="text",
                showlegend=False,
            )
        ]
    )
    layout_kwargs: dict[str, object] = {
        "xaxis_title": f"Final Score ({p1_name} - {p2_name})",
        "yaxis_title": "Probability (%)",
        "yaxis_range": [0, max(probs_pct, default=10.0) * 1.25],
        "yaxis_ticksuffix": "%",
    }
    if show_title:
        layout_kwargs["title"] = f"Exact Score Probabilities ({p1_name} vs {p2_name})"
    fig.update_layout(**layout_kwargs)
    return style_figure(
        fig,
        height=340,
        legend_bottom=False,
        compact_top=not show_title,
    )


def build_calibration_chart(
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
        ("Sets Glicko-2 (Binomial)", ACCENT_ORANGE, "circle"),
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


def build_score_distribution_chart(
    score_dist_df: pl.DataFrame,
    format_label: str,
    *,
    predicted_label: str = "Sets Binomial Predicted",
    show_title: bool = True,
) -> go.Figure:
    """Plot predicted vs observed scoreline frequency for Bo5 or Bo7."""
    sub = score_dist_df.filter(pl.col("format_label") == format_label)
    fig = go.Figure()
    if sub.is_empty():
        if show_title:
            fig.update_layout(title=f"{format_label}: No matches in slice")
        return style_figure(
            fig,
            height=330,
            legend_bottom=True,
            compact_top=not show_title,
        )

    scores = sub["score_label"].to_list()
    pred_pct = sub["predicted_pct"].to_list()
    act_pct = sub["actual_pct"].to_list()
    act_cnt = sub["actual_count"].to_list()

    fig.add_trace(
        go.Bar(
            x=scores,
            y=pred_pct,
            name=predicted_label,
            marker_color=ACCENT_ORANGE,
            text=[f"{v:.1f}%" for v in pred_pct],
            textposition="outside",
            textfont={"size": 11},
            cliponaxis=False,
            hovertemplate="%{y:.1f}%",
        )
    )
    fig.add_trace(
        go.Bar(
            x=scores,
            y=act_pct,
            name="Observed Actual",
            marker_color=TABLE_BLUE,
            text=[f"{v:.1f}%" for v in act_pct],
            textposition="outside",
            textfont={"size": 11},
            cliponaxis=False,
            customdata=act_cnt,
            hovertemplate="%{y:.1f}% (%{customdata:,} matches)",
        )
    )

    max_y = max([*pred_pct, *act_pct, 10.0])
    layout_kwargs: dict[str, object] = {
        "barmode": "group",
        "bargap": 0.22,
        "bargroupgap": 0.08,
        "xaxis_title": "Winner-Loser Set Score",
        "yaxis_title": "Share of Matches (%)",
        "yaxis_range": [0, max_y * 1.28],
        "yaxis_ticksuffix": "%",
    }
    if show_title:
        layout_kwargs["title"] = f"{format_label} Scoreline Distribution"
    fig.update_layout(**layout_kwargs)
    return style_figure(
        fig,
        height=340,
        legend_bottom=True,
        hovermode="x unified",
        compact_top=not show_title,
    )
