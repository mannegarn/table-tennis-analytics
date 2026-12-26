"""Unit tests for ``russia_routes`` and ``russia_api``."""
# ruff: noqa: RUF001

from __future__ import annotations

import asyncio
import time
from datetime import date

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.russia_api import (
    RussiaClient,
    classify_fntr_championship,
    classify_fntr_discipline,
    is_senior_age_group,
    parse_plnt_season_span,
    parse_russia_iso_date,
    serialize_russia_json_bytes,
)
from tt_stats.core.clients.russia_routes import (
    FNTR_CHAMPIONSHIPS_URL,
    FNTR_GAME_PAGE_BASE,
    FNTR_PLAYER_BASE,
    PLNT_CALENDAR_FILTERS_URL,
    PLNT_RESULTS_GET_URL,
    get_fntr_championship_detail_route,
    get_fntr_championships_route,
    get_fntr_game_page_route,
    get_fntr_participants_route,
    get_fntr_player_meetings_route,
    get_fntr_player_route,
    get_fntr_schedule_route,
    get_plnt_calendar_filters_route,
    get_plnt_results_route,
    parse_plnt_league_ids,
    validate_plnt_sex_id,
    validate_russia_positive_id,
    validate_russia_year,
)
from tt_stats.core.config import Settings


def _make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "postgres_password": "test",
        "log_to_file": False,
        "max_retry_attempts": 1,
        "retry_wait_min_seconds": 0.01,
        "retry_wait_max_seconds": 0.02,
        "request_jitter_seconds": 0.0,
        "russia_min_request_interval_seconds": 0.0,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_russia_route_validators_and_builders() -> None:
    assert validate_russia_year(2021) == 2021
    assert validate_russia_positive_id(738) == 738
    assert validate_plnt_sex_id(1) == 1
    assert validate_plnt_sex_id(2) == 2
    assert parse_plnt_league_ids("1, 2, 1") == (1, 2)

    for bad_year in (True, False, 2017, 2101, "2021"):
        with pytest.raises(ValueError, match="year"):
            validate_russia_year(bad_year)  # type: ignore[arg-type]

    for bad_id in (True, False, 0, -5, 1_000_000_000, "738"):
        with pytest.raises(ValueError, match="id"):
            validate_russia_positive_id(bad_id)  # type: ignore[arg-type]

    for bad_sex in (True, 0, 3, "1", 1.0, 2.0):
        with pytest.raises(ValueError, match="sex_id"):
            validate_plnt_sex_id(bad_sex)  # type: ignore[arg-type]

    for bad_leagues in ("", "   ", "1,abc", "0", "-1,2"):
        with pytest.raises(ValueError, match="league_id"):
            parse_plnt_league_ids(bad_leagues)

    assert get_plnt_calendar_filters_route()["url"] == PLNT_CALENDAR_FILTERS_URL

    # PLNT results/get MUST pass camelCase seasonId, leagueId, sexId.
    plnt_route = get_plnt_results_route(34, 2, 1)
    assert plnt_route["url"] == PLNT_RESULTS_GET_URL
    assert plnt_route["params"] == {"seasonId": "34", "leagueId": "2", "sexId": "1"}

    assert get_fntr_championships_route()["url"] == FNTR_CHAMPIONSHIPS_URL
    assert (
        get_fntr_championship_detail_route(738)["url"]
        == f"{FNTR_CHAMPIONSHIPS_URL}/738"
    )
    part_route = get_fntr_participants_route(738, 1064)
    assert part_route["url"] == f"{FNTR_CHAMPIONSHIPS_URL}/738/participants"
    assert part_route["params"] == {"discipline": "1064"}

    group_route = get_fntr_schedule_route(738, 1064, "group", 0)
    assert group_route["params"] == {"discipline": "1064", "stage": "group"}
    with pytest.raises(ValueError, match="stage_id=0"):
        get_fntr_schedule_route(738, 1064, "group", 1902)

    final_route = get_fntr_schedule_route(738, 1064, "final", 1902)
    assert final_route["params"] == {
        "discipline": "1064",
        "stage": "final",
        "stage_id": "1902",
    }
    with pytest.raises(ValueError, match="stage_id"):
        get_fntr_schedule_route(738, 1064, "final", 0)

    assert get_fntr_game_page_route(207984)["url"] == f"{FNTR_GAME_PAGE_BASE}/207984"
    meetings_route = get_fntr_player_meetings_route(9, 2025)
    assert meetings_route["url"] == f"{FNTR_PLAYER_BASE}/9/meetings"
    assert meetings_route["params"] == {"year": "2025", "limit": "50"}
    assert get_fntr_player_meetings_route(9, 2025, limit=25)["params"] == {
        "year": "2025",
        "limit": "25",
    }
    for bad_limit in (True, 0, -1, 51, "50"):
        with pytest.raises(ValueError, match="limit"):
            get_fntr_player_meetings_route(9, 2025, limit=bad_limit)  # type: ignore[arg-type]
    assert get_fntr_player_route(9)["url"] == f"{FNTR_PLAYER_BASE}/9"

    with pytest.raises(ValueError, match="Invalid user_agent"):
        get_fntr_player_route(9, user_agent="bad\r\nheader")


