"""CSS stylesheet and reusable HTML/SVG UI components for the repo status page.

All dynamic strings rendered through these helpers pass through ``_esc`` so file
paths, function names, and checklist labels cannot inject raw HTML.
"""

from __future__ import annotations

import html
from collections.abc import Sequence

from tt_stats.repo_status_sections.models import (
    LANGUAGE_COLORS,
    RepoStatus,
    _fmt_int,
)

# Self-contained light/dark stylesheet embedded directly into the HTML document.
REPORT_CSS = """  :root {
    color-scheme: light dark;
    --bg: #f6f8fa;
    --surface: #ffffff;
    --border: #d0d7de;
    --text: #1f2328;
    --muted: #656d76;
    --accent: #0969da;
    --yes-bg: #dafbe1;
    --yes-fg: #116329;
    --no-bg: #eaeef2;
    --no-fg: #57606a;
    --notice-bg: #fff8c5;
    --notice-border: #d4a72c;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #0d1117;
      --surface: #161b22;
      --border: #30363d;
      --text: #e6edf3;
      --muted: #8b949e;
      --accent: #58a6ff;
      --yes-bg: #12261e;
      --yes-fg: #3fb950;
      --no-bg: #21262d;
      --no-fg: #8b949e;
      --notice-bg: #272115;
      --notice-border: #9e6a03;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }
  .wrap {
    max-width: 1120px;
    margin: 0 auto;
    padding: 32px 20px 64px;
  }
  header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: baseline;
    gap: 8px 16px;
    margin-bottom: 20px;
    padding-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }
  h1 { margin: 0; font-size: 1.75rem; letter-spacing: -0.02em; }
  h2 { margin: 36px 0 12px; font-size: 1.25rem; letter-spacing: -0.01em; }
  h3 { margin: 0 0 12px; font-size: 0.98rem; color: var(--text); }
  .lead { margin: 0 0 14px; color: var(--text); max-width: 78ch; }
  .muted { color: var(--muted); }
  .small { font-size: 0.85rem; }
  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 12px;
    margin: 14px 0 18px;
  }
  .mini-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 12px;
  }
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 16px;
  }
  .card-label {
    font-size: 0.78rem;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }
  .card-value {
    font-size: 1.55rem;
    font-weight: 700;
    margin: 4px 0 2px;
    font-variant-numeric: tabular-nums;
  }
  .card-sub { font-size: 0.8rem; color: var(--muted); }
  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px 18px;
    margin: 14px 0;
  }
  .artifact-strip { margin-top: 14px; }
  .two-col {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
    gap: 14px;
  }
  .stack-bar {
    display: flex;
    height: 14px;
    border-radius: 999px;
    overflow: hidden;
    border: 1px solid var(--border);
    background: var(--bg);
  }
  .stack-seg { height: 100%; }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 14px;
    margin-top: 10px;
    font-size: 0.84rem;
  }
  .legend-item { display: inline-flex; align-items: center; gap: 6px; }
  .swatch {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 3px;
    margin-right: 6px;
    vertical-align: middle;
  }
  .legend-item .swatch { margin-right: 0; }
  .bar-row { margin: 10px 0; }
  .bar-meta {
    display: flex;
    justify-content: space-between;
    gap: 10px;
    font-size: 0.88rem;
    margin-bottom: 4px;
  }
  .bar-name { font-weight: 600; }
  .bar-sub { font-weight: 400; color: var(--muted); font-size: 0.82rem; }
  .bar-val {
    color: var(--muted);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .bar-track {
    height: 8px;
    border-radius: 999px;
    background: var(--bg);
    overflow: hidden;
  }
  .bar-fill { height: 100%; border-radius: 999px; }
  .table-wrap {
    overflow-x: auto;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    margin: 14px 0;
  }
  .panel .table-wrap { border: 0; margin: 0; }
  table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
  th, td {
    padding: 9px 12px;
    text-align: left;
    border-bottom: 1px solid var(--border);
  }
  tr:last-child td { border-bottom: 0; }
  th {
    font-size: 0.78rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--muted);
  }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.83rem;
  }
  .checklist { list-style: none; padding: 0; margin: 0; }
  .checklist li {
    display: flex;
    gap: 10px;
    align-items: flex-start;
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
  }
  .checklist li:last-child { border-bottom: 0; }
  .badge {
    flex: 0 0 auto;
    font-size: 0.72rem;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 999px;
    margin-top: 2px;
  }
  .badge-yes { background: var(--yes-bg); color: var(--yes-fg); }
  .badge-no { background: var(--no-bg); color: var(--no-fg); }
  .pills { display: flex; flex-wrap: wrap; gap: 8px; }
  .pill {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 0.82rem;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  }
  .notice {
    background: var(--notice-bg);
    border: 1px solid var(--notice-border);
    border-radius: 10px;
    padding: 12px 14px;
    font-size: 0.9rem;
  }
  .chart { width: 100%; height: auto; display: block; }
  .svg-axis { stroke: var(--border); stroke-width: 1; }
  .svg-lbl, .svg-y, .svg-val {
    fill: var(--muted);
    font-size: 10px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }
  .svg-lbl, .svg-val { text-anchor: middle; }
  .svg-y { text-anchor: end; }
  footer {
    margin-top: 40px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
    font-size: 0.82rem;
    color: var(--muted);
  }"""


