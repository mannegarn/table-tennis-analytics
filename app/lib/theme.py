"""Theme-aware CSS polish and shared sidebar navigation (Light & Dark mode).

Uses Streamlit's built-in CSS variables (``--background-color``,
``--secondary-background-color``, ``--text-color``, ``--primary-color``) so
cards, borders, and navigation adapt automatically between Light and Dark mode.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import streamlit as st

GITHUB_REPO_URL = "https://github.com/mannegarn/table-tennis-analytics"
CONTACT_EMAIL = "marcusannegarn@gmail.com"

APP_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@500;600&display=swap');

:root {
    --tt-orange: #F59E0B;
}

html {
    scroll-behavior: smooth;
}

.stApp {
    font-family:
        "Inter", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}

.stApp code,
.stApp pre {
    font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
}

/* Headings: hierarchy from size, not heavy weight */
.stApp h1,
.stApp h2,
.stApp h3,
.stApp h4 {
    font-weight: 600 !important;
}

/* Ensure main app body and header follow the active theme background */
.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stHeader"] {
    background-color: var(--background-color) !important;
}

.stApp,
[data-testid="stAppViewContainer"] {
    overflow-x: clip;
}

/* Leave safe clearance for Streamlit Cloud's top-right toolbar and bottom badge */
.block-container {
    padding-top: 3.4rem;
    padding-bottom: 4.25rem;
}

/* Shared segmented-control sizing across tour/filter toggles */
div[data-testid="stSegmentedControl"] button {
    min-height: 46px !important;
    font-size: 1.0rem !important;
    font-weight: 500 !important;
}

/* Sidebar brand mark & wordmark */
.tt-brand {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.15rem 0.2rem 0.75rem;
    margin-bottom: 0.55rem;
    border-bottom: 1px solid rgba(148, 163, 184, 0.25);
}

.tt-brand-name {
    font-size: 1.02rem;
    font-weight: 600;
    letter-spacing: -0.01em;
    color: var(--text-color);
    line-height: 1.1;
}

.tt-brand-sub {
    font-size: 0.72rem;
    font-weight: 500;
    color: var(--text-color);
    opacity: 0.65;
    margin-top: 0.12rem;
}

/* Shared tour badge, callout box, and divider (used on Table Types & analytics) */
.tt-tour-banner {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.32rem 0.85rem;
    border-radius: 999px;
    font-size: 0.85rem;
    font-weight: 500;
    letter-spacing: 0.02em;
    margin: 0.35rem 0 0.75rem;
    background-color: var(--secondary-background-color);
}

.tt-callout {
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.45);
    border-left: 4px solid #C26D45;
    border-radius: 8px;
    padding: 0.85rem 1.05rem;
    margin: 0.45rem 0 0.85rem;
    font-size: 0.92rem;
    line-height: 1.5;
    font-variant-numeric: tabular-nums;
}

.tt-divider {
    border: 0;
    border-top: 1px solid rgba(148, 163, 184, 0.28);
    margin: 1.35rem 0;
}

/* Style native st.metric widgets as subtle cards with a full orange border */
div[data-testid="stMetric"] {
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.55);
    border-radius: 10px;
    padding: 0.9rem 1.05rem;
    height: 100%;
}

div[data-testid="stMetricLabel"],
div[data-testid="stMetricLabel"] *,
div[data-testid="stMetricLabel"] > div,
div[data-testid="stMetricLabel"] [data-testid="stMarkdownContainer"],
div[data-testid="stMetricLabel"] [data-testid="stMarkdownContainer"] p {
    opacity: 0.82;
    font-size: 0.82rem;
    line-height: 1.25;
    height: auto !important;
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: clip !important;
    flex-wrap: wrap !important;
}

div[data-testid="stMetricValue"] {
    font-weight: 500;
    font-size: clamp(1.3rem, 2.1vw, 1.95rem);
    line-height: 1.15;
    font-variant-numeric: tabular-nums;
}

div[data-testid="stDataFrame"] {
    font-variant-numeric: tabular-nums;
}

/* Prevent toggle & checkbox labels from clipping mid-word on split-screen widths */
div[data-testid="stCheckbox"] label p,
div[data-testid="stWidgetLabel"] p {
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: unset !important;
}

/* Tech stack badge strip */
.tt-pill-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin: 0.55rem 0 0.85rem;
}

.tt-pill {
    display: inline-flex;
    align-items: center;
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(167, 139, 250, 0.42);
    border-radius: 999px;
    padding: 0.22rem 0.68rem;
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--text-color);
    letter-spacing: 0.01em;
    white-space: nowrap;
}

/* Reusable info card for First/Last event callouts and Home page cards */
.tt-card {
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.55);
    border-radius: 10px;
    padding: 1rem 1.2rem;
    margin-bottom: 0.55rem;
    min-height: 122px;
    transition: border-color 0.15s ease;
}

.tt-card:hover {
    border-color: var(--tt-orange);
}

/* Headline discovery cards on Home */
.tt-discovery-card {
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.45);
    border-left: 4px solid var(--tt-orange);
    border-radius: 10px;
    padding: 0.95rem 1.15rem;
    margin-bottom: 0.65rem;
    min-height: 178px;
}

.tt-discovery-stat {
    color: var(--tt-orange);
    font-size: clamp(1.32rem, 2vw, 1.72rem);
    font-weight: 500;
    line-height: 1.15;
    margin-bottom: 0.3rem;
}

.tt-discovery-title {
    color: var(--text-color);
    font-size: 0.98rem;
    font-weight: 600;
    margin-bottom: 0.3rem;
}

.tt-discovery-body {
    color: var(--text-color);
    opacity: 0.84;
    font-size: 0.86rem;
    line-height: 1.45;
}

/* 4-stage pipeline architecture grid on About */
.tt-pipeline-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.75rem;
    margin: 0.75rem 0 1.15rem;
}

.tt-pipeline-step {
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.45);
    border-radius: 10px;
    padding: 0.85rem 1rem;
}

.tt-pipeline-num {
    color: var(--primary-color);
    font-size: 0.74rem;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 0.25rem;
}

.tt-pipeline-title {
    color: var(--text-color);
    font-size: 0.96rem;
    font-weight: 600;
    margin-bottom: 0.3rem;
}

.tt-pipeline-desc {
    color: var(--text-color);
    opacity: 0.84;
    font-size: 0.84rem;
    line-height: 1.42;
}

/* Quick-jump anchor bar on long analytics pages */
.tt-jump-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin: 0.35rem 0 0.85rem;
}

.tt-jump-bar a {
    display: inline-block;
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.45);
    border-radius: 999px;
    padding: 0.25rem 0.72rem;
    font-size: 0.82rem;
    font-weight: 600;
    color: var(--text-color);
    text-decoration: none;
    transition: border-color 0.15s ease;
}

.tt-jump-bar a:hover {
    border-color: var(--tt-orange);
}

/* Editable placeholder write-up card (dashed accent border) */
.tt-placeholder {
    background-color: var(--secondary-background-color);
    border: 1px dashed rgba(245, 158, 11, 0.65);
    border-radius: 10px;
    padding: 0.85rem 1.1rem;
    margin-bottom: 0.9rem;
    font-size: 0.92rem;
    line-height: 1.5;
    color: var(--text-color);
}

.tt-placeholder-tag {
    color: var(--primary-color);
    font-size: 0.72rem;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.07em;
    margin-bottom: 0.25rem;
}

/* Polished editorial insight card for analytics sections */
.tt-insight-card {
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.45);
    border-radius: 10px;
    padding: 0.9rem 1.15rem;
    margin-bottom: 0.95rem;
    font-size: 0.93rem;
    line-height: 1.55;
    color: var(--text-color);
}

.tt-insight-card ul {
    margin: 0;
    padding-left: 1.2rem;
}

.tt-insight-card li {
    margin-bottom: 0.65rem;
}

.tt-insight-card li:last-child {
    margin-bottom: 0;
}

.tt-insight-card ul ul {
    margin-top: 0.35rem;
    margin-bottom: 0.15rem;
    padding-left: 1.2rem;
}

.tt-insight-card ul ul li {
    margin-bottom: 0.3rem;
}

/* Highlighted summary box (e.g. binomial & S-curve overview) */
.tt-summary-box {
    background-color: var(--secondary-background-color);
    border-left: 4px solid var(--tt-orange);
    border-top: 1px solid rgba(245, 158, 11, 0.35);
    border-right: 1px solid rgba(245, 158, 11, 0.35);
    border-bottom: 1px solid rgba(245, 158, 11, 0.35);
    border-radius: 8px;
    padding: 0.95rem 1.15rem;
    margin-bottom: 1rem;
    font-size: 0.93rem;
    line-height: 1.55;
    color: var(--text-color);
}

.tt-summary-box li {
    margin-bottom: 0.45rem;
}

.tt-summary-box li:last-child {
    margin-bottom: 0;
}

.tt-summary-box a {
    color: var(--primary-color);
    font-weight: 600;
    text-decoration: underline;
    text-underline-offset: 2px;
}

/* Subtle orange pop on page-link and link-button CTAs */
a[data-testid="stPageLink-NavLink"],
div[data-testid="stLinkButton"] a {
    border: 1px solid rgba(245, 158, 11, 0.45);
    border-radius: 8px;
    min-height: 40px;
    display: inline-flex;
    align-items: center;
    transition: border-color 0.15s ease, background-color 0.15s ease;
}

a[data-testid="stPageLink-NavLink"]:hover,
div[data-testid="stLinkButton"] a:hover {
    border-color: var(--tt-orange);
}

/* Distinct sidebar styling: clean nav links without heavy nested box clutter */
.tt-nav-section-label {
    color: var(--text-color);
    opacity: 0.65;
    font-size: 0.72rem;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    margin: 0.1rem 0 0.35rem 0.2rem;
}

section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] {
    border: 1px solid rgba(167, 139, 250, 0.22);
    min-height: 36px;
    padding-top: 0.22rem;
    padding-bottom: 0.22rem;
}

section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"]:hover {
    border-color: var(--tt-orange);
    background-color: rgba(245, 158, 11, 0.08);
}

section[data-testid="stSidebar"]
a[data-testid="stPageLink-NavLink"][aria-current="page"] {
    border-color: rgba(245, 158, 11, 0.78);
    background-color: rgba(124, 58, 237, 0.16);
}

section[data-testid="stSidebar"] details {
    background-color: rgba(124, 58, 237, 0.08);
    border: 1px solid rgba(245, 158, 11, 0.55);
    border-radius: 10px;
    padding: 0.1rem 0.35rem 0.3rem;
    margin: 0.5rem 0 0.7rem;
}

section[data-testid="stSidebar"] details summary {
    font-weight: 500;
    color: var(--primary-color);
}

section[data-testid="stSidebar"] details a[data-testid="stPageLink-NavLink"] {
    margin-top: 0.18rem;
}

/* Match st.metric and .tt-card orange outline on st.dataframe tables */
div[data-testid="stDataFrame"] {
    border: 1px solid rgba(245, 158, 11, 0.55);
    border-radius: 10px;
    overflow: hidden;
}

.tt-card-label {
    color: var(--primary-color);
    font-size: 0.75rem;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 0.25rem;
    white-space: nowrap;
}

.tt-card-title {
    color: var(--text-color);
    font-size: 1.08rem;
    font-weight: 600;
    margin-bottom: 0.35rem;
}

.tt-card-meta {
    color: var(--text-color);
    opacity: 0.82;
    font-size: 0.88rem;
    line-height: 1.45;
}

@media (max-width: 1024px) {
    .tt-pipeline-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }

    div[data-testid="stMetric"] {
        padding: 0.72rem 0.8rem;
    }

    .tt-discovery-card {
        min-height: 185px;
    }
}

/* Mobile responsiveness tweaks */
@media (max-width: 768px) {
    .block-container {
        padding-top: 2.35rem;
        padding-left: 0.9rem;
        padding-right: 0.9rem;
        padding-bottom: 3.5rem;
    }

    h1 {
        font-size: 1.7rem !important;
    }

    h2 {
        font-size: 1.35rem !important;
    }

    h3 {
        font-size: 1.15rem !important;
    }

    div[data-testid="stMetric"] {
        padding: 0.7rem 0.85rem;
        margin-bottom: 0.35rem;
    }

    .tt-card,
    .tt-discovery-card {
        min-height: auto;
        padding: 0.85rem 1rem;
    }

    .tt-pipeline-grid {
        grid-template-columns: 1fr;
    }

    a[data-testid="stPageLink-NavLink"],
    div[data-testid="stLinkButton"] a,
    button[kind="segmented_control"],
    button[kind="segmented_controlActive"] {
        min-height: 44px;
    }

    div[data-testid="stSegmentedControl"] button {
        font-size: 0.94rem !important;
        min-height: 44px !important;
    }

    .katex-display {
        font-size: 0.82em;
        overflow-x: auto;
        overflow-y: hidden;
        padding-bottom: 0.25rem;
    }
}

/* Top-5 Home showcase rows */
.tt-top5-list {
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
}

.tt-top5-row {
    display: flex;
    align-items: center;
    gap: 0.95rem;
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.35);
    border-radius: 12px;
    padding: 0.7rem 0.95rem;
    transition: border-color 0.15s ease;
}

.tt-top5-row:hover {
    border-color: var(--tt-orange);
}

.tt-top5-rank {
    min-width: 2.1rem;
    text-align: center;
    font-size: 1.85rem;
    font-weight: 600;
    line-height: 1;
    color: var(--text-color);
    opacity: 0.85;
    font-variant-numeric: tabular-nums;
}

.tt-top5-rank-1 {
    color: var(--tt-orange);
    opacity: 1;
}

.tt-top5-avatar {
    width: 84px;
    height: 84px;
    border-radius: 14px;
    object-fit: cover;
    object-position: top center;
    border: 2px solid rgba(167, 139, 250, 0.45);
    background-color: rgba(124, 58, 237, 0.12);
    flex-shrink: 0;
}

.tt-top5-player {
    min-width: 0;
    flex: 1;
}

.tt-top5-name {
    color: var(--text-color);
    font-weight: 600;
    font-size: 1.02rem;
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.tt-top5-meta {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    margin-top: 0.24rem;
    color: var(--text-color);
    opacity: 0.76;
    font-size: 0.82rem;
}

.tt-top5-flag {
    width: 22px;
    height: 15px;
    border-radius: 2px;
    object-fit: cover;
    flex-shrink: 0;
}

.tt-top5-stats {
    display: flex;
    align-items: baseline;
    gap: 1rem;
    flex-shrink: 0;
}

.tt-top5-stat {
    text-align: right;
}

.tt-top5-stat-val {
    color: var(--text-color);
    font-weight: 600;
    font-size: 1.08rem;
    line-height: 1.15;
    font-variant-numeric: tabular-nums;
}

.tt-top5-stat-sub {
    color: var(--text-color);
    font-weight: 600;
    font-size: 0.94rem;
    line-height: 1.15;
    opacity: 0.88;
    font-variant-numeric: tabular-nums;
}

.tt-top5-stat-lbl {
    color: var(--text-color);
    opacity: 0.62;
    font-size: 0.68rem;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-top: 0.1rem;
}

@media (max-width: 640px) {
    .tt-top5-row {
        display: grid;
        grid-template-columns: auto 68px 1fr;
        column-gap: 0.7rem;
        row-gap: 0.55rem;
        align-items: center;
        padding: 0.62rem 0.75rem;
    }

    .tt-top5-rank {
        min-width: 1.5rem;
        font-size: 1.45rem;
    }

    .tt-top5-avatar {
        width: 68px;
        height: 68px;
        border-radius: 12px;
    }

    .tt-top5-name {
        white-space: normal;
        font-size: 0.98rem;
    }

    .tt-top5-stats {
        grid-column: 1 / -1;
        justify-content: space-around;
        border-top: 1px solid rgba(245, 158, 11, 0.22);
        padding-top: 0.45rem;
        gap: 0.5rem;
    }

    .tt-top5-stat {
        text-align: center;
    }
}

/* Unlikely Winners compact Top-10 showcase rows */
@keyframes ttUwFadeSlide {
    from {
        opacity: 0;
        transform: translateY(6px);
    }
    to {
        opacity: 1;
        transform: translateY(0);
    }
}

.tt-uw-list {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    animation: ttUwFadeSlide 0.24s ease-out;
}

.tt-uw-row {
    display: flex;
    align-items: center;
    gap: 0.78rem;
    background-color: var(--secondary-background-color);
    border: 1px solid rgba(245, 158, 11, 0.35);
    border-radius: 12px;
    padding: 0.58rem 0.88rem;
    transition: border-color 0.15s ease;
}

.tt-uw-row:hover {
    border-color: var(--tt-orange);
}

.tt-uw-rank {
    min-width: 1.75rem;
    text-align: center;
    font-size: 1.45rem;
    font-weight: 600;
    line-height: 1;
    color: var(--text-color);
    opacity: 0.85;
    font-variant-numeric: tabular-nums;
}

.tt-uw-rank-1 {
    color: var(--tt-orange);
    opacity: 1;
}

.tt-uw-avatar {
    width: 76px;
    height: 76px;
    border-radius: 14px;
    object-fit: cover;
    object-position: top center;
    border: 2px solid rgba(167, 139, 250, 0.45);
    background-color: rgba(124, 58, 237, 0.12);
    flex-shrink: 0;
}

.tt-uw-body {
    min-width: 0;
    flex: 1;
}

.tt-uw-winner-line {
    display: flex;
    align-items: center;
    gap: 0.42rem;
    min-width: 0;
}

.tt-uw-flag {
    width: 20px;
    height: 14px;
    border-radius: 2px;
    object-fit: cover;
    flex-shrink: 0;
}

.tt-uw-name {
    color: var(--text-color);
    font-weight: 600;
    font-size: 0.98rem;
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.tt-uw-tournament {
    color: var(--text-color);
    opacity: 0.92;
    font-weight: 600;
    font-size: 0.85rem;
    line-height: 1.3;
    margin-top: 0.15rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.tt-uw-final {
    color: var(--text-color);
    opacity: 0.72;
    font-size: 0.79rem;
    line-height: 1.25;
    margin-top: 0.1rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.tt-uw-prob {
    text-align: right;
    flex-shrink: 0;
    padding-left: 0.35rem;
}

.tt-uw-prob-val {
    color: var(--tt-orange);
    font-weight: 600;
    font-size: 1.12rem;
    line-height: 1.1;
    font-variant-numeric: tabular-nums;
}

.tt-uw-prob-lbl {
    color: var(--text-color);
    opacity: 0.62;
    font-size: 0.66rem;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-top: 0.12rem;
}

@media (max-width: 640px) {
    .tt-uw-row {
        display: grid;
        grid-template-columns: auto 62px 1fr;
        column-gap: 0.65rem;
        row-gap: 0.45rem;
        align-items: center;
        padding: 0.55rem 0.72rem;
    }

    .tt-uw-rank {
        min-width: 1.4rem;
        font-size: 1.25rem;
    }

    .tt-uw-avatar {
        width: 62px;
        height: 62px;
        border-radius: 12px;
    }

    .tt-uw-name,
    .tt-uw-tournament,
    .tt-uw-final {
        white-space: normal;
    }

    .tt-uw-prob {
        grid-column: 1 / -1;
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        border-top: 1px solid rgba(245, 158, 11, 0.22);
        padding-top: 0.38rem;
        padding-left: 0;
        text-align: left;
    }
}
</style>
"""


