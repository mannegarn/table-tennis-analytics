"""Integration tests for ``ingest_ettu`` landers, overwrite guards, and queues."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any

import httpx
import pytest
from psycopg import Connection

from tt_stats.core.clients.ettu_api import EttuClient
from tt_stats.core.collector import BLOCKED_LANDING_ERROR, FetchSummary, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import record_runs
from tt_stats.ettu import matches, participants
from tt_stats.ettu.land import (
    CategoryKey,
    CategoryTarget,
    EventKey,
    EventTarget,
    land_category_matches_chunk,
    land_category_matches_raw,
    land_discovery_targets,
    land_event_participants_chunk,
    land_event_participants_raw,
)

pytestmark = pytest.mark.integration

_SHA_1 = "1" * 64
_SHA_2 = "2" * 64
_SHA_3 = "3" * 64


def _dummy_settings() -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    return Settings(**values)


def _make_summary[KeyT](
    key: KeyT,
    *,
    received_count: int,
    sha256: str = _SHA_1,
    fetched_at: datetime | None = None,
    error: str | None = None,
) -> FetchSummary[KeyT]:
    return FetchSummary(
        key=key,
        status_code=200,
        received_count=received_count,
        payload_sha256=sha256,
        fetched_at=fetched_at or datetime.now(tz=UTC),
        error=error,
    )


def test_land_discovery_targets_upserts_and_preserves_non_empty_stages(
    db_connection: Connection[Any],
) -> None:
    assert land_discovery_targets(db_connection, [], []) == (0, 0)

    ev = EventTarget(
        event_id=167,
        competition_family="european_individual_championships",
        event_name="2026 European Individual Championships",
        event_type="T",
        event_status=13,
        start_date=date(2026, 10, 11),
        end_date=date(2026, 10, 18),
        raw_event={"id": 167, "event_status": 13},
    )
    cat = CategoryTarget(
        event_category_id=787,
        event_id=167,
        category_abbr="MS",
        category_name="Men's Singles",
        participant_type_id=1,
        gender_id=1,
        raw_category={"id": 787},
        stages_json=[{"id": 2492, "name": "Group Stage"}],
    )

    assert land_discovery_targets(db_connection, [ev], [cat]) == (1, 1)

    first_row = db_connection.execute(
        """
        SELECT event_status, first_seen_at
        FROM ingest_ettu.event_targets
        WHERE event_id = 167;
        """
    ).fetchone()
    assert first_row is not None
    assert first_row["event_status"] == 13

    # Re-discover with updated status=15 and empty stages_json -> preserves real stages.
    ev_updated = EventTarget(
        event_id=167,
        competition_family="european_individual_championships",
        event_name="2026 European Individual Championships",
        event_type="T",
        event_status=15,
        start_date=date(2026, 10, 11),
        end_date=date(2026, 10, 18),
        raw_event={"id": 167, "event_status": 15},
    )
    cat_empty_stages = CategoryTarget(
        event_category_id=787,
        event_id=167,
        category_abbr="MS",
        category_name="Men's Singles",
        participant_type_id=1,
        gender_id=1,
        raw_category={"id": 787},
        stages_json=[],
    )
    assert land_discovery_targets(db_connection, [ev_updated], [cat_empty_stages]) == (
        1,
        1,
    )

    ev_after = db_connection.execute(
        """
        SELECT event_status, first_seen_at
        FROM ingest_ettu.event_targets
        WHERE event_id = 167;
        """
    ).fetchone()
    cat_after = db_connection.execute(
        """
        SELECT stages_json
        FROM ingest_ettu.category_targets
        WHERE event_category_id = 787;
        """
    ).fetchone()
    assert ev_after is not None
    assert ev_after["event_status"] == 15
    assert ev_after["first_seen_at"] == first_row["first_seen_at"]
    assert cat_after == {"stages_json": [{"id": 2492, "name": "Group Stage"}]}

    # Validation guards reject orphan categories, duplicate IDs, and datetime dates.
    with pytest.raises(ValueError, match="without event_targets"):
        land_discovery_targets(db_connection, [], [cat])

    orphan = CategoryTarget(
        event_category_id=999,
        event_id=9999,
        category_abbr="MS",
        category_name="MS",
        participant_type_id=1,
        gender_id=1,
        raw_category={"id": 999},
    )
    with pytest.raises(ValueError, match="not present in batch"):
        land_discovery_targets(db_connection, [ev], [orphan])

    with pytest.raises(ValueError, match="duplicate event_id"):
        land_discovery_targets(db_connection, [ev, ev], [])

    bad_dt_ev = EventTarget(
        event_id=168,
        competition_family="europe_cup_men",
        event_name="2026/27 ETTU Europe Cup Men",
        event_type="L",
        event_status=13,
        start_date=datetime(2026, 11, 12, tzinfo=UTC),
        end_date=date(2027, 5, 31),
        raw_event={"id": 168},
    )
    with pytest.raises(ValueError, match="start_date must be a date"):
        land_discovery_targets(db_connection, [bad_dt_ev], [])


def test_land_category_matches_empty_overwrite_guard_and_partial_chunk(
    db_connection: Connection[Any],
) -> None:
    key_a = CategoryKey(event_category_id=787, event_id=167)
    key_b = CategoryKey(event_category_id=788, event_id=167)

    # 1. Empty initial landing is allowed on a brand-new row.
    assert (
        land_category_matches_raw(
            db_connection,
            _make_summary(key_a, received_count=0, sha256=_SHA_1),
            [],
        )
        == []
    )

    # 2. Real payload replaces the empty row.
    assert (
        land_category_matches_raw(
            db_connection,
            _make_summary(key_a, received_count=2, sha256=_SHA_2),
            [{"id": 1, "status": "SCORED"}, {"id": 2, "status": "SCORED"}],
        )
        == []
    )

    # 3. Multi-item chunk: key_a empty overwrite is BLOCKED while key_b lands cleanly
    #    (exercises cursor.nextset() across multiple items in one executemany).
    blocked = land_category_matches_chunk(
        db_connection,
        [
            (_make_summary(key_a, received_count=0, sha256=_SHA_3), []),
            (
                _make_summary(key_b, received_count=1, sha256=_SHA_3),
                [{"id": 9, "status": "SCORED"}],
            ),
        ],
    )
    assert blocked == [key_a]

    rows = db_connection.execute(
        """
        SELECT event_category_id, received_count, payload_sha256,
               jsonb_array_length(payload) AS n
        FROM ingest_ettu.category_matches_raw
        ORDER BY event_category_id;
        """
    ).fetchall()
    assert rows == [
        {
            "event_category_id": 787,
            "received_count": 2,
            "payload_sha256": _SHA_2,
            "n": 2,
        },
        {
            "event_category_id": 788,
            "received_count": 1,
            "payload_sha256": _SHA_3,
            "n": 1,
        },
    ]

    # 4. Mismatched received_count cannot bypass the overwrite guard.
    with pytest.raises(ValueError, match="does not match payload length"):
        land_category_matches_raw(
            db_connection,
            _make_summary(key_a, received_count=2, sha256=_SHA_3),
            [],
        )

    # 5. Duplicate keys and failed summaries are rejected.
    with pytest.raises(ValueError, match="duplicate event_category_id"):
        land_category_matches_chunk(
            db_connection,
            [
                (_make_summary(key_a, received_count=1, sha256=_SHA_2), [{"id": 1}]),
                (_make_summary(key_a, received_count=1, sha256=_SHA_2), [{"id": 1}]),
            ],
        )

    with pytest.raises(ValueError, match="cannot land a failed"):
        land_category_matches_raw(
            db_connection,
            _make_summary(key_a, received_count=1, error="boom"),
            [{"id": 1}],
        )


def test_land_event_participants_empty_overwrite_guard_and_partial_chunk(
    db_connection: Connection[Any],
) -> None:
    key_a = EventKey(event_id=167)
    key_b = EventKey(event_id=168)
    empty_env = {"code": 200, "data": {"count": 0, "participants": []}}
    real_env = {"code": 200, "data": {"count": 1, "participants": [{"id": 25160}]}}

    assert (
        land_event_participants_raw(
            db_connection,
            _make_summary(key_a, received_count=0, sha256=_SHA_1),
            empty_env,
        )
        == []
    )
    assert (
        land_event_participants_raw(
            db_connection,
            _make_summary(key_a, received_count=1, sha256=_SHA_2),
            real_env,
        )
        == []
    )

    # Multi-item chunk: key_a empty overwrite blocked while key_b lands cleanly.
    blocked = land_event_participants_chunk(
        db_connection,
        [
            (_make_summary(key_a, received_count=0, sha256=_SHA_3), empty_env),
            (_make_summary(key_b, received_count=1, sha256=_SHA_3), real_env),
        ],
    )
    assert blocked == [key_a]

    rows = db_connection.execute(
        """
        SELECT event_id, received_count, payload_sha256
        FROM ingest_ettu.event_participants_raw
        ORDER BY event_id;
        """
    ).fetchall()
    assert rows == [
        {"event_id": 167, "received_count": 1, "payload_sha256": _SHA_2},
        {"event_id": 168, "received_count": 1, "payload_sha256": _SHA_3},
    ]

    # Mismatched received_count cannot bypass the overwrite guard.
    with pytest.raises(ValueError, match=r"does not match data\.participants length"):
        land_event_participants_raw(
            db_connection,
            _make_summary(key_a, received_count=5, sha256=_SHA_3),
            empty_env,
        )

    with pytest.raises(ValueError, match="duplicate event_id"):
        land_event_participants_chunk(
            db_connection,
            [
                (_make_summary(key_a, received_count=1), real_env),
                (_make_summary(key_a, received_count=1), real_env),
            ],
        )


def test_pending_queues_five_reason_priority_limit_and_explicit_ids(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today_row = db_connection.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today;"
    ).fetchone()
    assert today_row is not None
    today: date = today_row["today"]

    end_stale = today - timedelta(days=8)
    stale_ts = datetime(
        (end_stale + timedelta(days=7)).year,
        (end_stale + timedelta(days=7)).month,
        (end_stale + timedelta(days=7)).day,
        12,
        0,
        0,
        tzinfo=UTC,
    )

    events = [
        # 201: new (unfetched completed event)
        EventTarget(
            event_id=201,
            competition_family="europe_top_16",
            event_name="2025 Top 16",
            event_type="T",
            event_status=15,
            start_date=today - timedelta(days=90),
            end_date=today - timedelta(days=88),
            raw_event={"id": 201},
        ),
        # 202: ongoing (status=13, already fetched)
        EventTarget(
            event_id=202,
            competition_family="champions_league_men",
            event_name="2026/27 Champions League Men",
            event_type="L",
            event_status=13,
            start_date=today - timedelta(days=30),
            end_date=today + timedelta(days=60),
            raw_event={"id": 202},
        ),
        # 203: active_window (status=15, end_date >= today, already fetched)
        EventTarget(
            event_id=203,
            competition_family="europe_top_16",
            event_name="2026 Active Event",
            event_type="T",
            event_status=15,
            start_date=today - timedelta(days=2),
            end_date=today + timedelta(days=1),
            raw_event={"id": 203},
        ),
        # 204: post_event_window (status=15, end_date = today - 3, already fetched)
        EventTarget(
            event_id=204,
            competition_family="europe_top_16",
            event_name="2026 Recent Event",
            event_type="T",
            event_status=15,
            start_date=today - timedelta(days=6),
            end_date=today - timedelta(days=3),
            raw_event={"id": 204},
        ),
        # 205: stale_after_end (status=15, end_date = today - 8, fetched mid-window)
        EventTarget(
            event_id=205,
            competition_family="europe_top_16",
            event_name="2026 Stale Event",
            event_type="T",
            event_status=15,
            start_date=end_stale - timedelta(days=2),
            end_date=end_stale,
            raw_event={"id": 205},
        ),
        # 206: settled (status=15, old event fetched yesterday)
        EventTarget(
            event_id=206,
            competition_family="europe_top_16",
            event_name="2026 Settled Event",
            event_type="T",
            event_status=15,
            start_date=today - timedelta(days=40),
            end_date=today - timedelta(days=38),
            raw_event={"id": 206},
        ),
    ]
    categories = [
        CategoryTarget(
            event_category_id=ev.event_id * 10,
            event_id=ev.event_id,
            category_abbr="MS",
            category_name="MS",
            participant_type_id=1,
            gender_id=1,
            raw_category={"id": ev.event_id * 10},
        )
        for ev in events
    ]
    land_discovery_targets(db_connection, events, categories)

    for eid, fetched_at in (
        (202, now - timedelta(hours=1)),
        (203, now - timedelta(hours=1)),
        (204, now - timedelta(hours=1)),
        (205, stale_ts),
        (206, now - timedelta(days=1)),
    ):
        land_category_matches_raw(
            db_connection,
            _make_summary(
                CategoryKey(event_category_id=eid * 10, event_id=eid),
                received_count=1,
                fetched_at=fetched_at,
            ),
            [{"id": eid}],
        )
        land_event_participants_raw(
            db_connection,
            _make_summary(
                EventKey(event_id=eid),
                received_count=1,
                fetched_at=fetched_at,
            ),
            {"code": 200, "data": {"count": 1, "participants": [{"id": eid}]}},
        )

    expected_cat_order = [
        (CategoryKey(event_category_id=2020, event_id=202), "ongoing"),
        (CategoryKey(event_category_id=2030, event_id=203), "active_window"),
        (CategoryKey(event_category_id=2040, event_id=204), "post_event_window"),
        (CategoryKey(event_category_id=2050, event_id=205), "stale_after_end"),
        (CategoryKey(event_category_id=2010, event_id=201), "new"),
    ]
    assert matches.pending_categories(db_connection) == expected_cat_order
    assert matches.pending_categories(db_connection, limit=2) == expected_cat_order[:2]

    expected_ev_order = [
        (EventKey(event_id=202), "ongoing"),
        (EventKey(event_id=203), "active_window"),
        (EventKey(event_id=204), "post_event_window"),
        (EventKey(event_id=205), "stale_after_end"),
        (EventKey(event_id=201), "new"),
    ]
    assert participants.pending_events(db_connection) == expected_ev_order
    assert participants.pending_events(db_connection, limit=2) == expected_ev_order[:2]

    # Explicit --event-ids bypasses pending views for settled event 206,
    # and raises ValueError for undiscovered IDs.
    assert matches._queue(db_connection, _dummy_settings(), [206, 206]) == [
        (CategoryKey(event_category_id=2060, event_id=206), None)
    ]
    assert participants._queue(db_connection, _dummy_settings(), [206, 206]) == [
        (EventKey(event_id=206), None)
    ]

    with pytest.raises(ValueError, match=r"not in ingest_ettu\.event_targets"):
        matches._queue(db_connection, _dummy_settings(), [999999])

    with pytest.raises(ValueError, match=r"not in ingest_ettu\.event_targets"):
        participants._queue(db_connection, _dummy_settings(), [999999])


async def test_collect_records_blocked_overwrite_and_triggers_cooldown(
    db_connection: Connection[Any],
) -> None:
    today_row = db_connection.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today;"
    ).fetchone()
    assert today_row is not None
    today: date = today_row["today"]

    ev = EventTarget(
        event_id=501,
        competition_family="champions_league_men",
        event_name="2026/27 Champions League Men",
        event_type="L",
        event_status=13,
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=30),
        raw_event={"id": 501},
    )
    cat = CategoryTarget(
        event_category_id=5010,
        event_id=501,
        category_abbr="ECL-M",
        category_name="ECL-M",
        participant_type_id=2,
        gender_id=1,
        raw_category={"id": 5010},
    )
    land_discovery_targets(db_connection, [ev], [cat])

    # Pre-seed real match data so a subsequent empty [] reply gets blocked.
    key = CategoryKey(event_category_id=5010, event_id=501)
    land_category_matches_raw(
        db_connection,
        _make_summary(key, received_count=1, sha256=_SHA_1),
        [{"id": 1, "status": "SCORED"}],
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    async with EttuClient(
        settings=_dummy_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        summaries = await collect(
            matches.CATEGORY_MATCHES,
            [key],
            client=client,
            land_chunk=partial(land_category_matches_chunk, db_connection),
            record=partial(record_runs, db_connection, schema="ingest_ettu"),
        )

    assert summaries[0].error == BLOCKED_LANDING_ERROR
    # The failed run recorded in ingest_ettu.ingest_runs puts 5010 on cooldown.
    assert matches.pending_categories(db_connection) == []
