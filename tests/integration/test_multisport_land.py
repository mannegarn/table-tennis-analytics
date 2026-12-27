"""Integration tests for ``ingest_multisport`` landers, guards, views, and reparse."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_MULTISPORT_WIKI_PAGE,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    RunRecord,
    record_run,
)
from tt_stats.multisport.catalog import MULTISPORT_PAGE_CATALOG, MultisportPageSpec
from tt_stats.multisport.land import (
    MultisportPageKey,
    MultisportPageLandingPayload,
    land_event_targets,
    land_page_raw,
    land_pages_chunk,
)
from tt_stats.multisport.pages import pending_pages
from tt_stats.multisport.reparse import reparse_landed_pages

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _make_spec(
    *,
    page_key: str = "olympics_2024_ms",
    event_key: str = "olympics_2024",
    event_name: str = "2024 Summer Olympics",
    event_type: str = "olympics",
    lang: str = "en",
    page_title: str = "Table tennis at the 2024 Summer Olympics - Men's singles",
    page_role: str = "ms",
    is_active: bool = True,
    superseded_by: str | None = None,
) -> MultisportPageSpec:
    return MultisportPageSpec(
        page_key=page_key,
        event_key=event_key,
        event_name=event_name,
        event_type=event_type,
        lang=lang,
        page_title=page_title,
        page_role=page_role,
        city="Paris",
        country="FRA",
        continent_code="EUR",
        timezone="Europe/Paris",
        event_start_date="2024-07-27",
        event_end_date="2024-08-10",
        round_dates={"F": "2024-08-04", "SF": "2024-08-02"},
        is_active=is_active,
        superseded_by=superseded_by,
    )


def _make_page_key(spec: MultisportPageSpec) -> MultisportPageKey:
    return MultisportPageKey(
        page_key=spec.page_key,
        event_key=spec.event_key,
        lang=spec.lang,
        page_title=spec.page_title,
        page_role=spec.page_role,
    )


def _make_payload(
    *,
    page_key: str = "olympics_2024_ms",
    event_key: str = "olympics_2024",
    lang: str = "en",
    page_id: int = 74000001,
    revid: int = 123000001,
    raw_wikitext: str = "== Bracket ==\n{{8TeamBracket}}",
    match_count: int = 2,
    parser_version: str = "1",
    unparsed_blocks: list[str] | None = None,
) -> MultisportPageLandingPayload:
    matches = [
        {
            "source_match_id": f"{page_key}:m{i}",
            "p1_name": "Fan Zhendong",
            "p2_name": "Truls Moregard",
            "score": "4-1",
        }
        for i in range(1, match_count + 1)
    ]
    diagnostics: dict[str, Any] = {
        "unparsed_blocks": [] if unparsed_blocks is None else unparsed_blocks
    }
    return MultisportPageLandingPayload(
        page_id=page_id,
        revid=revid,
        canonical_title="Table tennis at the 2024 Summer Olympics - Men's singles",
        raw_wikitext=raw_wikitext,
        title_resolutions={"redirect_map": {}, "disambiguation_titles": []},
        parsed_payload={
            "parser_version": parser_version,
            "page_key": page_key,
            "event_key": event_key,
            "lang": lang,
            "ties": [],
            "matches": matches,
            "players": [],
            "diagnostics": diagnostics,
        },
        diagnostics=diagnostics,
        parser_version=parser_version,
    )


def test_event_targets_upsert_and_pages_pending_filtering(
    db_connection: Connection[Any],
) -> None:
    """``land_event_targets`` upserts targets and ``pages_pending`` filters cleanly."""
    active_ms = _make_spec(
        page_key="olympics_2024_ms",
        page_title="Table tennis at the 2024 Summer Olympics - Men's singles",
        page_role="ms",
    )
    inactive_ws = _make_spec(
        page_key="olympics_2024_ws_inactive",
        page_title="Table tennis at the 2024 Summer Olympics - Women's singles",
        page_role="ws",
        is_active=False,
    )
    superseded_mt = _make_spec(
        page_key="olympics_2024_mt_old",  # gitleaks:allow
        page_title="Table tennis at the 2024 Summer Olympics - Men's team",
        page_role="mt",
        superseded_by="olympics_2024_mt_v2",
    )
    assert (
        land_event_targets(db_connection, [active_ms, inactive_ws, superseded_mt]) == 3
    )

    # Re-upserting updates fields cleanly without duplicating rows.
    updated_ms = _make_spec(
        page_key="olympics_2024_ms",
        event_name="2024 Paris Summer Olympics",
        page_title="Table tennis at the 2024 Summer Olympics - Men's singles",
        page_role="ms",
    )
    assert land_event_targets(db_connection, [updated_ms]) == 1

    name_row = db_connection.execute(
        "SELECT event_name FROM ingest_multisport.event_targets "
        "WHERE page_key = 'olympics_2024_ms';"
    ).fetchone()
    assert name_row == {"event_name": "2024 Paris Summer Olympics"}

    # Only active non-superseded target appears in pages_pending as 'new'.
    queue = pending_pages(db_connection)
    assert [(k.page_key, reason) for k, reason in queue] == [
        ("olympics_2024_ms", "new")
    ]


def test_full_curated_catalog_lands_cleanly(
    db_connection: Connection[Any],
) -> None:
    """Every entry in ``MULTISPORT_PAGE_CATALOG`` lands and satisfies DB checks."""
    landed = land_event_targets(db_connection, MULTISPORT_PAGE_CATALOG)
    assert landed == len(MULTISPORT_PAGE_CATALOG)

    expected_active = sum(
        1
        for spec in MULTISPORT_PAGE_CATALOG
        if spec.is_active and spec.superseded_by is None
    )
    queue = pending_pages(db_connection)
    assert len(queue) == expected_active
    assert all(reason == "new" for _, reason in queue)


def test_land_pages_chunk_computes_count_and_blocks_empty_overwrites(
    db_connection: Connection[Any],
) -> None:
    """Empty wikitext or 0-match payloads can never overwrite real landed pages."""
    spec = _make_spec()
    land_event_targets(db_connection, [spec])
    key = _make_page_key(spec)
    now = datetime.now(tz=UTC)

    # Even if summary.received_count is wrong (e.g. 99), land_pages_chunk
    # computes received_count directly from len(parsed_payload["matches"]).
    good_payload = _make_payload(match_count=2)
    blocked = land_page_raw(
        db_connection,
        FetchSummary(
            key=key,
            status_code=200,
            received_count=99,
            payload_sha256=_SHA_A,
            fetched_at=now,
            error=None,
        ),
        good_payload,
    )
    assert blocked == []

    stored = db_connection.execute(
        """
        SELECT received_count, payload_sha256, revid
        FROM ingest_multisport.pages_raw
        WHERE page_key = 'olympics_2024_ms';
        """
    ).fetchone()
    assert stored == {"received_count": 2, "payload_sha256": _SHA_A, "revid": 123000001}

    # 1. A 0-match payload must NOT overwrite real landed data.
    zero_matches_payload = _make_payload(match_count=0, revid=123000999)
    blocked_zero = land_pages_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=key,
                    status_code=200,
                    received_count=5,  # forged count still blocked!
                    payload_sha256=_SHA_B,
                    fetched_at=now + timedelta(minutes=5),
                    error=None,
                ),
                zero_matches_payload,
            )
        ],
    )
    assert blocked_zero == [key]

    # 2. Blank wikitext (even with non-empty matches) must NOT overwrite real data.
    blank_wikitext_payload = _make_payload(
        raw_wikitext="   \n\t  ",
        match_count=3,
        revid=123000888,
    )
    blocked_blank = land_pages_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=key,
                    status_code=200,
                    received_count=3,
                    payload_sha256=_SHA_B,
                    fetched_at=now + timedelta(minutes=10),
                    error=None,
                ),
                blank_wikitext_payload,
            )
        ],
    )
    assert blocked_blank == [key]

    # Original landed row remains completely untouched.
    after = db_connection.execute(
        """
        SELECT received_count, payload_sha256, revid
        FROM ingest_multisport.pages_raw
        WHERE page_key = 'olympics_2024_ms';
        """
    ).fetchone()
    assert after == {"received_count": 2, "payload_sha256": _SHA_A, "revid": 123000001}


def test_pages_pending_empty_retry_cooldowns_and_force_mode(
    db_connection: Connection[Any],
) -> None:
    """Verify ``empty_retry`` 24h window, cooldown backoff/recovery, and ``force``."""
    spec_recent_empty = _make_spec(
        page_key="evt_recent_empty",
        page_title="Recent Empty Page",
    )
    spec_stale_empty = _make_spec(
        page_key="evt_stale_empty",
        page_title="Stale Empty Page",
    )
    spec_settled = _make_spec(
        page_key="evt_settled",
        page_title="Settled Page",
    )
    land_event_targets(
        db_connection,
        [spec_recent_empty, spec_stale_empty, spec_settled],
    )

    now = datetime.now(tz=UTC)
    # Land a 0-match row 2 hours ago (too fresh for empty_retry),
    # a 0-match row 25 hours ago (eligible for empty_retry),
    # and a 2-match row (settled).
    assert (
        land_pages_chunk(
            db_connection,
            [
                (
                    FetchSummary(
                        key=_make_page_key(spec_recent_empty),
                        status_code=200,
                        received_count=0,
                        payload_sha256=_SHA_A,
                        fetched_at=now - timedelta(hours=2),
                        error=None,
                    ),
                    _make_payload(
                        page_key="evt_recent_empty",
                        page_id=101,
                        revid=201,
                        match_count=0,
                    ),
                ),
                (
                    FetchSummary(
                        key=_make_page_key(spec_stale_empty),
                        status_code=200,
                        received_count=0,
                        payload_sha256=_SHA_A,
                        fetched_at=now - timedelta(hours=25),
                        error=None,
                    ),
                    _make_payload(
                        page_key="evt_stale_empty",
                        page_id=102,
                        revid=202,
                        match_count=0,
                    ),
                ),
                (
                    FetchSummary(
                        key=_make_page_key(spec_settled),
                        status_code=200,
                        received_count=2,
                        payload_sha256=_SHA_A,
                        fetched_at=now - timedelta(hours=48),
                        error=None,
                    ),
                    _make_payload(
                        page_key="evt_settled",
                        page_id=103,
                        revid=203,
                        match_count=2,
                    ),
                ),
            ],
        )
        == []
    )

    assert [(k.page_key, reason) for k, reason in pending_pages(db_connection)] == [
        ("evt_stale_empty", "empty_retry")
    ]

    # A recent failure suppresses evt_stale_empty via ingest_run_cooldowns.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_MULTISPORT_WIKI_PAGE,
            entity_key="evt_stale_empty",
            status=STATUS_FAILED,
            started_at=now - timedelta(minutes=5),
            http_status=503,
            error="upstream 503",
        ),
        schema="ingest_multisport",
    )
    assert pending_pages(db_connection) == []

    # Force mode bypasses pages_pending and cooldowns for all active targets.
    forced = pending_pages(db_connection, force=True)
    assert [k.page_key for k, _ in forced] == [
        "evt_recent_empty",
        "evt_settled",
        "evt_stale_empty",
    ]

    # A subsequent succeeded run clears the cooldown.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_MULTISPORT_WIKI_PAGE,
            entity_key="evt_stale_empty",
            status=STATUS_SUCCEEDED,
            started_at=now,
            http_status=200,
            received_count=0,
            payload_sha256=_SHA_A,
        ),
        schema="ingest_multisport",
    )
    assert [(k.page_key, reason) for k, reason in pending_pages(db_connection)] == [
        ("evt_stale_empty", "empty_retry")
    ]


def test_reparse_landed_pages_updates_and_refuses_zero_matches(
    db_connection: Connection[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Offline reparse updates parsed_payload and refuses 0-match overwrites."""
    spec = _make_spec(page_key="olympics_2024_ms")
    land_event_targets(db_connection, [spec])
    key = _make_page_key(spec)
    now = datetime.now(tz=UTC)

    land_page_raw(
        db_connection,
        FetchSummary(
            key=key,
            status_code=200,
            received_count=2,
            payload_sha256=_SHA_A,
            fetched_at=now,
            error=None,
        ),
        _make_payload(match_count=2, parser_version="1"),
    )

    monkeypatch.setattr(
        "tt_stats.multisport.reparse.PAGE_SPECS_BY_KEY",
        {spec.page_key: spec},
    )

    # 1. Reparse returning 0 matches is refused; DB row stays untouched.
    monkeypatch.setattr(
        "tt_stats.multisport.reparse.parse_page_wikitext",
        lambda _spec, _wt, **_kw: {
            "parser_version": "2",
            "page_key": spec.page_key,
            "event_key": spec.event_key,
            "lang": spec.lang,
            "ties": [],
            "matches": [],
            "players": [],
            "diagnostics": {"unparsed_blocks": []},
        },
    )
    outcome_refused = reparse_landed_pages(db_connection)
    assert outcome_refused.total == 1
    assert outcome_refused.updated == 0
    assert outcome_refused.skipped_or_failed == 1

    still_v1 = db_connection.execute(
        "SELECT parser_version, received_count FROM ingest_multisport.pages_raw "
        "WHERE page_key = 'olympics_2024_ms';"
    ).fetchone()
    assert still_v1 == {"parser_version": "1", "received_count": 2}

    # 2. Reparse returning valid matches updates parsed_payload & parser_version.
    monkeypatch.setattr(
        "tt_stats.multisport.reparse.parse_page_wikitext",
        lambda _spec, _wt, **_kw: {
            "parser_version": "2",
            "page_key": spec.page_key,
            "event_key": spec.event_key,
            "lang": spec.lang,
            "ties": [],
            "matches": [
                {"source_match_id": "m1"},
                {"source_match_id": "m2"},
                {"source_match_id": "m3"},
            ],
            "players": [],
            "diagnostics": {"unparsed_blocks": []},
        },
    )
    outcome_ok = reparse_landed_pages(db_connection)
    assert outcome_ok.total == 1
    assert outcome_ok.updated == 1
    assert outcome_ok.skipped_or_failed == 0

    now_v2 = db_connection.execute(
        "SELECT parser_version, received_count FROM ingest_multisport.pages_raw "
        "WHERE page_key = 'olympics_2024_ms';"
    ).fetchone()
    assert now_v2 == {"parser_version": "2", "received_count": 3}
