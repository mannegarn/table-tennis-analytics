"""About Page: Data sources, architecture, inspiration, and author bio."""

from __future__ import annotations

import streamlit as st
from lib.data import (
    AboutStats,
    compute_about_stats,
    data_files_exist,
    load_catalog_rollup,
    load_events,
    load_players,
    load_senior_matches,
    load_serve_receive_stats,
    load_snapshot_timestamp,
)
from lib.theme import (
    CONTACT_EMAIL,
    GITHUB_REPO_URL,
    ensure_standalone_shell,
)

ensure_standalone_shell(load_snapshot_timestamp())


@st.cache_data(show_spinner=False)
def _load_cached_about_insights(
    matches_height: int,
    players_height: int,
    sr_height: int,
) -> AboutStats:
    _ = (matches_height, players_height, sr_height)
    return compute_about_stats(
        events=load_events(),
        players=load_players(),
        senior_matches=load_senior_matches(),
        catalog_rollup=load_catalog_rollup(),
        serve_receive_raw=load_serve_receive_stats(),
    )


st.title("About & Architecture")

st.divider()

# ---------------------------------------------------------------------------
# 1. What This Project Is
# ---------------------------------------------------------------------------
st.subheader("What This Project Is")
st.markdown(
    "This project brings together match outcomes, player profiles, and "
    "point-by-point logs from professional table tennis matches. The goal is "
    "to explore why top players win more matches, investigate whether factors "
    "like table brand or equipment make a measurable difference, and track "
    "historical Glicko-2 player skill ratings and match upsets."
)