def test_parse_plnt_season_span_and_iso_date() -> None:
    assert parse_plnt_season_span("2025-2026") == (2025, 2026)
    assert parse_plnt_season_span(" 2021 / 2022 ") == (2021, 2022)
    assert parse_plnt_season_span("2021-2023") is None
    assert parse_plnt_season_span("2017-2018") is None
    assert parse_plnt_season_span(None) is None

    assert parse_russia_iso_date("2025-03-17") == date(2025, 3, 17)
    assert parse_russia_iso_date("1999-05-12T00:00:00.000000Z") == date(1999, 5, 12)
    assert parse_russia_iso_date("2025-02-30") is None
    assert parse_russia_iso_date("") is None
    assert parse_russia_iso_date(None) is None


def test_classify_fntr_championship_all_24_flagships_and_exclusions() -> None:
    """Verify 21 populated 2021-2026 events, 2 empty 2023 shells, and 2027 future."""
    senior_ag = [{"name": "Мужчины, женщины"}]
    expected_flagships: list[tuple[dict[str, object], str]] = [
        # Russian Nationals (6)
        (
            {
                "id": 4,
                "title": "Чемпионат России по настольному теннису 2021",
                "start_date": "2021-04-13",
                "city": "Москва",
                "level": "Всероссийский",
                "organizer": 3,
                "age_groups": senior_ag,
            },
            "russian_championships",
        ),
        (
            {
                "id": 5,
                "title": "Чемпионат России 2022",
                "start_date": "2022-03-26",
                "city": "Оренбург",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_championships",
        ),
        (
            {
                "id": 8,
                "title": "Чемпионат России 2023",
                "start_date": "2023-03-21",
                "city": "Оренбург",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_championships",
        ),
        (
            {
                "id": 457,
                "title": "Чемпионат России 2024",
                "start_date": "2024-03-18",
                "city": "Санкт-Петербург",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_championships",
        ),
        (
            {
                "id": 738,
                "title": "Чемпионат России 2025",
                "start_date": "2025-03-17",
                "city": "Казань",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_championships",
        ),
        (
            {
                "id": 1333,
                "title": "Чемпионат России 2026",
                "start_date": "2026-04-27",
                "city": "Москва",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_championships",
        ),
        # Russian Cup (4)
        (
            {
                "id": 34,
                "title": "Кубок России 2023",
                "start_date": "2023-09-23",
                "city": "Сочи",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_cup",
        ),
        (
            {
                "id": 595,
                "title": "Кубок России 2024",
                "start_date": "2024-10-03",
                "city": "Сочи",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_cup",
        ),
        (
            {
                "id": 1294,
                "title": "Кубок России 2025",
                "start_date": "2025-10-23",
                "city": "Сочи",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_cup",
        ),
        (
            {
                "id": 1576,
                "title": "Кубок России 2026",
                "start_date": "2026-08-16",
                "city": "Сочи",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "russian_cup",
        ),
        # TOP-16 (4, including 116 empty shell and 751 space spelling)
        (
            {
                "id": 116,
                "title": "Ural Airlianes TOP-16 Table Tennis Masters",
                "start_date": "2023-08-19",
                "city": "Верхняя Пышма",
                "level": "Международный",
                "age_groups": [],
            },
            "top_16",
        ),
        (
            {
                "id": 464,
                "title": "Всероссийские соревнования ТОП-16",
                "start_date": "2024-04-11",
                "city": "Чебоксары",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "top_16",
        ),
        (
            {
                "id": 751,
                "title": "Всероссийские соревнования ТОП 16",
                "start_date": "2025-04-10",
                "city": "Чебоксары",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "top_16",
        ),
        (
            {
                "id": 1343,
                "title": "Всероссийские соревнования ТОП-16",
                "start_date": "2026-04-14",
                "city": "Чебоксары",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "top_16",
        ),
        # TOP-24 (1)
        (
            {
                "id": 1358,
                "title": "Всероссийские соревнования ТОП-24",
                "start_date": "2026-05-22",
                "city": "Казань",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "top_24",
        ),
        # Supercup (3)
        (
            {
                "id": 817,
                "title": "Суперкубок ФНТР 2024",
                "start_date": "2024-12-20",
                "city": "Оренбург",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "supercup",
        ),
        (
            {
                "id": 1400,
                "title": "Суперкубок ФНТР 2025",
                "start_date": "2025-12-05",
                "city": "Москва",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "supercup",
        ),
        (
            {
                "id": 1693,
                "title": "Суперкубок ФНТР 2026",
                "start_date": "2026-12-04",
                "city": "Москва",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "supercup",
        ),
        # Spartakiad (1)
        (
            {
                "id": 1688,
                "title": "II Всероссийская Спартакиада сильнейших 2026",
                "start_date": "2026-09-22",
                "city": "Москва",
                "level": "Всероссийский",
                "age_groups": senior_ag,
            },
            "spartakiad",
        ),
        # SCO Open Cup (1)
        (
            {
                "id": 1740,
                "title": "Открытый кубок ШОС",
                "start_date": "2026-11-17",
                "city": "Москва",
                "level": "Международный",
                "age_groups": senior_ag,
            },
            "sco_open",
        ),
        # Zakharov Cup (4, including 68 empty shell and future 1847)
        (
            {
                "id": 68,
                "title": "Кубок памяти В.П. Захарова",
                "start_date": "2023-11-23",
                "city": "Верхняя Пышма",
                "level": "Международный",
                "age_groups": senior_ag,
            },
            "zakharov_cup",
        ),
        (
            {
                "id": 641,
                "title": "Международные соревнования памяти Захарова",
                "start_date": "2024-11-21",
                "city": "Верхняя Пышма",
                "level": "Международный",
                "age_groups": senior_ag,
            },
            "zakharov_cup",
        ),
        (
            {
                "id": 1233,
                "title": "Кубок УГМК памяти В.П. Захарова",
                "start_date": "2025-11-27",
                "city": "Верхняя Пышма",
                "level": "Международный",
                "age_groups": senior_ag,
            },
            "zakharov_cup",
        ),
        (
            {
                "id": 1847,
                "title": "Международные соревнования памяти Захарова 2027",
                "start_date": "2027-11-08",
                "city": "Верхняя Пышма",
                "level": "Международный",
                "age_groups": senior_ag,
            },
            "zakharov_cup",
        ),
    ]
    assert len(expected_flagships) == 24
    for item, expected_family in expected_flagships:
        family, reason = classify_fntr_championship(item, start_year=2021)
        assert family == expected_family, f"id={item['id']} got {family!r} ({reason})"

    excluded_samples: list[dict[str, object]] = [
        # Pre-2021
        {
            "id": 1,
            "title": "Чемпионат России 2020",
            "start_date": "2020-02-26",
            "age_groups": senior_ag,
        },
        # PLNT is_kc_champ
        {
            "id": 628,
            "title": "Премьер-лига 4 тур 2025-2026 Мужской",
            "start_date": "2026-03-12",
            "is_kc_champ": True,
            "organizer": 12,
        },
        # Youth TOP-16 (746, 127)
        {
            "id": 746,
            "title": "ТОП-16 среди юниоров до 20 лет",
            "start_date": "2025-04-01",
            "age_groups": [{"name": "Юниоры, юниорки до 20 лет"}],
        },
        {
            "id": 127,
            "title": "Всероссийские соревнования ТОП-16",
            "start_date": "2023-10-01",
            "age_groups": [{"name": "Юноши, девушки до 16 лет"}],
        },
        # Youth Zakharov Cup (65, 1842)
        {
            "id": 65,
            "title": "Кубок памяти Захарова среди юношей",
            "start_date": "2023-11-20",
            "age_groups": [{"name": "Юноши, девушки до 16 лет"}],
        },
        {
            "id": 1842,
            "title": "Международные соревнования памяти Захарова",
            "start_date": "2027-11-01",
            "age_groups": [{"name": "Мальчики, девочки до 14 лет"}],
        },
        # Student СЛНТР (613)
        {
            "id": 613,
            "title": "ТОП-16 СЛНТР среди студентов",
            "start_date": "2024-10-15",
            "organizer": 17,
            "organizer_name": "Студенты",
        },
        # Veteran (1169)
        {
            "id": 1169,
            "title": "ТОП-16 среди ветеранов",
            "start_date": "2025-09-10",
            "age_groups": [{"name": "Ветераны"}],
        },
        # Para
        {
            "id": 9001,
            "title": "Чемпионат России (спорт лиц с ПОДА)",
            "start_date": "2025-05-01",
            "age_groups": senior_ag,
        },
        # Regional level & qualifiers
        {
            "id": 9002,
            "title": "Чемпионат ЦФО 2025",
            "start_date": "2025-01-20",
            "level": "Межрегиональный",
            "age_groups": senior_ag,
        },
        {
            "id": 9003,
            "title": "Чемпионат Москвы 2025",
            "start_date": "2025-01-15",
            "level": "Региональный",
            "age_groups": senior_ag,
        },
        # Regional/club supercups must be excluded
        {
            "id": 9004,
            "title": "Суперкубок Татарстана 2025",
            "start_date": "2025-11-01",
            "age_groups": senior_ag,
        },
        {
            "id": 9005,
            "title": "Суперкубок УГМК 2025",
            "start_date": "2025-11-01",
            "age_groups": senior_ag,
        },
        {
            "id": 9006,
            "title": "Суперкубок корпорации 2025",
            "start_date": "2025-11-01",
            "organizer": 99,
            "age_groups": senior_ag,
        },
        # Excluded international/regional tournaments
        {
            "id": 512,
            "title": "Международные соревнования Богатые Сабы 2024",
            "start_date": "2024-04-01",
            "level": "Международный",
            "age_groups": senior_ag,
        },
        {
            "id": 691,
            "title": "Хабаровск Пояс и Путь 2024",
            "start_date": "2024-09-01",
            "level": "Международный",
            "age_groups": senior_ag,
        },
        {
            "id": 74,
            "title": "Открытый турнир в Минске",
            "start_date": "2023-05-01",
            "city": "Минск",
            "level": "Международный",
            "age_groups": senior_ag,
        },
        {
            "id": 238,
            "title": "Турнир Казахстан 2023",
            "start_date": "2023-07-01",
            "city": "Алматы",
            "age_groups": senior_ag,
        },
        {
            "id": 232,
            "title": "Товарищеский матч Китай 2023",
            "start_date": "2023-08-01",
            "city": "Пекин",
            "age_groups": senior_ag,
        },
    ]
    for item in excluded_samples:
        family, _ = classify_fntr_championship(item, start_year=2021)
        assert family is None, f"id={item['id']} unexpectedly matched {family!r}"


def test_senior_age_group_and_discipline_classifiers() -> None:
    assert is_senior_age_group({"id": 1, "name": "Мужчины, женщины"}) is True
    assert is_senior_age_group({"id": 2, "name": "Мужчины"}) is True
    assert is_senior_age_group({"id": 1, "name": "Юниоры до 20 лет"}) is False
    assert is_senior_age_group({"id": 3, "name": "Ветераны"}) is False
    assert is_senior_age_group({"id": 4, "name": "Юноши, девушки до 16 лет"}) is False

    assert classify_fntr_discipline("Мужчины Одиночный") == (
        "mens_singles",
        True,
        None,
    )
    assert classify_fntr_discipline("Женщины Одиночный") == (
        "womens_singles",
        True,
        None,
    )
    assert classify_fntr_discipline("Мужчины") == ("mens_singles", True, None)
    assert classify_fntr_discipline("Женщины") == ("womens_singles", True, None)
    assert classify_fntr_discipline("Мужчины Командный") == ("mens_team", True, None)
    assert classify_fntr_discipline("Женщины Командный") == ("womens_team", True, None)
    # 1333 & 1688 ITTF Mixed Team must be deactivated
    assert classify_fntr_discipline("Командный разряд") == (
        "mixed_team",
        False,
        "mixed_team_excluded",
    )
    assert classify_fntr_discipline("Командные соревнования. Мужчины. Женщины.") == (
        "mixed_team",
        False,
        "mixed_team_excluded",
    )
    assert classify_fntr_discipline("Мужчины Парный") == (
        "mens_doubles",
        False,
        "doubles_excluded",
    )
    assert classify_fntr_discipline("Женщины Парный") == (
        "womens_doubles",
        False,
        "doubles_excluded",
    )
    assert classify_fntr_discipline("Смешанный парный") == (
        "mixed_doubles",
        False,
        "doubles_excluded",
    )
    assert classify_fntr_discipline("Неизвестный") == (
        "other",
        False,
        "unknown_discipline_excluded",
    )


def test_russia_client_host_guard_and_empty_plnt_results() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if (
            request.url.host == "plnt.ttfr.ru"
            and request.url.path == "/api/results/get"
        ):
            assert request.url.params["seasonId"] == "35"
            assert request.url.params["leagueId"] == "1"
            assert request.url.params["sexId"] == "1"
            # Laravel PHP empty array quirk
            return httpx.Response(200, json={"results": [], "filter": {}})
        if (
            request.url.host == "ttfr.ru"
            and request.url.path == "/api/fntr/championship"
        ):
            # Wrapped data envelope normalization
            return httpx.Response(200, json={"data": [{"id": 738}]})
        return httpx.Response(404)

    async def _run() -> None:
        transport = httpx.MockTransport(_handler)
        async with RussiaClient(
            settings=_make_settings(),
            transport=transport,
        ) as client:
            assert client.persist_cookies is False
            plnt_resp = await client.fetch_plnt_results(35, 1, 1)
            assert plnt_resp.data == {"results": [], "filter": {}}

            champ_resp = await client.fetch_fntr_championships()
            assert champ_resp.data == [{"id": 738}]
            assert champ_resp.content == serialize_russia_json_bytes([{"id": 738}])

            with pytest.raises(ApiRequestError, match="disallowed Russia upstream"):
                await client.get_json(url="https://evil.example/api/fntr/player/9")
            with pytest.raises(ApiRequestError, match="disallowed Russia upstream"):
                await client.get_json(url="http://ttfr.ru/api/fntr/player/9")
            with pytest.raises(ApiRequestError, match="non-standard port"):
                await client.get_json(url="https://ttfr.ru:8443/api/fntr/player/9")

    asyncio.run(_run())


def test_russia_client_shared_pacing_429_and_low_remaining_hooks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify _jitter re-check loop honors both 429 Retry-After and low remaining."""
    monkeypatch.setattr(
        "tt_stats.core.clients.russia_api._LOW_REMAINING_PAUSE_SECONDS", 0.08
    )
    calls = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "0.06"},
                json={"error": "rate_limited"},
            )
        if calls == 2:
            return httpx.Response(
                200,
                headers={"X-RateLimit-Remaining": "4"},
                json={"id": 9, "first_name": "Vladimir"},
            )
        return httpx.Response(
            200,
            headers={"X-RateLimit-Remaining": "250"},
            json={"id": 10, "first_name": "Kirill"},
        )

    async def _run() -> None:
        transport = httpx.MockTransport(_handler)
        settings = _make_settings(
            max_retry_attempts=3,
            retry_wait_min_seconds=0.01,
            retry_wait_max_seconds=0.02,
            russia_min_request_interval_seconds=0.03,
        )
        async with RussiaClient(
            settings=settings,
            transport=transport,
            max_concurrent_requests=2,
        ) as client:
            t0 = time.monotonic()
            resp1 = await client.fetch_fntr_player(9)
            assert resp1.data["id"] == 9
            # Response 2 returned X-RateLimit-Remaining: 4 -> pushed _next_request_at
            t_before_second = time.monotonic()
            resp2 = await client.fetch_fntr_player(10)
            elapsed_after_low = time.monotonic() - t_before_second
            total_elapsed = time.monotonic() - t0
            assert resp2.data["id"] == 10
            assert elapsed_after_low >= 0.05
            assert total_elapsed >= 0.10

    asyncio.run(_run())


def test_russia_settings_defaults_and_429_fallback_plus_concurrent_pacing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify config defaults, 15s 429 fallback without header, and shared pacing."""
    for env_var in (
        "RUSSIA_MAX_CONCURRENT_REQUESTS",
        "RUSSIA_MIN_REQUEST_INTERVAL_SECONDS",
        "RUSSIA_START_YEAR",
        "RUSSIA_PLNT_LEAGUE_IDS",
        "RUSSIA_USER_AGENT",
    ):
        monkeypatch.delenv(env_var, raising=False)

    defaults = Settings(_env_file=None, postgres_password="test")  # noqa: S106
    assert defaults.russia_max_concurrent_requests == 3
    assert defaults.russia_min_request_interval_seconds == 0.7
    assert defaults.russia_start_year == 2021
    assert defaults.russia_plnt_league_ids == "1,2"
    assert parse_plnt_league_ids(defaults.russia_plnt_league_ids) == (1, 2)

    # 429 without Retry-After uses the 15s default fallback on _next_request_at
    async def _run_fallback() -> None:
        transport = httpx.MockTransport(lambda _req: httpx.Response(429))
        async with RussiaClient(
            settings=_make_settings(max_retry_attempts=1),
            transport=transport,
        ) as client:
            before = time.monotonic()
            with pytest.raises(ApiRequestError):
                await client.fetch_fntr_player(9)
            assert client._next_request_at - before >= 14.5

    asyncio.run(_run_fallback())

    # 3 concurrent workers across both hosts obey shared min_request_interval_seconds
    request_times: list[float] = []

    def _cross_host_handler(request: httpx.Request) -> httpx.Response:
        request_times.append(time.monotonic())
        if request.url.host == "plnt.ttfr.ru":
            return httpx.Response(200, json={"results": [], "filter": {}})
        return httpx.Response(200, json={"id": 9, "first_name": "Vladimir"})

    async def _run_concurrent() -> None:
        transport = httpx.MockTransport(_cross_host_handler)
        async with RussiaClient(
            settings=_make_settings(russia_min_request_interval_seconds=0.05),
            transport=transport,
            max_concurrent_requests=3,
        ) as client:
            await asyncio.gather(
                client.fetch_plnt_results(35, 1, 1),
                client.fetch_fntr_player(9),
                client.fetch_plnt_results(35, 2, 1),
            )
        assert len(request_times) == 3
        request_times.sort()
        assert request_times[-1] - request_times[0] >= 0.08

    asyncio.run(_run_concurrent())


def test_russia_client_payload_validation_errors() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/results/get":
            season = request.url.params.get("seasonId")
            if season == "34":
                return httpx.Response(200, json={"results": [1, 2], "filter": {}})
            if season == "35":
                # Laravel fallback returning wrong active season
                return httpx.Response(
                    200,
                    json={
                        "results": [],
                        "filter": {
                            "season": [{"id": 34, "active": True}],
                            "league": {"selected_id": 1},
                            "sex": {"selected_id": 1},
                        },
                    },
                )
            return httpx.Response(200, json={"results": []})
        if request.url.path == "/api/fntr/v2/game-page/207984":
            return httpx.Response(200, json={"meta": {"game_id": 999}})
        if request.url.path == "/api/fntr/championship/738":
            return httpx.Response(200, json={"message": "temporarily unavailable"})
        if request.url.path == "/api/fntr/player/9":
            return httpx.Response(200, json={"id": 10})
        if request.url.path == "/api/fntr/player/10":
            return httpx.Response(200, json={"message": "soft error without id"})
        return httpx.Response(200, json={"unexpected": True})

    async def _run() -> None:
        transport = httpx.MockTransport(_handler)
        async with RussiaClient(
            settings=_make_settings(),
            transport=transport,
        ) as client:
            with pytest.raises(ApiPayloadError, match=r"results\.results"):
                await client.fetch_plnt_results(34, 1, 1)
            with pytest.raises(
                ApiPayloadError, match=r"Mismatched PLNT filter\.season"
            ):
                await client.fetch_plnt_results(35, 1, 1)
            with pytest.raises(ApiPayloadError, match="filter"):
                await client.fetch_plnt_results(14, 1, 1)
            with pytest.raises(ApiPayloadError, match=r"meta\.game_id"):
                await client.fetch_fntr_game_page(207984)
            with pytest.raises(
                ApiPayloadError, match="Missing or mismatched FNTR championship id"
            ):
                await client.fetch_fntr_championship_detail(738)
            with pytest.raises(
                ApiPayloadError, match="Missing or mismatched FNTR player id"
            ):
                await client.fetch_fntr_player(9)
            with pytest.raises(
                ApiPayloadError, match="Missing or mismatched FNTR player id"
            ):
                await client.fetch_fntr_player(10)
            with pytest.raises(ApiPayloadError, match="Expected JSON array"):
                await client.fetch_fntr_championships()

    asyncio.run(_run())


def test_russia_client_meetings_limit_refetch_and_truncation_error() -> None:
    """Verify limit=50 default, re-fetch when count <= 50, and fail-loud > 50."""
    seen_limits: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_limits.append(request.url.params.get("limit", ""))
        pid = request.url.path.split("/")[-2]
        if pid == "9":
            # First call returns 2 of 3; retry with limit=3 returns all 3
            req_lim = int(request.url.params["limit"])
            if req_lim < 3:
                return httpx.Response(200, json={"data": [{}, {}], "count": 3})
            return httpx.Response(200, json={"data": [{}, {}, {}], "count": 3})
        if pid == "11":
            # count > 50 exceeds Laravel max limit -> must raise ApiPayloadError
            return httpx.Response(200, json={"data": [{}], "count": 55})
        # pid == "10": stays truncated even after retry -> must raise ApiPayloadError
        return httpx.Response(200, json={"data": [{}], "count": 5})

    async def _run() -> None:
        transport = httpx.MockTransport(_handler)
        async with RussiaClient(
            settings=_make_settings(),
            transport=transport,
        ) as client:
            resp = await client.fetch_fntr_player_meetings(9, 2025, limit=2)
            assert len(resp.data["data"]) == 3
            assert seen_limits == ["2", "3"]

            with pytest.raises(ApiPayloadError, match="Truncated FNTR meetings"):
                await client.fetch_fntr_player_meetings(10, 2025, limit=2)

            with pytest.raises(ApiPayloadError, match="exceeds max limit 50"):
                await client.fetch_fntr_player_meetings(11, 2025)

    asyncio.run(_run())


def test_russia_client_503_retry_after_and_429_zero_clamp() -> None:
    """Verify 503 Retry-After coordination and 429 Retry-After: 0 lower clamp."""

    async def _run() -> None:
        t503 = httpx.MockTransport(
            lambda _req: httpx.Response(503, headers={"Retry-After": "12"})
        )
        async with RussiaClient(
            settings=_make_settings(max_retry_attempts=1),
            transport=t503,
        ) as client:
            before = time.monotonic()
            with pytest.raises(ApiRequestError):
                await client.fetch_fntr_player(9)
            assert client._next_request_at - before >= 11.5

        t429_zero = httpx.MockTransport(
            lambda _req: httpx.Response(429, headers={"Retry-After": "0"})
        )
        async with RussiaClient(
            settings=_make_settings(
                max_retry_attempts=1,
                russia_min_request_interval_seconds=0.7,
            ),
            transport=t429_zero,
        ) as client:
            before = time.monotonic()
            with pytest.raises(ApiRequestError):
                await client.fetch_fntr_player(9)
            assert client._next_request_at - before >= 0.65

    asyncio.run(_run())
