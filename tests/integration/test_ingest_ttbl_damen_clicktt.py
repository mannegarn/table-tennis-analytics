"""Integration tests for click-TT tables, pending views, landers, and collectors."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from psycopg import Connection

from tt_stats.core.clients.ttbl_damen_api import TtblDamenClient
from tt_stats.core.collector import BLOCKED_LANDING_ERROR, FetchSummary, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_TTBL_DAMEN_CLICKTT_GROUP,
    ENDPOINT_TTBL_DAMEN_CLICKTT_MATCH,
    record_runs,
)
from tt_stats.ttbl_damen import matches, schedule
from tt_stats.ttbl_damen.land import (
    ClickTtGroupKey,
    ClickTtMatchKey,
    GroupTarget,
    land_clicktt_group_raw,
    land_clicktt_groups_chunk,
    land_clicktt_match_raw,
    land_clicktt_matches_chunk,
    land_group_targets,
)
from tt_stats.ttbl_damen.matches import pending_clicktt_matches
from tt_stats.ttbl_damen.schedule import pending_clicktt_groups

pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "ttbl_damen"
_SHA_A = hashlib.sha256(b"clicktt-payload-a").hexdigest()
_SHA_B = hashlib.sha256(b"clicktt-payload-b").hexdigest()


def _fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


def _settings() -> Settings:
    values: dict[str, Any] = {
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    return Settings(**values)


def _insert_legacy_group_raw(
    conn: Connection[Any], season: str, group_id: str, *, comp: str = "ligen"
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl_damen.groups_raw (
            season, group_id, competition_type, payload,
            http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, %s, %s, '{}'::jsonb, 200, 1, %s, %s);
        """,
        (season, group_id, comp, _SHA_A, datetime.now(tz=UTC)),
    )


def _insert_legacy_match_raw(
    conn: Connection[Any],
    meeting_id: str,
    season: str,
    group_id: str,
    *,
    comp: str = "ligen",
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl_damen.matches_raw (
            meeting_id, season, group_id, competition_type, meeting_state,
            payload, http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, %s, %s, %s, 'done', '{}'::jsonb, 200, 10, %s, %s);
        """,
        (meeting_id, season, group_id, comp, _SHA_A, datetime.now(tz=UTC)),
    )


def _insert_run(
    conn: Connection[Any],
    endpoint: str,
    entity_key: str,
    status: str,
    finished_at: datetime,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl_damen.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status
        )
        VALUES (%s, %s, %s, %s, %s, %s);
        """,
        (
            endpoint,
            entity_key,
            status,
            finished_at - timedelta(seconds=1),
            finished_at,
            200 if status == "succeeded" else 503,
        ),
    )