def apply_page_theme() -> None:
    """Inject theme-aware CSS into the active Streamlit page."""
    st.markdown(APP_CSS, unsafe_allow_html=True)


def ensure_standalone_shell(snapshot_timestamp: str | None = None) -> None:
    """Apply theme CSS if a page script is run directly outside the Home router."""
    if not st.session_state.get("_tt_router_active", False):
        apply_page_theme()
        if snapshot_timestamp is not None:
            render_sidebar_footer(snapshot_timestamp)


def render_sidebar_nav(
    overview_pages: Sequence[Any],
    analytics_pages: Sequence[Any],
    snapshot_timestamp: str | None,
    *,
    experimental_pages: Sequence[Any] = (),
    active_page: Any | None = None,
) -> None:
    """Render grouped left-sidebar navigation with brand mark and section headers."""
    with st.sidebar:
        st.markdown(
            """
            <div class="tt-brand">
                <svg
                    width="26"
                    height="26"
                    viewBox="0 0 28 28"
                    fill="none"
                    aria-hidden="true"
                >
                    <circle
                        cx="12"
                        cy="12"
                        r="8.5"
                        fill="rgba(245, 158, 11, 0.18)"
                        stroke="#F59E0B"
                        stroke-width="2"
                    />
                    <path
                        d="M18 18L24.5 24.5"
                        stroke="#F59E0B"
                        stroke-width="2.6"
                        stroke-linecap="round"
                    />
                    <circle cx="22" cy="7.5" r="3" fill="#A78BFA"/>
                </svg>
                <div>
                    <div class="tt-brand-name">PingPongStats</div>
                    <div class="tt-brand-sub">Pro Singles Analytics</div>
                </div>
            </div>
            <div class="tt-nav-section-label">Overview</div>
            """,
            unsafe_allow_html=True,
        )
        for page in overview_pages:
            st.page_link(page, label=page.title, icon=page.icon)

        with st.expander("Analytics", icon=":material/analytics:", expanded=True):
            for page in analytics_pages:
                st.page_link(page, label=page.title, icon=page.icon)

        if experimental_pages:
            with st.expander(
                "Experimental Analysis",
                icon=":material/science:",
                expanded=(active_page in experimental_pages),
            ):
                for page in experimental_pages:
                    st.page_link(page, label=page.title, icon=page.icon)

        st.divider()
    render_sidebar_footer(snapshot_timestamp)


