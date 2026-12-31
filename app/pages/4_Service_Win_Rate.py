"""Service Win Rate Analytics Page.

Showcases player-level Total, Serve, and Receive point win rates from
``marts.fct_player_match_point_stats`` across completed, rating-eligible senior
singles matches with point-by-point tracking (WTT commentary, German TTBL Men
``scoringUpdates``, and Japan T.League rally HTML).
"""

from __future__ import annotations

import math
from typing import Any, Literal, cast

import polars as pl
import streamlit as st
from lib.charts import render_chart
from lib.data import (
    data_files_exist,
    load_serve_receive_stats,
    load_snapshot_timestamp,
)
from lib.serve_receive import (
    COMPARISON_LABELS,
    SOURCE_FILTER_OPTIONS,
    MetricView,
    ServeReceiveChartSummary,
    SourceFilter,
    build_player_table_view,
    build_serve_receive_scatter,
    compute_global_kpis,
    enrich_serve_receive_stats,
    filter_serve_receive_rows,
)
from lib.theme import ensure_standalone_shell

ensure_standalone_shell(load_snapshot_timestamp())


@st.cache_data(show_spinner=False)
def _cached_serve_receive_table(
    raw_height: int,
    source: SourceFilter,
) -> pl.DataFrame:
    """Enrich and cache per-player serve/receive metrics for a source filter."""
    _ = raw_height
    return enrich_serve_receive_stats(load_serve_receive_stats(), source=source)


def _render_insight_card(bullets_html: list[str]) -> None:
    """Render a clean editorial insight card with structured bullet points."""
    items = "".join(f"<li>{item}</li>" for item in bullets_html)
    st.markdown(
        f'<div class="tt-insight-card"><ul>{items}</ul></div>',
        unsafe_allow_html=True,
    )


def _render_chart_caption(summary: ServeReceiveChartSummary) -> None:
    """Render a compact summary caption beneath the Serve/Receive scatter plot."""
    if summary.n_players == 0:
        return

    parts: list[str] = [
        f"**{summary.n_players:,}** players "
        f"({summary.n_attackers:,} Attackers, {summary.n_defenders:,} Defenders)"
    ]
    if summary.mean_delta_pp is not None:
        parts.append(f"Mean delta vs Total: `{summary.mean_delta_pp:+.2f} pp`")
    if summary.attacker_mean_delta_pp is not None:
        parts.append(f"Attackers: `{summary.attacker_mean_delta_pp:+.2f} pp`")
    if summary.defender_mean_delta_pp is not None:
        parts.append(f"Defenders: `{summary.defender_mean_delta_pp:+.2f} pp`")
    if summary.mean_serve_minus_receive_pp is not None:
        parts.append(
            f"Avg Serve - Receive gap: `{summary.mean_serve_minus_receive_pp:+.2f} pp`"
        )
    st.caption(" · ".join(parts))


def _table_column_config(metric_view: MetricView) -> dict[str, Any]:
    """Return clean Streamlit column formatting for the leaderboard table.

    Uses compact headers and explicit pixel widths when ``metric_view == "All"``
    so all 15 columns fit comfortably on desktop viewports without clipping.
    """
    compact = metric_view == "All"
    num_w: int | Literal["small"] = 52 if compact else "small"
    pct_w: int | Literal["small"] = 58 if compact else "small"
    return {
        "Player": st.column_config.TextColumn(
            "Player",
            width=128 if compact else "medium",
            pinned=True,
        ),
        "Org": st.column_config.TextColumn("Org", width=44 if compact else "small"),
        "Style": st.column_config.TextColumn("Style", width=66 if compact else "small"),
        "Matches": st.column_config.NumberColumn(
            "Matches",
            format="%d",
            width=56 if compact else "small",
            help="Rating-eligible senior singles matches with point-by-point logs",
        ),
        "Total Won": st.column_config.NumberColumn(
            "Tot W" if compact else "Total Won",
            format="%d",
            width=num_w,
            help="Total points won across point-tracked matches",
        ),
        "Total Lost": st.column_config.NumberColumn(
            "Tot L" if compact else "Total Lost",
            format="%d",
            width=num_w,
            help="Total points lost across point-tracked matches",
        ),
        "Total Win %": st.column_config.NumberColumn(
            "Tot %" if compact else "Total Win %",
            format="%.2f%%",
            width=pct_w,
            help="Overall point win percentage",
        ),
        "Serve Won": st.column_config.NumberColumn(
            "Srv W" if compact else "Serve Won",
            format="%d",
            width=num_w,
            help="Points won while serving",
        ),
        "Serve Lost": st.column_config.NumberColumn(
            "Srv L" if compact else "Serve Lost",
            format="%d",
            width=num_w,
            help="Points lost while serving",
        ),
        "Serve Win %": st.column_config.NumberColumn(
            "Srv %" if compact else "Serve Win %",
            format="%.2f%%",
            width=pct_w,
            help="Point win percentage when serving",
        ),
        "Serve Delta": st.column_config.NumberColumn(
            "Srv Δ" if compact else "Serve Delta (pp)",
            format="%+.2f pp",
            width=64 if compact else "small",
            help=(
                "Serve Win % minus the player's Total Point Win % "
                "(positive = stronger on serve than overall average)."
            ),
        ),
        "Receive Won": st.column_config.NumberColumn(
            "Rcv W" if compact else "Receive Won",
            format="%d",
            width=num_w,
            help="Points won while receiving",
        ),
        "Receive Lost": st.column_config.NumberColumn(
            "Rcv L" if compact else "Receive Lost",
            format="%d",
            width=num_w,
            help="Points lost while receiving",
        ),
        "Receive Win %": st.column_config.NumberColumn(
            "Rcv %" if compact else "Receive Win %",
            format="%.2f%%",
            width=pct_w,
            help="Point win percentage when receiving",
        ),
        "Receive Delta": st.column_config.NumberColumn(
            "Rcv Δ" if compact else "Receive Delta (pp)",
            format="%+.2f pp",
            width=64 if compact else "small",
            help=(
                "Receive Win % minus the player's Total Point Win % "
                "(shows relative receive advantage or disadvantage)."
            ),
        ),
    }


