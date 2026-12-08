"""Win-rate aggregations, exact binomial models, logistic S-curve fit, and charts.

This module is pure Python (Polars + NumPy + Plotly) with no Streamlit UI calls
so all calculations and chart builders can be unit-tested directly.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import comb
from typing import Literal

import numpy as np
import plotly.graph_objects as go
import polars as pl
from numpy.typing import NDArray

from .charts import (
    ACCENT_ORANGE,
    BINOMIAL_CURVE_COLOR,
    HIGHLIGHT_MARKER_COLOR,
    LOGISTIC_CURVE_COLOR,
    STYLE_MARKERS,
    style_figure,
)

# Senior singles games in the warehouse are played to 11 points, win by 2.
SET_TARGET = 11
SET_MARGIN = 2

PlotMode = Literal["point_to_set", "set_to_match", "point_to_match"]

AXIS_METADATA: dict[PlotMode, tuple[str, str, str, str]] = {
    # mode -> (x_col, y_col, x_label, y_label)
    "point_to_set": ("Point %", "Set %", "Point Win Rate (%)", "Set Win Rate (%)"),
    "set_to_match": ("Set %", "Win %", "Set Win Rate (%)", "Match Win Rate (%)"),
    "point_to_match": ("Point %", "Win %", "Point Win Rate (%)", "Match Win Rate (%)"),
}


@dataclass(frozen=True)
class LogisticFitResult:
    """Fitted 2-parameter logistic S-curve strictly bounded in (0%, 100%)."""

    curve_x: NDArray[np.float64]
    curve_y: NDArray[np.float64]
    intercept_a: float
    slope_b: float
    rmse: float


@dataclass(frozen=True)
class PlotSummaryMetrics:
    """Compact summary statistics displayed beneath each Win Rates scatter plot."""

    n_players: int
    n_attackers: int
    n_defenders: int
    binomial_rmse: float | None
    attacker_mean_delta: float | None
    defender_mean_delta: float | None
    logistic_rmse: float | None


@dataclass(frozen=True)
class MatchPointShareMetrics:
    """Summary statistics for the per-match point share histogram & curves."""

    n_matches: int
    n_bins: int
    won_below_50: int
    won_below_50_pct: float | None
    won_at_50: int
    binomial_rmse: float | None
    logistic_rmse: float | None
    logistic_slope_b: float | None


def win_set_probability(
    point_prob: NDArray[np.float64] | float,
    *,
    target: int = SET_TARGET,
    margin: int = SET_MARGIN,
    starting_points: int = 0,
    sudden_death_point: int | None = None,
) -> NDArray[np.float64]:
    """Return exact set win probability from per-point win probability.

    Supports standard win-by-``margin`` deuce sets (default 11-point win-by-2),
    ``6-6`` deciding games (``starting_points=6``), ``10-10`` sudden death
    (``margin=1`` or ``sudden_death_point=target``), and capped deuce rules
    (``target < sudden_death_point < 99``).
    """
    need = target - starting_points
    if need < 1:
        msg = (
            f"target ({target}) must be greater than "
            f"starting_points ({starting_points})"
        )
        raise ValueError(msg)
    if margin not in (1, 2):
        msg = f"margin must be 1 or 2, got {margin}"
        raise ValueError(msg)

    p = np.asarray(point_prob, dtype=np.float64)
    q = 1.0 - p

    sd_active = (
        sudden_death_point is not None
        and sudden_death_point < 99
        and sudden_death_point >= target
    )
    if margin == 1 or (sd_active and sudden_death_point == target):
        # First to ``need`` points with sudden death at (need - 1, need - 1).
        total = np.zeros_like(p, dtype=np.float64)
        for opp_pts in range(need):
            total = total + comb(need - 1 + opp_pts, opp_pts) * (p**need) * (q**opp_pts)
        return np.clip(total, 0.0, 1.0)

    straight = np.zeros_like(p, dtype=np.float64)
    for opp_pts in range(max(need - margin + 1, 0)):
        straight = straight + comb(need - 1 + opp_pts, opp_pts) * (p**need) * (
            q**opp_pts
        )

    reach_deuce = comb(2 * (need - 1), need - 1) * ((p * q) ** (need - 1))
    if sd_active and sudden_death_point is not None and margin == 2:
        cap_rounds = sudden_death_point - target
        tie_round = 2.0 * p * q
        win_deuce = np.zeros_like(p, dtype=np.float64)
        for r in range(cap_rounds):
            win_deuce = win_deuce + (tie_round**r) * (p**2)
        win_deuce = win_deuce + (tie_round**cap_rounds) * p
    else:
        p_m = p**margin
        q_m = q**margin
        denom = p_m + q_m
        win_deuce = np.divide(
            p_m,
            denom,
            out=np.full_like(p, 0.5, dtype=np.float64),
            where=denom > 0.0,
        )
    return np.clip(straight + reach_deuce * win_deuce, 0.0, 1.0)


def binomial_match_probability(
    set_prob: NDArray[np.float64] | float,
    best_of: int,
) -> NDArray[np.float64]:
    """Return exact best-of-N match win probability from per-set win probability."""
    if best_of <= 0 or best_of % 2 == 0:
        msg = f"best_of must be a positive odd integer, got {best_of}"
        raise ValueError(msg)

    s = np.asarray(set_prob, dtype=np.float64)
    q = 1.0 - s
    wins_needed = (best_of + 1) // 2

    total = np.zeros_like(s, dtype=np.float64)
    for wins in range(wins_needed, best_of + 1):
        total = total + comb(best_of, wins) * (s**wins) * (q ** (best_of - wins))
    return np.clip(total, 0.0, 1.0)


def binomial_point_to_match_probability(
    point_prob: NDArray[np.float64] | float,
    best_of: int,
) -> NDArray[np.float64]:
    """Compose Point -> Set (with deuce) and Set -> Match binomial probabilities."""
    set_prob = win_set_probability(point_prob)
    return binomial_match_probability(set_prob, best_of)


def compute_binomial_expected(
    xs_pct: NDArray[np.float64],
    mode: PlotMode,
    best_of: int | None = None,
) -> NDArray[np.float64]:
    """Evaluate the theoretical binomial curve (in 0..100%) for the given plot mode."""
    p = np.clip(np.asarray(xs_pct, dtype=np.float64) / 100.0, 0.0, 1.0)
    if mode == "point_to_set":
        return win_set_probability(p) * 100.0
    if best_of not in (5, 7):
        msg = f"best_of must be 5 or 7 for mode={mode!r}, got {best_of!r}"
        raise ValueError(msg)
    if mode == "set_to_match":
        return binomial_match_probability(p, best_of) * 100.0
    return binomial_point_to_match_probability(p, best_of) * 100.0


def fit_logistic_curve(
    xs_pct: NDArray[np.float64],
    ys_pct: NDArray[np.float64],
    *,
    grid_points: int = 140,
) -> LogisticFitResult | None:
    """Fit a 2-parameter logistic S-curve strictly bounded in (0%, 100%).

    Model: ``y(x) = 100 / (1 + exp(-(a + b * (x - 50) / 100)))``.
    Uses damped Gauss-Newton (Levenberg-Marquardt) in pure NumPy.
    Returns ``None`` when there are fewer than 4 points or zero x-spread.
    """
    xs = np.asarray(xs_pct, dtype=np.float64)
    ys = np.asarray(ys_pct, dtype=np.float64)
    mask = np.isfinite(xs) & np.isfinite(ys)
    xs = xs[mask]
    ys = ys[mask]

    if xs.size < 4 or float(np.ptp(xs)) < 1e-6:
        return None

    z = (xs - 50.0) / 100.0
    t = np.clip(ys / 100.0, 0.0, 1.0)

    a = 0.0
    b = 8.0
    damping = 1e-3

    def _predict_unit(
        a_val: float,
        b_val: float,
        z_arr: NDArray[np.float64],
    ) -> NDArray[np.float64]:
        eta = np.clip(a_val + b_val * z_arr, -25.0, 25.0)
        return np.asarray(1.0 / (1.0 + np.exp(-eta)), dtype=np.float64)

    curr_pred = _predict_unit(a, b, z)
    curr_loss = float(np.mean((curr_pred - t) ** 2))

    for _ in range(40):
        ds = curr_pred * (1.0 - curr_pred)
        resid = curr_pred - t
        jac = np.column_stack([ds, ds * z])
        hess = jac.T @ jac + damping * np.eye(2)
        grad = jac.T @ resid
        try:
            step = np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            break

        cand_a = a - float(step[0])
        cand_b = b - float(step[1])
        cand_pred = _predict_unit(cand_a, cand_b, z)
        cand_loss = float(np.mean((cand_pred - t) ** 2))

        if cand_loss < curr_loss:
            a, b = cand_a, cand_b
            curr_pred = cand_pred
            if abs(curr_loss - cand_loss) < 1e-11:
                curr_loss = cand_loss
                break
            curr_loss = cand_loss
            damping = max(damping * 0.5, 1e-7)
        else:
            damping = min(damping * 5.0, 1e4)

    rmse = float(np.sqrt(np.mean((ys - curr_pred * 100.0) ** 2)))
    curve_x = np.linspace(
        float(xs.min()),
        float(xs.max()),
        grid_points,
        dtype=np.float64,
    )
    curve_y = _predict_unit(a, b, (curve_x - 50.0) / 100.0) * 100.0

    return LogisticFitResult(
        curve_x=curve_x,
        curve_y=curve_y,
        intercept_a=a,
        slope_b=b,
        rmse=rmse,
    )


def _filter_played_matches(matches: pl.DataFrame) -> pl.DataFrame:
    """Keep rating-eligible, played Bo5/Bo7 matches (no defaults or handicaps)."""
    return matches.filter(
        pl.col("is_rating_eligible")
        & pl.col("has_result")
        & (~pl.col("is_default_result"))
        & (pl.col("result_type") == "played")
        & pl.col("winner_side").is_not_null()
        & pl.col("best_of").is_in([5, 7])
        & pl.col("p1_player_sk").is_not_null()
        & pl.col("p2_player_sk").is_not_null()
    )


def _clean_text_attr(col_name: str, alias: str) -> pl.Expr:
    cleaned = pl.col(col_name).cast(pl.String).str.strip_chars()
    return (
        pl.when(cleaned.is_null() | (cleaned == ""))
        .then(pl.lit("Unknown"))
        .otherwise(cleaned)
        .alias(alias)
    )


def _normalize_players(players: pl.DataFrame) -> pl.DataFrame:
    """Normalize player profile fields for clean filtering and chart labels."""
    return players.select(
        pl.col("player_sk"),
        pl.col("player_name").fill_null("Unknown Player").alias("Player"),
        pl.col("organization_code").fill_null("").alias("Organization"),
        pl.when(pl.col("gender") == "M")
        .then(pl.lit("Men"))
        .when(pl.col("gender") == "F")
        .then(pl.lit("Women"))
        .otherwise(pl.lit("Unknown"))
        .alias("Gender"),
        _clean_text_attr("style", "Style"),
        _clean_text_attr("grip", "Grip"),
        _clean_text_attr("hand", "Hand"),
    )


def _unpivot_match_appearances(played: pl.DataFrame) -> pl.DataFrame:
    """Expand each match into two player-appearance rows (p1 and p2)."""
    return pl.concat(
        [
            played.select(
                pl.col("p1_player_sk").alias("player_sk"),
                pl.col("best_of").cast(pl.Int64).alias("Best Of"),
                (pl.col("winner_side") == 1).cast(pl.UInt32).alias("won"),
            ),
            played.select(
                pl.col("p2_player_sk").alias("player_sk"),
                pl.col("best_of").cast(pl.Int64).alias("Best Of"),
                (pl.col("winner_side") == 2).cast(pl.UInt32).alias("won"),
            ),
        ]
    )


def _unpivot_match_set_point_stats(
    played: pl.DataFrame,
    games: pl.DataFrame,
) -> pl.DataFrame:
    """Aggregate valid sets and actual points played per match, then unpivot to p1/p2.

    Sets come from valid 11-point game rows. Match-level points prefer
    ``points_won_p1`` / ``points_won_p2`` on ``played`` when present so
    6-6 deciding games (Japan T.League) reflect actual points played rather
    than scoreboard totals, falling back to summed game points otherwise.
    """
    p1_game_pt_col = (
        "p1_points_played" if "p1_points_played" in games.columns else "p1_points"
    )
    p2_game_pt_col = (
        "p2_points_played" if "p2_points_played" in games.columns else "p2_points"
    )
    per_match_games = (
        games.filter(pl.col("is_valid_game_score"))
        .group_by("match_sk")
        .agg(
            pl.len().cast(pl.Int64).alias("sets_played"),
            (pl.col("winner_side") == 1).sum().cast(pl.Int64).alias("p1_sets_won"),
            (pl.col("winner_side") == 2).sum().cast(pl.Int64).alias("p2_sets_won"),
            pl.col(p1_game_pt_col).sum().cast(pl.Int64).alias("g_p1_points"),
            pl.col(p2_game_pt_col).sum().cast(pl.Int64).alias("g_p2_points"),
        )
    )
    has_match_points = {"points_won_p1", "points_won_p2"}.issubset(played.columns)
    match_cols = ["match_sk", "p1_player_sk", "p2_player_sk", "best_of"]
    if has_match_points:
        match_cols.extend(["points_won_p1", "points_won_p2"])

    joined = per_match_games.join(
        played.select(match_cols),
        on="match_sk",
        how="inner",
    )
    if has_match_points:
        use_match_points = (
            pl.col("points_won_p1").is_not_null()
            & pl.col("points_won_p2").is_not_null()
            & ((pl.col("points_won_p1") + pl.col("points_won_p2")) > 0)
        )
        p1_pts_expr = (
            pl.when(use_match_points)
            .then(pl.col("points_won_p1").cast(pl.Int64))
            .otherwise(pl.col("g_p1_points"))
        )
        p2_pts_expr = (
            pl.when(use_match_points)
            .then(pl.col("points_won_p2").cast(pl.Int64))
            .otherwise(pl.col("g_p2_points"))
        )
    else:
        p1_pts_expr = pl.col("g_p1_points")
        p2_pts_expr = pl.col("g_p2_points")

    joined = joined.with_columns(
        p1_pts_expr.alias("_p1_pts"),
        p2_pts_expr.alias("_p2_pts"),
    )
    return pl.concat(
        [
            joined.select(
                pl.col("p1_player_sk").alias("player_sk"),
                pl.col("best_of").cast(pl.Int64).alias("Best Of"),
                pl.col("sets_played"),
                pl.col("p1_sets_won").alias("sets_won"),
                pl.col("_p1_pts").alias("points_won"),
                (pl.col("_p1_pts") + pl.col("_p2_pts")).alias("points_played"),
            ),
            joined.select(
                pl.col("p2_player_sk").alias("player_sk"),
                pl.col("best_of").cast(pl.Int64).alias("Best Of"),
                pl.col("sets_played"),
                pl.col("p2_sets_won").alias("sets_won"),
                pl.col("_p2_pts").alias("points_won"),
                (pl.col("_p1_pts") + pl.col("_p2_pts")).alias("points_played"),
            ),
        ]
    )


def build_combined_point_set_stats(
    matches: pl.DataFrame,
    games: pl.DataFrame,
    players: pl.DataFrame,
) -> pl.DataFrame:
    """Aggregate Point % and Set % across Bo5 + Bo7 combined (for Point vs Set).

    Every senior singles set is played to 11 points (win by 2) regardless of
    whether the match is Best of 5 or Best of 7, so pooling formats is exact
    for the Point % -> Set % relationship.
    """
    played = _filter_played_matches(matches)
    match_counts = (
        _unpivot_match_appearances(played)
        .group_by("player_sk")
        .agg(pl.len().cast(pl.Int64).alias("Matches"))
    )
    set_stats = (
        _unpivot_match_set_point_stats(played, games)
        .group_by("player_sk")
        .agg(
            pl.col("sets_played").sum().alias("Sets Played"),
            pl.col("sets_won").sum().alias("Sets Won"),
            pl.col("points_won").sum().alias("Points Won"),
            pl.col("points_played").sum().alias("Points Played"),
        )
    )
    norm_players = _normalize_players(players)

    return (
        match_counts.join(set_stats, on="player_sk", how="inner")
        .join(norm_players, on="player_sk", how="inner")
        .filter((pl.col("Sets Played") > 0) & (pl.col("Points Played") > 0))
        .with_columns(
            (100.0 * pl.col("Sets Won") / pl.col("Sets Played"))
            .round(2)
            .alias("Set %"),
            (100.0 * pl.col("Points Won") / pl.col("Points Played"))
            .round(2)
            .alias("Point %"),
        )
        .select(
            "player_sk",
            "Player",
            "Organization",
            "Gender",
            "Style",
            "Grip",
            "Hand",
            "Matches",
            "Sets Played",
            "Sets Won",
            "Set %",
            "Points Played",
            "Points Won",
            "Point %",
        )
        .sort(["Matches", "Set %"], descending=True)
    )


def build_format_win_rates(
    matches: pl.DataFrame,
    games: pl.DataFrame,
    players: pl.DataFrame,
) -> pl.DataFrame:
    """Aggregate Match %, Set %, and Point % strictly per (player, best_of).

    Keeps Best of 5 and Best of 7 completely separate so match-level plots
    never pool formats with different theoretical binomial curves.
    """
    played = _filter_played_matches(matches)
    match_stats = (
        _unpivot_match_appearances(played)
        .group_by(["player_sk", "Best Of"])
        .agg(
            pl.len().cast(pl.Int64).alias("Matches"),
            pl.col("won").sum().cast(pl.Int64).alias("Wins"),
        )
    )
    set_stats = (
        _unpivot_match_set_point_stats(played, games)
        .group_by(["player_sk", "Best Of"])
        .agg(
            pl.col("sets_played").sum().alias("Sets Played"),
            pl.col("sets_won").sum().alias("Sets Won"),
            pl.col("points_won").sum().alias("Points Won"),
            pl.col("points_played").sum().alias("Points Played"),
        )
    )
    norm_players = _normalize_players(players)

    return (
        match_stats.join(set_stats, on=["player_sk", "Best Of"], how="inner")
        .join(norm_players, on="player_sk", how="inner")
        .filter(
            (pl.col("Matches") > 0)
            & (pl.col("Sets Played") > 0)
            & (pl.col("Points Played") > 0)
        )
        .with_columns(
            (pl.col("Matches") - pl.col("Wins")).alias("Losses"),
            (100.0 * pl.col("Wins") / pl.col("Matches")).round(2).alias("Win %"),
            (100.0 * pl.col("Sets Won") / pl.col("Sets Played"))
            .round(2)
            .alias("Set %"),
            (100.0 * pl.col("Points Won") / pl.col("Points Played"))
            .round(2)
            .alias("Point %"),
        )
        .select(
            "player_sk",
            "Best Of",
            "Player",
            "Organization",
            "Gender",
            "Style",
            "Grip",
            "Hand",
            "Matches",
            "Wins",
            "Losses",
            "Win %",
            "Sets Played",
            "Sets Won",
            "Set %",
            "Points Played",
            "Points Won",
            "Point %",
        )
        .sort(["Best Of", "Matches", "Win %"], descending=[False, True, True])
    )


def filter_win_rate_rows(
    df: pl.DataFrame,
    *,
    gender: str = "All",
    min_matches: int = 10,
    best_of: int | None = None,
    styles: Sequence[str] | None = None,
    grips: Sequence[str] | None = None,
    hands: Sequence[str] | None = None,
) -> pl.DataFrame:
    """Filter player win-rate rows by gender, format, minimum matches, and profile."""
    filtered = df.filter(pl.col("Matches") >= min_matches)
    if best_of is not None and "Best Of" in filtered.columns:
        filtered = filtered.filter(pl.col("Best Of") == best_of)
    if gender != "All":
        filtered = filtered.filter(pl.col("Gender") == gender)
    if styles is not None:
        filtered = filtered.filter(pl.col("Style").is_in(list(styles)))
    if grips is not None:
        filtered = filtered.filter(pl.col("Grip").is_in(list(grips)))
    if hands is not None:
        filtered = filtered.filter(pl.col("Hand").is_in(list(hands)))
    return filtered


def _axis_range(values: NDArray[np.float64], pad: float = 3.0) -> list[float]:
    """Compute a padded [min, max] percentage axis range clipped to [0, 100]."""
    if values.size == 0:
        return [0.0, 100.0]
    lo = max(0.0, float(np.floor((values.min() - pad) / 5.0) * 5.0))
    hi = min(100.0, float(np.ceil((values.max() + pad) / 5.0) * 5.0))
    if hi - lo < 10.0:
        mid = 0.5 * (lo + hi)
        lo = max(0.0, mid - 5.0)
        hi = min(100.0, mid + 5.0)
    return [lo, hi]


def _binomial_curve_label(mode: PlotMode, best_of: int | None) -> str:
    if mode == "point_to_set":
        return "Binomial model (11-pt set w/ deuce)"
    if mode == "set_to_match":
        return f"Binomial model (Best of {best_of})"
    return f"Binomial model (11-pt → Bo{best_of})"


def build_win_rate_scatter(
    df: pl.DataFrame,
    *,
    mode: PlotMode,
    title: str,
    best_of: int | None = None,
    gender_label: str = "All",
    show_logistic_fit: bool = False,
    highlight_player: str | None = None,
    height: int = 490,
    show_title: bool = True,
) -> tuple[go.Figure, PlotSummaryMetrics]:
    """Build a polished, theme-aware Win Rates scatter plot with binomial baseline."""
    x_col, y_col, x_label, y_label = AXIS_METADATA[mode]

    clean_df = df.filter(
        pl.col(x_col).is_not_null()
        & pl.col(y_col).is_not_null()
        & pl.col(x_col).is_finite()
        & pl.col(y_col).is_finite()
    )

    if clean_df.is_empty():
        empty_fig = go.Figure()
        empty_fig.add_annotation(
            text="No players match the current filter selection.",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
            font={"size": 14},
        )
        empty_fig = style_figure(empty_fig, height=320)
        empty_metrics = PlotSummaryMetrics(
            n_players=0,
            n_attackers=0,
            n_defenders=0,
            binomial_rmse=None,
            attacker_mean_delta=None,
            defender_mean_delta=None,
            logistic_rmse=None,
        )
        return empty_fig, empty_metrics

    xs = clean_df[x_col].to_numpy().astype(np.float64)
    ys = clean_df[y_col].to_numpy().astype(np.float64)
    expected = compute_binomial_expected(xs, mode=mode, best_of=best_of)
    deltas = ys - expected

    enriched = clean_df.with_columns(
        pl.Series("_expected_y", np.round(expected, 2)),
        pl.Series("_delta_pp", np.round(deltas, 2)),
        (
            pl.col("Style")
            + pl.lit(" · ")
            + pl.col("Grip")
            + pl.lit(" · ")
            + pl.col("Hand")
        ).alias("_profile"),
    )

    fig = go.Figure()

    # 1. Player scatter traces (ordered back-to-front so Defenders pop on top)
    for spec in STYLE_MARKERS:
        subset = enriched.filter(pl.col("Style") == spec.label)
        if subset.is_empty():
            continue

        customdata = np.column_stack(
            [
                subset["Player"].to_list(),
                subset["Organization"].to_list(),
                subset["_profile"].to_list(),
                subset["Matches"].to_list(),
                subset["_expected_y"].to_list(),
                subset["_delta_pp"].to_list(),
            ]
        )

        fig.add_trace(
            go.Scatter(
                x=subset[x_col].to_list(),
                y=subset[y_col].to_list(),
                mode="markers",
                name=f"{spec.label} ({subset.height:,})",
                customdata=customdata,
                marker={
                    "color": spec.color,
                    "symbol": spec.symbol,
                    "size": spec.size,
                    "opacity": spec.opacity,
                    "line": {"width": spec.line_width, "color": spec.line_color},
                },
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                    "%{customdata[2]}<br>"
                    "Matches: %{customdata[3]}<br>"
                    f"{x_label}: %{{x:.1f}}%<br>"
                    f"{y_label}: %{{y:.1f}}%<br>"
                    "Binomial expected: %{customdata[4]:.1f}% "
                    "(%{customdata[5]:+.1f} pp)<extra></extra>"
                ),
            )
        )

    # 2. Exact Binomial reference curve over observed x-domain (padded slightly)
    visible_styles = {spec.label for spec in STYLE_MARKERS}
    plotted_mask = pl.col("Style").is_in(visible_styles)
    if highlight_player:
        plotted_mask = plotted_mask | (pl.col("Player") == highlight_player)
    plotted_df = enriched.filter(plotted_mask)
    range_df = plotted_df if not plotted_df.is_empty() else enriched
    range_xs = range_df[x_col].to_numpy().astype(np.float64)
    range_ys = range_df[y_col].to_numpy().astype(np.float64)

    x_range = _axis_range(range_xs, pad=2.5)
    curve_x = np.linspace(x_range[0], x_range[1], 180, dtype=np.float64)
    curve_y = compute_binomial_expected(curve_x, mode=mode, best_of=best_of)
    binom_label = _binomial_curve_label(mode, best_of)

    fig.add_trace(
        go.Scatter(
            x=curve_x.tolist(),
            y=curve_y.tolist(),
            mode="lines",
            name=binom_label,
            line={"color": BINOMIAL_CURVE_COLOR, "width": 2.8},
            hovertemplate=(
                f"<b>{binom_label}</b><br>"
                f"{x_label}: %{{x:.1f}}%<br>"
                f"Expected {y_label}: %{{y:.1f}}%<extra></extra>"
            ),
        )
    )

    # 3. Optional 2-parameter Logistic S-curve empirical fit
    logistic_rmse: float | None = None
    if show_logistic_fit:
        fit = fit_logistic_curve(xs, ys)
        if fit is not None:
            logistic_rmse = fit.rmse
            fig.add_trace(
                go.Scatter(
                    x=fit.curve_x.tolist(),
                    y=fit.curve_y.tolist(),
                    mode="lines",
                    name="Fitted S-curve (actual)",
                    line={
                        "color": LOGISTIC_CURVE_COLOR,
                        "width": 2.3,
                        "dash": "dash",
                    },
                    hovertemplate=(
                        "<b>Fitted S-curve (actual)</b><br>"
                        f"{x_label}: %{{x:.1f}}%<br>"
                        f"Fitted {y_label}: %{{y:.1f}}%<extra></extra>"
                    ),
                )
            )

    # 4. Optional highlighted player star marker
    if highlight_player:
        hl = enriched.filter(pl.col("Player") == highlight_player)
        if not hl.is_empty():
            row = hl.row(0, named=True)
            fig.add_trace(
                go.Scatter(
                    x=[row[x_col]],
                    y=[row[y_col]],
                    mode="markers+text",
                    name=f"Selected: {row['Player']}",
                    text=[row["Player"]],
                    textposition="top center",
                    marker={
                        "color": HIGHLIGHT_MARKER_COLOR,
                        "symbol": "star",
                        "size": 15,
                        "line": {"width": 1.5, "color": "#FFFFFF"},
                    },
                    hovertemplate=(
                        f"<b>{row['Player']}</b> ({row['Organization']})<br>"
                        f"{row['_profile']}<br>"
                        f"Matches: {row['Matches']}<br>"
                        f"{x_label}: %{{x:.1f}}%<br>"
                        f"{y_label}: %{{y:.1f}}%<br>"
                        f"Binomial expected: {row['_expected_y']:.1f}% "
                        f"({row['_delta_pp']:+.1f} pp)<extra></extra>"
                    ),
                )
            )

    n_attackers = enriched.filter(pl.col("Style") == "Attacker").height
    n_defenders = enriched.filter(pl.col("Style") == "Defender").height

    scope_parts = [f"n = {enriched.height:,} players"]
    if best_of is not None:
        scope_parts.append(f"Best of {best_of}")
    else:
        scope_parts.append("Bo5 + Bo7 combined")
    if gender_label != "All":
        scope_parts.append(gender_label)
    subtitle = " · ".join(scope_parts)

    fig = style_figure(
        fig,
        height=height,
        legend_bottom=True,
        compact_top=not show_title,
    )
    if show_title:
        fig.update_layout(
            title={
                "text": f"<b>{title}</b><br><sup>{subtitle}</sup>",
                "x": 0.01,
                "xanchor": "left",
                "font": {"size": 16},
            },
            margin={"l": 52, "r": 18, "t": 68, "b": 122},
        )
    else:
        fig.update_layout(margin={"l": 52, "r": 18, "t": 18, "b": 112})

    y_all = np.concatenate([range_ys, curve_y])
    y_range = _axis_range(y_all, pad=3.5)

    # Subtle 50% break-even crosshairs anchor the S-curve center visually
    if x_range[0] < 50.0 < x_range[1]:
        fig.add_vline(
            x=50.0,
            line_width=1,
            line_dash="dot",
            line_color="rgba(128, 128, 128, 0.35)",
        )
    if y_range[0] < 50.0 < y_range[1]:
        fig.add_hline(
            y=50.0,
            line_width=1,
            line_dash="dot",
            line_color="rgba(128, 128, 128, 0.35)",
        )

    fig.update_xaxes(
        title_text=x_label,
        range=x_range,
        ticksuffix="%",
    )
    fig.update_yaxes(
        title_text=y_label,
        range=y_range,
        ticksuffix="%",
    )

    binom_rmse = float(np.sqrt(np.mean(deltas**2)))
    att_deltas = enriched.filter(pl.col("Style") == "Attacker")["_delta_pp"]
    def_deltas = enriched.filter(pl.col("Style") == "Defender")["_delta_pp"]

    att_mean = float(att_deltas.mean()) if not att_deltas.is_empty() else None  # type: ignore[arg-type]
    def_mean = float(def_deltas.mean()) if not def_deltas.is_empty() else None  # type: ignore[arg-type]

    metrics = PlotSummaryMetrics(
        n_players=enriched.height,
        n_attackers=n_attackers,
        n_defenders=n_defenders,
        binomial_rmse=binom_rmse,
        attacker_mean_delta=att_mean,
        defender_mean_delta=def_mean,
        logistic_rmse=logistic_rmse,
    )
    return fig, metrics


def build_delta_extremes(
    df: pl.DataFrame,
    *,
    mode: PlotMode,
    best_of: int | None = None,
    top_n: int = 5,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return top-N players furthest above and below the theoretical binomial curve."""
    x_col, y_col, _, _ = AXIS_METADATA[mode]
    clean_df = df.filter(
        pl.col(x_col).is_not_null()
        & pl.col(y_col).is_not_null()
        & pl.col(x_col).is_finite()
        & pl.col(y_col).is_finite()
    )
    if clean_df.is_empty():
        empty = pl.DataFrame()
        return empty, empty

    xs = clean_df[x_col].to_numpy().astype(np.float64)
    ys = clean_df[y_col].to_numpy().astype(np.float64)
    expected = compute_binomial_expected(xs, mode=mode, best_of=best_of)
    deltas = ys - expected

    scored = clean_df.with_columns(
        pl.Series("Binomial %", np.round(expected, 1)),
        pl.Series("Delta (pp)", np.round(deltas, 1)),
    ).select(
        "Player",
        pl.col("Organization").alias("Org"),
        "Style",
        "Matches",
        pl.col(x_col).round(1),
        pl.col(y_col).round(1),
        "Binomial %",
        "Delta (pp)",
    )

    above = scored.sort(["Delta (pp)", "Matches"], descending=[True, True]).head(top_n)
    below = scored.sort(["Delta (pp)", "Matches"], descending=[False, True]).head(top_n)
    return above, below


