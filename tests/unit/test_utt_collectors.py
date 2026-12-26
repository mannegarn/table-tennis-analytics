"""Unit tests for India UTT discovery, fixtures, and match-center collectors."""

from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.utt_api import UttClient
from tt_stats.core.clients.utt_routes import (
    DEFAULT_UTT_USER_AGENT,
    MAX_UTT_SEASON_NUMBER,
)
from tt_stats.core.collector import (
    BLOCKED_LANDING_ERROR,
    FetchSummary,
    PayloadShapeError,
    collect,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_UTT_FIXTURES,
    ENDPOINT_UTT_MATCH_CENTER,
    RunRecord,
)
from tt_stats.utt import discover as utt_discover
from tt_stats.utt import matches as utt_matches
from tt_stats.utt import schedule as utt_schedule
from tt_stats.utt.land import (
    MatchKey,
    SeasonTarget,
    count_fixture_ties,
    count_populated_rubbers,
    land_fixtures_chunk,
    land_matches_chunk,
    land_season_targets,
    parse_optional_non_negative_score,
)

SHA_A = "a" * 64
SLUG_S6 = "ahmedabad-sg-pipers-vs-dempo-goa-challengers"
SLUG_S7 = "7-dempo-goa-challengers-vs-dabang-delhi-ttc-2a0f81"


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "utt_user_agent": DEFAULT_UTT_USER_AGENT,
        "utt_max_concurrent_requests": 3,
        "utt_start_season": 6,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


def _match_center_payload(
    *,
    slug: str = SLUG_S7,
    season: str = "7",
    populated_rubbers: int = 5,
    event_status: str = "Completed",
    team1_score: str = "8",
    team2_score: str = "4",
    include_empty_shells: int = 0,
) -> dict[str, Any]:
    rubbers: list[dict[str, Any]] = []
    for idx in range(populated_rubbers):
        rubbers.append(
            {
                "id": f"m{idx + 1}",
                "matchTitle": f"Match {idx + 1}",
                "team_1_players": [
                    {"player_id": f"p1_{idx}", "player_name": "Harmeet Desai"}
                ],
                "team_2_players": [
                    {"player_id": f"p2_{idx}", "player_name": "Sathiyan Gnanasekaran"}
                ],
                "team_1_score": "2",
                "team_2_score": "1",
                "games": [
                    {
                        "id": f"g{idx}_1",
                        "title": "Game 1",
                        "team_1_Game_Score": "11",
                        "team_2_Game_Score": "8",
                    }
                ],
                "stats": [],
            }
        )
    for idx in range(include_empty_shells):
        rubbers.append(
            {
                "id": f"empty_{idx}",
                "matchTitle": f"Match {populated_rubbers + idx + 1}",
                "team_1_players": [],
                "team_2_players": [],
                "team_1_score": "",
                "team_2_score": "0",
                "games": [
                    {
                        "id": f"eg_{idx}",
                        "title": "Game 1",
                        "team_1_Game_Score": "0",
                        "team_2_Game_Score": "",
                    }
                ],
                "stats": [],
            }
        )
    return {
        "data": {
            "season": season,
            "slug": slug,
            "event_status": event_status,
            "team1": {"team_name": "Dempo Goa Challengers", "score": team1_score},
            "team2": {"team_name": "Dabang Delhi T.T.C.", "score": team2_score},
            "matches": rubbers,
        },
        "poll": False,
    }