# ---------------------------------------------------------------------------
# Page Header & Scope Note
# ---------------------------------------------------------------------------
st.title("Service Win Rate")
st.caption(
    "Point-by-point serve and receive tracking combines WTT match commentary, "
    "German TTBL Men scoring updates, and Japan T.League rally logs across "
    "rating-eligible played senior singles matches (Best of 5 and Best of 7 "
    "combined). German 1. Bundesliga Damen does not publish point-level logs."
)

if not data_files_exist():
    st.error(
        "Parquet snapshots were not found in `app/data/`. "
        "Run `make app-refresh` (or `uv run tt-app-export`) with PostgreSQL running, "
        "then refresh this page."
    )
    st.stop()

source_filter: SourceFilter = (
    st.segmented_control(
        "Source",
        options=list(SOURCE_FILTER_OPTIONS),
        default="All",
        key="sr_source_filter",
        help="Filter point-level serve/receive stats by competition source.",
    )
    or "All"
)

if source_filter in ("All", "T.League"):
    st.caption(
        "T.League rule note: Regular Season matches play 10-10 sudden death "
        "(11-10 wins) and Game 5 starts at 6-6; Victory Matches (best of 1) "
        "and Tie 400 handicap matches are excluded."
    )

raw_sr_df = load_serve_receive_stats()
all_sr_df = _cached_serve_receive_table(raw_sr_df.height, "All")
sr_df = (
    all_sr_df
    if source_filter == "All"
    else _cached_serve_receive_table(raw_sr_df.height, source_filter)
)
kpis = compute_global_kpis(sr_df)

# ---------------------------------------------------------------------------
# Global KPIs & Summary Box
# ---------------------------------------------------------------------------
g1, g2, g3 = st.columns(3)
g1.metric(
    "Global Serve Win %",
    (
        f"{kpis.global_serve_win_pct:.2f}%"
        if kpis.global_serve_win_pct is not None
        else "N/A"
    ),
    help=f"Across {kpis.total_points:,} points in {kpis.total_matches:,} matches",
)
g2.metric(
    "Men's Global Serve Win %",
    f"{kpis.mens_serve_win_pct:.2f}%" if kpis.mens_serve_win_pct is not None else "N/A",
    help=f"{kpis.mens_points:,} points across {kpis.mens_matches:,} men's matches",
)
g3.metric(
    "Women's Global Serve Win %",
    (
        f"{kpis.womens_serve_win_pct:.2f}%"
        if kpis.womens_serve_win_pct is not None
        else "N/A"
    ),
    help=(
        f"{kpis.womens_points:,} points across {kpis.womens_matches:,} women's matches"
    ),
)

k4, k5, k6 = st.columns(3)
k4.metric(
    "Global Receive Win %",
    (
        f"{kpis.global_receive_win_pct:.2f}%"
        if kpis.global_receive_win_pct is not None
        else "N/A"
    ),
)
k5.metric("Detailed Match Logs", f"{kpis.total_matches:,}")
k6.metric("Points Analyzed", f"{kpis.total_points:,}")

