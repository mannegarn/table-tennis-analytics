"""Unit tests for ETTU discovery and collection modules."""

from __future__ import annotations

import logging
from contextlib import nullcontext
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.ettu_api import EttuClient
from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.collector import (
    BLOCKED_LANDING_ERROR,
    PayloadShapeError,
    collect,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_ETTU_CATEGORY_MATCHES,
    ENDPOINT_ETTU_EVENT_PARTICIPANTS,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    RunRecord,
)
from tt_stats.ettu import discover, matches, participants
from tt_stats.ettu.land import CategoryKey, CategoryTarget, EventKey, EventTarget


def _settings() -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    return Settings(**values)


# --- discover_targets -------------------------------------------------------


async def test_discover_targets_filters_logs_skipped_and_loads_stages(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="tt_stats.ettu.discover")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ott/v1/get_events":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "total": 4,
                    "data": [
                        {
                            "id": 167,
                            "name": "2026 European Individual Championships",
                            "published": True,
                            "is_deleted": False,
                            "event_type": "T",
                            "event_status": 15,
                            "event_start_date": "2026-10-11 09:00:00",
                            "event_end_date": "2026-10-18t21:00:00Z",
                        },
                        {
                            "id": 96,
                            "name": "2026 CCB Europe Top16 Cup",
                            "published": True,
                            "is_deleted": False,
                            "event_type": "T",
                            "event_status": 15,
                            "event_start_date": "2026-02-05T00:00:00+01:00",
                            "event_end_date": "2026-02-08",
                        },
                        {
                            "id": 103,
                            "name": "ETTU Europe Trophy Grand Final",
                            "published": True,
                            "is_deleted": False,
                            "event_status": 15,
                            "event_start_date": "2026-04-24",
                            "event_end_date": "2026-04-26",
                        },
                        {
                            "id": 186,
                            "name": "EYC TEST 2",
                            "published": True,
                            "is_deleted": False,
                            "event_status": 1,
                            "event_start_date": "2026-12-17",
                            "event_end_date": "2026-12-20",
                        },
                    ],
                },
            )
        if request.url.path == "/ott/v1/get_events_categories":
            eid = request.url.params["event_id"]
            if eid == "167":
                return httpx.Response(
                    200,
                    json={
                        "code": 200,
                        "data": [
                            {
                                "id": 787,
                                "event_category_id": 787,
                                "abbr": "MS",
                                "name": "   ",
                                "category_display_label": "Men's Singles",
                                "participant_type_id": 1,
                                "gender_id": 1,
                            },
                            {
                                "id": 788,
                                "event_category_id": 788,
                                "abbr": "WS",
                                "name": None,
                                "participant_type_id": 1,
                                "gender_id": 2,
                            },
                        ],
                    },
                )
            return httpx.Response(200, json={"code": 200, "data": []})
        if request.url.path == "/ott/v1/get_stages":
            cid = int(request.url.params["event_category_id"])
            return httpx.Response(
                200,
                json={"code": 200, "data": [{"id": cid * 10, "name": "Main Draw"}]},
            )
        return httpx.Response(404, json={"detail": "not found"})

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        events, categories = await discover.discover_targets(client)

    assert [e.event_id for e in events] == [96, 167]
    assert events[0].competition_family == "europe_top_16"
    assert events[0].start_date == date(2026, 2, 5)
    assert events[1].start_date == date(2026, 10, 11)
    assert events[1].end_date == date(2026, 10, 18)
    assert [
        (c.event_id, c.event_category_id, c.category_abbr, c.category_name)
        for c in categories
    ] == [
        (167, 787, "MS", "Men's Singles"),
        (167, 788, "WS", "WS"),
    ]
    assert categories[0].stages_json == [{"id": 7870, "name": "Main Draw"}]

    skipped_logs = [
        r for r in caplog.records if r.getMessage() == "ettu_discover_skipped_events"
    ]
    assert len(skipped_logs) == 1
    assert skipped_logs[0].__dict__["count"] == 2

    # Filtering to --event-ids works and rejects out-of-scope or invalid lists
    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        filtered_events, filtered_cats = await discover.discover_targets(
            client, event_ids=[167, 167]
        )
        assert [e.event_id for e in filtered_events] == [167]
        assert len(filtered_cats) == 2

        with pytest.raises(ValueError, match="Unknown or out-of-scope"):
            await discover.discover_targets(client, event_ids=[103])

        with pytest.raises(ValueError, match="cannot be empty"):
            await discover.discover_targets(client, event_ids=[])

        with pytest.raises(ValueError, match="positive integers"):
            await discover.discover_targets(client, event_ids=[1, True])


