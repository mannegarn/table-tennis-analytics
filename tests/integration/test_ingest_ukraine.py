"""Integration tests for ``ingest_ukraine`` tables, views, landers, and cooldowns."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.clients.ukraine_api import serialize_ukraine_json_bytes
from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_UKRAINE_PLAYER_OVERVIEW,
    ENDPOINT_UKRAINE_TOURNAMENT,
)
from tt_stats.ukraine.land import (
    PlayerKey,
    land_players_chunk,
    land_tournament_targets,
    land_tournaments_chunk,
)
from tt_stats.ukraine.players import pending_players
from tt_stats.ukraine.tournaments import pending_tournaments

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _summary[KeyT](
    key: KeyT,
    *,
    received_count: int = 1,
    sha: str = _SHA_A,
    fetched_at: datetime | None = None,
    facts: dict[str, Any] | None = None,
) -> FetchSummary[KeyT]:
    return FetchSummary(
        key=key,
        reason="new",
        status_code=200,
        received_count=received_count,
        payload_sha256=sha,
        fetched_at=fetched_at or datetime.now(tz=UTC),
        error=None,
        facts=facts or {},
    )


def _sample_tournament_payload(
    *,
    slug: str = "men-championship-2026",
    tid: str = "T-1",
    series_slug: str = "men-championship",
    start_iso: str = "2026-03-09T22:00:00Z",
    end_iso: str | None = "2026-03-14T22:00:00Z",
    player_id: str = "P-1",
    player_slug: str = "tretiak-nazar-2004",
    scored_matches: int = 1,
) -> dict[str, Any]:
    matches = [
        {"id": f"M-{i}", "pointsA": 3, "pointsX": 1, "isCloned": False}
        for i in range(scored_matches)
    ]
    return {
        "id": tid,
        "slug": slug,
        "name": "Championship",
        "start": start_iso,
        "end": end_iso,
        "series": {
            "slug": series_slug,
            "name": "Series",
            "isAgeRestricted": False,
        },
        "competitors": [
            {
                "player": {
                    "id": player_id,
                    "slug": player_slug,
                    "name": "Tretiak Nazar",
                }
            }
        ],
        "stages": [{"id": "S-1", "draws": [{"id": "D-1", "matches": matches}]}],
    }


def test_ukraine_discovery_deactivation_and_empty_overwrite_guard(
    db_connection: Connection[Any],
) -> None:
    """Deactivated targets stay inactive; empty payloads never overwrite real."""
    assert (
        land_tournament_targets(
            db_connection,
            ["men-championship-2026", "super-league-2021"],
        )
        == 2
    )

    # Exclude pre-2021 tournament via land_tournaments_chunk
    excluded = _summary(
        "super-league-2021",
        received_count=0,
        facts={"excluded_reason": "before_start_year:2020-10-11"},
    )
    assert land_tournaments_chunk(db_connection, [(excluded, {"id": "OLD"})]) == []

    # Re-running discovery must preserve is_active = FALSE on excluded targets
    land_tournament_targets(
        db_connection,
        ["men-championship-2026", "super-league-2021"],
    )
    rows = {
        r["tournament_slug"]: r
        for r in db_connection.execute(
            "SELECT tournament_slug, is_active, exclusion_reason "
            "FROM ingest_ukraine.tournament_targets"
        ).fetchall()
    }
    assert rows["men-championship-2026"]["is_active"] is True
    assert rows["super-league-2021"]["is_active"] is False
    assert rows["super-league-2021"]["exclusion_reason"] == (
        "before_start_year:2020-10-11"
    )

    # Land populated tournament, then verify empty payload is blocked
    real_payload = _sample_tournament_payload(scored_matches=2)
    blocked = land_tournaments_chunk(
        db_connection,
        [(_summary("men-championship-2026", received_count=2), real_payload)],
    )
    assert blocked == []

    empty_payload = _sample_tournament_payload(scored_matches=0)
    blocked2 = land_tournaments_chunk(
        db_connection,
        [
            (
                _summary("men-championship-2026", received_count=0, sha=_SHA_B),
                empty_payload,
            )
        ],
    )
    assert blocked2 == ["men-championship-2026"]

    stored = db_connection.execute(
        "SELECT received_count, payload_sha256 "
        "FROM ingest_ukraine.tournaments_raw "
        "WHERE tournament_slug = 'men-championship-2026'"
    ).fetchone()
    assert stored is not None
    assert stored["received_count"] == 2
    assert stored["payload_sha256"] == _SHA_A


def test_tournaments_pending_boundaries_timezone_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    """Verify exact +7/+8 grace boundaries, non-UTC TimeZone, ongoing, and backoff."""
    today_utc = datetime.now(tz=UTC).date()
    d_minus_7 = today_utc - timedelta(days=7)
    d_minus_8 = today_utc - timedelta(days=8)
    d_minus_20 = today_utc - timedelta(days=20)
    d_minus_450 = today_utc - timedelta(days=450)

    slugs = [
        "t-new",
        "t-grace-7",
        "t-settled-8",
        "t-stale-8",
        "t-ongoing",
        "t-empty-active",
        "t-empty-old",
        "t-cooldown",
    ]
    land_tournament_targets(db_connection, slugs)

    now = datetime.now(tz=UTC)
    old_fetch = datetime(
        d_minus_8.year, d_minus_8.month, d_minus_8.day, 12, 0, tzinfo=UTC
    ) - timedelta(days=2)

    land_tournaments_chunk(
        db_connection,
        [
            # Exact +7 boundary: today == effective_end + 7 -> grace_window
            (
                _summary("t-grace-7", received_count=1, fetched_at=now),
                _sample_tournament_payload(
                    slug="t-grace-7",
                    tid="T-G7",
                    start_iso=(d_minus_7 - timedelta(days=2)).isoformat(),
                    end_iso=d_minus_7.isoformat(),
                ),
            ),
            # Exact +8 boundary fetched after +7 -> settled (not pending)
            (
                _summary("t-settled-8", received_count=1, fetched_at=now),
                _sample_tournament_payload(
                    slug="t-settled-8",
                    tid="T-S8",
                    start_iso=(d_minus_8 - timedelta(days=2)).isoformat(),
                    end_iso=d_minus_8.isoformat(),
                ),
            ),
            # Exact +8 boundary fetched before +7 -> stale_after_end
            (
                _summary("t-stale-8", received_count=1, fetched_at=old_fetch),
                _sample_tournament_payload(
                    slug="t-stale-8",
                    tid="T-ST8",
                    start_iso=(d_minus_8 - timedelta(days=2)).isoformat(),
                    end_iso=d_minus_8.isoformat(),
                ),
            ),
            # Ongoing season (end is NULL, recent start) -> ongoing
            (
                _summary("t-ongoing", received_count=1, fetched_at=now),
                _sample_tournament_payload(
                    slug="t-ongoing",
                    tid="T-ON",
                    start_iso=d_minus_20.isoformat(),
                    end_iso=None,
                ),
            ),
            # Empty active -> empty_retry
            (
                _summary("t-empty-active", received_count=0, fetched_at=now),
                _sample_tournament_payload(
                    slug="t-empty-active",
                    tid="T-EA",
                    start_iso=d_minus_20.isoformat(),
                    end_iso=None,
                    scored_matches=0,
                ),
            ),
            # Empty historical (>400d old, end null) -> NOT pending (no infinite loop)
            (
                _summary("t-empty-old", received_count=0, fetched_at=now),
                _sample_tournament_payload(
                    slug="t-empty-old",
                    tid="T-EO",
                    start_iso=d_minus_450.isoformat(),
                    end_iso=None,
                    scored_matches=0,
                ),
            ),
        ],
    )

    # Put t-cooldown in 1-hour backoff
    db_connection.execute(
        """
        INSERT INTO ingest_ukraine.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at,
            http_status, error
        )
        VALUES (%s, %s, 'failed', %s, %s, 503, 'HTTP 503');
        """,
        (
            ENDPOINT_UKRAINE_TOURNAMENT,
            "t-cooldown",
            now - timedelta(minutes=2),
            now - timedelta(minutes=1),
        ),
    )

    # Verify non-UTC session timezone still produces identical UTC-anchored queue
    db_connection.execute("SET TIME ZONE 'America/Los_Angeles';")
    try:
        queue = dict(pending_tournaments(db_connection))
    finally:
        db_connection.execute("SET TIME ZONE 'UTC';")

    assert queue == {
        "t-new": "new",
        "t-grace-7": "grace_window",
        "t-stale-8": "stale_after_end",
        "t-ongoing": "ongoing",
        "t-empty-active": "empty_retry",
    }
    assert "t-settled-8" not in queue
    assert "t-empty-old" not in queue
    assert "t-cooldown" not in queue


def test_players_pending_slug_update_refresh_and_empty_overwrite(
    db_connection: Connection[Any],
) -> None:
    """Verify players_pending reasons (new, slug_updated, refresh_90d) and guard."""
    today_utc = datetime.now(tz=UTC).date()
    recent_date = (today_utc - timedelta(days=30)).isoformat()
    old_date = (today_utc - timedelta(days=500)).isoformat()
    now = datetime.now(tz=UTC)
    old_95d = now - timedelta(days=95)

    land_tournament_targets(db_connection, ["t-old", "t-new"])
    t_old = {
        **_sample_tournament_payload(
            slug="t-old",
            tid="T-OLD",
            start_iso=old_date,
            end_iso=old_date,
        ),
        "competitors": [
            {"player": {"id": "P-RENAMED", "slug": "old-slug-2000", "name": "Old"}},
            {"player": {"id": "P-OLD-NOITTF", "slug": "old-noittf-1990", "name": "X"}},
        ],
    }
    t_new = {
        **_sample_tournament_payload(
            slug="t-new",
            tid="T-NEW",
            start_iso=recent_date,
            end_iso=recent_date,
        ),
        "competitors": [
            {"player": {"id": "P-NEW", "slug": "new-player-2005", "name": "New"}},
            {"player": {"id": "P-RENAMED", "slug": "new-slug-2000", "name": "New"}},
            {"player": {"id": "P-REFRESH", "slug": "ref-player-2004", "name": "Ref"}},
            {"player": {"id": "P-HASITTF", "slug": "ittf-player-2001", "name": "Ittf"}},
        ],
    }
    land_tournaments_chunk(
        db_connection,
        [
            (_summary("t-old", received_count=1, fetched_at=now), t_old),
            (_summary("t-new", received_count=1, fetched_at=now), t_new),
        ],
    )

    land_players_chunk(
        db_connection,
        [
            (
                _summary(
                    PlayerKey("P-RENAMED", "old-slug-2000"),
                    received_count=1,
                    fetched_at=now,
                ),
                {"slug": "old-slug-2000", "name": "Old", "ratings": []},
            ),
            (
                _summary(
                    PlayerKey("P-REFRESH", "ref-player-2004"),
                    received_count=1,
                    fetched_at=old_95d,
                ),
                {"slug": "ref-player-2004", "name": "Ref", "ratings": []},
            ),
            (
                _summary(
                    PlayerKey("P-HASITTF", "ittf-player-2001"),
                    received_count=1,
                    fetched_at=old_95d,
                ),
                {
                    "slug": "ittf-player-2001",
                    "name": "Ittf",
                    "ratings": [
                        {
                            "type": "ittf_youth",
                            "key": "https://worldtabletennis.com/playerDescription?playerId=202032",
                        }
                    ],
                },
            ),
            (
                _summary(
                    PlayerKey("P-OLD-NOITTF", "old-noittf-1990"),
                    received_count=1,
                    fetched_at=old_95d,
                ),
                {"slug": "old-noittf-1990", "name": "X", "ratings": []},
            ),
        ],
    )

    queue = {
        k.player_id: (k.player_slug, reason)
        for k, reason in pending_players(db_connection)
    }
    assert queue == {
        "P-NEW": ("new-player-2005", "new"),
        "P-RENAMED": ("new-slug-2000", "slug_updated"),
        "P-REFRESH": ("ref-player-2004", "refresh_90d"),
    }
    # Player with ITTF ID and player inactive >365d are settled
    assert "P-HASITTF" not in queue
    assert "P-OLD-NOITTF" not in queue

    # Cooldown suppresses P-NEW after failure
    db_connection.execute(
        """
        INSERT INTO ingest_ukraine.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at,
            http_status, error
        )
        VALUES (%s, %s, 'failed', %s, %s, 500, 'HTTP 500');
        """,
        (
            ENDPOINT_UKRAINE_PLAYER_OVERVIEW,
            "P-NEW",
            now - timedelta(minutes=2),
            now - timedelta(minutes=1),
        ),
    )
    queue_after_fail = {k.player_id for k, _ in pending_players(db_connection)}
    assert "P-NEW" not in queue_after_fail

    # Empty player overview never overwrites populated row
    blocked = land_players_chunk(
        db_connection,
        [
            (
                _summary(
                    PlayerKey("P-HASITTF", "ittf-player-2001"),
                    received_count=0,
                    sha=_SHA_B,
                ),
                {"slug": "ittf-player-2001", "name": ""},
            )
        ],
    )
    assert blocked == [PlayerKey("P-HASITTF", "ittf-player-2001")]
    assert json.loads(serialize_ukraine_json_bytes({"ok": True})) == {"ok": True}