st.markdown(
    """
    <div class="tt-summary-box">
        <strong>How to read this page:</strong>
        <ul>
            <li>
                <strong>Total / Serve / Receive Win % &amp; Delta:</strong> Each
                player's points won, lost, and win percentage overall, when
                serving, and when receiving. <strong>Serve Delta</strong>
                (<code>Serve Win % &minus; Total Win %</code>) and
                <strong>Receive Delta</strong>
                (<code>Receive Win % &minus; Total Win %</code>) highlight who
                gains or loses the most on serve vs receive. Use
                <strong>Metric View</strong> below to switch between
                <em>All</em>, <em>Total</em>, <em>Serve</em>, or <em>Receive</em>
                columns (ideal on narrower screens).
            </li>
            <li>
                <strong>Server advantage:</strong> Because every point has one
                server and one receiver, tour-wide
                <strong>Serve Win % + Receive Win % = 100%</strong>. Holding a
                ~53.4% serve win rate gives servers roughly a <strong>+6.9 pp</strong>
                edge over receiving.
            </li>
            <li>
                <strong>Best of 5 &amp; Best of 7 combined:</strong> Winning a
                single point on serve or receive works the same in both match
                formats, so Bo5 and Bo7 matches are pooled together.
            </li>
        </ul>
        <a href="#serve-receive-addendum">
            Jump to Methodology &amp; Data Notes &darr;
        </a>
    </div>
    """,
    unsafe_allow_html=True,
)

st.divider()

# ---------------------------------------------------------------------------
# Section 1 (Primary): Scrollable & Sortable Player Leaderboard
# ---------------------------------------------------------------------------
st.subheader("1. Player Service & Receive Leaderboard")

available_styles = sorted(all_sr_df["Style"].unique().to_list())
available_grips = sorted(all_sr_df["Grip"].unique().to_list())
available_hands = sorted(all_sr_df["Hand"].unique().to_list())

f1, f2 = st.columns(2)
with f1:
    table_gender = (
        st.segmented_control(
            "Gender",
            options=["All", "Men", "Women"],
            default="All",
            key="sr_table_gender",
        )
        or "All"
    )
with f2:
    metric_view_raw = (
        st.segmented_control(
            "Metric View",
            options=["All", "Total", "Serve", "Receive"],
            default="All",
            key="sr_table_view",
            help="Switch visible stat columns and default sort column.",
        )
        or "All"
    )
    metric_view = cast(MetricView, metric_view_raw)

c_min, c_search = st.columns([1.4, 1.2], vertical_alignment="bottom")
with c_min:
    table_min_matches = st.slider(
        "Minimum matches (with point-by-point logs)",
        min_value=0,
        max_value=100,
        value=10,
        step=5,
        key="sr_table_min_matches",
    )
with c_search:
    search_query = st.text_input(
        "Search player",
        value="",
        placeholder="Filter by player name (e.g. HARIMOTO)...",
        key="sr_table_search",
    )

with st.expander(
    "Player Profile Filters (Style, Grip, Hand)",
    expanded=False,
):
    pf1, pf2, pf3 = st.columns(3)
    with pf1:
        selected_styles = st.multiselect(
            "Playing Style",
            options=available_styles,
            default=available_styles,
            key="sr_styles",
        )
    with pf2:
        selected_grips = st.multiselect(
            "Grip",
            options=available_grips,
            default=available_grips,
            key="sr_grips",
        )
    with pf3:
        selected_hands = st.multiselect(
            "Playing Hand",
            options=available_hands,
            default=available_hands,
            key="sr_hands",
        )

filtered_table_source = filter_serve_receive_rows(
    sr_df,
    gender=table_gender,
    min_matches=table_min_matches,
    search_query=search_query,
    styles=selected_styles,
    grips=selected_grips,
    hands=selected_hands,
)
table_view_df = build_player_table_view(
    filtered_table_source,
    metric_view=metric_view,
)

sort_col_label = (
    "Serve Win %" if metric_view in ("All", "Serve") else f"{metric_view} Win %"
)
st.caption(
    f"Showing **{table_view_df.height:,}** players with at least "
    f"**{table_min_matches}** detailed match logs "
    f"(sorted by **{sort_col_label}**; "
    "click any column header, such as **Serve Delta** or **Receive Delta**, "
    "to re-sort)."
)

if table_view_df.is_empty():
    st.info("No players match the current filter and search criteria.")