def test_clicktt_groups_pending_current_new_bridge_backfill_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    land_group_targets(
        db_connection,
        [
            GroupTarget(
                "2026-2027",
                "518223",
                "26-27",
                "ligen",
                "1-bl",
                "1. Bundesliga",
                "RegularSeason",
                True,
            ),
            GroupTarget(
                "2026-2027",
                "518234",
                "26-27",
                "pokalspiele",
                "ff",
                "Final Four",
                "PokalFinalFour",
                True,
            ),
            GroupTarget(
                "2025-2026",
                "493084",
                "25-26",
                "ligen",
                "1-bl",
                "1. Bundesliga",
                "RegularSeason",
                False,
            ),
            GroupTarget(
                "2025-2026",
                "493100",
                "25-26",
                "pokalspiele",
                "ff",
                "Final Four",
                "PokalFinalFour",
                False,
            ),
            GroupTarget(
                "2024-2025",
                "466540",
                "24-25",
                "ligen",
                "1-bl",
                "1. Bundesliga",
                "RegularSeason",
                False,
            ),
            GroupTarget(
                "2024-2025",
                "466999",
                "24-25",
                "ligen",
                "new-grp",
                "Unlanded Group",
                "PlayOff",
                False,
            ),
            # Malformed season must be safely ignored without int-cast crash.
            GroupTarget(
                "bad-season",
                "999999",
                "bad",
                "ligen",
                "bad",
                "Bad",
                "RegularSeason",
                False,
            ),
        ],
        current_seasons={"ligen": "2026-2027", "pokalspiele": "2026-2027"},
    )

    # Legacy groups_raw already holds 2025-2026 and 2024-2025 (466540).
    _insert_legacy_group_raw(db_connection, "2025-2026", "493084", comp="ligen")
    _insert_legacy_group_raw(db_connection, "2025-2026", "493100", comp="pokalspiele")
    _insert_legacy_group_raw(db_connection, "2024-2025", "466540", comp="ligen")

    # Put 2025-2026 Pokal FF in cooldown.
    fail_time = now - timedelta(minutes=10)
    _insert_run(
        db_connection,
        ENDPOINT_TTBL_DAMEN_CLICKTT_GROUP,
        "2025-2026:493100",
        "failed",
        fail_time,
    )

    queue = pending_clicktt_groups(db_connection)
    assert [(k.season, k.group_id, k.championship, reason) for k, reason in queue] == [
        ("2026-2027", "518223", "DTTB 26/27", "current"),
        ("2026-2027", "518234", "DTTB Pokal 26/27", "current"),
        ("2025-2026", "493084", "DTTB 25/26", "bridge_backfill"),
        ("2024-2025", "466999", "DTTB 24/25", "new"),
    ]
    # 2024-2025 466540 is skipped (already in groups_raw & <= current-2).
    assert [
        k.group_id
        for k, _ in pending_clicktt_groups(
            db_connection, competition_type="pokalspiele"
        )
    ] == ["518234"]
    assert [
        k.group_id
        for k, _ in pending_clicktt_groups(db_connection, seasons=["2025-2026"])
    ] == ["493084"]

    # Landing 2025-2026 493084 removes it from clicktt_groups_pending;
    # landing 2026-2027 518223 keeps it pending as 'current'.
    k_25 = queue[2][0]
    k_26 = queue[0][0]
    land_clicktt_groups_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    k_25, 200, 42, _SHA_A, now, None, reason="bridge_backfill"
                ),
                ({"meetings": []}, "<html>25/26</html>"),
            ),
            (
                FetchSummary(k_26, 200, 56, _SHA_B, now, None, reason="current"),
                ({"meetings": []}, "<html>26/27</html>"),
            ),
        ],
    )
    after = pending_clicktt_groups(db_connection)
    assert [(k.season, k.group_id, reason) for k, reason in after] == [
        ("2026-2027", "518223", "current"),
        ("2026-2027", "518234", "current"),
        ("2024-2025", "466999", "new"),
    ]