def _fixtures_payload(
    season: int = 7,
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    rows = (
        items
        if items is not None
        else [
            {
                "season": {"title": str(season)},
                "fixtureTitle": "League",
                "slug": SLUG_S7,
                "date": "2026-07-09T14:00:00.000Z",
                "eventStatus": "Completed",
                "team1Score": "8",
                "team2Score": "7",
            }
        ]
    )
    return {"data": {"fixturesAndResults": rows}}


# --- CLI argument, season list, score & timestamp validation ----------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("6", 6), (" 7 ", 7), (str(MAX_UTT_SEASON_NUMBER), MAX_UTT_SEASON_NUMBER)],
)
def test_parse_positive_season_arg_valid(raw: str, expected: int) -> None:
    assert utt_discover.parse_positive_season_arg(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        " ",
        "0",
        "-1",
        "abc",
        "6.5",
        "\uff16",
        str(MAX_UTT_SEASON_NUMBER + 1),
        "999999",
        "1" * 1000,
    ],
)
def test_parse_positive_season_arg_invalid(raw: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        utt_discover.parse_positive_season_arg(raw)


def test_validate_season_number_list_dedupes_and_rejects_bad_values() -> None:
    assert utt_discover.validate_season_number_list([7, 6, 7]) == [7, 6]
    for bad in ([], [0], [-1], [True], [6, True], ["6"], [MAX_UTT_SEASON_NUMBER + 1]):
        with pytest.raises(ValueError, match="season"):
            utt_discover.validate_season_number_list(bad)  # type: ignore[arg-type]


def test_parse_optional_non_negative_score() -> None:
    assert parse_optional_non_negative_score(None) is None
    assert parse_optional_non_negative_score("") is None
    assert parse_optional_non_negative_score("   ") is None
    assert parse_optional_non_negative_score(0) == 0
    assert parse_optional_non_negative_score(" 11 ") == 11
    for bad in (True, False, -1, 1.5, "11-9", "abc", 40_000, "40000"):
        with pytest.raises(ValueError, match="score"):
            parse_optional_non_negative_score(bad)


def test_parse_optional_iso_timestamptz() -> None:
    parse = utt_discover._parse_optional_iso_timestamptz
    assert parse(None, field_name="publishedAt", context="ctx") is None
    assert parse("", field_name="publishedAt", context="ctx") is None
    assert parse("   ", field_name="publishedAt", context="ctx") is None
    assert parse(
        "2026-05-26T11:29:23.550Z", field_name="publishedAt", context="ctx"
    ) == datetime(2026, 5, 26, 11, 29, 23, 550000, tzinfo=UTC)
    assert parse(
        "2026-05-26T17:00:00+05:30", field_name="publishedAt", context="ctx"
    ) == datetime(2026, 5, 26, 11, 30, 0, tzinfo=UTC)
    assert parse(
        "2026-05-26 12:00:00", field_name="publishedAt", context="ctx"
    ) == datetime(2026, 5, 26, 12, 0, 0, tzinfo=UTC)

    for bad in (
        "2026-W01-1",
        "20260526",
        "0001-01-01",
        "2026-02-29T10:00:00Z",
        "not-a-timestamp",
        123,
        True,
    ):
        with pytest.raises(ApiPayloadError):
            parse(bad, field_name="publishedAt", context="ctx")


# --- discover_targets & discover.main ---------------------------------------


async def test_discover_targets_skips_pre_s6_and_computes_max_before_filter() -> None:
    seasons_payload = {
        "data": [
            {
                # Season 4 below start_season=6 with malformed fields -> skipped safely.
                "id": "bad",
                "documentId": "",
                "title": "4",
                "publishedAt": "bad-date",
                "activeSeason": "yes",
            },
            {
                "id": 5,
                "documentId": "doc_s5_00000000000000000",
                "title": "5",
                "publishedAt": "2024-08-01T10:00:00.000Z",
                "activeSeason": False,
            },
            {
                "id": 99,
                "documentId": "doc_test_000000000000000",
                "title": "7 Test",
                "activeSeason": False,
            },
            {
                "id": 6,
                "documentId": "doc_s6_00000000000000000",
                "title": "6",
                "publishedAt": "2025-05-01T10:00:00.000Z",
                "activeSeason": False,
            },
            {
                "id": 7,
                "documentId": "doc_s7_00000000000000000",
                "title": "7",
                "publishedAt": "2026-05-26T11:29:23.550Z",
                "activeSeason": True,
            },
        ],
        "meta": {"pagination": {"page": 1, "pageSize": 25, "pageCount": 1, "total": 5}},
    }

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=seasons_payload)

    async with UttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        all_targets, current_all = await utt_discover.discover_targets(
            client, start_season=6
        )
        # Filtered --seasons 6 MUST still compute current_season_number = 7!
        filtered, current_filtered = await utt_discover.discover_targets(
            client, seasons=[6], start_season=6
        )
        # Explicit --seasons 5 overrides start_season=6 while keeping current = 7.
        explicit_s5, current_s5 = await utt_discover.discover_targets(
            client, seasons=[5], start_season=6
        )

    assert current_all == 7
    assert [
        (t.season_number, t.is_active_upstream, t.is_current_season)
        for t in all_targets
    ] == [
        (6, False, False),
        (7, True, True),
    ]
    assert current_filtered == 7
    assert [(t.season_number, t.is_current_season) for t in filtered] == [(6, False)]
    assert current_s5 == 7
    assert [(t.season_number, t.is_current_season) for t in explicit_s5] == [(5, False)]


