"""Win Rates Against... Analytics Page.

Compares player match win rates against specific opponent profiles
(left-handers, penholders, choppers, and Chinese players) against their
disjoint counterpart baselines (right-handers, shakehand, attackers, and
non-Chinese players), keeping overall win rate at the end for reference.
"""

from __future__ import annotations

from typing import Any, Literal

import polars as pl
import streamlit as st
from lib.data import (
    data_files_exist,
    load_players,
    load_senior_matches,
    load_snapshot_timestamp,
)
from lib.glicko_ui import render_pool_selector
from lib.theme import ensure_standalone_shell
from lib.win_rates_against import (
    MATCH_FORMAT_OPTIONS,
    MATCH_FORMAT_TO_BEST_OF,
    OPPONENT_GROUP_SPECS,
    OPPONENT_LABEL_TO_KEY,
    OPPONENT_SPECS_BY_KEY,
    MatchFormatFilter,
    OpponentGroup,
    OpponentGroupSpec,
    available_profile_options,
    build_win_rates_against_table,
    compute_matchup_kpis,
    filter_win_rates_against_rows,
)

ensure_standalone_shell(load_snapshot_timestamp())


@st.cache_data(show_spinner=False)
def _cached_matchup_table(
    matches_height: int,
    players_height: int,
    gender: Literal["men", "women"],
    opponent_group: OpponentGroup,
    best_of: int | None,
) -> pl.DataFrame:
    """Build and cache per-player matchup win rates for one pool and group."""
    _ = (matches_height, players_height)
    return build_win_rates_against_table(
        load_senior_matches(),
        load_players(),
        gender=gender,
        opponent_group=opponent_group,
        best_of=best_of,
    )


@st.cache_data(show_spinner=False)
def _cached_profile_options(
    players_height: int,
) -> tuple[list[str], list[str], list[str]]:
    """Return cached Style, Grip, and Hand filter options."""
    _ = players_height
    return available_profile_options(load_players())