@pytest.mark.parametrize(
    ("events_payload", "match"),
    [
        ([], "No published ETTU events"),
        (
            [
                {
                    "id": 103,
                    "name": "ETTU Europe Trophy Grand Final",
                    "published": True,
                }
            ],
            "No in-scope senior ETTU events",
        ),
        (
            [
                {
                    "id": 96,
                    "name": "2026 CCB Europe Top16 Cup",
                    "published": True,
                    "event_status": 15,
                    "event_start_date": "2026-02-05Tgarbage",
                    "event_end_date": "2026-02-08",
                }
            ],
            "unparseable event_start_date",
        ),
        (
            [
                {
                    "id": 96,
                    "name": "2026 CCB Europe Top16 Cup",
                    "published": True,
                    "event_status": True,
                    "event_start_date": "2026-02-05",
                    "event_end_date": "2026-02-08",
                }
            ],
            "invalid event_status",
        ),
    ],
)
async def test_discover_targets_rejects_bad_catalogs(
    events_payload: list[dict[str, Any]],
    match: str,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 200, "total": len(events_payload), "data": events_payload},
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiPayloadError, match=match):
            await discover.discover_targets(client)


@pytest.mark.parametrize(
    ("categories_payload", "match"),
    [
        ([{"id": 787, "event_category_id": 999, "name": "MS"}], "mismatched id"),
        ([{"id": True, "event_category_id": 1, "name": "MS"}], "invalid id"),
        (
            [
                {"id": 787, "event_category_id": 787, "name": "MS"},
                {"id": 787, "event_category_id": 787, "name": "MS dup"},
            ],
            "duplicate event_category_id",
        ),
        ([{"id": 787, "abbr": 123, "name": "MS"}], "invalid abbr"),
    ],
)
async def test_discover_targets_rejects_bad_categories(
    categories_payload: list[dict[str, Any]],
    match: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ott/v1/get_events":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "total": 1,
                    "data": [
                        {
                            "id": 167,
                            "name": "2026 European Individual Championships",
                            "published": True,
                            "event_status": 15,
                            "event_start_date": "2026-10-11",
                            "event_end_date": "2026-10-18",
                        }
                    ],
                },
            )
        return httpx.Response(200, json={"code": 200, "data": categories_payload})

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiPayloadError, match=match):
            await discover.discover_targets(client)


async def test_discover_targets_propagates_stage_failure_cleanly() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ott/v1/get_events":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "total": 1,
                    "data": [
                        {
                            "id": 167,
                            "name": "2026 European Individual Championships",
                            "published": True,
                            "event_status": 15,
                            "event_start_date": "2026-10-11",
                            "event_end_date": "2026-10-18",
                        }
                    ],
                },
            )
        if request.url.path == "/ott/v1/get_events_categories":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": [
                        {"id": 787, "name": "MS"},
                        {"id": 788, "name": "WS"},
                    ],
                },
            )
        if request.url.params.get("event_category_id") == "788":
            return httpx.Response(404, json={"msg": "missing"})
        return httpx.Response(200, json={"code": 200, "data": []})

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiRequestError, match="404"):
            await discover.discover_targets(client)