def _weighted_quantile(
    values: NDArray[np.float64],
    weights: NDArray[np.float64],
    quantile: float,
) -> float:
    """Compute a weighted empirical quantile on pre-sorted values."""
    order = np.argsort(values)
    sorted_vals = values[order]
    sorted_w = weights[order]
    cum_w = np.cumsum(sorted_w)
    total_w = float(cum_w[-1])
    if total_w <= 0.0:
        return float(sorted_vals[0])
    idx = int(np.searchsorted(cum_w, quantile * total_w, side="left"))
    idx = min(idx, len(sorted_vals) - 1)
    return float(sorted_vals[idx])


def build_match_point_share_bins(
    matches: pl.DataFrame,
    *,
    best_of: int,
    gender: str = "All",
) -> tuple[pl.DataFrame, int, int, int]:
    """Aggregate per-match point shares into centered 1% bins across both sides.

    Each completed, played match contributes two symmetric observations:
    ``(winner_pt_pct, won=1)`` and ``(loser_pt_pct, won=0)``. Bins use
    ``round(0)`` so bin ``50`` covers ``[49.5%, 50.5%)`` and preserves exact
    symmetry around ``(50%, 50%)``.
    """
    if best_of not in (5, 7):
        msg = f"best_of must be 5 or 7, got {best_of}"
        raise ValueError(msg)

    empty = pl.DataFrame(
        schema={
            "Point % Bin": pl.Int32,
            "Sides": pl.Int64,
            "Wins": pl.Int64,
            "Win %": pl.Float64,
            "Binomial %": pl.Float64,
            "Delta (pp)": pl.Float64,
        }
    )

    filtered = _filter_played_matches(matches).filter(pl.col("best_of") == best_of)
    if gender == "Men":
        filtered = filtered.filter(pl.col("gender_category") == "men")
    elif gender == "Women":
        filtered = filtered.filter(pl.col("gender_category") == "women")

    filtered = filtered.filter(
        pl.col("points_won_p1").is_not_null()
        & pl.col("points_won_p2").is_not_null()
        & ((pl.col("points_won_p1") + pl.col("points_won_p2")) > 0)
    )
    if filtered.is_empty():
        return empty, 0, 0, 0

    total_pts = (pl.col("points_won_p1") + pl.col("points_won_p2")).cast(pl.Float64)
    p1 = filtered.select(
        (pl.col("winner_side") == 1).cast(pl.UInt32).alias("won"),
        (100.0 * pl.col("points_won_p1").cast(pl.Float64) / total_pts).alias("pt_pct"),
    )
    p2 = filtered.select(
        (pl.col("winner_side") == 2).cast(pl.UInt32).alias("won"),
        (100.0 * pl.col("points_won_p2").cast(pl.Float64) / total_pts).alias("pt_pct"),
    )
    both = pl.concat([p1, p2]).filter(pl.col("pt_pct").is_finite())

    n_matches = filtered.height
    won_below_50 = both.filter((pl.col("won") == 1) & (pl.col("pt_pct") < 50.0)).height
    won_at_50 = both.filter((pl.col("won") == 1) & (pl.col("pt_pct") == 50.0)).height

    bins = (
        both.with_columns(pl.col("pt_pct").round(0).cast(pl.Int32).alias("Point % Bin"))
        .group_by("Point % Bin")
        .agg(
            pl.len().cast(pl.Int64).alias("Sides"),
            pl.col("won").sum().cast(pl.Int64).alias("Wins"),
            (100.0 * pl.col("won").mean()).round(2).alias("Win %"),
        )
        .sort("Point % Bin")
    )

    xs = bins["Point % Bin"].to_numpy().astype(np.float64)
    expected = np.round(
        compute_binomial_expected(xs, mode="point_to_match", best_of=best_of),
        2,
    )
    bins = bins.with_columns(pl.Series("Binomial %", expected)).with_columns(
        (pl.col("Win %") - pl.col("Binomial %")).round(2).alias("Delta (pp)")
    )
    return bins, n_matches, won_below_50, won_at_50


