"""Focused building blocks for the pipeline health report.

External callers should import public types and helpers from
``tt_stats.health_report``. Internally, the work is split across:
- ``models``: default file paths, source lists, and immutable report dataclasses
- ``formatting``: UTC date formatting, Markdown table escaping, and DOB checks
- ``csv_checks``: readers for legacy seed CSVs and the identity review CSV
- ``dbt_checks``: dbt artifact parsers, SQL row samplers, and warnings CSV export
- ``warehouse_checks``: read-only PostgreSQL queries for ingest and sponsor state
- ``render``: section-by-section Markdown builders for ``logs/health-report.md``
- ``runner``: data orchestration, atomic file writing, and CLI entry point
"""
