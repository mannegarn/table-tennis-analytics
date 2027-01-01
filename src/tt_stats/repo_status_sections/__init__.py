"""Focused building blocks for the static HTML repository status report.

External callers should import types and functions from ``tt_stats.repo_status``.
Internally, the work is organized across:
- ``models``: file classification tables, colors, and immutable report dataclasses
- ``code_collectors``: line counters, Python AST analyzer, dbt and artifact stats
- ``git_collectors``: tracked file listing, commit history, streaks, and churn
- ``warehouse_collectors``: read-only PostgreSQL catalog size and row estimates
- ``html_primitives``: CSS stylesheet, HTML escaping, cards, bars, and SVG charts
- ``render_html``: section renderers and full HTML document assembly
- ``cli``: top-level snapshot orchestrator and ``tt-repo-status`` CLI entry point
"""