def _esc(value: str) -> str:
    """Escape HTML special characters including quotes."""
    return html.escape(value, quote=True)


def _layer_color(layer: str) -> str:
    """Return the bar fill hex color for a PostgreSQL warehouse layer."""
    return {
        "ingest": "#e38c00",
        "staging": "#3178c6",
        "intermediate": "#663399",
        "marts": "#2da44e",
        "analytics": "#cf222e",
        "seeds": "#8b949e",
        "system": "#6e7781",
    }.get(layer, "#8b949e")


def _render_card(label: str, value: str, sub: str) -> str:
    """Render one metric summary card."""
    return (
        '<div class="card">'
        f'<div class="card-label">{_esc(label)}</div>'
        f'<div class="card-value">{_esc(value)}</div>'
        f'<div class="card-sub">{_esc(sub)}</div>'
        "</div>"
    )


def _render_bar_row(
    label: str,
    value_label: str,
    pct: float,
    color: str,
    sub: str = "",
) -> str:
    """Render one horizontal proportional progress bar row."""
    width = max(min(pct, 100.0), 0.5 if pct > 0 else 0.0)
    sub_html = f'<span class="bar-sub">{_esc(sub)}</span>' if sub else ""
    return (
        '<div class="bar-row">'
        f'<div class="bar-meta"><span class="bar-name">{_esc(label)}{sub_html}</span>'
        f'<span class="bar-val">{_esc(value_label)}</span></div>'
        '<div class="bar-track">'
        f'<div class="bar-fill" style="width:{width:.2f}%;background:{color}"></div>'
        "</div></div>"
    )


def _render_stacked_language_bar(status: RepoStatus) -> str:
    """Render the GitHub-style stacked language bar and color legend."""
    segments: list[str] = []
    legend: list[str] = []
    total = max(status.code_lines, 1)
    for lang in status.languages:
        pct = (lang.code_lines / total) * 100
        if pct < 0.4:
            continue
        color = LANGUAGE_COLORS.get(lang.language, "#8b949e")
        title = f"{lang.language}: {_fmt_int(lang.code_lines)} code lines ({pct:.1f}%)"
        segments.append(
            f'<div class="stack-seg" style="width:{pct:.2f}%;background:{color}"'
            f' title="{_esc(title)}"></div>'
        )
        legend.append(
            '<span class="legend-item">'
            f'<i class="swatch" style="background:{color}"></i>'
            f"{_esc(lang.language)} <strong>{pct:.1f}%</strong></span>"
        )
    return (
        f'<div class="stack-bar">{"".join(segments)}</div>'
        f'<div class="legend">{"".join(legend)}</div>'
    )


def _render_svg_bar_chart(
    items: Sequence[tuple[str, int]],
    *,
    width: int = 640,
    height: int = 180,
    color: str = "#3178c6",
    label_every: int = 1,
    aria_label: str = "Bar chart",
) -> str:
    """Render an inline responsive SVG bar chart with hover tooltips."""
    if not items:
        return '<p class="muted">No data.</p>'
    pad_l, pad_r, pad_t, pad_b = 34, 10, 18, 28
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    max_val = max((v for _, v in items), default=1) or 1
    n = len(items)
    slot = plot_w / n
    bar_w = max(slot * 0.68, 2.0)

    bars: list[str] = []
    for idx, (label, val) in enumerate(items):
        x = pad_l + idx * slot + (slot - bar_w) / 2
        h = (val / max_val) * plot_h
        y = pad_t + plot_h - h
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}"'
            f' rx="3" fill="{color}"><title>{_esc(label)}: {val}</title></rect>'
        )
        if val > 0 and n <= 12:
            bars.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{max(y - 4, 11):.1f}"'
                f' class="svg-val">{val}</text>'
            )
        if idx % label_every == 0 or idx == n - 1:
            bars.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{height - 8}"'
                f' class="svg-lbl">{_esc(label)}</text>'
            )

    axis = (
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{width - pad_r}"'
        f' y2="{pad_t + plot_h}" class="svg-axis" />'
        f'<text x="{pad_l - 6}" y="{pad_t + 4}" class="svg-y">{max_val}</text>'
        f'<text x="{pad_l - 6}" y="{pad_t + plot_h}" class="svg-y">0</text>'
    )
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart"'
        f' role="img" aria-label="{_esc(aria_label)}">'
        f"{axis}{''.join(bars)}</svg>"
    )