async def test_discover_targets_rejects_duplicates_unknowns_and_empty() -> None:
    async def _run(
        data: list[dict[str, Any]],
        *,
        seasons: list[int] | None = None,
    ) -> Any:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"data": data})

        async with UttClient(
            settings=_settings(),
            transport=httpx.MockTransport(handler),
        ) as client:
            return await utt_discover.discover_targets(
                client, seasons=seasons, start_season=6
            )

    with pytest.raises(ApiPayloadError, match="No seasons"):
        await _run([])

    with pytest.raises(ApiPayloadError, match="No in-scope"):
        await _run([{"id": 5, "documentId": "d5", "title": "5"}])

    with pytest.raises(ApiPayloadError, match="duplicate season_number"):
        await _run(
            [
                {"id": 6, "documentId": "doc6a", "title": "6"},
                {"id": 60, "documentId": "doc6b", "title": "6"},
            ]
        )

    with pytest.raises(ApiPayloadError, match="duplicate documentId"):
        await _run(
            [
                {"id": 6, "documentId": "same_doc", "title": "6"},
                {"id": 7, "documentId": "same_doc", "title": "7"},
            ]
        )

    with pytest.raises(ValueError, match="Unknown UTT season"):
        await _run([{"id": 6, "documentId": "doc6", "title": "6"}], seasons=[8])


