"""Shared pytest fixtures.

Integration tests are pinned to a dedicated ``tt_stats_test`` database so that
fixture rows can be truncated without ever touching collected data. The database
is created by ``db/init/000_create_test_db.sql`` on a fresh container; the
header of that file documents the one-line ``psql`` command for a container
that already exists.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any, NoReturn

import psycopg
import pytest
from psycopg import Connection
from psycopg.conninfo import conninfo_to_dict
from pydantic import ValidationError

from tt_stats.core.config import Settings, get_settings
from tt_stats.core.db import get_connection


def is_ci() -> bool:
    """Return True when running inside a CI environment (e.g. GitHub Actions)."""
    return os.environ.get("CI", "").strip().lower() in {"1", "true", "yes"}


def skip_or_fail_db(message: str) -> NoReturn:
    """Fail loudly in CI when the database is unavailable, skip locally."""
    if is_ci():
        pytest.fail(message)
    pytest.skip(message)


def _database_name(dsn: str) -> str | None:
    """Return the ``dbname`` of a connection string, if it parses."""
    try:
        value = conninfo_to_dict(dsn).get("dbname")
    except psycopg.Error:
        return None
    return None if value is None else str(value)


@pytest.fixture(scope="session")
def test_settings() -> Iterator[Settings]:
    """Settings pinned to the isolated integration-test database.

    The pin is applied to ``DATABASE_URL`` rather than by patching
    ``get_connection``, because application code opens its own connections
    through the cached settings. Pinning the environment keeps those calls on
    the test database too, and survives a test that clears the settings cache.

    The fixture fails rather than skips when the resolved test database is the
    same one the application uses: silently testing against ``tt_stats`` is the
    failure mode this whole arrangement exists to prevent.
    """
    try:
        settings = Settings()  # pyright: ignore[reportCallIssue]
    except ValidationError as error:
        skip_or_fail_db(f"Database settings are incomplete: {error}")

    application_db = _database_name(settings.dsn)
    test_db = _database_name(settings.test_dsn)
    if test_db is not None and test_db == application_db:
        pytest.fail(
            "Refusing to run tests against the application database "
            f"{test_db!r}; set TEST_DATABASE_NAME or TEST_DATABASE_URL.",
        )

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("DATABASE_URL", settings.test_dsn)
    # JIT compiles big queries before running them, which takes seconds on tiny
    # test tables. It changes speed only, never results.
    monkeypatch.setenv("PGOPTIONS", "-c jit=off")
    get_settings.cache_clear()
    try:
        yield Settings()  # pyright: ignore[reportCallIssue]
    finally:
        get_settings.cache_clear()
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.fixture
def db_connection(test_settings: Settings) -> Iterator[Connection[Any]]:
    """Yield an autocommit connection bound strictly to the test database.

    ``autocommit=True`` matches how the production runners own connections so
    explicit ``with connection.transaction():`` blocks inside landers and
    ``record_run`` commit or roll back independently.
    """
    with get_connection(settings=test_settings, autocommit=True) as connection:
        yield connection