else:
    st.dataframe(
        table_view_df.to_pandas(),
        key=f"sr_leaderboard_{metric_view}",
        width="stretch",
        hide_index=True,
        height=520,
        column_config=_table_column_config(metric_view),
    )

st.divider()

# ---------------------------------------------------------------------------
# Section 2 (Secondary): Serve / Receive vs Total Point % Chart
# ---------------------------------------------------------------------------
st.subheader("2. Serve & Receive vs Total Point Win %")


def _mean_col(df: pl.DataFrame, col: str) -> float | None:
    if df.is_empty():
        return None
    val = df[col].mean()
    if isinstance(val, int | float) and math.isfinite(val):
        return float(val)
    return None


_sr_10 = sr_df.filter(pl.col("Matches") >= 10)
_insight_bullets: list[str] = [
    (
        "<strong>Dashed grey parity line (<code>y = x</code>):</strong> "
        "Shows where players would sit if serving gave no advantage "
        "(Serve Win % = Receive Win % = Total Point %)."
    )
]
if kpis.global_serve_win_pct is not None and kpis.global_receive_win_pct is not None:
    _gender_parts: list[str] = []
    if kpis.mens_serve_win_pct is not None:
        _gender_parts.append(f"Men: <code>{kpis.mens_serve_win_pct:.2f}%</code>")
    if kpis.womens_serve_win_pct is not None:
        _gender_parts.append(f"Women: <code>{kpis.womens_serve_win_pct:.2f}%</code>")
    _gender_clause = f" ({', '.join(_gender_parts)})" if _gender_parts else ""

    _adv_parts: list[str] = [
        (
            "<strong>Clear server advantage:</strong> In this slice, servers win "
            f"<strong>{kpis.global_serve_win_pct:.2f}%</strong> of points vs. "
            f"<strong>{kpis.global_receive_win_pct:.2f}%</strong> on receive"
            f"{_gender_clause}."
        )
    ]

    _s_delta = _mean_col(_sr_10, "Serve - Total (pp)")
    _r_delta = _mean_col(_sr_10, "Receive - Total (pp)")
    _gap_all = _mean_col(_sr_10, "Serve - Receive (pp)")
    if _s_delta is not None and _r_delta is not None and _gap_all is not None:
        _gap_men = _mean_col(
            _sr_10.filter(pl.col("Gender") == "Men"), "Serve - Receive (pp)"
        )
        _gap_women = _mean_col(
            _sr_10.filter(pl.col("Gender") == "Women"), "Serve - Receive (pp)"
        )
        _gap_gender_parts: list[str] = []
        if _gap_men is not None:
            _gap_gender_parts.append(f"<code>{_gap_men:+.2f} pp</code> for Men")
        if _gap_women is not None:
            _gap_gender_parts.append(f"<code>{_gap_women:+.2f} pp</code> for Women")
        _gap_gender_clause = (
            f" ({' vs. '.join(_gap_gender_parts)})" if _gap_gender_parts else ""
        )
        _adv_parts.append(
            "Among players with 10+ tracked matches, <strong>Serve Win %</strong> "
            f"averages <code>{_s_delta:+.2f} pp</code> above Total Point % while "
            f"<strong>Receive Win %</strong> sits <code>{_r_delta:+.2f} pp</code> "
            f"below, a <strong>{_gap_all:+.2f} pp</strong> serve-over-receive gap"
            f"{_gap_gender_clause}."
        )

    _gap_def = _mean_col(
        _sr_10.filter(pl.col("Style") == "Defender"), "Serve - Receive (pp)"
    )
    _gap_att = _mean_col(
        _sr_10.filter(pl.col("Style") == "Attacker"), "Serve - Receive (pp)"
    )
    if _gap_def is not None and _gap_att is not None:
        _adv_parts.append(
            "<strong>Defenders</strong> have a tighter split "
            f"(<code>{_gap_def:+.2f} pp</code>) than <strong>Attackers</strong> "
            f"(<code>{_gap_att:+.2f} pp</code>)."
        )
    _insight_bullets.append(" ".join(_adv_parts))

_insight_bullets.append(
    "<strong>Why:</strong> Serving lets a player dictate spin, "
    "placement, and length to set up an aggressive third-ball attack, "
    "especially in the men's game. Defenders rely less on quick "
    "third-ball winners and neutralize opponents' serves more steadily, "
    "narrowing the gap between their serve and receive rates."
)
_render_insight_card(_insight_bullets)

