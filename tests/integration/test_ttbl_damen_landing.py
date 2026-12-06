"""Integration tests for ``ingest_ttbl_damen`` landers and pending queues."""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.ttbl_damen.land import (
    GroupKey,
    GroupTarget,
    land_group_raw,
    land_group_targets,
    land_groups_chunk,
    land_match_raw,
    land_matches_chunk,
)
from tt_stats.ttbl_damen.matches import pending_matches
from tt_stats.ttbl_damen.schedule import pending_groups

pytestmark = pytest.mark.integration

_SHA_A = hashlib.sha256(b"damen-payload-a").hexdigest()
_SHA_B = hashlib.sha256(b"damen-payload-b").hexdigest()


def test_land_group_targets_upserts_and_scopes_current_season_per_comp(
    db_connection: Connection[Any],
) -> None:
    assert land_group_targets(db_connection, []) == 0

    initial = [
        GroupTarget(
            "2025-2026",
            "g-liga-old",
            "25-26",
            "ligen",
            "1-bl",
            "1. Bundesliga Damen",
            "RegularSeason",
            True,
        ),
        GroupTarget(
            "2025-2026",
            "g-pokal-cur",
            "25-26",
            "pokalspiele",
            "pokal",
            "DTTB-Pokal Damen Final Four",
            "PokalFinalFour",
            True,
        ),
    ]
    assert (
        land_group_targets(
            db_connection,
            initial,
            current_seasons={"ligen": "2025-2026", "pokalspiele": "2025-2026"},
        )
        == 2
    )

    first_row = db_connection.execute(
        """
        SELECT first_seen_at, last_seen_at
        FROM ingest_ttbl_damen.group_targets
        WHERE season = '2025-2026' AND group_id = 'g-liga-old';
        """
    ).fetchone()
    assert first_row is not None

    # Updating ligen to 2026-2027 must flip ligen 2025-2026 off, without touching pokal.
    updated = [
        GroupTarget(
            "2026-2027",
            "g-liga-new",
            "26-27",
            "ligen",
            "1-bl",
            "1. Bundesliga Damen",
            "RegularSeason",
            True,
        ),
        GroupTarget(
            "2025-2026",
            "g-liga-old",
            "25-26",
            "ligen",
            "1-bl-updated",
            "1. Bundesliga Damen (Updated)",
            "RegularSeason",
            False,
        ),
    ]
    assert (
        land_group_targets(
            db_connection,
            updated,
            current_seasons={"ligen": "2026-2027"},
        )
        == 2
    )

    rows = db_connection.execute(
        """
        SELECT
            season,
            group_id,
            group_slug,
            is_current_season,
            first_seen_at,
            last_seen_at
        FROM ingest_ttbl_damen.group_targets
        ORDER BY season DESC, group_id;
        """
    ).fetchall()
    by_id = {(r["season"], r["group_id"]): r for r in rows}
    assert by_id[("2026-2027", "g-liga-new")]["is_current_season"] is True
    assert by_id[("2025-2026", "g-liga-old")]["is_current_season"] is False
    assert by_id[("2025-2026", "g-liga-old")]["group_slug"] == "1-bl-updated"
    assert (
        by_id[("2025-2026", "g-liga-old")]["first_seen_at"]
        == first_row["first_seen_at"]
    )
    assert (
        by_id[("2025-2026", "g-liga-old")]["last_seen_at"] >= first_row["last_seen_at"]
    )
    assert by_id[("2025-2026", "g-pokal-cur")]["is_current_season"] is True

    # Partial historical upsert must not clear current season flags.
    assert (
        land_group_targets(
            db_connection,
            [
                GroupTarget(
                    "2024-2025",
                    "g-liga-hist",
                    "24-25",
                    "ligen",
                    "1-bl",
                    "1. Bundesliga Damen",
                    "RegularSeason",
                    False,
                )
            ],
            current_seasons={"ligen": "2099-2100"},
        )
        == 1
    )
    current_liga = db_connection.execute(
        """
        SELECT season
        FROM ingest_ttbl_damen.group_targets
        WHERE competition_type = 'ligen' AND is_current_season;
        """
    ).fetchall()
    assert [r["season"] for r in current_liga] == ["2026-2027"]

    with pytest.raises(ValueError, match="Invalid group_type"):
        land_group_targets(
            db_connection,
            [
                GroupTarget(
                    "2025-2026",
                    "bad",
                    "25-26",
                    "ligen",
                    "slug",
                    "Name",
                    "PokalFinalFour",
                    False,
                )
            ],
        )


