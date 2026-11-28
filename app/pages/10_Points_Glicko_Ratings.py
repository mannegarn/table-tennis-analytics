"""Points Glicko-2 Ratings, Binomial Fair-Odds Predictor & Accuracy Page.

Experimental ratings built from fractional point shares
(points_won / total_points), chained through the 11-point win-by-2 set model
and Best-of-5 / Best-of-7 binomial match & exact-score projections, with
calibration benchmarks against Match Glicko-2.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

import polars as pl
import streamlit as st
from lib.charts import render_chart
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
from lib.points_glicko import (
    PointAccuracyEvaluationResult,
    build_point_calibration_chart,
    build_point_glicko_leaderboard,
    build_point_matchup_prediction,
    evaluate_point_vs_match_accuracy,
)
from lib.sets_glicko import (
    BestOfFilter,
    BestOfFormat,
    build_exact_score_chart,
    build_score_distribution_chart,
)
from lib.theme import ensure_standalone_shell

ensure_standalone_shell(load_snapshot_timestamp())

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
    gender: Literal["men", "women"],
    best_of_filter: BestOfFilter,
    min_prior_matches: int,
) -> PointAccuracyEvaluationResult:
    """Compute and cache out-of-sample Points vs Match Glicko-2 accuracy metrics."""
    _ = (point_ratings_height, match_ratings_height, matches_height)
    return evaluate_point_vs_match_accuracy(
        load_glicko_point_ratings(),
        load_glicko_match_ratings(),
        load_senior_matches(),
        gender=gender,
        best_of_filter=best_of_filter,
        min_prior_matches=min_prior_matches,
    )


def _table_column_config(
    *,
    show_rating_stats: bool,
    show_record: bool,
    show_profile: bool,
) -> tuple[list[str], dict[str, Any]]:
    """Return ordered column list and Streamlit formatting for Points leaderboard."""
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
            "Point Rating",
            format="%.1f",
            width="small",
            help="Current fractional point-share Glicko-2 rating",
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
                    help="Point rating change over the 90 days ending at anchor date",
                ),
                "peak_display": st.column_config.TextColumn(
                    "Peak (DD/MM/YY)",
                    width="medium",
                    help="Career peak Point Glicko-2 rating and date achieved",
                ),
                "avg_rating": st.column_config.NumberColumn(
                    "Avg",
                    format="%.1f",
                    width="small",
                    help="Career average post-match Point Glicko-2 rating",
                ),
                "last_match_date": st.column_config.DateColumn(
                    "Last Match",
                    format="DD/MM/YY",
                    width="small",
                ),
            }
        )

    if show_record:
        columns.extend(["matches", "points_won", "points_lost", "point_win_pct"])
        config.update(
            {
                "matches": st.column_config.NumberColumn(
                    "Matches",
                    format="%d",
                    width="small",
                ),
                "points_won": st.column_config.NumberColumn(
                    "Pts W",
                    format="%d",
                    width="small",
                ),
                "points_lost": st.column_config.NumberColumn(
                    "Pts L",
                    format="%d",
                    width="small",
                ),
                "point_win_pct": st.column_config.NumberColumn(
                    "Point %",
                    format="%.1f%%",
                    width="small",
                ),
            }
        )

    if show_profile:
        columns.extend(
            ["continent", "country_name", "org", "age", "hand", "grip", "style"]
        )
        config.update(
            {
                "continent": st.column_config.TextColumn("Continent", width="small"),
                "country_name": st.column_config.TextColumn("Country", width="medium"),
                "org": st.column_config.TextColumn("Org", width="small"),
                "age": st.column_config.NumberColumn("Age", format="%d", width="small"),
                "hand": st.column_config.TextColumn("Hand", width="small"),
                "grip": st.column_config.TextColumn("Grip", width="small"),
                "style": st.column_config.TextColumn("Style", width="small"),
            }
        )

    return columns, config


def _render_leaderboard_tab(
    *,
    point_ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    gender: Literal["men", "women"],
) -> None:
    pool_ratings = point_ratings.filter(pl.col("gender_category") == gender)
    event_options = _cached_event_options(point_ratings.height, events.height, gender)

    ctrl1, ctrl2, ctrl3 = st.columns([1.15, 1.35, 1.3], gap="medium")
    with ctrl1:
        min_matches = st.slider(
            "Minimum rated matches",
            min_value=1,
            max_value=50,
            value=5,
            step=1,
            key="points_glicko_min_matches",
        )
    with ctrl2:
        search_query = st.text_input(
            "Search player",
            placeholder="e.g. Wang Chuqin, Lebrun, Sun Yingsha...",
            key="points_glicko_search_player",
        )
    with ctrl3:
        selected_idx = st.selectbox(
            "As-of tournament",
            options=list(range(len(event_options))),
            format_func=lambda idx: event_options[idx][0],
            index=0,
            key=f"points_glicko_as_of_event_{gender}",
            help="Pick a tournament to view historical Point ratings as of that event",
        )
        as_of_date: date | None = event_options[selected_idx][1]

    base_lb = _cached_point_leaderboard(
        point_ratings.height,
        players.height,
        gender,
        as_of_date,
        min_matches,
    )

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
                "Continent", continent_opts, key=f"points_glicko_continent_{gender}"
            )
        with f1:
            sel_orgs = st.multiselect(
                "Org", org_opts, key=f"points_glicko_org_{gender}"
            )
        with f2:
            sel_styles = st.multiselect(
                "Style", style_opts, key=f"points_glicko_style_{gender}"
            )
        with f3:
            sel_hands = st.multiselect(
                "Hand", hand_opts, key=f"points_glicko_hand_{gender}"
            )
        with f4:
            sel_grips = st.multiselect(
                "Grip", grip_opts, key=f"points_glicko_grip_{gender}"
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
            )
        else:
            st.metric("#1 Ranked (Shown)", "—")
    with k2:
        st.metric(
            "Players Shown",
            f"{filtered_lb.height:,}",
            f"of {base_lb.height:,} with {min_matches}+ matches",
        )
    with k3:
        median_raw = (
            filtered_lb["rating"].median() if not filtered_lb.is_empty() else None
        )
        median_val = (
            f"{float(median_raw):.1f}" if isinstance(median_raw, (int, float)) else "—"
        )
        st.metric("Median Point Rating", median_val)
    with k4:
        st.metric("Rated Matches in Pool", f"{scoped_matches.height:,}")

    st.markdown("<div style='height: 0.5rem;'></div>", unsafe_allow_html=True)

    t1, t2, t3 = st.columns(3, gap="medium")
    with t1:
        show_rating_stats = st.toggle(
            "Rating stats (90d Δ, Peak, Avg)",
            value=True,
            key="points_glicko_show_rating_stats",
        )
    with t2:
        show_record = st.toggle(
            "Point record (Matches, Pts W, Pts L, Point %)",
            value=True,
            key="points_glicko_show_record",
        )
    with t3:
        show_profile = st.toggle(
            "Full player info (Continent, Org, Age, Style, Hand, Grip)",
            value=False,
            key="points_glicko_show_profile",
        )

    if filtered_lb.is_empty():
        st.info("No players match the current filters.")
    else:
        cols, col_config = _table_column_config(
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


def _format_odds(odds: float | None) -> str:
    return f"{odds:.2f}" if odds is not None else "—"


def _format_pct(prob: float | None) -> str:
    return f"{prob * 100.0:.1f}%" if prob is not None else "—"


def _render_predictor_tab(
    *,
    point_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    gender: Literal["men", "women"],
) -> None:
    pool_lb = _cached_point_leaderboard(
        point_ratings.height,
        players.height,
        gender,
        None,
        1,
    )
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
            key=f"points_pred_p1_{gender}",
        )
    with c_p2:
        p2_sk = st.selectbox(
            "Player 2",
            options=options,
            index=min(1, len(options) - 1),
            format_func=lambda sk: labels[sk],
            key=f"points_pred_p2_{gender}",
        )
    with c_fmt:
        fmt_choice = st.segmented_control(
            "Match Format",
            options=list(FORMAT_OPTIONS.keys()),
            default="Best of 5",
            selection_mode="single",
            width="stretch",
            key=f"points_pred_format_{gender}",
        )
        active_fmt_label = fmt_choice if fmt_choice in FORMAT_OPTIONS else "Best of 5"
        best_of = FORMAT_OPTIONS[active_fmt_label]

    if p1_sk == p2_sk:
        st.warning("Select two different players to compare matchup odds.")
        return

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

    st.markdown(f"#### {pred.p1_name} vs. {pred.p2_name} ({active_fmt_label})")

    m1, m2, m3, m4 = st.columns(4, gap="medium")
    with m1:
        p1_sub = (
            f"Pt Rating {pred.p1_point_rating:.1f} | "
            f"Set {_format_pct(pred.p1_set_win_prob)}"
            if pred.p1_point_rating is not None
            else None
        )
        st.metric(
            f"{pred.p1_name} Point Win %",
            _format_pct(pred.p1_point_win_prob),
            p1_sub,
        )
    with m2:
        st.metric(
            f"{pred.p1_name} {active_fmt_label} %",
            _format_pct(pred.p1_match_win_prob),
            f"Fair Odds {_format_odds(pred.p1_fair_odds)}",
        )
    with m3:
        st.metric(
            f"{pred.p2_name} {active_fmt_label} %",
            _format_pct(pred.p2_match_win_prob),
            f"Fair Odds {_format_odds(pred.p2_fair_odds)}",
        )
    with m4:
        p2_sub = (
            f"Pt Rating {pred.p2_point_rating:.1f} | "
            f"Set {_format_pct(pred.p2_set_win_prob)}"
            if pred.p2_point_rating is not None
            else None
        )
        st.metric(
            f"{pred.p2_name} Point Win %",
            _format_pct(pred.p2_point_win_prob),
            p2_sub,
        )

    st.caption(
        f"**Match Glicko-2 Comparison (format-agnostic):** "
        f"{pred.p1_name} `{_format_pct(pred.match_glicko_p1_win_prob)}` "
        f"(Fair Odds `{_format_odds(pred.match_glicko_p1_fair_odds)}`) vs. "
        f"{pred.p2_name} `{_format_pct(pred.match_glicko_p2_win_prob)}` "
        f"(Fair Odds `{_format_odds(pred.match_glicko_p2_fair_odds)}`) · "
        f"Bo5 Points Binomial: `{_format_pct(pred.p1_match_win_prob_bo5)}` | "
        f"Bo7 Points Binomial: `{_format_pct(pred.p1_match_win_prob_bo7)}`"
    )

    if pred.exact_scores:
        col_chart, col_tbl = st.columns([1.35, 1.0], gap="large")
        with col_chart:
            render_chart(
                build_exact_score_chart(
                    pred.exact_scores,
                    pred.p1_name,
                    pred.p2_name,
                    show_title=False,
                ),
                key=f"points_exact_chart_{gender}_{p1_sk}_{p2_sk}_{best_of}",
                title=f"Exact Score Probabilities ({pred.p1_name} vs {pred.p2_name})",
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
                    for o in pred.exact_scores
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
    if pred.h2h_total_matches == 0:
        st.info(
            f"{pred.p1_name} and {pred.p2_name} have no recorded senior singles "
            "meetings in the rated pool."
        )
    else:
        draw_part = f" · {pred.h2h_draws}D" if pred.h2h_draws > 0 else ""
        st.caption(
            f"**Matches:** {pred.h2h_p1_wins}-{pred.h2h_p2_wins}{draw_part} "
            f"({pred.h2h_total_matches} total) · "
            f"**Points:** {pred.h2h_p1_points:,}-{pred.h2h_p2_points:,}"
        )
        st.dataframe(
            pred.h2h_matches_df.select(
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


def _render_accuracy_tab(
    *,
    point_ratings: pl.DataFrame,
    match_ratings: pl.DataFrame,
    matches: pl.DataFrame,
    gender: Literal["men", "women"],
) -> None:
    c1, c2 = st.columns([1.2, 1.2], gap="medium")
    with c1:
        min_prior = st.slider(
            "Minimum prior matches (both players)",
            min_value=0,
            max_value=20,
            value=5,
            step=1,
            key=f"points_acc_min_prior_{gender}",
            help="Exclude warm-up matches below this prior match count",
        )
    with c2:
        fmt_label = st.segmented_control(
            "Format Scope",
            options=list(ACCURACY_FORMAT_OPTIONS.keys()),
            default="All (Bo5 & Bo7)",
            selection_mode="single",
            width="stretch",
            key=f"points_acc_format_{gender}",
        )
        active_fmt = (
            fmt_label if fmt_label in ACCURACY_FORMAT_OPTIONS else "All (Bo5 & Bo7)"
        )
        best_of_filter = ACCURACY_FORMAT_OPTIONS[active_fmt]

    res = _cached_accuracy_eval(
        point_ratings.height,
        match_ratings.height,
        matches.height,
        gender,
        best_of_filter,
        min_prior,
    )

    if res.overall is None:
        st.info("No Bo5 or Bo7 matches meet the current warm-up threshold.")
        return

    ov = res.overall
    ll_delta = ov.point_match_log_loss - ov.match_glicko_log_loss
    brier_delta = ov.point_match_brier - ov.match_glicko_brier
    acc_delta = ov.point_match_accuracy - ov.match_glicko_accuracy

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    with k1:
        st.metric(
            "Match Log-Loss (Points)",
            f"{ov.point_match_log_loss:.4f}",
            f"{ll_delta:+.4f} vs Match ({ov.match_glicko_log_loss:.4f})",
            delta_color="inverse",
            help="Lower is better; measures probability calibration & Kelly edge.",
        )
    with k2:
        st.metric(
            "Match Brier Score (Points)",
            f"{ov.point_match_brier:.4f}",
            f"{brier_delta:+.4f} vs Match ({ov.match_glicko_brier:.4f})",
            delta_color="inverse",
            help="Mean squared probability error (lower is better).",
        )
    with k3:
        st.metric(
            "Match Pick Accuracy (Points)",
            f"{ov.point_match_accuracy:.2f}%",
            f"{acc_delta:+.2f} pp vs Match ({ov.match_glicko_accuracy:.2f}%)",
        )
    with k4:
        st.metric(
            "Evaluated Matches",
            f"{ov.matches:,}",
            f"Pt LL: {ov.point_log_loss:.4f} | Score LL: {ov.exact_score_log_loss:.4f}",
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

    if res.by_format:
        summary_rows = [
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
        st.dataframe(
            pl.DataFrame(summary_rows).to_pandas(),
            hide_index=True,
            width="stretch",
            column_config={
                "Matches": st.column_config.NumberColumn(format="%d"),
                "Points Log-Loss": st.column_config.NumberColumn(format="%.4f"),
                "Match Log-Loss": st.column_config.NumberColumn(format="%.4f"),
                "Points Brier": st.column_config.NumberColumn(format="%.4f"),
                "Match Brier": st.column_config.NumberColumn(format="%.4f"),
                "Points Pick %": st.column_config.NumberColumn(format="%.2f%%"),
                "Match Pick %": st.column_config.NumberColumn(format="%.2f%%"),
                "Per-Point LL": st.column_config.NumberColumn(format="%.4f"),
                "Per-Set LL": st.column_config.NumberColumn(format="%.4f"),
                "Exact Score LL": st.column_config.NumberColumn(format="%.4f"),
            },
        )

    render_chart(
        build_point_calibration_chart(res.calibration_df, show_title=False),
        key=f"points_calibration_{gender}_{best_of_filter}_{min_prior}",
        title="Favorite Win-Probability Calibration (5% Bins)",
    )

    present_formats = [
        fmt
        for fmt in ("Best of 5", "Best of 7")
        if not res.score_dist_df.filter(pl.col("format_label") == fmt).is_empty()
    ]
    if present_formats:
        cols = st.columns(len(present_formats), gap="large")
        for col, fmt_name in zip(cols, present_formats, strict=True):
            with col:
                render_chart(
                    build_score_distribution_chart(
                        res.score_dist_df,
                        fmt_name,
                        predicted_label="Points Binomial Predicted",
                        show_title=False,
                    ),
                    key=f"points_score_dist_{gender}_{fmt_name}_{min_prior}",
                    title=f"{fmt_name} Scoreline Distribution",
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

    pool_choice = st.segmented_control(
        "Category",
        options=list(POOL_LABELS.keys()),
        default="Men's Singles",
        selection_mode="single",
        label_visibility="collapsed",
        width="stretch",
        key="points_glicko_pool_choice",
    )
    active_label = pool_choice if pool_choice in POOL_LABELS else "Men's Singles"
    gender = POOL_LABELS[active_label]

    tab_lb, tab_pred, tab_acc = st.tabs(
        [
            "Leaderboard",
            "Matchup & Fair Odds Predictor",
            "Model Accuracy vs Match Glicko-2",
        ]
    )

    with tab_lb:
        _render_leaderboard_tab(
            point_ratings=point_ratings,
            players=players,
            events=events,
            gender=gender,
        )

    with tab_pred:
        _render_predictor_tab(
            point_ratings=point_ratings,
            match_ratings=match_ratings,
            players=players,
            events=events,
            matches=matches,
            gender=gender,
        )

    with tab_acc:
        _render_accuracy_tab(
            point_ratings=point_ratings,
            match_ratings=match_ratings,
            matches=matches,
            gender=gender,
        )

    st.markdown("<div style='height: 1.5rem;'></div>", unsafe_allow_html=True)
    st.divider()

    with st.expander("Methodology & Rating Rules", expanded=False):
        st.markdown(
            "- **Fractional Point-Share Scoring:** Each rating-eligible match updates "
            "Glicko-2 once per player (`score = points_won / (points_won + points_lost)"
            "`). Because even elite pros typically win ~55-62% of individual rallies, "
            "point ratings sit on a tighter band (~1350-1650) than match ratings.\n"
            "- **Same Pool & Parameters as Match & Sets Glicko-2:** Starts at `1500.0` "
            "(RD `350.0`, volatility `0.06`, `τ = 0.5`, zero inactivity RD decay), "
            "with Men's and Women's Singles rated in separate pools.\n"
            "- **Point -> Set -> Match Binomial Chain:** Pre-match expected score "
            "`p_point` estimates single-rally win probability, which converts via the "
            "exact 11-point win-by-2 (with deuce) set formula into `p_set`, and then "
            "into Best-of-5 (`k = 3`) / Best-of-7 (`k = 4`) match win and exact-score "
            "probabilities with zero-vig fair decimal odds `1 / P`."
        )


_render_page()
