"""Integration tests: archived results landing, player unpack, and pending view."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection
from psycopg.types.json import Jsonb

from tt_stats.core.collector import EMPTY_SHA256, FetchSummary
from tt_stats.core.ingest_runs import ENDPOINT_WTT_ARCHIVED_RESULTS
from tt_stats.matches.collect.archived_results import pending_events
from tt_stats.matches.land import land_archived_results
from tt_stats.matches.land.archived_results import SOURCE

pytestmark = pytest.mark.integration

_DIGEST = "a" * 64
EVENT_ID = 9_400_321
SENIOR_SINGLES_DOC = "TTEMSINGLES-----------FNL-000100----------"
SENIOR_TEAM_DOC = "TTEWTEAM--------------8FNL00010000--------"
YOUTH_SINGLES_DOC = "TTEMSINGLES--------U19FNL-000100----------"
SENIOR_DOUBLES_DOC = "TTEMDOUBLES-----------FNL-000100----------"


def _today() -> date:
    return datetime.now(tz=UTC).date()


def _canonical_sha256(card: dict[str, Any]) -> str:
    canonical = json.dumps(card, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _summary(
    event_id: int,
    payload: Any,
    *,
    status_code: int = 200,
    fetched_at: datetime | None = None,
    facts: dict[str, Any] | None = None,
) -> FetchSummary[int]:
    resolved_fetched_at = fetched_at or datetime.now(tz=UTC)
    if status_code == 404:
        sha = EMPTY_SHA256
        received_count = 0
    else:
        body = json.dumps(payload).encode("utf-8")
        sha = hashlib.sha256(body).hexdigest()
        received_count = sum(
            1
            for row in payload
            if isinstance(row, dict) and row.get("match_card") is not None
        )
    return FetchSummary(
        key=event_id,
        status_code=status_code,
        received_count=received_count,
        payload_sha256=sha,
        fetched_at=resolved_fetched_at,
        error=None,
        reason="new",
        facts=facts or {},
    )


def _add_event(
    connection: Connection[Any],
    event_id: int,
    *,
    start_offset: int,
    end_offset: int,
) -> None:
    today = _today()
    start_date = today + timedelta(days=start_offset)
    end_date = today + timedelta(days=end_offset)
    connection.execute(
        """
        INSERT INTO ingest_wtt.events_unpacked (
            source_year, event_id, event_name, start_date, end_date
        )
        VALUES (%s, %s, %s, %s, %s);
        """,
        (today.year, event_id, f"Event {event_id}", start_date, end_date),
    )


def _add_match_entry(
    connection: Connection[Any],
    event_id: int,
    document_code: str,
) -> None:
    connection.execute(
        """
        INSERT INTO ingest_wtt.match_entries_unpacked (event_id, document_code)
        VALUES (%s, %s)
        ON CONFLICT (event_id, document_code) DO NOTHING;
        """,
        (event_id, document_code),
    )


def _add_match_detail(
    connection: Connection[Any],
    event_id: int,
    document_code: str,
    *,
    http_status: int,
    payload: dict[str, Any],
    source: str = "wtt_matchcentre",
    fetched_at: datetime | None = None,
) -> None:
    _add_match_entry(connection, event_id, document_code)
    ts = fetched_at or datetime.now(tz=UTC)
    connection.execute(
        """
        INSERT INTO ingest_wtt.match_details_raw (
            event_id, document_code, payload, http_status,
            payload_sha256, source, fetched_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s);
        """,
        (
            event_id,
            document_code,
            Jsonb(payload),
            http_status,
            EMPTY_SHA256 if http_status == 404 else _DIGEST,
            source,
            ts,
        ),
    )


def _add_archived_fetch(
    connection: Connection[Any],
    event_id: int,
    *,
    http_status: int,
    rows_total: int,
    match_cards_found: int,
    match_cards_landed: int,
    fetched_at: datetime,
) -> None:
    connection.execute(
        """
        INSERT INTO ingest_wtt.archived_results_fetches (
            event_id, http_status, rows_total, match_cards_found,
            match_cards_landed, payload_sha256, fetched_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s);
        """,
        (
            event_id,
            http_status,
            rows_total,
            match_cards_found,
            match_cards_landed,
            _DIGEST,
            fetched_at,
        ),
    )


def _add_run(
    connection: Connection[Any],
    event_id: int,
    *,
    status: str,
    finished_at: datetime,
) -> None:
    connection.execute(
        """
        INSERT INTO ingest_wtt.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, error
        )
        VALUES (%s, %s, %s, %s, %s, %s);
        """,
        (
            ENDPOINT_WTT_ARCHIVED_RESULTS,
            str(event_id),
            status,
            finished_at - timedelta(seconds=1),
            finished_at,
            "upstream error" if status == "failed" else None,
        ),
    )


def _reason_for(connection: Connection[Any], event_id: int) -> str | None:
    row = connection.execute(
        """
        SELECT reason
        FROM ingest_wtt.archived_results_pending
        WHERE event_id = %s;
        """,
        (event_id,),
    ).fetchone()
    return None if row is None else str(row["reason"])


def test_land_overwrites_404_protects_200_and_unpacks_pascal_team_rubbers(
    db_connection: Connection[Any],
) -> None:
    t1 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)

    live_doc = "TTEMSINGLES-----------SFNL000100----------"
    live_payload = {
        "eventId": str(EVENT_ID),
        "documentCode": live_doc,
        "full_msg": {"keep": True},
        "competitiors": [{"players": [{"playerId": "999"}]}],
    }
    _add_match_detail(
        db_connection,
        EVENT_ID,
        live_doc,
        http_status=200,
        payload=live_payload,
        source="wtt_matchcentre",
        fetched_at=t1,
    )
    _add_match_detail(
        db_connection,
        EVENT_ID,
        SENIOR_SINGLES_DOC,
        http_status=404,
        payload={},
        fetched_at=t1,
    )
    _add_match_detail(
        db_connection,
        EVENT_ID,
        SENIOR_TEAM_DOC,
        http_status=404,
        payload={},
        fetched_at=t1,
    )

    singles_card: dict[str, Any] = {
        "eventId": str(EVENT_ID),
        "documentCode": SENIOR_SINGLES_DOC,
        "competitiors": [
            {"players": [{"playerId": "101"}]},
            {"players": [{"playerId": "102"}]},
        ],
    }
    team_card: dict[str, Any] = {
        "eventId": str(EVENT_ID),
        "documentCode": SENIOR_TEAM_DOC,
        "teamParentData": {
            "extended_info": {
                "matches": [
                    {
                        "Value": "TTEWTEAM--------------8FNL00010001--------",
                        "match_result": {
                            "Competitiors": [
                                {"Players": [{"PlayerId": "201"}]},
                                {"Players": [{"PlayerId": "202"}]},
                            ]
                        },
                    },
                    {
                        "value": "TTEWTEAM--------------8FNL00010002--------",
                        "match_result": {
                            "competitiors": [
                                {"players": [{"playerId": "203"}]},
                                {"players": [{"playerId": "204"}]},
                            ]
                        },
                    },
                ]
            }
        },
    }
    archived_live_card: dict[str, Any] = {
        "eventId": str(EVENT_ID),
        "documentCode": live_doc,
        "full_msg": None,
        "competitiors": [{"players": [{"playerId": "888"}]}],
    }
    payload = [
        {
            "eventId": str(EVENT_ID),
            "documentCode": live_doc,
            "match_card": archived_live_card,
        },
        {
            "eventId": str(EVENT_ID),
            "documentCode": SENIOR_SINGLES_DOC,
            "match_card": singles_card,
        },
        {
            "eventId": str(EVENT_ID),
            "documentCode": SENIOR_TEAM_DOC,
            "match_card": team_card,
        },
        {
            "eventId": str(EVENT_ID),
            "documentCode": YOUTH_SINGLES_DOC,
            "match_card": None,
        },
    ]

    summary = _summary(EVENT_ID, payload, fetched_at=t2)
    land_archived_results(db_connection, summary, payload)

    rows = db_connection.execute(
        """
        SELECT document_code, http_status, source, payload, payload_sha256, fetched_at
        FROM ingest_wtt.match_details_raw
        WHERE event_id = %s
        ORDER BY document_code;
        """,
        (EVENT_ID,),
    ).fetchall()
    by_doc = {r["document_code"]: r for r in rows}

    # Existing live 200 row was untouched.
    assert by_doc[live_doc]["source"] == "wtt_matchcentre"
    assert by_doc[live_doc]["payload"] == live_payload
    assert by_doc[live_doc]["fetched_at"] == t1

    # 404 rows were replaced with canonical SHA-256 and archived source.
    assert by_doc[SENIOR_SINGLES_DOC]["http_status"] == 200
    assert by_doc[SENIOR_SINGLES_DOC]["source"] == SOURCE
    assert by_doc[SENIOR_SINGLES_DOC]["payload"] == singles_card
    assert by_doc[SENIOR_SINGLES_DOC]["payload_sha256"] == _canonical_sha256(
        singles_card
    )
    assert by_doc[SENIOR_TEAM_DOC]["http_status"] == 200
    assert by_doc[SENIOR_TEAM_DOC]["source"] == SOURCE
    assert by_doc[SENIOR_TEAM_DOC]["payload_sha256"] == _canonical_sha256(team_card)

    # Unpacked players include top-level + both camelCase and PascalCase team rubbers,
    # and did NOT unpack the blocked live_doc card (888).
    players = db_connection.execute(
        """
        SELECT document_code, player_id
        FROM ingest_wtt.match_details_players_unpacked
        WHERE event_id = %s
        ORDER BY document_code, player_id;
        """,
        (EVENT_ID,),
    ).fetchall()
    assert [(r["document_code"], r["player_id"]) for r in players] == [
        (SENIOR_SINGLES_DOC, 101),
        (SENIOR_SINGLES_DOC, 102),
        (SENIOR_TEAM_DOC, 201),
        (SENIOR_TEAM_DOC, 202),
        (SENIOR_TEAM_DOC, 203),
        (SENIOR_TEAM_DOC, 204),
    ]

    fetch_row = db_connection.execute(
        """
        SELECT http_status, rows_total, match_cards_found, match_cards_landed,
               payload_sha256, fetched_at
        FROM ingest_wtt.archived_results_fetches
        WHERE event_id = %s;
        """,
        (EVENT_ID,),
    ).fetchone()
    assert fetch_row == {
        "http_status": 200,
        "rows_total": 4,
        "match_cards_found": 3,
        "match_cards_landed": 2,
        "payload_sha256": summary.payload_sha256,
        "fetched_at": t2,
    }


def test_land_404_empty_200_and_transient_404_fetch_record_protection(
    db_connection: Connection[Any],
) -> None:
    t1 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    t2 = t1 + timedelta(days=8)
    t3 = t2 + timedelta(days=8)
    t4 = t3 + timedelta(days=8)
    t5 = t4 + timedelta(days=8)

    # 1. 404 lands cleanly without summary.facts.
    land_archived_results(
        db_connection,
        _summary(EVENT_ID, [], status_code=404, fetched_at=t1),
        [],
    )
    row_404 = db_connection.execute(
        """
        SELECT http_status, rows_total, match_cards_found, match_cards_landed,
               payload_sha256, fetched_at
        FROM ingest_wtt.archived_results_fetches
        WHERE event_id = %s;
        """,
        (EVENT_ID,),
    ).fetchone()
    assert row_404 == {
        "http_status": 404,
        "rows_total": 0,
        "match_cards_found": 0,
        "match_cards_landed": 0,
        "payload_sha256": EMPTY_SHA256,
        "fetched_at": t1,
    }

    # 2. Empty 200 [] replaces 404 fetch record.
    empty_summary = _summary(EVENT_ID, [], status_code=200, fetched_at=t2)
    land_archived_results(db_connection, empty_summary, [])
    row_empty = db_connection.execute(
        """
        SELECT http_status, rows_total, match_cards_found, match_cards_landed,
               fetched_at
        FROM ingest_wtt.archived_results_fetches
        WHERE event_id = %s;
        """,
        (EVENT_ID,),
    ).fetchone()
    assert row_empty == {
        "http_status": 200,
        "rows_total": 0,
        "match_cards_found": 0,
        "match_cards_landed": 0,
        "fetched_at": t2,
    }

    # 3. Populated 200 replaces empty 200 [].
    card_1 = {"eventId": str(EVENT_ID), "documentCode": SENIOR_SINGLES_DOC}
    card_2 = {"eventId": str(EVENT_ID), "documentCode": SENIOR_TEAM_DOC}
    payload_two = [
        {
            "eventId": str(EVENT_ID),
            "documentCode": SENIOR_SINGLES_DOC,
            "match_card": card_1,
        },
        {
            "eventId": str(EVENT_ID),
            "documentCode": SENIOR_TEAM_DOC,
            "match_card": card_2,
        },
    ]
    land_archived_results(
        db_connection,
        _summary(EVENT_ID, payload_two, fetched_at=t3),
        payload_two,
    )

    # 4. Transient 404 (and smaller partial 200) must NOT overwrite the good record,
    #    and must return [EVENT_ID] so collector.py records a failed run.
    assert land_archived_results(
        db_connection,
        _summary(EVENT_ID, [], status_code=404, fetched_at=t4),
        [],
    ) == [EVENT_ID]
    payload_one = [
        {
            "eventId": str(EVENT_ID),
            "documentCode": SENIOR_SINGLES_DOC,
            "match_card": card_1,
        },
        {"eventId": str(EVENT_ID), "documentCode": SENIOR_TEAM_DOC, "match_card": None},
    ]
    assert land_archived_results(
        db_connection,
        _summary(EVENT_ID, payload_one, fetched_at=t4),
        payload_one,
    ) == [EVENT_ID]
    preserved = db_connection.execute(
        """
        SELECT http_status, rows_total, match_cards_found, match_cards_landed,
               fetched_at
        FROM ingest_wtt.archived_results_fetches
        WHERE event_id = %s;
        """,
        (EVENT_ID,),
    ).fetchone()
    assert preserved == {
        "http_status": 200,
        "rows_total": 2,
        "match_cards_found": 2,
        "match_cards_landed": 2,
        "fetched_at": t3,
    }

    # 5. Equal or larger card count updates fetched_at and counts.
    land_archived_results(
        db_connection,
        _summary(EVENT_ID, payload_two, fetched_at=t5),
        payload_two,
    )
    updated = db_connection.execute(
        """
        SELECT http_status, match_cards_found, match_cards_landed, fetched_at
        FROM ingest_wtt.archived_results_fetches
        WHERE event_id = %s;
        """,
        (EVENT_ID,),
    ).fetchone()
    assert updated == {
        "http_status": 200,
        "match_cards_found": 2,
        "match_cards_landed": 0,
        "fetched_at": t5,
    }


def test_archived_results_pending_rules_cutoffs_spacing_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)

    # 1. Live event (window_end == today) with 404 is excluded.
    _add_event(db_connection, 101, start_offset=-5, end_offset=-1)
    _add_match_detail(
        db_connection, 101, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    assert _reason_for(db_connection, 101) is None

    # 2. Finished event with only 200 OFFICIAL details is excluded.
    _add_event(db_connection, 102, start_offset=-15, end_offset=-10)
    _add_match_detail(
        db_connection,
        102,
        SENIOR_SINGLES_DOC,
        http_status=200,
        payload={
            "eventId": "102",
            "documentCode": SENIOR_SINGLES_DOC,
            "resultStatus": "OFFICIAL",
        },
    )
    assert _reason_for(db_connection, 102) is None

    # 3. Finished event with 404 and no fetch row -> 'new'.
    _add_event(db_connection, 103, start_offset=-15, end_offset=-10)
    _add_match_detail(
        db_connection, 103, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    assert _reason_for(db_connection, 103) == "new"

    # 4. 404 awaiting_archive: <7d suppressed, >=7d within 60d pending, >60d stopped.
    _add_event(db_connection, 104, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection, 104, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_archived_fetch(
        db_connection,
        104,
        http_status=404,
        rows_total=0,
        match_cards_found=0,
        match_cards_landed=0,
        fetched_at=now - timedelta(days=3),
    )
    assert _reason_for(db_connection, 104) is None

    _add_event(db_connection, 105, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection, 105, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_archived_fetch(
        db_connection,
        105,
        http_status=404,
        rows_total=0,
        match_cards_found=0,
        match_cards_landed=0,
        fetched_at=now - timedelta(days=8),
    )
    assert _reason_for(db_connection, 105) == "awaiting_archive"

    # window_end = today - 61 -> today > window_end + 60 -> stopped.
    _add_event(db_connection, 106, start_offset=-70, end_offset=-62)
    _add_match_detail(
        db_connection, 106, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_archived_fetch(
        db_connection,
        106,
        http_status=404,
        rows_total=0,
        match_cards_found=0,
        match_cards_landed=0,
        fetched_at=now - timedelta(days=10),
    )
    assert _reason_for(db_connection, 106) is None

    # 5. Empty 200 [] behaves like awaiting_archive (60d window, 7d spacing).
    _add_event(db_connection, 107, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection, 107, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_archived_fetch(
        db_connection,
        107,
        http_status=200,
        rows_total=0,
        match_cards_found=0,
        match_cards_landed=0,
        fetched_at=now - timedelta(days=8),
    )
    assert _reason_for(db_connection, 107) == "awaiting_archive"

    # 6. Partial archive: <7d suppressed, >=7d within 30d partial_refresh, >30d stopped.
    _add_event(db_connection, 108, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection, 108, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_archived_fetch(
        db_connection,
        108,
        http_status=200,
        rows_total=10,
        match_cards_found=4,
        match_cards_landed=4,
        fetched_at=now - timedelta(days=3),
    )
    assert _reason_for(db_connection, 108) is None

    _add_event(db_connection, 109, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection, 109, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_archived_fetch(
        db_connection,
        109,
        http_status=200,
        rows_total=10,
        match_cards_found=4,
        match_cards_landed=4,
        fetched_at=now - timedelta(days=8),
    )
    assert _reason_for(db_connection, 109) == "partial_refresh"

    # window_end = today - 31 -> today > window_end + 30 -> stopped.
    _add_event(db_connection, 110, start_offset=-40, end_offset=-32)
    _add_match_detail(
        db_connection, 110, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_archived_fetch(
        db_connection,
        110,
        http_status=200,
        rows_total=10,
        match_cards_found=4,
        match_cards_landed=4,
        fetched_at=now - timedelta(days=8),
    )
    assert _reason_for(db_connection, 110) is None

    # 7. Complete archive (match_cards_found == rows_total > 0) is never re-queued.
    _add_event(db_connection, 111, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection, 111, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_archived_fetch(
        db_connection,
        111,
        http_status=200,
        rows_total=10,
        match_cards_found=10,
        match_cards_landed=9,
        fetched_at=now - timedelta(days=8),
    )
    assert _reason_for(db_connection, 111) is None

    # 8. Failure cooldown suppresses event until cooldown expires.
    _add_event(db_connection, 112, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection, 112, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_run(
        db_connection,
        112,
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    assert _reason_for(db_connection, 112) is None

    _add_event(db_connection, 113, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection, 113, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )
    _add_run(
        db_connection,
        113,
        status="failed",
        finished_at=now - timedelta(hours=2),
    )
    assert _reason_for(db_connection, 113) == "new"


def test_pending_events_prioritizes_senior_missing_then_most_recent(
    db_connection: Connection[Any],
) -> None:
    # Youth-only and doubles-only recent events should sort AFTER older senior events.
    _add_event(db_connection, 201, start_offset=-10, end_offset=-5)
    _add_match_detail(
        db_connection, 201, YOUTH_SINGLES_DOC, http_status=404, payload={}
    )

    _add_event(db_connection, 202, start_offset=-12, end_offset=-6)
    _add_match_detail(
        db_connection, 202, SENIOR_DOUBLES_DOC, http_status=404, payload={}
    )

    _add_event(db_connection, 203, start_offset=-40, end_offset=-30)
    _add_match_detail(db_connection, 203, SENIOR_TEAM_DOC, http_status=404, payload={})

    _add_event(db_connection, 204, start_offset=-25, end_offset=-20)
    _add_match_detail(
        db_connection, 204, SENIOR_SINGLES_DOC, http_status=404, payload={}
    )

    assert pending_events(db_connection) == [
        (204, "new"),
        (203, "new"),
        (201, "new"),
        (202, "new"),
    ]
    assert pending_events(db_connection, limit=2) == [
        (204, "new"),
        (203, "new"),
    ]


def test_archived_results_recovers_null_and_upgrades_live_without_downgrading_official(
    db_connection: Connection[Any],
) -> None:
    t1 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)

    # Event 301 has an unlanded (NULL) senior singles match entry -> queued as 'new'.
    _add_event(db_connection, 301, start_offset=-20, end_offset=-15)
    _add_match_entry(db_connection, 301, SENIOR_SINGLES_DOC)
    assert _reason_for(db_connection, 301) == "new"

    # Event 302 has a LIVE matchcentre row -> queued as 'new'.
    _add_event(db_connection, 302, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection,
        302,
        SENIOR_SINGLES_DOC,
        http_status=200,
        payload={
            "eventId": "302",
            "documentCode": SENIOR_SINGLES_DOC,
            "resultStatus": "LIVE",
        },
        source="wtt_matchcentre",
        fetched_at=t1,
    )
    assert _reason_for(db_connection, 302) == "new"

    # Event 303 has a permanently LIVE archived row -> NOT queued.
    _add_event(db_connection, 303, start_offset=-20, end_offset=-15)
    _add_match_detail(
        db_connection,
        303,
        SENIOR_SINGLES_DOC,
        http_status=200,
        payload={
            "eventId": "303",
            "documentCode": SENIOR_SINGLES_DOC,
            "resultStatus": "LIVE",
        },
        source=SOURCE,
        fetched_at=t1,
    )
    assert _reason_for(db_connection, 303) is None

    # Event 302 also has an OFFICIAL row that must stay protected.
    _add_match_detail(
        db_connection,
        302,
        YOUTH_SINGLES_DOC,
        http_status=200,
        payload={
            "eventId": "302",
            "documentCode": YOUTH_SINGLES_DOC,
            "resultStatus": "OFFICIAL",
            "keep": True,
        },
        source="wtt_matchcentre",
        fetched_at=t1,
    )

    # Event 302 also has a LIVE row whose archive card is LIVE (must stay untouched).
    _add_match_detail(
        db_connection,
        302,
        SENIOR_DOUBLES_DOC,
        http_status=200,
        payload={
            "eventId": "302",
            "documentCode": SENIOR_DOUBLES_DOC,
            "resultStatus": "LIVE",
            "keep_live": True,
        },
        source="wtt_matchcentre",
        fetched_at=t1,
    )

    archived_payload = [
        {
            "eventId": "302",
            "documentCode": SENIOR_SINGLES_DOC,
            "match_card": {
                "eventId": "302",
                "documentCode": SENIOR_SINGLES_DOC,
                "resultStatus": "OFFICIAL",
                "competitiors": [{"players": [{"playerId": "777"}]}],
            },
        },
        {
            "eventId": "302",
            "documentCode": YOUTH_SINGLES_DOC,
            "match_card": {
                "eventId": "302",
                "documentCode": YOUTH_SINGLES_DOC,
                "resultStatus": "OFFICIAL",
                "keep": False,
            },
        },
        {
            "eventId": "302",
            "documentCode": SENIOR_DOUBLES_DOC,
            "match_card": {
                "eventId": "302",
                "documentCode": SENIOR_DOUBLES_DOC,
                "resultStatus": "LIVE",
                "keep_live": False,
            },
        },
    ]
    assert (
        land_archived_results(
            db_connection,
            _summary(302, archived_payload, fetched_at=t2),
            archived_payload,
        )
        == []
    )

    rows = db_connection.execute(
        """
        SELECT document_code, source, payload, fetched_at
        FROM ingest_wtt.match_details_raw
        WHERE event_id = 302;
        """
    ).fetchall()
    by_doc = {r["document_code"]: r for r in rows}
    assert by_doc[SENIOR_SINGLES_DOC]["source"] == SOURCE
    assert by_doc[SENIOR_SINGLES_DOC]["payload"]["resultStatus"] == "OFFICIAL"
    assert by_doc[SENIOR_SINGLES_DOC]["fetched_at"] == t2
    # Existing OFFICIAL row was untouched.
    assert by_doc[YOUTH_SINGLES_DOC]["source"] == "wtt_matchcentre"
    assert by_doc[YOUTH_SINGLES_DOC]["payload"]["keep"] is True
    assert by_doc[YOUTH_SINGLES_DOC]["fetched_at"] == t1
    # Existing LIVE row was untouched when archive card is also LIVE.
    assert by_doc[SENIOR_DOUBLES_DOC]["source"] == "wtt_matchcentre"
    assert by_doc[SENIOR_DOUBLES_DOC]["payload"]["keep_live"] is True
    assert by_doc[SENIOR_DOUBLES_DOC]["fetched_at"] == t1


def test_health_report_suppresses_wtt_matchcentre_failures_recovered_in_raw(
    db_connection: Connection[Any],
) -> None:
    from tt_stats.core.collector import BLOCKED_LANDING_ERROR
    from tt_stats.core.ingest_runs import ENDPOINT_WTT_MATCH_DETAILS
    from tt_stats.health_report import _fetch_active_failures

    now = datetime.now(tz=UTC)
    recovered_key = f"401:{SENIOR_SINGLES_DOC}"
    missing_key = f"401:{YOUTH_SINGLES_DOC}"
    empty_404_key = f"401:{SENIOR_DOUBLES_DOC}"
    post_row_fail_key = f"401:{SENIOR_TEAM_DOC}"

    # Failure happened 2h ago for recovered/missing/404; 200 row landed 1h ago.
    fail_old = now - timedelta(hours=2)
    for entity_key in (recovered_key, missing_key, empty_404_key):
        db_connection.execute(
            """
            INSERT INTO ingest_wtt.ingest_runs (
                endpoint, entity_key, status, started_at, finished_at,
                http_status, error
            )
            VALUES (%s, %s, 'failed', %s, %s, 200, 'payload shape error');
            """,
            (
                ENDPOINT_WTT_MATCH_DETAILS,
                entity_key,
                fail_old - timedelta(seconds=1),
                fail_old,
            ),
        )

    _add_match_detail(
        db_connection,
        401,
        SENIOR_SINGLES_DOC,
        http_status=200,
        payload={
            "eventId": "401",
            "documentCode": SENIOR_SINGLES_DOC,
            "resultStatus": "OFFICIAL",
        },
        source=SOURCE,
        fetched_at=now - timedelta(hours=1),
    )
    _add_match_detail(
        db_connection,
        401,
        SENIOR_DOUBLES_DOC,
        http_status=404,
        payload={},
        source="wtt_matchcentre",
        fetched_at=now - timedelta(hours=1),
    )

    # Existing 200 row ingested 2h ago, then a newer failure (e.g. blocked
    # overwrite) happened 1h later -> MUST NOT be suppressed!
    old_row_ts = now - timedelta(hours=2)
    _add_match_entry(db_connection, 401, SENIOR_TEAM_DOC)
    db_connection.execute(
        """
        INSERT INTO ingest_wtt.match_details_raw (
            event_id, document_code, payload, http_status,
            payload_sha256, source, fetched_at, ingested_at
        )
        VALUES (%s, %s, %s, 200, %s, 'wtt_matchcentre', %s, %s);
        """,
        (
            401,
            SENIOR_TEAM_DOC,
            Jsonb(
                {
                    "eventId": "401",
                    "documentCode": SENIOR_TEAM_DOC,
                    "resultStatus": "OFFICIAL",
                }
            ),
            _DIGEST,
            old_row_ts,
            old_row_ts,
        ),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_wtt.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at,
            http_status, error
        )
        VALUES (%s, %s, 'failed', %s, %s, 200, %s);
        """,
        (
            ENDPOINT_WTT_MATCH_DETAILS,
            post_row_fail_key,
            now - timedelta(minutes=2),
            now - timedelta(minutes=1),
            BLOCKED_LANDING_ERROR,
        ),
    )

    failures, historical = _fetch_active_failures(db_connection, "WTT", "ingest_wtt")
    assert historical == 4
    assert {f.entity_key for f in failures} == {
        missing_key,
        empty_404_key,
        post_row_fail_key,
    }