def test_clicktt_matches_pending_default_vs_backfill_bridge_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    land_group_targets(
        db_connection,
        [
            GroupTarget(
                "2026-2027",
                "518223",
                "26-27",
                "ligen",
                "1-bl",
                "1. Bundesliga",
                "RegularSeason",
                True,
            ),
            GroupTarget(
                "2025-2026",
                "493100",
                "25-26",
                "pokalspiele",
                "ff",
                "Final Four",
                "PokalFinalFour",
                False,
            ),
        ],
    )

    k_liga = ClickTtGroupKey(
        "2026-2027", "518223", "ligen", "DTTB 26/27", "1. Bundesliga", "RegularSeason"
    )
    k_pokal = ClickTtGroupKey(
        "2025-2026",
        "493100",
        "pokalspiele",
        "DTTB Pokal 25/26",
        "Final Four",
        "PokalFinalFour",
    )
    land_clicktt_groups_chunk(
        db_connection,
        [
            (
                FetchSummary(k_liga, 200, 4, _SHA_A, now, None, reason="current"),
                (
                    {
                        "meetings": [
                            {
                                "meeting_id": "16050605",
                                "state": "done",
                                "is_meeting_complete": True,
                            },
                            {
                                "meeting_id": "16050699",
                                "state": "done",
                                "is_meeting_complete": True,
                            },
                            {
                                "meeting_id": "16050700",
                                "state": "done",
                                "is_meeting_complete": True,
                            },
                            {
                                "meeting_id": None,
                                "state": "scheduled",
                                "is_meeting_complete": False,
                            },
                        ]
                    },
                    "<html>liga</html>",
                ),
            ),
            (
                FetchSummary(
                    k_pokal, 200, 2, _SHA_B, now, None, reason="bridge_backfill"
                ),
                (
                    {
                        "meetings": [
                            {
                                "meeting_id": "15808425",
                                "state": "done",
                                "is_meeting_complete": True,
                            },
                            {
                                "meeting_id": "15808624",
                                "state": "done",
                                "is_meeting_complete": True,
                            },
                        ]
                    },
                    "<html>pokal</html>",
                ),
            ),
        ],
    )

    # Legacy matches_raw already has 16050605 and 15808425 -> 'overlap'.
    _insert_legacy_match_raw(db_connection, "16050605", "2026-2027", "518223")
    _insert_legacy_match_raw(
        db_connection, "15808425", "2025-2026", "493100", comp="pokalspiele"
    )
    # Cooldown on 16050700 hides it from BOTH default and backfill-bridge queues.
    _insert_run(
        db_connection,
        ENDPOINT_TTBL_DAMEN_CLICKTT_MATCH,
        "16050700",
        "failed",
        now - timedelta(minutes=5),
    )

    default_q = pending_clicktt_matches(db_connection)
    assert [(k.meeting_id, k.championship, reason) for k, reason in default_q] == [
        ("16050699", "DTTB 26/27", "new"),
        ("15808624", "DTTB Pokal 25/26", "new"),
    ]

    bridge_q = pending_clicktt_matches(db_connection, backfill_bridge=True)
    assert [(k.meeting_id, k.championship, reason) for k, reason in bridge_q] == [
        ("16050699", "DTTB 26/27", "new"),
        ("15808624", "DTTB Pokal 25/26", "new"),
        ("16050605", "DTTB 26/27", "overlap"),
        ("15808425", "DTTB Pokal 25/26", "overlap"),
    ]
    assert [
        k.meeting_id
        for k, _ in pending_clicktt_matches(
            db_connection, seasons=["2025-2026"], backfill_bridge=True
        )
    ] == ["15808624", "15808425"]