c_gender, c_comp = st.columns(2)
with c_gender:
    chart_gender = (
        st.segmented_control(
            "Gender",
            options=["All", "Men", "Women"],
            default="All",
            key="sr_chart_gender",
        )
        or "All"
    )
with c_comp:
    comp_label = (
        st.segmented_control(
            "Comparison",
            options=list(COMPARISON_LABELS.keys()),
            default="Serve % vs Total %",
            key="sr_chart_comparison",
        )
        or "Serve % vs Total %"
    )
    comparison = COMPARISON_LABELS[comp_label]

c_chart_min, c_chart_hl = st.columns([1.4, 1.2], vertical_alignment="bottom")
with c_chart_min:
    chart_min_matches = st.slider(
        "Minimum matches (with point-by-point logs)",
        min_value=0,
        max_value=100,
        value=10,
        step=5,
        key="sr_chart_min_matches",
    )

filtered_chart_df = filter_serve_receive_rows(
    sr_df,
    gender=chart_gender,
    min_matches=chart_min_matches,
    styles=selected_styles,
    grips=selected_grips,
    hands=selected_hands,
)

chart_player_names = sorted(filtered_chart_df["Player"].unique().to_list())
with c_chart_hl:
    sr_highlight_choice = st.selectbox(
        "Highlight a player on scatter plot",
        options=["None", *chart_player_names],
        index=0,
        key="sr_chart_highlight_player",
        help="Spot any visible player as a red star on the scatter plot.",
    )
sr_highlight_player: str | None = (
    None if sr_highlight_choice == "None" else sr_highlight_choice
)

chart_title = (
    "Serve Win % vs Total Point Win %"
    if comparison == "serve_vs_total"
    else "Receive Win % vs Total Point Win %"
)
fig, chart_summary = build_serve_receive_scatter(
    filtered_chart_df,
    comparison=comparison,
    title=chart_title,
    gender_label=chart_gender,
    highlight_player=sr_highlight_player,
    show_title=False,
)
sr_scope_parts = [f"n = {chart_summary.n_players:,} players", "Bo5 + Bo7 combined"]
if source_filter != "All":
    sr_scope_parts.append(source_filter)
if chart_gender != "All":
    sr_scope_parts.append(chart_gender)
render_chart(
    fig,
    key="sr_scatter_chart",
    title=chart_title,
    subtitle=" · ".join(sr_scope_parts),
)
_render_chart_caption(chart_summary)

st.divider()

# ---------------------------------------------------------------------------
# Bottom Methodology Addendum
# ---------------------------------------------------------------------------
st.markdown('<div id="serve-receive-addendum"></div>', unsafe_allow_html=True)
st.subheader("Methodology & Data Notes")

with st.expander(
    "Multi-source parsing, server inference, and scope rules",
    expanded=False,
):
    st.markdown(
        "Point-level serve and receive totals are built in PostgreSQL/dbt in "
        "the unified mart `marts.fct_player_match_point_stats` (rating-eligible "
        "played senior singles only; excluding walkovers, injuries, retirements, "
        "defaults, T.League Victory Matches, and Tie 400 handicap matches):"
    )
    st.markdown(
        "1. **WTT commentary (`marts_wtt.fct_match_commentary`):**\n"
        "   - Parses `PT` (point won, with the score) and `SSR` (service "
        "change).\n"
        "   - The log only decides who served first in the match. The rules of "
        "serving give the server of every point after that, as the log is often "
        "late at the start of a game.\n"
        "   - Points that the umpire took back are found by the score of the "
        "next points.\n"
        "2. **German TTBL Men (`marts_ttbl.fct_scoring_updates`):**\n"
        "   - Uses `Point` and `DecrementPoint` events, rolling back decremented "
        "scores and deduplicating tablet retransmissions on "
        "`(match_sk, set_number, home_points, away_points)`.\n"
        "   - Infers point winner from score increments first (handling "
        "pre-match substitutions cleanly) and derives server from "
        "`is_ace_point` / `is_server_error_point` with `EventSetStart` "
        "2-serve rotation fallback.\n"
        "3. **Japan T.League (`staging_tleague.stg_tleague__rallies`):**\n"
        "   - Unpacks rally-level points parsed from `table.game-data-table` "
        '`class="serve"` HTML cells.\n'
        "   - Preserves `has_6_6_decider` and `has_sudden_death_11_10` flags "
        "explicitly in the warehouse so league rule differences stay visible.\n"
        "4. **Why Best of 5 and Best of 7 are pooled:** Unlike match win "
        "probabilities, a player's per-point win rate on serve or receive has "
        "the same baseline in Bo5 and Bo7 matches."
    )
