"""Curated Wave 1 to Wave 3 catalog discovery for ``ingest_china.event_targets``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from typing import Any

from psycopg import Connection

from tt_stats.china.land import EventTarget, land_event_targets, validate_event_key
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural

logger = get_logger(__name__)

_KNOWN_EVENTS_SQL = """
SELECT event_key
FROM ingest_china.event_targets
WHERE event_key = ANY(%(event_keys)s::text[]);
"""

# Verified Wave 1 Chinese domestic tournament registry (2021-2026) with stage
# date anchors so Glicko-2 preserves exact chronological order and RD decay
# across multi-month CTTSL seasons and bracket rounds.
WAVE1_EVENT_TARGETS: tuple[EventTarget, ...] = (
    EventTarget(
        event_key="2025_national_games_adult",
        upstream_source="zh_wikipedia",
        competition_type="national_games",
        season=2025,
        event_name="15th National Games of China (Adult)",
        gender_scope="BOTH",
        source_identifier="中华人民共和国第十五届运动会乒乓球比赛 (成年组)",
        start_date=date(2025, 11, 7),
        end_date=date(2025, 11, 20),
        country="MAC",
        city="Macau",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "R64": "2025-11-09",
            "R32": "2025-11-10",
            "R16": "2025-11-12",
            "QF": "2025-11-13",
            "SF": "2025-11-15",
            "BRONZE": "2025-11-16",
            "F": "2025-11-16",
        },
    ),
    EventTarget(
        event_key="2021_cttsl_men",
        upstream_source="tabletennis_media",
        competition_type="cttsl",
        season=2021,
        event_name="2021 Chinese Super League (Men)",
        gender_scope="M",
        source_identifier="chinese-super-league-2021",
        start_date=date(2021, 10, 3),
        end_date=date(2021, 10, 12),
        country="CHN",
        city="Weihai",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR": "2021-10-03",
            "SF": "2021-10-11",
            "F": "2021-10-12",
        },
    ),
    EventTarget(
        event_key="2022_cttsl_men",
        upstream_source="tabletennis_media",
        competition_type="cttsl",
        season=2022,
        event_name="2022 Chinese Super League (Men)",
        gender_scope="M",
        source_identifier="chinese-super-league-2022",
        start_date=date(2022, 12, 3),
        end_date=date(2022, 12, 11),
        country="CHN",
        city="Weihai",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR-R01": "2022-12-03",
            "RR-R02": "2022-12-04",
            "RR-R03": "2022-12-04",
            "RR-R04": "2022-12-05",
            "RR-R05": "2022-12-06",
            "RR-R06": "2022-12-07",
            "RR-R07": "2022-12-08",
            "RR-R08": "2022-12-08",
            "RR-R09": "2022-12-09",
            "SF": "2022-12-10",
            "F": "2022-12-11",
        },
    ),
    EventTarget(
        event_key="2023_cttsl_men",
        upstream_source="tabletennis_media",
        competition_type="cttsl",
        season=2023,
        event_name="2023 Chinese Super League (Men)",
        gender_scope="M",
        source_identifier="chinese-super-league-2023",
        start_date=date(2023, 7, 15),
        end_date=date(2023, 12, 24),
        country="CHN",
        city="Zunyi / Shenzhen",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR-R01": "2023-07-15",
            "RR-R02": "2023-07-16",
            "RR-R03": "2023-07-16",
            "RR-R04": "2023-07-17",
            "RR-R05": "2023-07-18",
            "RR-R06": "2023-07-18",
            "RR-R07": "2023-07-19",
            "RR-R08": "2023-07-20",
            "RR-R09": "2023-07-20",
            "SF": "2023-12-22",
            "F": "2023-12-24",
        },
    ),
    EventTarget(
        event_key="2024_cttsl_men",
        upstream_source="tabletennis_media",
        competition_type="cttsl",
        season=2024,
        event_name="2024 Chinese Super League (Men)",
        gender_scope="M",
        source_identifier="chinese-super-league-2024",
        start_date=date(2024, 12, 12),
        end_date=date(2025, 1, 1),
        country="CHN",
        city="Changsha / Shanghai",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR-R01": "2024-12-12",
            "RR-R02": "2024-12-12",
            "RR-R03": "2024-12-13",
            "RR-R04": "2024-12-13",
            "RR-R05": "2024-12-14",
            "RR-R06": "2024-12-14",
            "RR-R07": "2024-12-15",
            "RR-R08": "2024-12-15",
            "RR-R09": "2024-12-16",
            "SF": "2024-12-30",
            "F": "2025-01-01",
        },
    ),
    EventTarget(
        event_key="2025_cttsl_men",
        upstream_source="tabletennis_media",
        competition_type="cttsl",
        season=2025,
        event_name="2025 Chinese Super League (Men)",
        gender_scope="M",
        source_identifier="2025-chinese-super-league",
        start_date=date(2025, 6, 9),
        end_date=date(2025, 12, 28),
        country="CHN",
        city="Xiong'an / Xiamen / Urumqi / Nanjing",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR-R01": "2025-06-09",
            "RR-R02": "2025-06-09",
            "RR-R03": "2025-06-10",
            "RR-R04": "2025-06-10",
            "RR-R05": "2025-06-11",
            "RR-R06": "2025-06-11",
            "RR-R07": "2025-07-25",
            "RR-R08": "2025-07-25",
            "RR-R09": "2025-07-26",
            "RR-R10": "2025-07-26",
            "RR-R11": "2025-07-27",
            "RR-R12": "2025-07-27",
            "RR-R13": "2025-07-28",
            "RR-R14": "2025-07-28",
            "RR-R15": "2025-08-29",
            "RR-R16": "2025-08-29",
            "RR-R17": "2025-08-30",
            "RR-R18": "2025-08-30",
            "RR-R19": "2025-08-31",
            "RR-R20": "2025-08-31",
            "RR-R21": "2025-09-01",
            "RR-R22": "2025-09-01",
            "SF": "2025-12-27",
            "F": "2025-12-28",
        },
    ),
    EventTarget(
        event_key="2026_cttsl_men",
        upstream_source="tabletennis_media",
        competition_type="cttsl",
        season=2026,
        event_name="2026 Chinese Super League (Men)",
        gender_scope="M",
        source_identifier="2026-chinese-super-league",
        start_date=date(2026, 7, 23),
        end_date=date(2026, 12, 27),
        country="CHN",
        city="Dalian / Xiong'an / Guangzhou",
        is_first_to_8_games=True,
        is_current_season=True,
        is_active=True,
        stage_dates={
            "RR-R01": "2026-07-23",
            "RR-R02": "2026-07-23",
            "RR-R03": "2026-07-23",
            "RR-R04": "2026-07-24",
            "RR-R05": "2026-07-24",
            "RR-R06": "2026-07-24",
            "RR-R07": "2026-07-25",
            "RR-R08": "2026-07-25",
            "RR-R09": "2026-07-25",
            "RR-R10": "2026-07-26",
            "RR-R11": "2026-07-26",
            "RR-R12": "2026-07-26",
            "RR": "2026-07-31",
            "SF": "2026-12-26",
            "F": "2026-12-27",
        },
    ),
    EventTarget(
        event_key="2026_all_china_men",
        upstream_source="tabletennis_media",
        competition_type="national_championships",
        season=2026,
        event_name="2026 All-China Table Tennis Championships (Men)",
        gender_scope="M",
        source_identifier="2026-china-national-table-tennis-championships",
        start_date=date(2026, 12, 16),
        end_date=date(2026, 12, 23),
        country="CHN",
        city="Fuzhou",
        is_first_to_8_games=False,
        is_current_season=True,
        is_active=True,
        stage_dates={
            "R32": "2026-12-21",
            "R16": "2026-12-22",
            "QF": "2026-12-22",
            "SF": "2026-12-23",
            "F": "2026-12-23",
        },
    ),
)

# Verified Wave 2 full-tournament Women's CTTSL registry (2023-2026) from
# takkyu-topic.com (2023-2024 Tier A) and xaviru.com (2025-2026 Tier B).
WAVE2_EVENT_TARGETS: tuple[EventTarget, ...] = (
    EventTarget(
        event_key="2023_cttsl_women",  # gitleaks:allow
        upstream_source="takkyu_topic",
        competition_type="cttsl",
        season=2023,
        event_name="2023 Chinese Super League (Women)",
        gender_scope="F",
        source_identifier="2023-first-stage-w-result|2023-second-stage-result",
        start_date=date(2023, 7, 16),
        end_date=date(2023, 12, 24),
        country="CHN",
        city="Ji'an / Shenzhen",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR-R01": "2023-07-16",
            "RR-R02": "2023-07-17",
            "RR-R03": "2023-07-18",
            "RR-R04": "2023-07-19",
            "RR-R05": "2023-07-20",
            "SF": "2023-12-22",
            "F": "2023-12-24",
        },
    ),
    EventTarget(
        event_key="2024_cttsl_women",  # gitleaks:allow
        upstream_source="takkyu_topic",
        competition_type="cttsl",
        season=2024,
        event_name="2024 Chinese Super League (Women)",
        gender_scope="F",
        source_identifier="2024-first-stage-result|2024-second-stage-result",
        start_date=date(2024, 12, 12),
        end_date=date(2025, 1, 1),
        country="CHN",
        city="Changsha / Shanghai",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR-R01": "2024-12-12",
            "RR-R02": "2024-12-13",
            "RR-R03": "2024-12-14",
            "RR-R04": "2024-12-15",
            "RR-R05": "2024-12-16",
            "SF": "2024-12-30",
            "F": "2025-01-01",
        },
    ),
    EventTarget(
        event_key="2025_cttsl_women",  # gitleaks:allow
        upstream_source="xaviru",
        competition_type="cttsl",
        season=2025,
        event_name="2025 Chinese Super League (Women)",
        gender_scope="F",
        source_identifier=(
            "superleague2025-result|chinattleague2025-result2"
            "|chinaleague2025-result3|chinaleague2025rinal-result"
        ),
        start_date=date(2025, 6, 9),
        end_date=date(2025, 12, 28),
        country="CHN",
        city="Xiong'an / Xiamen / Urumqi / Nanjing",
        is_first_to_8_games=False,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR-R01": "2025-06-09",
            "RR-R02": "2025-06-09",
            "RR-R03": "2025-06-10",
            "RR-R04": "2025-06-10",
            "RR-R05": "2025-06-11",
            "RR-R06": "2025-06-11",
            "RR-R07": "2025-07-25",
            "RR-R08": "2025-07-25",
            "RR-R09": "2025-07-26",
            "RR-R10": "2025-07-26",
            "RR-R11": "2025-07-27",
            "RR-R12": "2025-07-27",
            "RR-R13": "2025-07-28",
            "RR-R14": "2025-07-28",
            "RR-R15": "2025-08-29",
            "RR-R16": "2025-08-29",
            "RR-R17": "2025-08-30",
            "RR-R18": "2025-08-30",
            "RR-R19": "2025-08-31",
            "RR-R20": "2025-08-31",
            "RR-R21": "2025-09-01",
            "RR-R22": "2025-09-01",
            "SF": "2025-12-26",
            "F": "2025-12-28",
        },
    ),
    EventTarget(
        event_key="2026_cttsl_women",  # gitleaks:allow
        upstream_source="xaviru",
        competition_type="cttsl",
        season=2026,
        event_name="2026 Chinese Super League (Women)",
        gender_scope="F",
        source_identifier="chinasuper2026-result1|chinasuper2026-result2",
        start_date=date(2026, 7, 23),
        end_date=date(2026, 8, 1),
        country="CHN",
        city="Dalian / Xiong'an",
        is_first_to_8_games=True,
        is_current_season=False,
        is_active=True,
        stage_dates={
            "RR-R01": "2026-07-23",
            "RR-R02": "2026-07-23",
            "RR-R03": "2026-07-24",
            "RR-R04": "2026-07-24",
            "RR-R05": "2026-07-25",
            "RR-R06": "2026-07-25",
            "RR-R07": "2026-07-26",
            "RR-R08": "2026-07-26",
            "RR-R09": "2026-07-29",
            "RR-R10": "2026-07-29",
            "RR-R11": "2026-07-30",
            "RR-R12": "2026-07-30",
            "RR-R13": "2026-07-31",
            "RR-R14": "2026-07-31",
            "RR-R15": "2026-08-01",
            "RR-R16": "2026-08-01",
        },
    ),
)

# Verified Wave 3 Chinese domestic additions from eleventabletennis.com:
# 2026 All-China Championships (Men's & Women's Team and Women's Singles)
# and 2026 Women's CTTSL Finals (replacing the blank xaviru Finals template).
WAVE3_EVENT_TARGETS: tuple[EventTarget, ...] = (
    EventTarget(
        event_key="2026_all_china_women",
        upstream_source="eleven",
        competition_type="national_championships",
        season=2026,
        event_name="2026 All-China Table Tennis Championships (Women)",
        gender_scope="F",
        source_identifier="singles:events/chinese-national-championships-2026",
        start_date=date(2026, 12, 16),
        end_date=date(2026, 12, 23),
        country="CHN",
        city="Fuzhou",
        is_first_to_8_games=False,
        is_current_season=True,
        is_active=True,
        stage_dates={
            "R128": "2026-12-19",
            "R64": "2026-12-21",
            "R32": "2026-12-21",
            "R16": "2026-12-22",
            "QF": "2026-12-22",
            "SF": "2026-12-23",
            "F": "2026-12-23",
        },
    ),
    EventTarget(
        event_key="2026_all_china_team",
        upstream_source="eleven",
        competition_type="national_championships",
        season=2026,
        event_name="2026 All-China Table Tennis Championships (Team)",
        gender_scope="BOTH",
        source_identifier="team:events/chinese-national-championships-2026",
        start_date=date(2026, 12, 16),
        end_date=date(2026, 12, 20),
        country="CHN",
        city="Fuzhou",
        is_first_to_8_games=False,
        is_current_season=True,
        is_active=True,
        stage_dates={
            "GROUP": "2026-12-16",
            "R16": "2026-12-18",
            "QF": "2026-12-18",
            "SF": "2026-12-19",
            "F": "2026-12-20",
        },
    ),
    EventTarget(
        event_key="2026_cttsl_women_finals",  # gitleaks:allow
        upstream_source="eleven",
        competition_type="cttsl",
        season=2026,
        event_name="2026 Chinese Super League Finals (Women)",
        gender_scope="F",
        source_identifier=(
            "cttsl_finals:"
            "news/china-super-league-finals-2026-day-one-review-results-highlights|"
            "news/china-super-league-finals-2026-finals-day-review-results-highlights"
        ),
        start_date=date(2026, 12, 25),
        end_date=date(2026, 12, 27),
        country="CHN",
        city="Guangzhou",
        is_first_to_8_games=True,
        is_current_season=True,
        is_active=True,
        stage_dates={
            "SF": "2026-12-25",
            "F": "2026-12-27",
        },
    ),
)

CHINA_EVENT_TARGETS: tuple[EventTarget, ...] = (
    *WAVE1_EVENT_TARGETS,
    *WAVE2_EVENT_TARGETS,
    *WAVE3_EVENT_TARGETS,
)


def parse_event_key_arg(raw: str) -> str:
    """Parse one ``--event-keys`` CLI argument."""
    try:
        return validate_event_key(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validate_event_key_list(event_keys: Sequence[str]) -> list[str]:
    """Validate and deduplicate explicit China event keys."""
    if not event_keys:
        raise ValueError("event_keys cannot be empty")
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in event_keys:
        key = validate_event_key(raw)
        if key not in seen:
            seen.add(key)
            deduped.append(key)
    return deduped


def check_known_event_keys(
    connection: Connection[Any],
    event_keys: Sequence[str],
) -> list[str]:
    """Validate event keys and verify every one exists in ``event_targets``."""
    requested = validate_event_key_list(event_keys)
    rows = connection.execute(_KNOWN_EVENTS_SQL, {"event_keys": requested}).fetchall()
    known = {str(row["event_key"]) for row in rows}
    unknown = [key for key in requested if key not in known]
    if unknown:
        raise ValueError(
            f"Unknown China event_key(s) not in ingest_china.event_targets: "
            f"{unknown}; run tt-china-discover first"
        )
    return requested


def select_catalog_targets(
    event_keys: Sequence[str] | None = None,
) -> list[EventTarget]:
    """Return all curated China targets, or filter by explicit ``event_keys``."""
    if event_keys is None:
        return list(CHINA_EVENT_TARGETS)
    requested = validate_event_key_list(event_keys)
    by_key = {t.event_key: t for t in CHINA_EVENT_TARGETS}
    unknown = [k for k in requested if k not in by_key]
    if unknown:
        raise ValueError(
            f"Unknown China catalog event_key(s): {unknown}; "
            f"available: {sorted(by_key)}"
        )
    return [by_key[k] for k in requested]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-china-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Register curated Chinese domestic tournaments into "
            "ingest_china.event_targets."
        )
    )
    parser.add_argument(
        "--event-keys",
        nargs="+",
        type=parse_event_key_arg,
        default=None,
        help=(
            "Optional explicit event_key values to upsert "
            "(defaults to all catalog targets)."
        ),
    )
    args = parser.parse_args(argv)
    configure_logging()

    try:
        targets = select_catalog_targets(args.event_keys)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)  # noqa: T201
        return 2

    with get_connection(autocommit=True) as connection:
        landed = land_event_targets(connection, targets)

    print(  # noqa: T201
        f"China discovery complete: {landed} {plural(landed, 'event target')} landed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
