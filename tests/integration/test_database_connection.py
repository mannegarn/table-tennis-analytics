"""Integration test: the test warehouse is reachable and usable.

Runs against the isolated ``tt_stats_test`` database. The fixtures in
``tests/integration/conftest.py`` skip the suite when PostgreSQL is not
reachable, so the default test run stays green on a machine without Docker.

Run explicitly with:
    make test-integration
"""

from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core import db

pytestmark = pytest.mark.integration


def test_select_one(db_connection: Connection[Any]) -> None:
    row = db_connection.execute("SELECT 1 AS one;").fetchone()
    assert row == {"one": 1}


def test_public_schema_exists(db_connection: Connection[Any]) -> None:
    row = db_connection.execute(
        """
        SELECT 1 AS one
        FROM information_schema.schemata
        WHERE schema_name = 'public';
        """
    ).fetchone()
    assert row == {"one": 1}


def test_check_connection_and_main_succeed_against_test_db(
    test_settings: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = test_settings
    assert db.check_connection() is True
    assert db.main() == 0
    assert "Database connection OK" in capsys.readouterr().out


def test_check_connection_and_main_return_false_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("db unavailable")

    monkeypatch.setattr(db, "configure_logging", lambda: None)
    monkeypatch.setattr(db, "get_connection", _fail)
    assert db.check_connection() is False
    assert db.main() == 1