def test_land_groups_chunk_empty_overwrite_guard_and_pending_groups(
    db_connection: Connection[Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl_damen.land")
    now = datetime.now(tz=UTC)

    land_group_targets(
        db_connection,
        [
            GroupTarget(
                "2026-2027",
                "g-cur",
                "26-27",
                "ligen",
                "1-bl",
                "1. Bundesliga Damen",
                "RegularSeason",
                True,
            ),
            GroupTarget(
                "2025-2026",
                "g-25",
                "25-26",
                "ligen",
                "1-bl",
                "1. Bundesliga Damen",
                "RegularSeason",
                False,
            ),
            GroupTarget(
                "2024-2025",
                "g-24",
                "24-25",
                "ligen",
                "1-bl",
                "1. Bundesliga Damen",
                "RegularSeason",
                False,
            ),
            GroupTarget(
                "2026-2027",
                "g-pokal",
                "26-27",
                "pokalspiele",
                "pokal",
                "DTTB-Pokal Damen Final Four",
                "PokalFinalFour",
                True,
            ),
        ],
        current_seasons={"ligen": "2026-2027", "pokalspiele": "2026-2027"},
    )

    # Default pending_groups includes both ligen and pokalspiele, current first.
    queue = pending_groups(db_connection)
    assert [
        (k.season, k.group_id, k.competition_type, reason) for k, reason in queue
    ] == [
        ("2026-2027", "g-cur", "ligen", "current"),
        ("2026-2027", "g-pokal", "pokalspiele", "current"),
        ("2025-2026", "g-25", "ligen", "new"),
        ("2024-2025", "g-24", "ligen", "new"),
    ]
    assert [
        k.group_id for k, _ in pending_groups(db_connection, competition_type="ligen")
    ] == ["g-cur", "g-25", "g-24"]
    assert [
        k.group_id
        for k, _ in pending_groups(db_connection, competition_type="pokalspiele")
    ] == ["g-pokal"]
    with pytest.raises(ValueError, match="Invalid competition_type"):
        pending_groups(db_connection, competition_type="other")
    assert len(pending_groups(db_connection, limit=2)) == 2
    assert [
        k.group_id for k, _ in pending_groups(db_connection, seasons=["2024-2025"])
    ] == ["g-24"]

    k_cur = GroupKey("2026-2027", "g-cur", "26-27", "ligen", "1-bl", "RegularSeason")
    land_group_raw(
        db_connection,
        FetchSummary(
            k_cur, 200, 4, _SHA_A, now - timedelta(hours=1), None, reason="current"
        ),
        {"data": {"meetings": [{"2026-09-01": [{"meeting_id": "10"}]}]}},
    )
    # Empty overwrite must be blocked and logged.
    land_groups_chunk(
        db_connection,
        [
            (
                FetchSummary(k_cur, 200, 0, _SHA_B, now, None, reason="current"),
                {"data": {"meetings": []}},
            )
        ],
    )

    stored = db_connection.execute(
        """
        SELECT received_count, payload_sha256
        FROM ingest_ttbl_damen.groups_raw
        WHERE season = '2026-2027' AND group_id = 'g-cur';
        """
    ).fetchone()
    assert stored == {"received_count": 4, "payload_sha256": _SHA_A}
    assert any(
        rec.message == "ttbl_damen_group_empty_overwrite_blocked"
        for rec in caplog.records
    )


def test_land_matches_chunk_preserves_state_blocks_empty_and_pending_matches(
    db_connection: Connection[Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl_damen.land")
    now = datetime.now(tz=UTC)

    land_group_targets(
        db_connection,
        [
            GroupTarget(
                "2025-2026",
                "g-liga",
                "25-26",
                "ligen",
                "1-bl",
                "1. Bundesliga Damen",
                "RegularSeason",
                False,
            ),
            GroupTarget(
                "2025-2026",
                "g-pokal",
                "25-26",
                "pokalspiele",
                "pokal",
                "DTTB-Pokal Damen Final Four",
                "PokalFinalFour",
                False,
            ),
        ],
    )
    k_liga = GroupKey("2025-2026", "g-liga", "25-26", "ligen", "1-bl", "RegularSeason")
    k_pokal = GroupKey(
        "2025-2026", "g-pokal", "25-26", "pokalspiele", "pokal", "PokalFinalFour"
    )
    land_groups_chunk(
        db_connection,
        [
            (
                FetchSummary(k_liga, 200, 2, _SHA_A, now, None, reason="new"),
                {
                    "data": {
                        "meetings": [
                            {
                                "2025-09-21": [
                                    {"meeting_id": "101", "state": "done"},
                                    {"meeting_id": "102", "state": "done"},
                                ]
                            }
                        ]
                    }
                },
            ),
            (
                FetchSummary(k_pokal, 200, 1, _SHA_B, now, None, reason="new"),
                {
                    "data": {
                        "meetings": [
                            {
                                "3": [
                                    {
                                        "meeting_id": "201",
                                        "state": None,
                                        "is_meeting_complete": True,
                                    }
                                ]
                            }
                        ]
                    }
                },
            ),
        ],
    )

    # Default pending_matches includes both ligen and pokalspiele and respects filters.
    queue = pending_matches(db_connection)
    assert [(k.meeting_id, k.competition_type) for k, _ in queue] == [
        ("101", "ligen"),
        ("102", "ligen"),
        ("201", "pokalspiele"),
    ]
    assert [
        k.meeting_id
        for k, _ in pending_matches(db_connection, competition_type="ligen")
    ] == ["101", "102"]
    assert [
        k.meeting_id
        for k, _ in pending_matches(db_connection, competition_type="pokalspiele")
    ] == ["201"]
    with pytest.raises(ValueError, match="Invalid competition_type"):
        pending_matches(db_connection, competition_type="other")
    assert [k.meeting_id for k, _ in pending_matches(db_connection, limit=1)] == ["101"]
    assert pending_matches(db_connection, seasons=["2024-2025"]) == []

    m_101 = queue[0][0]
    land_match_raw(
        db_connection,
        FetchSummary(
            m_101, 200, 10, _SHA_A, now - timedelta(minutes=10), None, reason="new"
        ),
        {"meetingId": "101", "meetingReport": {"meeting_state": None, "match": []}},
    )
    # Empty overwrite must be blocked.
    land_matches_chunk(
        db_connection,
        [
            (
                FetchSummary(m_101, 200, 0, _SHA_B, now, None, reason="new"),
                {"meetingId": "101", "meetingReport": {"match": []}},
            )
        ],
    )

    stored = db_connection.execute(
        """
        SELECT meeting_state, received_count, payload_sha256
        FROM ingest_ttbl_damen.matches_raw
        WHERE meeting_id = '101';
        """
    ).fetchone()
    assert stored == {
        "meeting_state": "done",
        "received_count": 10,
        "payload_sha256": _SHA_A,
    }
    assert any(
        rec.message == "ttbl_damen_match_empty_overwrite_blocked"
        for rec in caplog.records
    )
    assert [k.meeting_id for k, _ in pending_matches(db_connection)] == ["102", "201"]