if data_files_exist():
    insights = _load_cached_about_insights(
        load_senior_matches().height,
        load_players().height,
        load_serve_receive_stats().height,
    )
    year_span = (
        f"{insights.senior_year_min}-{insights.senior_year_max}"
        if insights.senior_year_min and insights.senior_year_max
        else "All seasons"
    )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(
        "Senior Singles Matches",
        f"{insights.senior_total_matches:,}",
        help=f"Active senior singles span: {year_span}.",
    )
    m2.metric(
        "Point-by-Point Plays",
        f"{insights.commentary_points:,}",
        help=(
            f"Parsed across {insights.commentary_matches:,} point-tracked matches "
            "(WTT, TTBL, and T.League)."
        ),
    )
    m3.metric(
        "Senior Players",
        f"{insights.total_players:,}",
        help=f"Representing {insights.distinct_countries:,} countries & associations.",
    )
    m4.metric(
        "Events Covered",
        f"{insights.events_with_senior_singles:,}",
        help=f"Tournaments with senior singles records ({year_span}).",
    )
    st.markdown("<div style='height: 0.65rem;'></div>", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# 2. End-to-End Architecture (For Engineering Reviewers)
# ---------------------------------------------------------------------------
st.subheader("How It's Built")
st.markdown(
    """
    <div class="tt-pipeline-grid">
        <div class="tt-pipeline-step">
            <div class="tt-pipeline-num">1 · Ingest &amp; Vision</div>
            <div class="tt-pipeline-title">Python + Google Gemini API</div>
            <div class="tt-pipeline-desc">
                Async Python collects match and player records, while a Gemini
                Vision pipeline identifies table brands from YouTube match
                footage.
            </div>
        </div>
        <div class="tt-pipeline-step">
            <div class="tt-pipeline-num">2 · Warehouse</div>
            <div class="tt-pipeline-title">PostgreSQL 16 + dbt</div>
            <div class="tt-pipeline-desc">
                Raw records are stored in PostgreSQL 16, where dbt models and
                reference seeds clean the data, merge duplicate player profiles,
                and build analysis tables.
            </div>
        </div>
        <div class="tt-pipeline-step">
            <div class="tt-pipeline-num">3 · Ratings &amp; Export</div>
            <div class="tt-pipeline-title">Glicko-2 + Parquet + Polars</div>
            <div class="tt-pipeline-desc">
                Python computes Glicko-2 ratings from PostgreSQL marts, exports
                compact Parquet snapshots, and Polars queries them for
                leaderboards, upsets, and win-rate curves.
            </div>
        </div>
        <div class="tt-pipeline-step">
            <div class="tt-pipeline-num">4 · Analytics &amp; UI</div>
            <div class="tt-pipeline-title">Streamlit Frontend</div>
            <div class="tt-pipeline-desc">
                Charts are built with Plotly and served in an interactive
                Streamlit web app.
            </div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# 3. Where the Data Comes From
# ---------------------------------------------------------------------------
st.subheader("Where the Data Comes From")
st.markdown(
    "Current sources:\n"
    "- **WTT (World Table Tennis):** "
    "[worldtabletennis.com](https://www.worldtabletennis.com)\n"
    "- **ITTF (International Table Tennis Federation: Continental & Regional "
    "Championships, Cups, Qualifications & Multi-Sport Games):** "
    "[results.ittf.com](https://results.ittf.com)\n"
    "- **TTBL & DTTB-Pokal Herren (German Men's 1. Bundesliga & Cup):** "
    "[ttbl.de](https://www.ttbl.de)\n"
    "- **1. Bundesliga Damen & DTTB-Pokal Damen (German Women's 1. Bundesliga "
    "& Cup):** "
    "[dttb.click-tt.de](https://dttb.click-tt.de) & "
    "[mytischtennis.de](https://www.mytischtennis.de)\n"
    "- **German National Championships (Deutsche Meisterschaften, Men's & "
    "Women's Singles):** "
    "[tischtennis.de](https://www.tischtennis.de/fileadmin/mktt/)\n"
    "- **Japan Nojima T.League (Men's & Women's):** "
    "[tleague.jp](https://tleague.jp)\n"
    "- **ETTU (European Individual & Team Championships, Europe Top 16, "
    "Champions League & Europe Cup):** "
    "[ettu.tv](https://www.ettu.tv)\n"
    "- **Polish LOTTO Superliga (Men's) & Ekstraklasa (Women's):** "
    "[pzts.pl](https://www.pzts.pl/rozgrywki-ligowe/)\n"
    "- **Major League Table Tennis (MLTT, USA, Men's & Women's):** "
    "[mltt.com](https://www.mltt.com)\n"
    "- **USA National Championships & US Open (Men's & Women's Singles, "
    "main draw):** "
    "[omnipong.com](https://www.omnipong.com/)\n"
    "- **All-Japan Table Tennis Championships (JTTA, Men's & Women's Singles, "
    "main draw):** "
    "[japantabletennis.com/AJ/](https://www.japantabletennis.com/AJ/)\n"
    "- **UK Competitions (British Clubs League Premier Division & English "
    "Senior National Championships, main draw):** "
    "[british.ttleagues.com](https://british.ttleagues.com/) & "
    "[tabletennisengland.co.uk](https://www.tabletennisengland.co.uk/)\n"
    "- **Chinese Domestic Competitions (National Games of China, All-China "
    "Championships & Chinese Super League):** "
    "[zh.wikipedia.org](https://zh.wikipedia.org), "
    "[tabletennis.media](https://tabletennis.media), "
    "[takkyu-topic.com](https://takkyu-topic.com), "
    "[xaviru.com](https://xaviru.com) & "
    "[eleventabletennis.com](https://eleventabletennis.com)\n"
    "- **Swedish Competitions (Pingisligan Herrar & Damer & Bordtennis-SM):** "
    "[ttstat.se](https://www.ttstat.se) & "
    "[sbtf.se](https://sbtf.se)\n"
    "- **Ultimate Table Tennis (UTT, India, Men's & Women's):** "
    "[ultimatetabletennis.in](https://ultimatetabletennis.in)\n"
    "- **Ukrainian Competitions (Super League & Super Cup, Men's & "
    "Women's):** "
    "[ua-tabletennis.com](https://www.ua-tabletennis.com)\n"
    "- **Russian Competitions (PLNT Premier League, Top-16 & "
    "FNTR Supercup, Men's & Women's):** "
    "[plnt.ttfr.ru](https://plnt.ttfr.ru) & "
    "[ttfr.ru](https://ttfr.ru)\n"
    "- **Korean Competitions (KTTP Pro Table Tennis League, "
    "President's Cup & Jongbyeol main draws, Men's & Women's):** "
    "[result.sports.or.kr](https://result.sports.or.kr/TT/INF201.do) & "
    "[kttp.kr](https://www.kttp.kr)\n"
    "- **Spanish Leagues (RFETM Superdivisión Masculina & Superdivisión "
    "Femenina / Liga Iberdrola):** "
    "[resultados.rfetm.es](https://resultados.rfetm.es)\n"
    "- **Multi-Sport Games & European Majors (Asian Games, Commonwealth "
    "Games, European Games, Summer Universiade, European "
    "Championships & Europe Top 16 historical coverage):** "
    "[en.wikipedia.org](https://en.wikipedia.org) & "
    "[de.wikipedia.org](https://de.wikipedia.org)\n"
    "- **Other domestic leagues:** Coming soon."
)


# ---------------------------------------------------------------------------
# 4. About Me & Contact
# ---------------------------------------------------------------------------
st.subheader("About Me / Inspiration Behind This Project")
st.markdown(
    "I picked up table tennis in London in my mid-20s and enjoy both the "
    "sport and working with data. Sports like tennis and football have endless "
    "public stats and analysis available, while table tennis has very little. "
    "I would like to change that."
)

c_gh, c_em = st.columns(2)
with c_gh:
    st.link_button(
        "Source Code on GitHub",
        GITHUB_REPO_URL,
        icon=":material/code:",
        width="stretch",
    )
with c_em:
    st.markdown(
        f'<a href="mailto:{CONTACT_EMAIL}" '
        'style="display: inline-flex; align-items: center; justify-content: center; '
        "gap: 0.45rem; width: 100%; min-height: 40px; padding: 0.35rem 0.75rem; "
        "border: 1px solid rgba(245, 158, 11, 0.45); border-radius: 8px; "
        "background-color: var(--secondary-background-color); "
        "color: var(--text-color); "
        'text-decoration: none; font-weight: 500; font-size: 0.95rem;">'
        f"Email: {CONTACT_EMAIL}</a>",
        unsafe_allow_html=True,
    )

st.markdown("<div style='height: 0.65rem;'></div>", unsafe_allow_html=True)

with st.expander("Inspired By & Credits", expanded=False):
    st.markdown(
        "- **[JeffSackmann/tennis_MatchChartingProject & tennis_atp]"
        "(https://github.com/JeffSackmann):** Inspiration for separating "
        "match-level results from point-by-point logs.\n"
        "- **[dbt-labs/jaffle-shop](https://github.com/dbt-labs/jaffle-shop):** "
        "Reference structure for layered dbt staging, intermediate, and mart "
        "models with schema tests.\n"
        "- **[alan-turing-institute/AIrsenal]"
        "(https://github.com/alan-turing-institute/AIrsenal):** Sports analytics "
        "setup separating data collection, database storage, and player rating "
        "models.\n"
        '- **Mark Glickman: ["Example of the Glicko-2 System"]'
        "(https://www.glicko.net/glicko/glicko2.pdf):** Original paper defining "
        "the Glicko-2 formulas, scaling factor (`173.7178`), and Illinois "
        "volatility solver."
    )
