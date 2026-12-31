"""Glicko-2 Ratings Explorer Page.

Displays a fast, filterable, sortable match-level Glicko-2 leaderboard for
Men's and Women's Senior Singles with flags, 90-day rating trends, optional
time-travel, and column-group toggles.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

import polars as pl
import streamlit as st
from lib.data import (
    data_files_exist,
    load_events,
    load_glicko_match_ratings,
    load_players,
    load_snapshot_timestamp,
)
from lib.glicko import build_as_of_event_options, build_glicko_leaderboard
from lib.glicko_ui import (
    RecordColumnSpec,
    render_glicko_leaderboard_section,
    render_pool_selector,
)
from lib.theme import ensure_standalone_shell

ensure_standalone_shell(load_snapshot_timestamp())

MATCH_RECORD_COLUMNS: tuple[RecordColumnSpec, ...] = (
    RecordColumnSpec("matches", "Matches", "%d"),
    RecordColumnSpec("wins", "W", "%d"),
    RecordColumnSpec("losses", "L", "%d"),
    RecordColumnSpec("win_pct", "Win %", "%.1f%%"),
)


@st.cache_data(show_spinner=False)
def _cached_leaderboard(
    ratings_height: int,
    players_height: int,
    gender: Literal["men", "women"],
    as_of_date: date | None,
    min_matches: int,
) -> pl.DataFrame:
    """Compute and cache the Glicko-2 leaderboard for the active pool and filters."""
    _ = (ratings_height, players_height)
    return build_glicko_leaderboard(
        load_glicko_match_ratings(),
        load_players(),
        gender=gender,
        as_of_date=as_of_date,
        max_rd=None,
        min_matches=min_matches,
        trend_days=90,
    )


@st.cache_data(show_spinner=False)
def _cached_event_options(
    ratings_height: int,
    events_height: int,
    gender: Literal["men", "women"],
) -> list[tuple[str, date | None]]:
    """Build and cache chronological as-of tournament dropdown options."""
    _ = (ratings_height, events_height)
    return build_as_of_event_options(
        load_glicko_match_ratings(),
        load_events(),
        gender=gender,
    )


def _render_page() -> None:
    st.title("Glicko-2 Ratings")
    st.caption(
        "Player skill ratings across senior singles matches, with historical "
        "snapshots by tournament. Dates use `DD/MM/YY`."
    )

    if not data_files_exist():
        st.warning(
            "Parquet snapshots are missing in `app/data/`. "
            "Run `make app-refresh` to generate them."
        )
        return

    ratings = load_glicko_match_ratings()
    players = load_players()
    events = load_events()

    _, gender = render_pool_selector("glicko_pool_choice")
    event_options = _cached_event_options(ratings.height, events.height, gender)

    render_glicko_leaderboard_section(
        ratings=ratings,
        gender=gender,
        key_prefix="glicko",
        event_options=event_options,
        load_leaderboard=lambda as_of_date, min_matches: _cached_leaderboard(
            ratings.height, players.height, gender, as_of_date, min_matches
        ),
        rating_col_label="Rating",
        rating_col_help="Current match-level Glicko-2 rating",
        median_metric_label="Median Rating",
        unit_name="Match",
        record_toggle_label="Match record (Matches, W, L, Win %)",
        record_columns=MATCH_RECORD_COLUMNS,
        as_of_help="Pick any tournament to view historical ratings as of that event",
    )

    st.markdown("<div style='height: 1.5rem;'></div>", unsafe_allow_html=True)
    st.divider()

    with st.expander("Methodology & Rating Rules", expanded=False):
        st.markdown(
            "- **Glicko-2 model & unified pools:** Developed by Prof. Mark "
            "Glickman, extending Elo with **rating**, **rating deviation "
            "(RD / uncertainty)**, and **volatility** (consistency). All players "
            "start at `1500.0` (RD `350.0`, volatility `0.06`, `τ = 0.5`) and "
            "update after each rating-eligible senior singles match (`W = 1.0`, "
            "`Draw = 0.5`, `L = 0.0`) across **WTT**, **ITTF-hosted tournaments** "
            "(Continental & Regional Championships, Cups, Qualifications, and "
            "Multi-Sport Games via results.ittf.com), **German domestic leagues, "
            "cups, and championships** (TTBL, DTTB-Pokal Herren, 1. Bundesliga "
            "Damen, DTTB-Pokal Damen, German National Championships), **Japan "
            "Nojima T.League**, **ETTU** "
            "(European Championships, Europe Top 16, Champions League, and "
            "Europe Cup), **Polish LOTTO Superliga & Ekstraklasa**, "
            "**US competitions** (Major League Table Tennis, US National "
            "Championships & US Open knockout draws), **All-Japan Table Tennis "
            "Championships (JTTA)**, **UK competitions** (British Clubs League "
            "Premier Division and English Senior National Championships main "
            "draw), **Chinese domestic competitions** "
            "(National Games of China, All-China Championships, and Chinese "
            "Super League), **Swedish competitions** (Pingisligan Herrar "
            "& Damer and Bordtennis-SM), **Ultimate Table Tennis (UTT, "
            "India)**, **Ukrainian competitions** (Super League and Super "
            "Cup), **Russian "
            "competitions** (PLNT Premier League, Top-16, and "
            "FNTR Supercup), **Korean competitions** (KTTP Pro Table Tennis "
            "League, President's Cup, and Jongbyeol main draws), **Spanish "
            "leagues** (Superdivisión Masculina & Superdivisión Femenina / "
            "Liga Iberdrola), and **Multi-Sport & European Majors** "
            "(Asian Games, Commonwealth Games, European Games, Summer "
            "Universiade, and historical European Championships / "
            "Top 16). "
            "Men's and Women's Singles are rated in separate pools.\n"
            "- **Win %:** Wins divided by matches with a winner. Draws are left "
            "out.\n"
            "- **Inactivity RD decay:** Uncertainty (RD) grows gently over "
            "inactive stretches on a 30-day rating period "
            "(`rd_decay_days = 30.0`, capped at `350.0`), following Glicko-2 "
            "Step 6. Leaderboards and Head-to-Head predictions also decay each "
            "player's latest RD forward from their last match to the selected "
            "anchor date. Ratings themselves do not drift during inactivity: "
            "only uncertainty increases so returning players adjust faster.\n"
            "- **Implementation:** Computed with a custom pure-Python "
            "implementation of Glickman's equations and the Illinois volatility "
            "solver (`src/tt_stats/analytics/glicko2.py`, using `Polars` and "
            "`NumPy` downstream).\n"
            "- **90d Δ & privacy:** `90d Δ` shows rating change over the 90 "
            "days ending at the selected anchor date. Player names match "
            "WTT/ITTF profiles where available (and ETTU or domestic league "
            "profiles for league-only players), and `Age` at export time is shown "
            "instead of date of birth."
        )


_render_page()