def _table_column_config(
    spec: OpponentGroupSpec,
    *,
    show_profile: bool,
) -> tuple[list[str], dict[str, Any]]:
    """Return visible columns and Streamlit column configuration for the table."""
    columns: list[str] = [
        "rank",
        "flag_url",
        "player_name",
        "vs_matches",
        "vs_wins",
        "vs_losses",
        "vs_win_pct",
        "baseline_win_pct",
        "diff_pp",
        "overall_win_pct",
        "overall_matches",
    ]
    config: dict[str, Any] = {
        "rank": st.column_config.NumberColumn(
            "#",
            format="%d",
            width=52,
            pinned=True,
            help="Rank within players meeting the current filters",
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
        "vs_matches": st.column_config.NumberColumn(
            "Matches",
            format="%d",
            width="small",
            help=f"Played matches against {spec.prose_label}",
        ),
        "vs_wins": st.column_config.NumberColumn(
            "W",
            format="%d",
            width="small",
            help=f"Wins against {spec.prose_label}",
        ),
        "vs_losses": st.column_config.NumberColumn(
            "L",
            format="%d",
            width="small",
            help=f"Losses against {spec.prose_label}",
        ),
        "vs_win_pct": st.column_config.NumberColumn(
            f"Win % vs {spec.short_label}",
            format="%.1f%%",
            help=f"Match win rate against {spec.prose_label}",
        ),
        "baseline_win_pct": st.column_config.NumberColumn(
            f"Win % vs {spec.baseline_short_label}",
            format="%.1f%%",
            help=(
                f"Match win rate against {spec.baseline_prose_label} "
                "in the same pool and match format"
            ),
        ),
        "diff_pp": st.column_config.NumberColumn(
            "Diff (pp)",
            format="%+.1f pp",
            help=(
                f"Win % vs {spec.short_label} minus "
                f"Win % vs {spec.baseline_short_label} (percentage points)"
            ),
        ),
        "overall_win_pct": st.column_config.NumberColumn(
            "Overall Win %",
            format="%.1f%%",
            help=(
                "Overall match win rate across all opponents in the same pool "
                "and format"
            ),
        ),
        "overall_matches": st.column_config.NumberColumn(
            "Overall Matches",
            format="%d",
            help=(
                "Total played matches across all opponents in the same pool and format"
            ),
        ),
    }

    if show_profile:
        columns.extend(["org", "style", "hand", "grip"])
        config.update(
            {
                "org": st.column_config.TextColumn(
                    "Org",
                    width="small",
                    help="Represented association code",
                ),
                "style": st.column_config.TextColumn("Style", width="small"),
                "hand": st.column_config.TextColumn("Hand", width="small"),
                "grip": st.column_config.TextColumn("Grip", width="small"),
            }
        )

    return columns, config


# ---------------------------------------------------------------------------
# Page Header & Simple Explanation
# ---------------------------------------------------------------------------
st.title("Win Rates Against...")
st.markdown(
    "Compare each player's match win rate against **left-handers** "
    "(vs right-handers), **penholders** (vs shakehand), **choppers** "
    "(vs attackers), or **Chinese players** (vs non-Chinese). "
    "Positive `Diff (pp)` means a player wins more often against the "
    "selected group than against its counterpart. Overall win rate is "
    "included at the end of the table for reference."
)
st.caption(
    "Includes rating-eligible played senior singles matches with a decided "
    "winner (excludes walkovers, injuries, retirements, draws, and non-rated "
    "formats). Opponents with an unknown hand, grip, style, or association "
    "are left out of that split's counterpart baseline, while Overall Win % "
    "includes all played matches in the selected pool and format. Click any "
    "column header to sort."
)

if not data_files_exist():
    st.error(
        "Parquet snapshots were not found in `app/data/`. "
        "Run `make app-refresh` (or `uv run tt-app-export`) with PostgreSQL running, "
        "then refresh this page."
    )
    st.stop()

matches_df = load_senior_matches()
players_df = load_players()
available_styles, available_grips, available_hands = _cached_profile_options(
    players_df.height
)

# ---------------------------------------------------------------------------
# Global Pool Toggle (Men's vs Women's Singles) & Opponent Group Selector
# ---------------------------------------------------------------------------
pool_label, gender = render_pool_selector("wra_pool_choice")

opponent_labels = [spec.label for spec in OPPONENT_GROUP_SPECS]
opponent_choice = st.segmented_control(
    "Opponent group",
    options=opponent_labels,
    default=opponent_labels[0],
    selection_mode="single",
    width="stretch",
    key="wra_opponent_group",
)
active_opponent_label = (
    opponent_choice if opponent_choice in OPPONENT_LABEL_TO_KEY else opponent_labels[0]
)
opponent_group = OPPONENT_LABEL_TO_KEY[active_opponent_label]
spec = OPPONENT_SPECS_BY_KEY[opponent_group]

# ---------------------------------------------------------------------------
# Primary Controls: Min Matches, Player Search, and Match Format
# ---------------------------------------------------------------------------
c_slider, c_search, c_format = st.columns(
    [1.25, 1.35, 1.15],
    gap="medium",
    vertical_alignment="bottom",
)
with c_slider:
    min_matches = st.slider(
        f"Minimum matches vs {spec.prose_short_label}",
        min_value=1,
        max_value=50,
        value=5,
        step=1,
        key="wra_min_matches",
        help=(
            "Only include players with at least this many played matches "
            "against the selected opponent group."
        ),
    )
with c_search:
    search_query = st.text_input(
        "Search player",
        placeholder="e.g. Fan Zhendong, Lebrun, Sun Yingsha...",
        key="wra_search_player",
    )
with c_format:
    format_raw = st.segmented_control(
        "Match format",
        options=list(MATCH_FORMAT_OPTIONS),
        default="All",
        selection_mode="single",
        width="stretch",
        key="wra_format",
        help=(
            "Applies to the matchup win rate, counterpart baseline, "
            "and overall win rate."
        ),
    )
    format_choice: MatchFormatFilter = (
        format_raw if format_raw in MATCH_FORMAT_TO_BEST_OF else "All"
    )
    best_of = MATCH_FORMAT_TO_BEST_OF[format_choice]

# ---------------------------------------------------------------------------
# Secondary Player Profile Filters (Matches Main Win Rates Page)
# ---------------------------------------------------------------------------
with st.expander(
    "Player Profile Filters (Style, Grip, Hand)",
    expanded=False,
):
    pf1, pf2, pf3 = st.columns(3, gap="small")
    with pf1:
        selected_styles = st.multiselect(
            "Playing style",
            options=available_styles,
            default=[],
            placeholder="All styles",
            key="wra_styles",
        )
    with pf2:
        selected_grips = st.multiselect(
            "Grip",
            options=available_grips,
            default=[],
            placeholder="All grips",
            key="wra_grips",
        )
    with pf3:
        selected_hands = st.multiselect(
            "Playing hand",
            options=available_hands,
            default=[],
            placeholder="All hands",
            key="wra_hands",
        )

# ---------------------------------------------------------------------------
# Table Options & Data Computation
# ---------------------------------------------------------------------------
t1, t2 = st.columns(2, gap="medium")
with t1:
    exclude_same_group = st.toggle(
        spec.exclude_toggle_label,
        value=False,
        key=f"wra_exclude_same_group_{opponent_group}",
        help=f"Exclude players who themselves belong to the {spec.label} group.",
    )
with t2:
    show_profile = st.toggle(
        "Show player profile (Org, Style, Hand, Grip)",
        value=False,
        key="wra_show_profile",
    )

base_table = _cached_matchup_table(
    matches_df.height,
    players_df.height,
    gender,
    opponent_group,
    best_of,
)
filtered_table = filter_win_rates_against_rows(
    base_table,
    min_matches=min_matches,
    search_query=search_query,
    styles=selected_styles,
    grips=selected_grips,
    hands=selected_hands,
    exclude_same_group=exclude_same_group,
)
kpis = compute_matchup_kpis(filtered_table)

# ---------------------------------------------------------------------------
# Summary KPIs & Main Table
# ---------------------------------------------------------------------------
k1, k2, k3 = st.columns(3, gap="medium")
with k1:
    st.metric(
        "Players shown",
        f"{kpis.players_shown:,}",
        f"{min_matches}+ matches vs {spec.prose_short_label}",
        delta_color="off",
        delta_arrow="off",
    )
with k2:
    if (
        kpis.top_win_player is not None
        and kpis.top_win_pct is not None
        and kpis.top_win_record is not None
    ):
        st.metric(
            f"Highest win % vs {spec.prose_short_label}",
            kpis.top_win_player,
            f"{kpis.top_win_pct:.1f}% ({kpis.top_win_record})",
            delta_color="off",
            delta_arrow="off",
        )
    else:
        st.metric(
            f"Highest win % vs {spec.prose_short_label}",
            "None",
            "No players match",
            delta_color="off",
            delta_arrow="off",
        )
with k3:
    if (
        kpis.top_diff_player is not None
        and kpis.top_diff_pp is not None
        and kpis.top_diff_detail is not None
    ):
        st.metric(
            f"Best diff vs {spec.baseline_prose_short_label}",
            kpis.top_diff_player,
            f"{kpis.top_diff_pp:+.1f} pp ({kpis.top_diff_detail})",
            delta_color="off",
            delta_arrow="off",
        )
    else:
        empty_diff_note = (
            "No players match"
            if kpis.players_shown == 0
            else f"No matches vs {spec.baseline_prose_short_label}"
        )
        st.metric(
            f"Best diff vs {spec.baseline_prose_short_label}",
            "None",
            empty_diff_note,
            delta_color="off",
            delta_arrow="off",
        )

format_scope_note = (
    "all played formats" if best_of is None else f"Best of {best_of} matches"
)
st.caption(
    f"{spec.description} Compared against {spec.baseline_prose_label} in the "
    f"same {pool_label} pool ({format_scope_note})."
)

if filtered_table.is_empty():
    st.info(
        "No players match the current filters. Try lowering the minimum "
        "matches slider or clearing a filter."
    )
else:
    cols, col_config = _table_column_config(spec, show_profile=show_profile)
    st.dataframe(
        filtered_table.select(cols).to_pandas(),
        hide_index=True,
        width="stretch",
        height=620,
        column_config=col_config,
        alt=(
            f"{pool_label} player win rates against {spec.prose_label} "
            f"compared to {spec.baseline_prose_label}"
        ),
    )
