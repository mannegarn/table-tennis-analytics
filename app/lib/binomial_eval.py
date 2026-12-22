"""Shared binomial match/scoreline math, leaderboards, and calibration charts.

Used by both ``sets_glicko`` (fractional set-share Glicko-2) and
``points_glicko`` (fractional point-share Glicko-2 -> 11-point set -> match) so
probability conversions, calibration bucketing, exact-score distributions, and
Plotly figures live in one place.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import plotly.graph_objects as go
import polars as pl

from .charts import ACCENT_ORANGE, NEUTRAL_GREY, TABLE_BLUE, style_figure
from .glicko import (
    DEFAULT_INITIAL_RD,
    DEFAULT_RD_DECAY_DAYS,
    build_glicko_leaderboard,
)

BestOfFormat = Literal[5, 7]
BestOfFilter = Literal["all", 5, 7]
PROB_EPS = 1e-12


@dataclass(frozen=True)
class ExactScoreOutcome:
    """Predicted probability and fair decimal odds for one exact match score."""

    score_label: str
    winner: str
    p1_sets: int
    p2_sets: int
    prob: float
    fair_odds: float | None


@dataclass(frozen=True, slots=True)
class SetProbEvalItem:
    """Normalized pre-match set probability vs realized match outcome."""

    best_of: BestOfFormat
    games_won_p1: int
    games_won_p2: int
    winner_side: int
    p1_set_prob: float
    match_p1_prob: float
    p1_decider_set_prob: float | None = None


def clip_prob(prob: float) -> float:
    """Clamp a probability strictly inside ``(0, 1)`` for safe log-loss scoring."""
    return min(max(prob, PROB_EPS), 1.0 - PROB_EPS)


def implied_decimal_odds(prob: float | None) -> float | None:
    """Return zero-vig fair decimal odds ``1 / prob``, or ``None`` if invalid."""
    if prob is None or prob <= 1e-9:
        return None
    return 1.0 / prob


def binomial_match_win_prob(
    p_set: float,
    best_of: BestOfFormat,
    *,
    p_decider_set: float | None = None,
) -> float:
    """Return Bo5/Bo7 match win probability, optionally with a distinct decider prob."""
    k = best_of // 2 + 1
    return sum(
        exact_score_prob(p_set, k, losses, best_of, p_decider_set=p_decider_set)
        for losses in range(k)
    )


def exact_score_prob(
    p_set: float,
    g1: int,
    g2: int,
    best_of: BestOfFormat,
    *,
    p_decider_set: float | None = None,
) -> float:
    """Return probability of exact final set score ``g1-g2`` in ``best_of``.

    When ``p_decider_set`` is provided (for example, a T.League 6-6 Game 5
    or an ETTU club 6-point Game 5), reaching ``(k - 1, k - 1)`` uses
    ``p_set`` across the first ``2k - 2`` regular sets and the deciding set
    uses ``p_decider_set``.
    """
    p = min(max(p_set, 0.0), 1.0)
    q = 1.0 - p
    pd = min(max(p_decider_set, 0.0), 1.0) if p_decider_set is not None else p
    qd = 1.0 - pd
    k = best_of // 2 + 1
    if g1 == k and 0 <= g2 < k:
        if g2 == k - 1:
            return math.comb(2 * (k - 1), k - 1) * (p ** (k - 1)) * (q ** (k - 1)) * pd
        return math.comb(k - 1 + g2, g2) * (p**k) * (q**g2)
    if g2 == k and 0 <= g1 < k:
        if g1 == k - 1:
            return math.comb(2 * (k - 1), k - 1) * (q ** (k - 1)) * (p ** (k - 1)) * qd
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
        prob = exact_score_prob(p_set, k, opp_sets, best_of)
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
        prob = exact_score_prob(p_set, p1_sets, k, best_of)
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


def build_volume_glicko_leaderboard(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    *,
    gender: Literal["men", "women"],
    won_p1_col: str,
    won_p2_col: str,
    won_alias: str,
    lost_alias: str,
    played_alias: str,
    pct_alias: str,
    as_of_date: date | None = None,
    max_rd: float | None = None,
    min_matches: int = 1,
    trend_days: int = 90,
    rd_decay_days: float | None = DEFAULT_RD_DECAY_DAYS,
    initial_rd: float = DEFAULT_INITIAL_RD,
    theme: Literal["dark", "light"] = "dark",
    placeholders_dir: Path | None = None,
) -> pl.DataFrame:
    """Build a ranked Glicko-2 leaderboard with aggregated set or point totals."""
    empty_schema: dict[str, pl.DataType | type[pl.DataType]] = {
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
        won_alias: pl.Int64,
        lost_alias: pl.Int64,
        played_alias: pl.Int64,
        pct_alias: pl.Float64,
        "style": pl.String,
        "grip": pl.String,
        "hand": pl.String,
        "age": pl.Int64,
        "last_match_date": pl.Date,
    }
    scoped = ratings.filter(pl.col("gender_category") == gender)
    if as_of_date is not None:
        scoped = scoped.filter(
            pl.col("rating_date").is_not_null() & (pl.col("rating_date") <= as_of_date)
        )
    if scoped.is_empty():
        return pl.DataFrame(schema=empty_schema)

    base_lb = build_glicko_leaderboard(
        scoped,
        players,
        gender=gender,
        as_of_date=as_of_date,
        max_rd=max_rd,
        min_matches=min_matches,
        trend_days=trend_days,
        rd_decay_days=rd_decay_days,
        initial_rd=initial_rd,
        theme=theme,
        placeholders_dir=placeholders_dir,
    )
    if base_lb.is_empty():
        return pl.DataFrame(schema=empty_schema)

    volume_tall = pl.concat(
        [
            scoped.select(
                pl.col("p1_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col(won_p1_col).cast(pl.Int64).alias(won_alias),
                pl.col(won_p2_col).cast(pl.Int64).alias(lost_alias),
            ),
            scoped.select(
                pl.col("p2_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col(won_p2_col).cast(pl.Int64).alias(won_alias),
                pl.col(won_p1_col).cast(pl.Int64).alias(lost_alias),
            ),
        ],
        how="vertical",
    )

    totals = (
        volume_tall.group_by("player_sk")
        .agg(
            pl.col(won_alias).sum().cast(pl.Int64).alias(won_alias),
            pl.col(lost_alias).sum().cast(pl.Int64).alias(lost_alias),
        )
        .with_columns(
            (pl.col(won_alias) + pl.col(lost_alias)).cast(pl.Int64).alias(played_alias)
        )
        .with_columns(
            pl.when(pl.col(played_alias) > 0)
            .then(
                100.0
                * pl.col(won_alias).cast(pl.Float64)
                / pl.col(played_alias).cast(pl.Float64)
            )
            .otherwise(0.0)
            .alias(pct_alias)
        )
    )

    return (
        base_lb.join(totals, on="player_sk", how="left")
        .with_columns(
            pl.col(won_alias).fill_null(0).cast(pl.Int64),
            pl.col(lost_alias).fill_null(0).cast(pl.Int64),
            pl.col(played_alias).fill_null(0).cast(pl.Int64),
            pl.col(pct_alias).fill_null(0.0).cast(pl.Float64),
        )
        .select(list(empty_schema.keys()))
    )


def sum_direct_pair_totals(
    ratings: pl.DataFrame,
    p1_player_sk: int,
    p2_player_sk: int,
    *,
    p1_col: str,
    p2_col: str,
) -> tuple[int, int]:
    """Sum ``(p1_total, p2_total)`` across direct head-to-head meetings."""
    direct = ratings.filter(
        (
            (pl.col("p1_player_sk") == p1_player_sk)
            & (pl.col("p2_player_sk") == p2_player_sk)
        )
        | (
            (pl.col("p1_player_sk") == p2_player_sk)
            & (pl.col("p2_player_sk") == p1_player_sk)
        )
    )
    if direct.is_empty():
        return 0, 0
    agg = direct.select(
        pl.when(pl.col("p1_player_sk") == p1_player_sk)
        .then(pl.col(p1_col))
        .otherwise(pl.col(p2_col))
        .sum()
        .cast(pl.Int64)
        .alias("p1_sum"),
        pl.when(pl.col("p1_player_sk") == p1_player_sk)
        .then(pl.col(p2_col))
        .otherwise(pl.col(p1_col))
        .sum()
        .cast(pl.Int64)
        .alias("p2_sum"),
    ).row(0, named=True)
    return int(agg["p1_sum"] or 0), int(agg["p2_sum"] or 0)


def build_binomial_calibration_frame(
    items: Sequence[SetProbEvalItem],
    *,
    lead_model_name: str,
) -> pl.DataFrame:
    """Group favorite win probabilities into 5% bins against Match Glicko-2."""
    empty_schema = {
        "bin_idx": pl.Int64,
        "bin_label": pl.String,
        "bin_mid": pl.Float64,
        "model": pl.String,
        "n_matches": pl.Int64,
        "pred_win_pct": pl.Float64,
        "actual_win_pct": pl.Float64,
    }
    if not items:
        return pl.DataFrame(schema=empty_schema)

    bins: dict[tuple[str, int], list[tuple[float, float]]] = {}
    for item in items:
        y = 1.0 if item.winner_side == 1 else 0.0
        p_bin_match = binomial_match_win_prob(
            item.p1_set_prob,
            item.best_of,
            p_decider_set=item.p1_decider_set_prob,
        )
        for model_name, prob in (
            (lead_model_name, p_bin_match),
            ("Match Glicko-2", item.match_p1_prob),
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


def build_binomial_score_dist_frame(items: Sequence[SetProbEvalItem]) -> pl.DataFrame:
    """Compare predicted vs observed winner-loser set scorelines across Bo5/Bo7."""
    empty_schema = {
        "format_label": pl.String,
        "score_label": pl.String,
        "predicted_pct": pl.Float64,
        "actual_pct": pl.Float64,
        "actual_count": pl.Int64,
    }
    if not items:
        return pl.DataFrame(schema=empty_schema)

    records: list[dict[str, object]] = []
    formats: tuple[BestOfFormat, ...] = (5, 7)
    for bo in formats:
        fmt_rows = [r for r in items if r.best_of == bo]
        if not fmt_rows:
            continue
        k = bo // 2 + 1
        fmt_label = f"Best of {bo}"
        n_fmt = len(fmt_rows)
        pred_sums = dict.fromkeys(range(k), 0.0)
        obs_counts = dict.fromkeys(range(k), 0)

        for r in fmt_rows:
            for l_sets in range(k):
                pred_sums[l_sets] += exact_score_prob(
                    r.p1_set_prob,
                    k,
                    l_sets,
                    bo,
                    p_decider_set=r.p1_decider_set_prob,
                ) + exact_score_prob(
                    r.p1_set_prob,
                    l_sets,
                    k,
                    bo,
                    p_decider_set=r.p1_decider_set_prob,
                )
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


def build_binomial_calibration_chart(
    calibration_df: pl.DataFrame,
    *,
    lead_model_name: str,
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
        (lead_model_name, ACCENT_ORANGE, "circle"),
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
    predicted_bar_name: str = "Binomial Predicted",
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
            name=predicted_bar_name,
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