def test_discover_main_success_and_error_handling(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sample_target = SeasonTarget(
        season_number=7,
        season_document_id="doc_s7",
        season_api_id=7,
        published_at=datetime(2026, 5, 26, tzinfo=UTC),
        is_active_upstream=True,
        is_current_season=True,
        raw_season={"id": 7, "title": "7"},
    )
    monkeypatch.setattr(utt_discover, "configure_logging", lambda: None)
    monkeypatch.setattr(utt_discover, "get_settings", _settings)
    monkeypatch.setattr(utt_discover, "quiet_http_logs", lambda _s: None)
    monkeypatch.setattr(
        utt_discover,
        "get_connection",
        lambda autocommit=True: nullcontext(object()),
    )

    async def _ok_run(**_kwargs: Any) -> tuple[list[SeasonTarget], int]:
        return [sample_target], 7

    monkeypatch.setattr(utt_discover, "_run_discover", _ok_run)
    monkeypatch.setattr(utt_discover, "land_season_targets", lambda *_a, **_kw: 2)
    assert utt_discover.main(["--seasons", "6", "7"]) == 0
    assert (
        "Discovered 2 seasons -> ingest_utt.season_targets" in capsys.readouterr().out
    )

    # Landing ValueError must be caught inside main's error boundary.
    def _boom_land(*_a: Any, **_kw: Any) -> int:
        raise ValueError("conflict on doc id")

    monkeypatch.setattr(utt_discover, "land_season_targets", _boom_land)
    assert utt_discover.main([]) == 1
    assert "UTT discovery failed: conflict on doc id" in capsys.readouterr().err

    async def _boom_api(**_kwargs: Any) -> tuple[list[SeasonTarget], int]:
        raise ApiRequestError("upstream down", status_code=503)

    monkeypatch.setattr(utt_discover, "_run_discover", _boom_api)
    assert utt_discover.main([]) == 1
    assert "UTT discovery failed: upstream down" in capsys.readouterr().err


# --- schedule.check_payload -------------------------------------------------


def test_schedule_check_payload_valid_and_edge_cases() -> None:
    payload = _fixtures_payload(
        6,
        items=[
            {
                "season": {"title": "6"},
                "slug": SLUG_S6,
                "date": "2025-06-01T14:00:00.000Z",
                "eventStatus": None,
                "team1Score": "10",
                "team2Score": "5",
            },
            {
                # Draft fixture with null slug and blank scores allowed in raw payload.
                "season": {"title": "6"},
                "slug": None,
                "date": "2025-06-02T14:00:00.000Z",
                "eventStatus": "Completed",
                "team1Score": "",
                "team2Score": "",
            },
        ],
    )
    checked = utt_schedule.check_payload(6, payload)
    assert checked.error is None
    assert checked.received_count == 2
    assert checked.facts == {"with_slug": 1, "completed_ties": 1}


@pytest.mark.parametrize(
    "bad_payload",
    [
        [],
        {"data": []},
        {"data": {"fixturesAndResults": {}}},
        {"data": {"fixturesAndResults": ["not-a-dict"]}},
    ],
)
def test_schedule_check_payload_shape_errors(bad_payload: Any) -> None:
    with pytest.raises(PayloadShapeError):
        utt_schedule.check_payload(6, bad_payload)


@pytest.mark.parametrize(
    ("row", "expected_fragment"),
    [
        ({"season": "6"}, "invalid 'season'"),
        ({"season": {"title": "7"}}, "does not match requested season 6"),
        ({"season": {"title": True}}, "does not match requested season 6"),
        ({"slug": 123}, "invalid 'slug'"),
        ({"slug": "../bad"}, "invalid 'slug'"),
        ({"date": 20250601}, "invalid 'date'"),
        ({"team1Score": True}, "invalid 'team1Score'"),
        ({"team2Score": "-1"}, "invalid 'team2Score'"),
        ({"eventStatus": 1}, "invalid 'eventStatus'"),
    ],
)
def test_schedule_check_payload_row_errors(
    row: dict[str, Any],
    expected_fragment: str,
) -> None:
    checked = utt_schedule.check_payload(6, _fixtures_payload(6, items=[row]))
    assert checked.error is not None
    assert expected_fragment in checked.error


# --- matches.check_payload & count_populated_rubbers ------------------------


def test_count_populated_rubbers_distinguishes_real_vs_empty_shells() -> None:
    assert count_populated_rubbers(None) == 0
    assert count_populated_rubbers({"data": {"matches": []}}) == 0
    assert (
        count_populated_rubbers(
            _match_center_payload(populated_rubbers=0, include_empty_shells=5)
        )
        == 0
    )
    assert (
        count_populated_rubbers(
            _match_center_payload(populated_rubbers=4, include_empty_shells=1)
        )
        == 4
    )
    # S6 TIE 7 M4 style: blank rubber scores but valid games + players.
    s6_blank_score = {
        "data": {
            "matches": [
                {
                    "team_1_players": [],
                    "team_2_players": [],
                    "team_1_score": "",
                    "team_2_score": "",
                    "games": [
                        {"team_1_Game_Score": "11", "team_2_Game_Score": "8"},
                    ],
                }
            ]
        }
    }
    assert count_populated_rubbers(s6_blank_score) == 1
    # S7 SF1 M5 style: players populated on unplayed dead rubber with games=[].
    s7_dead_rubber = {
        "data": {
            "matches": [
                {
                    "team_1_players": [{"player_id": "p1", "player_name": "A"}],
                    "team_2_players": [{"player_id": "p2", "player_name": "B"}],
                    "team_1_score": "0",
                    "team_2_score": "0",
                    "games": [],
                }
            ]
        }
    }
    assert count_populated_rubbers(s7_dead_rubber) == 1


def test_matches_check_payload_valid_and_rejections() -> None:
    key = MatchKey(
        tie_slug=SLUG_S7,
        season_number=7,
        schedule_team1_score=8,
        schedule_team2_score=4,
        schedule_event_status="Completed",
    )
    ok = utt_matches.check_payload(key, _match_center_payload(populated_rubbers=5))
    assert ok.error is None
    assert ok.received_count == 5
    assert ok.facts == {"raw_matches": 5}

    # Unplayed tie on match day (0-0, not Completed) with 0 populated rubbers is valid.
    unplayed_key = MatchKey(
        tie_slug=SLUG_S7,
        season_number=7,
        schedule_team1_score=0,
        schedule_team2_score=0,
        schedule_event_status="Upcoming",
    )
    unplayed = utt_matches.check_payload(
        unplayed_key,
        _match_center_payload(
            populated_rubbers=0,
            event_status="Upcoming",
            team1_score="0",
            team2_score="0",
        ),
    )
    assert unplayed.error is None
    assert unplayed.received_count == 0

    # Scored/Completed tie with 0 populated rubbers MUST fail validation.
    empty_completed = utt_matches.check_payload(
        key,
        _match_center_payload(populated_rubbers=0, include_empty_shells=5),
    )
    assert empty_completed.error is not None
    assert "0 populated rubbers" in empty_completed.error

    # Slug mismatch and season mismatch (including boolean True) fail closed.
    bad_slug = utt_matches.check_payload(
        key, _match_center_payload(slug="other-tie", populated_rubbers=5)
    )
    assert bad_slug.error is not None
    assert "data.slug" in bad_slug.error

    bad_season = utt_matches.check_payload(
        key, _match_center_payload(season="6", populated_rubbers=5)
    )
    assert bad_season.error is not None
    assert "data.season" in bad_season.error

    bool_season_payload = _match_center_payload(populated_rubbers=5)
    bool_season_payload["data"]["season"] = True
    bad_bool_season = utt_matches.check_payload(key, bool_season_payload)
    assert bad_bool_season.error is not None
    assert "data.season" in bad_bool_season.error

    bad_games = _match_center_payload(populated_rubbers=1)
    bad_games["data"]["matches"][0]["games"] = ["not-a-dict"]
    assert utt_matches.check_payload(key, bad_games).error is not None

    bad_shapes: tuple[Any, ...] = (
        [],
        {"data": []},
        {"data": {"matches": {}}},
        {"data": {"matches": [1]}},
    )
    for bad_shape in bad_shapes:
        with pytest.raises(PayloadShapeError):
            utt_matches.check_payload(key, bad_shape)


# --- lander input validation (no DB required) -------------------------------


def test_land_validators_fail_fast_before_touching_db() -> None:
    class _ForbiddenConn:
        def transaction(self) -> Any:
            raise AssertionError("DB should not be touched on validation failure")

    conn: Any = _ForbiddenConn()
    assert land_season_targets(conn, []) == 0
    assert land_fixtures_chunk(conn, []) == []
    assert land_matches_chunk(conn, []) == []

    now = datetime.now(tz=UTC)
    t6 = SeasonTarget(6, "doc6", 6, now, False, False, {"title": "6"})
    t7 = SeasonTarget(7, "doc7", 7, now, True, True, {"title": "7"})

    # Duplicate season_number
    with pytest.raises(ValueError, match="duplicate season_number"):
        land_season_targets(
            conn,
            [t6, SeasonTarget(6, "doc6b", 6, now, False, False, {})],
        )

    # Duplicate documentId
    with pytest.raises(ValueError, match="duplicate season_document_id"):
        land_season_targets(
            conn,
            [t6, SeasonTarget(7, "doc6", 7, now, False, True, {})],
        )

    # Multiple current seasons
    with pytest.raises(ValueError, match="multiple seasons marked"):
        land_season_targets(
            conn,
            [SeasonTarget(6, "doc6", 6, now, False, True, {}), t7],
        )

    # Disagreement with current_season_number
    with pytest.raises(ValueError, match="disagrees"):
        land_season_targets(conn, [t6], current_season_number=6)

    # Naive published_at rejected
    with pytest.raises(ValueError, match="timezone-aware"):
        land_season_targets(
            conn,
            [SeasonTarget(7, "doc7", 7, datetime(2026, 5, 26), True, True, {})],
        )

    # Fixtures received_count mismatch MUST fail before SQL overwrite guard!
    bad_fix_summary = FetchSummary(
        key=7,
        status_code=200,
        received_count=5,
        payload_sha256=SHA_A,
        fetched_at=now,
        error=None,
    )
    with pytest.raises(ValueError, match="does not match payload length"):
        land_fixtures_chunk(conn, [(bad_fix_summary, _fixtures_payload(7))])

    # Matches received_count mismatch MUST fail before SQL overwrite guard!
    bad_mc_summary = FetchSummary(
        key=MatchKey(tie_slug=SLUG_S7, season_number=7),
        status_code=200,
        received_count=5,
        payload_sha256=SHA_A,
        fetched_at=now,
        error=None,
    )
    with pytest.raises(ValueError, match="does not match populated rubbers"):
        land_matches_chunk(
            conn,
            [(bad_mc_summary, _match_center_payload(populated_rubbers=2))],
        )

    assert count_fixture_ties(_fixtures_payload(7)) == 1


# --- collector loop & queue helpers -----------------------------------------


async def test_collect_fixtures_and_matches_record_runs_and_blocked_overwrites() -> (
    None
):
    runs: list[RunRecord] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/fixtures":
            return httpx.Response(200, json=_fixtures_payload(7, items=[]))
        return httpx.Response(200, json=_match_center_payload(populated_rubbers=4))

    async with UttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        # Simulate lander blocking empty fixtures overwrite.
        fix_summaries = await collect(
            utt_schedule.FIXTURES,
            [7],
            client=client,
            land_chunk=lambda items: [s.key for s, _ in items],
            record=runs.extend,
        )
        mc_key = MatchKey(
            tie_slug=SLUG_S7,
            season_number=7,
            schedule_team1_score=8,
            schedule_team2_score=4,
            schedule_event_status="Completed",
        )
        mc_summaries = await collect(
            utt_matches.MATCH_CENTER,
            [mc_key],
            client=client,
            land_chunk=lambda _items: [],
            record=runs.extend,
        )

    assert fix_summaries[0].error == BLOCKED_LANDING_ERROR
    assert mc_summaries[0].error is None
    assert mc_summaries[0].received_count == 4
    assert [r.endpoint for r in runs] == [
        ENDPOINT_UTT_FIXTURES,
        ENDPOINT_UTT_MATCH_CENTER,
    ]
    assert runs[0].status == "failed"
    assert runs[0].entity_key == "7"
    assert runs[1].status == "succeeded"
    assert runs[1].entity_key == SLUG_S7


def test_queue_helpers_and_explicit_seasons_sql_reads_fixtures_raw() -> None:
    assert "FROM ingest_utt.fixtures_raw" in utt_matches._EXPLICIT_SEASON_MATCHES_SQL
    assert "ingest_utt.matches_raw" not in utt_matches._EXPLICIT_SEASON_MATCHES_SQL

    for bad_limit in (0, -1, True, False, 1.5, "1"):
        with pytest.raises(ValueError, match="limit"):
            utt_schedule._validate_optional_limit(bad_limit)  # type: ignore[arg-type]
