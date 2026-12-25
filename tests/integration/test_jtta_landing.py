"""Integration tests for ``ingest_jtta`` landers and pending queues."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.config import Settings
from tt_stats.jtta.discover import check_known_fiscal_years
from tt_stats.jtta.land import (
    EditionTarget,
    MatchSheetKey,
    TimetableKey,
    TimetableTarget,
    land_discovery_targets,
    land_matches_chunk,
    land_matches_raw,
    land_timetables_chunk,
    land_timetables_raw,
)
from tt_stats.jtta.matches import _queue as matches_queue
from tt_stats.jtta.matches import pending_match_sheets
from tt_stats.jtta.timetables import _queue as timetables_queue
from tt_stats.jtta.timetables import pending_timetables

pytestmark = pytest.mark.integration

_SHA_1 = "1" * 64
_SHA_2 = "2" * 64


def _edition(
    fy: int,
    *,
    start: date,
    end: date,
    is_current: bool = False,
) -> EditionTarget:
    return EditionTarget(
        fiscal_year=fy,
        event_year=fy + 1,
        edition_label=f"{fy + 1} 年 ({fy} 年度)",
        start_date=start,
        end_date=end,
        is_current_edition=is_current,
        raw_edition={"fiscal_year": fy},
    )


def _tt_target(fy: int, fname: str, d: date) -> TimetableTarget:
    return TimetableTarget(
        fiscal_year=fy,
        timetable_file=fname,
        day_label=f"Day {fname}",
        first_date=d,
        last_date=d,
    )


def test_land_discovery_targets_rollover_preservation_and_validation(
    db_connection: Connection[Any],
) -> None:
    assert land_discovery_targets(db_connection, [], []) == (0, 0)

    # Validation error paths before touching Postgres.
    with pytest.raises(ValueError, match="without edition_targets"):
        land_discovery_targets(
            db_connection,
            [],
            [_tt_target(2025, "timetable1.shtml", date(2026, 1, 20))],
        )

    ed_2024 = _edition(
        2024, start=date(2025, 1, 21), end=date(2025, 1, 26), is_current=False
    )
    ed_2025 = _edition(
        2025, start=date(2026, 1, 20), end=date(2026, 1, 25), is_current=True
    )

    with pytest.raises(ValueError, match="not present in edition batch"):
        land_discovery_targets(
            db_connection,
            [ed_2025],
            [_tt_target(2024, "timetable1.shtml", date(2025, 1, 21))],
        )

    with pytest.raises(ValueError, match="multiple editions marked"):
        land_discovery_targets(
            db_connection,
            [
                _edition(
                    2024,
                    start=date(2025, 1, 21),
                    end=date(2025, 1, 26),
                    is_current=True,
                ),
                ed_2025,
            ],
            [],
        )

    with pytest.raises(ValueError, match="disagrees with current_fiscal_year"):
        land_discovery_targets(
            db_connection,
            [ed_2025],
            [],
            current_fiscal_year=2024,
        )

    with pytest.raises(ValueError, match="must equal 2026"):
        land_discovery_targets(
            db_connection,
            [
                EditionTarget(
                    fiscal_year=2025,
                    event_year=2025,
                    edition_label="bad",
                    start_date=date(2026, 1, 20),
                    end_date=date(2026, 1, 25),
                    is_current_edition=True,
                    raw_edition={},
                )
            ],
            [],
        )

    n_ed, n_tt = land_discovery_targets(
        db_connection,
        [ed_2024, ed_2025],
        [
            _tt_target(2024, "timetable1.shtml", date(2025, 1, 21)),
            _tt_target(2025, "timetable1.shtml", date(2026, 1, 20)),
        ],
        current_fiscal_year=2025,
    )
    assert (n_ed, n_tt) == (2, 2)
    assert check_known_fiscal_years(db_connection, [2025, 2024]) == [2025, 2024]
    with pytest.raises(ValueError, match="Unknown JTTA fiscal year"):
        check_known_fiscal_years(db_connection, [2020])

    # Targeted re-discovery of 2024 when current_fiscal_year=2026 is not yet in
    # Postgres must preserve 2025's existing is_current_edition=True flag.
    land_discovery_targets(
        db_connection,
        [
            _edition(
                2024, start=date(2025, 1, 21), end=date(2025, 1, 26), is_current=False
            )
        ],
        [],
        current_fiscal_year=2026,
    )
    flags = {
        int(r["fiscal_year"]): bool(r["is_current_edition"])
        for r in db_connection.execute(
            "SELECT fiscal_year, is_current_edition FROM ingest_jtta.edition_targets;"
        ).fetchall()
    }
    assert flags == {2024: False, 2025: True}

    # Rollover also works when current_fiscal_year=None (inferred from batch flag).
    land_discovery_targets(
        db_connection,
        [
            _edition(
                2026, start=date(2027, 1, 19), end=date(2027, 1, 24), is_current=True
            )
        ],
        [],
        current_fiscal_year=None,
    )
    flags_after = {
        int(r["fiscal_year"]): bool(r["is_current_edition"])
        for r in db_connection.execute(
            "SELECT fiscal_year, is_current_edition FROM ingest_jtta.edition_targets;"
        ).fetchall()
    }
    assert flags_after == {2024: False, 2025: False, 2026: True}


def test_land_timetables_and_matches_block_empty_overwrite_and_validate_summaries(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(UTC)

    tt_key_1 = TimetableKey(fiscal_year=2025, timetable_file="timetable1.shtml")
    tt_key_2 = TimetableKey(fiscal_year=2025, timetable_file="timetable2.shtml")
    slot_a = {
        "match_code": "MS1101",
        "category": "MS",
        "match_date": "2026-01-20",
    }
    sum_1 = FetchSummary(
        key=tt_key_1,
        status_code=200,
        received_count=1,
        payload_sha256=_SHA_1,
        fetched_at=now,
        error=None,
    )
    assert (
        land_timetables_raw(
            db_connection,
            sum_1,
            {
                "fiscal_year": 2025,
                "timetable_file": "timetable1.shtml",
                "slots": [slot_a],
            },
        )
        == []
    )

    # _validate_summary rejects trailing newline SHA, bool counts, naive datetime.
    for bad_sum in (
        FetchSummary(tt_key_1, 200, 1, _SHA_1 + "\n", now, None),
        FetchSummary(tt_key_1, True, 1, _SHA_1, now, None),
        FetchSummary(tt_key_1, 200, True, _SHA_1, now, None),
        FetchSummary(tt_key_1, 200, 1, _SHA_1, datetime(2026, 1, 20, 12, 0), None),
    ):
        with pytest.raises(ValueError, match="summary"):
            land_timetables_raw(db_connection, bad_sum, {"slots": [slot_a]})

    # Multi-row chunk: tt_key_1 attempts empty overwrite (blocked), while
    # tt_key_2 lands a brand-new 0-slot page (succeeds).
    sum_1_empty = FetchSummary(
        key=tt_key_1,
        status_code=200,
        received_count=0,
        payload_sha256=_SHA_2,
        fetched_at=now + timedelta(minutes=5),
        error=None,
    )
    sum_2_empty = FetchSummary(
        key=tt_key_2,
        status_code=200,
        received_count=0,
        payload_sha256=_SHA_2,
        fetched_at=now + timedelta(minutes=5),
        error=None,
    )
    blocked_tt = land_timetables_chunk(
        db_connection,
        [
            (sum_1_empty, {"slots": []}),
            (sum_2_empty, {"slots": []}),
        ],
    )
    assert blocked_tt == [tt_key_1]

    tt_rows = {
        r["timetable_file"]: r
        for r in db_connection.execute(
            "SELECT timetable_file, received_count, payload_sha256 "
            "FROM ingest_jtta.timetables_raw;"
        ).fetchall()
    }
    assert tt_rows["timetable1.shtml"]["received_count"] == 1
    assert tt_rows["timetable1.shtml"]["payload_sha256"] == _SHA_1
    assert tt_rows["timetable2.shtml"]["received_count"] == 0

    with pytest.raises(ValueError, match="does not match slots length"):
        land_timetables_raw(db_connection, sum_1, {"slots": []})

    # --- matches_raw ---
    ms_key = MatchSheetKey(fiscal_year=2025, category="MS")
    ws_key = MatchSheetKey(fiscal_year=2025, category="WS")
    sum_ms = FetchSummary(
        key=ms_key,
        status_code=200,
        received_count=1,
        payload_sha256=_SHA_1,
        fetched_at=now,
        error=None,
    )
    assert (
        land_matches_raw(
            db_connection,
            sum_ms,
            {
                "fiscal_year": 2025,
                "category": "MS",
                "matches": [{"match_code": "MS1901"}],
            },
        )
        == []
    )

    sum_ms_empty = FetchSummary(
        key=ms_key,
        status_code=200,
        received_count=0,
        payload_sha256=_SHA_2,
        fetched_at=now + timedelta(minutes=5),
        error=None,
    )
    sum_ws_populated = FetchSummary(
        key=ws_key,
        status_code=200,
        received_count=1,
        payload_sha256=_SHA_2,
        fetched_at=now + timedelta(minutes=5),
        error=None,
    )
    blocked_matches = land_matches_chunk(
        db_connection,
        [
            (sum_ms_empty, {"matches": []}),
            (sum_ws_populated, {"matches": [{"match_code": "WS2901"}]}),
        ],
    )
    assert blocked_matches == [ms_key]

    m_rows = {
        r["category"]: r
        for r in db_connection.execute(
            "SELECT category, received_count, payload_sha256 "
            "FROM ingest_jtta.matches_raw;"
        ).fetchall()
    }
    assert m_rows["MS"]["received_count"] == 1
    assert m_rows["MS"]["payload_sha256"] == _SHA_1
    assert m_rows["WS"]["received_count"] == 1
    assert m_rows["WS"]["payload_sha256"] == _SHA_2

    with pytest.raises(ValueError, match="does not match matches length"):
        land_matches_raw(db_connection, sum_ms, {"matches": []})


def test_pending_and_explicit_queues_ordering_priority_and_effective_end_date(
    db_connection: Connection[Any],
) -> None:
    today_row = db_connection.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today;"
    ).fetchone()
    assert today_row is not None
    today: date = today_row["today"]
    now = datetime.now(UTC)

    # 2020 = historical new; 2024 = post_event_window; 2025 = active_window.
    land_discovery_targets(
        db_connection,
        [
            _edition(2020, start=date(2021, 1, 11), end=date(2021, 1, 17)),
            _edition(
                2024,
                start=today - timedelta(days=7),
                end=today - timedelta(days=2),
            ),
            _edition(
                2025,
                start=today - timedelta(days=1),
                end=today + timedelta(days=3),
                is_current=True,
            ),
        ],
        [
            _tt_target(2020, "timetable1.shtml", date(2021, 1, 11)),
            _tt_target(2024, "timetable1.shtml", today - timedelta(days=7)),
            _tt_target(2025, "timetable1.shtml", today - timedelta(days=1)),
        ],
        current_fiscal_year=2025,
    )
    land_timetables_raw(
        db_connection,
        FetchSummary(TimetableKey(2024, "timetable1.shtml"), 200, 1, _SHA_1, now, None),
        {"slots": [{"match_code": "MS1101"}]},
    )
    land_timetables_raw(
        db_connection,
        FetchSummary(TimetableKey(2025, "timetable1.shtml"), 200, 1, _SHA_1, now, None),
        {"slots": [{"match_code": "MS1101"}]},
    )
    land_matches_raw(
        db_connection,
        FetchSummary(MatchSheetKey(2024, "MS"), 200, 1, _SHA_1, now, None),
        {"matches": [{"match_code": "MS1101"}]},
    )
    land_matches_raw(
        db_connection,
        FetchSummary(MatchSheetKey(2025, "MS"), 200, 1, _SHA_1, now, None),
        {"matches": [{"match_code": "MS1101"}]},
    )

    # Priority order: active_window -> post_event_window -> new.
    tt_queue = pending_timetables(db_connection)
    assert [(k.fiscal_year, r) for k, r in tt_queue] == [
        (2025, "active_window"),
        (2024, "post_event_window"),
        (2020, "new"),
    ]
    assert len(pending_timetables(db_connection, limit=2)) == 2

    m_queue = pending_match_sheets(db_connection)
    assert [(k.fiscal_year, k.category, r) for k, r in m_queue[:3]] == [
        (2025, "MS", "active_window"),
        (2024, "MS", "post_event_window"),
        (2025, "WS", "new"),
    ]
    assert m_queue[0][0].effective_end_date == today + timedelta(days=3)

    # Explicit --years bypasses pending views and carries effective_end_date.
    settings = Settings(_env_file=None, postgres_password="test")  # noqa: S106
    explicit_tt = timetables_queue(db_connection, settings, [2020])
    assert [(k.fiscal_year, k.timetable_file, r) for k, r in explicit_tt] == [
        (2020, "timetable1.shtml", None)
    ]
    explicit_m = matches_queue(db_connection, settings, [2020])
    assert [
        (k.fiscal_year, k.category, k.effective_end_date, r) for k, r in explicit_m
    ] == [
        (2020, "MS", date(2021, 1, 17), None),
        (2020, "WS", date(2021, 1, 17), None),
    ]