def build_match_point_share_chart(
    bins_df: pl.DataFrame,
    *,
    best_of: int,
    n_matches: int,
    won_below_50: int,
    won_at_50: int,
    gender_label: str = "All",
    show_logistic_fit: bool = True,
    height: int = 490,
    show_title: bool = True,
) -> tuple[go.Figure, MatchPointShareMetrics]:
    """Build a 1%-binned match point-share histogram with Binomial & Logistic curves."""
    if bins_df.is_empty():
        empty_fig = go.Figure()
        empty_fig.add_annotation(
            text="No matches match the current filter selection.",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
            font={"size": 14},
        )
        empty_fig = style_figure(empty_fig, height=320)
        return empty_fig, MatchPointShareMetrics(
            n_matches=0,
            n_bins=0,
            won_below_50=0,
            won_below_50_pct=None,
            won_at_50=0,
            binomial_rmse=None,
            logistic_rmse=None,
            logistic_slope_b=None,
        )

    xs_all = bins_df["Point % Bin"].to_numpy().astype(np.float64)
    ys_all = bins_df["Win %"].to_numpy().astype(np.float64)
    weights_all = bins_df["Sides"].to_numpy().astype(np.float64)
    exp_all = bins_df["Binomial %"].to_numpy().astype(np.float64)

    # Focus the x-axis on the active observed span (symmetric around 50%)
    # rather than plotting empty 0%-25% / 75%-100% tails.
    p025 = _weighted_quantile(xs_all, weights_all, 0.025)
    p975 = _weighted_quantile(xs_all, weights_all, 0.975)
    raw_half_span = max(50.0 - p025, p975 - 50.0)
    snapped_half_span = float(np.ceil((raw_half_span + 1.0) / 5.0) * 5.0)
    half_span = float(np.clip(snapped_half_span, 15.0, 25.0))
    x_range = [50.0 - half_span, 50.0 + half_span]

    visible = bins_df.filter(
        (pl.col("Point % Bin") >= x_range[0]) & (pl.col("Point % Bin") <= x_range[1])
    )
    vis_xs = visible["Point % Bin"].to_list()
    vis_ys = visible["Win %"].to_list()
    customdata = np.column_stack(
        [
            [x - 0.5 for x in vis_xs],
            [x + 0.5 for x in vis_xs],
            visible["Wins"].to_list(),
            visible["Sides"].to_list(),
            visible["Binomial %"].to_list(),
            visible["Delta (pp)"].to_list(),
        ]
    )

    fig = go.Figure()

    # 1. 1%-binned empirical histogram bars
    fig.add_trace(
        go.Bar(
            x=vis_xs,
            y=vis_ys,
            width=0.86,
            name="Actual Win % (1% bins)",
            marker={
                "color": "rgba(91, 141, 184, 0.28)",
                "line": {"color": "rgba(91, 141, 184, 0.7)", "width": 1.0},
            },
            customdata=customdata,
            hovertemplate=(
                "<b>Match Point Share: %{customdata[0]:.1f}%-"
                "%{customdata[1]:.1f}%</b><br>"
                "Actual Win %: %{y:.1f}% "
                "(%{customdata[2]:,} / %{customdata[3]:,} sides)<br>"
                "Binomial expected: %{customdata[4]:.1f}% "
                "(%{customdata[5]:+.1f} pp)<extra></extra>"
            ),
        )
    )

    # 2. Connected actual trend line across 1% bins
    fig.add_trace(
        go.Scatter(
            x=vis_xs,
            y=vis_ys,
            mode="lines+markers",
            name="Actual Win % trend",
            line={"color": ACCENT_ORANGE, "width": 2.2},
            marker={"color": ACCENT_ORANGE, "size": 5},
            hoverinfo="skip",
        )
    )

    # 3. Exact theoretical Binomial curve (Point -> Match)
    curve_x = np.linspace(x_range[0], x_range[1], 180, dtype=np.float64)
    binom_y = compute_binomial_expected(curve_x, mode="point_to_match", best_of=best_of)
    binom_label = f"Binomial model (11-pt → Bo{best_of})"
    fig.add_trace(
        go.Scatter(
            x=curve_x.tolist(),
            y=binom_y.tolist(),
            mode="lines",
            name=binom_label,
            line={"color": BINOMIAL_CURVE_COLOR, "width": 2.6},
            hovertemplate=(
                f"<b>{binom_label}</b><br>"
                "Point Share: %{x:.1f}%<br>"
                "Expected Match Win %: %{y:.1f}%<extra></extra>"
            ),
        )
    )

    # 4. Optional 2-parameter Logistic S-curve empirical fit
    dense_bins = bins_df.filter(pl.col("Sides") >= 5)
    fit_source = dense_bins if dense_bins.height >= 4 else bins_df
    fit = fit_logistic_curve(
        fit_source["Point % Bin"].to_numpy().astype(np.float64),
        fit_source["Win %"].to_numpy().astype(np.float64),
    )

    logistic_rmse: float | None = None
    logistic_slope_b: float | None = None
    if fit is not None:
        z_all = (xs_all - 50.0) / 100.0
        eta_all = np.clip(fit.intercept_a + fit.slope_b * z_all, -25.0, 25.0)
        pred_all = 100.0 / (1.0 + np.exp(-eta_all))
        logistic_rmse = float(
            np.sqrt(np.average((ys_all - pred_all) ** 2, weights=weights_all))
        )
        logistic_slope_b = fit.slope_b

        if show_logistic_fit:
            z_curve = (curve_x - 50.0) / 100.0
            eta_curve = np.clip(fit.intercept_a + fit.slope_b * z_curve, -25.0, 25.0)
            log_curve_y = 100.0 / (1.0 + np.exp(-eta_curve))
            fig.add_trace(
                go.Scatter(
                    x=curve_x.tolist(),
                    y=log_curve_y.tolist(),
                    mode="lines",
                    name="Fitted S-curve (actual)",
                    line={
                        "color": LOGISTIC_CURVE_COLOR,
                        "width": 2.4,
                        "dash": "dash",
                    },
                    hovertemplate=(
                        "<b>Fitted S-curve (actual)</b><br>"
                        "Point Share: %{x:.1f}%<br>"
                        "Fitted Match Win %: %{y:.1f}%<extra></extra>"
                    ),
                )
            )

    scope_parts = [f"n = {n_matches:,} matches", f"Best of {best_of}"]
    if gender_label != "All":
        scope_parts.append(gender_label)
    subtitle = " · ".join(scope_parts)

    fig = style_figure(
        fig,
        height=height,
        legend_bottom=True,
        compact_top=not show_title,
    )
    if show_title:
        fig.update_layout(
            barmode="overlay",
            title={
                "text": (
                    "<b>Match Win Probability vs Match Point Share</b>"
                    f"<br><sup>{subtitle}</sup>"
                ),
                "x": 0.01,
                "xanchor": "left",
                "font": {"size": 16},
            },
            margin={"l": 52, "r": 18, "t": 68, "b": 122},
        )
    else:
        fig.update_layout(
            barmode="overlay",
            margin={"l": 52, "r": 18, "t": 18, "b": 112},
        )

    fig.add_vline(
        x=50.0,
        line_width=1,
        line_dash="dot",
        line_color="rgba(128, 128, 128, 0.35)",
    )
    fig.add_hline(
        y=50.0,
        line_width=1,
        line_dash="dot",
        line_color="rgba(128, 128, 128, 0.35)",
    )

    fig.update_xaxes(
        title_text="Match Point Share (%)",
        range=x_range,
        ticksuffix="%",
    )
    fig.update_yaxes(
        title_text="Match Win Probability (%)",
        range=[0.0, 103.0],
        ticksuffix="%",
    )

    binomial_rmse = float(
        np.sqrt(np.average((ys_all - exp_all) ** 2, weights=weights_all))
    )
    won_below_50_pct = (100.0 * won_below_50 / n_matches) if n_matches > 0 else None

    return fig, MatchPointShareMetrics(
        n_matches=n_matches,
        n_bins=bins_df.height,
        won_below_50=won_below_50,
        won_below_50_pct=won_below_50_pct,
        won_at_50=won_at_50,
        binomial_rmse=binomial_rmse,
        logistic_rmse=logistic_rmse,
        logistic_slope_b=logistic_slope_b,
    )