def test_clicktt_landers_empty_overwrite_guard_and_check_constraints(
    db_connection: Connection[Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl_damen.land")
    now = datetime.now(tz=UTC)

    g_key = ClickTtGroupKey(
        "2026-2027", "518223", "ligen", "DTTB 26/27", "1. Bundesliga", "RegularSeason"
    )
    # 0 -> >0 allowed; >0 -> 0 blocked and logged.
    assert (
        land_clicktt_group_raw(
            db_connection,
            FetchSummary(g_key, 200, 0, _SHA_A, now - timedelta(hours=2), None),
            ({"meetings": []}, "<html>empty</html>"),
        )
        == []
    )
    assert (
        land_clicktt_group_raw(
            db_connection,
            FetchSummary(g_key, 200, 56, _SHA_A, now - timedelta(hours=1), None),
            ({"meetings": [{"meeting_id": "1"}]}, "<html>populated</html>"),
        )
        == []
    )
    blocked_g = land_clicktt_group_raw(
        db_connection,
        FetchSummary(g_key, 200, 0, _SHA_B, now, None),
        ({"meetings": []}, "<html>empty-2</html>"),
    )
    assert blocked_g == [g_key]
    kept_g = db_connection.execute(
        """
        SELECT received_count, raw_html, payload_sha256
        FROM ingest_ttbl_damen.clicktt_groups_raw
        WHERE season = '2026-2027' AND group_id = '518223';
        """
    ).fetchone()
    assert kept_g == {
        "received_count": 56,
        "raw_html": "<html>populated</html>",
        "payload_sha256": _SHA_A,
    }
    assert any(
        rec.message == "ttbl_damen_clicktt_group_empty_overwrite_blocked"
        for rec in caplog.records
    )

    m_key = ClickTtMatchKey(
        "16050605",
        "2026-2027",
        "518223",
        "ligen",
        "DTTB 26/27",
        "RegularSeason",
        "done",
    )
    assert (
        land_clicktt_match_raw(
            db_connection,
            FetchSummary(m_key, 200, 10, _SHA_A, now - timedelta(minutes=5), None),
            ({"rubbers": [1]}, "<html>report-10</html>"),
        )
        == []
    )
    blocked_m = land_clicktt_match_raw(
        db_connection,
        FetchSummary(m_key, 200, 0, _SHA_B, now, None),
        ({"rubbers": []}, "<html>report-0</html>"),
    )
    assert blocked_m == [m_key]
    kept_m = db_connection.execute(
        """
        SELECT received_count, raw_html, payload_sha256
        FROM ingest_ttbl_damen.clicktt_matches_raw
        WHERE meeting_id = '16050605';
        """
    ).fetchone()
    assert kept_m == {
        "received_count": 10,
        "raw_html": "<html>report-10</html>",
        "payload_sha256": _SHA_A,
    }
    assert any(
        rec.message == "ttbl_damen_clicktt_match_empty_overwrite_blocked"
        for rec in caplog.records
    )

    # DB CHECK constraint rejects blank raw_html directly.
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ttbl_damen.clicktt_matches_raw (
                meeting_id, season, group_id, competition_type, championship,
                meeting_state, payload, raw_html, http_status, received_count,
                payload_sha256, fetched_at
            )
            VALUES (
                'bad-html', '2026-2027', '518223', 'ligen', 'DTTB 26/27',
                'done', '{}'::jsonb, '   ', 200, 1, %s, %s
            );
            """,
            (_SHA_A, now),
        )


async def test_clicktt_collectors_end_to_end_with_real_fixtures(
    db_connection: Connection[Any],
) -> None:
    land_group_targets(
        db_connection,
        [
            GroupTarget(
                "2026-2027",
                "518223",
                "26-27",
                "ligen",
                "1-bl",
                "1. Bundesliga",
                "RegularSeason",
                True,
            ),
        ],
        current_seasons={"ligen": "2026-2027"},
    )

    group_html = _fixture("group_page_518223_2026_2027_regular.html")
    report_ok = _fixture("meeting_report_16050605_liga.html")
    report_stub = _fixture("meeting_report_16391166_future_stub.html")
    report_gated = _fixture("meeting_report_14907212_login_gated.html")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/groupPage"):
            return httpx.Response(200, content=group_html.encode("utf-8"))
        mid = request.url.params.get("meeting")
        if mid == "16050605":
            return httpx.Response(200, content=report_ok.encode("utf-8"))
        if mid == "16391166":
            return httpx.Response(200, content=report_stub.encode("utf-8"))
        if mid == "14907212":
            return httpx.Response(200, content=report_gated.encode("utf-8"))
        return httpx.Response(404, text="Not Found")

    g_keys = [k for k, _ in pending_clicktt_groups(db_connection)]
    assert len(g_keys) == 1

    async with TtblDamenClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        g_res = await collect(
            schedule.GROUPS,
            g_keys,
            client=client,
            land_chunk=lambda items: land_clicktt_groups_chunk(db_connection, items),
            record=lambda runs: record_runs(
                db_connection, runs, schema="ingest_ttbl_damen"
            ),
        )
        assert len(g_res) == 1
        assert g_res[0].error is None
        assert g_res[0].received_count == 56

        # Pending clicktt matches now has all 28 done ties from 518223 fixture.
        pending_m = pending_clicktt_matches(db_connection)
        assert len(pending_m) == 28

        m_keys = [
            ClickTtMatchKey(
                "16050605",
                "2026-2027",
                "518223",
                "ligen",
                "DTTB 26/27",
                "RegularSeason",
                "done",
            ),
            ClickTtMatchKey(
                "16391166",
                "2026-2027",
                "518223",
                "ligen",
                "DTTB 26/27",
                "RegularSeason",
                "done",
            ),
            ClickTtMatchKey(
                "14907212",
                "2024-2025",
                "466540",
                "ligen",
                "DTTB 24/25",
                "RegularSeason",
                "done",
            ),
        ]
        m_res = await collect(
            matches.MATCHES,
            m_keys,
            client=client,
            land_chunk=lambda items: land_clicktt_matches_chunk(db_connection, items),
            record=lambda runs: record_runs(
                db_connection, runs, schema="ingest_ttbl_damen"
            ),
        )

    assert [r.error is None for r in m_res] == [True, False, False]
    assert m_res[0].received_count == 10
    assert "unplayed stub" in (m_res[1].error or "")
    assert "login-gated" in (m_res[2].error or "")

    # Only 16050605 landed; stub and login-gated were never landed.
    landed_ids = [
        r["meeting_id"]
        for r in db_connection.execute(
            "SELECT meeting_id FROM ingest_ttbl_damen.clicktt_matches_raw;"
        ).fetchall()
    ]
    assert landed_ids == ["16050605"]

    # Stored raw_html and payload match fixture & sha256.
    stored_match = db_connection.execute(
        """
        SELECT championship, received_count, payload_sha256,
               length(raw_html) AS html_len,
               jsonb_array_length(payload -> 'rubbers') AS rubber_len
        FROM ingest_ttbl_damen.clicktt_matches_raw
        WHERE meeting_id = '16050605';
        """
    ).fetchone()
    assert stored_match == {
        "championship": "DTTB 26/27",
        "received_count": 10,
        "payload_sha256": hashlib.sha256(report_ok.encode("utf-8")).hexdigest(),
        "html_len": len(report_ok),
        "rubber_len": 10,
    }

    # Verify ingest_runs recorded both endpoints cleanly (and overwrite guard block).
    runs = db_connection.execute(
        """
        SELECT endpoint, entity_key, status, received_count
        FROM ingest_ttbl_damen.ingest_runs
        ORDER BY run_id;
        """
    ).fetchall()
    assert [
        (r["endpoint"], r["entity_key"], r["status"], r["received_count"]) for r in runs
    ] == [
        (ENDPOINT_TTBL_DAMEN_CLICKTT_GROUP, "2026-2027:518223", "succeeded", 56),
        (ENDPOINT_TTBL_DAMEN_CLICKTT_MATCH, "16050605", "succeeded", 10),
        (ENDPOINT_TTBL_DAMEN_CLICKTT_MATCH, "16391166", "failed", 0),
        (ENDPOINT_TTBL_DAMEN_CLICKTT_MATCH, "14907212", "failed", 0),
    ]

    # Verify BLOCKED_LANDING_ERROR is recorded when an empty overwrite is attempted.
    empty_group_html = _fixture("group_page_518229_2026_2027_pokal_quali_empty.html")
    async with TtblDamenClient(
        settings=_settings(),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, content=empty_group_html.encode("utf-8"))
        ),
    ) as client:
        blocked_res = await collect(
            schedule.GROUPS,
            g_keys,
            client=client,
            land_chunk=lambda items: land_clicktt_groups_chunk(db_connection, items),
            record=lambda runs: record_runs(
                db_connection, runs, schema="ingest_ttbl_damen"
            ),
        )
    assert blocked_res[0].error == BLOCKED_LANDING_ERROR
    stored_group = db_connection.execute(
        """
        SELECT received_count, payload ->> 'group_id' AS gid
        FROM ingest_ttbl_damen.clicktt_groups_raw
        WHERE season = '2026-2027' AND group_id = '518223';
        """
    ).fetchone()
    assert stored_group == {"received_count": 56, "gid": "518223"}
    assert json.loads(json.dumps(stored_group)) == stored_group
