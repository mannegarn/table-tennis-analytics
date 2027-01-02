"""Integration tests for ``ingest_china`` landers, overwrite guards, and queues."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.china.discover import select_catalog_targets
from tt_stats.china.events import pending_events
from tt_stats.china.land import (
    EventKey,
    PlayerSlugKey,
    land_event_targets,
    land_events_raw,
    land_players_raw,
)
from tt_stats.china.players import pending_players
from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_CHINA_ELEVEN,
    ENDPOINT_CHINA_TAKKYU_TOPIC,
    ENDPOINT_CHINA_TTMEDIA_EVENT,
    ENDPOINT_CHINA_TTMEDIA_PLAYER,
    ENDPOINT_CHINA_XAVIRU,
    STATUS_FAILED,
    RunRecord,
    record_run,
    record_runs,
)

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def test_china_event_landing_empty_overwrite_guard_and_pending_queues(
    db_connection: Connection[Any],
) -> None:
    """Events and players land cleanly, empty replies never overwrite real data,
    and pending views surface linked slugs and respect cooldowns.
    """
    targets = select_catalog_targets(["2025_national_games_adult", "2025_cttsl_men"])
    assert land_event_targets(db_connection, targets) == 2

    # Both newly registered targets appear in events_pending as 'new'.
    q1 = pending_events(db_connection)
    assert {k.event_key for k, _ in q1} == {
        "2025_national_games_adult",
        "2025_cttsl_men",
    }
    assert all(reason == "new" for _, reason in q1)

    cttsl_key = EventKey(
        event_key="2025_cttsl_men",
        upstream_source="tabletennis_media",
        competition_type="cttsl",
        gender_scope="M",
        source_identifier="2025-chinese-super-league",
        is_first_to_8_games=False,
        effective_end_date=date(2025, 12, 28),
    )
    now = datetime.now(UTC)
    good_payload = {
        "upstream_source": "tabletennis_media",
        "parser_version": 1,
        "ties": [],
        "matches": [
            {
                "source_match_id": "2025_cttsl_men:F:m1",
                "p1_source_player_id": "ttm:wang-chuqin",
                "p2_source_player_id": "ttm:xiang-peng",
                "overall_score_raw": "3-1",
            }
        ],
        "players": [],
        "linked_player_slugs": ["wang-chuqin", "xiang-peng"],
    }
    blocked = land_events_raw(
        db_connection,
        FetchSummary(
            key=cttsl_key,
            status_code=200,
            received_count=1,
            payload_sha256=_SHA_A,
            fetched_at=now,
            error=None,
        ),
        good_payload,
    )
    assert blocked == []

    # An empty download (0 matches) must NEVER replace real landed data.
    empty_blocked = land_events_raw(
        db_connection,
        FetchSummary(
            key=cttsl_key,
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=5),
            error=None,
        ),
        {
            "upstream_source": "tabletennis_media",
            "parser_version": 1,
            "ties": [],
            "matches": [],
            "players": [],
            "linked_player_slugs": [],
        },
    )
    assert empty_blocked == [cttsl_key]

    row = db_connection.execute(
        "SELECT received_count, payload_sha256 FROM ingest_china.events_raw "
        "WHERE event_key = '2025_cttsl_men';"
    ).fetchone()
    assert row == {"received_count": 1, "payload_sha256": _SHA_A}

    # players_pending immediately derives linked_player_slugs from events_raw.
    pq = pending_players(db_connection)
    assert [(k.player_slug, r) for k, r in pq] == [
        ("wang-chuqin", "new"),
        ("xiang-peng", "new"),
    ]

    # Land one player profile and verify bio-count + empty-overwrite protection.
    p_key = PlayerSlugKey(player_slug="wang-chuqin")
    with pytest.raises(ValueError, match="populated bio field count"):
        land_players_raw(
            db_connection,
            FetchSummary(
                key=p_key,
                status_code=200,
                received_count=5,
                payload_sha256=_SHA_A,
                fetched_at=now,
                error=None,
            ),
            {"player_slug": "wang-chuqin", "dob": "2000-05-11"},
        )
    assert (
        land_players_raw(
            db_connection,
            FetchSummary(
                key=p_key,
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_A,
                fetched_at=now,
                error=None,
            ),
            {"player_slug": "wang-chuqin", "dob": "2000-05-11"},
        )
        == []
    )
    assert land_players_raw(
        db_connection,
        FetchSummary(
            key=p_key,
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=5),
            error=None,
        ),
        {"player_slug": "wang-chuqin"},
    ) == [p_key]

    # Cooldown suppresses a recently failed player slug from players_pending.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_CHINA_TTMEDIA_PLAYER,
            entity_key="xiang-peng",
            status=STATUS_FAILED,
            started_at=now,
            http_status=503,
            error="upstream 503",
        ),
        schema="ingest_china",
    )
    assert pending_players(db_connection) == []

    # Cooldown suppresses a failed event too.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_CHINA_TTMEDIA_EVENT,
            entity_key="2025_cttsl_men",
            status=STATUS_FAILED,
            started_at=now,
            http_status=500,
            error="upstream 500",
        ),
        schema="ingest_china",
    )
    remaining = pending_events(db_connection)
    assert [k.event_key for k, _ in remaining] == ["2025_national_games_adult"]


def test_china_pending_views_window_stale_inactive_and_player_refresh(
    db_connection: Connection[Any],
) -> None:
    """Verify active_window, stale_after_end, settled, is_active=false,
    and 90-day player staleness rules in ingest_china pending views.
    """
    today = datetime.now(UTC).date()
    now = datetime.now(UTC)

    # Register four synthetic targets covering every events_pending branch.
    db_connection.execute(
        """
        INSERT INTO ingest_china.event_targets (
            event_key, upstream_source, competition_type, season, event_name,
            gender_scope, source_identifier, start_date, end_date,
            is_current_season, is_active
        ) VALUES
            (
                'test_active_win', 'tabletennis_media', 'cttsl', 2026,
                'Active Window Test', 'M', 'active-win',
                %(active_start)s, %(active_end)s, TRUE, TRUE
            ),
            (
                'test_stale_past', 'tabletennis_media', 'cttsl', 2024,
                'Stale Past Test', 'M', 'stale-past',
                %(past_start)s, %(past_end)s, FALSE, TRUE
            ),
            (
                'test_settled_past', 'tabletennis_media', 'cttsl', 2023,
                'Settled Past Test', 'M', 'settled-past',
                %(past_start)s, %(past_end)s, FALSE, TRUE
            ),
            (
                'test_inactive_evt', 'tabletennis_media', 'cttsl', 2022,
                'Inactive Test', 'M', 'inactive-evt',
                %(past_start)s, %(past_end)s, FALSE, FALSE
            )
        """,
        {
            "active_start": today - timedelta(days=2),
            "active_end": today + timedelta(days=5),
            "past_start": today - timedelta(days=40),
            "past_end": today - timedelta(days=30),
        },
    )

    # Land events_raw rows with targeted fetched_at timestamps:
    # - test_active_win fetched now -> still 'active_window'
    # - test_stale_past fetched before past_end + 7 -> 'stale_after_end'
    # - test_settled_past fetched after past_end + 7 -> settled (not pending)
    # - test_inactive_evt holds a linked slug that must NOT appear in players_pending
    db_connection.execute(
        """
        INSERT INTO ingest_china.events_raw (
            event_key, upstream_source, payload, http_status,
            received_count, payload_sha256, fetched_at
        ) VALUES
            (
                'test_active_win', 'tabletennis_media',
                '{"linked_player_slugs": ["fresh-player", "stale-player"]}'::jsonb,
                200, 1, %(sha)s, %(now_ts)s
            ),
            (
                'test_stale_past', 'tabletennis_media',
                '{"linked_player_slugs": []}'::jsonb,
                200, 1, %(sha)s, %(stale_ts)s
            ),
            (
                'test_settled_past', 'tabletennis_media',
                '{"linked_player_slugs": []}'::jsonb,
                200, 1, %(sha)s, %(settled_ts)s
            ),
            (
                'test_inactive_evt', 'tabletennis_media',
                '{"linked_player_slugs": ["inactive-only-player"]}'::jsonb,
                200, 1, %(sha)s, %(now_ts)s
            )
        """,
        {
            "sha": _SHA_A,
            "now_ts": now,
            "stale_ts": now - timedelta(days=28),
            "settled_ts": now - timedelta(days=5),
        },
    )

    ev_reasons = {k.event_key: r for k, r in pending_events(db_connection)}
    assert ev_reasons == {
        "test_active_win": "active_window",
        "test_stale_past": "stale_after_end",
    }

    # Land players_raw: one fresh (10 days old), one stale (91 days old).
    db_connection.execute(
        """
        INSERT INTO ingest_china.players_raw (
            player_slug, upstream_source, payload, http_status,
            received_count, payload_sha256, fetched_at
        ) VALUES
            (
                'fresh-player', 'tabletennis_media',
                '{"dob": "2000-01-01"}'::jsonb, 200, 1, %(sha)s, %(fresh_ts)s
            ),
            (
                'stale-player', 'tabletennis_media',
                '{"dob": "1999-01-01"}'::jsonb, 200, 1, %(sha)s, %(stale_ts)s
            )
        """,
        {
            "sha": _SHA_A,
            "fresh_ts": now - timedelta(days=10),
            "stale_ts": now - timedelta(days=91),
        },
    )

    pl_reasons = {k.player_slug: r for k, r in pending_players(db_connection)}
    assert pl_reasons == {"stale-player": "stale"}


def test_china_wave2_jp_upstreams_pending_and_cooldown(
    db_connection: Connection[Any],
) -> None:
    """Verify migration 043 admits takkyu_topic and xaviru and wires cooldowns."""
    targets = select_catalog_targets(["2023_cttsl_women", "2025_cttsl_women"])
    assert land_event_targets(db_connection, targets) == 2

    ev_map = {
        k.event_key: (k.upstream_source, r) for k, r in pending_events(db_connection)
    }
    assert ev_map == {
        "2023_cttsl_women": ("takkyu_topic", "new"),
        "2025_cttsl_women": ("xaviru", "new"),
    }

    now = datetime.now(UTC)
    record_runs(
        db_connection,
        [
            RunRecord(
                endpoint=ENDPOINT_CHINA_TAKKYU_TOPIC,
                entity_key="2023_cttsl_women",  # gitleaks:allow
                status=STATUS_FAILED,
                started_at=now - timedelta(seconds=5),
                http_status=503,
                error="upstream busy",
            ),
            RunRecord(
                endpoint=ENDPOINT_CHINA_XAVIRU,
                entity_key="2025_cttsl_women",  # gitleaks:allow
                status=STATUS_FAILED,
                started_at=now - timedelta(seconds=5),
                http_status=503,
                error="upstream busy",
            ),
        ],
        schema="ingest_china",
    )
    assert pending_events(db_connection) == []
    # Neither JP source emits players_pending rows.
    assert pending_players(db_connection) == []

    # Verify migration 043 also admits both upstream_sources into events_raw.
    tkt_key = EventKey(
        event_key="2023_cttsl_women",  # gitleaks:allow
        upstream_source="takkyu_topic",
        competition_type="cttsl",
        gender_scope="F",
        source_identifier="2023-first-stage-w-result|2023-second-stage-result",
        is_first_to_8_games=False,
    )
    xvr_key = EventKey(
        event_key="2025_cttsl_women",  # gitleaks:allow
        upstream_source="xaviru",
        competition_type="cttsl",
        gender_scope="F",
        source_identifier="superleague2025-result",
        is_first_to_8_games=False,
    )
    assert (
        land_events_raw(
            db_connection,
            FetchSummary(
                key=tkt_key,
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_A,
                fetched_at=now,
                error=None,
            ),
            {
                "upstream_source": "takkyu_topic",
                "matches": [{"id": 1}],
                "players": [],
            },
        )
        == []
    )
    assert (
        land_events_raw(
            db_connection,
            FetchSummary(
                key=xvr_key,
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_B,
                fetched_at=now,
                error=None,
            ),
            {
                "upstream_source": "xaviru",
                "matches": [{"id": 2}],
                "players": [],
            },
        )
        == []
    )
    rows = db_connection.execute(
        """
        SELECT event_key, upstream_source
        FROM ingest_china.events_raw
        ORDER BY event_key;
        """
    ).fetchall()
    assert rows == [
        {
            "event_key": "2023_cttsl_women",  # gitleaks:allow
            "upstream_source": "takkyu_topic",
        },
        {
            "event_key": "2025_cttsl_women",  # gitleaks:allow
            "upstream_source": "xaviru",
        },
    ]


def test_china_wave3_eleven_upstream_pending_cooldown_and_empty_guard(
    db_connection: Connection[Any],
) -> None:
    """Verify migration 063 admits eleven, wires china_eleven cooldowns,
    and protects landed data from empty overwrites.
    """
    targets = select_catalog_targets(["2026_all_china_team", "2026_cttsl_women_finals"])
    assert land_event_targets(db_connection, targets) == 2

    ev_map = {
        k.event_key: (k.upstream_source, r) for k, r in pending_events(db_connection)
    }
    assert ev_map == {
        "2026_all_china_team": ("eleven", "new"),
        "2026_cttsl_women_finals": ("eleven", "new"),
    }

    now = datetime.now(UTC)
    team_key = EventKey(
        event_key="2026_all_china_team",
        upstream_source="eleven",
        competition_type="national_championships",
        gender_scope="BOTH",
        source_identifier="team:events/chinese-national-championships-2026",
        is_first_to_8_games=False,
    )
    assert (
        land_events_raw(
            db_connection,
            FetchSummary(
                key=team_key,
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_A,
                fetched_at=now,
                error=None,
            ),
            {"upstream_source": "eleven", "matches": [{"id": 1}], "players": []},
        )
        == []
    )
    assert land_events_raw(
        db_connection,
        FetchSummary(
            key=team_key,
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=5),
            error=None,
        ),
        {"upstream_source": "eleven", "matches": [], "players": []},
    ) == [team_key]

    record_runs(
        db_connection,
        [
            RunRecord(
                endpoint=ENDPOINT_CHINA_ELEVEN,
                entity_key="2026_all_china_team",
                status=STATUS_FAILED,
                started_at=now - timedelta(seconds=5),
                http_status=503,
                error="upstream busy",
            ),
            RunRecord(
                endpoint=ENDPOINT_CHINA_ELEVEN,
                entity_key="2026_cttsl_women_finals",  # gitleaks:allow
                status=STATUS_FAILED,
                started_at=now - timedelta(seconds=5),
                http_status=503,
                error="upstream busy",
            ),
        ],
        schema="ingest_china",
    )
    assert pending_events(db_connection) == []
    assert pending_players(db_connection) == []