def test_discover_main_cli_exit_codes(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ev = EventTarget(
        event_id=96,
        competition_family="europe_top_16",
        event_name="2026 CCB Europe Top16 Cup",
        event_type="T",
        event_status=15,
        start_date=date(2026, 2, 5),
        end_date=date(2026, 2, 8),
        raw_event={"id": 96},
    )
    cats = [
        CategoryTarget(
            event_category_id=390,
            event_id=96,
            category_abbr="MS",
            category_name="MS",
            participant_type_id=1,
            gender_id=1,
            raw_category={"id": 390},
            stages_json=[],
        ),
        CategoryTarget(
            event_category_id=391,
            event_id=96,
            category_abbr="WS",
            category_name="WS",
            participant_type_id=1,
            gender_id=2,
            raw_category={"id": 391},
            stages_json=[],
        ),
    ]

    monkeypatch.setattr(discover, "configure_logging", lambda: None)
    monkeypatch.setattr(discover, "get_settings", _settings)
    monkeypatch.setattr(discover, "quiet_http_logs", lambda _s: None)
    monkeypatch.setattr(discover, "get_connection", lambda **_kw: nullcontext(object()))

    async def _ok_run(
        *, event_ids: Any
    ) -> tuple[list[EventTarget], list[CategoryTarget]]:
        assert event_ids == [96]
        return [ev], cats

    monkeypatch.setattr(discover, "_run_discover", _ok_run)
    monkeypatch.setattr(
        discover,
        "land_discovery_targets",
        lambda _c, e, c: (len(e), len(c)),
    )
    assert discover.main(["--event-ids", "96"]) == 0
    assert "Discovered 1 event and 2 categories ->" in capsys.readouterr().out

    def _bad_land(_c: Any, _e: Any, _cats: Any) -> tuple[int, int]:
        raise ValueError("duplicate event_category_id")

    monkeypatch.setattr(discover, "land_discovery_targets", _bad_land)
    assert discover.main(["--event-ids", "96"]) == 1
    assert (
        "ETTU discovery failed: duplicate event_category_id" in capsys.readouterr().err
    )

    async def _fail_run(*, event_ids: Any) -> Any:
        raise ApiPayloadError("upstream broken")

    monkeypatch.setattr(discover, "_run_discover", _fail_run)
    assert discover.main([]) == 1
    assert "ETTU discovery failed" in capsys.readouterr().err

    with pytest.raises(SystemExit) as exc_info:
        discover.main(["--event-ids", "0"])
    assert exc_info.value.code == 2


def test_matches_and_participants_main_reject_non_positive_event_ids() -> None:
    with pytest.raises(SystemExit) as m_exc:
        matches.main(["--event-ids", "0"])
    assert m_exc.value.code == 2

    with pytest.raises(SystemExit) as p_exc:
        participants.main(["--event-ids", "-5"])
    assert p_exc.value.code == 2


# --- matches.check_payload & participants.check_payload ---------------------


def test_matches_check_payload_accepts_valid_and_rejects_bad_rows() -> None:
    key = CategoryKey(event_category_id=787, event_id=167)

    empty = matches.check_payload(key, [])
    assert empty.received_count == 0
    assert empty.error is None

    valid = matches.check_payload(
        key,
        [
            {
                "id": 28896,
                "status": "SCORED",
                "event_category_id": 787,
                "live_score_json": {"event_id": 167},
                "sub_matches": [
                    {"id": 29197, "status": "SCORED"},
                    {"id": 29198, "status": "NOT_STARTED"},
                ],
            }
        ],
    )
    assert valid.received_count == 1
    assert valid.error is None
    assert valid.facts == {"sub_matches": 2}

    with pytest.raises(PayloadShapeError):
        matches.check_payload(key, {"not": "a list"})

    bad_event = matches.check_payload(
        key,
        [{"id": 1, "status": "SCORED", "live_score_json": {"event_id": 999}}],
    )
    assert bad_event.error is not None
    assert "does not match requested event 167" in bad_event.error

    bool_event = matches.check_payload(
        key,
        [{"id": 1, "status": "SCORED", "live_score_json": {"event_id": True}}],
    )
    assert bool_event.error is not None
    assert "does not match requested event 167" in bool_event.error

    bad_cat = matches.check_payload(
        key,
        [{"id": 1, "status": "SCORED", "event_category_id": 999}],
    )
    assert bad_cat.error is not None
    assert "does not match requested category 787" in bad_cat.error

    bad_sub_shape = matches.check_payload(
        key,
        [{"id": 1, "status": "SCORED", "sub_matches": "bad"}],
    )
    assert bad_sub_shape.error is not None
    assert "is not a list" in bad_sub_shape.error

    bad_sub = matches.check_payload(
        key,
        [{"id": True, "status": "", "sub_matches": ["not-dict", {"id": 0}]}],
    )
    assert bad_sub.error is not None
    assert "invalid 'id'" in bad_sub.error


def test_participants_check_payload_accepts_valid_and_rejects_bad_rows() -> None:
    key = EventKey(event_id=167)

    empty = participants.check_payload(key, {"code": 200, "data": {"participants": []}})
    assert empty.received_count == 0
    assert empty.error is None

    valid = participants.check_payload(
        key,
        {
            "code": 200,
            "data": {"count": 1, "participants": [{"id": 25160, "event_id": 167}]},
        },
    )
    assert valid.received_count == 1
    assert valid.error is None

    with pytest.raises(PayloadShapeError):
        participants.check_payload(key, [])

    with pytest.raises(PayloadShapeError):
        participants.check_payload(key, {"code": 200, "data": None})

    bad = participants.check_payload(
        key,
        {
            "code": 200,
            "data": {"participants": [{"id": 0, "event_id": 999}]},
        },
    )
    assert bad.error is not None
    assert "does not match requested event 167" in bad.error

    bool_ev = participants.check_payload(
        key,
        {
            "code": 200,
            "data": {"participants": [{"id": 1, "event_id": True}]},
        },
    )
    assert bool_ev.error is not None
    assert "does not match requested event 167" in bool_ev.error


# --- collect() loop integration with mock EttuClient ------------------------


async def test_collect_loops_record_runs_and_mark_blocked_overwrites() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ott/v1/matches":
            cid = request.url.params["event_category_id"]
            if cid == "787":
                return httpx.Response(200, json=[{"id": 1, "status": "SCORED"}])
            return httpx.Response(200, json=[])
        if request.url.path == "/ott/v1/get_event_participants":
            body = {
                "code": 200,
                "data": {"count": 1, "participants": [{"id": 10, "event_id": 167}]},
            }
            return httpx.Response(200, json=body)
        return httpx.Response(404, json={"detail": "not found"})

    match_runs: list[RunRecord] = []
    part_runs: list[RunRecord] = []
    k_ok = CategoryKey(event_category_id=787, event_id=167)
    k_blocked = CategoryKey(event_category_id=788, event_id=167)
    ev_key = EventKey(event_id=167)

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        match_results = await collect(
            matches.CATEGORY_MATCHES,
            [k_ok, k_blocked],
            client=client,
            land_chunk=lambda _items: [k_blocked],
            record=lambda batch: match_runs.extend(batch),
        )
        part_results = await collect(
            participants.EVENT_PARTICIPANTS,
            [ev_key],
            client=client,
            land_chunk=lambda _items: [],
            record=lambda batch: part_runs.extend(batch),
        )

    assert match_results[0].error is None
    assert match_results[1].error == BLOCKED_LANDING_ERROR
    assert [(r.endpoint, r.entity_key, r.status) for r in match_runs] == [
        (ENDPOINT_ETTU_CATEGORY_MATCHES, "787", STATUS_SUCCEEDED),
        (ENDPOINT_ETTU_CATEGORY_MATCHES, "788", STATUS_FAILED),
    ]
    assert part_results[0].error is None
    assert part_results[0].received_count == 1
    assert [(r.endpoint, r.entity_key, r.status) for r in part_runs] == [
        (ENDPOINT_ETTU_EVENT_PARTICIPANTS, "167", STATUS_SUCCEEDED),
    ]
    assert isinstance(part_results[0].fetched_at, datetime)
    assert part_results[0].fetched_at.tzinfo == UTC
