"""Focused read-only warehouse, dbt metadata, and corrections query modules.

Each submodule owns one slice of the local Review UI's read path without ever
writing to PostgreSQL. `tt_stats.review_ui.data` re-exports their public and
test-imported symbols as a single stable facade for routes, actions, and tests.
"""
