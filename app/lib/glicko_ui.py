"""Shared Streamlit UI sections for Match, Sets, and Points Glicko-2 pages."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

import plotly.graph_objects as go
import polars as pl
import streamlit as st

from .binomial_eval import (
    BestOfFilter,
    BestOfFormat,
    ExactScoreOutcome,
    build_exact_score_chart,
    build_score_distribution_chart,
)
from .charts import render_chart

POOL_LABELS: dict[str, Literal["men", "women"]] = {
    "Men's Singles": "men",
    "Women's Singles": "women",
}

FORMAT_OPTIONS: dict[str, BestOfFormat] = {
    "Best of 5": 5,
    "Best of 7": 7,
}

ACCURACY_FORMAT_OPTIONS: dict[str, BestOfFilter] = {
    "All (Bo5 & Bo7)": "all",
    "Best of 5": 5,
    "Best of 7": 7,
}


@dataclass(frozen=True)
class RecordColumnSpec:
    """Column specification for the middle W/L/Win% group on a Glicko leaderboard."""

    key: str
    label: str
    fmt: str


@dataclass(frozen=True)
class ExperimentalMatchupView:
    """Display-ready matchup prediction payload for Sets or Points Glicko-2."""

    p1_name: str
    p2_name: str
    p1_unit_metric_label: str
    p1_unit_prob: float | None
    p1_unit_subtitle: str | None
    p2_unit_metric_label: str
    p2_unit_prob: float | None
    p2_unit_subtitle: str | None
    p1_match_win_prob: float | None
    p2_match_win_prob: float | None
    p1_fair_odds: float | None
    p2_fair_odds: float | None
    p1_match_win_prob_bo5: float | None
    p1_match_win_prob_bo7: float | None
    binomial_short_label: str
    match_glicko_p1_win_prob: float | None
    match_glicko_p2_win_prob: float | None
    match_glicko_p1_fair_odds: float | None
    match_glicko_p2_fair_odds: float | None
    exact_scores: list[ExactScoreOutcome]
    h2h_total_matches: int
    h2h_p1_wins: int
    h2h_p2_wins: int
    h2h_draws: int
    h2h_volume_summary: str
    h2h_matches_df: pl.DataFrame


@dataclass(frozen=True)
class ExperimentalAccuracySummaryView:
    """Display-ready model accuracy payload for Sets or Points Glicko-2."""

    short_label: str
    matches: int
    lead_log_loss: float
    match_log_loss: float
    lead_brier: float
    match_brier: float
    lead_accuracy: float
    match_accuracy: float
    evaluated_subtitle: str
    summary_rows: list[dict[str, object]]
    summary_column_formats: dict[str, str]
    calibration_fig: go.Figure
    score_dist_df: pl.DataFrame
    predicted_bar_name: str


def format_odds(odds: float | None) -> str:
    """Format zero-vig decimal odds or an em-dash."""
    return f"{odds:.2f}" if odds is not None else "—"


def format_pct(prob: float | None) -> str:
    """Format a ``[0, 1]`` probability as a 1-decimal percentage string."""
    return f"{prob * 100.0:.1f}%" if prob is not None else "—"


def render_pool_selector(key: str) -> tuple[str, Literal["men", "women"]]:
    """Render the top-level Men's vs Women's Singles segmented control."""
    pool_choice = st.segmented_control(
        "Category",
        options=list(POOL_LABELS.keys()),
        default="Men's Singles",
        selection_mode="single",
        label_visibility="collapsed",
        width="stretch",
        key=key,
    )
    active_label = pool_choice if pool_choice in POOL_LABELS else "Men's Singles"
    return active_label, POOL_LABELS[active_label]


def _leaderboard_column_config(
    *,
    rating_col_label: str,
    rating_col_help: str,
    unit_name: str,
    record_columns: Sequence[RecordColumnSpec],
    show_rating_stats: bool,
    show_record: bool,
    show_profile: bool,
) -> tuple[list[str], dict[str, Any]]:
    columns: list[str] = ["rank", "flag_url", "player_name", "rating"]
    config: dict[str, Any] = {
        "rank": st.column_config.NumberColumn(
            "#",
            format="%d",
            width=54,
            pinned=True,
            help="Rank within players meeting the current minimum-matches threshold",
        ),
        "flag_url": st.column_config.ImageColumn(
            "Flag",
            width="small",
            help="Represented association flag",
        ),
        "player_name": st.column_config.TextColumn(
            "Player",
            width="medium",
            pinned=True,
        ),
        "rating": st.column_config.NumberColumn(
            rating_col_label,
            format="%.1f",
            width="small",
            help=rating_col_help,
        ),
    }

    if show_rating_stats:
        columns.extend(["trend_delta", "peak_display", "avg_rating", "last_match_date"])
        config.update(
            {
                "trend_delta": st.column_config.NumberColumn(
                    "90d Δ",
                    format="%+.1f",
                    width="small",
                    help=(
                        f"{unit_name} rating change over the 90 days ending at the "
                        "anchor date"
                    ),
                ),
                "peak_display": st.column_config.TextColumn(
                    "Peak (DD/MM/YY)",
                    width="medium",
                    help=(
                        f"Career peak {unit_name} Glicko-2 rating and date achieved "
                        "(DD/MM/YY)"
                    ),
                ),
                "avg_rating": st.column_config.NumberColumn(
                    "Avg",
                    format="%.1f",
                    width="small",
                    help=f"Career average post-match {unit_name} Glicko-2 rating",
                ),
                "last_match_date": st.column_config.DateColumn(
                    "Last Match",
                    format="DD/MM/YY",
                    width="small",
                ),
            }
        )

    if show_record:
        for spec in record_columns:
            columns.append(spec.key)
            config[spec.key] = st.column_config.NumberColumn(
                spec.label,
                format=spec.fmt,
                width="small",
            )

    if show_profile:
        columns.extend(
            ["continent", "country_name", "org", "age", "hand", "grip", "style"]
        )
        config.update(
            {
                "continent": st.column_config.TextColumn(
                    "Continent",
                    width="small",
                    help="Continent of represented association",
                ),
                "country_name": st.column_config.TextColumn(
                    "Country",
                    width="medium",
                    help="Represented country or association",
                ),
                "org": st.column_config.TextColumn(
                    "Org",
                    width="small",
                    help="Represented association code",
                ),
                "age": st.column_config.NumberColumn(
                    "Age",
                    format="%d",
                    width="small",
                    help="Player age at snapshot export time (raw DOB stays private)",
                ),
                "hand": st.column_config.TextColumn("Hand", width="small"),
                "grip": st.column_config.TextColumn("Grip", width="small"),
                "style": st.column_config.TextColumn("Style", width="small"),
            }
        )

    return columns, config


def render_glicko_leaderboard_section(
    *,
    ratings: pl.DataFrame,
    gender: Literal["men", "women"],
    key_prefix: str,
    event_options: list[tuple[str, date | None]],
    load_leaderboard: Callable[[date | None, int], pl.DataFrame],
    rating_col_label: str,
    rating_col_help: str,
    median_metric_label: str,
    unit_name: str,
    record_toggle_label: str,
    record_columns: Sequence[RecordColumnSpec],
    as_of_help: str,
) -> None:
    """Render filter controls, KPI cards, column toggles, and leaderboard dataframe."""
    pool_ratings = ratings.filter(pl.col("gender_category") == gender)

    ctrl1, ctrl2, ctrl3 = st.columns([1.15, 1.35, 1.3], gap="medium")
    with ctrl1:
        min_matches = st.slider(
            "Minimum rated matches",
            min_value=1,
            max_value=50,
            value=5,
            step=1,
            key=f"{key_prefix}_min_matches",
        )
    with ctrl2:
        search_query = st.text_input(
            "Search player",
            placeholder="e.g. Wang Chuqin, Lebrun, Sun Yingsha...",
            key=f"{key_prefix}_search_player",
        )
    with ctrl3:
        selected_idx = st.selectbox(
            "As-of tournament",
            options=list(range(len(event_options))),
            format_func=lambda idx: event_options[idx][0],
            index=0,
            key=f"{key_prefix}_as_of_event_{gender}",
            help=as_of_help,
        )
        as_of_date: date | None = event_options[selected_idx][1]

    base_lb = load_leaderboard(as_of_date, min_matches)

    with st.expander("Filter by Continent / Org / Style / Hand / Grip", expanded=False):
        f0, f1, f2, f3, f4 = st.columns(5, gap="small")
        continent_opts = sorted(
            c for c in base_lb["continent"].drop_nulls().unique().to_list() if c
        )
        org_opts = sorted(
            o for o in base_lb["org"].drop_nulls().unique().to_list() if o
        )
        style_opts = sorted(base_lb["style"].drop_nulls().unique().to_list())
        hand_opts = sorted(base_lb["hand"].drop_nulls().unique().to_list())
        grip_opts = sorted(base_lb["grip"].drop_nulls().unique().to_list())

        with f0:
            sel_continents = st.multiselect(
                "Continent", continent_opts, key=f"{key_prefix}_continent_{gender}"
            )
        with f1:
            sel_orgs = st.multiselect("Org", org_opts, key=f"{key_prefix}_org_{gender}")
        with f2:
            sel_styles = st.multiselect(
                "Style", style_opts, key=f"{key_prefix}_style_{gender}"
            )
        with f3:
            sel_hands = st.multiselect(
                "Hand", hand_opts, key=f"{key_prefix}_hand_{gender}"
            )
        with f4:
            sel_grips = st.multiselect(
                "Grip", grip_opts, key=f"{key_prefix}_grip_{gender}"
            )

    filtered_lb = base_lb
    if search_query.strip():
        needle = search_query.strip().lower()
        filtered_lb = filtered_lb.filter(
            pl.col("player_name").str.to_lowercase().str.contains(needle, literal=True)
        )
    if sel_continents:
        filtered_lb = filtered_lb.filter(pl.col("continent").is_in(sel_continents))
    if sel_orgs:
        filtered_lb = filtered_lb.filter(pl.col("org").is_in(sel_orgs))
    if sel_styles:
        filtered_lb = filtered_lb.filter(pl.col("style").is_in(sel_styles))
    if sel_hands:
        filtered_lb = filtered_lb.filter(pl.col("hand").is_in(sel_hands))
    if sel_grips:
        filtered_lb = filtered_lb.filter(pl.col("grip").is_in(sel_grips))

    scoped_matches = pool_ratings
    if as_of_date is not None:
        scoped_matches = scoped_matches.filter(
            pl.col("rating_date").is_not_null() & (pl.col("rating_date") <= as_of_date)
        )

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    with k1:
        if not filtered_lb.is_empty():
            top_row = filtered_lb.row(0, named=True)
            top_org = f" ({top_row['org']})" if top_row["org"] else ""
            st.metric(
                "#1 Ranked (Shown)",
                f"{top_row['player_name']}",
                f"{top_row['rating']:.1f}{top_org}",
                delta_color="off",
                delta_arrow="off",
            )
        else:
            st.metric("#1 Ranked (Shown)", "—")
    with k2:
        st.metric(
            "Players Shown",
            f"{filtered_lb.height:,}",
            f"of {base_lb.height:,} with {min_matches}+ matches",
            delta_color="off",
            delta_arrow="off",
        )
    with k3:
        median_raw = (
            filtered_lb["rating"].median() if not filtered_lb.is_empty() else None
        )
        median_val = (
            f"{float(median_raw):.1f}" if isinstance(median_raw, (int, float)) else "—"
        )
        st.metric(median_metric_label, median_val)
    with k4:
        st.metric("Rated Matches in Pool", f"{scoped_matches.height:,}")

    st.markdown("<div style='height: 0.5rem;'></div>", unsafe_allow_html=True)

    t1, t2, t3 = st.columns(3, gap="medium")
    with t1:
        show_rating_stats = st.toggle(
            "Rating stats (90d Δ, Peak, Avg)",
            value=True,
            key=f"{key_prefix}_show_rating_stats",
        )
    with t2:
        show_record = st.toggle(
            record_toggle_label,
            value=True,
            key=f"{key_prefix}_show_record",
        )
    with t3:
        show_profile = st.toggle(
            "Full player info (Continent, Org, Age, Style, Hand, Grip)",
            value=False,
            key=f"{key_prefix}_show_profile",
        )

    if filtered_lb.is_empty():
        st.info("No players match the current filters.")
    else:
        cols, col_config = _leaderboard_column_config(
            rating_col_label=rating_col_label,
            rating_col_help=rating_col_help,
            unit_name=unit_name,
            record_columns=record_columns,
            show_rating_stats=show_rating_stats,
            show_record=show_record,
            show_profile=show_profile,
        )
        st.dataframe(
            filtered_lb.select(cols).to_pandas(),
            hide_index=True,
            width="stretch",
            height=620,
            column_config=col_config,
        )


def render_experimental_predictor_tab(
    *,
    pool_lb: pl.DataFrame,
    gender: Literal["men", "women"],
    key_prefix: str,
    build_view: Callable[[int, int, BestOfFormat], ExperimentalMatchupView],
) -> None:
    """Render the shared Matchup & Fair Odds Predictor tab for Sets or Points."""
    if pool_lb.height < 2:
        st.info("Not enough rated players in this pool for matchup predictions.")
        return

    player_rows = pool_lb.select("player_sk", "player_name", "org", "rating").to_dicts()
    options = [int(r["player_sk"]) for r in player_rows]
    labels = {
        int(r["player_sk"]): (
            f"{r['player_name']} ({r['org']}) · {r['rating']:.1f}"
            if r["org"]
            else f"{r['player_name']} · {r['rating']:.1f}"
        )
        for r in player_rows
    }

    c_p1, c_p2, c_fmt = st.columns([1.3, 1.3, 1.0], gap="medium")
    with c_p1:
        p1_sk = st.selectbox(
            "Player 1",
            options=options,
            index=0,
            format_func=lambda sk: labels[sk],
            key=f"{key_prefix}_pred_p1_{gender}",
        )
    with c_p2:
        p2_sk = st.selectbox(
            "Player 2",
            options=options,
            index=min(1, len(options) - 1),
            format_func=lambda sk: labels[sk],
            key=f"{key_prefix}_pred_p2_{gender}",
        )
    with c_fmt:
        fmt_choice = st.segmented_control(
            "Match Format",
            options=list(FORMAT_OPTIONS.keys()),
            default="Best of 5",
            selection_mode="single",
            width="stretch",
            key=f"{key_prefix}_pred_format_{gender}",
        )
        active_fmt_label = fmt_choice if fmt_choice in FORMAT_OPTIONS else "Best of 5"
        best_of = FORMAT_OPTIONS[active_fmt_label]

    if p1_sk == p2_sk:
        st.warning("Select two different players to compare matchup odds.")
        return

    view = build_view(p1_sk, p2_sk, best_of)
    st.markdown(f"#### {view.p1_name} vs. {view.p2_name} ({active_fmt_label})")

    m1, m2, m3, m4 = st.columns(4, gap="medium")
    with m1:
        st.metric(
            view.p1_unit_metric_label,
            format_pct(view.p1_unit_prob),
            view.p1_unit_subtitle,
            delta_color="off",
            delta_arrow="off",
        )
    with m2:
        st.metric(
            f"{view.p1_name} {active_fmt_label} %",
            format_pct(view.p1_match_win_prob),
            f"Fair Odds {format_odds(view.p1_fair_odds)}",
            delta_color="off",
            delta_arrow="off",
        )
    with m3:
        st.metric(
            f"{view.p2_name} {active_fmt_label} %",
            format_pct(view.p2_match_win_prob),
            f"Fair Odds {format_odds(view.p2_fair_odds)}",
            delta_color="off",
            delta_arrow="off",
        )
    with m4:
        st.metric(
            view.p2_unit_metric_label,
            format_pct(view.p2_unit_prob),
            view.p2_unit_subtitle,
            delta_color="off",
            delta_arrow="off",
        )

    st.caption(
        f"**Match Glicko-2 Comparison (format-agnostic):** "
        f"{view.p1_name} `{format_pct(view.match_glicko_p1_win_prob)}` "
        f"(Fair Odds `{format_odds(view.match_glicko_p1_fair_odds)}`) vs. "
        f"{view.p2_name} `{format_pct(view.match_glicko_p2_win_prob)}` "
        f"(Fair Odds `{format_odds(view.match_glicko_p2_fair_odds)}`) · "
        f"Bo5 {view.binomial_short_label}: `{format_pct(view.p1_match_win_prob_bo5)}` "
        f"| Bo7 {view.binomial_short_label}: `{format_pct(view.p1_match_win_prob_bo7)}`"
    )

    if view.exact_scores:
        col_chart, col_tbl = st.columns([1.35, 1.0], gap="large")
        with col_chart:
            render_chart(
                build_exact_score_chart(
                    view.exact_scores,
                    view.p1_name,
                    view.p2_name,
                    show_title=False,
                ),
                key=f"{key_prefix}_exact_chart_{gender}_{p1_sk}_{p2_sk}_{best_of}",
                title=f"Exact Score Probabilities ({view.p1_name} vs {view.p2_name})",
            )
        with col_tbl:
            score_df = pl.DataFrame(
                [
                    {
                        "Score": o.score_label,
                        "Winner": o.winner,
                        "Prob %": o.prob * 100.0,
                        "Fair Odds": o.fair_odds,
                    }
                    for o in view.exact_scores
                ]
            )
            st.dataframe(
                score_df.to_pandas(),
                hide_index=True,
                width="stretch",
                height=340,
                column_config={
                    "Score": st.column_config.TextColumn("Score", width="small"),
                    "Winner": st.column_config.TextColumn("Winner", width="medium"),
                    "Prob %": st.column_config.NumberColumn(
                        "Prob %", format="%.2f%%", width="small"
                    ),
                    "Fair Odds": st.column_config.NumberColumn(
                        "Fair Odds", format="%.2f", width="small"
                    ),
                },
            )

    st.divider()
    st.markdown("#### Historical Head-to-Head")
    if view.h2h_total_matches == 0:
        st.info(
            f"{view.p1_name} and {view.p2_name} have no recorded senior singles "
            "meetings in the rated pool."
        )
    else:
        draw_part = f" · {view.h2h_draws}D" if view.h2h_draws > 0 else ""
        st.caption(
            f"**Matches:** {view.h2h_p1_wins}-{view.h2h_p2_wins}{draw_part} "
            f"({view.h2h_total_matches} total) · {view.h2h_volume_summary}"
        )
        st.dataframe(
            view.h2h_matches_df.select(
                "rating_date",
                "event_name",
                "round_code",
                "winner",
                "score",
            ).to_pandas(),
            hide_index=True,
            width="stretch",
            column_config={
                "rating_date": st.column_config.DateColumn(
                    "Date", format="DD/MM/YY", width="small"
                ),
                "event_name": st.column_config.TextColumn("Event", width="large"),
                "round_code": st.column_config.TextColumn("Round", width="small"),
                "winner": st.column_config.TextColumn("Winner", width="medium"),
                "score": st.column_config.TextColumn("Score", width="small"),
            },
        )


def render_experimental_accuracy_tab(
    *,
    gender: Literal["men", "women"],
    key_prefix: str,
    evaluate: Callable[[BestOfFilter, int], ExperimentalAccuracySummaryView | None],
) -> None:
    """Render the shared Model Accuracy vs Match Glicko-2 tab for Sets or Points."""
    c1, c2 = st.columns([1.2, 1.2], gap="medium")
    with c1:
        min_prior = st.slider(
            "Minimum prior matches (both players)",
            min_value=0,
            max_value=20,
            value=5,
            step=1,
            key=f"{key_prefix}_acc_min_prior_{gender}",
            help="Exclude warm-up matches below this prior match count",
        )
    with c2:
        fmt_label = st.segmented_control(
            "Format Scope",
            options=list(ACCURACY_FORMAT_OPTIONS.keys()),
            default="All (Bo5 & Bo7)",
            selection_mode="single",
            width="stretch",
            key=f"{key_prefix}_acc_format_{gender}",
        )
        active_fmt = (
            fmt_label if fmt_label in ACCURACY_FORMAT_OPTIONS else "All (Bo5 & Bo7)"
        )
        best_of_filter = ACCURACY_FORMAT_OPTIONS[active_fmt]

    view = evaluate(best_of_filter, min_prior)
    if view is None:
        st.info("No Bo5 or Bo7 matches meet the current warm-up threshold.")
        return

    ll_delta = view.lead_log_loss - view.match_log_loss
    brier_delta = view.lead_brier - view.match_brier
    acc_delta = view.lead_accuracy - view.match_accuracy

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    with k1:
        st.metric(
            f"Match Log-Loss ({view.short_label})",
            f"{view.lead_log_loss:.4f}",
            f"{ll_delta:+.4f} vs Match ({view.match_log_loss:.4f})",
            delta_color="inverse",
            help="Lower is better; measures probability calibration & Kelly edge.",
        )
    with k2:
        st.metric(
            f"Match Brier Score ({view.short_label})",
            f"{view.lead_brier:.4f}",
            f"{brier_delta:+.4f} vs Match ({view.match_brier:.4f})",
            delta_color="inverse",
            help="Mean squared probability error (lower is better).",
        )
    with k3:
        st.metric(
            f"Match Pick Accuracy ({view.short_label})",
            f"{view.lead_accuracy:.2f}%",
            f"{acc_delta:+.2f} pp vs Match ({view.match_accuracy:.2f}%)",
        )
    with k4:
        st.metric(
            "Evaluated Matches",
            f"{view.matches:,}",
            view.evaluated_subtitle,
            delta_color="off",
            delta_arrow="off",
        )

    st.markdown(
        '<div class="tt-callout">'
        "<b>Why Log-Loss &amp; Calibration Matter for Odds:</b> Pick accuracy only "
        "checks which side is &gt;50%, while <b>Log-Loss</b> penalizes overconfident "
        "misses and rewards sharp probabilities - directly aligning with expected "
        "bankroll growth when comparing model fair odds against bookmaker prices."
        "</div>",
        unsafe_allow_html=True,
    )

    if view.summary_rows:
        st.dataframe(
            pl.DataFrame(view.summary_rows).to_pandas(),
            hide_index=True,
            width="stretch",
            column_config={
                col_name: st.column_config.NumberColumn(format=fmt)
                for col_name, fmt in view.summary_column_formats.items()
            },
        )

    render_chart(
        view.calibration_fig,
        key=f"{key_prefix}_calibration_{gender}_{best_of_filter}_{min_prior}",
        title="Favorite Win-Probability Calibration (5% Bins)",
    )

    present_formats = [
        fmt
        for fmt in ("Best of 5", "Best of 7")
        if not view.score_dist_df.filter(pl.col("format_label") == fmt).is_empty()
    ]
    if present_formats:
        cols = st.columns(len(present_formats), gap="large")
        for col, fmt_name in zip(cols, present_formats, strict=True):
            with col:
                render_chart(
                    build_score_distribution_chart(
                        view.score_dist_df,
                        fmt_name,
                        predicted_bar_name=view.predicted_bar_name,
                        show_title=False,
                    ),
                    key=f"{key_prefix}_score_dist_{gender}_{fmt_name}_{min_prior}",
                    title=f"{fmt_name} Scoreline Distribution",
                )