def render_sidebar_footer(snapshot_timestamp: str | None) -> None:
    """Render author credit, repository link, snapshot timestamp, and disclaimer."""
    with st.sidebar:
        st.caption("Made by Marcus Annegarn")
        st.caption(f"[GitHub]({GITHUB_REPO_URL})")
        if snapshot_timestamp:
            st.caption(f"Data collected: `{snapshot_timestamp}`")
        st.caption(
            "Disclaimer: Independent, non-commercial analytics project using "
            "publicly available WTT, ITTF, TTBL, DTTB (Bundesliga & German "
            "National Championships), T.League, ETTU, PZTS, "
            "MLTT, USATT (US National Championships & US Open via Omnipong), "
            "JTTA, Table Tennis England (British Clubs League & English "
            "Senior National Championships), "
            "Chinese domestic (CTTSL, National Games, All-China Championships), "
            "Swedish (Pingisligan, Bordtennis-SM), Indian (Ultimate Table "
            "Tennis), Ukrainian (Super League, Super Cup), Russian (PLNT "
            "Premier League, Top-16, FNTR Supercup), Korean "
            "(KTTP Pro Table Tennis League, President's Cup, Jongbyeol), "
            "and Spanish (RFETM Superdivisión "
            "Masculina & Femenina / Liga Iberdrola) match records. Not "
            "affiliated with or endorsed by any of these organizations."
        )
