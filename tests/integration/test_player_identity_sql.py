"""Integration tests exercising real int_player_identity SQL against Postgres.

Renders the real dbt macros and SQL models/tests directly into ``pg_temp``
fixture tables on ``tt_stats_test``, so every WTT, cross-league, ``NONE``
block, ambiguity, and validation branch is verified on PostgreSQL 16 (locally
and in CI, even before gitignored CSV seed stubs exist).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import jinja2
import pytest
import yaml  # type: ignore[import-untyped]
from psycopg import Connection

from tt_stats.core.config import Settings, project_root
from tt_stats.core.db import get_connection

pytestmark = pytest.mark.integration

_DBT_DIR = project_root() / "dbt"
_MACRO_FILES = (
    "surrogate_key.sql",
    "player_sk.sql",
    "normalize_player_name.sql",
    "player_identity.sql",
    "unified_mart_sources.sql",
    "jsonb_field.sql",
    "transliterate_cyrillic.sql",
    "transliterate_hangul.sql",
    "mart_exclusions.sql",
)
_DBT_VARS: dict[str, Any] = (
    yaml.safe_load((_DBT_DIR / "dbt_project.yml").read_text(encoding="utf-8")).get(
        "vars"
    )
    or {}
)
_MACRO_BLOCK_RE = re.compile(r"\{%-?\s*macro\b.*?\{%-?\s*endmacro\s*-?%\}", re.DOTALL)


class _MacroReturn(Exception):
    """Emulates dbt's ``{{ return(...) }}`` inside plain Jinja2 macros."""

    def __init__(self, value: Any) -> None:
        super().__init__()
        self.value = value


def _dbt_return(value: Any) -> None:
    raise _MacroReturn(value)


def _wrap_macro(fn: Callable[..., Any]) -> Callable[..., Any]:
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except _MacroReturn as exc:
            return exc.value

    return wrapped


def _render_dbt_sql(relative_path: str) -> str:
    """Render a dbt SQL model or singular test targeting ``pg_temp`` tables."""
    # Rendering SQL (not HTML), so HTML autoescaping must stay disabled.
    env = jinja2.Environment(autoescape=False)  # noqa: S701
    env.globals["return"] = _dbt_return
    env.globals["config"] = lambda **kwargs: ""
    env.globals["ref"] = lambda name: f"pg_temp.{name}"
    env.globals["source"] = lambda schema, table: f"pg_temp.src_{schema}__{table}"
    env.globals["var"] = lambda name, default=None: _DBT_VARS.get(name, default)

    for macro_file in _MACRO_FILES:
        macro_text = (_DBT_DIR / "macros" / macro_file).read_text(encoding="utf-8")
        for block in _MACRO_BLOCK_RE.findall(macro_text):
            module = env.from_string(block).module
            for attr in dir(module):
                obj = getattr(module, attr)
                if callable(obj) and not attr.startswith("_"):
                    env.globals[attr] = _wrap_macro(obj)

    sql_path: Path = _DBT_DIR / relative_path
    return env.from_string(sql_path.read_text(encoding="utf-8")).render()


def _create_fixture_tables(conn: Connection[Any]) -> None:
    """Create session-local ``pg_temp`` tables matching upstream dbt schemas."""
    conn.execute(
        """
        create temp table pg_temp.wtt__dim_players (
            ittf_id text,
            player_name text,
            player_given_name text,
            player_family_name text,
            gender text,
            dob date,
            country_code text,
            organization_code text
        );
        create temp view pg_temp.int_wtt_player_catalog as
        select * from pg_temp.wtt__dim_players;
        create temp table pg_temp.iso3_to_ioc_country_codes (
            iso3_code text,
            ioc_code text,
            country_name text
        );
        create temp table pg_temp.player_identity_overrides (
            source_system text,
            source_player_id text,
            target_ittf_id text,
            target_source_system text,
            target_source_player_id text,
            notes text
        );
        create temp table pg_temp.wtt_player_alias_overrides (
            alias_ittf_id bigint,
            canonical_ittf_id bigint,
            notes text
        );
        create temp table pg_temp.int_ttbl_players (
            canonical_ttbl_player_id text,
            ttbl_player_sk bigint,
            full_name text,
            gender text,
            dob date,
            nationality text,
            wtt_id text
        );
        create temp table pg_temp.int_ttbl_damen_players (
            canonical_ttbl_damen_player_id text,
            ttbl_damen_player_sk bigint,
            full_name text,
            gender text,
            nationality text
        );
        create temp table pg_temp.int_tleague_players (
            canonical_tleague_player_id text,
            tleague_player_sk bigint,
            full_name text,
            name_en text,
            name_ja text,
            gender text,
            dob date,
            country_code text
        );
        create temp table pg_temp.int_ettu_players (
            canonical_ettu_player_id text,
            ettu_player_sk bigint,
            full_name text,
            gender text,
            ittf_id text,
            country_code text
        );
        create temp table pg_temp.int_pl_superliga_players (
            canonical_pl_superliga_player_id text,
            pl_superliga_player_sk bigint,
            full_name text,
            gender text,
            birth_year smallint,
            country_code text
        );
        create temp table pg_temp.int_mltt_players (
            canonical_mltt_player_id text,
            mltt_player_sk bigint,
            full_name text,
            gender text,
            country_code text
        );
        create temp table pg_temp.int_jtta_players (
            canonical_jtta_player_id text,
            jtta_player_sk bigint,
            full_name text,
            name_ja text,
            gender text,
            country_code text,
            is_mart_excluded boolean default false
        );
        create temp table pg_temp.int_uk_players (
            canonical_uk_player_id text,
            uk_player_sk bigint,
            full_name text,
            gender text,
            is_mart_excluded boolean default false
        );
        create temp table pg_temp.int_china_players (
            canonical_china_player_id text,
            china_player_sk bigint,
            full_name text,
            name_en text,
            name_zh text,
            gender text,
            country_code text,
            dob date
        );
        create temp table pg_temp.int_sweden_players (
            canonical_sweden_player_id text,
            sweden_player_sk bigint,
            full_name text,
            gender text,
            country_code text,
            dob date
        );
        create temp table pg_temp.int_results_ittf_players (
            canonical_results_ittf_player_id text,
            results_ittf_player_sk bigint,
            full_name text,
            gender text,
            ittf_id text,
            country_code text
        );
        create temp table pg_temp.int_utt_players (
            canonical_utt_player_id text,
            utt_player_sk bigint,
            full_name text,
            gender text,
            country_code text,
            dob date,
            latest_team_name text
        );
        create temp table pg_temp.int_ukraine_players (
            canonical_ukraine_player_id text,
            ukraine_player_sk bigint,
            full_name text,
            gender text,
            birth_year smallint,
            country_code text,
            dob date,
            ittf_id text,
            latest_team_name text,
            is_mart_excluded boolean default false
        );
        create temp table pg_temp.int_russia_players (
            canonical_russia_player_id text,
            russia_player_sk bigint,
            full_name text,
            given_name text,
            family_name text,
            name_ru text,
            gender text,
            country_code text,
            dob date,
            birth_year smallint,
            latest_team_name text,
            is_mart_excluded boolean default false
        );
        create temp table pg_temp.int_korea_players (
            canonical_korea_player_id text,
            korea_player_sk bigint,
            full_name text,
            given_name text,
            family_name text,
            name_ko text,
            gender text,
            country_code text,
            dob date,
            birth_year smallint,
            height_cm smallint,
            hand text,
            grip text,
            style text,
            latest_team_name text,
            is_mart_excluded boolean default false
        );
        create temp table pg_temp.int_spain_players (
            canonical_spain_player_id text,
            spain_player_sk bigint,
            full_name text,
            raw_name text,
            gender text,
            country_code text,
            nacionalidad_raw text,
            latest_team_id integer,
            latest_team_name text,
            source_id_count integer
        );
        create temp table pg_temp.int_multisport_players (
            canonical_multisport_player_id text,
            source_player_id text,
            multisport_player_sk bigint,
            full_name text,
            gender text,
            country_code text,
            wiki_title text,
            lang text,
            first_event_year smallint,
            latest_event_year smallint,
            singles_matches_played integer,
            singles_matches_total integer,
            source_id_count integer
        );
        create temp table pg_temp.int_germany_dm_players (
            canonical_germany_dm_player_id text,
            germany_dm_player_sk bigint,
            full_name text,
            gender text,
            country_code text,
            latest_club text,
            latest_qttr_value integer,
            first_event_year smallint,
            latest_event_year smallint,
            editions_played integer,
            singles_matches_played integer,
            singles_matches_total integer,
            source_id_count integer
        );
        create temp table pg_temp.int_usa_players (
            canonical_usa_player_id text,
            usa_player_sk bigint,
            full_name text,
            name_raw text,
            gender text,
            country_code text,
            latest_state_code_raw text,
            latest_club_name text,
            latest_usatt_rating integer,
            first_event_year smallint,
            latest_event_year smallint,
            editions_played integer,
            singles_matches_played integer,
            singles_matches_total integer,
            source_id_count integer,
            is_mart_excluded boolean
        );
        create temp table pg_temp.stg_ttbl__players (
            permanent_player_id text
        );
        create temp table pg_temp.stg_ttbl_damen__players (
            person_id text
        );
        create temp table pg_temp.int_tleague_player_id_map (
            player_id text
        );
        create temp table pg_temp.stg_tleague__players (
            player_id text,
            team_slug text
        );
        create temp table pg_temp.stg_tleague__teams (
            team_slug text,
            gender text
        );
        create temp table pg_temp.stg_tleague__rubbers (
            home_player_1_id text,
            home_player_2_id text,
            away_player_1_id text,
            away_player_2_id text,
            gender text
        );
        create temp table pg_temp.stg_ettu__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_pl_superliga__players (
            player_id text,
            season text,
            gender text,
            player_name text,
            country_code text,
            birth_year smallint,
            team_name text
        );
        create temp table pg_temp.int_pl_superliga_player_id_map (
            player_id text,
            canonical_pl_superliga_player_id text,
            pl_superliga_player_sk bigint,
            is_merged_player_id boolean,
            resolution_method text
        );
        create temp table pg_temp.stg_mltt__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_jtta__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_uk__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_china__players (
            source_player_id text,
            gender text
        );
        create temp table pg_temp.stg_sweden__players (
            source_player_id text,
            gender text
        );
        create temp table pg_temp.stg_results_ittf__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_utt__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_ukraine__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_russia__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_korea__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_spain__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_multisport__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_germany_dm__players (
            player_id text,
            gender text
        );
        create temp table pg_temp.stg_usa__players (
            player_id text,
            gender text
        );
        """
    )


def _rebuild_identity(conn: Connection[Any]) -> dict[tuple[str, str], dict[str, Any]]:
    """Materialize ``pg_temp.int_player_identity`` and return rows keyed by PK."""
    conn.execute("drop table if exists pg_temp.int_player_identity")
    identity_sql = _render_dbt_sql("models/intermediate/core/int_player_identity.sql")
    conn.execute(f"create temp table pg_temp.int_player_identity as {identity_sql}")
    rows = conn.execute("select * from pg_temp.int_player_identity").fetchall()
    return {
        (r["source_system"], r["canonical_source_player_id"]): dict(r) for r in rows
    }


def _sk(conn: Connection[Any], source_system: str, natural_id: str) -> int:
    row = conn.execute(
        "select ('x' || left(md5(%s || '|' || %s), 15))::bit(60)::bigint as sk",
        (source_system, natural_id),
    ).fetchone()
    assert row is not None
    return int(row["sk"])


def test_int_player_identity_resolves_wtt_cross_league_blocks_and_upgrades(
    test_settings: Settings,
) -> None:
    """Verify WTT, cross-league, NONE block, ambiguity, and upgrade SQL paths."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        conn.execute(
            """
            insert into pg_temp.iso3_to_ioc_country_codes values
                ('DEU', 'GER', 'Germany'),
                ('JPN', 'JPN', 'Japan'),
                ('CHN', 'CHN', 'China')
            """
        )

        wtt_rows: list[tuple[str, str, str, str, str, date | None, str, str]] = [
            (
                "100001",
                "YUKI Sato",
                "Yuki",
                "Sato",
                "F",
                date(2000, 1, 1),
                "JPN",
                "JPN",
            ),
            (
                "100002",
                "MAX Mueller",
                "Max",
                "Mueller",
                "M",
                date(1998, 2, 2),
                "GER",
                "GER",
            ),
            (
                "100003",
                "TANAKA Ren",
                "Ren",
                "Tanaka",
                "M",
                date(2001, 3, 3),
                "JPN",
                "JPN",
            ),
            # DOB stays NULL initially so D-mcl + L-mcl starts as a non-WTT cluster.
            ("100004", "HARUNA Sugita", "Haruna", "Sugita", "F", None, "JPN", "JPN"),
            (
                "100005",
                "KENJI Ito",
                "Kenji",
                "Ito",
                "M",
                date(1999, 4, 4),
                "JPN",
                "JPN",
            ),
            (
                "100006",
                "HANS Weber",
                "Hans",
                "Weber",
                "M",
                date(1997, 6, 6),
                "GER",
                "GER",
            ),
            ("100009", "LI Wei", "Wei", "Li", "M", date(2000, 9, 9), "CHN", "JPN"),
        ]
        for row in wtt_rows:
            conn.execute(
                """
                insert into pg_temp.wtt__dim_players
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                row,
            )

        # TTBL players (priority 1, Men)
        ttbl_rows = [
            ("T-direct", "Max Mueller", "M", date(1998, 2, 2), "DEU", "100002"),
            ("T-exact-wtt", "Ren Tanaka", "M", date(2001, 3, 3), "JPN", None),
            ("T-xauto", "Kaito Mori", "M", date(2003, 7, 7), "JPN", None),
            ("T-wttblk-x", "Sota Aoki", "M", date(2004, 8, 8), "JPN", None),
            ("T-wtt-guard", "Kenji Ito", "M", date(1999, 4, 4), "JPN", "100005"),
            ("T-clblk", "Daiki Ono", "M", date(2002, 10, 10), "JPN", None),
            ("T-dualblk", "Hans Weber", "M", date(1997, 6, 6), "DEU", None),
            ("T-ambig", "Li Wei", "M", date(2000, 9, 9), "JPN", None),
        ]
        for pid, name, gender, dob, nat, wtt_id in ttbl_rows:
            conn.execute(
                """
                insert into pg_temp.int_ttbl_players
                values (%s, %s, %s, %s, %s, %s, %s)
                """,
                (pid, _sk(conn, "ttbl", pid), name, gender, dob, nat, wtt_id),
            )
            conn.execute("insert into pg_temp.stg_ttbl__players values (%s)", (pid,))

        # TTBL Damen players (priority 2, Women, no DOB)
        damen_rows = [
            ("D-wtt", "Yuki Sato", "F", "JPN"),
            ("D-mcl", "Haruna Sugita", "F", "JPN"),
            ("D-cand", "Mingyang Sun", "F", "CHN"),
        ]
        for pid, name, gender, nat in damen_rows:
            conn.execute(
                """
                insert into pg_temp.int_ttbl_damen_players
                values (%s, %s, %s, %s, %s)
                """,
                (pid, _sk(conn, "ttbl_damen", pid), name, gender, nat),
            )
            conn.execute(
                "insert into pg_temp.stg_ttbl_damen__players values (%s)", (pid,)
            )

        # T.League players (priority 3, Men & Women)
        tleague_rows = [
            (
                "L-exact-wtt",
                "Ren Tanaka",
                "Ren Tanaka",
                "田中 蓮",
                "M",
                date(2001, 3, 3),
                "JPN",
            ),
            (
                "L-xauto",
                "Mori Kaito",
                "Mori Kaito",
                "森 海斗",
                "M",
                date(2003, 7, 7),
                "JPN",
            ),
            (
                "L-wttblk-x",
                "Sota Aoki",
                "Sota Aoki",
                "青木 颯太",
                "M",
                date(2004, 8, 8),
                "JPN",
            ),
            (
                "L-wtt-guard",
                "Kenji Ito",
                "Kenji Ito",
                "伊藤 健二",
                "M",
                date(1999, 4, 4),
                "JPN",
            ),
            (
                "L-clblk",
                "Daiki Ono",
                "Daiki Ono",
                "大野 大樹",
                "M",
                date(2002, 10, 10),
                "JPN",
            ),
            (
                "L-dualblk",
                "Hans Weber",
                "Hans Weber",
                "ウェバー",
                "M",
                date(1997, 6, 6),
                "GER",
            ),
            (
                "L-mcl",
                "Haruna Sugita",
                "Haruna Sugita",
                "杉田 陽南",
                "F",
                date(2002, 5, 27),
                "JPN",
            ),
            (
                "L-cand",
                "Sun Mingyang",
                "Sun Mingyang",
                "孫 銘陽",
                "F",
                date(1999, 1, 1),
                "CHN",
            ),
            ("L-ambig-jpn", "Li Wei", "Li Wei", "李 偉", "M", date(2000, 9, 9), "JPN"),
            ("L-ambig-chn", "Li Wei", "Li Wei", "李 威", "M", date(2000, 9, 9), "CHN"),
        ]
        conn.execute(
            """
            insert into pg_temp.stg_tleague__teams
            values ('m-team', 'M'), ('f-team', 'F')
            """
        )
        for pid, full_name, name_en, name_ja, gender, dob, ioc in tleague_rows:
            conn.execute(
                """
                insert into pg_temp.int_tleague_players
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    pid,
                    _sk(conn, "tleague", pid),
                    full_name,
                    name_en,
                    name_ja,
                    gender,
                    dob,
                    ioc,
                ),
            )
            conn.execute(
                "insert into pg_temp.int_tleague_player_id_map values (%s)", (pid,)
            )
            team = "m-team" if gender == "M" else "f-team"
            conn.execute(
                "insert into pg_temp.stg_tleague__players values (%s, %s)", (pid, team)
            )

        overrides: list[tuple[str, str, str | None, str | None, str | None, str]] = [
            ("ttbl_damen", "D-wtt", "100001", None, None, "manual WTT link"),
            ("tleague", "L-mcl", None, "ttbl_damen", "D-mcl", "manual cross-league"),
            ("tleague", "L-wttblk-x", "NONE", None, None, "WTT block only"),
            ("tleague", "L-wtt-guard", "NONE", None, None, "WTT block guard"),
            ("tleague", "L-clblk", None, "NONE", "NONE", "cross-league block"),
            ("tleague", "L-dualblk", "NONE", "NONE", "NONE", "combined block"),
        ]
        for ov in overrides:
            conn.execute(
                """
                insert into pg_temp.player_identity_overrides
                values (%s, %s, %s, %s, %s, %s)
                """,
                ov,
            )

        ident = _rebuild_identity(conn)

        # 1. Direct ittf_id, manual_override, exact WTT auto-match
        assert ident[("ttbl", "T-direct")]["match_method"] == "ittf_id"
        assert ident[("ttbl", "T-direct")]["ittf_id"] == "100002"
        assert ident[("ttbl_damen", "D-wtt")]["match_method"] == "manual_override"
        assert ident[("ttbl_damen", "D-wtt")]["ittf_id"] == "100001"
        assert (
            ident[("ttbl", "T-exact-wtt")]["match_method"] == "exact_name_country_dob"
        )
        assert (
            ident[("tleague", "L-exact-wtt")]["match_method"]
            == "exact_name_country_dob"
        )
        assert (
            ident[("ttbl", "T-exact-wtt")]["player_sk"]
            == ident[("tleague", "L-exact-wtt")]["player_sk"]
            == _sk(conn, "ittf", "100003")
        )

        # 2. Automatic cross-league non-WTT link shares TTBL anchor player_sk
        assert (
            ident[("tleague", "L-xauto")]["match_method"]
            == "exact_cross_league_name_country_dob"
        )
        assert ident[("tleague", "L-xauto")]["anchor_source_system"] == "ttbl"
        assert ident[("tleague", "L-xauto")]["anchor_source_player_id"] == "T-xauto"
        assert (
            ident[("tleague", "L-xauto")]["player_sk"]
            == ident[("ttbl", "T-xauto")]["player_sk"]
            == _sk(conn, "ttbl", "T-xauto")
        )

        # 3. manual_block ('NONE') allows non-WTT cross-league link and shares block
        assert (
            ident[("tleague", "L-wttblk-x")]["match_method"]
            == "exact_cross_league_name_country_dob"
        )
        assert ident[("tleague", "L-wttblk-x")]["ittf_id"] is None
        assert ident[("tleague", "L-wttblk-x")]["is_wtt_blocked"] is True
        assert ident[("ttbl", "T-wttblk-x")]["is_wtt_blocked"] is True
        assert (
            ident[("tleague", "L-wttblk-x")]["player_sk"]
            == ident[("ttbl", "T-wttblk-x")]["player_sk"]
        )

        # 4. manual_block ('NONE') NEVER inherits an ittf_id from another league
        assert ident[("ttbl", "T-wtt-guard")]["ittf_id"] == "100005"
        assert ident[("tleague", "L-wtt-guard")]["match_method"] == "manual_block"
        assert ident[("tleague", "L-wtt-guard")]["ittf_id"] is None
        assert ident[("tleague", "L-wtt-guard")]["is_cross_league_linked"] is False

        # 5. Cross-league NONE/NONE and combined NONE/NONE/NONE keep players split
        assert (
            ident[("tleague", "L-clblk")]["match_method"] == "manual_cross_league_block"
        )
        assert ident[("tleague", "L-clblk")]["is_cross_league_blocked"] is True
        assert (
            ident[("tleague", "L-clblk")]["player_sk"]
            != ident[("ttbl", "T-clblk")]["player_sk"]
        )
        assert ident[("tleague", "L-dualblk")]["match_method"] == "manual_block"
        assert ident[("tleague", "L-dualblk")]["is_wtt_blocked"] is True
        assert ident[("tleague", "L-dualblk")]["is_cross_league_blocked"] is True
        assert ident[("tleague", "L-dualblk")]["ittf_id"] is None
        assert ident[("ttbl", "T-dualblk")]["ittf_id"] is None

        # 6. Manual cross-league non-WTT link shares TTBL Damen anchor player_sk
        assert ident[("tleague", "L-mcl")]["match_method"] == "manual_cross_league"
        assert ident[("tleague", "L-mcl")]["ittf_id"] is None
        assert (
            ident[("tleague", "L-mcl")]["player_sk"]
            == ident[("ttbl_damen", "D-mcl")]["player_sk"]
            == _sk(conn, "ttbl_damen", "D-mcl")
        )

        # 7. Name + country without DOB NEVER auto-merges
        assert ident[("ttbl_damen", "D-cand")]["match_method"] == "source_only"
        assert ident[("tleague", "L-cand")]["match_method"] == "source_only"
        assert (
            ident[("ttbl_damen", "D-cand")]["player_sk"]
            != ident[("tleague", "L-cand")]["player_sk"]
        )

        # 8. 1-to-1 WTT ambiguity guard cannot be bypassed via cross-league ecc
        assert ident[("ttbl", "T-ambig")]["ittf_id"] == "100009"
        assert ident[("tleague", "L-ambig-jpn")]["ittf_id"] is None
        assert ident[("tleague", "L-ambig-chn")]["ittf_id"] is None

        # 9. Validation passes; conflict check flags ONLY the untriaged ambiguity split
        overrides_errors = conn.execute(
            _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
        ).fetchall()
        assert overrides_errors == []

        conflict_errors = conn.execute(
            _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
        ).fetchall()
        assert [
            (r["source_system"], r["canonical_source_player_id"], r["violation"])
            for r in conflict_errors
        ] == [("tleague", "L-ambig-jpn", "exact_cross_league_lower_missing_wtt_link")]

        cross_candidates = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_player_identity_cross_league_candidates.sql"
            )
        ).fetchall()
        assert {
            (r["higher_player_id"], r["lower_player_id"], r["suggested_action"])
            for r in cross_candidates
        } == {
            ("T-ambig", "L-ambig-chn", "set_target_ittf_id_on_lower"),
            ("T-ambig", "L-ambig-jpn", "set_target_ittf_id_on_lower"),
            ("D-cand", "L-cand", "link_lower_to_higher"),
        }

        wtt_candidates = conn.execute(
            _render_dbt_sql("tests/warn_int_player_identity_unmatched_candidates.sql")
        ).fetchall()
        wtt_cand_ids = {
            (r["source_system"], r["canonical_source_player_id"])
            for r in wtt_candidates
        }
        assert ("tleague", "L-dualblk") not in wtt_cand_ids
        assert ("tleague", "L-wtt-guard") not in wtt_cand_ids
        assert ("ttbl", "T-wttblk-x") not in wtt_cand_ids

        # 10. Automatic cluster WTT upgrade + ambiguity resolution
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('ttbl_damen', 'D-mcl', '100004', null, null, 'anchor upgraded'),
                ('tleague', 'L-ambig-chn', 'NONE', null, null, 'homonym on CHN key')
            """
        )
        upgraded = _rebuild_identity(conn)
        assert upgraded[("ttbl_damen", "D-mcl")]["ittf_id"] == "100004"
        assert upgraded[("tleague", "L-mcl")]["ittf_id"] == "100004"
        assert (
            upgraded[("ttbl_damen", "D-mcl")]["player_sk"]
            == upgraded[("tleague", "L-mcl")]["player_sk"]
            == _sk(conn, "ittf", "100004")
        )
        assert upgraded[("tleague", "L-ambig-jpn")]["ittf_id"] == "100009"
        assert upgraded[("tleague", "L-ambig-chn")]["ittf_id"] is None
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
            ).fetchall()
            == []
        )
        remaining_cross = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_player_identity_cross_league_candidates.sql"
            )
        ).fetchall()
        assert [
            (r["higher_player_id"], r["lower_player_id"], r["suggested_action"])
            for r in remaining_cross
        ] == [("D-cand", "L-cand", "link_lower_to_higher")]


def test_assert_int_player_overrides_valid_rejects_invalid_rows(
    test_settings: Settings,
) -> None:
    """Verify override validation catches direction, gender, case, and whitespace."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        conn.execute(
            """
            insert into pg_temp.int_ttbl_players
            values (%s, %s, 'Tom', 'M', '2000-01-01', 'DEU', null)
            """,
            ("T1", _sk(conn, "ttbl", "T1")),
        )
        conn.execute("insert into pg_temp.stg_ttbl__players values ('T1')")
        conn.execute(
            """
            insert into pg_temp.int_ttbl_damen_players
            values (%s, %s, 'Anna', 'F', 'DEU')
            """,
            ("D1", _sk(conn, "ttbl_damen", "D1")),
        )
        conn.execute("insert into pg_temp.stg_ttbl_damen__players values ('D1')")
        conn.execute(
            """
            insert into pg_temp.int_tleague_players
            values (%s, %s, 'Ken', 'Ken', '健', 'M', '2000-01-01', 'JPN')
            """,
            ("L1", _sk(conn, "tleague", "L1")),
        )
        conn.execute(
            """
            insert into pg_temp.int_tleague_players
            values (%s, %s, 'Yui', 'Yui', '結衣', 'F', '2000-01-01', 'JPN')
            """,
            ("L2", _sk(conn, "tleague", "L2")),
        )
        conn.execute(
            "insert into pg_temp.int_tleague_player_id_map values ('L1'), ('L2')"
        )
        conn.execute(
            """
            insert into pg_temp.stg_tleague__teams
            values ('m-team', 'M'), ('f-team', 'F')
            """
        )
        conn.execute(
            """
            insert into pg_temp.stg_tleague__players
            values ('L1', 'm-team'), ('L2', 'f-team')
            """
        )

        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('ttbl', 'T1', null, 'tleague', 'L1', 'wrong priority direction'),
                ('tleague', 'L1', null, 'ttbl_damen', 'D1', 'cross-gender link'),
                ('TTBL', 'T1', 'NONE', null, null, 'uppercase source'),
                ('tleague', 'L2', ' NONE ', null, null, 'whitespace around NONE')
            """
        )
        violations = {
            (r["source_system"], r["source_id"], r["violation"])
            for r in conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
        }
        assert ("ttbl", "T1", "invalid_anchor_direction") in violations
        assert ("tleague", "L1", "cross_league_gender_mismatch") in violations
        assert ("TTBL", "T1", "unnormalized_source_system") in violations
        assert ("tleague", "L2", "unnormalized_none_block") in violations

        conn.execute("truncate pg_temp.player_identity_overrides")
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('ttbl', 'T1', null, 'ttbl', 'T1', 'self loop'),
                ('tleague', 'L1', null, ' NONE ', 'NONE', 'whitespace block')
            """
        )
        violations_2 = {
            (r["source_system"], r["source_id"], r["violation"])
            for r in conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
        }
        assert ("ttbl", "T1", "self_loop") in violations_2
        assert ("tleague", "L1", "invalid_cross_league_none_block") in violations_2


def test_unfetched_manual_ittf_id_warns_and_blocks_auto_match(
    test_settings: Settings,
) -> None:
    """An unfetched manual ITTF ID only warns and keeps the player WTT-blocked."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            "insert into pg_temp.iso3_to_ioc_country_codes "
            "values ('JPN', 'JPN', 'Japan')"
        )
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players
            values ('300001', 'TANAKA Ren', 'Ren', 'Tanaka', 'M', %s, 'JPN', 'JPN')
            """,
            (date(2001, 3, 3),),
        )
        conn.execute(
            """
            insert into pg_temp.int_ttbl_players
            values (%s, %s, 'Ren Tanaka', 'M', %s, 'JPN', null)
            """,
            ("T-pend", _sk(conn, "ttbl", "T-pend"), date(2001, 3, 3)),
        )
        conn.execute("insert into pg_temp.stg_ttbl__players values ('T-pend')")

        # Without an override the exact key auto-links the player to 300001.
        baseline = _rebuild_identity(conn)
        assert baseline[("ttbl", "T-pend")]["ittf_id"] == "300001"

        # A saved but unfetched manual ID must not auto-link to someone else.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('ttbl', 'T-pend', '999001', null, null, 'manual ITTF lookup')
            """
        )
        pending = _rebuild_identity(conn)
        assert pending[("ttbl", "T-pend")]["ittf_id"] is None
        assert pending[("ttbl", "T-pend")]["is_wtt_blocked"] is True

        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
            == []
        )
        warned = [
            (r["source_system"], r["source_id"], r["target_ittf_id"])
            for r in conn.execute(
                _render_dbt_sql(
                    "tests/warn_int_player_overrides_unfetched_ittf_ids.sql"
                )
            ).fetchall()
        ]
        assert warned == [("ttbl", "T-pend", "999001")]

        # Once the player is fetched, the manual link applies and the warning clears.
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players
            values ('999001', 'TANAKA Ren', 'Ren', 'Tanaka', 'M', null, 'JPN', 'JPN')
            """
        )
        fetched = _rebuild_identity(conn)
        assert fetched[("ttbl", "T-pend")]["ittf_id"] == "999001"
        assert (
            conn.execute(
                _render_dbt_sql(
                    "tests/warn_int_player_overrides_unfetched_ittf_ids.sql"
                )
            ).fetchall()
            == []
        )


def test_assert_int_player_identity_conflicts_detects_secondary_wtt_mismatch(
    test_settings: Settings,
) -> None:
    """Verify secondary auto-WTT match against unlinked anchor is flagged."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        conn.execute(
            """
            insert into pg_temp.wtt__dim_players
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                "200001",
                "HARUNA Sugita",
                "Haruna",
                "Sugita",
                "F",
                date(2002, 5, 27),
                "JPN",
                "JPN",
            ),
        )
        conn.execute(
            """
            insert into pg_temp.int_ttbl_damen_players
            values (%s, %s, 'Haruna Sugita', 'F', 'JPN')
            """,
            ("D1", _sk(conn, "ttbl_damen", "D1")),
        )
        conn.execute(
            """
            insert into pg_temp.int_tleague_players
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                "L1",
                _sk(conn, "tleague", "L1"),
                "Haruna Sugita",
                "Haruna Sugita",
                "杉田 陽南",
                "F",
                date(2002, 5, 27),
                "JPN",
            ),
        )
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('tleague', 'L1', null, 'ttbl_damen', 'D1', 'unlinked anchor')
            """
        )

        _rebuild_identity(conn)
        conflicts = conn.execute(
            _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
        ).fetchall()
        assert [
            (r["source_system"], r["canonical_source_player_id"], r["violation"])
            for r in conflicts
        ] == [("tleague", "L1", "secondary_wtt_conflict_with_anchor")]


def test_int_player_identity_ettu_direct_ittf_gender_mismatch_and_cross_league(
    test_settings: Settings,
) -> None:
    """Verify priority-4 ETTU direct ITTF match, gender guard, and cross-league."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '121404', 'FAN Zhendong', 'Zhendong', 'Fan',
                    'M', '1997-01-22', 'CHN', 'CHN'
                ),
                (
                    '200468', 'Caetana SOARES', 'Caetana', 'Soares',
                    'M', '2010-11-22', 'POR', 'POR'
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.int_ttbl_damen_players values
                (%s, %s, 'Amalia Triana', 'F', 'ESP')
            """,
            ("D-triana", _sk(conn, "ttbl_damen", "D-triana")),
        )
        conn.execute("insert into pg_temp.stg_ttbl_damen__players values ('D-triana')")
        conn.execute(
            """
            insert into pg_temp.int_ettu_players values
                (%s, %s, 'FAN Zhendong', 'M', '121404', 'CHN'),
                (%s, %s, 'SOARES Caetana', 'F', '200468', 'POR'),
                (%s, %s, 'TRIANA Amalia', 'F', null, 'ESP')
            """,
            (
                "15188",
                _sk(conn, "ettu", "15188"),
                "13210",
                _sk(conn, "ettu", "13210"),
                "15496",
                _sk(conn, "ettu", "15496"),
            ),
        )
        conn.execute(
            """
            insert into pg_temp.stg_ettu__players values
                ('15188', 'M'),
                ('13210', 'F'),
                ('15496', 'F')
            """
        )
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                (
                    'ettu', '15496', null, 'ttbl_damen', 'D-triana',
                    'verified cross-league'
                )
            """
        )

        resolved = _rebuild_identity(conn)

        # Direct ITTF ID match on matching gender resolves to ittf|<id>.
        fan = resolved[("ettu", "15188")]
        assert fan["source_priority"] == 4
        assert fan["match_method"] == "ittf_id"
        assert fan["ittf_id"] == "121404"
        assert fan["player_sk"] == _sk(conn, "ittf", "121404")

        # Gender mismatch (ETTU F vs WTT M) rejects auto-link and stays source_only.
        soares = resolved[("ettu", "13210")]
        assert soares["match_method"] == "source_only"
        assert soares["ittf_id"] is None
        assert soares["player_sk"] == _sk(conn, "ettu", "13210")

        # Manual cross-league link inherits priority-2 ttbl_damen anchor.
        triana = resolved[("ettu", "15496")]
        assert triana["match_method"] == "manual_cross_league"
        assert triana["anchor_source_system"] == "ttbl_damen"
        assert triana["anchor_source_player_id"] == "D-triana"
        assert triana["player_sk"] == _sk(conn, "ttbl_damen", "D-triana")

        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
            ).fetchall()
            == []
        )
        rejected = [
            (r["source_system"], r["canonical_source_player_id"], r["rejection_reason"])
            for r in conn.execute(
                _render_dbt_sql(
                    "tests/warn_int_player_identity_rejected_direct_wtt_ids.sql"
                )
            ).fetchall()
        ]
        assert rejected == [("ettu", "13210", "wtt_gender_mismatch")]


def test_fuzzy_and_subset_identity_warning_candidates(
    test_settings: Settings,
) -> None:
    """Verify fuzzy typo, transposition, and subset rules for WTT and cross-league."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        wtt_rows = [
            ("203067", "WEN Ruibo", "Ruibo", "WEN", "M", "2007-01-24", "CHN"),
            ("112599", "YEH Chih-Wei", "Chih-Wei", "YEH", "M", "1999-05-01", "TPE"),
            ("123682", "Manav THAKKAR", "Manav", "THAKKAR", "M", "2000-03-17", "IND"),
            ("200791", "Rafael REUS", "Rafael", "REUS", "M", "2003-01-01", "ESP"),
            (
                "133034",
                "Jon Ander GUERRICABEITIA",
                "Jon Ander",
                "GUERRICABEITIA",
                "M",
                "1999-01-01",
                "ESP",
            ),
            ("213158", "Talea KRUEGER", "Talea", "KRUEGER", "F", "2001-02-02", "GER"),
            ("900001", "LI Li", "Li", "LI", "F", "1995-01-01", "GER"),
            ("900002", "Ayano I", "Ayano", "I", "F", "1998-01-01", "JPN"),
            (
                "900003",
                "Benjamin FRUCHART",
                "Benjamin",
                "FRUCHART",
                "M",
                "2002-01-01",
                "FRA",
            ),
        ]
        for ittf_id, full_name, given, family, gender, dob, country in wtt_rows:
            conn.execute(
                """
                insert into pg_temp.wtt__dim_players
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (ittf_id, full_name, given, family, gender, dob, country, country),
            )

        # ETTU: transpositions, typos, double surname, noise, and a blocked row.
        ettu_rows = [
            ("16889", "WEN Rubio", "M", "CHN"),
            ("15414", "YEH Wie Chih", "M", "TPE"),
            ("15441", "THAKAR Manav", "M", "IND"),
            ("17124", "REUS AMAT Rafael", "M", "ESP"),
            ("99001", "UGI Ayano", "F", "JPN"),
            ("99002", "BROCHARD Benjamin", "M", "FRA"),
            ("99003", "THAKAR Manav", "M", "FRA"),  # wrong country -> excluded
            ("99004", "WEN Rubio", "M", "CHN"),  # WTT-blocked -> excluded
            ("99005", f"WEN {'x' * 260}", "M", "CHN"),  # >255B token -> no crash
            # Same-league ITTF collision: 10389 already owns 133034, so 17781
            # must NOT surface in WTT candidates (belongs in intra-league dup).
            ("17781", "GUERRICABEITIA ECHEVARRIA Jon Ander", "M", "ESP"),
        ]
        for pid, name, gender, country in ettu_rows:
            conn.execute(
                """
                insert into pg_temp.int_ettu_players
                values (%s, %s, %s, %s, null, %s)
                """,
                (pid, _sk(conn, "ettu", pid), name, gender, country),
            )
            conn.execute(
                "insert into pg_temp.stg_ettu__players values (%s, %s)",
                (pid, gender),
            )
        conn.execute(
            """
            insert into pg_temp.int_ettu_players
            values (%s, %s, 'GUERRICABEITIA Jon Ander', 'M', '133034', 'ESP')
            """,
            ("10389", _sk(conn, "ettu", "10389")),
        )
        conn.execute("insert into pg_temp.stg_ettu__players values ('10389', 'M')")

        # TTBL Damen: umlaut typo (Krüger -> KRUEGER) and single-token guard.
        conn.execute(
            """
            insert into pg_temp.int_ttbl_damen_players values
                (%s, %s, 'Talea Krüger', 'F', 'GER'),
                (%s, %s, 'Ran Li-Kath', 'F', 'GER')
            """,
            (
                "D-kruger",
                _sk(conn, "ttbl_damen", "D-kruger"),
                "D-likath",
                _sk(conn, "ttbl_damen", "D-likath"),
            ),
        )
        conn.execute(
            """
            insert into pg_temp.stg_ttbl_damen__players
            values ('D-kruger'), ('D-likath')
            """
        )

        # TTBL player with exact WTT link so cross-league fuzzy catches TTBL -> ETTU.
        conn.execute(
            """
            insert into pg_temp.int_ttbl_players
            values (%s, %s, 'Manav Thakkar', 'M', '2000-03-17', 'IND', '123682')
            """,
            ("T-thakkar", _sk(conn, "ttbl", "T-thakkar")),
        )
        conn.execute("insert into pg_temp.stg_ttbl__players values ('T-thakkar')")

        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('ettu', '99004', 'NONE', null, null, 'not on WTT')
            """
        )

        _rebuild_identity(conn)

        wtt_candidates = conn.execute(
            _render_dbt_sql("tests/warn_int_player_identity_unmatched_candidates.sql")
        ).fetchall()
        wtt_pairs = {
            (
                r["source_system"],
                r["canonical_source_player_id"],
                r["candidate_ittf_id"],
                r["match_reason"],
            )
            for r in wtt_candidates
        }
        assert wtt_pairs == {
            ("ettu", "16889", "203067", "fuzzy_name"),
            ("ettu", "15414", "112599", "fuzzy_name"),
            ("ettu", "15441", "123682", "fuzzy_name"),
            ("ettu", "17124", "200791", "name_subset"),
            ("ttbl_damen", "D-kruger", "213158", "fuzzy_name"),
        }

        cross_candidates = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_player_identity_cross_league_candidates.sql"
            )
        ).fetchall()
        assert [
            (
                r["higher_source_system"],
                r["higher_player_id"],
                r["lower_source_system"],
                r["lower_player_id"],
                r["match_reason"],
                r["suggested_action"],
            )
            for r in cross_candidates
        ] == [
            (
                "ttbl",
                "T-thakkar",
                "ettu",
                "15441",
                "fuzzy_name",
                "set_target_ittf_id_on_lower",
            )
        ]

        # Verify players_possible_duplicates preserves fuzzy_match_reason even
        # when one side has a DOB and the other has NULL DOB (3-valued SQL).
        conn.execute(
            """
            create temp table pg_temp.review_dismissals (
                check_name text,
                source_system text,
                item_key text
            );
            create temp table pg_temp.sample_dup_players (
                player_id text,
                full_name text,
                gender text,
                dob date,
                country_code text
            );
            insert into pg_temp.sample_dup_players values
                ('10389', 'GUERRICABEITIA Jon Ander', 'M', '1999-01-01', 'ESP'),
                ('17781', 'GUERRICABEITIA ECHEVARRIA Jon Ander', 'M', null, 'ESP'),
                ('20001', 'ARINOBU Taimu', 'M', '1996-06-12', 'JPN'),
                ('20002', 'ARINOMU Taimu', 'M', null, 'JPN');
            """
        )
        dup_test_text = (
            _DBT_DIR / "tests" / "generic" / "players_possible_duplicates.sql"
        ).read_text(encoding="utf-8")
        # Convert generic test block into a plain Jinja macro call for pg_temp.
        dup_macro_src = re.sub(
            r"\{%\s*test\s+players_possible_duplicates\(",
            "{% macro players_possible_duplicates(",
            dup_test_text,
        ).replace("{% endtest %}", "{% endmacro %}")
        env = jinja2.Environment(autoescape=False)  # noqa: S701
        env.globals["return"] = _dbt_return
        env.globals["ref"] = lambda name: f"pg_temp.{name}"
        for macro_file in _MACRO_FILES:
            macro_text = (_DBT_DIR / "macros" / macro_file).read_text(encoding="utf-8")
            for block in _MACRO_BLOCK_RE.findall(macro_text):
                mod = env.from_string(block).module
                for attr in dir(mod):
                    obj = getattr(mod, attr)
                    if callable(obj) and not attr.startswith("_"):
                        env.globals[attr] = _wrap_macro(obj)
        dup_mod = env.from_string(dup_macro_src).module
        dup_sql = dup_mod.players_possible_duplicates(  # type: ignore[attr-defined]
            model="pg_temp.sample_dup_players",
            source_system="ettu",
            id_column="player_id",
            name_column="full_name",
            gender_column="gender",
            dob_column="dob",
            country_column="country_code",
        )
        dup_rows = conn.execute(dup_sql).fetchall()
        assert {
            (r["player_1_id"], r["player_2_id"], r["fuzzy_match_reason"])
            for r in dup_rows
        } == {
            ("10389", "17781", "name_subset"),
            ("20001", "20002", "fuzzy_name"),
        }

        # Verify include_linked_wtt_name surfaces Latin-script rows against
        # non-Latin rows already linked to WTT via player_identity_overrides,
        # coalesces WTT country for fuzzy matching, and still preserves native
        # non-Latin matching even without extra_exact_name_column.
        conn.execute(
            """
            create temp table pg_temp.sample_china_dup_players (
                canonical_china_player_id text,
                full_name text,
                name_zh text,
                gender text,
                dob date,
                country_code text
            );
            insert into pg_temp.sample_china_dup_players values
                ('zhw:2025:F:kuai', '蒯曼', '蒯曼', 'F', null, 'CHN'),
                ('xvr:2026:F:kuai', '蒯曼', '蒯曼', 'F', null, 'CHN'),
                ('elv:2026:F:kuai-man', 'Kuai Man', null, 'F', null, 'CHN'),
                ('tkt:2024:F:zang', '臧小桐', '臧小桐', 'F', null, null),
                ('elv:2026:F:wang-xiaotong', 'Wang Xiaotong', null, 'F', null, 'CHN'),
                ('elv:2026:M:other', 'Other Player', null, 'M', null, 'CHN');
            insert into pg_temp.int_wtt_player_catalog (
                ittf_id, player_name, player_given_name, player_family_name,
                gender, dob, country_code, organization_code
            ) values
                ('135049', 'KUAI Man', 'Man', 'KUAI', 'F', '2004-02-07', 'CHN', 'CHN'),
                (
                    '200999', 'ZANG Xiaotong', 'Xiaotong', 'ZANG',
                    'F', '2003-01-01', 'CHN', 'CHN'
                );
            insert into pg_temp.player_identity_overrides (
                source_system, source_player_id, target_ittf_id
            ) values
                ('china', 'zhw:2025:F:kuai', '135049'),
                ('china', 'tkt:2024:F:zang', '200999');
            """
        )
        china_dup_sql = dup_mod.players_possible_duplicates(  # type: ignore[attr-defined]
            model="pg_temp.sample_china_dup_players",
            source_system="china",
            id_column="canonical_china_player_id",
            name_column="full_name",
            gender_column="gender",
            dob_column="dob",
            country_column="country_code",
            extra_exact_name_column=None,
            include_linked_wtt_name=True,
        )
        china_dup_rows = conn.execute(china_dup_sql).fetchall()
        assert {
            (r["player_1_id"], r["player_2_id"], r["fuzzy_match_reason"])
            for r in china_dup_rows
        } == {
            ("elv:2026:F:kuai-man", "zhw:2025:F:kuai", None),
            ("xvr:2026:F:kuai", "zhw:2025:F:kuai", None),
            ("elv:2026:F:wang-xiaotong", "tkt:2024:F:zang", "fuzzy_name"),
        }


def test_int_pl_superliga_player_id_map_stitching_splits_and_overrides(
    test_settings: Settings,
) -> None:
    """Verify guarded Polish cross-season stitching, splits, and manual merges."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.stg_pl_superliga__rubbers (
                game_state text,
                home_player_1_id text,
                home_player_2_id text,
                away_player_1_id text,
                away_player_2_id text
            );
            create temp table pg_temp.review_dismissals (
                check_name text,
                source_system text,
                item_key text
            );
            """
        )

        # 1. Clean cross-season player spanning 4-digit and 5-digit IDs:
        #    numeric min MUST pick '4294' (NOT lexicographical '10005'!).
        # 2. Same-season collision (two 'Jan KOWALSKI' POL 1995 in 2024-2025):
        #    MUST NOT auto-stitch and MUST surface in ambiguous-keys warning
        #    until manually merged or dismissed.
        # 3. Split-dismissed cross-season key ('8100' & '8200'):
        #    MUST stay separate because '8100' is in review_dismissals.
        # 4. Married surname change: {'5001', '6001'} stitched to '5001',
        #    {'7001', '8001'} stitched to '7001', then manual merge 7001 -> 6001
        #    MUST move BOTH '7001' and '8001' onto canonical '5001'.
        # 5. Non-min raw override: {'5500', '6500'} share key, raw override
        #    6500 -> 9001 moves ONLY '6500' to '9001' while '5500' stays '5500'.
        # 6. Intra-stitch-group override (Bug B): {'5101', '6101', '7101'} share
        #    a key and user overrides 5101 -> 6101 -> ALL 3 map cleanly to '6101'.
        # 7. Group with distinct_manual_targets > 1 ({'5201', '6201', '7201'} with
        #    5201 -> 9001 and 6201 -> 9002) disables Stage-1 stitching for the group.
        # 8. Edge rows: Finished-rubber-only player ('99001'), non-numeric ID
        #    ('legacy-x'), and NULL-country / NULL-birth_year rows stay direct
        #    with non-null is_merged_player_id and 100% coverage/idempotence.
        conn.execute(
            """
            insert into pg_temp.stg_pl_superliga__players values
                ('4294', '2021-2022', 'men', 'Andrew BAGGALEY', 'ENG', 1983, 'Club A'),
                ('10005', '2026-2027', 'men', 'Baggaley Andrew', 'ENG', 1983, 'Club B'),
                ('7101', '2024-2025', 'men', 'Jan KOWALSKI', 'POL', 1995, 'Club X'),
                ('7102', '2024-2025', 'men', 'Jan KOWALSKI', 'POL', 1995, 'Club Y'),
                ('7103', '2025-2026', 'men', 'Jan KOWALSKI', 'POL', 1995, 'Club X'),
                ('8100', '2023-2024', 'men', 'Piotr NOWAK', 'POL', 2000, 'Club P'),
                ('8200', '2024-2025', 'men', 'Piotr NOWAK', 'POL', 2000, 'Club Q'),
                ('5001', '2021-2022', 'women', 'Anna KOWALSKA', 'POL', 1994, 'Club W'),
                ('6001', '2022-2023', 'women', 'Anna KOWALSKA', 'POL', 1994, 'Club W'),
                (
                    '7001', '2023-2024', 'women', 'Anna KOWALSKA-NOWAK',
                    'POL', 1994, 'Club W'
                ),
                (
                    '8001', '2024-2025', 'women', 'Anna KOWALSKA-NOWAK',
                    'POL', 1994, 'Club W'
                ),
                ('5500', '2023-2024', 'men', 'Adam ZIELINSKI', 'POL', 1999, 'Club Z'),
                ('6500', '2024-2025', 'men', 'Adam ZIELINSKI', 'POL', 1999, 'Club Z'),
                ('9001', '2021-2022', 'men', 'Adam ZIELINSKI-SR', 'POL', 1999, 'Z'),
                ('9002', '2021-2022', 'men', 'Adam ZIELINSKI-JR', 'POL', 1999, 'Z'),
                ('5101', '2021-2022', 'men', 'Tomasz WISNIEWSKI', 'POL', 1991, 'A'),
                ('6101', '2022-2023', 'men', 'Tomasz WISNIEWSKI', 'POL', 1991, 'A'),
                ('7109', '2023-2024', 'men', 'Tomasz WISNIEWSKI', 'POL', 1991, 'A'),
                ('5201', '2021-2022', 'men', 'Kamil WOJCIK', 'POL', 1992, 'A'),
                ('6201', '2022-2023', 'men', 'Kamil WOJCIK', 'POL', 1992, 'A'),
                ('7201', '2023-2024', 'men', 'Kamil WOJCIK', 'POL', 1992, 'A'),
                ('legacy-x', '2021-2022', 'men', 'Legacy PLAYER', 'POL', 1988, 'A'),
                ('9801', '2021-2022', 'men', 'No COUNTRY', null, 1989, 'Club A'),
                ('9802', '2022-2023', 'men', 'No BIRTHYEAR', 'POL', null, 'Club A')
            """
        )
        conn.execute(
            """
            insert into pg_temp.stg_pl_superliga__rubbers values
                ('Finished', '99001', null, '4294', null),
                ('Inactive', '99999', null, '4294', null)
            """
        )
        conn.execute(
            """
            insert into pg_temp.review_dismissals values
                ('pl_superliga_auto_stitch_split', 'pl_superliga', '8100')
            """
        )
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('pl_superliga', '7001', null, 'pl_superliga', '6001', 'married'),
                ('pl_superliga', '6500', null, 'pl_superliga', '9001', 'split merge'),
                ('pl_superliga', '5101', null, 'pl_superliga', '6101', 'prefer newer'),
                ('pl_superliga', '5201', null, 'pl_superliga', '9001', 'split A'),
                ('pl_superliga', '6201', null, 'pl_superliga', '9002', 'split B')
            """
        )

        def _rebuild_map() -> dict[str, dict[str, Any]]:
            conn.execute("drop table if exists pg_temp.int_pl_superliga_player_id_map")
            map_sql = _render_dbt_sql(
                "models/intermediate/pl_superliga/int_pl_superliga_player_id_map.sql"
            )
            conn.execute(
                f"create temp table pg_temp.int_pl_superliga_player_id_map as {map_sql}"
            )
            return {
                r["player_id"]: dict(r)
                for r in conn.execute(
                    "select * from pg_temp.int_pl_superliga_player_id_map"
                ).fetchall()
            }

        rows = _rebuild_map()

        # Numeric min picks '4294' over lexicographically smaller '10005'.
        assert rows["4294"]["canonical_pl_superliga_player_id"] == "4294"
        assert rows["4294"]["resolution_method"] == "direct"
        assert rows["4294"]["is_merged_player_id"] is False
        assert rows["10005"]["canonical_pl_superliga_player_id"] == "4294"
        assert rows["10005"]["resolution_method"] == "auto_cross_season"
        assert rows["10005"]["is_merged_player_id"] is True
        assert rows["10005"]["pl_superliga_player_sk"] == _sk(
            conn, "pl_superliga", "4294"
        )

        # Same-season collision stays unmerged across all 3 rows.
        for pid in ("7101", "7102", "7103"):
            assert rows[pid]["canonical_pl_superliga_player_id"] == pid
            assert rows[pid]["resolution_method"] == "direct"

        # Ambiguity warning test flags exactly the same-season pair ('7101', '7102').
        ambig_rows = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_pl_superliga_player_id_map_ambiguous_keys.sql"
            )
        ).fetchall()
        assert {r["player_id"] for r in ambig_rows} == {"7101", "7102"}

        # Split-dismissed pair stays separate.
        assert rows["8100"]["canonical_pl_superliga_player_id"] == "8100"
        assert rows["8200"]["canonical_pl_superliga_player_id"] == "8200"

        # Canonical group override 7001 -> 6001 resolves through Stage 1 to '5001'.
        for pid, method in (
            ("5001", "direct"),
            ("6001", "auto_cross_season"),
            ("7001", "manual_override"),
            ("8001", "manual_override"),
        ):
            assert rows[pid]["canonical_pl_superliga_player_id"] == "5001"
            assert rows[pid]["resolution_method"] == method

        # Non-min raw override moves only '6500' to '9001', leaving '5500' alone.
        assert rows["5500"]["canonical_pl_superliga_player_id"] == "5500"
        assert rows["6500"]["canonical_pl_superliga_player_id"] == "9001"
        assert rows["6500"]["resolution_method"] == "manual_override"

        # Intra-group override 5101 -> 6101 honors the user's choice cleanly
        # across the whole stitch group ({5101, 6101, 7109} -> 6101).
        assert rows["6101"]["canonical_pl_superliga_player_id"] == "6101"
        assert rows["6101"]["resolution_method"] == "direct"
        assert rows["5101"]["canonical_pl_superliga_player_id"] == "6101"
        assert rows["5101"]["resolution_method"] == "manual_override"
        assert rows["7109"]["canonical_pl_superliga_player_id"] == "6101"
        assert rows["7109"]["resolution_method"] == "manual_override"

        # distinct_manual_targets > 1 disables Stage-1 auto-stitching so '7201'
        # stays separate instead of hitchhiking onto '5201 -> 9001'.
        assert rows["5201"]["canonical_pl_superliga_player_id"] == "9001"
        assert rows["6201"]["canonical_pl_superliga_player_id"] == "9002"
        assert rows["7201"]["canonical_pl_superliga_player_id"] == "7201"
        assert rows["7201"]["resolution_method"] == "direct"

        # Finished-rubber-only, non-numeric, and NULL-attribute rows map cleanly,
        # while Inactive-rubber-only '99999' stays excluded.
        for pid in ("99001", "legacy-x", "9801", "9802"):
            assert rows[pid]["canonical_pl_superliga_player_id"] == pid
            assert rows[pid]["resolution_method"] == "direct"
        assert "99999" not in rows

        # Full coverage + idempotence AND override validation pass cleanly.
        assert (
            conn.execute(
                _render_dbt_sql(
                    "tests/assert_int_pl_superliga_player_id_map_full_coverage.sql"
                )
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
            == []
        )

        # Dismissing the same-season pair ('7101'|'7102') clears the ambiguity warning.
        conn.execute(
            """
            insert into pg_temp.review_dismissals values
                ('players_possible_duplicates', 'pl_superliga', '7101|7102')
            """
        )
        assert (
            conn.execute(
                _render_dbt_sql(
                    "tests/warn_int_pl_superliga_player_id_map_ambiguous_keys.sql"
                )
            ).fetchall()
            == []
        )
        # Removing the dismissal and merging 7102 -> 7101 ALSO clears it.
        conn.execute(
            """
            delete from pg_temp.review_dismissals
            where check_name = 'players_possible_duplicates'
            """
        )
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('pl_superliga', '7102', null, 'pl_superliga', '7101', 'same person')
            """
        )
        _rebuild_map()
        assert (
            conn.execute(
                _render_dbt_sql(
                    "tests/warn_int_pl_superliga_player_id_map_ambiguous_keys.sql"
                )
            ).fetchall()
            == []
        )

        # Bug A regression: chained override through Stage 1 (9501 -> 8001 while
        # {7001, 8001} already moved to 5001) MUST be caught loudly by BOTH
        # full_coverage (non_idempotent_canonical_id) AND overrides_valid!
        conn.execute(
            """
            insert into pg_temp.stg_pl_superliga__players values
                ('9501', '2025-2026', 'women', 'Anna NOWAK-TEST', 'POL', 1994, 'W');
            insert into pg_temp.player_identity_overrides values
                ('pl_superliga', '9501', null, 'pl_superliga', '8001', 'bad chain');
            """
        )
        _rebuild_map()
        cov_errors = conn.execute(
            _render_dbt_sql(
                "tests/assert_int_pl_superliga_player_id_map_full_coverage.sql"
            )
        ).fetchall()
        assert {(r["player_id"], r["violation"]) for r in cov_errors} == {
            ("9501", "non_idempotent_canonical_id")
        }
        ov_errors = conn.execute(
            _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
        ).fetchall()
        assert {
            (r["source_system"], r["source_id"], r["violation"]) for r in ov_errors
        } == {("pl_superliga", "9501", "chained_intra_source_redirect")}


def test_int_player_identity_pl_superliga_priority_birth_year_and_manual_only(
    test_settings: Settings,
) -> None:
    """Verify pl_superliga priority 5, birth_year, and manual-only WTT/CL."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        conn.execute(
            """
            insert into pg_temp.iso3_to_ioc_country_codes values
                ('ENG', 'ENG', 'England'),
                ('POL', 'POL', 'Poland')
            """
        )
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '114842', 'Jakub DYJAS', 'Jakub', 'Dyjas',
                    'M', '1995-10-09', 'POL', 'POL'
                ),
                (
                    '100817', 'Andrew BAGGALEY', 'Andrew', 'Baggaley',
                    'M', '1983-02-26', 'ENG', 'ENG'
                ),
                (
                    '200999', 'Marek KOWALSKI', 'Marek', 'Kowalski',
                    'M', '1990-05-01', 'POL', 'POL'
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.int_ttbl_players values
                (
                    'ttbl-cl-1', %s, 'Tomasz NOWAK', 'M',
                    '1993-04-12', 'POL', null
                )
            """,
            (_sk(conn, "ttbl", "ttbl-cl-1"),),
        )
        conn.execute(
            """
            insert into pg_temp.stg_ttbl__players values ('ttbl-cl-1')
            """
        )
        conn.execute(
            """
            insert into pg_temp.int_ettu_players values
                ('15001', %s, 'Jakub DYJAS', 'M', '114842', 'POL'),
                ('15002', %s, 'Piotr LEWANDOWSKI', 'M', null, 'POL')
            """,
            (_sk(conn, "ettu", "15001"), _sk(conn, "ettu", "15002")),
        )
        conn.execute(
            """
            insert into pg_temp.stg_ettu__players values
                ('15001', 'M'),
                ('15002', 'M')
            """
        )
        conn.execute(
            """
            insert into pg_temp.int_pl_superliga_players values
                ('4294', %s, 'Andrew BAGGALEY', 'M', 1983, 'ENG'),
                ('4300', %s, 'Jakub DYJAS', 'M', 1995, 'POL'),
                ('4301', %s, 'Piotr LEWANDOWSKI', 'M', 1998, 'POL'),
                ('4302', %s, 'Marek KOWALSKI', 'M', 1990, 'POL'),
                ('4303', %s, 'Tomasz NOWAK', 'M', 1993, 'POL'),
                ('4304', %s, 'Anna NOWAK', 'F', 1997, 'POL')
            """,
            (
                _sk(conn, "pl_superliga", "4294"),
                _sk(conn, "pl_superliga", "4300"),
                _sk(conn, "pl_superliga", "4301"),
                _sk(conn, "pl_superliga", "4302"),
                _sk(conn, "pl_superliga", "4303"),
                _sk(conn, "pl_superliga", "4304"),
            ),
        )
        conn.execute(
            """
            insert into pg_temp.stg_pl_superliga__players values
                ('4294', '2021-2022', 'men', 'Andrew BAGGALEY', 'ENG', 1983, 'Club A'),
                ('10005', '2026-2027', 'men', 'Andrew BAGGALEY', 'ENG', 1983, 'Club A'),
                ('4300', '2021-2022', 'men', 'Jakub DYJAS', 'POL', 1995, 'Club A'),
                (
                    '4301', '2021-2022', 'men', 'Piotr LEWANDOWSKI',
                    'POL', 1998, 'Club A'
                ),
                ('4302', '2021-2022', 'men', 'Marek KOWALSKI', 'POL', 1990, 'Club A'),
                ('4303', '2021-2022', 'men', 'Tomasz NOWAK', 'POL', 1993, 'Club A'),
                ('4304', '2021-2022', 'women', 'Anna NOWAK', 'POL', 1997, 'Club W')
            """
        )
        conn.execute(
            """
            insert into pg_temp.int_pl_superliga_player_id_map values
                ('4294', '4294', %s, false, 'direct'),
                ('10005', '4294', %s, true, 'auto_cross_season'),
                ('4300', '4300', %s, false, 'direct'),
                ('4301', '4301', %s, false, 'direct'),
                ('4302', '4302', %s, false, 'direct'),
                ('4303', '4303', %s, false, 'direct'),
                ('4304', '4304', %s, false, 'direct')
            """,
            (
                _sk(conn, "pl_superliga", "4294"),
                _sk(conn, "pl_superliga", "4294"),
                _sk(conn, "pl_superliga", "4300"),
                _sk(conn, "pl_superliga", "4301"),
                _sk(conn, "pl_superliga", "4302"),
                _sk(conn, "pl_superliga", "4303"),
                _sk(conn, "pl_superliga", "4304"),
            ),
        )
        # Manual WTT override for Dyjas, manual cross-league link to ETTU (priority 4)
        # for Lewandowski, WTT NONE block for Kowalski; Baggaley and Tomasz Nowak
        # have NO override.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('pl_superliga', '4300', '114842', null, null, 'confirmed WTT'),
                ('pl_superliga', '4301', null, 'ettu', '15002', 'confirmed ETTU'),
                ('pl_superliga', '4302', 'NONE', null, null, 'not on WTT')
            """
        )

        identity = _rebuild_identity(conn)

        # 1. Baggaley MUST NOT auto-match WTT even though name+country+birth_year match.
        bag = identity[("pl_superliga", "4294")]
        assert bag["source_priority"] == 5
        assert bag["source_dob"] is None
        assert bag["source_birth_year"] == 1983
        assert bag["ittf_id"] is None
        assert bag["match_method"] == "source_only"
        assert bag["player_sk"] == _sk(conn, "pl_superliga", "4294")

        # 2. Tomasz Nowak MUST NOT auto-match TTBL even though name+country+birth_year
        #    match, and MUST surface in cross-league candidates with both birth years.
        nowak = identity[("pl_superliga", "4303")]
        assert nowak["match_method"] == "source_only"
        assert nowak["player_sk"] == _sk(conn, "pl_superliga", "4303")

        # 3. Dyjas resolves to WTT via manual_override.
        dyj = identity[("pl_superliga", "4300")]
        assert dyj["ittf_id"] == "114842"
        assert dyj["match_method"] == "manual_override"
        assert dyj["player_sk"] == _sk(conn, "ittf", "114842")

        # 4. Lewandowski links upward to ETTU (priority 4 < 5).
        lew = identity[("pl_superliga", "4301")]
        assert lew["match_method"] == "manual_cross_league"
        assert lew["anchor_source_system"] == "ettu"
        assert lew["anchor_source_player_id"] == "15002"
        assert lew["player_sk"] == _sk(conn, "ettu", "15002")

        # 5. Kowalski stays WTT-blocked.
        kow = identity[("pl_superliga", "4302")]
        assert kow["is_wtt_blocked"] is True
        assert kow["ittf_id"] is None

        # 6. Zero validation or conflict errors.
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
            ).fetchall()
            == []
        )

        # 7. Baggaley surfaces in WTT candidate warnings with source_birth_year=1983.
        wtt_cands = conn.execute(
            _render_dbt_sql("tests/warn_int_player_identity_unmatched_candidates.sql")
        ).fetchall()
        bag_cands = [
            r
            for r in wtt_cands
            if r["source_system"] == "pl_superliga"
            and r["canonical_source_player_id"] == "4294"
        ]
        assert len(bag_cands) == 1
        assert bag_cands[0]["candidate_ittf_id"] == "100817"
        assert bag_cands[0]["source_birth_year"] == 1983

        # 8. Tomasz Nowak surfaces in cross-league candidates with both birth years.
        cl_cands = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_player_identity_cross_league_candidates.sql"
            )
        ).fetchall()
        nowak_cands = [
            r
            for r in cl_cands
            if r["higher_source_system"] == "ttbl"
            and r["lower_source_system"] == "pl_superliga"
            and r["lower_player_id"] == "4303"
        ]
        assert len(nowak_cands) == 1
        assert nowak_cands[0]["higher_birth_year"] == 1993
        assert nowak_cands[0]["lower_birth_year"] == 1993

        # 9. assert_int_player_overrides_valid catches pl_superliga failure modes:
        #    (a) ettu -> pl_superliga wrong anchor direction (priority 4 -> 5),
        #    (b) WTT link placed on non-canonical stitched ID '10005',
        #    (c) intra-source gender mismatch ('4304' F -> '4303' M).
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('ettu', '15001', null, 'pl_superliga', '4303', 'wrong direction'),
                ('pl_superliga', '10005', '100817', null, null, 'non-canonical WTT'),
                ('pl_superliga', '4304', null, 'pl_superliga', '4303', 'bad gender')
            """
        )
        violations = {
            (r["source_system"], r["source_id"], r["violation"])
            for r in conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
        }
        assert violations == {
            ("ettu", "15001", "invalid_anchor_direction"),
            ("pl_superliga", "10005", "ittf_override_not_on_canonical_id"),
            ("pl_superliga", "4304", "intra_source_gender_mismatch"),
        }


def test_int_player_identity_mltt_priority_and_manual_only(
    test_settings: Settings,
) -> None:
    """Verify mltt priority 6, manual-only WTT/CL linking, and override guards."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '119539', 'Lily ZHANG', 'Lily', 'Zhang',
                    'F', '1996-06-16', 'USA', 'USA'
                ),
                (
                    '110579', 'Emmanuel LEBESSON', 'Emmanuel', 'Lebesson',
                    'M', '1988-04-24', 'FRA', 'FRA'
                ),
                (
                    '201111', 'John DOE', 'John', 'Doe',
                    'M', '1995-01-01', 'USA', 'USA'
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.int_pl_superliga_players values
                ('4500', %s, 'Alex SMITH', 'M', 1994, 'USA'),
                ('4501', %s, 'Sam TAYLOR', 'M', 1996, 'USA'),
                ('4502', %s, 'Chris LEE', 'M', 1992, 'USA')
            """,
            (
                _sk(conn, "pl_superliga", "4500"),
                _sk(conn, "pl_superliga", "4501"),
                _sk(conn, "pl_superliga", "4502"),
            ),
        )
        conn.execute(
            """
            insert into pg_temp.stg_pl_superliga__players values
                ('4500', '2025-2026', 'men', 'Alex SMITH', 'USA', 1994, 'Club A'),
                ('4501', '2025-2026', 'men', 'Sam TAYLOR', 'USA', 1996, 'Club A'),
                ('4502', '2025-2026', 'men', 'Chris LEE', 'USA', 1992, 'Club A')
            """
        )
        conn.execute(
            """
            insert into pg_temp.int_pl_superliga_player_id_map values
                ('4500', '4500', %s, false, 'direct'),
                ('4501', '4501', %s, false, 'direct'),
                ('4502', '4502', %s, false, 'direct')
            """,
            (
                _sk(conn, "pl_superliga", "4500"),
                _sk(conn, "pl_superliga", "4501"),
                _sk(conn, "pl_superliga", "4502"),
            ),
        )

        m_lily = "aaaaaaaa-bbbb-4ccc-8ddd-000000000001"
        m_manu = "aaaaaaaa-bbbb-4ccc-8ddd-000000000002"
        m_alex = "aaaaaaaa-bbbb-4ccc-8ddd-000000000003"
        m_john = "aaaaaaaa-bbbb-4ccc-8ddd-000000000004"
        m_dup = "aaaaaaaa-bbbb-4ccc-8ddd-000000000005"
        m_sam = "aaaaaaaa-bbbb-4ccc-8ddd-000000000006"
        m_chris = "aaaaaaaa-bbbb-4ccc-8ddd-000000000007"

        conn.execute(
            """
            insert into pg_temp.int_mltt_players values
                (%s, %s, 'Lily Zhang', 'F', 'USA'),
                (%s, %s, 'Emmanuel Lebesson', 'M', 'FRA'),
                (%s, %s, 'Alex Smith', 'M', 'USA'),
                (%s, %s, 'John Doe', 'M', 'USA'),
                (%s, %s, 'Sam Taylor', 'M', 'USA'),
                (%s, %s, 'Chris Lee', 'M', 'USA')
            """,
            (
                m_lily,
                _sk(conn, "mltt", m_lily),
                m_manu,
                _sk(conn, "mltt", m_manu),
                m_alex,
                _sk(conn, "mltt", m_alex),
                m_john,
                _sk(conn, "mltt", m_john),
                m_sam,
                _sk(conn, "mltt", m_sam),
                m_chris,
                _sk(conn, "mltt", m_chris),
            ),
        )
        conn.execute(
            """
            insert into pg_temp.stg_mltt__players values
                (%s, 'F'),
                (%s, 'M'),
                (%s, 'M'),
                (%s, 'M'),
                (%s, 'M'),
                (%s, 'M'),
                (%s, 'M')
            """,
            (m_lily, m_manu, m_alex, m_john, m_dup, m_sam, m_chris),
        )
        # Manual WTT link for Emmanuel Lebesson, manual cross-league link for
        # Alex Smith -> pl_superliga:4500 and Chris Lee -> pl_superliga:4502
        # (with pl_superliga:4502 WTT-blocked), WTT NONE block for John Doe;
        # Lily Zhang and Sam Taylor have NO overrides.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('mltt', %s, '110579', null, null, 'confirmed WTT'),
                ('mltt', %s, null, 'pl_superliga', '4500', 'confirmed PL'),
                ('mltt', %s, 'NONE', null, null, 'different player'),
                ('pl_superliga', '4502', 'NONE', null, null, 'not on WTT'),
                ('mltt', %s, null, 'pl_superliga', '4502', 'confirmed PL')
            """,
            (m_manu, m_alex, m_john, m_chris),
        )

        identity = _rebuild_identity(conn)

        # 1. Lily Zhang MUST NOT auto-match WTT by name+country alone.
        lily = identity[("mltt", m_lily)]
        assert lily["source_priority"] == 6
        assert lily["source_dob"] is None
        assert lily["source_birth_year"] is None
        assert lily["ittf_id"] is None
        assert lily["match_method"] == "source_only"
        assert lily["player_sk"] == _sk(conn, "mltt", m_lily)

        # 2. Emmanuel Lebesson resolves to WTT via manual_override.
        manu = identity[("mltt", m_manu)]
        assert manu["ittf_id"] == "110579"
        assert manu["match_method"] == "manual_override"
        assert manu["player_sk"] == _sk(conn, "ittf", "110579")

        # 3. Alex Smith links upward to pl_superliga (priority 5 < 6).
        alex = identity[("mltt", m_alex)]
        assert alex["match_method"] == "manual_cross_league"
        assert alex["anchor_source_system"] == "pl_superliga"
        assert alex["anchor_source_player_id"] == "4500"
        assert alex["player_sk"] == _sk(conn, "pl_superliga", "4500")

        # 4. John Doe stays WTT-blocked; WTT block propagates priority 5 -> 6
        #    for Chris Lee linked to pl_superliga:4502.
        john = identity[("mltt", m_john)]
        assert john["is_wtt_blocked"] is True
        assert john["ittf_id"] is None
        chris = identity[("mltt", m_chris)]
        assert chris["is_wtt_blocked"] is True
        assert chris["own_is_wtt_blocked"] is False
        assert chris["player_sk"] == _sk(conn, "pl_superliga", "4502")

        # 5. Zero validation or conflict errors.
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
            ).fetchall()
            == []
        )

        # 6. Lily Zhang surfaces in WTT candidate warnings, and unlinked Sam
        #    Taylor surfaces in cross-league candidates against pl_superliga:4501.
        wtt_cands = conn.execute(
            _render_dbt_sql("tests/warn_int_player_identity_unmatched_candidates.sql")
        ).fetchall()
        lily_cands = [
            r
            for r in wtt_cands
            if r["source_system"] == "mltt"
            and r["canonical_source_player_id"] == m_lily
        ]
        assert len(lily_cands) == 1
        assert lily_cands[0]["candidate_ittf_id"] == "119539"

        cl_cands = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_player_identity_cross_league_candidates.sql"
            )
        ).fetchall()
        sam_cands = [
            r
            for r in cl_cands
            if r["higher_source_system"] == "pl_superliga"
            and r["lower_source_system"] == "mltt"
            and r["lower_player_id"] == m_sam
        ]
        assert len(sam_cands) == 1
        assert sam_cands[0]["higher_player_id"] == "4501"

        # 7. Upgrading pl_superliga:4500 to WTT ittf_id 201111 upgrades linked
        #    MLTT Alex Smith to ittf|201111 automatically.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('pl_superliga', '4500', '201111', null, null, 'upgrade anchor')
            """
        )
        upgraded = _rebuild_identity(conn)
        assert upgraded[("mltt", m_alex)]["ittf_id"] == "201111"
        assert upgraded[("mltt", m_alex)]["player_sk"] == _sk(conn, "ittf", "201111")

        # 8. assert_int_player_overrides_valid catches MLTT failure modes:
        #    (a) pl_superliga -> mltt wrong anchor direction (priority 5 -> 6),
        #    (b) WTT link placed on non-canonical merged raw UUID m_dup,
        #    (c) intra-MLTT gender mismatch (m_lily F -> m_manu M).
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('pl_superliga', '4501', null, 'mltt', %s, 'wrong direction'),
                ('mltt', %s, '119539', null, null, 'non-canonical WTT'),
                ('mltt', %s, null, 'mltt', %s, 'bad gender')
            """,
            (m_john, m_dup, m_lily, m_manu),
        )
        violations = {
            (r["source_system"], r["source_id"], r["violation"])
            for r in conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
        }
        assert violations == {
            ("pl_superliga", "4501", "invalid_anchor_direction"),
            ("mltt", m_dup, "ittf_override_not_on_canonical_id"),
            ("mltt", m_lily, "intra_source_gender_mismatch"),
        }


def test_int_mltt_player_id_map_and_players_merges(
    test_settings: Settings,
) -> None:
    """Verify intra-MLTT UUID merges, deduplicated counts, and map idempotence."""
    with get_connection(settings=test_settings) as conn:
        conn.execute(
            """
            create temp table pg_temp.player_identity_overrides (
                source_system text,
                source_player_id text,
                target_ittf_id text,
                target_source_system text,
                target_source_player_id text,
                notes text
            );
            create temp table pg_temp.stg_mltt__players (
                player_id text,
                spindex_id text,
                player_name text,
                gender text,
                citizenship text,
                country_code text,
                residence text,
                playing_hand text,
                us_eligible boolean,
                latest_mltt_rating integer,
                latest_team_id text,
                latest_team_name text,
                latest_team_region text,
                first_season_number integer,
                latest_season_number integer,
                latest_match_date date
            );
            create temp table pg_temp.stg_mltt__rubbers (
                season_id text,
                discipline text,
                game_state text,
                home_player_1_id text,
                home_player_2_id text,
                away_player_1_id text,
                away_player_2_id text
            );
            """
        )

        p_old = "aaaaaaaa-bbbb-4ccc-8ddd-100000000001"
        p_new = "aaaaaaaa-bbbb-4ccc-8ddd-100000000002"
        p_opp = "aaaaaaaa-bbbb-4ccc-8ddd-100000000003"
        s2_id = "aaaaaaaa-bbbb-4ccc-8ddd-200000000002"
        s3_id = "aaaaaaaa-bbbb-4ccc-8ddd-200000000003"
        team_old = "aaaaaaaa-bbbb-4ccc-8ddd-300000000001"
        team_new = "aaaaaaaa-bbbb-4ccc-8ddd-300000000002"

        conn.execute(
            """
            insert into pg_temp.stg_mltt__players values
                (
                    %s, null, 'Hampus Nordberg', 'M', 'Sweden', 'SWE',
                    'Sweden', null, false, 2680, %s, 'Carolina Gold Rush', 'East',
                    2, 2, '2025-02-01'
                ),
                (
                    %s, 'M1012', 'Hampus Nordberg', 'M', 'Sweden', 'SWE',
                    'USA', 'Right', false, 2725, %s, 'Portland Paddlers', 'West',
                    2, 3, '2026-04-19'
                ),
                (
                    %s, 'M1001', 'Enzo Angles', 'M', 'France', 'FRA',
                    'France', 'Left', false, 2760, %s, 'Carolina Gold Rush', 'East',
                    2, 3, '2026-04-19'
                )
            """,
            (p_old, team_old, p_new, team_new, p_opp, team_old),
        )
        conn.execute(
            """
            insert into pg_temp.stg_mltt__rubbers values
                (%s, 'singles', 'Finished', %s, null, %s, null),
                (%s, 'singles', 'Finished', %s, null, %s, null),
                (%s, 'doubles', 'Finished', %s, %s, %s, null),
                (%s, 'singles', 'Inactive', %s, null, %s, null)
            """,
            (
                s2_id,
                p_old,
                p_opp,
                s2_id,
                p_new,
                p_opp,
                s3_id,
                p_new,
                p_opp,
                p_opp,
                s3_id,
                p_old,
                p_opp,
            ),
        )
        # Merge p_old -> p_new.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('mltt', %s, null, 'mltt', %s, 'merged duplicate UUID')
            """,
            (p_old, p_new),
        )

        map_sql = _render_dbt_sql("models/intermediate/mltt/int_mltt_player_id_map.sql")
        conn.execute(f"create temp table pg_temp.int_mltt_player_id_map as {map_sql}")
        players_sql = _render_dbt_sql("models/intermediate/mltt/int_mltt_players.sql")
        conn.execute(f"create temp table pg_temp.int_mltt_players as {players_sql}")

        # Full coverage & strict idempotence pass cleanly.
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_mltt_player_id_map_full_coverage.sql")
            ).fetchall()
            == []
        )

        players = {
            r["canonical_mltt_player_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.int_mltt_players").fetchall()
        }
        assert set(players) == {p_new, p_opp}
        merged = players[p_new]
        assert merged["source_id_count"] == 2
        assert merged["spindex_id"] == "M1012"
        assert merged["hand"] == "Right"
        assert merged["country_code"] == "SWE"
        assert merged["latest_team_id"] == team_new
        assert merged["latest_team_name"] == "Portland Paddlers"
        assert merged["latest_team_region"] == "West"
        assert merged["latest_mltt_rating"] == 2725
        # s2_id appeared on both p_old and p_new (deduped to 1) + s3_id = 2 seasons.
        assert merged["season_count"] == 2
        # Finished singles across p_old (1) + p_new (1) = 2; Inactive ignored.
        assert merged["singles_rubbers_played"] == 2
        assert merged["doubles_rubbers_played"] == 1

        # A chained intra-MLTT merge (p_new -> p_opp while p_old -> p_new) fails
        # assert_int_mltt_player_id_map_full_coverage with non_idempotent_canonical_id.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('mltt', %s, null, 'mltt', %s, 'bad chain')
            """,
            (p_new, p_opp),
        )
        conn.execute("drop table pg_temp.int_mltt_player_id_map")
        conn.execute(f"create temp table pg_temp.int_mltt_player_id_map as {map_sql}")
        cov_errors = conn.execute(
            _render_dbt_sql("tests/assert_int_mltt_player_id_map_full_coverage.sql")
        ).fetchall()
        assert {(r["player_id"], r["violation"]) for r in cov_errors} == {
            (p_old, "non_idempotent_canonical_id")
        }


def test_jtta_identity_merges_and_kanji_cross_league_candidates(
    test_settings: Settings,
) -> None:
    """Verify JTTA merges, priority 7 identity, and T.League kanji candidates."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute("drop table pg_temp.stg_jtta__players")
        conn.execute("drop table pg_temp.int_jtta_players")
        conn.execute(
            """
            create temp table pg_temp.stg_jtta__players (
                player_id text,
                fiscal_year smallint,
                event_year smallint,
                category text,
                gender text,
                draw_number integer,
                name_ja text,
                affiliation_raw text,
                club_ja text,
                prefecture_ja text,
                appearance_count integer
            );
            create temp table pg_temp.stg_jtta__rubbers (
                rubber_id text,
                tie_id text,
                source_event_id text,
                fiscal_year smallint,
                event_year smallint,
                season text,
                match_code text,
                match_number integer,
                rubber_number smallint,
                category text,
                gender_category text,
                discipline text,
                game_state text,
                round_label_ja text,
                round_code text,
                round_stage text,
                round_order smallint,
                match_date_local date,
                match_datetime_local timestamp,
                match_start_utc timestamptz,
                table_number smallint,
                match_format text,
                best_of smallint,
                scheduled_games smallint,
                scoring_rule text,
                max_points_per_game smallint,
                advantage_per_game smallint,
                sudden_death_point smallint,
                decider_game_rule text,
                is_bye boolean,
                is_walkover boolean,
                is_double_walkover boolean,
                overall_score_raw text,
                home_games_won smallint,
                away_games_won smallint,
                winner_side smallint,
                home_player_1_id text,
                away_player_1_id text
            );
            create temp table pg_temp.stg_jtta__games (
                rubber_id text,
                game_number smallint,
                home_points smallint,
                away_points smallint
            );
            create temp table pg_temp.jtta_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number smallint,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            """
        )

        conn.execute(
            """
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('WO', 'walkover', true, false),
                ('RET', 'retirement', true, false)
            """
        )

        # Two editions of Tomokazu Harimoto + two same-year homonyms + two women.
        conn.execute(
            """
            insert into pg_temp.stg_jtta__players values
                (
                    '2024:MS:1', 2024, 2025, 'MS', 'M', 1,
                    '張本 智和', '智和企画・宮城', '智和企画', '宮城', 6
                ),
                (
                    '2025:MS:1', 2025, 2026, 'MS', 'M', 1,
                    '張本 智和', 'トヨタ自動車・宮城', 'トヨタ自動車', '宮城', 5
                ),
                (
                    '2025:MS:10', 2025, 2026, 'MS', 'M', 10,
                    '高橋 拓己', '國學院大・東京', '國學院大', '東京', 2
                ),
                (
                    '2025:MS:20', 2025, 2026, 'MS', 'M', 20,
                    '高橋 拓己', 'フジ・愛媛', 'フジ', '愛媛', 1
                ),
                (
                    '2025:WS:1', 2025, 2026, 'WS', 'F', 1,
                    '張本 美和', '木下グループ・神奈川', '木下グループ', '神奈川', 6
                ),
                (
                    '2025:WS:2', 2025, 2026, 'WS', 'F', 2,
                    '早田 ひな', '日本生命・福岡', '日本生命', '福岡', 6
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.stg_jtta__rubbers values
                (
                    '2024:MS1901', '2024:MS1901', '2025', 2024, 2025, '2025',
                    'MS1901', 1901, 1, 'MS', 'men', 'singles', 'Finished',
                    '決勝', 'F', 'knockout', 90, '2025-01-26',
                    '2025-01-26 14:00:00', '2025-01-26 05:00:00+00', 1,
                    'best_of_7', 7, null, 'games_won', 11, 2, null, 'standard',
                    false, false, false, '4-0', 4, 0, 1, '2024:MS:1', '2025:MS:10'
                ),
                (
                    '2025:MS1901', '2025:MS1901', '2026', 2025, 2026, '2026',
                    'MS1901', 1901, 1, 'MS', 'men', 'singles', 'Finished',
                    '決勝', 'F', 'knockout', 90, '2026-01-25',
                    '2026-01-25 14:00:00', '2026-01-25 05:00:00+00', 1,
                    'best_of_7', 7, null, 'games_won', 11, 2, null, 'standard',
                    false, false, false, '4-0', 4, 0, 1, '2025:MS:1', '2025:MS:20'
                ),
                (
                    '2025:MS1101', '2025:MS1101', '2026', 2025, 2026, '2026',
                    'MS1101', 1101, 1, 'MS', 'men', 'singles', 'Finished',
                    '1回戦', 'QUAL', 'qualifying', 11, '2026-01-20',
                    '2026-01-20 10:00:00', '2026-01-20 01:00:00+00', 2,
                    'best_of_5', 5, null, 'games_won', 11, 2, null, 'standard',
                    false, true, false, 'W-L', null, null, 1,
                    '2025:MS:1', '2025:MS:10'
                ),
                (
                    '2025:MS1102', '2025:MS1102', '2026', 2025, 2026, '2026',
                    'MS1102', 1102, 1, 'MS', 'men', 'singles', 'Finished',
                    '1回戦', 'QUAL', 'qualifying', 11, '2026-01-20',
                    '2026-01-20 10:30:00', '2026-01-20 01:30:00+00', 3,
                    'best_of_5', 5, null, 'games_won', 11, 2, null, 'standard',
                    true, true, false, 'W-L', null, null, 1, '2025:MS:1', null
                ),
                (
                    '2025:MS1103', '2025:MS1103', '2026', 2025, 2026, '2026',
                    'MS1103', 1103, 1, 'MS', 'men', 'singles', 'Finished',
                    '1回戦', 'QUAL', 'qualifying', 11, '2026-01-20',
                    '2026-01-20 11:00:00', '2026-01-20 02:00:00+00', 4,
                    'best_of_5', 5, null, 'games_won', 11, 2, null, 'standard',
                    false, true, true, 'L-L', null, null, null,
                    '2025:MS:10', '2025:MS:20'
                ),
                (
                    '2025:WS2901', '2025:WS2901', '2026', 2025, 2026, '2026',
                    'WS2901', 2901, 1, 'WS', 'women', 'singles', 'Finished',
                    '決勝', 'F', 'knockout', 90, '2026-01-25',
                    '2026-01-25 13:00:00', '2026-01-25 04:00:00+00', 1,
                    'best_of_7', 7, null, 'games_won', 11, 2, null, 'standard',
                    false, false, false, '4-0', 4, 0, 1, '2025:WS:1', '2025:WS:2'
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.stg_jtta__games values
                ('2024:MS1901', 1, 11, 5),
                ('2024:MS1901', 2, 11, 6),
                ('2024:MS1901', 3, 11, 7),
                ('2024:MS1901', 4, 11, 8),
                ('2025:MS1901', 1, 11, 4),
                ('2025:MS1901', 2, 11, 5),
                ('2025:MS1901', 3, 11, 6),
                ('2025:MS1901', 4, 11, 7),
                ('2025:WS2901', 1, 11, 9),
                ('2025:WS2901', 2, 11, 8),
                ('2025:WS2901', 3, 11, 7),
                ('2025:WS2901', 4, 11, 6)
            """
        )
        # Intra-JTTA manual merge: newer edition -> older edition (Review UI order:
        # 2025:MS:1 -> 2024:MS:1). latest_club_ja must still come from 2026!
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('jtta', '2025:MS:1', null, 'jtta', '2024:MS:1', 'same player')
            """
        )

        map_sql = _render_dbt_sql("models/intermediate/jtta/int_jtta_player_id_map.sql")
        conn.execute(f"create temp table pg_temp.int_jtta_player_id_map as {map_sql}")
        players_sql = _render_dbt_sql("models/intermediate/jtta/int_jtta_players.sql")
        conn.execute(f"create temp table pg_temp.int_jtta_players as {players_sql}")

        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_jtta_player_id_map_full_coverage.sql")
            ).fetchall()
            == []
        )

        jtta_players = {
            r["canonical_jtta_player_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.int_jtta_players").fetchall()
        }
        assert set(jtta_players) == {
            "2024:MS:1",
            "2025:MS:10",
            "2025:MS:20",
            "2025:WS:1",
            "2025:WS:2",
        }
        harimoto = jtta_players["2024:MS:1"]
        assert harimoto["source_id_count"] == 2
        assert harimoto["editions_played"] == 2
        assert harimoto["first_event_year"] == 2025
        assert harimoto["latest_event_year"] == 2026
        assert harimoto["latest_club_ja"] == "トヨタ自動車"
        assert harimoto["latest_affiliation_raw"] == "トヨタ自動車・宮城"
        assert harimoto["country_code"] is None
        # Played = 2 (2024:MS1901, 2025:MS1901); total = 3 (+ WO; bye excluded).
        assert harimoto["singles_matches_played"] == 2
        assert harimoto["singles_matches_total"] == 3

        # Seed WTT + TTBL + T.League rows:
        # - Harimoto linked TTBL -> T.League (TTBL anchor has source_name_ja=NULL;
        #   tests multi-league cluster rollup for name_ja_pairs) + WTT 123980.
        # - Miwa in T.League (non-WTT, full-width space in name_ja).
        # - Hina Hayata in T.League with cross-league NONE/NONE block (suppressed).
        # - Opposite-gender decoy (never matched).
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '123980', 'HARIMOTO Tomokazu', 'Tomokazu', 'Harimoto',
                    'M', '2003-06-27', 'JPN', 'JPN'
                ),
                (
                    '136841', 'HARIMOTO Miwa', 'Miwa', 'Harimoto',
                    'F', '2008-06-16', 'JPN', 'JPN'
                )
            """
        )
        ttbl_m_sk = _sk(conn, "ttbl", "ttbl-1")
        tl_m_sk = _sk(conn, "tleague", "1001")
        tl_f_sk = _sk(conn, "tleague", "3001")
        tl_blocked_sk = _sk(conn, "tleague", "3002")
        tl_decoy_sk = _sk(conn, "tleague", "3099")
        conn.execute(
            """
            insert into pg_temp.int_ttbl_players values (
                'ttbl-1', %s, 'Tomokazu Harimoto', 'M', '2003-06-27', 'JPN', '123980'
            )
            """,
            (ttbl_m_sk,),
        )
        conn.execute(
            """
            insert into pg_temp.int_tleague_players values
                (
                    '1001', %s, 'Tomokazu Harimoto', 'Tomokazu Harimoto',
                    '張本 智和', 'M', '2003-06-27', 'JPN'
                ),
                (
                    '3001', %s, 'Miwa Harimoto', 'Miwa Harimoto',
                    '張本　美和', 'F', '2008-06-16', 'JPN'
                ),
                (
                    '3002', %s, 'Hina Hayata', 'Hina Hayata',
                    '早田 ひな', 'F', '2000-07-07', 'JPN'
                ),
                (
                    '3099', %s, 'Tomokazu Decoy', 'Tomokazu Decoy',
                    '張本 智和', 'F', '2003-06-27', 'JPN'
                )
            """,
            (tl_m_sk, tl_f_sk, tl_blocked_sk, tl_decoy_sk),
        )
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('tleague', '3001', 'NONE', null, null, 'temp WTT block'),
                ('tleague', '3002', null, 'NONE', 'NONE', 'cross-league block')
            """
        )

        identity = _rebuild_identity(conn)
        # Never auto-merged on kanji name alone: JTTA stays source_only at priority 7.
        assert identity[("jtta", "2024:MS:1")]["source_priority"] == 7
        assert identity[("jtta", "2024:MS:1")]["match_method"] == "source_only"
        assert identity[("jtta", "2024:MS:1")]["ittf_id"] is None
        assert identity[("jtta", "2025:WS:1")]["match_method"] == "source_only"

        # Cross-league candidate warning surfaces Harimoto rolled up to root
        # TTBL anchor (via T.League member's source_name_ja) and Miwa (full-width
        # space), while suppressing cross-league-blocked 3002 and opposite-gender 3099.
        candidates = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_player_identity_cross_league_candidates.sql"
            )
        ).fetchall()
        cand_map = {
            (
                r["higher_source_system"],
                r["higher_player_id"],
                r["lower_source_system"],
                r["lower_player_id"],
            ): (r["match_reason"], r["suggested_action"])
            for r in candidates
        }
        assert cand_map == {
            ("ttbl", "ttbl-1", "jtta", "2024:MS:1"): (
                "name_ja",
                "set_target_ittf_id_on_lower",
            ),
            ("tleague", "3001", "jtta", "2025:WS:1"): (
                "name_ja",
                "link_lower_to_higher",
            ),
        }

        # Manual links: 2024:MS:1 -> WTT 123980 and 2025:WS:1 -> tleague 3001.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('jtta', '2024:MS:1', '123980', null, null, 'confirmed Harimoto'),
                ('jtta', '2025:WS:1', null, 'tleague', '3001', 'confirmed Miwa')
            """
        )
        identity = _rebuild_identity(conn)
        assert identity[("jtta", "2024:MS:1")]["ittf_id"] == "123980"
        harimoto_sk = _sk(conn, "ittf", "123980")
        assert identity[("jtta", "2024:MS:1")]["player_sk"] == harimoto_sk
        assert identity[("jtta", "2025:WS:1")]["match_method"] == "manual_cross_league"
        assert identity[("jtta", "2025:WS:1")]["player_sk"] == tl_f_sk
        assert identity[("jtta", "2025:WS:1")]["anchor_source_system"] == "tleague"

        # Removing the temporary WTT block on tleague 3001 lets Miwa auto-match
        # WTT 136841 and propagate ittf_id + player_sk down to linked jtta 2025:WS:1.
        conn.execute(
            "delete from pg_temp.player_identity_overrides "
            "where source_system = 'tleague' and source_player_id = '3001'"
        )
        identity = _rebuild_identity(conn)
        miwa_sk = _sk(conn, "ittf", "136841")
        assert identity[("jtta", "2025:WS:1")]["ittf_id"] == "136841"
        assert identity[("jtta", "2025:WS:1")]["player_sk"] == miwa_sk

        # Exercise int_jtta_senior_singles_games + int_jtta_senior_singles overrides:
        # - PLAYED override with results_game_scores only (blank overall_scores) on W-L
        # - OMIT override on played match 2024:MS1901
        # - RET override on played match 2025:MS1901
        # - Double walkover 2025:MS1103 stays L-L (winner_side=NULL)
        conn.execute(
            """
            insert into pg_temp.jtta_match_score_overrides values
                (
                    '2025:MS1101', '2025:MS1101', 1, null,
                    '11-8,11-7,11-6', 'PLAYED', 'played match wrongly marked W-L'
                ),
                (
                    '2024:MS1901', '2024:MS1901', 1, null,
                    'OMIT', null, 'drop corrupted set scores'
                ),
                (
                    '2025:MS1901', '2025:MS1901', 1, null,
                    null, 'RET', 'mid-match retirement'
                )
            """
        )
        games_sql = _render_dbt_sql(
            "models/intermediate/jtta/int_jtta_senior_singles_games.sql"
        )
        conn.execute(
            f"create temp table pg_temp.int_jtta_senior_singles_games as {games_sql}"
        )
        singles_sql = _render_dbt_sql(
            "models/intermediate/jtta/int_jtta_senior_singles.sql"
        )
        conn.execute(
            f"create temp table pg_temp.int_jtta_senior_singles as {singles_sql}"
        )
        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_jtta_senior_singles"
            ).fetchall()
        }
        # Cascade bye 2025:MS1102 is excluded.
        assert "2025:MS1102" not in singles
        # W-L overridden to PLAYED with game scores only derives 3-0 cleanly.
        m_played = singles["2025:MS1101"]
        assert m_played["result_type"] == "played"
        assert m_played["games_won_p1"] == 3
        assert m_played["games_won_p2"] == 0
        assert m_played["winner_side"] == 1
        assert m_played["is_rating_eligible"] is True
        # OMIT keeps match rating-eligible with NULL points.
        m_omit = singles["2024:MS1901"]
        assert m_omit["is_rating_eligible"] is True
        assert m_omit["points_won_p1"] is None
        # RET marks match ineligible and clears games/points.
        m_ret = singles["2025:MS1901"]
        assert m_ret["result_type"] == "retirement"
        assert m_ret["is_rating_eligible"] is False
        assert m_ret["defaulting_side"] == 2
        assert m_ret["games_won_p1"] is None
        # Double walkover keeps winner_side=NULL, defaulting_side=NULL.
        m_dwo = singles["2025:MS1103"]
        assert m_dwo["is_double_walkover"] is True
        assert m_dwo["winner_side"] is None
        assert m_dwo["defaulting_side"] is None
        assert m_dwo["is_rating_eligible"] is False

        # Overriding L-L double walkover to PLAYED clears is_double_walkover.
        conn.execute(
            """
            insert into pg_temp.jtta_match_score_overrides values (
                '2025:MS1103', '2025:MS1103', 1, '3-0',
                '11-5,11-6,11-7', 'PLAYED', 'corrected double WO'
            )
            """
        )
        conn.execute("drop table pg_temp.int_jtta_senior_singles_games")
        conn.execute(
            f"create temp table pg_temp.int_jtta_senior_singles_games as {games_sql}"
        )
        conn.execute("drop table pg_temp.int_jtta_senior_singles")
        conn.execute(
            f"create temp table pg_temp.int_jtta_senior_singles as {singles_sql}"
        )
        row_dwo = conn.execute(
            "select is_double_walkover, result_type, winner_side "
            "from pg_temp.int_jtta_senior_singles where rubber_id = '2025:MS1103'"
        ).fetchone()
        assert row_dwo is not None
        assert row_dwo["is_double_walkover"] is False
        assert row_dwo["result_type"] == "played"
        assert row_dwo["winner_side"] == 1

        # Override validation and conflict checks pass; both candidates disappear.
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql(
                    "tests/warn_int_player_identity_cross_league_candidates.sql"
                )
            ).fetchall()
            == []
        )

        # Invalid JTTA overrides are rejected: wrong anchor direction,
        # gender mismatch on intra-source merge, and ITTF override on merged ID.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('tleague', '3099', null, 'jtta', '2025:WS:1', 'bad anchor direction'),
                ('jtta', '2025:WS:2', null, 'jtta', '2025:MS:10', 'bad gender merge'),
                ('jtta', '2025:MS:1', '123980', null, null, 'non-canonical raw id')
            """
        )
        override_errors = conn.execute(
            _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
        ).fetchall()
        error_set = {
            (r["source_system"], r["source_id"], r["violation"])
            for r in override_errors
        }
        assert error_set == {
            ("tleague", "3099", "invalid_anchor_direction"),
            ("jtta", "2025:WS:2", "intra_source_gender_mismatch"),
            ("jtta", "2025:MS:1", "duplicate_source_key"),
            ("jtta", "2025:MS:1", "ittf_override_not_on_canonical_id"),
        }

        # Chained intra-JTTA merge (2024:MS:1 -> 2025:MS:10 with 2025:MS:1 -> 2024:MS:1)
        # fails assert_int_jtta_player_id_map_full_coverage with non_idempotent.
        conn.execute(
            """
            delete from pg_temp.player_identity_overrides
            where source_system = 'jtta' and source_player_id = '2024:MS:1'
            """
        )
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('jtta', '2024:MS:1', null, 'jtta', '2025:MS:10', 'bad chain')
            """
        )
        conn.execute("drop table pg_temp.int_jtta_player_id_map")
        conn.execute(f"create temp table pg_temp.int_jtta_player_id_map as {map_sql}")
        cov_errors = conn.execute(
            _render_dbt_sql("tests/assert_int_jtta_player_id_map_full_coverage.sql")
        ).fetchall()
        assert {(r["player_id"], r["violation"]) for r in cov_errors} == {
            ("2025:MS:1", "non_idempotent_canonical_id")
        }


def test_china_identity_resolution_and_tier_a_b_scoring_sql(
    db_connection: Connection[Any],
) -> None:
    """China SQL enforces priority 8, safe DOB matching, and Tier A/B scoring."""
    with db_connection.transaction():
        conn = db_connection
        _create_fixture_tables(conn)
        conn.execute(
            """
            drop table if exists pg_temp.stg_china__players;
            create temp table pg_temp.stg_china__players (
                source_player_id text,
                upstream_source text,
                player_name text,
                player_name_zh text,
                player_slug text,
                gender text,
                gender_category text,
                country_code text,
                team_name text,
                dob date,
                height_cm smallint,
                hand text,
                grip text,
                style text,
                latest_season smallint,
                fetched_at timestamptz
            );
            create temp table pg_temp.stg_china__rubbers (
                rubber_id text,
                tie_id text,
                parent_tie_id text,
                rubber_number smallint,
                is_team_rubber boolean,
                event_key text,
                source_event_id text,
                upstream_source text,
                competition_type text,
                season smallint,
                discipline text,
                gender text,
                gender_category text,
                game_state text,
                round_code text,
                round_label text,
                round_number smallint,
                round_stage text,
                round_order smallint,
                match_format text,
                best_of smallint,
                scheduled_games smallint,
                scoring_rule text,
                max_points_per_game smallint,
                advantage_per_game smallint,
                sudden_death_point smallint,
                decider_game_rule text,
                home_player_1_id text,
                home_player_1_name text,
                home_player_1_slug text,
                home_player_1_country_code text,
                home_player_1_team_name text,
                away_player_1_id text,
                away_player_1_name text,
                away_player_1_slug text,
                away_player_1_country_code text,
                away_player_1_team_name text,
                home_partner_name text,
                away_partner_name text,
                overall_score_raw text,
                result_suffix text,
                is_default_upstream boolean,
                home_games_won smallint,
                away_games_won smallint,
                games_count smallint,
                derived_home_games_won smallint,
                derived_away_games_won smallint,
                results_game_scores_raw text,
                match_date_local date,
                fetched_at timestamptz,
                start_date_local timestamp,
                start_date_utc timestamptz,
                winner_side smallint,
                is_truncated_single_game boolean
            );
            create temp table pg_temp.stg_china__games (
                rubber_id text,
                event_key text,
                season smallint,
                game_number smallint,
                home_points smallint,
                away_points smallint,
                winner_side smallint,
                is_valid_11pt_game boolean,
                fetched_at timestamptz
            );
            create temp table pg_temp.china_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number smallint,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('DRAW', 'draw', false, true),
                ('WO', 'walkover', true, false),
                ('INJ', 'injury', true, false),
                ('RET', 'retirement', true, false),
                ('DSQ', 'disqualification', true, false),
                ('DNS', 'did_not_start', true, false),
                ('NO_SCORE', 'no_score', false, false);
            """
        )

        # WTT catalog has Fan Zhendong (121404) and Wang Chuqin (121558).
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '121404', 'FAN Zhendong', 'Zhendong', 'Fan',
                    'M', '1997-01-22', 'CHN', 'CHN'
                ),
                (
                    '121558', 'WANG Chuqin', 'Chuqin', 'Wang',
                    'M', '2000-05-11', 'CHN', 'CHN'
                )
            """
        )

        # China staged players:
        # - ttm:fan-zhendong has exact DOB + CHN -> auto exact_name_country_dob match
        # - ttm_name:wang-chuqin has no DOB -> stays source_only (no name+country)
        # - zhw:M:樊振东 has CJK-only name -> stays source_only (match_name NULL)
        conn.execute(
            """
            insert into pg_temp.stg_china__players values
                (
                    'ttm:fan-zhendong', 'tabletennis_media', 'Fan Zhendong', '樊振东',
                    'fan-zhendong', 'M', 'men', 'CHN', 'Shanghai Real Estate',
                    '1997-01-22', 173, 'Right', 'Shakehand', 'Attacker', 2025, now()
                ),
                (
                    'ttm_name:wang-chuqin', 'tabletennis_media', 'Wang Chuqin', null,
                    null, 'M', 'men', 'CHN', 'Shandong Weiqiao',
                    null, null, null, null, null, 2026, now()
                ),
                (
                    'zhw:M:樊振东', 'zh_wikipedia', '樊振东', '樊振东',
                    null, 'M', 'men', 'CHN', '上海',
                    null, null, null, null, null, 2025, now()
                )
            """
        )

        # Four singles matches covering Tier A, Tier B, fixed_3_games 1-1 draw,
        # fixed_3_games 1-0 truncated rubber, and INJ default.
        conn.execute(
            """
            insert into pg_temp.stg_china__rubbers values
                (
                    'ng25:m:f', 'ng25:m:f', null, 1, false,
                    '2025_national_games_adult', '2025_national_games_adult',
                    'zh_wikipedia', 'national_games', 2025, 'singles', 'M', 'men',
                    'Finished', 'F', '金牌赛', null, 'knockout', 90,
                    'best_of_7', 7, null, 'games_won', 11, 2, null, 'standard',
                    'zhw:M:樊振东', '樊振东', null, 'CHN', '上海',
                    'ttm_name:wang-chuqin', 'Wang Chuqin', null, 'CHN', '北京',
                    null, null, '4-0', null, false, 4, 0, 4, 4, 0,
                    '11-8,11-9,11-7,11-6', '2025-11-16', now(),
                    '2025-11-16 12:00:00', '2025-11-16 04:00:00+00', 1, false
                ),
                (
                    'cttsl24:t1:r2', 'cttsl24:t1', 'cttsl24:t1', 2, true,
                    '2024_cttsl_men', '2024_cttsl_men',
                    'tabletennis_media', 'cttsl', 2024, 'singles', 'M', 'men',
                    'Finished', 'LEAGUE', 'Round 1', 1, 'league', 21,
                    'best_of_5', 5, null, 'games_won', 11, 2, null, 'standard',
                    'ttm:fan-zhendong', 'Fan Zhendong', 'fan-zhendong',
                    'CHN', 'Shanghai',
                    'ttm_name:wang-chuqin', 'Wang Chuqin', null,
                    'CHN', 'Shandong',
                    null, null, '3-1', null, false, 3, 1, 0, null, null,
                    null, '2024-12-12', now(),
                    '2024-12-12 12:00:00', '2024-12-12 04:00:00+00', 1, false
                ),
                (
                    'cttsl26:t1:r5', 'cttsl26:t1', 'cttsl26:t1', 5, true,
                    '2026_cttsl_men', '2026_cttsl_men',
                    'tabletennis_media', 'cttsl', 2026, 'singles', 'M', 'men',
                    'Finished', 'LEAGUE', 'Round 1', 1, 'league', 11,
                    'fixed_3_games', null, 3, 'games_won', 11, 2, null, 'standard',
                    'ttm:fan-zhendong', 'Fan Zhendong', 'fan-zhendong',
                    'CHN', 'Shanghai',
                    'ttm_name:wang-chuqin', 'Wang Chuqin', null,
                    'CHN', 'Shandong',
                    null, null, '1-1', null, false, 1, 1, 0, null, null,
                    null, '2026-07-02', now(),
                    '2026-07-02 12:00:00', '2026-07-02 04:00:00+00', null, false
                ),
                (
                    'cttsl26:t2:r5', 'cttsl26:t2', 'cttsl26:t2', 5, true,
                    '2026_cttsl_men', '2026_cttsl_men',
                    'tabletennis_media', 'cttsl', 2026, 'singles', 'M', 'men',
                    'Finished', 'LEAGUE', 'Round 2', 2, 'league', 12,
                    'fixed_3_games', null, 3, 'games_won', 11, 2, null, 'standard',
                    'ttm:fan-zhendong', 'Fan Zhendong', 'fan-zhendong',
                    'CHN', 'Shanghai',
                    'ttm_name:wang-chuqin', 'Wang Chuqin', null,
                    'CHN', 'Shandong',
                    null, null, '1-0', null, false, 1, 0, 0, null, null,
                    null, '2026-07-03', now(),
                    '2026-07-03 12:00:00', '2026-07-03 04:00:00+00', 1, true
                ),
                (
                    'cttsl25:t9:r2', 'cttsl25:t9', 'cttsl25:t9', 2, true,
                    '2025_cttsl_men', '2025_cttsl_men',
                    'tabletennis_media', 'cttsl', 2025, 'singles', 'M', 'men',
                    'Finished', 'LEAGUE', 'Round 5', 5, 'league', 15,
                    'best_of_5', 5, null, 'games_won', 11, 2, null, 'standard',
                    'ttm:fan-zhendong', 'Fan Zhendong', 'fan-zhendong',
                    'CHN', 'Shanghai',
                    'ttm_name:wang-chuqin', 'Wang Chuqin', null,
                    'CHN', 'Shandong',
                    null, null, '3-0 INJ', 'INJ', true, 3, 0, 0, null, null,
                    null, '2025-07-26', now(),
                    '2025-07-26 12:00:00', '2025-07-26 04:00:00+00', 1, false
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.stg_china__games values
                ('ng25:m:f', '2025_national_games_adult', 2025, 1, 11, 8, 1,
                    true, now()),
                ('ng25:m:f', '2025_national_games_adult', 2025, 2, 11, 9, 1,
                    true, now()),
                ('ng25:m:f', '2025_national_games_adult', 2025, 3, 11, 7, 1,
                    true, now()),
                ('ng25:m:f', '2025_national_games_adult', 2025, 4, 11, 6, 1,
                    true, now())
            """
        )

        map_sql = _render_dbt_sql(
            "models/intermediate/china/int_china_player_id_map.sql"
        )
        players_sql = _render_dbt_sql("models/intermediate/china/int_china_players.sql")
        games_sql = _render_dbt_sql(
            "models/intermediate/china/int_china_senior_singles_games.sql"
        )
        singles_sql = _render_dbt_sql(
            "models/intermediate/china/int_china_senior_singles.sql"
        )

        conn.execute(f"create temp table pg_temp.int_china_player_id_map as {map_sql}")
        conn.execute("drop table pg_temp.int_china_players")
        conn.execute(f"create temp table pg_temp.int_china_players as {players_sql}")
        identity = _rebuild_identity(conn)

        assert identity[("china", "ttm:fan-zhendong")]["source_priority"] == 9
        assert (
            identity[("china", "ttm:fan-zhendong")]["match_method"]
            == "exact_name_country_dob"
        )
        assert identity[("china", "ttm:fan-zhendong")]["ittf_id"] == "121404"
        assert (
            identity[("china", "ttm_name:wang-chuqin")]["match_method"] == "source_only"
        )
        assert identity[("china", "ttm_name:wang-chuqin")]["ittf_id"] is None
        assert identity[("china", "zhw:M:樊振东")]["match_method"] == "source_only"
        assert identity[("china", "zhw:M:樊振东")]["source_match_name"] is None

        # Manually merge zh.wikipedia Fan Zhendong into tabletennis.media profile.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                (
                    'china', 'zhw:M:樊振东', null,
                    'china', 'ttm:fan-zhendong', 'same player'
                )
            """
        )
        conn.execute("drop table pg_temp.int_china_player_id_map")
        conn.execute(f"create temp table pg_temp.int_china_player_id_map as {map_sql}")
        conn.execute("drop table pg_temp.int_china_players")
        conn.execute(f"create temp table pg_temp.int_china_players as {players_sql}")
        identity = _rebuild_identity(conn)
        assert ("china", "zhw:M:樊振东") not in identity
        assert identity[("china", "ttm:fan-zhendong")]["ittf_id"] == "121404"

        conn.execute(
            f"create temp table pg_temp.int_china_senior_singles_games as {games_sql}"
        )
        conn.execute(
            f"create temp table pg_temp.int_china_senior_singles as {singles_sql}"
        )
        rows = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_china_senior_singles"
            ).fetchall()
        }

        # Tier A National Games Bo7: points populated, merged player -> WTT 121404.
        ng = rows["ng25:m:f"]
        assert ng["p1_ittf_id"] == "121404"
        assert ng["games_won_p1"] == 4
        assert ng["games_won_p2"] == 0
        assert ng["points_won_p1"] == 44
        assert ng["points_won_p2"] == 30
        assert ng["has_game_scores"] is True
        assert ng["has_score_anomaly"] is False
        assert ng["is_rating_eligible"] is True

        # Tier B 2024 CTTSL Bo5: points NULL, games valid, rating-eligible.
        c24 = rows["cttsl24:t1:r2"]
        assert c24["games_won_p1"] == 3
        assert c24["games_won_p2"] == 1
        assert c24["points_won_p1"] is None
        assert c24["derived_games_p1"] is None
        assert c24["has_game_scores"] is False
        assert c24["has_score_anomaly"] is False
        assert c24["is_rating_eligible"] is True

        # 2026 CTTSL fixed_3_games 1-1 draw: result_type=draw, rating-eligible.
        c26_draw = rows["cttsl26:t1:r5"]
        assert c26_draw["result_code"] == "DRAW"
        assert c26_draw["result_type"] == "draw"
        assert c26_draw["winner_side"] is None
        assert c26_draw["has_score_anomaly"] is False
        assert c26_draw["is_rating_eligible"] is True

        # 2026 CTTSL fixed_3_games 1-0 truncated: ineligible for ratings.
        c26_trunc = rows["cttsl26:t2:r5"]
        assert c26_trunc["is_single_game_fixed_3_match"] is True
        assert c26_trunc["has_score_anomaly"] is False
        assert c26_trunc["is_rating_eligible"] is False

        # Upstream INJ default: ineligible, NULL scores, defaulting_side=2.
        c25_inj = rows["cttsl25:t9:r2"]
        assert c25_inj["result_code"] == "INJ"
        assert c25_inj["is_default_result"] is True
        assert c25_inj["winner_side"] == 1
        assert c25_inj["defaulting_side"] == 2
        assert c25_inj["games_won_p1"] is None
        assert c25_inj["points_won_p1"] is None
        assert c25_inj["is_rating_eligible"] is False

        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql(
                    "tests/assert_int_china_player_id_map_full_coverage.sql"
                )
            ).fetchall()
            == []
        )


def test_sweden_identity_and_singles_sql_paths(test_settings: Settings) -> None:
    """Verify Sweden identity (priority 10, DOB auto-match, SBTF merge) & scores."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('WO', 'walkover', true, false),
                ('RET', 'retirement', true, false);
            create temp table pg_temp.sweden_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number smallint,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            drop table pg_temp.stg_sweden__players;
            create temp table pg_temp.stg_sweden__players (
                source_player_id text,
                upstream_source text,
                player_name text,
                gender text,
                country_raw text,
                country_code text,
                dob date,
                club_name text,
                license_id text,
                first_season text,
                latest_season text,
                latest_season_start_year smallint,
                fetched_at timestamptz
            );
            create temp table pg_temp.stg_sweden__rubbers (
                rubber_id text,
                tie_id text,
                parent_tie_id text,
                rubber_number smallint,
                is_team_rubber boolean,
                source_event_id text,
                upstream_source text,
                competition_type text,
                season text,
                season_start_year smallint,
                phase text,
                discipline text,
                gender text,
                gender_category text,
                game_state text,
                round_code text,
                round_label text,
                round_stage text,
                round_order smallint,
                match_format text,
                best_of smallint,
                scheduled_games smallint,
                scoring_rule text,
                max_points_per_game smallint,
                advantage_per_game smallint,
                sudden_death_point smallint,
                decider_game_rule text,
                home_player_1_id text,
                home_player_1_name text,
                home_player_2_id text,
                home_player_2_name text,
                home_team_name text,
                away_player_1_id text,
                away_player_1_name text,
                away_player_2_id text,
                away_player_2_name text,
                away_team_name text,
                overall_score_raw text,
                result_suffix text,
                is_default_upstream boolean,
                home_games_won smallint,
                away_games_won smallint,
                games_count smallint,
                derived_home_games_won smallint,
                derived_away_games_won smallint,
                results_game_scores_raw text,
                winner_side smallint,
                match_date_local date,
                start_date_local timestamp,
                start_date_utc timestamptz,
                fetched_at timestamptz
            );
            create temp table pg_temp.stg_sweden__games (
                rubber_id text,
                source_event_id text,
                season text,
                game_number smallint,
                home_points smallint,
                away_points smallint,
                winner_side smallint,
                is_valid_11pt_game boolean,
                fetched_at timestamptz
            );
            """
        )

        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '131165', 'MOREGARD Truls', 'Truls', 'Moregard', 'M',
                    '2002-02-16', 'SWE', 'SWE'
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.stg_sweden__players values
                (
                    'ttstat:100', 'ttstat', 'Truls Möregårdh', 'M', 'SWE', 'SWE',
                    '2002-02-16', 'Eslövs AI BTK', null, '2025-2026', '2025-2026',
                    2025, now()
                ),
                (
                    'sbtf:500', 'sbtf', 'Truls Möregårdh', 'M', null, null,
                    null, 'Eslövs AI BTK', '12345', '2026', '2026',
                    2026, now()
                ),
                (
                    'ttstat:200', 'ttstat', 'Viktor Brodd', 'M', 'SWE', 'SWE',
                    '1990-01-10', 'Halmstad BTK', null, '2025-2026', '2025-2026',
                    2025, now()
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.stg_sweden__rubbers values
                (
                    'ttstat:7607:1', '7607', '7607', 1, true,
                    'pingisligan-2025-2026', 'ttstat', 'pingisligan', '2025-2026',
                    2025, 'regular', 'singles', 'M', 'men', 'Finished',
                    'LEAGUE', 'Omgång 1', 'league', 10, 'best_of_5', 5, null,
                    'games_won', 11, 2, null, 'standard',
                    'ttstat:100', 'Truls Möregårdh', null, null, 'Eslövs AI BTK',
                    'ttstat:200', 'Viktor Brodd', null, null, 'Halmstad BTK',
                    '3-0', null, false, 3, 0, 3, 3, 0, '11-7,11-8,11-5', 1,
                    '2025-10-01', '2025-10-01 18:30:00',
                    '2025-10-01 16:30:00+00', now()
                ),
                (
                    'sbtf:50188', 'sbtf:50188', null, 1, false,
                    'sm-2026', 'sbtf', 'sm', '2026',
                    2026, 'championships', 'singles', 'M', 'men', 'Finished',
                    'F', 'Final', 'knockout', 90, 'best_of_7', 7, null,
                    'games_won', 11, 2, null, 'standard',
                    'sbtf:500', 'Truls Möregårdh', null, null, 'Eslövs AI BTK',
                    'ttstat:200', 'Viktor Brodd', null, null, 'Halmstad BTK',
                    '0-0 WO', 'WO', true, null, null, 0, null, null, null, 1,
                    '2026-03-22', '2026-03-22 14:00:00',
                    '2026-03-22 13:00:00+00', now()
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.stg_sweden__games values
                ('ttstat:7607:1', 'pingisligan-2025-2026', '2025-2026',
                    1, 11, 7, 1, true, now()),
                ('ttstat:7607:1', 'pingisligan-2025-2026', '2025-2026',
                    2, 11, 8, 1, true, now()),
                ('ttstat:7607:1', 'pingisligan-2025-2026', '2025-2026',
                    3, 11, 5, 1, true, now())
            """
        )

        map_sql = _render_dbt_sql(
            "models/intermediate/sweden/int_sweden_player_id_map.sql"
        )
        players_sql = _render_dbt_sql(
            "models/intermediate/sweden/int_sweden_players.sql"
        )
        games_sql = _render_dbt_sql(
            "models/intermediate/sweden/int_sweden_senior_singles_games.sql"
        )
        singles_sql = _render_dbt_sql(
            "models/intermediate/sweden/int_sweden_senior_singles.sql"
        )

        conn.execute(f"create temp table pg_temp.int_sweden_player_id_map as {map_sql}")
        conn.execute("drop table pg_temp.int_sweden_players")
        conn.execute(f"create temp table pg_temp.int_sweden_players as {players_sql}")
        identity = _rebuild_identity(conn)

        assert identity[("sweden", "ttstat:100")]["source_priority"] == 10
        assert identity[("sweden", "ttstat:100")]["match_method"] == "source_only"
        assert identity[("sweden", "sbtf:500")]["match_method"] == "source_only"

        # Merge sbtf:500 into ttstat:100 and link ttstat:100 to WTT 131165.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('sweden', 'sbtf:500', null, 'sweden', 'ttstat:100', 'same player'),
                ('sweden', 'ttstat:100', '131165', null, null, 'Truls Moregard')
            """
        )
        conn.execute("drop table pg_temp.int_sweden_player_id_map")
        conn.execute(f"create temp table pg_temp.int_sweden_player_id_map as {map_sql}")
        conn.execute("drop table pg_temp.int_sweden_players")
        conn.execute(f"create temp table pg_temp.int_sweden_players as {players_sql}")
        identity = _rebuild_identity(conn)
        assert ("sweden", "sbtf:500") not in identity
        assert identity[("sweden", "ttstat:100")]["ittf_id"] == "131165"

        conn.execute(
            f"create temp table pg_temp.int_sweden_senior_singles_games as {games_sql}"
        )
        conn.execute(
            f"create temp table pg_temp.int_sweden_senior_singles as {singles_sql}"
        )
        rows = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_sweden_senior_singles"
            ).fetchall()
        }
        pl = rows["ttstat:7607:1"]
        assert pl["p1_ittf_id"] == "131165"
        assert (pl["games_won_p1"], pl["games_won_p2"]) == (3, 0)
        assert (pl["points_won_p1"], pl["points_won_p2"]) == (33, 20)
        assert pl["is_rating_eligible"] is True

        wo = rows["sbtf:50188"]
        assert wo["p1_ittf_id"] == "131165"
        assert wo["result_code"] == "WO"
        assert wo["is_default_result"] is True
        assert (wo["winner_side"], wo["defaulting_side"]) == (1, 2)
        assert wo["is_rating_eligible"] is False

        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                _render_dbt_sql(
                    "tests/assert_int_sweden_player_id_map_full_coverage.sql"
                )
            ).fetchall()
            == []
        )


def test_results_ittf_staging_identity_and_singles_sql_paths(
    test_settings: Settings,
) -> None:
    """Verify Bornan staging, priority-11 ITTF ID linking, defaults, and filters."""
    import json

    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('WO', 'walkover', true, false),
                ('INJ', 'injury', true, false),
                ('RET', 'retired', true, false),
                ('DSQ', 'disqualified', true, false),
                ('DNS', 'did_not_start', true, false),
                ('NO_SCORE', 'no_score', false, false);
            create temp table pg_temp.round_codes (
                raw_round_token text,
                round_code text,
                round_name text,
                round_stage text,
                round_order smallint
            );
            insert into pg_temp.round_codes values
                ('FNL-', 'F', 'Final', 'knockout', 90),
                ('SFNL', 'SF', 'Semifinal', 'knockout', 80),
                ('QFNL', 'QF', 'Quarterfinal', 'knockout', 70),
                ('GP##', 'GROUP', 'Group Stage', 'group', 20);
            create temp table pg_temp.results_ittf_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number smallint,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.src_results_ittf__event_targets (
                champ_code text,
                upstream_source text,
                wtt_event_id bigint,
                event_year integer,
                event_name text,
                competition_family text,
                location text,
                logo_country_code text,
                start_date date,
                end_date date,
                champ_dates jsonb,
                event_keys jsonb,
                is_active boolean,
                first_seen_at timestamptz,
                last_seen_at timestamptz
            );
            create temp table pg_temp.src_results_ittf__champs_raw (
                champ_code text,
                payload jsonb,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_results_ittf__day_matches_raw (
                champ_code text,
                match_date date,
                payload jsonb,
                fetched_at timestamptz
            );
            """
        )

        # WTT catalog: 105649 (M), 121558 (M), 133899 (M), and 204451 with
        # deliberate WTT gender mismatch ('F' vs Bornan 'M').
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '105649', 'MA Long', 'Long', 'Ma',
                    'M', '1988-10-20', 'CHN', 'CHN'
                ),
                (
                    '121558', 'HARIMOTO Tomokazu', 'Tomokazu', 'Harimoto',
                    'M', '2003-06-27', 'JPN', 'JPN'
                ),
                (
                    '133899', 'LIN Shidong', 'Shidong', 'Lin',
                    'M', '2005-04-18', 'CHN', 'CHN'
                ),
                (
                    '204451', 'LUWOOZA Imran', 'Imran', 'Luwooza',
                    'F', '2000-01-01', 'UGA', 'UGA'
                )
            """
        )

        conn.execute(
            """
            insert into pg_temp.src_results_ittf__event_targets values
                (
                    'TTE2994', 'results_ittf', 2994, 2024,
                    '27th ITTF-Asian Table Tennis Championships 2024',
                    'continental_championships', 'Astana, Kazakhstan', 'KAZ',
                    '2024-10-07', '2024-10-13',
                    '["2024-10-12", "2024-10-13"]'::jsonb,
                    '["M.SINGLES-----------", "M.TEAM--------------"]'::jsonb,
                    true, now(), now()
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.src_results_ittf__champs_raw values
                ('TTE2994', '{}'::jsonb, now())
            """
        )

        day1_payload = [
            # Rescheduled match: scheduled Day 1, finished Day 2 (dedup keeps Day 2).
            {
                "Key": "M.SINGLES-----------.FNL-.000100--",
                "Desc": "Men's Singles Final",
                "RTime": "18:00",
                "Status": 4,
                "IsTeam": False,
                "Home": {
                    "Reg": "121558",
                    "Org": "JPN",
                    "Desc": "HARIMOTO Tomokazu",
                    "Res": "",
                    "Win": False,
                    "Splits": [],
                },
                "Away": {
                    "Reg": "133899",
                    "Org": "CHN",
                    "Desc": "LIN Shidong",
                    "Res": "",
                    "Win": False,
                    "Splits": [],
                },
            },
            # Embedded Para event inside multi-sport event: must be excluded completely.
            {
                "Key": "M.SINGLES----MS1-5--.FNL-.000100--",
                "Desc": "Para MS1-5",
                "RTime": "10:00",
                "Status": 1,
                "IsTeam": False,
                "Home": {
                    "Reg": "24",
                    "Org": "FIJ",
                    "Desc": "PARA ONE",
                    "Res": "3",
                    "Win": True,
                    "Splits": [{"Res": "11"}, {"Res": "11"}, {"Res": "11"}],
                },
                "Away": {
                    "Reg": "25",
                    "Org": "PNG",
                    "Desc": "PARA TWO",
                    "Res": "0",
                    "Win": False,
                    "Splits": [{"Res": "5"}, {"Res": "6"}, {"Res": "4"}],
                },
            },
            # BYE row: must be excluded completely.
            {
                "Key": "M.SINGLES-----------.1732.000100--",
                "Desc": "Placement 17-32",
                "RTime": "11:00",
                "Status": 1,
                "IsTeam": False,
                "Home": {
                    "Reg": "105649",
                    "Org": "CHN",
                    "Desc": "MA Long",
                    "Res": "3",
                    "Win": True,
                    "Splits": [],
                },
                "Away": {
                    "Reg": "",
                    "Org": "",
                    "Desc": "BYE",
                    "Res": "",
                    "Win": False,
                    "Splits": [],
                },
            },
        ]
        day2_payload = [
            # Direct Bo7 Final with Splits + serve/receive Stats.
            {
                "Key": "M.SINGLES-----------.FNL-.000100--",
                "Desc": "Men's Singles Final",
                "RTime": "19:30",
                "Loc": "T1",
                "LocDesc": "Table 1",
                "Venue": "Beeline Arena",
                "Status": 1,
                "IsTeam": False,
                "HasStats": True,
                "Home": {
                    "Reg": "121558",
                    "Org": "JPN",
                    "Desc": "HARIMOTO Tomokazu",
                    "Res": "4",
                    "Win": True,
                    "Splits": [
                        {"Res": "11"},
                        {"Res": "11"},
                        {"Res": "9"},
                        {"Res": "11"},
                        {"Res": "12"},
                        {"Res": ""},
                        {"Res": ""},
                    ],
                    "Stats": {
                        "ST_PWOS": 26,
                        "ST_PLOS": 14,
                        "ST_PWOPS": 28,
                        "ST_PLOPS": 20,
                    },
                },
                "Away": {
                    "Reg": "133899",
                    "Org": "CHN",
                    "Desc": "LIN Shidong",
                    "Res": "1",
                    "Win": False,
                    "Splits": [
                        {"Res": "9"},
                        {"Res": "6"},
                        {"Res": "11"},
                        {"Res": "8"},
                        {"Res": "10"},
                        {"Res": ""},
                        {"Res": ""},
                    ],
                    "Stats": {
                        "ST_PWOS": 20,
                        "ST_PLOS": 28,
                        "ST_PWOPS": 14,
                        "ST_PLOPS": 26,
                    },
                },
            },
            # Direct singles walkover (4-WO) involving gender-mismatched ITTF ID 204451.
            {
                "Key": "M.SINGLES-----------.1732.000200--",
                "Desc": "Placement 17-32",
                "RTime": "12:00",
                "Status": 1,
                "IsTeam": False,
                "Home": {
                    "Reg": "105649",
                    "Org": "CHN",
                    "Desc": "MA Long",
                    "Res": "4",
                    "Win": True,
                    "Splits": [
                        {"Res": "0"},
                        {"Res": "0"},
                        {"Res": "0"},
                        {"Res": "0"},
                        {"Res": ""},
                        {"Res": ""},
                        {"Res": ""},
                    ],
                },
                "Away": {
                    "Reg": "204451",
                    "Org": "UGA",
                    "Desc": "LUWOOZA Imran",
                    "Res": "WO",
                    "Win": False,
                    "Splits": [
                        {"Res": "0"},
                        {"Res": "0"},
                        {"Res": "0"},
                        {"Res": "0"},
                        {"Res": ""},
                        {"Res": ""},
                        {"Res": ""},
                    ],
                },
            },
            # Team tie: 1 singles, 1 doubles, 1 INJ rubber, and 2 dead rubbers.
            {
                "Key": "M.TEAM--------------.QFNL.00010000",
                "Desc": "Men's Team QF",
                "RTime": "15:00",
                "Status": 1,
                "IsTeam": True,
                "Home": {
                    "Reg": "TMCHN",
                    "Org": "CHN",
                    "OrgDesc": "China",
                    "Res": "3",
                    "Win": True,
                },
                "Away": {
                    "Reg": "TMJPN",
                    "Org": "JPN",
                    "OrgDesc": "Japan",
                    "Res": "0",
                    "Win": False,
                },
                "SubMatches": [
                    {
                        "Desc": "Match 1",
                        "Home": {
                            "Reg": "105649",
                            "Org": "CHN",
                            "Desc": "MA Long",
                            "Res": "3",
                            "Win": True,
                            "Splits": [
                                {"Res": "11"},
                                {"Res": "11"},
                                {"Res": "11"},
                                {"Res": ""},
                                {"Res": ""},
                            ],
                        },
                        "Away": {
                            "Reg": "121558",
                            "Org": "JPN",
                            "Desc": "HARIMOTO Tomokazu",
                            "Res": "0",
                            "Win": False,
                            "Splits": [
                                {"Res": "8"},
                                {"Res": "9"},
                                {"Res": "7"},
                                {"Res": ""},
                                {"Res": ""},
                            ],
                        },
                    },
                    {
                        "Desc": "Match 2 Doubles",
                        "Home": {
                            "Reg": "D100",
                            "Org": "CHN",
                            "Desc": "MA / LIN",
                            "Res": "3",
                            "Win": True,
                            "Members": [
                                {"Reg": "105649", "Desc": "MA Long"},
                                {"Reg": "133899", "Desc": "LIN Shidong"},
                            ],
                            "Splits": [
                                {"Res": "11"},
                                {"Res": "11"},
                                {"Res": "11"},
                                {"Res": ""},
                                {"Res": ""},
                            ],
                        },
                        "Away": {
                            "Reg": "D200",
                            "Org": "JPN",
                            "Desc": "HARIMOTO / X",
                            "Res": "0",
                            "Win": False,
                            "Members": [
                                {"Reg": "121558", "Desc": "HARIMOTO Tomokazu"},
                                {"Reg": "204451", "Desc": "LUWOOZA Imran"},
                            ],
                            "Splits": [
                                {"Res": "5"},
                                {"Res": "6"},
                                {"Res": "7"},
                                {"Res": ""},
                                {"Res": ""},
                            ],
                        },
                    },
                    {
                        "Desc": "Match 3",
                        "Home": {
                            "Reg": "133899",
                            "Org": "CHN",
                            "Desc": "LIN Shidong",
                            "Res": "3",
                            "Win": True,
                            "Splits": [{"Res": "11"}, {"Res": "5"}],
                        },
                        "Away": {
                            "Reg": "121558",
                            "Org": "JPN",
                            "Desc": "HARIMOTO Tomokazu",
                            "Res": "INJ",
                            "Win": False,
                            "Splits": [{"Res": "7"}, {"Res": "2"}],
                        },
                    },
                    # Dead rubber 4 (named lineup, unplayed).
                    {
                        "Desc": "Match 4",
                        "Home": {
                            "Reg": "105649",
                            "Org": "CHN",
                            "Desc": "MA Long",
                            "Res": "",
                            "Win": False,
                            "Splits": [],
                        },
                        "Away": {
                            "Reg": "121558",
                            "Org": "JPN",
                            "Desc": "HARIMOTO Tomokazu",
                            "Res": "",
                            "Win": False,
                            "Splits": [],
                        },
                    },
                    # Dead rubber 5 (empty).
                    {
                        "Desc": "Match 5",
                        "Home": {
                            "Reg": "",
                            "Org": "",
                            "Desc": "",
                            "Res": "",
                            "Win": False,
                            "Splits": [],
                        },
                        "Away": {
                            "Reg": "",
                            "Org": "",
                            "Desc": "",
                            "Res": "",
                            "Win": False,
                            "Splits": [],
                        },
                    },
                ],
            },
            # First-to-8-games (fixed_3_games) team tie (3 Split slots per rubber).
            {
                "Key": "M.TEAM--------------.SFNL.00010000",
                "Desc": "Men's Team SF",
                "RTime": "18:00",
                "Status": 1,
                "IsTeam": True,
                "Home": {
                    "Reg": "TMCHN",
                    "Org": "CHN",
                    "OrgDesc": "China",
                    "Res": "4",
                    "Win": True,
                },
                "Away": {
                    "Reg": "TMJPN",
                    "Org": "JPN",
                    "OrgDesc": "Japan",
                    "Res": "0",
                    "Win": False,
                },
                "SubMatches": [
                    {
                        "Desc": "Match 1",
                        "Home": {
                            "Reg": "105649",
                            "Org": "CHN",
                            "Desc": "MA Long",
                            "Res": "2",
                            "Win": False,
                            "Splits": [
                                {"Res": "11"},
                                {"Res": "9"},
                                {"Res": "11"},
                            ],
                        },
                        "Away": {
                            "Reg": "121558",
                            "Org": "JPN",
                            "Desc": "HARIMOTO Tomokazu",
                            "Res": "1",
                            "Win": False,
                            "Splits": [
                                {"Res": "6"},
                                {"Res": "11"},
                                {"Res": "8"},
                            ],
                        },
                    },
                    {
                        "Desc": "Match 2",
                        "Home": {
                            "Reg": "133899",
                            "Org": "CHN",
                            "Desc": "LIN Shidong",
                            "Res": "1",
                            "Win": False,
                            "Splits": [
                                {"Res": "11"},
                                {"Res": ""},
                                {"Res": ""},
                            ],
                        },
                        "Away": {
                            "Reg": "121558",
                            "Org": "JPN",
                            "Desc": "HARIMOTO Tomokazu",
                            "Res": "0",
                            "Win": False,
                            "Splits": [
                                {"Res": "7"},
                                {"Res": ""},
                                {"Res": ""},
                            ],
                        },
                    },
                ],
            },
        ]

        conn.execute(
            """
            insert into pg_temp.src_results_ittf__day_matches_raw values
                ('TTE2994', '2024-10-12', %s::jsonb, now() - interval '1 day'),
                ('TTE2994', '2024-10-13', %s::jsonb, now())
            """,
            (json.dumps(day1_payload), json.dumps(day2_payload)),
        )

        # Render and materialize full staging + intermediate pipeline in pg_temp.
        for model_name, rel_path in [
            (
                "stg_results_ittf__events",
                "models/staging/results_ittf/stg_results_ittf__events.sql",
            ),
            (
                "stg_results_ittf__ties",
                "models/staging/results_ittf/stg_results_ittf__ties.sql",
            ),
            (
                "stg_results_ittf__rubbers",
                "models/staging/results_ittf/stg_results_ittf__rubbers.sql",
            ),
            (
                "stg_results_ittf__games",
                "models/staging/results_ittf/stg_results_ittf__games.sql",
            ),
            (
                "stg_results_ittf__players",
                "models/staging/results_ittf/stg_results_ittf__players.sql",
            ),
            (
                "int_results_ittf_player_id_map",
                "models/intermediate/results_ittf/int_results_ittf_player_id_map.sql",
            ),
            (
                "int_results_ittf_players",
                "models/intermediate/results_ittf/int_results_ittf_players.sql",
            ),
        ]:
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            sql = _render_dbt_sql(rel_path)
            conn.execute(f"create temp table pg_temp.{model_name} as {sql}")

        # Event location/continent parsing.
        ev = conn.execute("select * from pg_temp.stg_results_ittf__events").fetchone()
        assert ev is not None
        assert (ev["city"], ev["country"], ev["continent_code"]) == (
            "Astana",
            "Kazakhstan",
            "asia",
        )

        # Para and BYE excluded; extra round token 1732 mapped to PLACEMENT.
        rubbers = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.stg_results_ittf__rubbers"
            ).fetchall()
        }
        assert (
            len(rubbers) == 7
        )  # Final, 1732 WO, Team QF R1-R3, Team SF fixed_3_games R1-R2
        assert "TTE2994:M.SINGLES----MS1-5--.FNL-.000100--" not in rubbers
        assert "TTE2994:M.SINGLES-----------.1732.000100--" not in rubbers
        assert "TTE2994:M.TEAM--------------.QFNL.00010000:4" not in rubbers
        assert "TTE2994:M.TEAM--------------.QFNL.00010000:5" not in rubbers
        assert (
            rubbers["TTE2994:M.SINGLES-----------.1732.000200--"]["round_code"]
            == "PLACEMENT"
        )
        assert (
            rubbers["TTE2994:M.SINGLES-----------.FNL-.000100--"]["has_point_stats"]
            is True
        )
        assert (
            rubbers["TTE2994:M.TEAM--------------.QFNL.00010000:2"]["discipline"]
            == "doubles"
        )

        # Identity: priority 11, direct ITTF IDs match; 204451 gender mismatch rejected.
        identity = _rebuild_identity(conn)
        assert identity[("results_ittf", "121558")]["source_priority"] == 11
        assert identity[("results_ittf", "121558")]["match_method"] == "ittf_id"
        assert identity[("results_ittf", "121558")]["ittf_id"] == "121558"
        assert identity[("results_ittf", "204451")]["ittf_id"] is None
        assert identity[("results_ittf", "204451")]["match_method"] == "source_only"

        # Rejected direct ITTF ID warning catches 204451 with wtt_gender_mismatch.
        rejected = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_player_identity_rejected_direct_wtt_ids.sql"
            )
        ).fetchall()
        assert len(rejected) == 1
        assert rejected[0]["source_system"] == "results_ittf"
        assert rejected[0]["direct_wtt_id"] == "204451"
        assert rejected[0]["rejection_reason"] == "wtt_gender_mismatch"

        # Intermediate games & senior singles.
        games_sql = _render_dbt_sql(
            "models/intermediate/results_ittf/int_results_ittf_senior_singles_games.sql"
        )
        singles_sql = _render_dbt_sql(
            "models/intermediate/results_ittf/int_results_ittf_senior_singles.sql"
        )
        conn.execute(
            "create temp table pg_temp.int_results_ittf_senior_singles_games as "
            + games_sql
        )
        conn.execute(
            "create temp table pg_temp.int_results_ittf_senior_singles as "
            + singles_sql
        )

        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_results_ittf_senior_singles"
            ).fetchall()
        }
        assert len(singles) == 6  # excludes doubles R2

        final = singles["TTE2994:M.SINGLES-----------.FNL-.000100--"]
        assert final["match_format"] == "best_of_7"
        assert (final["games_won_p1"], final["games_won_p2"]) == (4, 1)
        assert (final["points_won_p1"], final["points_won_p2"]) == (54, 44)
        assert final["is_rating_eligible"] is True

        wo = singles["TTE2994:M.SINGLES-----------.1732.000200--"]
        assert wo["result_code"] == "WO"
        assert wo["best_of"] == 7
        assert (wo["winner_side"], wo["defaulting_side"]) == (1, 2)
        assert wo["games_won_p1"] is None
        assert wo["is_rating_eligible"] is False

        team_r1 = singles["TTE2994:M.TEAM--------------.QFNL.00010000:1"]
        assert team_r1["is_team_rubber"] is True
        assert team_r1["match_format"] == "best_of_5"
        assert (team_r1["games_won_p1"], team_r1["games_won_p2"]) == (3, 0)
        assert team_r1["is_rating_eligible"] is True

        team_r3 = singles["TTE2994:M.TEAM--------------.QFNL.00010000:3"]
        assert team_r3["result_code"] == "INJ"
        assert (team_r3["winner_side"], team_r3["defaulting_side"]) == (1, 2)
        assert team_r3["games_won_p1"] is None
        assert team_r3["is_rating_eligible"] is False

        fixed3_full = singles["TTE2994:M.TEAM--------------.SFNL.00010000:1"]
        assert fixed3_full["match_format"] == "fixed_3_games"
        assert (fixed3_full["best_of"], fixed3_full["scheduled_games"]) == (None, 3)
        assert (fixed3_full["games_won_p1"], fixed3_full["games_won_p2"]) == (2, 1)
        assert fixed3_full["is_single_game_fixed_3_match"] is False
        assert fixed3_full["is_rating_eligible"] is True

        fixed3_trunc = singles["TTE2994:M.TEAM--------------.SFNL.00010000:2"]
        assert fixed3_trunc["match_format"] == "fixed_3_games"
        assert (fixed3_trunc["games_won_p1"], fixed3_trunc["games_won_p2"]) == (1, 0)
        assert fixed3_trunc["is_single_game_fixed_3_match"] is True
        assert fixed3_trunc["is_rating_eligible"] is False

        # All dbt singular assertions pass cleanly.
        for test_path in [
            "tests/assert_int_player_overrides_valid.sql",
            "tests/assert_int_player_identity_conflicts.sql",
            "tests/assert_int_results_ittf_player_id_map_full_coverage.sql",
            "tests/assert_stg_results_ittf_games_reconcile_rubbers.sql",
            "tests/warn_stg_results_ittf_events_inverted_dates.sql",
            "tests/warn_stg_results_ittf_events_unmapped_continent.sql",
            "tests/warn_stg_results_ittf_ties_unmapped_round_token.sql",
            "tests/warn_stg_results_ittf_players_mixed_gender.sql",
        ]:
            assert conn.execute(_render_dbt_sql(test_path)).fetchall() == [], test_path


def test_utt_staging_intermediate_and_priority_12_identity(
    test_settings: Settings,
) -> None:
    """Verify UTT staging, intermediate, truncated clinchers, and priority 12."""
    import json

    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean,
                description text
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true, 'Played match'),
                ('DRAW', 'draw', false, true, 'Draw'),
                ('WO', 'walkover', true, false, 'Walkover'),
                ('RET', 'retired', true, false, 'Retired'),
                ('INJ', 'injured', true, false, 'Injured'),
                ('DSQ', 'disqualified', true, false, 'Disqualified'),
                ('DNS', 'did_not_start', true, false, 'Did not start'),
                ('NO_SCORE', 'no_score', false, false, 'No score');
            create temp table pg_temp.review_dismissals (
                check_name text,
                source_system text,
                item_key text,
                note text
            );
            create temp table pg_temp.utt_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number smallint,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.src_utt__season_targets (
                season_number smallint,
                season_document_id text,
                season_api_id integer,
                published_at timestamptz,
                is_active_upstream boolean,
                is_current_season boolean,
                raw_season jsonb,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_utt__fixtures_raw (
                season_number smallint,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_utt__matches_raw (
                tie_slug text,
                season_number smallint,
                schedule_team1_score smallint,
                schedule_team2_score smallint,
                schedule_event_status text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            """
        )

        # Higher-priority results_ittf player (priority 11) + WTT profile to test
        # priority-12 anchor ordering for UTT.
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '119532', 'GNANASEKARAN Sathiyan', 'Sathiyan', 'Gnanasekaran',
                    'M', '1993-01-08', 'IND', 'IND'
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.int_results_ittf_players values
                (%s, %s, 'Harmeet Desai', 'M', null, 'IND')
            """,
            ("ri-harmeet", _sk(conn, "results_ittf", "ri-harmeet")),
        )
        conn.execute(
            "insert into pg_temp.stg_results_ittf__players values ('ri-harmeet', 'M')"
        )

        # Include S5 to prove staging filters strictly to season_number >= 6.
        conn.execute(
            """
            insert into pg_temp.src_utt__season_targets values
                (
                    5, 'doc-s5', 5, '2024-08-01T00:00:00Z',
                    false, false, '{}'::jsonb, now(), now()
                ),
                (
                    6, 'doc-s6', 6, '2025-05-01T00:00:00Z',
                    false, false, '{}'::jsonb, now(), now()
                ),
                (
                    7, 'doc-s7', 7, '2026-05-26T11:29:23Z',
                    true, true, '{}'::jsonb, now(), now()
                )
            """
        )

        s6_fixtures = {
            "data": {
                "fixturesAndResults": [
                    {
                        "fixtureTitle": "TIE 2 ",
                        "title": "Ahmedabad SG Pipers vs Dempo Goa Challengers",
                        "slug": "s6-tie-2-swapped",
                        "date": "2025-06-01T14:00:00.000Z",
                        "eventStatus": None,
                        "stadium": "EKA Arena: Ahmedabad ",
                        "place": None,
                        "team1": {"teamName": "Ahmedabad SG Pipers"},
                        "team2": {"teamName": "Dempo Goa Challengers"},
                        "team1Score": "5",
                        "team2Score": "10",
                    },
                    {
                        "fixtureTitle": "Semi Final 1",
                        "title": "SF1",
                        "slug": "s6-sf1",
                        "date": "2025-06-13T14:00:00.000Z",
                        "eventStatus": None,
                        "stadium": None,
                        "place": None,
                        "team1": {"teamName": "U Mumba TT"},
                        "team2": None,
                        "team1Score": "8",
                        "team2Score": "7",
                    },
                    {
                        "fixtureTitle": "TIE 22",
                        "title": "SF2 unlabeled",
                        "slug": "s6-tie-22-sf2",
                        "date": "2025-06-14T14:00:00.000Z",
                        "eventStatus": None,
                        "stadium": "EKA Arena: Ahmedabad ",
                        "place": None,
                        "team1": {"teamName": "Dempo Goa Challengers"},
                        "team2": None,
                        "team1Score": "8",
                        "team2Score": "7",
                    },
                    {
                        "fixtureTitle": "TIE 23 - FInals",
                        "title": "Finals - U Mumba TT vs U Mumba TT ",
                        "slug": "s6-final",
                        "date": "2025-06-15T14:00:00.000Z",
                        "eventStatus": None,
                        "stadium": "EKA Arena",
                        "place": "Ahmedabad ",
                        "team1": {"teamName": "U Mumba TT"},
                        "team2": None,
                        "team1Score": "8",
                        "team2Score": "4",
                    },
                ]
            }
        }
        s7_fixtures = {
            "data": {
                "fixturesAndResults": [
                    {
                        "fixtureTitle": "League",
                        "title": "*Dempo Goa Challengers vs U Mumba TT",
                        "slug": "s7-tie-4",
                        "date": "2026-07-12T14:00:00.000Z",
                        "eventStatus": "Completed",
                        "stadium": "Dr Shyama Prasad Mukherjee Indoor Stadium, Goa",
                        "place": None,
                        "team1": {"teamName": "Dabang Delhi T.T.C."},
                        "team2": {"teamName": "Kolkata ThunderBlades"},
                        "team1Score": "9",
                        "team2Score": "6",
                    },
                    {
                        "fixtureTitle": "Semi-Finals",
                        "title": "SF1",
                        "slug": "s7-sf1",
                        "date": "2026-07-24T14:00:00.000Z",
                        "eventStatus": "Completed",
                        "stadium": "Dr Shyama Prasad Mukherjee Indoor Stadium, Goa",
                        "place": None,
                        "team1": {"teamName": "Dempo Goa Challengers"},
                        "team2": {"teamName": "Dabang Delhi T.T.C."},
                        "team1Score": "8",
                        "team2Score": "2",
                    },
                    {
                        "fixtureTitle": "Final",
                        "title": "Final",
                        "slug": "s7-final",
                        "date": "2026-07-26T14:00:00.000Z",
                        "eventStatus": "Completed",
                        "stadium": "Dr Shyama Prasad Mukherjee Indoor Stadium, Goa",
                        "place": None,
                        "team1": {"teamName": "Dempo Goa Challengers"},
                        "team2": {"teamName": "U Mumba TT"},
                        "team1Score": "7",
                        "team2Score": "8",
                    },
                ]
            }
        }

        conn.execute(
            """
            insert into pg_temp.src_utt__fixtures_raw values
                (6, %s::jsonb, 'sha-s6', 4, now()),
                (7, %s::jsonb, 'sha-s7', 3, now())
            """,
            (json.dumps(s6_fixtures), json.dumps(s7_fixtures)),
        )

        # S6 TIE 2: header 5-10 vs rubbers 10-5 (Goa side 1, Ahmedabad side 2),
        # M2 has wrong player_gender='Male' on a woman, M3 has an XD-only player,
        # M4 has blank stated scores ""-"" and whitespace game scores "10 "/" 10".
        s6_tie2_mc = {
            "data": {
                "season": "6",
                "fixture_title": "Ahmedabad SG Pipers vs Dempo Goa Challengers",
                "title": "Ahmedabad SG Pipers vs Dempo Goa Challengers",
                "slug": "s6-tie-2-swapped",
                "tie_id": "",
                "event_status": "",
                "stadium": "EKA Arena: Ahmedabad ",
                "place": "",
                "date": "2025-06-01T14:00:00.000Z",
                "team1": {"team_name": "Ahmedabad SG Pipers", "score": "5"},
                "team2": {"team_name": "Dempo Goa Challengers", "score": "10"},
                "matches": [
                    {
                        "id": "r1",
                        "matchTitle": "Match 1",
                        "team_1_score": "3",
                        "team_2_score": "0",
                        "team_1_players": [
                            {
                                "player_id": "p_harmeet",
                                "player_name": "Harmeet Desai ",
                                "player_gender": "",
                            }
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p_ricardo",
                                "player_name": "Ricardo Walther ",
                                "player_gender": "",
                            }
                        ],
                        "games": [
                            {
                                "id": "g1",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                            {
                                "id": "g2",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "8",
                            },
                            {
                                "id": "g3",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "9",
                            },
                        ],
                    },
                    {
                        "id": "r2",
                        "matchTitle": "Match 2",
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "team_1_players": [
                            {
                                "player_id": "p_nithya",
                                "player_name": "Nithyashree Mani",
                                "player_gender": "Male",
                            }
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p_ayhika",
                                "player_name": "Ayhika Mukherjee",
                                "player_gender": "",
                            }
                        ],
                        "games": [
                            {
                                "id": "g4",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "6",
                            },
                            {
                                "id": "g5",
                                "title": "Game 2",
                                "team_1_Game_Score": "9",
                                "team_2_Game_Score": "11",
                            },
                            {
                                "id": "g6",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": " 10",
                            },
                        ],
                    },
                    {
                        "id": "r3",
                        "matchTitle": "Match 3",
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "team_1_players": [
                            {
                                "player_id": "p_harmeet",
                                "player_name": "Harmeet Desai",
                                "player_gender": "",
                            },
                            {
                                "player_id": "p_xd_only",
                                "player_name": "XD Only Player",
                                "player_gender": "",
                            },
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p_ricardo",
                                "player_name": "Ricardo Walther",
                                "player_gender": "",
                            },
                            {
                                "player_id": "p_ayhika",
                                "player_name": "Ayhika Mukherjee",
                                "player_gender": "",
                            },
                        ],
                        "games": [
                            {
                                "id": "g7",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "10 ",
                            },
                            {
                                "id": "g8",
                                "title": "Game 2",
                                "team_1_Game_Score": "8",
                                "team_2_Game_Score": "11",
                            },
                            {
                                "id": "g9",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "9",
                            },
                        ],
                    },
                    {
                        "id": "r4",
                        "matchTitle": "Match 4",
                        "team_1_score": "",
                        "team_2_score": "",
                        "team_1_players": [
                            {
                                "player_id": "p_sathiyan",
                                "player_name": "Sathiyan Gnanasekaran",
                                "player_gender": "",
                            }
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p_ricardo",
                                "player_name": "Ricardo Walther ",
                                "player_gender": "",
                            }
                        ],
                        "games": [
                            {
                                "id": "g10",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "8",
                            },
                            {
                                "id": "g11",
                                "title": "Game 2",
                                "team_1_Game_Score": "9",
                                "team_2_Game_Score": "11",
                            },
                            {
                                "id": "g12",
                                "title": "Game 3",
                                "team_1_Game_Score": "9",
                                "team_2_Game_Score": "11",
                            },
                        ],
                    },
                    {
                        "id": "r5",
                        "matchTitle": "Match 5",
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "team_1_players": [
                            {
                                "player_id": "p_nithya",
                                "player_name": "Nithyashree Mani",
                                "player_gender": "Male",
                            }
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p_ayhika",
                                "player_name": "Ayhika Mukherjee",
                                "player_gender": "",
                            }
                        ],
                        "games": [
                            {
                                "id": "g13",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                            {
                                "id": "g14",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "5",
                            },
                            {
                                "id": "g15",
                                "title": "Game 3",
                                "team_1_Game_Score": "8",
                                "team_2_Game_Score": "11",
                            },
                        ],
                    },
                ],
            },
            "poll": False,
        }

        # S6 Final with 'TBD' away team.
        s6_final_mc = {
            "data": {
                "season": "6",
                "fixture_title": "Finals - U Mumba TT vs U Mumba TT ",
                "title": "Finals - U Mumba TT vs U Mumba TT ",
                "slug": "s6-final",
                "tie_id": "",
                "event_status": "",
                "stadium": "EKA Arena",
                "place": "Ahmedabad ",
                "date": "2025-06-15T14:00:00.000Z",
                "team1": {"team_name": "U Mumba TT", "score": "8"},
                "team2": {"team_name": "TBD", "score": "4"},
                "matches": [
                    {
                        "id": "rf1",
                        "matchTitle": "Match 1",
                        "team_1_score": "3",
                        "team_2_score": "0",
                        "team_1_players": [
                            {
                                "player_id": "p_sathiyan",
                                "player_name": "Sathiyan Gnanasekaran",
                            }
                        ],
                        "team_2_players": [
                            {"player_id": "p_harmeet", "player_name": "Harmeet Desai"}
                        ],
                        "games": [
                            {
                                "id": "gf1",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "5",
                            },
                            {
                                "id": "gf2",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "6",
                            },
                            {
                                "id": "gf3",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                        ],
                    },
                    {
                        "id": "rf2",
                        "matchTitle": "Match 2",
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "team_1_players": [
                            {"player_id": "p_ayhika", "player_name": "Ayhika Mukherjee"}
                        ],
                        "team_2_players": [
                            {"player_id": "p_nithya", "player_name": "Nithyashree Mani"}
                        ],
                        "games": [
                            {
                                "id": "gf4",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "8",
                            },
                            {
                                "id": "gf5",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "9",
                            },
                            {
                                "id": "gf6",
                                "title": "Game 3",
                                "team_1_Game_Score": "6",
                                "team_2_Game_Score": "11",
                            },
                        ],
                    },
                    {
                        "id": "rf3",
                        "matchTitle": "Match 3",
                        "team_1_score": "1",
                        "team_2_score": "2",
                        "team_1_players": [
                            {
                                "player_id": "p_sathiyan",
                                "player_name": "Sathiyan Gnanasekaran",
                            },
                            {
                                "player_id": "p_ayhika",
                                "player_name": "Ayhika Mukherjee",
                            },
                        ],
                        "team_2_players": [
                            {"player_id": "p_harmeet", "player_name": "Harmeet Desai"},
                            {
                                "player_id": "p_nithya",
                                "player_name": "Nithyashree Mani",
                            },
                        ],
                        "games": [
                            {
                                "id": "gf7",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "9",
                            },
                            {
                                "id": "gf8",
                                "title": "Game 2",
                                "team_1_Game_Score": "7",
                                "team_2_Game_Score": "11",
                            },
                            {
                                "id": "gf9",
                                "title": "Game 3",
                                "team_1_Game_Score": "8",
                                "team_2_Game_Score": "11",
                            },
                        ],
                    },
                    {
                        "id": "rf4",
                        "matchTitle": "Match 4",
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "team_1_players": [
                            {"player_id": "p_ricardo", "player_name": "Ricardo Walther"}
                        ],
                        "team_2_players": [
                            {"player_id": "p_harmeet", "player_name": "Harmeet Desai"}
                        ],
                        "games": [
                            {
                                "id": "gf10",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "9",
                            },
                            {
                                "id": "gf11",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "8",
                            },
                            {
                                "id": "gf12",
                                "title": "Game 3",
                                "team_1_Game_Score": "9",
                                "team_2_Game_Score": "11",
                            },
                        ],
                    },
                ],
            },
            "poll": False,
        }

        # S7 TIE 4: M1 missing team_2_players; S7 SF1: M4 truncated 2-0 + M5 unplayed.
        s7_tie4_mc = {
            "data": {
                "season": "7",
                "fixture_title": "*Dabang Delhi T.T.C. vs Kolkata ThunderBlades",
                "title": "*Dabang Delhi T.T.C. vs Kolkata ThunderBlades",
                "slug": "s7-tie-4",
                "tie_id": "660000000000000000000001",
                "event_status": "Completed",
                "stadium": "Dr Shyama Prasad Mukherjee Indoor Stadium, Goa",
                "place": "",
                "date": "2026-07-12T14:00:00.000Z",
                "team1": {"team_name": "Dabang Delhi T.T.C.", "score": "2"},
                "team2": {"team_name": "Kolkata ThunderBlades", "score": "1"},
                "matches": [
                    {
                        "id": "s7t4m1",
                        "matchTitle": "Match 1",
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "team_1_players": [
                            {
                                "player_id": "p_sathiyan",
                                "player_name": "Sathiyan Gnanasekaran",
                            }
                        ],
                        "team_2_players": [],
                        "games": [
                            {
                                "id": "s7g1",
                                "title": "Game 1",
                                "team_1_Game_Score": "6",
                                "team_2_Game_Score": "11",
                            },
                            {
                                "id": "s7g2",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                            {
                                "id": "s7g3",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "4",
                            },
                        ],
                    }
                ],
            },
            "poll": False,
        }
        s7_sf1_mc = {
            "data": {
                "season": "7",
                "fixture_title": "Dempo Goa Challengers vs Dabang Delhi T.T.C.",
                "title": "Dempo Goa Challengers vs Dabang Delhi T.T.C.",
                "slug": "s7-sf1",
                "tie_id": "660000000000000000000002",
                "event_status": "Completed",
                "stadium": "Dr Shyama Prasad Mukherjee Indoor Stadium, Goa",
                "place": "",
                "date": "2026-07-24T14:00:00.000Z",
                "team1": {"team_name": "Dempo Goa Challengers", "score": "8"},
                "team2": {"team_name": "Dabang Delhi T.T.C.", "score": "2"},
                "matches": [
                    {
                        "id": "sf1m1",
                        "matchTitle": "Match 1",
                        "team_1_score": "3",
                        "team_2_score": "0",
                        "team_1_players": [
                            {"player_id": "p_harmeet", "player_name": "Harmeet Desai"}
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p_sathiyan",
                                "player_name": "Sathiyan Gnanasekaran",
                            }
                        ],
                        "games": [
                            {
                                "id": "sfg1",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                            {
                                "id": "sfg2",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "8",
                            },
                            {
                                "id": "sfg3",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "6",
                            },
                        ],
                    },
                    {
                        "id": "sf1m2",
                        "matchTitle": "Match 2",
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "team_1_players": [
                            {"player_id": "p_nithya", "player_name": "Nithyashree Mani"}
                        ],
                        "team_2_players": [
                            {"player_id": "p_ayhika", "player_name": "Ayhika Mukherjee"}
                        ],
                        "games": [
                            {
                                "id": "sfg4",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "9",
                            },
                            {
                                "id": "sfg5",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                            {
                                "id": "sfg6",
                                "title": "Game 3",
                                "team_1_Game_Score": "8",
                                "team_2_Game_Score": "11",
                            },
                        ],
                    },
                    {
                        "id": "sf1m3",
                        "matchTitle": "Match 3",
                        "team_1_score": "1",
                        "team_2_score": "1",
                        "team_1_players": [
                            {"player_id": "p_harmeet", "player_name": "Harmeet Desai"},
                            {
                                "player_id": "p_nithya",
                                "player_name": "Nithyashree Mani",
                            },
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p_sathiyan",
                                "player_name": "Sathiyan Gnanasekaran",
                            },
                            {
                                "player_id": "p_ayhika",
                                "player_name": "Ayhika Mukherjee",
                            },
                        ],
                        "games": [
                            {
                                "id": "sfg7",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "9",
                            },
                            {
                                "id": "sfg8",
                                "title": "Game 2",
                                "team_1_Game_Score": "10",
                                "team_2_Game_Score": "11",
                            },
                            {
                                "id": "sfg9",
                                "title": "Game 3",
                                "team_1_Game_Score": "0",
                                "team_2_Game_Score": "0",
                            },
                        ],
                    },
                    {
                        "id": "sf1m4",
                        "matchTitle": "Match 4",
                        "team_1_score": "2",
                        "team_2_score": "0",
                        "team_1_players": [
                            {"player_id": "p_ricardo", "player_name": "Ricardo Walther"}
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p_sathiyan",
                                "player_name": "Sathiyan Gnanasekaran",
                            }
                        ],
                        "games": [
                            {
                                "id": "sfg10",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                            {
                                "id": "sfg11",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "5",
                            },
                            {
                                "id": "sfg12",
                                "title": "Game 3",
                                "team_1_Game_Score": "",
                                "team_2_Game_Score": "",
                            },
                        ],
                    },
                    {
                        "id": "sf1m5",
                        "matchTitle": "Match 5",
                        "team_1_score": "0",
                        "team_2_score": "0",
                        "team_1_players": [
                            {"player_id": "p_nithya", "player_name": "Nithyashree Mani"}
                        ],
                        "team_2_players": [
                            {"player_id": "p_ayhika", "player_name": "Ayhika Mukherjee"}
                        ],
                        "games": [],
                    },
                ],
            },
            "poll": False,
        }

        conn.execute(
            """
            insert into pg_temp.src_utt__matches_raw values
                ('s6-tie-2-swapped', 6, 5, 10, null, %s::jsonb, 'm1', 5, now()),
                ('s6-final', 6, 8, 4, null, %s::jsonb, 'm2', 4, now()),
                ('s7-tie-4', 7, 9, 6, 'Completed', %s::jsonb, 'm3', 1, now()),
                ('s7-sf1', 7, 8, 2, 'Completed', %s::jsonb, 'm4', 5, now())
            """,
            (
                json.dumps(s6_tie2_mc),
                json.dumps(s6_final_mc),
                json.dumps(s7_tie4_mc),
                json.dumps(s7_sf1_mc),
            ),
        )

        # Link UTT Harmeet (priority 12) -> results_ittf Harmeet (priority 11),
        # and UTT Sathiyan -> WTT 119532.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                (
                    'utt', 'p_harmeet', null,
                    'results_ittf', 'ri-harmeet', 'priority 12->11'
                ),
                ('utt', 'p_sathiyan', '119532', null, null, 'WTT link')
            """
        )

        for model_name, rel_path in [
            ("stg_utt__events", "models/staging/utt/stg_utt__events.sql"),
            ("stg_utt__ties", "models/staging/utt/stg_utt__ties.sql"),
            ("stg_utt__rubbers", "models/staging/utt/stg_utt__rubbers.sql"),
            ("stg_utt__games", "models/staging/utt/stg_utt__games.sql"),
            ("stg_utt__players", "models/staging/utt/stg_utt__players.sql"),
            (
                "int_utt_player_id_map",
                "models/intermediate/utt/int_utt_player_id_map.sql",
            ),
            ("int_utt_players", "models/intermediate/utt/int_utt_players.sql"),
        ]:
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            sql = _render_dbt_sql(rel_path)
            conn.execute(f"create temp table pg_temp.{model_name} as {sql}")

        # Events: S5 skipped, S6 city = Ahmedabad, S7 city = Goa.
        events = {
            r["season_number"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_utt__events").fetchall()
        }
        assert set(events.keys()) == {6, 7}
        assert events[6]["source_event_id"] == "season-6"
        assert events[6]["event_name"] == "UTT Season 6"
        assert events[6]["city"] == "Ahmedabad"
        assert events[7]["city"] == "Goa"

        # Ties: S6 TIE 2 swapped to rubber frame; TBD -> NULL; TIE 22 -> SF; Final -> F.
        ties = {
            r["tie_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_utt__ties").fetchall()
        }
        t2 = ties["s6-tie-2-swapped"]
        assert t2["is_header_swapped"] is True
        assert (t2["home_team_name"], t2["away_team_name"]) == (
            "Dempo Goa Challengers",
            "Ahmedabad SG Pipers",
        )
        assert (t2["home_team_score"], t2["away_team_score"]) == (10, 5)
        assert t2["winner_side"] == "Home"
        assert t2["round_code"] == "LEAGUE"
        assert ties["s6-tie-22-sf2"]["round_code"] == "SF"
        assert ties["s6-final"]["round_code"] == "F"
        assert ties["s6-final"]["away_team_name"] is None
        assert (
            ties["s7-tie-4"]["tie_title"]
            == "Dabang Delhi T.T.C. vs Kolkata ThunderBlades"
        )

        # Players: singles-only (p_xd_only omitted); wrong upstream 'Male' ignored.
        players = {
            r["player_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_utt__players").fetchall()
        }
        assert "p_xd_only" not in players
        assert players["p_nithya"]["gender"] == "F"
        assert players["p_ricardo"]["player_name"] == "Ricardo Walther"

        # Identity: priority 12, cross-league to results_ittf (11), WTT link works.
        identity = _rebuild_identity(conn)
        assert identity[("utt", "p_harmeet")]["source_priority"] == 12
        assert identity[("utt", "p_harmeet")]["match_method"] == "manual_cross_league"
        assert identity[("utt", "p_harmeet")]["anchor_source_system"] == "results_ittf"
        assert (
            identity[("utt", "p_harmeet")]["player_sk"]
            == identity[("results_ittf", "ri-harmeet")]["player_sk"]
        )
        assert identity[("utt", "p_sathiyan")]["ittf_id"] == "119532"

        # Intermediate games & senior singles.
        conn.execute(
            "create temp table pg_temp.int_utt_senior_singles_games as "
            + _render_dbt_sql(
                "models/intermediate/utt/int_utt_senior_singles_games.sql"
            )
        )
        conn.execute(
            "create temp table pg_temp.int_utt_senior_singles as "
            + _render_dbt_sql("models/intermediate/utt/int_utt_senior_singles.sql")
        )
        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_utt_senior_singles"
            ).fetchall()
        }
        # Missing-player S7 TIE 4 M1 and unplayed S7 SF1 M5 stay out of singles fact.
        assert "s7-tie-4:1" not in singles
        assert "s7-sf1:5" not in singles
        # S6 TIE 2 M4 blank stated score derived cleanly as 1-2 from games[].
        assert (
            singles["s6-tie-2-swapped:4"]["games_won_p1"],
            singles["s6-tie-2-swapped:4"]["games_won_p2"],
        ) == (1, 2)
        assert singles["s6-tie-2-swapped:4"]["is_rating_eligible"] is True
        # S7 SF1 M4 2-0 truncated playoff rubber marked ineligible.
        assert singles["s7-sf1:4"]["is_truncated_fixed_3_match"] is True
        assert singles["s7-sf1:4"]["is_rating_eligible"] is False

        # All UTT dbt singular assertions & warnings pass cleanly.
        for test_path in [
            "tests/assert_int_player_overrides_valid.sql",
            "tests/assert_int_player_identity_conflicts.sql",
            "tests/assert_int_utt_player_id_map_full_coverage.sql",
            "tests/assert_stg_utt_games_reconcile_rubbers.sql",
            "tests/assert_stg_utt_rubbers_slot_discipline_invariant.sql",
            "tests/assert_stg_utt_players_no_mixed_gender.sql",
            "tests/warn_stg_utt_games_non_standard_scores.sql",
            "tests/warn_stg_utt_ties_unmapped_round_token.sql",
        ]:
            assert conn.execute(_render_dbt_sql(test_path)).fetchall() == [], test_path

        # Reverse direction (results_ittf priority 11 -> utt priority 12) must fail.
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('results_ittf', 'ri-harmeet', null, 'utt', 'p_harmeet', 'bad dir')
            """
        )
        bad_dir = {
            (r["source_system"], r["source_id"], r["violation"])
            for r in conn.execute(
                _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
            ).fetchall()
        }
        assert ("results_ittf", "ri-harmeet", "invalid_anchor_direction") in bad_dir


def test_utt_live_league_malformed_games_and_unmapped_rounds(
    test_settings: Settings,
) -> None:
    """Verify UTT regressions: live League at 8-1, malformed scores, Quarter-Final."""
    import json

    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean,
                description text
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true, 'Played match'),
                ('DRAW', 'draw', false, true, 'Draw'),
                ('WO', 'walkover', true, false, 'Walkover');
            create temp table pg_temp.review_dismissals (
                check_name text,
                source_system text,
                item_key text,
                note text
            );
            create temp table pg_temp.utt_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number smallint,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.src_utt__season_targets (
                season_number smallint,
                season_document_id text,
                season_api_id integer,
                published_at timestamptz,
                is_active_upstream boolean,
                is_current_season boolean,
                raw_season jsonb,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_utt__fixtures_raw (
                season_number smallint,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_utt__matches_raw (
                tie_slug text,
                season_number smallint,
                schedule_team1_score smallint,
                schedule_team2_score smallint,
                schedule_event_status text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            """
        )

        # S9 has NULL published_at and no fixtures to verify event_year fallback.
        conn.execute(
            """
            insert into pg_temp.src_utt__season_targets values
                (
                    8, 'doc-s8', 8, '2027-05-01T00:00:00Z',
                    true, false, '{}'::jsonb, now(), now()
                ),
                (
                    9, 'doc-s9', 9, null,
                    false, true, '{}'::jsonb, '2028-03-01T00:00:00Z', now()
                )
            """
        )

        s8_fixtures = {
            "data": {
                "fixturesAndResults": [
                    {
                        "fixtureTitle": "League",
                        "title": "*Team A vs Team B",
                        "slug": "s8-live-league",
                        "date": "2027-06-01T14:00:00.000Z",
                        "eventStatus": "",
                        "stadium": "EKA Arena: Ahmedabad",
                        "place": None,
                        "team1": {"teamName": "Team A"},
                        "team2": {"teamName": "Team B"},
                        "team1Score": "8",
                        "team2Score": "1",
                    },
                    {
                        "fixtureTitle": "League",
                        "title": "Team A vs Team B",
                        "slug": "s8-malformed",
                        "date": "2027-06-02T14:00:00.000Z",
                        "eventStatus": "Completed",
                        "stadium": "EKA Arena: Ahmedabad",
                        "place": None,
                        "team1": {"teamName": "Team A"},
                        "team2": {"teamName": "Team B"},
                        "team1Score": "2",
                        "team2Score": "0",
                    },
                    {
                        "fixtureTitle": "Quarter-Final",
                        "title": "Team A vs Team B",
                        "slug": "s8-qf-unmapped",
                        "date": "2027-06-10T14:00:00.000Z",
                        "eventStatus": "",
                        "stadium": "EKA Arena: Ahmedabad",
                        "place": None,
                        "team1": {"teamName": "Team A"},
                        "team2": {"teamName": "Team B"},
                        "team1Score": "0",
                        "team2Score": "0",
                    },
                ]
            }
        }
        conn.execute(
            """
            insert into pg_temp.src_utt__fixtures_raw values
                (8, %s::jsonb, 'sha-s8', 3, now())
            """,
            (json.dumps(s8_fixtures),),
        )

        # Live League tie at 8-1 across 3 played rubbers with blank event_status.
        live_mc = {
            "data": {
                "season": "8",
                "title": "*Team A vs Team B",
                "slug": "s8-live-league",
                "event_status": "",
                "date": "2027-06-01T14:00:00.000Z",
                "team1": {"team_name": "Team A", "score": "8"},
                "team2": {"team_name": "Team B", "score": "1"},
                "matches": [
                    {
                        "id": "lm1",
                        "matchTitle": "Match 1",
                        "team_1_score": "3",
                        "team_2_score": "0",
                        "team_1_players": [{"player_id": "pa1", "player_name": "A1"}],
                        "team_2_players": [{"player_id": "pb1", "player_name": "B1"}],
                        "games": [
                            {
                                "id": "lg1",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "5",
                            },
                            {
                                "id": "lg2",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "6",
                            },
                            {
                                "id": "lg3",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                        ],
                    },
                    {
                        "id": "lm2",
                        "matchTitle": "Match 2",
                        "team_1_score": "3",
                        "team_2_score": "0",
                        "team_1_players": [{"player_id": "pa2", "player_name": "A2"}],
                        "team_2_players": [{"player_id": "pb2", "player_name": "B2"}],
                        "games": [
                            {
                                "id": "lg4",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "5",
                            },
                            {
                                "id": "lg5",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "6",
                            },
                            {
                                "id": "lg6",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                        ],
                    },
                    {
                        "id": "lm3",
                        "matchTitle": "Match 3",
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "team_1_players": [
                            {"player_id": "pa1", "player_name": "A1"},
                            {"player_id": "pa2", "player_name": "A2"},
                        ],
                        "team_2_players": [
                            {"player_id": "pb1", "player_name": "B1"},
                            {"player_id": "pb2", "player_name": "B2"},
                        ],
                        "games": [
                            {
                                "id": "lg7",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "8",
                            },
                            {
                                "id": "lg8",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "8",
                            },
                            {
                                "id": "lg9",
                                "title": "Game 3",
                                "team_1_Game_Score": "8",
                                "team_2_Game_Score": "11",
                            },
                        ],
                    },
                ],
            }
        }
        # Finished League tie with malformed Game 3 score token ('abc' vs '9').
        malformed_mc = {
            "data": {
                "season": "8",
                "title": "Team A vs Team B",
                "slug": "s8-malformed",
                "event_status": "Completed",
                "date": "2027-06-02T14:00:00.000Z",
                "team1": {"team_name": "Team A", "score": "2"},
                "team2": {"team_name": "Team B", "score": "0"},
                "matches": [
                    {
                        "id": "mm1",
                        "matchTitle": "Match 1",
                        "team_1_score": "2",
                        "team_2_score": "0",
                        "team_1_players": [{"player_id": "pa1", "player_name": "A1"}],
                        "team_2_players": [{"player_id": "pb1", "player_name": "B1"}],
                        "games": [
                            {
                                "id": "mg1",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "5",
                            },
                            {
                                "id": "mg2",
                                "title": "Game 2",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "7",
                            },
                            {
                                "id": "mg3",
                                "title": "Game 3",
                                "team_1_Game_Score": "abc",
                                "team_2_Game_Score": "9",
                            },
                        ],
                    }
                ],
            }
        }
        conn.execute(
            """
            insert into pg_temp.src_utt__matches_raw values
                ('s8-live-league', 8, 8, 1, '', %s::jsonb, 'lm', 3, now()),
                ('s8-malformed', 8, 2, 0, 'Completed', %s::jsonb, 'mm', 1, now())
            """,
            (json.dumps(live_mc), json.dumps(malformed_mc)),
        )

        def _build_all() -> None:
            for model_name, rel_path in [
                ("stg_utt__events", "models/staging/utt/stg_utt__events.sql"),
                ("stg_utt__ties", "models/staging/utt/stg_utt__ties.sql"),
                ("stg_utt__rubbers", "models/staging/utt/stg_utt__rubbers.sql"),
                ("stg_utt__games", "models/staging/utt/stg_utt__games.sql"),
                ("stg_utt__players", "models/staging/utt/stg_utt__players.sql"),
                (
                    "int_utt_player_id_map",
                    "models/intermediate/utt/int_utt_player_id_map.sql",
                ),
                ("int_utt_players", "models/intermediate/utt/int_utt_players.sql"),
            ]:
                conn.execute(f"drop table if exists pg_temp.{model_name}")
                conn.execute(
                    f"create temp table pg_temp.{model_name} as "
                    + _render_dbt_sql(rel_path)
                )
            _rebuild_identity(conn)
            for model_name, rel_path in [
                (
                    "int_utt_senior_singles_games",
                    "models/intermediate/utt/int_utt_senior_singles_games.sql",
                ),
                (
                    "int_utt_senior_singles",
                    "models/intermediate/utt/int_utt_senior_singles.sql",
                ),
            ]:
                conn.execute(f"drop table if exists pg_temp.{model_name}")
                conn.execute(
                    f"create temp table pg_temp.{model_name} as "
                    + _render_dbt_sql(rel_path)
                )

        _build_all()

        # S9 with NULL published_at falls back to discovered_at year (2028).
        ev9 = conn.execute(
            "select event_year from pg_temp.stg_utt__events where season_number = 9"
        ).fetchone()
        assert ev9 is not None
        assert ev9["event_year"] == 2028

        # Live League tie at 8-1 stays Live, leading '*' stripped from tie_title.
        ties = {
            r["tie_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_utt__ties").fetchall()
        }
        assert ties["s8-live-league"]["tie_state"] == "Live"
        assert ties["s8-live-league"]["tie_title"] == "Team A vs Team B"

        # Quarter-Final is NOT mapped to F and surfaces in unmapped round warning.
        assert ties["s8-qf-unmapped"]["round_code"] != "F"
        assert ties["s8-qf-unmapped"]["is_unmapped_round_token"] is True
        unmapped = conn.execute(
            _render_dbt_sql("tests/warn_stg_utt_ties_unmapped_round_token.sql")
        ).fetchall()
        assert [r["raw_round_token"] for r in unmapped] == ["Quarter-Final"]

        # Live League rubbers stay out of int_utt_senior_singles; malformed rubber
        # flags has_score_anomaly = True and is_rating_eligible = False.
        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_utt_senior_singles"
            ).fetchall()
        }
        assert "s8-live-league:1" not in singles
        assert singles["s8-malformed:1"]["has_score_anomaly"] is True
        assert singles["s8-malformed:1"]["is_rating_eligible"] is False

        # Override with leading 0-0 gives contiguous game_number [1, 2] and clears flag.
        conn.execute(
            """
            insert into pg_temp.utt_match_score_overrides values
                (
                    's8-malformed:1', 's8-malformed', 1,
                    '2-0', '0-0,11-5,11-7', 'PLAYED', 'fix malformed g3'
                )
            """
        )
        _build_all()
        fixed_row = conn.execute(
            "select has_score_anomaly from pg_temp.int_utt_senior_singles "
            "where rubber_id = 's8-malformed:1'"
        ).fetchone()
        assert fixed_row is not None
        assert fixed_row["has_score_anomaly"] is False
        game_nums = [
            r["game_number"]
            for r in conn.execute(
                "select game_number from pg_temp.int_utt_senior_singles_games "
                "where rubber_id = 's8-malformed:1' order by game_number"
            ).fetchall()
        ]
        assert game_nums == [1, 2]


def test_ukraine_staging_intermediate_and_priority_13_identity(
    test_settings: Settings,
) -> None:
    """Exercise Ukraine staging, Tier B singles, Cyrillic fallback, and priority 13."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('WO', 'walkover', true, false),
                ('RET', 'retired', true, false),
                ('INJ', 'injury', true, false),
                ('DSQ', 'disqualified', true, false);
            create temp table pg_temp.review_dismissals (
                check_name text,
                source_system text,
                item_key text,
                status text
            );
            create temp table pg_temp.player_profile_overrides (
                ittf_id text,
                source_system text,
                source_player_id text,
                dob date,
                hand text,
                grip text,
                style text,
                country_code text
            );
            create temp table pg_temp.round_codes (
                round_code text,
                round_stage text,
                round_order integer
            );
            insert into pg_temp.round_codes values
                ('F', 'Final', 100),
                ('SF', 'Semifinal', 90);
            create temp table pg_temp.ukraine_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number integer,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.src_ukraine__tournament_targets (
                tournament_slug text,
                is_active boolean,
                exclusion_reason text
            );
            create temp table pg_temp.src_ukraine__tournaments_raw (
                tournament_slug text,
                tournament_id text,
                series_slug text,
                payload jsonb,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_ukraine__players_raw (
                player_id text,
                player_slug text,
                payload jsonb,
                received_count integer,
                fetched_at timestamptz
            );
            """
        )

        # WTT player catalog + UTT priority-12 player for cross-league hierarchy test
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                ('135966', 'Nazar TRETIAK', 'Nazar', 'TRETIAK', 'M',
                 date '2004-05-01', 'UKR', 'UKR'),
                ('202032', 'Oleh REHOTUN', 'Oleh', 'REHOTUN', 'M',
                 date '2006-01-01', 'UKR', 'UKR'),
                ('299999', 'Wrong Gender', 'Wrong', 'Gender', 'F',
                 date '2000-01-01', 'UKR', 'UKR');
            insert into pg_temp.int_utt_players values
                ('p_utt_bridge', 120001, 'Bridge Man', 'M', 'IND', null, 'Goa');
            insert into pg_temp.stg_utt__players values ('p_utt_bridge', 'M');
            """
        )

        # Paired 2026 Championships tournaments -> 1 unified event.
        # Exercises Kyiv date shift, Olympic Final detection, cloned skip,
        # 0-0 drop, -1 walkover (is_rating_eligible=false), Cyrillic slug
        # Latinization, direct/youth ITTF IDs, and match.time fallback.
        indiv_payload = {
            "id": "T-IND-2026",
            "slug": "men-championship-2026",
            "name": "Championship 2026",
            "start": "2026-03-09T22:00:00Z",
            "end": "2026-03-14T22:00:00Z",
            "place": {"city": "Lviv", "name": "Lviv Arena"},
            "series": {
                "slug": "men-championship",
                "name": "Men Championship",
                "isAgeRestricted": False,
            },
            "competitors": [
                {
                    "id": "C-1",
                    "position": 1,
                    "player": {
                        "id": "UA-P1",
                        "slug": "tretiak-nazar-2004",
                        "name": "Tretiak Nazar",
                        "lastName": "Tretiak",
                        "year": 2004,
                        "city": "Rohatyn",
                    },
                },
                {
                    "id": "C-2",
                    "position": 2,
                    "player": {
                        "id": "UA-P2",
                        "slug": "cherevko-roman-1990",
                        "name": "Черевко Роман",
                        "lastName": "Черевко",
                        "year": 1990,
                        "city": "Kyiv",
                    },
                },
                {
                    "id": "C-3",
                    "position": 3,
                    "player": {
                        "id": "UA-P3",
                        "slug": "rehotun-oleh-2006",
                        "name": "Rehotun Oleh",
                        "lastName": "Rehotun",
                        "year": 2006,
                        "city": "Druzhkivka",
                    },
                },
            ],
            "stages": [
                {
                    "id": "S-1",
                    "name": "Final Stage",
                    "draws": [
                        {
                            "id": "D-1",
                            "name": "Main Bracket",
                            "type": "olympic",
                            "competitorIds": ["C-1", "C-2", "C-3", "C-4"],
                            "matches": [
                                # 4-draw: stride=2 -> idx 0,1 = SF; idx 2 = F.
                                {
                                    "id": "M-SF1",
                                    "index": 0,
                                    "competitorAId": "C-1",
                                    "competitorXId": "C-3",
                                    "pointsA": 4,
                                    "pointsX": 2,
                                    "time": "2026-03-13T10:00:00Z",
                                    "isCloned": False,
                                    "games": [
                                        {
                                            "playerAId": "UA-P1",
                                            "playerXId": "UA-P3",
                                            "pointsA": 4,
                                            "pointsX": 2,
                                        }
                                    ],
                                },
                                # Walkover SF2 -> kept with is_rating_eligible = false
                                {
                                    "id": "M-SF2",
                                    "index": 1,
                                    "competitorAId": "C-2",
                                    "competitorXId": "C-3",
                                    "pointsA": 4,
                                    "pointsX": -1,
                                    "time": None,
                                    "isCloned": False,
                                    "games": [
                                        {
                                            "playerAId": "UA-P2",
                                            "playerXId": "UA-P3",
                                            "pointsA": 4,
                                            "pointsX": -1,
                                        }
                                    ],
                                },
                                # Olympic Final (index=2 for 4-draw)
                                {
                                    "id": "M-FIN",
                                    "index": 2,
                                    "competitorAId": "C-1",
                                    "competitorXId": "C-2",
                                    "pointsA": 4,
                                    "pointsX": 1,
                                    "time": "2026-03-14T14:00:00Z",
                                    "isCloned": False,
                                    "games": [
                                        {
                                            "playerAId": "UA-P1",
                                            "playerXId": "UA-P2",
                                            "pointsA": 4,
                                            "pointsX": 1,
                                        }
                                    ],
                                },
                                # Cloned duplicate -> must be dropped
                                {
                                    "id": "M-CLONE",
                                    "index": 3,
                                    "competitorAId": "C-1",
                                    "competitorXId": "C-2",
                                    "pointsA": 4,
                                    "pointsX": 1,
                                    "isCloned": True,
                                    "games": [
                                        {
                                            "playerAId": "UA-P1",
                                            "playerXId": "UA-P2",
                                            "pointsA": 4,
                                            "pointsX": 1,
                                        }
                                    ],
                                },
                                # Unplayed 0-0 -> must be dropped
                                {
                                    "id": "M-UNPLAYED",
                                    "index": 4,
                                    "competitorAId": "C-2",
                                    "competitorXId": "C-3",
                                    "pointsA": 0,
                                    "pointsX": 0,
                                    "isCloned": False,
                                    "games": [
                                        {
                                            "playerAId": "UA-P2",
                                            "playerXId": "UA-P3",
                                            "pointsA": 0,
                                            "pointsX": 0,
                                        }
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ],
        }

        team_payload = {
            "id": "T-TEAM-2026",
            "slug": "men-teams-championship-2026",
            "name": "Men Teams Championship 2026",
            "start": "2026-03-10T22:00:00Z",
            "end": "2026-03-12T22:00:00Z",
            "place": {"city": "Lviv", "name": "Lviv Arena"},
            "series": {
                "slug": "men-teams-championship",
                "name": "Men Teams Championship",
                "isAgeRestricted": False,
            },
            "competitors": [
                {
                    "id": "TC-1",
                    "position": 1,
                    "team": {"id": "TM-1", "name": "Team Lviv"},
                    "players": [
                        {
                            "id": "UA-P1",
                            "slug": "tretiak-nazar-2004",
                            "name": "Tretiak Nazar",
                            "lastName": "Tretiak",
                            "year": 2004,
                        }
                    ],
                },
                {
                    "id": "TC-2",
                    "position": 2,
                    "team": {"id": "TM-2", "name": "Team Kyiv"},
                    "players": [
                        {
                            "id": "UA-P2",
                            "slug": "cherevko-roman-1990",
                            "name": "Черевко Роман",
                            "lastName": "Черевко",
                            "year": 1990,
                        }
                    ],
                },
            ],
            "stages": [
                {
                    "id": "TS-1",
                    "name": "Final Stage",
                    "draws": [
                        {
                            "id": "TD-1",
                            "name": "Team Final",
                            "type": "olympic",
                            "competitorIds": ["TC-1", "TC-2"],
                            "matches": [
                                {
                                    "id": "TIE-1",
                                    "index": 0,
                                    "competitorAId": "TC-1",
                                    "competitorXId": "TC-2",
                                    "pointsA": 3,
                                    "pointsX": 0,
                                    "time": "2026-03-11T10:00:00Z",
                                    "isCloned": False,
                                    "games": [
                                        {
                                            "playerAId": "UA-P1",
                                            "playerXId": "UA-P2",
                                            "pointsA": 3,
                                            "pointsX": 1,
                                        },
                                        # Null-player team forfeit -> quarantined
                                        # in dim_matches with is_self_match=False
                                        {
                                            "playerAId": "UA-P1",
                                            "playerXId": None,
                                            "pointsA": 3,
                                            "pointsX": -1,
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        }

        conn.execute(
            """
            insert into pg_temp.src_ukraine__tournament_targets values
                ('men-championship-2026', true, null),
                ('men-teams-championship-2026', true, null);
            """
        )
        conn.execute(
            """
            insert into pg_temp.src_ukraine__tournaments_raw values
                (
                    'men-championship-2026', 'T-IND-2026', 'men-championship',
                    %s::jsonb, 3, timestamptz '2026-03-20T00:00:00Z'
                ),
                (
                    'men-teams-championship-2026', 'T-TEAM-2026',
                    'men-teams-championship',
                    %s::jsonb, 2, timestamptz '2026-03-20T00:00:00Z'
                );
            """,
            (json.dumps(indiv_payload), json.dumps(team_payload)),
        )
        p1_ov = json.dumps(
            {
                "name": "Tretiak Nazar",
                "year": 2004,
                "ratings": [
                    {
                        "type": "ittf",
                        "key": (
                            "https://ranking.ittf.com/#/players/profile/135966/stats"
                        ),
                    }
                ],
            }
        )
        p2_ov = json.dumps({"name": "Черевко Роман", "year": 1990, "ratings": []})
        p3_ov = json.dumps(
            {
                "name": "Rehotun Oleh",
                "year": 2006,
                "ratings": [
                    {
                        "type": "ittf_youth",
                        "key": (
                            "https://worldtabletennis.com/"
                            "playerDescription?playerId=202032"
                        ),
                    }
                ],
            }
        )
        conn.execute(
            """
            insert into pg_temp.src_ukraine__players_raw values
                (
                    'UA-P1', 'tretiak-nazar-2004', %s::jsonb,
                    1, timestamptz '2026-03-20T00:00:00Z'
                ),
                (
                    'UA-P2', 'cherevko-roman-1990', %s::jsonb,
                    1, timestamptz '2026-03-20T00:00:00Z'
                ),
                (
                    'UA-P3', 'rehotun-oleh-2006', %s::jsonb,
                    1, timestamptz '2026-03-20T00:00:00Z'
                );
            """,
            (p1_ov, p2_ov, p3_ov),
        )

        # Cross-league override: ukraine (priority 13) -> utt (priority 12)
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('ukraine', 'UA-P2', null, 'utt', 'p_utt_bridge', 'cross-league test')
            """
        )

        for model_name, rel_path in (
            (
                "stg_ukraine__tournaments",
                "models/staging/ukraine/stg_ukraine__tournaments.sql",
            ),
            ("stg_ukraine__events", "models/staging/ukraine/stg_ukraine__events.sql"),
            ("stg_ukraine__ties", "models/staging/ukraine/stg_ukraine__ties.sql"),
            ("stg_ukraine__rubbers", "models/staging/ukraine/stg_ukraine__rubbers.sql"),
            ("stg_ukraine__players", "models/staging/ukraine/stg_ukraine__players.sql"),
            (
                "int_ukraine_player_id_map",
                "models/intermediate/ukraine/int_ukraine_player_id_map.sql",
            ),
            (
                "int_ukraine_players",
                "models/intermediate/ukraine/int_ukraine_players.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        events = conn.execute("select * from pg_temp.stg_ukraine__events").fetchall()
        assert len(events) == 1
        assert events[0]["event_name"] == "Ukrainian Championships 2026"
        assert events[0]["city"] == "Lviv"
        assert events[0]["start_date"] == date(2026, 3, 10)  # Kyiv midnight shift!

        ties = conn.execute("select * from pg_temp.stg_ukraine__ties").fetchall()
        assert len(ties) == 1
        assert ties[0]["tie_id"] == "TIE-1"
        assert ties[0]["winner_side"] == "Home"

        rubbers = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.stg_ukraine__rubbers"
            ).fetchall()
        }
        assert rubbers["TIE-1:2"]["away_player_1_id"] is None
        assert rubbers["TIE-1:2"]["is_self_match"] is False

        players = {
            r["player_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.stg_ukraine__players"
            ).fetchall()
        }
        assert players["UA-P1"]["player_name"] == "Nazar Tretiak"
        assert players["UA-P1"]["ittf_id"] == "135966"
        # Cyrillic name falls back to Latin slug in Given Family order!
        assert players["UA-P2"]["player_name"] == "Roman Cherevko"
        assert players["UA-P3"]["ittf_id"] == "202032"
        assert players["UA-P1"]["country_code"] is None

        identity = _rebuild_identity(conn)
        assert identity[("ukraine", "UA-P1")]["source_priority"] == 13
        assert identity[("ukraine", "UA-P1")]["match_method"] == "ittf_id"
        assert identity[("ukraine", "UA-P1")]["ittf_id"] == "135966"
        assert identity[("ukraine", "UA-P3")]["match_method"] == "ittf_id"
        assert identity[("ukraine", "UA-P3")]["ittf_id"] == "202032"
        assert identity[("ukraine", "UA-P2")]["match_method"] == "manual_cross_league"
        assert identity[("ukraine", "UA-P2")]["anchor_source_system"] == "utt"
        assert (
            identity[("ukraine", "UA-P2")]["player_sk"]
            == identity[("utt", "p_utt_bridge")]["player_sk"]
        )

        conn.execute(
            "create temp table pg_temp.int_ukraine_senior_singles as "
            + _render_dbt_sql(
                "models/intermediate/ukraine/int_ukraine_senior_singles.sql"
            )
        )
        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_ukraine_senior_singles"
            ).fetchall()
        }
        # M-CLONE and M-UNPLAYED dropped; TIE-1:2 (null away player) quarantined
        # out of singles facts; M-SF1, M-SF2 (WO), M-FIN, TIE-1:1 kept
        assert set(singles) == {"M-SF1", "M-SF2", "M-FIN", "TIE-1:1"}
        assert singles["M-FIN"]["round_code"] == "F"
        assert singles["M-FIN"]["best_of"] == 7
        assert singles["M-FIN"]["games_won_p1"] == 4
        assert singles["M-FIN"]["games_won_p2"] == 1
        assert singles["M-FIN"]["winner_side"] == 1
        assert singles["M-FIN"]["has_score_anomaly"] is False
        assert singles["M-FIN"]["is_rating_eligible"] is True
        assert singles["M-FIN"]["points_won_p1"] is None
        assert singles["M-FIN"]["points_won_p2"] is None
        assert singles["TIE-1:1"]["is_team_rubber"] is True
        assert singles["TIE-1:1"]["best_of"] == 5
        assert singles["TIE-1:1"]["games_won_p1"] == 3
        assert singles["TIE-1:1"]["games_won_p2"] == 1
        assert singles["M-SF2"]["result_type"] == "walkover"
        assert singles["M-SF2"]["is_rating_eligible"] is False
        assert singles["M-SF2"]["match_date_local"] == date(2026, 3, 10)

        for mart_name, mart_path in (
            ("ukraine__dim_events", "models/marts/ukraine/ukraine__dim_events.sql"),
            ("ukraine__dim_players", "models/marts/ukraine/ukraine__dim_players.sql"),
            ("ukraine__dim_matches", "models/marts/ukraine/ukraine__dim_matches.sql"),
            (
                "ukraine__fct_senior_singles_matches",
                "models/marts/ukraine/ukraine__fct_senior_singles_matches.sql",
            ),
        ):
            conn.execute(
                f"create temp table pg_temp.{mart_name} as {_render_dbt_sql(mart_path)}"
            )

        for test_sql in (
            "tests/assert_int_ukraine_player_id_map_full_coverage.sql",
            "tests/assert_stg_ukraine_players_no_mixed_gender.sql",
            "tests/assert_stg_ukraine_ties_player_team_alignment.sql",
            "tests/assert_ukraine_single_singles_final_per_event.sql",
            "tests/warn_stg_ukraine_players_conflicting_ittf_ids.sql",
            "tests/warn_stg_ukraine_players_missing_overview.sql",
            "tests/warn_ukraine_mixed_round_formats.sql",
            "tests/assert_int_player_overrides_valid.sql",
        ):
            bad = conn.execute(_render_dbt_sql(test_sql)).fetchall()
            assert bad == [], f"{test_sql} returned unexpected rows: {bad}"

        # Reverse cross-league direction (utt priority 12 -> ukraine priority 13) fails!
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('utt', 'p_utt_bridge', null, 'ukraine', 'UA-P2', 'bad direction')
            """
        )
        violations = conn.execute(
            _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
        ).fetchall()
        assert len(violations) >= 1


def test_russia_staging_intermediate_marts_and_identity_sql(
    test_settings: Settings,
) -> None:
    """Exercise full Russia dbt SQL (PLNT + FNTR KO/Group + priority 14 identity)."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('DRAW', 'draw', false, true),
                ('WO', 'walkover', true, false),
                ('RET', 'retired', true, false),
                ('INJ', 'injury', true, false),
                ('DSQ', 'disqualified', true, false),
                ('DNS', 'did_not_start', true, false),
                ('NO_SCORE', 'no_score', false, false);
            create temp table pg_temp.review_dismissals (
                check_name text,
                source_system text,
                item_key text,
                status text
            );
            create temp table pg_temp.player_profile_overrides (
                ittf_id text,
                source_system text,
                source_player_id text,
                dob date,
                hand text,
                grip text,
                style text,
                country_code text
            );
            create temp table pg_temp.russia_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number integer,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.src_russia__plnt_targets (
                season_id integer,
                league_id integer,
                sex_id integer,
                season_name text,
                season_start_year integer,
                season_end_year integer,
                league_name text,
                sex_name text,
                is_current_season boolean,
                is_active boolean,
                exclusion_reason text,
                discovered_at timestamptz,
                updated_at timestamptz,
                raw_filter_meta jsonb
            );
            create temp table pg_temp.src_russia__plnt_results_raw (
                season_id integer,
                league_id integer,
                sex_id integer,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_russia__fntr_championships_raw (
                snapshot_key text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_russia__fntr_event_targets (
                championship_id integer,
                title text,
                short_title text,
                event_family text,
                arrival_date date,
                start_date date,
                finish_date date,
                city text,
                region text,
                is_active boolean,
                exclusion_reason text,
                discovered_at timestamptz,
                updated_at timestamptz,
                raw_catalog_item jsonb
            );
            create temp table pg_temp.src_russia__fntr_championship_details_raw (
                championship_id integer,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_russia__fntr_discipline_targets (
                championship_id integer,
                discipline_id integer,
                discipline_name text,
                discipline_kind text,
                has_group_stage boolean,
                final_stages jsonb,
                is_active boolean,
                exclusion_reason text,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_russia__fntr_participants_raw (
                championship_id integer,
                discipline_id integer,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_russia__fntr_schedules_raw (
                championship_id integer,
                discipline_id integer,
                stage_type text,
                stage_id integer,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_russia__fntr_game_pages_raw (
                game_id integer,
                championship_id integer,
                discipline_id integer,
                stage_id integer,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_russia__fntr_player_meetings_raw (
                player_id integer,
                year integer,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_russia__fntr_players_raw (
                player_id integer,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            """
        )

        # WTT players:
        #  - 118001 Vladimir Sidorenko (RUS, exact DOB) -> auto-matches Russia #9!
        #  - 121002 An Jaehyun (KOR, exact DOB) -> surfaced via warn-only 'dob'
        #    with same_country IS NULL for Russia #35151 ("Ан Чжэхён", region=NULL)!
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                ('118001', 'Vladimir SIDORENKO', 'Vladimir', 'SIDORENKO', 'M',
                 date '2002-04-07', 'RUS', 'RUS'),
                ('121002', 'AN Jaehyun', 'Jaehyun', 'AN', 'M',
                 date '1999-12-25', 'KOR', 'KOR');
            insert into pg_temp.int_ttbl_players values
                ('TTBL-KOR', 1001, 'Jae-Hyun An', 'M', date '1999-12-25', 'KOR', null);
            insert into pg_temp.stg_ttbl__players values ('TTBL-KOR');
            insert into pg_temp.int_ukraine_players values (
                'UA-BRIDGE', 130001, 'Bridge Player', 'M', 1995,
                null, null, null, null, false
            );
            insert into pg_temp.stg_ukraine__players values ('UA-BRIDGE', 'M');
            """
        )

        # PLNT targets: 2025-2026 Premier Men (active) + empty array season (active)
        conn.execute(
            """
            insert into pg_temp.src_russia__plnt_targets values
                (34, 1, 1, '2025-2026', 2025, 2026, 'Премьер-лига', 'Мужской',
                 true, true, null, now(), now(), '{}'::jsonb),
                (35, 1, 1, '2026-2027', 2026, 2027, 'Премьер-лига', 'Мужской',
                 true, true, null, now(), now(), '{}'::jsonb);
            """
        )

        plnt_s34 = {
            "results": {
                "2 октября": [
                    {
                        "id": 5001,
                        "count_wins_a": "3",
                        "count_wins_b": "1",
                        "tour": "1 тур",
                        "team_a": {"id": 10, "name": "Факел-Газпром"},
                        "team_b": {"id": 20, "name": "УГМК"},
                        "games": [
                            # Played 5-setter with 11-10 SD and 7-6 Game 5!
                            {
                                "id": 90001,
                                "number": 1,
                                "player_a_status_id": 1,
                                "player_b_status_id": 1,
                                "count_wins_a": "3",
                                "count_wins_b": "2",
                                "winner_id": 9,
                                "player_a": {
                                    "id": 9,
                                    "name": "Сидоренко Владимир",
                                    "birth_date": "2002-04-07",
                                },
                                "player_b": {
                                    "id": 35151,
                                    "name": "Ан Чжэхён",
                                    "birth_date": "1999-12-25",
                                },
                                "sets": [
                                    {"number": 1, "points_a": 11, "points_b": 10},
                                    {"number": 2, "points_a": 9, "points_b": 11},
                                    {"number": 3, "points_a": 11, "points_b": 8},
                                    {"number": 4, "points_a": 10, "points_b": 11},
                                    {"number": 5, "points_a": 7, "points_b": 6},
                                ],
                            },
                            # Retirement (status_id = 2) -> RET, defaulting_side = 1
                            {
                                "id": 90002,
                                "number": 2,
                                "player_a_status_id": 2,
                                "player_b_status_id": 1,
                                "count_wins_a": "0",
                                "count_wins_b": "3",
                                "winner_id": 15,
                                "player_a": {
                                    "id": 35151,
                                    "name": "Ан Чжэхён",
                                    "birth_date": "1999-12-25",
                                },
                                "player_b": {
                                    "id": 15,
                                    "name": "Щербаков Саъди",
                                    "birth_date": "1998-05-05",
                                },
                                "sets": [
                                    {"number": 1, "points_a": 8, "points_b": 11},
                                    {"number": 2, "points_a": 0, "points_b": 11},
                                    {"number": 3, "points_a": 0, "points_b": 11},
                                ],
                            },
                            # Null-player forfeit (status_id = 4) -> quarantined,
                            # and forfeit-only player 99901 must not enter players
                            {
                                "id": 90003,
                                "number": 3,
                                "player_a_status_id": 1,
                                "player_b_status_id": 4,
                                "count_wins_a": "\u0412",
                                "count_wins_b": "\u041f",
                                "winner_id": 99901,
                                "player_a": {
                                    "id": 99901,
                                    "name": "Форфейт Тест",
                                    "birth_date": "2000-01-01",
                                },
                                "player_b": None,
                                "sets": [],
                            },
                            # Malformed null set point (11-null) -> anomaly
                            {
                                "id": 90004,
                                "number": 4,
                                "player_a_status_id": 1,
                                "player_b_status_id": 1,
                                "count_wins_a": "3",
                                "count_wins_b": "0",
                                "winner_id": 9,
                                "player_a": {
                                    "id": 9,
                                    "name": "Сидоренко Владимир",
                                    "birth_date": "2002-04-07",
                                },
                                "player_b": {
                                    "id": 15,
                                    "name": "Щербаков Саъди",
                                    "birth_date": "1998-05-05",
                                },
                                "sets": [
                                    {"number": 1, "points_a": 11, "points_b": 8},
                                    {"number": 2, "points_a": 11, "points_b": None},
                                    {"number": 3, "points_a": 11, "points_b": 7},
                                ],
                            },
                            # Unplayed rubber -> excluded completely
                            {
                                "id": 90005,
                                "number": 5,
                                "player_a_status_id": 1,
                                "player_b_status_id": 1,
                                "count_wins_a": "0",
                                "count_wins_b": "0",
                                "winner_id": None,
                                "player_a": {
                                    "id": 9,
                                    "name": "Сидоренко Владимир",
                                    "birth_date": "2002-04-07",
                                },
                                "player_b": {
                                    "id": 35151,
                                    "name": "Ан Чжэхён",
                                    "birth_date": "1999-12-25",
                                },
                                "sets": None,
                            },
                        ],
                    }
                ],
                "17 февраля": [
                    # Whole-team double-walkover tie (games=[], wo/wo)
                    {
                        "id": 7251,
                        "count_wins_a": "wo",
                        "count_wins_b": "wo",
                        "tour": "3 тур",
                        "team_a": {"id": 10, "name": "Факел-Газпром"},
                        "team_b": {"id": 20, "name": "УГМК"},
                        "games": [],
                    }
                ],
            }
        }
        conn.execute(
            """
            insert into pg_temp.src_russia__plnt_results_raw values
                (34, 1, 1, %s::jsonb, repeat('a', 64), 2, now()),
                (35, 1, 1, '{"results": []}'::jsonb, repeat('b', 64), 0, now());
            """,
            (json.dumps(plnt_s34),),
        )
        conn.execute(
            """
            insert into pg_temp.src_russia__fntr_championships_raw values
                (
                    'catalog',
                    %s::jsonb,
                    repeat('c', 64),
                    1,
                    now()
                );
            """,
            (
                json.dumps(
                    [
                        {
                            "id": 628,
                            "is_kc_champ": True,
                            "title": "Премьер-лига 1 тур 2025-2026 Мужской",
                            "start_date": "2025-10-01",
                            "finish_date": "2025-10-04",
                        }
                    ]
                ),
            ),
        )

        # FNTR Flagship: 2025 Russian Championships (id=738)
        # Includes Mens Singles (group + main KO + bronze with [] padding + consolation)
        # AND Mens Team (group + final) to test KO anti-join and roster lookup.
        conn.execute(
            """
            insert into pg_temp.src_russia__fntr_event_targets values
                (738, 'Чемпионат России 2025', 'Чемпионат России',
                 'russian_championships', date '2025-03-17', date '2025-03-17',
                 date '2025-03-23', 'Казань', 'Республика Татарстан',
                 true, null, now(), now(), '{}'::jsonb),
                (1847, 'Международный кубок Захарова 2027', 'Кубок Захарова',
                 'zakharov_cup', date '2027-11-08', date '2027-11-08',
                 date '2027-11-12', 'Москва', 'Москва',
                 true, null, now(), now(), '{}'::jsonb);
            insert into pg_temp.src_russia__fntr_championship_details_raw values (
                738,
                '{"id": 738, "title": "Чемпионат России 2025", '
                '"city": "Казань", "utc_diff": 3}'::jsonb,
                repeat('d', 64), 1, now()
            );
            insert into pg_temp.src_russia__fntr_discipline_targets values
                (738, 1064, 'Мужчины Одиночный', 'mens_singles', true,
                 '[{"stage_id": 1902}, {"stage_id": 1908}]'::jsonb,
                 true, null, now(), now()),
                (738, 1062, 'Мужчины Командный', 'mens_team', true,
                 '[{"stage_id": 1888}]'::jsonb,
                 true, null, now(), now());
            """
        )

        # Participants (singles + teams with Ё/ё name check)
        conn.execute(
            """
            insert into pg_temp.src_russia__fntr_participants_raw values
                (738, 1064, %s::jsonb, repeat('e', 64), 3, now()),
                (738, 1062, %s::jsonb, repeat('f', 64), 2, now());
            """,
            (
                json.dumps(
                    [
                        {
                            "id": 9,
                            "first_name": "Владимир",
                            "last_name": "Сидоренко",
                            "city": "СПб",
                            "score": "1800",
                        },
                        {
                            "id": 15,
                            "first_name": "Саъди",
                            "last_name": "Щербаков",
                            "city": "Москва",
                            "score": "1700",
                        },
                        {
                            "id": 22,
                            "first_name": "Пётр",
                            "last_name": "Ковалёв",
                            "city": "Казань",
                            "score": "1650",
                        },
                    ]
                ),
                json.dumps(
                    [
                        {
                            "id": 1755,
                            "name": "Санкт-Петербург",
                            "competitors": [
                                {
                                    "id": 9,
                                    "first_name": "Владимир",
                                    "last_name": "Сидоренко",
                                },
                            ],
                        },
                        {
                            "id": 1757,
                            "name": "Москва",
                            "competitors": [
                                {
                                    "id": 22,
                                    "first_name": "Пётр",
                                    "last_name": "Ковалёв",
                                },
                            ],
                        },
                    ]
                ),
            ),
        )

        # Schedules: final main+bronze (1902), consolation (1908), group singles (0),
        # final team (1888), group team (0).
        sched_1902 = [
            {
                "id": 1902,
                "name": "Финальный этап",
                "place_from": 1,
                "place_to": 32,
                "table": {
                    "sections": [
                        {
                            "rounds": [
                                {
                                    "games": [
                                        # Rematch of group match (18001 vs 18002)!
                                        {
                                            "id": 207984,
                                            "player_a_id": 18001,
                                            "player_b_id": 18002,
                                            "score_a": 4,
                                            "score_b": 1,
                                            "winner_id": 18001,
                                            "tour_skipped": False,
                                        }
                                    ]
                                }
                            ]
                        },
                        {
                            # Multi-round repechage section 2 -> PLACEMENT (not BRONZE)
                            "rounds": [
                                [],
                                {
                                    "games": [
                                        {
                                            "id": 207986,
                                            "player_a_id": 18002,
                                            "player_b_id": 18003,
                                            "score_a": 4,
                                            "score_b": 1,
                                            "winner_id": 18002,
                                            "tour_skipped": False,
                                        }
                                    ]
                                },
                                {
                                    "games": [],
                                },
                            ]
                        },
                        {
                            # Section 3 explicit Bronze match -> BRONZE (not PLACEMENT)
                            "rounds": [
                                [],
                                {
                                    "games": [
                                        {
                                            "id": 207985,
                                            "player_a_id": 18002,
                                            "player_b_id": 18003,
                                            "score_a": 4,
                                            "score_b": 2,
                                            "winner_id": 18002,
                                            "tour_skipped": False,
                                        }
                                    ]
                                },
                            ]
                        },
                    ]
                },
            }
        ]
        sched_1908 = [
            {
                "id": 1908,
                "name": "Утешительный финал",
                "place_from": 33,
                "place_to": 48,
                "table": {
                    "sections": [
                        {
                            "rounds": [
                                {
                                    "games": [
                                        {
                                            "id": 207990,
                                            "player_a_id": 18002,
                                            "player_b_id": 18003,
                                            "score_a": 3,
                                            "score_b": 0,
                                            "winner_id": 18002,
                                            "tour_skipped": False,
                                        }
                                    ]
                                }
                            ]
                        }
                    ]
                },
            }
        ]
        sched_grp_singles = [
            {
                "id": 1,
                "groups": [
                    {
                        "order": 1,
                        "table": [
                            {
                                "id": 18001,
                                "name": "Владимир",
                                "surname": "Сидоренко",
                                "city": "СПб",
                                "ratio": "1800",
                                "games": [
                                    {
                                        "id": 57996,
                                        "date": "2025-03-18",
                                        "table": "Table 1",
                                        "player_a": 18001,
                                        "player_b": 18002,
                                        "first_points": 3,
                                        "second_points": 1,
                                        "game_has_absence": False,
                                        "competitor_absence": None,
                                    },
                                    {
                                        # Cyrillic WO with game_has_absence=False
                                        "id": 57997,
                                        "date": "2025-03-18",
                                        "table": "Table 2",
                                        "player_a": 18001,
                                        "player_b": 18003,
                                        "first_points": "\u0412",
                                        "second_points": "\u041f",
                                        "game_has_absence": False,
                                        "competitor_absence": False,
                                    },
                                ],
                            },
                            {
                                "id": 18002,
                                "name": "Саъди",
                                "surname": "Щербаков",
                                "city": "Москва",
                                "ratio": "1700",
                                "games": [
                                    {
                                        "id": 57996,
                                        "date": "2025-03-18",
                                        "table": "Table 1",
                                        "player_a": 18001,
                                        "player_b": 18002,
                                        "first_points": 1,
                                        "second_points": 3,
                                        "game_has_absence": False,
                                        "competitor_absence": None,
                                    }
                                ],
                            },
                            {
                                "id": 18003,
                                "name": "Пётр",
                                "surname": "Ковалёв",
                                "city": "Казань",
                                "ratio": "1650",
                                "games": [
                                    {
                                        "id": 57997,
                                        "date": "2025-03-18",
                                        "table": "Table 2",
                                        "player_a": 18001,
                                        "player_b": 18003,
                                        "first_points": "\u041f",
                                        "second_points": "\u0412",
                                        "game_has_absence": False,
                                        "competitor_absence": False,
                                    }
                                ],
                            },
                        ],
                    }
                ],
            }
        ]
        sched_grp_team = [
            {
                "id": 1,
                "groups": [
                    {
                        "order": 1,
                        "table": [
                            {
                                "id": 1755,
                                "series": [
                                    {
                                        "id": 8801,
                                        "date": "2025-03-17",
                                        "team_a": 1755,
                                        "team_b": 1757,
                                        "first_points": 3,
                                        "second_points": 0,
                                        "games": [
                                            {
                                                "id": 134829,
                                                "points_a": "3    ",
                                                "points_b": "1    ",
                                            },
                                            {
                                                "id": 134830,
                                                "points_a": "\u0412    ",
                                                "points_b": "\u041f    ",
                                            },
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
        sched_1888 = [
            {
                "id": 1888,
                "name": "Финальный этап",
                "place_from": 1,
                "place_to": 8,
                "table": {
                    "sections": [
                        {
                            "rounds": [
                                {
                                    "series": [
                                        {
                                            # Whole-team WO tie -> keep in ties,
                                            # skip synthetic rubber in final_games
                                            "id": 9910,
                                            "team_a_id": 1755,
                                            "team_b_id": 1757,
                                            "score_a": "\u041f",
                                            "score_b": "\u0412",
                                            "tour_skipped": False,
                                            "games": [
                                                {
                                                    "id": 209999,
                                                    "score_a": "\u041f",
                                                    "score_b": "\u0412",
                                                }
                                            ],
                                        }
                                    ]
                                }
                            ]
                        }
                    ]
                },
            }
        ]
        conn.execute(
            """
            insert into pg_temp.src_russia__fntr_schedules_raw values
                (738, 1064, 'final', 1902, %s::jsonb, repeat('1', 64), 2, now()),
                (738, 1064, 'final', 1908, %s::jsonb, repeat('2', 64), 1, now()),
                (738, 1064, 'group', 0, %s::jsonb, repeat('3', 64), 1, now()),
                (738, 1062, 'group', 0, %s::jsonb, repeat('4', 64), 1, now()),
                (738, 1062, 'final', 1888, %s::jsonb, repeat('0', 64), 1, now());
            """,
            (
                json.dumps(sched_1902),
                json.dumps(sched_1908),
                json.dumps(sched_grp_singles),
                json.dumps(sched_grp_team),
                json.dumps(sched_1888),
            ),
        )

        # v2/game-page payloads for KO matches (final set finished=False + trailing 0-0)
        gp_207984 = {
            "meta": {
                "game_id": 207984,
                "stage_name": "Финал",
                "table_name": "Table 1",
                "date_time": "2025-03-23 15:00:00",
                "online_status": "finished",
                "is_live": False,
            },
            "players": {
                "side_a": [{"id": 9, "name": "Владимир", "surname": "Сидоренко"}],
                "side_b": [{"id": 15, "name": "Саъди", "surname": "Щербаков"}],
            },
            "score": {
                "score_a": "4",
                "score_b": "1",
                "sets": [
                    {"number": 1, "score_a": "12", "score_b": "10", "finished": True},
                    {"number": 2, "score_a": "9", "score_b": "11", "finished": True},
                    {"number": 3, "score_a": "11", "score_b": "7", "finished": True},
                    {"number": 4, "score_a": "11", "score_b": "8", "finished": True},
                    {"number": 5, "score_a": "11", "score_b": "6", "finished": False},
                    {"number": 6, "score_a": "0", "score_b": "0", "finished": False},
                ],
            },
        }
        gp_207986 = {
            "meta": {
                "game_id": 207986,
                "stage_name": "Плейофф 3-8 место",
                "table_name": "Table 3",
                "date_time": "2025-03-23 11:00:00",
                "online_status": "finished",
                "is_live": False,
            },
            "players": {
                "side_a": [{"id": 15, "name": "Саъди", "surname": "Щербаков"}],
                "side_b": [{"id": 22, "name": "Пётр", "surname": "Ковалёв"}],
            },
            "score": {
                "score_a": "4",
                "score_b": "1",
                "sets": [
                    {"number": 1, "score_a": "11", "score_b": "9", "finished": True},
                    {"number": 2, "score_a": "8", "score_b": "11", "finished": True},
                    {"number": 3, "score_a": "11", "score_b": "7", "finished": True},
                    {"number": 4, "score_a": "11", "score_b": "6", "finished": True},
                    {"number": 5, "score_a": "11", "score_b": "8", "finished": True},
                ],
            },
        }
        gp_207985 = {
            "meta": {
                "game_id": 207985,
                "stage_name": "Плейофф за 3 место",
                "table_name": "Table 2",
                "date_time": "2025-03-23 13:00:00",
                "online_status": "finished",
                "is_live": False,
            },
            "players": {
                "side_a": [{"id": 15, "name": "Саъди", "surname": "Щербаков"}],
                "side_b": [{"id": 22, "name": "Пётр", "surname": "Ковалёв"}],
            },
            "score": {
                "score_a": "4",
                "score_b": "2",
                "sets": [
                    {"number": 1, "score_a": "11", "score_b": "9", "finished": True},
                    {"number": 2, "score_a": "8", "score_b": "11", "finished": True},
                    {"number": 3, "score_a": "11", "score_b": "7", "finished": True},
                    {"number": 4, "score_a": "9", "score_b": "11", "finished": True},
                    {"number": 5, "score_a": "11", "score_b": "6", "finished": True},
                    {"number": 6, "score_a": "11", "score_b": "8", "finished": True},
                ],
            },
        }
        gp_207990 = {
            "meta": {
                "game_id": 207990,
                "stage_name": "Финал",
                "table_name": "Table 4",
                "date_time": "2025-03-22 14:00:00",
                "online_status": "finished",
                "is_live": False,
            },
            "players": {
                "side_a": [{"id": 15, "name": "Саъди", "surname": "Щербаков"}],
                "side_b": [{"id": 22, "name": "Пётр", "surname": "Ковалёв"}],
            },
            "score": {
                "score_a": "3",
                "score_b": "0",
                "sets": [
                    {"number": 1, "score_a": "11", "score_b": "7", "finished": True},
                    {"number": 2, "score_a": "11", "score_b": "8", "finished": True},
                    {"number": 3, "score_a": "11", "score_b": "5", "finished": True},
                ],
            },
        }
        gp_209999 = {
            "meta": {
                "game_id": 209999,
                "stage_name": "Финал",
                "online_status": "finished",
                "is_live": False,
            },
            "players": {"side_a": [], "side_b": []},
            "score": {
                "score_a": "\u041f",
                "score_b": "\u0412",
                "sets": [
                    {"number": 1, "score_a": "0", "score_b": "11", "finished": True},
                    {"number": 2, "score_a": "0", "score_b": "11", "finished": True},
                    {"number": 3, "score_a": "0", "score_b": "11", "finished": True},
                ],
            },
        }
        conn.execute(
            """
            insert into pg_temp.src_russia__fntr_game_pages_raw values
                (207984, 738, 1064, 1902, %s::jsonb, repeat('5', 64), 1, now()),
                (207986, 738, 1064, 1902, %s::jsonb, repeat('9', 64), 1, now()),
                (207985, 738, 1064, 1902, %s::jsonb, repeat('6', 64), 1, now()),
                (207990, 738, 1064, 1908, %s::jsonb, repeat('7', 64), 1, now()),
                (209999, 738, 1062, 1888, %s::jsonb, repeat('f', 64), 3, now());
            """,
            (
                json.dumps(gp_207984),
                json.dumps(gp_207986),
                json.dumps(gp_207985),
                json.dumps(gp_207990),
                json.dumps(gp_209999),
            ),
        )

        # Player meetings for #9 (contains BOTH group game AND KO rematch -> anti-join
        # must keep ONLY group game in stg_russia__fntr_group_singles; plus group team
        # series with "Петр Ковалев" without Ё matching roster "Пётр Ковалёв"!).
        meetings_9 = {
            "data": [
                {
                    "name": "Чемпионат России 2025",
                    "year": 2025,
                    "season": None,
                    "city": "Казань",
                    "arrival_day": "2025-03-17",
                    "date_end": "2025-03-23",
                    "single": [
                        {
                            "games": [
                                {
                                    "date": "2025-03-18T11:00:00",
                                    "table_name": "Table 1",
                                    "player_a_id": 18001,
                                    "player_b_id": 18002,
                                    "winner_id": 18001,
                                    "player_a_name": "Владимир",
                                    "player_a_surname": "Сидоренко",
                                    "player_b_name": "Саъди",
                                    "player_b_surname": "Щербаков",
                                    "sets": [
                                        {"points_a": 11, "points_b": 6},
                                        {"points_a": 9, "points_b": 11},
                                        {"points_a": 11, "points_b": 7},
                                        {"points_a": 11, "points_b": 5},
                                    ],
                                },
                                # KO Final rematch (must be anti-joined out of group!)
                                {
                                    "date": "2025-03-23T15:00:00",
                                    "table_name": "Table 1",
                                    "player_a_id": 18001,
                                    "player_b_id": 18002,
                                    "winner_id": 18001,
                                    "player_a_name": "Владимир",
                                    "player_a_surname": "Сидоренко",
                                    "player_b_name": "Саъди",
                                    "player_b_surname": "Щербаков",
                                    "sets": [
                                        {"points_a": 12, "points_b": 10},
                                        {"points_a": 9, "points_b": 11},
                                        {"points_a": 11, "points_b": 7},
                                        {"points_a": 11, "points_b": 8},
                                        {"points_a": 11, "points_b": 6},
                                    ],
                                },
                            ]
                        }
                    ],
                    "team": [
                        {
                            "series": [
                                {
                                    "date": "2025-03-17T10:00:00",
                                    "table_name": "Table 3",
                                    "team_a_id": 1755,
                                    "team_b_id": 1757,
                                    "team_a_name": "Санкт-Петербург",
                                    "team_b_name": "Москва",
                                    "count_wins_a": "3    ",
                                    "count_wins_b": "0    ",
                                    "games": [
                                        {
                                            "player_a_id": 50001,
                                            "player_b_id": 50002,
                                            "winner_id": 50001,
                                            "count_wins_a": "3    ",
                                            "count_wins_b": "1    ",
                                            "player_a_name": "Владимир",
                                            "player_a_surname": "Сидоренко",
                                            "player_b_name": "Петр",
                                            "player_b_surname": "Ковалев",
                                            "sets": [
                                                {"points_a": 11, "points_b": 8},
                                                {"points_a": 9, "points_b": 11},
                                                {"points_a": 11, "points_b": 6},
                                                {"points_a": 11, "points_b": 9},
                                            ],
                                        },
                                        {
                                            # Group team WO with synthetic 11-0 sets
                                            "player_a_id": 50001,
                                            "player_b_id": 50002,
                                            "winner_id": None,
                                            "count_wins_a": "\u0412    ",
                                            "count_wins_b": "\u041f    ",
                                            "player_a_name": "Владимир",
                                            "player_a_surname": "Сидоренко",
                                            "player_b_name": "Петр",
                                            "player_b_surname": "Ковалев",
                                            "sets": [
                                                {"points_a": 11, "points_b": 0},
                                                {"points_a": 11, "points_b": 0},
                                                {"points_a": 11, "points_b": 0},
                                            ],
                                        },
                                    ],
                                }
                            ]
                        }
                    ],
                }
            ]
        }
        conn.execute(
            """
            insert into pg_temp.src_russia__fntr_player_meetings_raw values
                (9, 2025, %s::jsonb, repeat('8', 64), 1, now());
            """,
            (json.dumps(meetings_9),),
        )

        # FNTR players_raw: #9 RUS (region + fed_dist), #35151 foreign (both NULL),
        # #15 RUS, #22 RUS (also checking ICAO clean ъ -> '').
        player_bios = [
            (
                9,
                {
                    "first_name": "Владимир",
                    "last_name": "Сидоренко",
                    "gender": "male",
                    "birthday": "2002-04-07T00:00:00.000000Z",
                    "region": "Санкт-Петербург",
                    "federal_district": "Северо-Западный",
                    "city": "Санкт-Петербург",
                },
                "a",
            ),
            (
                35151,
                {
                    "first_name": "Чжэхён",
                    "last_name": "Ан",
                    "gender": "male",
                    "birthday": "1999-12-25T00:00:00.000000Z",
                    "region": None,
                    "federal_district": None,
                    "city": "Республика Корея",
                },
                "b",
            ),
            (
                15,
                {
                    "first_name": "Саъди",
                    "last_name": "Щербаков",
                    "gender": "male",
                    "birthday": "1998-05-05T00:00:00.000000Z",
                    "region": "Москва",
                    "federal_district": "Центральный",
                    "city": "Москва",
                },
                "c",
            ),
            (
                22,
                {
                    "first_name": "Пётр",
                    "last_name": "Ковалёв",
                    "gender": "male",
                    "birthday": "1997-01-01T00:00:00.000000Z",
                    "region": "Республика Татарстан",
                    "federal_district": "Приволжский",
                    "city": "Казань",
                },
                "d",
            ),
        ]
        for pid, bio, sha_ch in player_bios:
            conn.execute(
                """
                insert into pg_temp.src_russia__fntr_players_raw values
                    (%s, %s::jsonb, repeat(%s, 64), 1, now());
                """,
                (pid, json.dumps(bio), sha_ch),
            )

        # Cross-league override: russia (14) -> ukraine (13)
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('russia', '22', null, 'ukraine', 'UA-BRIDGE', 'priority 14->13 test')
            """
        )

        # Build staging_russia + int_russia_players
        for model_name, rel_path in (
            ("stg_russia__events", "models/staging/russia/stg_russia__events.sql"),
            (
                "stg_russia__fntr_final_games",
                "models/staging/russia/stg_russia__fntr_final_games.sql",
            ),
            (
                "stg_russia__fntr_meetings_events",
                "models/staging/russia/stg_russia__fntr_meetings_events.sql",
            ),
            (
                "stg_russia__fntr_group_singles",
                "models/staging/russia/stg_russia__fntr_group_singles.sql",
            ),
            (
                "stg_russia__fntr_group_team_ties",
                "models/staging/russia/stg_russia__fntr_group_team_ties.sql",
            ),
            ("stg_russia__ties", "models/staging/russia/stg_russia__ties.sql"),
            ("stg_russia__rubbers", "models/staging/russia/stg_russia__rubbers.sql"),
            ("stg_russia__games", "models/staging/russia/stg_russia__games.sql"),
            ("stg_russia__players", "models/staging/russia/stg_russia__players.sql"),
            (
                "int_russia_player_id_map",
                "models/intermediate/russia/int_russia_player_id_map.sql",
            ),
            (
                "int_russia_players",
                "models/intermediate/russia/int_russia_players.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        events = {
            r["source_event_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_russia__events").fetchall()
        }
        assert "plnt-premier-2025-2026" in events
        assert events["plnt-premier-2025-2026"]["city"] is None
        assert events["fntr-738"]["event_name"] == "Russian National Championships 2025"
        assert events["fntr-738"]["city"] == "Kazan"
        # Future empty shell (0 active disciplines) must not publish to events
        assert "fntr-1847" not in events

        ties = {
            r["tie_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_russia__ties").fetchall()
        }
        assert ties["plnt:5001"]["match_date_local"] == date(2025, 10, 2)
        assert ties["plnt:7251"]["match_date_local"] == date(2026, 2, 17)
        assert ties["plnt:7251"]["tie_state"] == "Walkover"
        assert ties["plnt:7251"]["winner_side"] is None
        assert ties["fntr-grp-tie:738:1062:8801"]["winner_side"] == "Home"
        # Whole-team FNTR KO walkover tie stays in stg_russia__ties as Walkover,
        # while its synthetic rubber 209999 is excluded from final_games/rubbers.
        assert ties["fntr-ko-tie:9910"]["tie_state"] == "Walkover"
        assert ties["fntr-ko-tie:9910"]["winner_side"] == "Away"
        assert ties["fntr-ko-tie:9910"]["home_team_name"] == "Санкт-Петербург"
        assert ties["fntr-ko-tie:9910"]["away_team_name"] == "Москва"
        ko_ids = {
            r["game_id"]
            for r in conn.execute(
                "select game_id from pg_temp.stg_russia__fntr_final_games"
            ).fetchall()
        }
        assert 209999 not in ko_ids

        players = {
            r["player_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.stg_russia__players"
            ).fetchall()
        }
        assert players["9"]["player_name"] == "Vladimir Sidorenko"
        assert players["9"]["country_code"] == "RUS"
        assert players["15"]["player_name"] == "Sadi Shcherbakov"
        assert players["22"]["player_name"] == "Petr Kovalev"
        assert players["35151"]["country_code"] is None
        # Forfeit-only player (paired with null opponent) must not enter players
        assert "99901" not in players

        identity = _rebuild_identity(conn)
        assert identity[("russia", "9")]["source_priority"] == 14
        assert identity[("russia", "9")]["match_method"] == "exact_name_country_dob"
        assert identity[("russia", "9")]["ittf_id"] == "118001"
        assert identity[("russia", "22")]["match_method"] == "manual_cross_league"
        assert identity[("russia", "22")]["anchor_source_system"] == "ukraine"
        assert identity[("russia", "35151")]["ittf_id"] is None

        # Foreign #35151 (country_code=NULL) surfaces in WTT unmatched candidates via
        # warn-only 'dob' with same_country=None AND in cross-league vs TTBL via 'dob'!
        wtt_cands = conn.execute(
            _render_dbt_sql("tests/warn_int_player_identity_unmatched_candidates.sql")
        ).fetchall()
        ru_wtt = [
            dict(r)
            for r in wtt_cands
            if r["source_system"] == "russia"
            and r["canonical_source_player_id"] == "35151"
        ]
        assert len(ru_wtt) == 1
        assert ru_wtt[0]["candidate_ittf_id"] == "121002"
        assert ru_wtt[0]["match_reason"] == "dob"
        assert ru_wtt[0]["same_country"] is None

        cl_cands = conn.execute(
            _render_dbt_sql(
                "tests/warn_int_player_identity_cross_league_candidates.sql"
            )
        ).fetchall()
        ru_cl = [
            dict(r)
            for r in cl_cands
            if r["lower_source_system"] == "russia" and r["lower_player_id"] == "35151"
        ]
        assert len(ru_cl) == 1
        assert ru_cl[0]["higher_source_system"] == "ttbl"
        assert ru_cl[0]["match_reason"] == "dob"

        # Build senior singles games & matches + marts_russia
        for model_name, rel_path in (
            (
                "int_russia_senior_singles_games",
                "models/intermediate/russia/int_russia_senior_singles_games.sql",
            ),
            (
                "int_russia_senior_singles",
                "models/intermediate/russia/int_russia_senior_singles.sql",
            ),
            ("russia__dim_events", "models/marts/russia/russia__dim_events.sql"),
            ("russia__dim_players", "models/marts/russia/russia__dim_players.sql"),
            ("russia__dim_matches", "models/marts/russia/russia__dim_matches.sql"),
            (
                "russia__fct_senior_singles_matches",
                "models/marts/russia/russia__fct_senior_singles_matches.sql",
            ),
            (
                "russia__fct_senior_singles_games",
                "models/marts/russia/russia__fct_senior_singles_games.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_russia_senior_singles"
            ).fetchall()
        }
        # Null-player forfeit plnt:90003 quarantined; unplayed plnt:90005 excluded.
        assert "plnt:90003" not in singles
        assert "plnt:90005" not in singles
        # PLNT 5-setter with 11-10 SD + 7-6 decider is valid and rating-eligible!
        assert singles["plnt:90001"]["decider_game_rule"] == "first_to_7_sd"
        assert singles["plnt:90001"]["has_score_anomaly"] is False
        assert singles["plnt:90001"]["has_invalid_game_score"] is False
        assert singles["plnt:90001"]["is_rating_eligible"] is True
        # PLNT RET (status_id=2)
        assert singles["plnt:90002"]["result_code"] == "RET"
        assert singles["plnt:90002"]["defaulting_side"] == 1
        assert singles["plnt:90002"]["is_rating_eligible"] is False
        # PLNT null set point (11-null) flags has_score_anomaly = True!
        assert singles["plnt:90004"]["has_score_anomaly"] is True
        assert singles["plnt:90004"]["is_rating_eligible"] is False
        # FNTR KO Final (Bo7, finished=False set 5 kept, trailing 0-0 stripped)
        assert singles["fntr-ko:207984"]["round_code"] == "F"
        assert singles["fntr-ko:207984"]["best_of"] == 7
        assert singles["fntr-ko:207984"]["decider_game_rule"] == "standard"
        assert singles["fntr-ko:207984"]["games_won_p1"] == 4
        assert singles["fntr-ko:207984"]["games_won_p2"] == 1
        assert singles["fntr-ko:207984"]["is_rating_eligible"] is True
        # FNTR multi-round repechage (section 2) -> PLACEMENT,
        # explicit Bronze (section 3) -> BRONZE, Consolation -> CONSOLATION
        assert singles["fntr-ko:207986"]["round_code"] == "PLACEMENT"
        assert singles["fntr-ko:207985"]["round_code"] == "BRONZE"
        assert singles["fntr-ko:207990"]["round_code"] == "CONSOLATION"
        # FNTR Group Singles (KO rematch anti-joined; Cyrillic WO preserved!)
        assert singles["fntr-grp:738:1064:57996"]["round_code"] == "GROUP"
        assert singles["fntr-grp:738:1064:57996"]["best_of"] == 5
        assert singles["fntr-grp:738:1064:57996"]["is_rating_eligible"] is True
        assert singles["fntr-grp:738:1064:57997"]["result_code"] == "WO"
        assert singles["fntr-grp:738:1064:57997"]["winner_side"] == 1
        assert singles["fntr-grp:738:1064:57997"]["defaulting_side"] == 2
        assert singles["fntr-grp:738:1064:57997"]["has_game_scores"] is False
        assert singles["fntr-grp:738:1064:57997"]["is_rating_eligible"] is False
        # FNTR Group Team rubbers (played + Cyrillic WO with synthetic 11-0 sets)
        assert singles["fntr-grp-tie:738:1062:8801:1"]["is_team_rubber"] is True
        assert singles["fntr-grp-tie:738:1062:8801:1"]["p2_source_player_id"] == "22"
        assert singles["fntr-grp-tie:738:1062:8801:1"]["is_rating_eligible"] is True
        assert singles["fntr-grp-tie:738:1062:8801:2"]["result_code"] == "WO"
        assert singles["fntr-grp-tie:738:1062:8801:2"]["winner_side"] == 1
        assert singles["fntr-grp-tie:738:1062:8801:2"]["defaulting_side"] == 2
        assert singles["fntr-grp-tie:738:1062:8801:2"]["has_game_scores"] is False
        assert singles["fntr-grp-tie:738:1062:8801:2"]["is_rating_eligible"] is False

        # Every Russia assertion and warning test runs cleanly with 0 violations!
        for test_sql in (
            "tests/assert_int_russia_player_id_map_full_coverage.sql",
            "tests/assert_stg_russia_players_no_mixed_gender.sql",
            "tests/assert_russia_single_singles_final_per_event.sql",
            "tests/assert_stg_russia_ties_player_team_alignment.sql",
            "tests/assert_stg_russia_games_reconcile_rubbers.sql",
            "tests/assert_stg_russia_fntr_group_coverage.sql",
            "tests/assert_stg_russia_fntr_team_roster_unique_names.sql",
            "tests/warn_stg_russia_games_non_standard_scores.sql",
            "tests/warn_russia_dim_matches_live_count.sql",
            "tests/warn_russia_mixed_round_formats.sql",
            "tests/warn_stg_russia_players_bio_gender_mismatch.sql",
            "tests/warn_stg_russia_players_missing_profile.sql",
            "tests/warn_stg_russia_plnt_date_outside_tour_window.sql",
            "tests/warn_stg_russia_plnt_unseen_status_id.sql",
            "tests/warn_stg_russia_plnt_unseen_tour.sql",
            "tests/assert_int_player_overrides_valid.sql",
        ):
            bad = conn.execute(_render_dbt_sql(test_sql)).fetchall()
            assert bad == [], f"{test_sql} returned unexpected rows: {bad}"

        # Reverse cross-league direction (ukraine 13 -> russia 14) must fail!
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('ukraine', 'UA-BRIDGE', null, 'russia', '22', 'bad direction')
            """
        )
        violations = conn.execute(
            _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
        ).fetchall()
        assert len(violations) >= 1


def test_korea_models_and_identity_priority_sql(
    test_settings: Settings,
) -> None:
    """Exercise Korea (KSOC + KTTP) dbt models, first_to_6_deuce, and priority 15."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('DRAW', 'draw', false, true),
                ('WO', 'walkover', true, false),
                ('RET', 'retired', true, false),
                ('INJ', 'injury', true, false),
                ('DSQ', 'disqualified', true, false),
                ('DNS', 'did_not_start', true, false),
                ('NO_SCORE', 'no_score', false, false);
            create temp table pg_temp.review_dismissals (
                check_name text,
                source_system text,
                item_key text,
                status text
            );
            create temp table pg_temp.player_profile_overrides (
                ittf_id text,
                source_system text,
                source_player_id text,
                dob date,
                hand text,
                grip text,
                style text,
                country_code text
            );
            create temp table pg_temp.korea_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number integer,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.src_korea__ksoc_event_targets (
                to_cd text,
                event_name_ko text,
                competition_family text,
                edition_number integer,
                is_finals_split boolean,
                start_date date,
                end_date date,
                venue_ko text,
                is_active boolean,
                exclusion_reason text,
                raw_row jsonb,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_korea__ksoc_division_targets (
                to_cd text,
                kind_cd text,
                detail_class_cd text,
                division_name_ko text,
                gender text,
                is_active boolean,
                exclusion_reason text,
                raw_division jsonb,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_korea__ksoc_matches_raw (
                to_cd text,
                detail_class_cd text,
                gubun text,
                match_slot_key text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_korea__ksoc_rosters_raw (
                to_cd text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_korea__kttp_competition_targets (
                competition_key text,
                competition_num integer,
                competition_type text,
                competition_year integer,
                competition_name_ko text,
                is_active boolean,
                exclusion_reason text,
                raw_competition jsonb,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_korea__kttp_results_raw (
                competition_key text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_korea__kttp_team_rosters_raw (
                snapshot_year integer,
                team_id integer,
                gender text,
                team_name_ko text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_korea__kttp_players_raw (
                wr_id integer,
                team_id integer,
                gender text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            """
        )

        # WTT + Russia priority-14 fixtures
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                ('130001', 'SHIN Yubin', 'Yubin', 'SHIN', 'F',
                 date '2004-07-05', 'KOR', 'KOR'),
                ('130002', 'PARK Gyuhyeon', 'Gyuhyeon', 'PARK', 'M',
                 date '2005-03-11', 'KOR', 'KOR');
            insert into pg_temp.int_russia_players values (
                'RU-BRIDGE', 140001, 'Bridge Player', 'Bridge', 'Player',
                null, 'M', null, null, null, null, false
            );
            insert into pg_temp.stg_russia__players values ('RU-BRIDGE', 'M');
            """
        )

        # KSOC events: 79th Nationals main + 본선, plus dual-bracket 202106487
        conn.execute(
            """
            insert into pg_temp.src_korea__ksoc_event_targets values
                ('202514178', '제79회 전국남녀종합탁구선수권대회', 'nationals', 79,
                 false, date '2026-01-21', date '2026-01-27', '충북 제천',
                 true, null, '{}'::jsonb, now(), now()),
                ('202514180', '제79회 전국남녀종합탁구선수권대회(본선)',
                 'nationals', 79,
                 true, date '2026-01-25', date '2026-01-27', '충북 제천',
                 true, null, '{}'::jsonb, now(), now()),
                ('202106487', '2021 춘계 회장기 실업탁구대회', 'corporate', null,
                 false, date '2021-09-06', date '2021-09-11', '강원도 삼척',
                 true, null, '{}'::jsonb, now(), now());
            insert into pg_temp.src_korea__ksoc_division_targets values
                ('202514178', 'A', '09A11', '남자부 개인단식', 'M', true, null,
                 '{}'::jsonb, now(), now()),
                ('202514180', 'A', '09A11', '남자부 개인단식', 'M', true, null,
                 '{}'::jsonb, now(), now()),
                ('202106487', 'A', '09A11', '기업부 남자단식', 'M', true, null,
                 '{}'::jsonb, now(), now()),
                ('202106487', '3', '09311', '내셔널 남자단식', 'M', true, null,
                 '{}'::jsonb, now(), now());
            """
        )

        # KSOC matches:
        #  - main 64강 (checks digit-boundary regex: 64강 -> R64, not SF!)
        #  - 본선 예선 1 (checks is_finals_split: 예선 1 -> R32, not QUAL!)
        #  - 본선 결승 -> F
        #  - 202106487 enterprise F + national F (must NOT trigger duplicate Final!)
        #  - live score typo (2:1, 11-7, 11-12, 11-9) covered by override
        ksoc_matches = [
            (
                "202514178",
                "09A11",
                "T",
                "091064",
                {
                    "to_cd": "202514178",
                    "kind_cd": "A",
                    "detail_class_cd": "09A11",
                    "gubun": "T",
                    "match_slot_key": "091064",
                    "round_label_ko": "64강",
                    "p1_id_no": "201307000781",
                    "p2_id_no": "201405001234",
                    "p1_name_ko": "김이수",
                    "p2_name_ko": "남궁민",
                    "p1_result_tag": "승",
                    "p2_result_tag": "패",
                    "p1_sets_raw": "3",
                    "p2_sets_raw": "0",
                    "reason_code_ko": "",
                    "match_date_raw": None,
                    "sets": [
                        {"game_number": 1, "p1_points": 11, "p2_points": 6},
                        {"game_number": 2, "p1_points": 11, "p2_points": 7},
                        {"game_number": 3, "p1_points": 11, "p2_points": 8},
                    ],
                },
                "1",
                1,
            ),
            (
                "202514180",
                "09A11",
                "T",
                "091032",
                {
                    "to_cd": "202514180",
                    "kind_cd": "A",
                    "detail_class_cd": "09A11",
                    "gubun": "T",
                    "match_slot_key": "091032",
                    "round_label_ko": "예선 1",
                    "p1_id_no": "201307000781",
                    "p2_id_no": "201405001234",
                    "p1_name_ko": "김이수",
                    "p2_name_ko": "남궁민",
                    "p1_result_tag": "승",
                    "p2_result_tag": "패",
                    "p1_sets_raw": "3",
                    "p2_sets_raw": "1",
                    "reason_code_ko": "",
                    "match_date_raw": None,
                    "sets": [
                        {"game_number": 1, "p1_points": 11, "p2_points": 9},
                        {"game_number": 2, "p1_points": 8, "p2_points": 11},
                        {"game_number": 3, "p1_points": 11, "p2_points": 7},
                        {"game_number": 4, "p1_points": 11, "p2_points": 5},
                    ],
                },
                "2",
                1,
            ),
            (
                "202514180",
                "09A11",
                "T",
                "091001",
                {
                    "to_cd": "202514180",
                    "kind_cd": "A",
                    "detail_class_cd": "09A11",
                    "gubun": "T",
                    "match_slot_key": "091001",
                    "round_label_ko": "결승",
                    "p1_id_no": "201307000781",
                    "p2_id_no": "201405001234",
                    "p1_name_ko": "김이수",
                    "p2_name_ko": "남궁민",
                    "p1_result_tag": "승",
                    "p2_result_tag": "패",
                    "p1_sets_raw": "3",
                    "p2_sets_raw": "0",
                    "reason_code_ko": "",
                    "match_date_raw": None,
                    "sets": [
                        {"game_number": 1, "p1_points": 11, "p2_points": 8},
                        {"game_number": 2, "p1_points": 11, "p2_points": 9},
                        {"game_number": 3, "p1_points": 11, "p2_points": 6},
                    ],
                },
                "3",
                1,
            ),
            (
                "202106487",
                "09A11",
                "T",
                "091001",
                {
                    "to_cd": "202106487",
                    "kind_cd": "A",
                    "detail_class_cd": "09A11",
                    "gubun": "T",
                    "match_slot_key": "091001",
                    "round_label_ko": "결승",
                    "p1_id_no": "201307000781",
                    "p2_id_no": "201405001234",
                    "p1_name_ko": "김이수",
                    "p2_name_ko": "남궁민",
                    "p1_result_tag": "승",
                    "p2_result_tag": "패",
                    "p1_sets_raw": "3",
                    "p2_sets_raw": "0",
                    "reason_code_ko": "",
                    "match_date_raw": None,
                    "sets": [
                        {"game_number": 1, "p1_points": 11, "p2_points": 5},
                        {"game_number": 2, "p1_points": 11, "p2_points": 6},
                        {"game_number": 3, "p1_points": 11, "p2_points": 7},
                    ],
                },
                "4",
                1,
            ),
            (
                "202106487",
                "09311",
                "T",
                "091001",
                {
                    "to_cd": "202106487",
                    "kind_cd": "3",
                    "detail_class_cd": "09311",
                    "gubun": "T",
                    "match_slot_key": "091001",
                    "round_label_ko": "결승",
                    "p1_id_no": "201307000781",
                    "p2_id_no": "201405001234",
                    "p1_name_ko": "김이수",
                    "p2_name_ko": "남궁민",
                    "p1_result_tag": "승",
                    "p2_result_tag": "패",
                    "p1_sets_raw": "2",
                    "p2_sets_raw": "1",
                    "reason_code_ko": "",
                    "match_date_raw": None,
                    "sets": [
                        {"game_number": 1, "p1_points": 11, "p2_points": 7},
                        {"game_number": 2, "p1_points": 11, "p2_points": 12},
                        {"game_number": 3, "p1_points": 11, "p2_points": 9},
                    ],
                },
                "5",
                1,
            ),
        ]
        for to_cd, dcd, gubun, slot, payload, sha_ch, rcnt in ksoc_matches:
            conn.execute(
                """
                insert into pg_temp.src_korea__ksoc_matches_raw values
                    (%s, %s, %s, %s, %s::jsonb, repeat(%s, 64), %s, now())
                """,
                (to_cd, dcd, gubun, slot, json.dumps(payload), sha_ch, rcnt),
            )

        # Override for the live typo row (2:1, 11-7, 11-12, 11-9 -> RET)
        conn.execute(
            """
            insert into pg_temp.korea_match_score_overrides values (
                'ksoc:202106487:09311:T:091001',
                'ksoc:202106487:09311:T:091001',
                1,
                null,
                null,
                'RET',
                'Upstream score typo override test'
            )
            """
        )

        # KSOC roster with birth_year for KSOC-only players (dob=NULL!)
        ksoc_roster = {
            "to_cd": "202514178",
            "athletes": [
                {
                    "id_no": "201307000781",
                    "name_ko": "김이수",
                    "gender": "M",
                    "birth_year": 2004,
                    "affiliation_raw": "세아 탁구단 (남)",
                    "affiliation_clean": "세아 탁구단",
                    "province_ko": "서울",
                    "events_ko": "개인전",
                },
                {
                    "id_no": "201405001234",
                    "name_ko": "남궁민",
                    "gender": "M",
                    "birth_year": 2001,
                    "affiliation_raw": "미래에셋증권",
                    "affiliation_clean": "미래에셋증권",
                    "province_ko": "경기",
                    "events_ko": "개인전",
                },
            ],
        }
        conn.execute(
            """
            insert into pg_temp.src_korea__ksoc_rosters_raw values
                ('202514178', %s::jsonb, repeat('6', 64), 2, now())
            """,
            (json.dumps(ksoc_roster),),
        )

        # KTTP competitions: 16-L + 18-T (Series 1) + inactive test comp 50-T
        conn.execute(
            """
            insert into pg_temp.src_korea__kttp_competition_targets values
                ('16-L', 16, 'L', 2025, '2025 두나무 프로탁구리그 SERIES 1',
                 true, null, '{}'::jsonb, now(), now()),
                ('18-T', 18, 'T', 2025, '2025 두나무 프로탁구리그 SERIES 1 본선',
                 true, null, '{}'::jsonb, now(), now()),
                ('50-T', 50, 'T', 2026, '뉴테스트 토너먼트',
                 false, 'test_competition', '{}'::jsonb, now(), now());
            """
        )

        kttp_roster_m = {
            "snapshot_year": 2025,
            "team_id": 161,
            "gender": "M",
            "team_name_ko": "미래에셋증권",
            "players": [
                {
                    "wr_id": 701,
                    "name_ko": "박규현",
                    "team_id": 161,
                    "team_name_ko": "미래에셋증권",
                    "gender": "M",
                }
            ],
        }
        kttp_roster_f = {
            "snapshot_year": 2025,
            "team_id": 165,
            "gender": "F",
            "team_name_ko": "대한항공",
            "players": [
                {
                    "wr_id": 801,
                    "name_ko": "신유빈",
                    "team_id": 165,
                    "team_name_ko": "대한항공",
                    "gender": "F",
                }
            ],
        }
        conn.execute(
            """
            insert into pg_temp.src_korea__kttp_team_rosters_raw values
                (2025, 161, 'M', '미래에셋증권', %s::jsonb, repeat('7', 64), 1, now()),
                (2025, 165, 'F', '대한항공', %s::jsonb, repeat('8', 64), 1, now())
            """,
            (json.dumps(kttp_roster_m), json.dumps(kttp_roster_f)),
        )

        kttp_bio_701 = {
            "wr_id": 701,
            "team_id": 161,
            "gender": "M",
            "team_name_ko": "미래에셋증권",
            "name_ko": "박규현",
            "dob": "2005-03-11",
            "height_cm": 176,
            "alma_mater_ko": "대전동산고등학교",
            "play_style_ko": "오른손 쉐이크 올라운드",
        }
        kttp_bio_801 = {
            "wr_id": 801,
            "team_id": 165,
            "gender": "F",
            "team_name_ko": "대한항공",
            "name_ko": "신유빈",
            "dob": "2004-07-05",
            "height_cm": 169,
            "alma_mater_ko": "청명중학교",
            "play_style_ko": "오른손 쉐이크 공격형",
        }
        conn.execute(
            """
            insert into pg_temp.src_korea__kttp_players_raw values
                (701, 161, 'M', %s::jsonb, repeat('9', 64), 1, now()),
                (801, 165, 'F', %s::jsonb, repeat('a', 64), 1, now())
            """,
            (json.dumps(kttp_bio_701), json.dumps(kttp_bio_801)),
        )

        # KTTP results:
        #  - 16-L: prelim group match with Game 5 7-5 (first_to_6_deuce valid!)
        #    and '미래에셋증권 탁구단' team drift resolving to kttp:701, plus
        #    unlinked card opponent -> kttp_card:M:장우진:세아
        #  - 18-T: finals match with status_ko='경기중' + 0-3 (still Finished!),
        #    plus a doubles card that must be excluded
        kttp_16 = {
            "competition_key": "16-L",
            "competition_num": 16,
            "competition_type": "L",
            "competition_year": 2025,
            "competition_name_ko": "2025 두나무 프로탁구리그 SERIES 1",
            "total_count": 1,
            "tournaments": {"57": "남자단식 1조"},
            "cards": [
                {
                    "card_key": "16-L:57:1-1",
                    "tournament_id": "57",
                    "division_label_ko": "남자단식 1조",
                    "gender": "M",
                    "is_doubles": False,
                    "match_slot": "1-1",
                    "title_raw": "박규현(미래에셋증권 탁구단) vs 장우진(세아 탁구단)",
                    "entry_label_ko": "2025 두나무 프로탁구리그 SERIES 1",
                    "table_label": "Table 1",
                    "status_ko": "경기종료",
                    "p1_name_raw": "박규현(미래에셋증권 탁구단)",
                    "p2_name_raw": "장우진(세아 탁구단)",
                    "p1_name_ko": "박규현",
                    "p2_name_ko": "장우진",
                    "p1_team_ko": "미래에셋증권 탁구단",
                    "p2_team_ko": "세아 탁구단",
                    "p1_sets_raw": "3",
                    "p2_sets_raw": "2",
                    "winner_side_raw": 1,
                    "sets": [
                        {"game_number": 1, "p1_points": 11, "p2_points": 8},
                        {"game_number": 2, "p1_points": 9, "p2_points": 11},
                        {"game_number": 3, "p1_points": 11, "p2_points": 7},
                        {"game_number": 4, "p1_points": 10, "p2_points": 12},
                        {"game_number": 5, "p1_points": 7, "p2_points": 5},
                    ],
                }
            ],
        }
        kttp_18 = {
            "competition_key": "18-T",
            "competition_num": 18,
            "competition_type": "T",
            "competition_year": 2025,
            "competition_name_ko": "2025 두나무 프로탁구리그 SERIES 1 본선",
            "total_count": 2,
            "tournaments": {"76": "여자단식본선", "77": "남자복식"},
            "cards": [
                {
                    "card_key": "18-T:76:4-1",
                    "tournament_id": "76",
                    "division_label_ko": "여자단식본선",
                    "gender": "F",
                    "is_doubles": False,
                    "match_slot": "4-1",
                    "title_raw": "결승",
                    "entry_label_ko": "2025 두나무 프로탁구리그 SERIES 1 본선",
                    "table_label": "Table 1",
                    "status_ko": "경기중",
                    "p1_name_raw": "이다은(한국마사회)",
                    "p2_name_raw": "신유빈(대한항공)",
                    "p1_name_ko": "이다은",
                    "p2_name_ko": "신유빈",
                    "p1_team_ko": "한국마사회",
                    "p2_team_ko": "대한항공",
                    "p1_sets_raw": "0",
                    "p2_sets_raw": "3",
                    "winner_side_raw": 2,
                    "sets": [
                        {"game_number": 1, "p1_points": 8, "p2_points": 11},
                        {"game_number": 2, "p1_points": 7, "p2_points": 11},
                        {"game_number": 3, "p1_points": 6, "p2_points": 11},
                    ],
                },
                {
                    "card_key": "18-T:77:4-1",
                    "tournament_id": "77",
                    "division_label_ko": "남자복식",
                    "gender": "M",
                    "is_doubles": True,
                    "match_slot": "4-1",
                    "title_raw": "결승",
                    "entry_label_ko": "2025 두나무 프로탁구리그 SERIES 1 본선",
                    "table_label": "Table 2",
                    "status_ko": "경기종료",
                    "p1_name_raw": "박규현/장우진(세아)",
                    "p2_name_raw": "김이수/남궁민(미래에셋증권)",
                    "p1_name_ko": "박규현/장우진",
                    "p2_name_ko": "김이수/남궁민",
                    "p1_team_ko": "세아",
                    "p2_team_ko": "미래에셋증권",
                    "p1_sets_raw": "3",
                    "p2_sets_raw": "0",
                    "winner_side_raw": 1,
                    "sets": [],
                },
            ],
        }
        conn.execute(
            """
            insert into pg_temp.src_korea__kttp_results_raw values
                ('16-L', %s::jsonb, repeat('b', 64), 1, now()),
                ('18-T', %s::jsonb, repeat('c', 64), 2, now())
            """,
            (json.dumps(kttp_16), json.dumps(kttp_18)),
        )

        # Cross-league override: korea (15) -> russia (14)
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('korea', 'ksoc:201405001234', null, 'russia', 'RU-BRIDGE',
                 'priority 15->14 test')
            """
        )

        # Build staging_korea + int_korea_players
        for model_name, rel_path in (
            ("stg_korea__events", "models/staging/korea/stg_korea__events.sql"),
            ("stg_korea__rubbers", "models/staging/korea/stg_korea__rubbers.sql"),
            ("stg_korea__games", "models/staging/korea/stg_korea__games.sql"),
            ("stg_korea__players", "models/staging/korea/stg_korea__players.sql"),
            (
                "int_korea_player_id_map",
                "models/intermediate/korea/int_korea_player_id_map.sql",
            ),
            (
                "int_korea_players",
                "models/intermediate/korea/int_korea_players.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        events = {
            r["source_event_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_korea__events").fetchall()
        }
        assert "ksoc:nationals-79" in events
        assert events["ksoc:nationals-79"]["country"] == "Korea Republic"
        assert events["ksoc:nationals-79"]["city"] == "Jecheon"
        assert events["ksoc:nationals-79"]["event_year"] == 2026
        assert "ksoc:202106487-enterprise" in events
        assert "ksoc:202106487-national" in events
        assert "kttp:2025-series-1" in events
        assert events["kttp:2025-series-1"]["city"] == "Gwangmyeong"
        assert "kttp:50-T" not in events

        rubbers = {
            r["rubber_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_korea__rubbers").fetchall()
        }
        assert rubbers["ksoc:202514178:09A11:T:091064"]["round_code"] == "R64"
        assert rubbers["ksoc:202514180:09A11:T:091032"]["round_code"] == "R32"
        assert (
            rubbers["ksoc:202514178:09A11:T:091064"]["start_date_utc"]
            < rubbers["ksoc:202514180:09A11:T:091032"]["start_date_utc"]
        )
        assert rubbers["kttp:16-L:57:1-1"]["home_player_1_id"] == "kttp:701"
        assert (
            rubbers["kttp:16-L:57:1-1"]["away_player_1_id"] == "kttp_card:M:장우진:세아"
        )
        assert rubbers["kttp:18-T:76:4-1"]["game_state"] == "Finished"
        assert "kttp:18-T:77:4-1" not in rubbers

        players = {
            r["player_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_korea__players").fetchall()
        }
        assert players["ksoc:201307000781"]["player_name"] == "Kim Isu"
        assert players["ksoc:201307000781"]["dob"] is None
        assert players["ksoc:201307000781"]["birth_year"] == 2004
        assert players["ksoc:201307000781"]["country_code"] is None
        assert players["ksoc:201405001234"]["player_name"] == "Namgung Min"
        assert players["kttp:701"]["player_name"] == "Park Gyuhyeon"
        assert players["kttp:701"]["hand"] == "Right"
        assert players["kttp:701"]["grip"] == "Shakehand"
        assert players["kttp:701"]["style"] is None
        assert players["kttp:701"]["country_code"] == "KOR"
        assert players["kttp:801"]["player_name"] == "Shin Yubin"
        assert players["kttp:801"]["style"] == "Attacker"
        assert players["kttp_card:M:장우진:세아"]["player_name"] == "Jang Ujin"

        identity = _rebuild_identity(conn)
        assert identity[("korea", "kttp:801")]["source_priority"] == 15
        assert (
            identity[("korea", "kttp:801")]["match_method"] == "exact_name_country_dob"
        )
        assert identity[("korea", "kttp:801")]["ittf_id"] == "130001"
        assert identity[("korea", "kttp:701")]["ittf_id"] == "130002"
        assert identity[("korea", "ksoc:201307000781")]["source_birth_year"] == 2004
        assert (
            identity[("korea", "ksoc:201405001234")]["match_method"]
            == "manual_cross_league"
        )
        assert (
            identity[("korea", "ksoc:201405001234")]["anchor_source_system"] == "russia"
        )

        # Build senior singles games & matches + marts_korea
        for model_name, rel_path in (
            (
                "int_korea_senior_singles_games",
                "models/intermediate/korea/int_korea_senior_singles_games.sql",
            ),
            (
                "int_korea_senior_singles",
                "models/intermediate/korea/int_korea_senior_singles.sql",
            ),
            ("korea__dim_events", "models/marts/korea/korea__dim_events.sql"),
            ("korea__dim_players", "models/marts/korea/korea__dim_players.sql"),
            ("korea__dim_matches", "models/marts/korea/korea__dim_matches.sql"),
            (
                "korea__fct_senior_singles_matches",
                "models/marts/korea/korea__fct_senior_singles_matches.sql",
            ),
            (
                "korea__fct_senior_singles_games",
                "models/marts/korea/korea__fct_senior_singles_games.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_korea_senior_singles"
            ).fetchall()
        }
        assert singles["kttp:16-L:57:1-1"]["decider_game_rule"] == "first_to_6_deuce"
        assert singles["kttp:16-L:57:1-1"]["has_score_anomaly"] is False
        assert singles["kttp:16-L:57:1-1"]["has_invalid_game_score"] is False
        assert singles["kttp:16-L:57:1-1"]["is_rating_eligible"] is True
        assert singles["ksoc:202106487:09311:T:091001"]["result_code"] == "RET"
        assert singles["ksoc:202106487:09311:T:091001"]["is_rating_eligible"] is False

        # Every Korea assertion and warning test runs cleanly with 0 violations!
        for test_sql in (
            "tests/assert_stg_korea_match_dates_within_event_window.sql",
            "tests/assert_int_korea_player_id_map_full_coverage.sql",
            "tests/assert_stg_korea_rubbers_finished_completeness.sql",
            "tests/assert_stg_korea_games_reconcile_rubbers.sql",
            "tests/assert_stg_korea_players_no_mixed_gender.sql",
            "tests/assert_korea_single_singles_final_per_event.sql",
            "tests/warn_stg_korea_games_non_standard_scores.sql",
            "tests/warn_stg_korea_kttp_unmapped_competition_dates.sql",
            "tests/warn_korea_mixed_round_formats.sql",
            "tests/warn_korea_dim_matches_live_count.sql",
            "tests/assert_int_player_overrides_valid.sql",
        ):
            bad = conn.execute(_render_dbt_sql(test_sql)).fetchall()
            assert bad == [], f"{test_sql} returned unexpected rows: {bad}"

        # Reverse cross-league direction (russia 14 -> korea 15) must fail!
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('russia', 'RU-BRIDGE', null, 'korea', 'ksoc:201405001234',
                 'bad direction')
            """
        )
        violations = conn.execute(
            _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
        ).fetchall()
        assert len(violations) >= 1


def test_spain_models_and_identity_priority_sql(
    test_settings: Settings,
) -> None:
    """Exercise Spain jornada + player_reconstruct dbt models and priority 16."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('DRAW', 'draw', false, true),
                ('WO', 'walkover', true, false),
                ('RET', 'retired', true, false),
                ('INJ', 'injury', true, false),
                ('DSQ', 'disqualified', true, false),
                ('DNS', 'did_not_start', true, false),
                ('NO_SCORE', 'no_score', false, false);
            create temp table pg_temp.review_dismissals (
                check_name text,
                source_system text,
                item_key text,
                status text
            );
            create temp table pg_temp.player_profile_overrides (
                ittf_id text,
                source_system text,
                source_player_id text,
                dob date,
                hand text,
                grip text,
                style text,
                country_code text
            );
            create temp table pg_temp.spain_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number integer,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.src_spain__division_targets (
                season text,
                liga_id smallint,
                grupo smallint,
                subgrupo text,
                sexo text,
                liga_code text,
                season_start_year smallint,
                tempo_b64 text,
                division_name text,
                collection_mode text,
                jornada_numbers smallint[],
                is_current_season boolean,
                is_active boolean,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_spain__standings_raw (
                season text,
                liga_id smallint,
                grupo smallint,
                subgrupo text,
                sexo text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_spain__jornadas_raw (
                season text,
                liga_id smallint,
                grupo smallint,
                subgrupo text,
                sexo text,
                jornada smallint,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                played_rubbers_count integer,
                unplayed_ties_count integer,
                min_unplayed_tie_date date,
                max_tie_date date,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_spain__team_targets (
                season text,
                team_id integer,
                season_start_year smallint,
                tempo_b64 text,
                team_name text,
                is_current_season boolean,
                is_active boolean,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_spain__teams_raw (
                season text,
                team_id integer,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_spain__rankings_raw (
                season text,
                liga_id smallint,
                grupo smallint,
                subgrupo text,
                sexo text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_spain__listapar_week_targets (
                season text,
                lunes_semana date,
                season_start_year smallint,
                is_current_season boolean,
                is_active boolean,
                discovered_at timestamptz,
                updated_at timestamptz
            );
            create temp table pg_temp.src_spain__listapar_weeks_raw (
                season text,
                lunes_semana date,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            create temp table pg_temp.src_spain__player_histories_raw (
                season text,
                lic text,
                season_start_year smallint,
                tempo_b64 text,
                payload jsonb,
                payload_sha256 text,
                received_count integer,
                fetched_at timestamptz
            );
            """
        )

        # WTT (ARG sports nationality vs RFETM ESP civil passport) + Korea priority-15
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                ('140001', 'CIFUENTES Horacio', 'Horacio', 'CIFUENTES', 'M',
                 date '1998-03-16', 'ARG', 'ARG');
            insert into pg_temp.int_korea_players values (
                'KO-BRIDGE', 150001, 'Korea Bridge', 'Bridge', 'Korea',
                null, 'M', 'KOR', null, null, null, null, null, null, null, false
            );
            insert into pg_temp.stg_korea__players values ('KO-BRIDGE', 'M');
            """
        )

        # Divisions:
        #   - 2021-2022 M MTE= (liga_id=11 playoff, jornada)
        #   - 2021-2022 F MQ== (liga_id=1 regular with doubles #4, jornada)
        #   - 2025-2026 M & F MQ== (player_reconstruct)
        #   - 2026-2027 M MQ== (current season, jornada)
        conn.execute(
            """
            insert into pg_temp.src_spain__division_targets values
                ('2021-2022', 11, 0, 'S', 'M', 'MTE=', 2021, 'Nw==',
                 'PLAY-OFF TITULO SUPERDIVISION', 'jornada',
                 array[11, 12, 13]::smallint[],
                 false, true, now(), now()),
                ('2021-2022', 1, 1, 'S', 'F', 'MQ==', 2021, 'Nw==',
                 'SUPERDIVISION FEMENINA', 'jornada', array[1]::smallint[],
                 false, true, now(), now()),
                ('2025-2026', 1, 0, 'S', 'M', 'MQ==', 2025, 'MTE=',
                 'SUPERDIVISION MASCULINA', 'player_reconstruct', array[1]::smallint[],
                 false, true, now(), now()),
                ('2025-2026', 1, 0, 'S', 'F', 'MQ==', 2025, 'MTE=',
                 'SUPERDIVISION FEMENINA', 'player_reconstruct', array[1]::smallint[],
                 false, true, now(), now()),
                ('2026-2027', 1, 0, 'S', 'M', 'MQ==', 2026, 'MTI=',
                 'SUPERDIVISION MASCULINA', 'jornada', array[1]::smallint[],
                 true, true, now(), now());
            """
        )

        # Standings + teams
        standings_2526_m = {
            "season": "2025-2026",
            "liga_id": 1,
            "liga_code": "MQ==",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "tempo_b64": "MTE=",
            "teams": [
                {
                    "rank": 1,
                    "team_id": 24,
                    "team_name": "PRIEGO TM",
                    "played_ties": 1,
                    "points_for": 1,
                    "points_against": 1,
                    "is_withdrawn": False,
                },
                {
                    "rank": 2,
                    "team_id": 56,
                    "team_name": "OLOT TM",
                    "played_ties": 1,
                    "points_for": 1,
                    "points_against": 1,
                    "is_withdrawn": False,
                },
            ],
        }
        standings_2526_f = {
            "season": "2025-2026",
            "liga_id": 1,
            "liga_code": "MQ==",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "F",
            "tempo_b64": "MTE=",
            "teams": [
                {
                    "rank": 1,
                    "team_id": 9,
                    "team_name": "UCAM CARTAGENA",
                    "played_ties": 1,
                    "points_for": 4,
                    "points_against": 0,
                    "is_withdrawn": False,
                },
                {
                    "rank": 2,
                    "team_id": 14054,
                    "team_name": "MIRO GANXETS",
                    "played_ties": 1,
                    "points_for": 0,
                    "points_against": 4,
                    "is_withdrawn": False,
                },
            ],
        }
        conn.execute(
            """
            insert into pg_temp.src_spain__standings_raw values
                ('2025-2026', 1, 0, 'S', 'M', %s::jsonb, repeat('1', 64), 2, now()),
                ('2025-2026', 1, 0, 'S', 'F', %s::jsonb, repeat('2', 64), 2, now())
            """,
            (json.dumps(standings_2526_m), json.dumps(standings_2526_f)),
        )

        conn.execute(
            """
            insert into pg_temp.src_spain__team_targets values
                ('2021-2022', 24, 2021, 'Nw==', 'PRIEGO 2021',
                 false, true, now(), now()),
                ('2021-2022', 99, 2021, 'Nw==', 'SANSE 2021',
                 false, true, now(), now()),
                ('2021-2022', 9, 2021, 'Nw==', 'CARTAGENA 2021',
                 false, true, now(), now()),
                ('2021-2022', 10, 2021, 'Nw==', 'GIRBAU VIC 2021',
                 false, true, now(), now()),
                ('2025-2026', 24, 2025, 'MTE=', 'PRIEGO TM',
                 false, true, now(), now()),
                ('2025-2026', 56, 2025, 'MTE=', 'OLOT TM',
                 false, true, now(), now()),
                ('2026-2027', 24, 2026, 'MTI=', 'PRIEGO 2026',
                 true, true, now(), now()),
                ('2026-2027', 56, 2026, 'MTI=', 'OLOT 2026',
                 true, true, now(), now());
            """
        )

        team_24_2021 = {
            "season": "2021-2022",
            "team_id": 24,
            "team_name": "PRIEGO 2021",
            "ball_model": "Nittaku 3*",
            "table_model": "Butterfly Centrefold",
            "venue_name": "CETD Priego",
            "roster": [
                {
                    "lic": "1001",
                    "raw_name": "ALEKSANDAR KARAKASEVIC .",
                    "tipo": "A.2",
                    "categoria": "V40-M",
                    "nacionalidad_raw": "SERBIA",
                },
                {
                    "lic": "41900",
                    "raw_name": "CARL FRIIS",
                    "tipo": "A.2",
                    "categoria": "SEN-M",
                    "nacionalidad_raw": "OTRO PAIS ETTU",
                },
            ],
        }
        team_9_2021 = {
            "season": "2021-2022",
            "team_id": 9,
            "team_name": "CARTAGENA 2021",
            "roster": [
                {
                    "lic": "2001",
                    "raw_name": "TAGUCHI XXX, EMIKO",
                    "tipo": "A.2",
                    "categoria": "SEN-F",
                    "nacionalidad_raw": "JAPONESA",
                },
                {
                    "lic": "2002",
                    "raw_name": "HO , TIN-TIN",
                    "tipo": "A.2",
                    "categoria": "SEN-F",
                    "nacionalidad_raw": "INGLESA",
                },
            ],
        }
        team_24_2025 = {
            "season": "2025-2026",
            "team_id": 24,
            "team_name": "PRIEGO TM",
            "roster": [
                {
                    "lic": "47236",
                    "raw_name": "CIFUENTES , HORACIO",
                    "tipo": "A.2",
                    "categoria": "SEN-M",
                    "nacionalidad_raw": "ESPAÑOLA",
                },
                {
                    "lic": "17121",
                    "raw_name": "FERREIRA  DE CARVALHO, DIOGO MIGUEL",
                    "tipo": "A.2",
                    "categoria": "SEN-M",
                    "nacionalidad_raw": "PORTUGUESA",
                },
            ],
        }
        team_56_2025 = {
            "season": "2025-2026",
            "team_id": 56,
            "team_name": "OLOT TM",
            "roster": [
                {
                    "lic": "3001",
                    "raw_name": "LANDRIEU , ANDREA,VINCENT,CLEME",
                    "tipo": "A.2",
                    "categoria": "SEN-M",
                    "nacionalidad_raw": "MEJICANA",
                },
                {
                    "lic": "3002",
                    "raw_name": "ECSEKI , NÁNDOR ISTVÁN",
                    "tipo": "A.2",
                    "categoria": "SEN-M",
                    "nacionalidad_raw": "LETONIA",
                },
            ],
        }
        team_24_2026 = {
            "season": "2026-2027",
            "team_id": 24,
            "team_name": "PRIEGO 2026",
            "roster": [
                {
                    "lic": "46473",
                    "raw_name": "FRIIS , CARL",
                    "tipo": "A.2",
                    "categoria": "SEN-M",
                    "nacionalidad_raw": "OTRO PAIS EXT.",
                },
                {
                    "lic": "47236",
                    "raw_name": "CIFUENTES , HORACIO",
                    "tipo": "A.2",
                    "categoria": "SEN-M",
                    "nacionalidad_raw": "ESPAÑOLA",
                },
                {
                    "lic": "1001",
                    "raw_name": "KARAKASEVIC , ALEKSANDAR",
                    "tipo": "A.2",
                    "categoria": "V40-M",
                    "nacionalidad_raw": "OTRO PAIS EXT.",
                },
            ],
        }
        for season, tid, payload, ch in (
            ("2021-2022", 24, team_24_2021, "3"),
            ("2021-2022", 9, team_9_2021, "4"),
            ("2025-2026", 24, team_24_2025, "5"),
            ("2025-2026", 56, team_56_2025, "6"),
            ("2026-2027", 24, team_24_2026, "7"),
        ):
            conn.execute(
                """
                insert into pg_temp.src_spain__teams_raw values
                    (%s, %s, %s::jsonb, repeat(%s, 64), 2, now())
                """,
                (season, tid, json.dumps(payload), ch),
            )

        # Branch A: jornadas_raw
        # 1) 2021-2022 MTE= J11: admin override 0-4 (1-0 played) + Cancelled J12
        jor_2122_m_j11 = {
            "season": "2021-2022",
            "liga_id": 11,
            "liga_code": "MTE=",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "jornada": 11,
            "ties": [
                {
                    "home_team_id": 99,
                    "home_team_name": "SANSE 2021",
                    "away_team_id": 24,
                    "away_team_name": "PRIEGO 2021",
                    "home_tie_score": 0,
                    "away_tie_score": 4,
                    "tie_state": "Finished",
                    "is_admin_override": True,
                    "tie_datetime_raw": "14/05/2022 17:00",
                    "tie_date_local": "2022-05-14",
                    "tie_time_local": "17:00",
                    "notes_raw": "Resultado por resolución de la Juez Único.",
                    "inner_sides_swapped": False,
                    "abc_is_home": True,
                    "rubbers": [
                        {
                            "rubber_number": 1,
                            "discipline": "singles",
                            "slot_home": "A",
                            "slot_away": "Y",
                            "home_player_1_id": "1002",
                            "home_player_1_raw_name": "ROBLES , ÁLVARO.",
                            "away_player_1_id": "1001",
                            "away_player_1_raw_name": "ALEKSANDAR KARAKASEVIC .",
                            "home_sets_won": 3,
                            "away_sets_won": 1,
                            "games": [[11, 8], [9, 11], [11, 6], [11, 7]],
                        }
                    ],
                }
            ],
        }
        jor_2122_m_j12 = {
            "season": "2021-2022",
            "liga_id": 11,
            "liga_code": "MTE=",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "jornada": 12,
            "ties": [
                {
                    "home_team_id": 24,
                    "home_team_name": "PRIEGO 2021",
                    "away_team_id": 99,
                    "away_team_name": "SANSE 2021",
                    "home_tie_score": None,
                    "away_tie_score": None,
                    "tie_state": "Cancelled",
                    "is_admin_override": True,
                    "tie_datetime_raw": "Sin Fecha",
                    "tie_date_local": None,
                    "tie_time_local": None,
                    "notes_raw": "Eliminado por resolución de la Juez Único.",
                    "rubbers": [],
                }
            ],
        }
        # 2) 2021-2022 Women MQ== G1 J1: 1 singles + 1 doubles (#4, Lic 9999)
        jor_2122_f_j1 = {
            "season": "2021-2022",
            "liga_id": 1,
            "liga_code": "MQ==",
            "grupo": 1,
            "subgrupo": "S",
            "sexo": "F",
            "jornada": 1,
            "ties": [
                {
                    "home_team_id": 9,
                    "home_team_name": "CARTAGENA 2021",
                    "away_team_id": 10,
                    "away_team_name": "GIRBAU VIC 2021",
                    "home_tie_score": 2,
                    "away_tie_score": 0,
                    "tie_state": "Finished",
                    "is_admin_override": False,
                    "tie_datetime_raw": "02/10/2021 17:00",
                    "tie_date_local": "2021-10-02",
                    "tie_time_local": "17:00",
                    "inner_sides_swapped": False,
                    "abc_is_home": True,
                    "rubbers": [
                        {
                            "rubber_number": 1,
                            "discipline": "singles",
                            "slot_home": "A",
                            "slot_away": "Y",
                            "home_player_1_id": "2001",
                            "home_player_1_raw_name": "TAGUCHI XXX, EMIKO",
                            "away_player_1_id": "2002",
                            "away_player_1_raw_name": "HO , TIN-TIN",
                            "home_sets_won": 3,
                            "away_sets_won": 0,
                            "games": [[11, 7], [11, 8], [11, 9]],
                        },
                        {
                            "rubber_number": 4,
                            "discipline": "doubles",
                            "slot_home": "D",
                            "slot_away": "D",
                            "home_player_1_id": "2001",
                            "home_player_1_raw_name": "TAGUCHI XXX, EMIKO",
                            "home_player_2_id": "9999",
                            "home_player_2_raw_name": "DOUBLES ONLY, PLAYER",
                            "away_player_1_id": "2002",
                            "away_player_1_raw_name": "HO , TIN-TIN",
                            "away_player_2_id": "9998",
                            "away_player_2_raw_name": "DOUBLES TWO, PLAYER",
                            "home_sets_won": 3,
                            "away_sets_won": 2,
                            "games": [[11, 9], [9, 11], [11, 5], [10, 12], [11, 8]],
                        },
                    ],
                }
            ],
        }
        # 3) 2026-2027 Men J1: normal rubber + 3x 11-0 WO overridden to WO
        jor_2627_m_j1 = {
            "season": "2026-2027",
            "liga_id": 1,
            "liga_code": "MQ==",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "jornada": 1,
            "ties": [
                {
                    "home_team_id": 24,
                    "home_team_name": "PRIEGO 2026",
                    "away_team_id": 56,
                    "away_team_name": "OLOT 2026",
                    "home_tie_score": 2,
                    "away_tie_score": 0,
                    "tie_state": "Finished",
                    "is_admin_override": False,
                    "tie_datetime_raw": "26/09/2026 18:00",
                    "tie_date_local": "2026-09-26",
                    "tie_time_local": "18:00",
                    "upstream_partido_id": 32001,
                    "inner_sides_swapped": False,
                    "abc_is_home": True,
                    "rubbers": [
                        {
                            "rubber_number": 1,
                            "discipline": "singles",
                            "slot_home": "A",
                            "slot_away": "Y",
                            "home_player_1_id": "46473",
                            "home_player_1_raw_name": "FRIIS , CARL",
                            "away_player_1_id": "1001",
                            "away_player_1_raw_name": "KARAKASEVIC , ALEKSANDAR",
                            "home_sets_won": 3,
                            "away_sets_won": 0,
                            "games": [[11, 0], [11, 0], [11, 0]],
                        },
                        {
                            "rubber_number": 2,
                            "discipline": "singles",
                            "slot_home": "B",
                            "slot_away": "X",
                            "home_player_1_id": "47236",
                            "home_player_1_raw_name": "CIFUENTES , HORACIO",
                            "away_player_1_id": "3001",
                            "away_player_1_raw_name": "LANDRIEU , ANDREA,VINCENT,CLEME",
                            "home_sets_won": 3,
                            "away_sets_won": 0,
                            "games": [[11, 6], [11, 7], [11, 8]],
                        },
                    ],
                }
            ],
        }
        conn.execute(
            """
            insert into pg_temp.src_spain__jornadas_raw values
                ('2021-2022', 11, 0, 'S', 'M', 11, %s::jsonb, repeat('8', 64),
                 1, 1, 0, null, date '2022-05-14', timestamptz '2026-12-26 12:00:00Z'),
                ('2021-2022', 11, 0, 'S', 'M', 12, %s::jsonb, repeat('9', 64),
                 1, 0, 0, null, null, timestamptz '2026-12-26 12:00:00Z'),
                ('2021-2022', 1, 1, 'S', 'F', 1, %s::jsonb, repeat('a', 64),
                 1, 2, 0, null, date '2021-10-02', timestamptz '2026-12-26 12:00:00Z'),
                ('2026-2027', 1, 0, 'S', 'M', 1, %s::jsonb, repeat('b', 64),
                 1, 2, 0, null, date '2026-09-26', timestamptz '2026-12-26 12:00:00Z')
            """,
            (
                json.dumps(jor_2122_m_j11),
                json.dumps(jor_2122_m_j12),
                json.dumps(jor_2122_f_j1),
                json.dumps(jor_2627_m_j1),
            ),
        )

        # Also add a 2021-2022 tie for Lic 41900 so intra-Spain merge 46473 -> 41900
        # verifies latest_team_name picks PRIEGO 2026 over PRIEGO 2021!
        jor_2122_m_j13 = {
            "season": "2021-2022",
            "liga_id": 11,
            "liga_code": "MTE=",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "jornada": 13,
            "ties": [
                {
                    "home_team_id": 24,
                    "home_team_name": "PRIEGO 2021",
                    "away_team_id": 99,
                    "away_team_name": "SANSE 2021",
                    "home_tie_score": 1,
                    "away_tie_score": 0,
                    "tie_state": "Finished",
                    "is_admin_override": False,
                    "tie_datetime_raw": "21/05/2022 17:00",
                    "tie_date_local": "2022-05-21",
                    "tie_time_local": "17:00",
                    "inner_sides_swapped": False,
                    "abc_is_home": True,
                    "rubbers": [
                        {
                            "rubber_number": 1,
                            "discipline": "singles",
                            "slot_home": "A",
                            "slot_away": "Y",
                            "home_player_1_id": "41900",
                            "home_player_1_raw_name": "CARL FRIIS",
                            "away_player_1_id": "1002",
                            "away_player_1_raw_name": "ÁLVARO ROBLES",
                            "home_sets_won": 3,
                            "away_sets_won": 2,
                            "games": [[11, 9], [8, 11], [11, 7], [9, 11], [12, 10]],
                        }
                    ],
                }
            ],
        }
        conn.execute(
            """
            insert into pg_temp.src_spain__jornadas_raw values
                ('2021-2022', 11, 0, 'S', 'M', 13, %s::jsonb, repeat('c', 64),
                 1, 1, 0, null, date '2022-05-21', timestamptz '2026-12-26 12:00:00Z')
            """,
            (json.dumps(jor_2122_m_j13),),
        )

        # Branch B: 2025-2026 player_reconstruct
        #   - Rankings has 47236, 3001, 3002; 17121 falls back to teams_raw!
        #   - Listapar has duplicate tie across 2 weeks (blank then 1-1) +
        #     blank-score historical Women tie -> Walkover!
        #   - Player histories have abc_is_home = False (team_abc=56 away,
        #     team_xyz=24 home) to verify game flipping, plus a liga_id=2
        #     rubber that must be filtered out!
        rk_2526_m = {
            "season": "2025-2026",
            "liga_id": 1,
            "liga_code": "MQ==",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "players": [
                {
                    "rank": 1,
                    "lic": "47236",
                    "raw_name": "CIFUENTES , HORACIO",
                    "team_name": "PRIEGO TM",
                    "pj": 1,
                    "pg": 1,
                    "pp": 0,
                },
                {
                    "rank": 2,
                    "lic": "3001",
                    "raw_name": "LANDRIEU , ANDREA,VINCENT,CLEME",
                    "team_name": "OLOT TM",
                    "pj": 1,
                    "pg": 0,
                    "pp": 1,
                },
                {
                    "rank": 3,
                    "lic": "3002",
                    "raw_name": "ECSEKI , NÁNDOR ISTVÁN",
                    "team_name": "OLOT TM",
                    "pj": 1,
                    "pg": 1,
                    "pp": 0,
                },
            ],
        }
        conn.execute(
            """
            insert into pg_temp.src_spain__rankings_raw values
                ('2025-2026', 1, 0, 'S', 'M', %s::jsonb, repeat('d', 64), 3, now())
            """,
            (json.dumps(rk_2526_m),),
        )

        conn.execute(
            """
            insert into pg_temp.src_spain__listapar_week_targets values
                ('2025-2026', date '2025-09-22', 2025, false, true, now(), now()),
                ('2025-2026', date '2025-09-29', 2025, false, true, now(), now());
            """
        )
        lp_wk1 = {
            "season": "2025-2026",
            "lunes_semana": "2025-09-22",
            "ties": [
                {
                    "cat": "SUM",
                    "sexo": "M",
                    "liga_id": 1,
                    "ffaa": "-AND-",
                    "jornada": 1,
                    "tie_datetime_raw": "2025-09-26 18:00:00",
                    "tie_date_local": "2025-09-26",
                    "tie_time_local": "18:00:00",
                    "home_team_id": 24,
                    "home_team_name": "PRIEGO TM",
                    "away_team_id": 56,
                    "away_team_name": "OLOT TM",
                    "home_tie_score": None,
                    "away_tie_score": None,
                },
                {
                    "cat": "SUF",
                    "sexo": "F",
                    "liga_id": 1,
                    "ffaa": "-MUR-",
                    "jornada": 1,
                    "tie_datetime_raw": "2025-09-27 17:00:00",
                    "tie_date_local": "2025-09-27",
                    "tie_time_local": "17:00:00",
                    "home_team_id": 9,
                    "home_team_name": "UCAM CARTAGENA",
                    "away_team_id": 14054,
                    "away_team_name": "MIRO GANXETS",
                    "home_tie_score": None,
                    "away_tie_score": None,
                },
            ],
        }
        lp_wk2 = {
            "season": "2025-2026",
            "lunes_semana": "2025-09-29",
            "ties": [
                {
                    "cat": "SUM",
                    "sexo": "M",
                    "liga_id": 1,
                    "ffaa": "-AND-",
                    "jornada": 1,
                    "tie_datetime_raw": "2025-10-03 00:00:00",
                    "tie_date_local": "2025-10-03",
                    "tie_time_local": "00:00:00",
                    "home_team_id": 24,
                    "home_team_name": "PRIEGO TM",
                    "away_team_id": 56,
                    "away_team_name": "OLOT TM",
                    "home_tie_score": 1,
                    "away_tie_score": 1,
                }
            ],
        }
        conn.execute(
            """
            insert into pg_temp.src_spain__listapar_weeks_raw values
                ('2025-2026', date '2025-09-22', %s::jsonb, repeat('e', 64), 2,
                 timestamptz '2026-12-26 12:00:00Z'),
                ('2025-2026', date '2025-09-29', %s::jsonb, repeat('f', 64), 1,
                 timestamptz '2026-12-26 12:00:00Z')
            """,
            (json.dumps(lp_wk1), json.dumps(lp_wk2)),
        )

        # In tie 24 (home) vs 56 (away), OLOT (56) won ABC toss -> abc_is_home = False!
        # Rubber 1 (A-Y): 3001 (OLOT, A) lost 1-3 to 47236 (PRIEGO, Y) -> Home wins 3-1!
        # Rubber 2 (B-X): 3002 (OLOT, B) beat 17121 (PRIEGO, X) 3-0 -> Away wins 0-3!
        r1_hist = {
            "liga_id": 1,
            "liga_code": "MQ==",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "jornada": 1,
            "match_date_local": "2025-10-03",
            "slot_abc": "A",
            "slot_xyz": "Y",
            "abc_lic": "3001",
            "abc_raw_name": "LANDRIEU , ANDREA,VINCENT,CLEME",
            "xyz_lic": "47236",
            "xyz_raw_name": "CIFUENTES , HORACIO",
            "abc_sets_won": 1,
            "xyz_sets_won": 3,
            "games": [[11, 9], [8, 11], [6, 11], [7, 11]],
        }
        r2_hist = {
            "liga_id": 1,
            "liga_code": "MQ==",
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "jornada": 1,
            "match_date_local": "2025-10-03",
            "slot_abc": "B",
            "slot_xyz": "X",
            "abc_lic": "3002",
            "abc_raw_name": "ECSEKI , NÁNDOR ISTVÁN",
            "xyz_lic": "17121",
            "xyz_raw_name": "FERREIRA  DE CARVALHO, DIOGO MIGUEL",
            "abc_sets_won": 3,
            "xyz_sets_won": 0,
            "games": [[11, 5], [11, 6], [11, 7]],
        }
        lower_div_hist = {
            "liga_id": 2,
            "liga_code": "Mg==",
            "grupo": 1,
            "subgrupo": "S",
            "sexo": "M",
            "jornada": 1,
            "match_date_local": "2025-10-03",
            "slot_abc": "A",
            "slot_xyz": "Y",
            "abc_lic": "3001",
            "abc_raw_name": "LANDRIEU , ANDREA,VINCENT,CLEME",
            "xyz_lic": "99999",
            "xyz_raw_name": "LOWER DIV, PLAYER",
            "abc_sets_won": 3,
            "xyz_sets_won": 0,
            "games": [[11, 5], [11, 5], [11, 5]],
        }
        for lic, hist_rubbers in (
            ("47236", [r1_hist]),
            ("3001", [r1_hist, lower_div_hist]),
            ("3002", [r2_hist]),
            ("17121", [r2_hist]),
        ):
            payload = {
                "season": "2025-2026",
                "lic": lic,
                "tempo_b64": "MTE=",
                "rubbers": hist_rubbers,
            }
            conn.execute(
                """
                insert into pg_temp.src_spain__player_histories_raw values
                    ('2025-2026', %s, 2025, 'MTE=', %s::jsonb, repeat('0', 64),
                     %s, timestamptz '2026-12-26 12:00:00Z')
                """,
                (lic, json.dumps(payload), len(hist_rubbers)),
            )

        # Overrides:
        #   - 2026-2027 3x 11-0 WO -> WO
        #   - Intra-Spain merge: 46473 (2026-2027) -> 41900 (2021-2022)
        #   - Manual WTT link: 47236 -> 140001 (ARG overrides RFETM ESP)
        #   - Cross-league link: spain (16) -> korea (15)
        conn.execute(
            """
            insert into pg_temp.spain_match_score_overrides values (
                '2026-2027:1:0:M:j1:24-56:r1',
                '2026-2027:1:0:M:j1:24-56',
                1,
                null,
                null,
                'WO',
                '3x 11-0 walkover test'
            );
            insert into pg_temp.player_identity_overrides values
                ('spain', '46473', null, 'spain', '41900',
                 'returning foreign lic merge'),
                ('spain', '47236', '140001', null, null,
                 'WTT Cifuentes override'),
                ('spain', '1002', null, 'korea', 'KO-BRIDGE',
                 'priority 16->15 test');
            """
        )

        # Build staging_spain + int_spain_players
        for model_name, rel_path in (
            ("stg_spain__divisions", "models/staging/spain/stg_spain__divisions.sql"),
            ("stg_spain__teams", "models/staging/spain/stg_spain__teams.sql"),
            ("stg_spain__ties", "models/staging/spain/stg_spain__ties.sql"),
            ("stg_spain__events", "models/staging/spain/stg_spain__events.sql"),
            ("stg_spain__rubbers", "models/staging/spain/stg_spain__rubbers.sql"),
            ("stg_spain__games", "models/staging/spain/stg_spain__games.sql"),
            ("stg_spain__players", "models/staging/spain/stg_spain__players.sql"),
            (
                "int_spain_player_id_map",
                "models/intermediate/spain/int_spain_player_id_map.sql",
            ),
            (
                "int_spain_players",
                "models/intermediate/spain/int_spain_players.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        ties = {
            r["tie_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_spain__ties").fetchall()
        }
        assert ties["2021-2022:11:0:M:j11:99-24"]["round_code"] == "PLAYOFF"
        assert ties["2021-2022:11:0:M:j12:24-99"]["tie_state"] == "Cancelled"
        assert ties["2025-2026:1:0:M:j1:24-56"]["tie_state"] == "Finished"
        assert ties["2025-2026:1:0:M:j1:24-56"]["winner_side"] == "Draw"
        # Midnight 00:00:00 placeholder falls back to midday Europe/Madrid anchor
        assert ties["2025-2026:1:0:M:j1:24-56"]["match_time_local"] is None
        assert ties["2025-2026:1:0:M:j1:24-56"]["match_start_utc"].date() == date(
            2025, 10, 3
        )
        assert ties["2025-2026:1:0:F:j1:9-14054"]["tie_state"] == "Walkover"

        rubbers = {
            r["rubber_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_spain__rubbers").fetchall()
        }
        # abc_is_home = False flipped games & players cleanly!
        r1 = rubbers["2025-2026:1:0:M:j1:24-56:r1"]
        assert r1["home_player_1_id"] == "47236"
        assert r1["away_player_1_id"] == "3001"
        assert r1["home_games_won"] == 3
        assert r1["away_games_won"] == 1
        assert r1["results_game_scores"] == "9-11,11-8,11-6,11-7"
        r2 = rubbers["2025-2026:1:0:M:j1:24-56:r2"]
        assert r2["home_player_1_id"] == "17121"
        assert r2["away_player_1_id"] == "3002"
        assert r2["home_games_won"] == 0
        assert r2["away_games_won"] == 3
        assert r2["results_game_scores"] == "5-11,6-11,7-11"

        players = {
            r["player_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.stg_spain__players").fetchall()
        }
        # Doubles-only players must be excluded!
        assert "9999" not in players
        assert "9998" not in players
        # Name cleaning & IOC nationality checks
        assert players["3001"]["player_name"] == "Andrea Vincent Cleme Landrieu"
        assert players["3001"]["country_code"] == "MEX"
        assert players["3002"]["player_name"] == "Nándor István Ecseki"
        assert players["3002"]["country_code"] == "LAT"
        assert players["2001"]["player_name"] == "Emiko Taguchi"
        assert players["2001"]["country_code"] == "JPN"
        assert players["2002"]["player_name"] == "Tin-Tin Ho"
        assert players["2002"]["country_code"] == "ENG"
        assert players["1001"]["player_name"] == "Aleksandar Karakasevic"
        assert players["1001"]["country_code"] == "SRB"
        assert players["1002"]["player_name"] == "Álvaro Robles"
        assert players["17121"]["player_name"] == "Diogo Miguel Ferreira de Carvalho"
        assert players["17121"]["country_code"] == "POR"
        assert players["41900"]["country_code"] is None
        assert players["46473"]["country_code"] is None

        int_players = {
            r["canonical_spain_player_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.int_spain_players").fetchall()
        }
        # Recency wins BEFORE canonical ID tie-breaker on latest_team_name!
        assert int_players["41900"]["latest_team_name"] == "PRIEGO 2026"
        assert int_players["41900"]["source_id_count"] == 2

        identity = _rebuild_identity(conn)
        assert identity[("spain", "47236")]["source_priority"] == 16
        assert identity[("spain", "47236")]["match_method"] == "manual_override"
        assert identity[("spain", "47236")]["ittf_id"] == "140001"
        assert identity[("spain", "1002")]["match_method"] == "manual_cross_league"
        assert identity[("spain", "1002")]["anchor_source_system"] == "korea"

        for model_name, rel_path in (
            (
                "int_spain_senior_singles_games",
                "models/intermediate/spain/int_spain_senior_singles_games.sql",
            ),
            (
                "int_spain_senior_singles",
                "models/intermediate/spain/int_spain_senior_singles.sql",
            ),
            ("spain__dim_events", "models/marts/spain/spain__dim_events.sql"),
            ("spain__dim_players", "models/marts/spain/spain__dim_players.sql"),
            ("spain__dim_matches", "models/marts/spain/spain__dim_matches.sql"),
            (
                "spain__fct_senior_singles_matches",
                "models/marts/spain/spain__fct_senior_singles_matches.sql",
            ),
            (
                "spain__fct_senior_singles_games",
                "models/marts/spain/spain__fct_senior_singles_games.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        dim_players = {
            r["canonical_spain_player_id"]: dict(r)
            for r in conn.execute("select * from pg_temp.spain__dim_players").fetchall()
        }
        # WTT ARG beats RFETM ESP civil passport on BOTH country & organization!
        assert dim_players["47236"]["country_code"] == "ARG"
        assert dim_players["47236"]["organization_code"] == "ARG"
        assert dim_players["47236"]["head_shot"] is None

        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_spain_senior_singles"
            ).fetchall()
        }
        assert singles["2026-2027:1:0:M:j1:24-56:r1"]["result_code"] == "WO"
        assert singles["2026-2027:1:0:M:j1:24-56:r1"]["is_rating_eligible"] is False
        assert singles["2025-2026:1:0:M:j1:24-56:r1"]["is_rating_eligible"] is True

        # Every Spain assertion and warning test passes cleanly with 0 rows!
        for test_sql in (
            "tests/assert_int_spain_player_id_map_full_coverage.sql",
            "tests/assert_stg_spain_games_reconcile_rubbers.sql",
            "tests/assert_stg_spain_rubbers_finished_completeness.sql",
            "tests/assert_stg_spain_ties_reconcile_rubbers.sql",
            "tests/assert_stg_spain_reconstruct_copies_agree.sql",
            "tests/assert_stg_spain_reconstruct_all_rubbers_matched.sql",
            "tests/assert_stg_spain_match_dates_within_event_window.sql",
            "tests/assert_stg_spain_no_finished_match_after_collection.sql",
            "tests/assert_stg_spain_players_no_mixed_gender.sql",
            "tests/warn_stg_spain_players_bio_gender_mismatch.sql",
            "tests/warn_spain_dim_matches_live_count.sql",
            "tests/warn_stg_spain_games_non_standard_scores.sql",
            "tests/warn_stg_spain_players_unmapped_country.sql",
            "tests/assert_int_player_overrides_valid.sql",
        ):
            bad = conn.execute(_render_dbt_sql(test_sql)).fetchall()
            assert bad == [], f"{test_sql} returned unexpected rows: {bad}"

        # Reverse cross-league direction (korea 15 -> spain 16) must fail!
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('korea', 'KO-BRIDGE', null, 'spain', '1002', 'bad direction')
            """
        )
        violations = conn.execute(
            _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
        ).fetchall()
        assert len(violations) >= 1


def test_multisport_models_and_identity_priority_sql(
    test_settings: Settings,
) -> None:
    """Exercise multisport staging/intermediate/mart SQL and priority 17."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)
        conn.execute(
            """
            create temp table pg_temp.result_types (
                result_code text,
                result_type text,
                is_default_result boolean,
                is_rating_eligible boolean
            );
            insert into pg_temp.result_types values
                ('PLAYED', 'played', false, true),
                ('DRAW', 'draw', false, true),
                ('WO', 'walkover', true, false),
                ('RET', 'retired', true, false),
                ('INJ', 'injury', true, false),
                ('DSQ', 'disqualified', true, false),
                ('DNS', 'did_not_start', true, false),
                ('NO_SCORE', 'no_score', false, false);
            create temp table pg_temp.player_profile_overrides (
                ittf_id text,
                source_system text,
                source_player_id text,
                dob date,
                hand text,
                grip text,
                style text,
                country_code text
            );
            create temp table pg_temp.multisport_match_score_overrides (
                rubber_id text,
                tie_id text,
                rubber_number integer,
                overall_scores text,
                results_game_scores text,
                result_code text,
                notes text
            );
            create temp table pg_temp.src_multisport__event_targets (
                page_key text,
                event_key text,
                event_name text,
                event_type text,
                lang text,
                page_title text,
                page_role text,
                city text,
                country text,
                continent_code text,
                timezone text,
                event_start_date date,
                event_end_date date,
                round_dates jsonb,
                is_active boolean,
                superseded_by text,
                first_seen_at timestamptz,
                last_seen_at timestamptz
            );
            create temp table pg_temp.src_multisport__pages_raw (
                page_key text,
                event_key text,
                lang text,
                page_id bigint,
                revid bigint,
                canonical_title text,
                raw_wikitext text,
                title_resolutions jsonb,
                parsed_payload jsonb,
                diagnostics jsonb,
                parser_version text,
                http_status integer,
                received_count integer,
                payload_sha256 text,
                fetched_at timestamptz,
                ingested_at timestamptz
            );
            """
        )

        # WTT player + Spain priority-16 anchor + iso3_to_ioc seed (proving BRN
        # is never wrongly mapped to Brunei BRU via iso3_to_ioc).
        conn.execute(
            """
            insert into pg_temp.iso3_to_ioc_country_codes values
                ('BRN', 'BRU', 'Brunei'),
                ('DEU', 'GER', 'Germany');
            insert into pg_temp.wtt__dim_players values
                ('101222', 'BOLL Timo', 'Timo', 'BOLL', 'M',
                 date '1981-03-08', 'GER', 'GER'),
                ('109999', 'RASHID Ali', 'Ali', 'RASHID', 'M',
                 date '1995-05-05', 'BRN', 'BRN');
            insert into pg_temp.int_spain_players values (
                'SP-BRIDGE', 160001, 'Alvaro Robles', 'ROBLES, ALVARO',
                'M', 'ESP', 'ESP', 1, 'PRIEGO TM', 1
            );
            insert into pg_temp.stg_spain__players values ('SP-BRIDGE', 'M');
            """
        )

        # Active events:
        #   - asian_games_2022 (Asia/Shanghai UTC+8, date-only midday anchor)
        #   - euro_games_2023 (Europe/Warsaw UTC+2, en + de pages + team tie)
        #   - panam_2019 (America/Lima UTC-5, Tier B + OMIT + NO_SCORE)
        # Plus an inactive/superseded target that must be ignored.
        conn.execute(
            """
            insert into pg_temp.src_multisport__event_targets values
                ('ag2022_ms_en', 'asian_games_2022', '2022 Asian Games',
                 'Asian Games', 'en', 'Table_tennis_at_2022_Asian_Games_MS',
                 'ms', 'Hangzhou', 'China', 'AS', 'Asia/Shanghai',
                 date '2023-09-22', date '2023-10-02', '{}'::jsonb,
                 true, null, now(), now()),
                ('eg2023_ms_en', 'euro_games_2023', '2023 European Games',
                 'European Games', 'en', 'Table_tennis_at_2023_European_Games_MS',
                 'ms', 'Krakow', 'Poland', 'EU', 'Europe/Warsaw',
                 date '2023-06-23', date '2023-07-01', '{}'::jsonb,
                 true, null, now(), now()),
                ('eg2023_mt_de', 'euro_games_2023', '2023 European Games',
                 'European Games', 'de', 'Europaspiele_2023/Tischtennis_MT',
                 'mt', 'Krakow', 'Poland', 'EU', 'Europe/Warsaw',
                 date '2023-06-23', date '2023-07-01', '{}'::jsonb,
                 true, null, now(), now()),
                ('pa2019_ms_en', 'panam_2019', '2019 Pan American Games',
                 'Pan American Games', 'en', 'Table_tennis_at_2019_PanAm_MS',
                 'ms', 'Lima', 'Peru', 'AM', 'America/Lima',
                 date '2019-08-04', date '2019-08-10', '{}'::jsonb,
                 true, null, now(), now()),
                ('pa2019_old_en', 'panam_2019', '2019 Pan American Games',
                 'Pan American Games', 'en', 'Old_PanAm_MS',
                 'ms', 'Lima', 'Peru', 'AM', 'America/Lima',
                 date '2019-08-04', date '2019-08-10', '{}'::jsonb,
                 true, 'pa2019_ms_en', now(), now());
            """
        )

        # Page 1: Asian Games 2022 (Tier A, BRN=Bahrain preserved, BHR->BRN,
        # IRN->IRI, date-only midday UTC+8 anchor).
        ag2022_payload = {
            "players": [
                {
                    "player_id": "en:Ali_Rashid",
                    "full_name": "Ali Rashid",
                    "wiki_title": "Ali_Rashid",
                    "gender": "M",
                    "country_code_raw": "BRN",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
                {
                    "player_id": "en:Nima_Alamian",
                    "full_name": "Nima Alamian",
                    "wiki_title": "Nima_Alamian",
                    "gender": "M",
                    "country_code_raw": "IRN",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
                {
                    "player_id": "en:Bahrain_Alias",
                    "full_name": "Rashed Sanad",
                    "wiki_title": "Rashed_Sanad",
                    "gender": "M",
                    "country_code_raw": "BHR",
                    "is_wikilinked": False,
                    "is_disambiguation_fallback": False,
                },
            ],
            "ties": [],
            "matches": [
                {
                    "rubber_id": "asian_games_2022:ms:r32:1",
                    "tie_id": None,
                    "rubber_number": 1,
                    "is_team_rubber": False,
                    "discipline": "singles",
                    "gender": "M",
                    "round_code": "R32",
                    "round_label_raw": "Round of 32",
                    "group_label": None,
                    "match_date_local": "2023-09-28",
                    "match_time_local": None,
                    "data_tier": "A",
                    "best_of": 7,
                    "result_status": "PLAYED",
                    "winner_side": 2,
                    "games_won_p1": 1,
                    "games_won_p2": 4,
                    "has_score_mismatch": False,
                    "p1_id": "en:Ali_Rashid",
                    "p1_name": "Ali Rashid",
                    "p1_country_raw": "BRN",
                    "p2_id": "en:Nima_Alamian",
                    "p2_name": "Nima Alamian",
                    "p2_country_raw": "IRN",
                    "games": [[11, 9], [6, 11], [8, 11], [7, 11], [5, 11]],
                }
            ],
        }

        # Page 2: European Games 2023 MS (en) - DEU->GER, ENG vs GBR country
        # ranking, Alvaro Robles (to link to Spain priority 16).
        eg2023_ms_payload = {
            "players": [
                {
                    "player_id": "en:Timo_Boll",
                    "full_name": "Timo Boll",
                    "wiki_title": "Timo_Boll",
                    "gender": "M",
                    "country_code_raw": "DEU",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
                {
                    "player_id": "en:Liam_Pitchford",
                    "full_name": "Liam Pitchford",
                    "wiki_title": "Liam_Pitchford",
                    "gender": "M",
                    "country_code_raw": "GBR",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
                {
                    "player_id": "en:Alvaro_Robles",
                    "full_name": "Alvaro Robles",
                    "wiki_title": "Alvaro_Robles",
                    "gender": "M",
                    "country_code_raw": "ESP",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
            ],
            "ties": [],
            "matches": [
                {
                    "rubber_id": "euro_games_2023:ms:qf:1",
                    "tie_id": None,
                    "rubber_number": 1,
                    "is_team_rubber": False,
                    "discipline": "singles",
                    "gender": "M",
                    "round_code": "QF",
                    "round_label_raw": "Quarterfinals",
                    "group_label": None,
                    "match_date_local": "2023-06-26",
                    "match_time_local": "14:30",
                    "data_tier": "A",
                    "best_of": 7,
                    "result_status": "PLAYED",
                    "winner_side": 1,
                    "games_won_p1": 4,
                    "games_won_p2": 0,
                    "has_score_mismatch": False,
                    "p1_id": "en:Timo_Boll",
                    "p1_name": "Timo Boll",
                    "p1_country_raw": "DEU",
                    "p2_id": "en:Alvaro_Robles",
                    "p2_name": "Alvaro Robles",
                    "p2_country_raw": "ESP",
                    "games": [[11, 7], [11, 8], [11, 6], [11, 9]],
                }
            ],
        }

        # Page 3: European Games 2023 MT (de) - intra-multisport merge target
        # (de:Timo_Boll -> en:Timo_Boll), ENG beating GBR for Liam Pitchford,
        # plus team tie with 1 singles rubber + 1 doubles rubber (doubles
        # partners must stay out of int_multisport_player_id_map!).
        eg2023_mt_payload = {
            "players": [
                {
                    "player_id": "de:Timo_Boll",
                    "full_name": "Timo Boll",
                    "wiki_title": "Timo_Boll",
                    "gender": "M",
                    "country_code_raw": "GER",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
                {
                    "player_id": "en:Liam_Pitchford",
                    "full_name": "Liam Pitchford",
                    "wiki_title": "Liam_Pitchford",
                    "gender": "M",
                    "country_code_raw": "ENG",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
            ],
            "ties": [
                {
                    "tie_id": "euro_games_2023:mt:sf:ger-gbr",
                    "gender": "M",
                    "round_code": "SF",
                    "round_label_raw": "Semifinal",
                    "group_label": None,
                    "match_date_local": "2023-06-30",
                    "match_time_local": None,
                    "team_1_code": "DEU",
                    "team_1_name": "Germany",
                    "team_2_code": "GBR",
                    "team_2_name": "Great Britain",
                    "team_1_score": 2,
                    "team_2_score": 0,
                    "tie_state": "Finished",
                }
            ],
            "matches": [
                {
                    "rubber_id": "euro_games_2023:mt:sf:ger-gbr:r1",
                    "tie_id": "euro_games_2023:mt:sf:ger-gbr",
                    "rubber_number": 1,
                    "is_team_rubber": True,
                    "discipline": "doubles",
                    "gender": "M",
                    "round_code": "SF",
                    "round_label_raw": "Semifinal",
                    "group_label": None,
                    "match_date_local": "2023-06-30",
                    "match_time_local": None,
                    "data_tier": "A",
                    "best_of": 5,
                    "result_status": "PLAYED",
                    "winner_side": 1,
                    "games_won_p1": 3,
                    "games_won_p2": 0,
                    "has_score_mismatch": False,
                    "p1_id": "de:Doubles_Only_1",
                    "p1_name": "Doubles Only 1",
                    "p1_country_raw": "GER",
                    "p1_partner_id": "de:Doubles_Only_2",
                    "p1_partner_name": "Doubles Only 2",
                    "p2_id": "en:Doubles_Only_3",
                    "p2_name": "Doubles Only 3",
                    "p2_country_raw": "GBR",
                    "p2_partner_id": "en:Doubles_Only_4",
                    "p2_partner_name": "Doubles Only 4",
                    "games": [[11, 5], [11, 6], [11, 7]],
                },
                {
                    "rubber_id": "euro_games_2023:mt:sf:ger-gbr:r2",
                    "tie_id": "euro_games_2023:mt:sf:ger-gbr",
                    "rubber_number": 2,
                    "is_team_rubber": True,
                    "discipline": "singles",
                    "gender": "M",
                    "round_code": "SF",
                    "round_label_raw": "Semifinal",
                    "group_label": None,
                    "match_date_local": "2023-06-30",
                    "match_time_local": None,
                    "data_tier": "A",
                    "best_of": 5,
                    "result_status": "PLAYED",
                    "winner_side": 1,
                    "games_won_p1": 3,
                    "games_won_p2": 1,
                    "has_score_mismatch": False,
                    "p1_id": "de:Timo_Boll",
                    "p1_name": "Timo Boll",
                    "p1_country_raw": "GER",
                    "p2_id": "en:Liam_Pitchford",
                    "p2_name": "Liam Pitchford",
                    "p2_country_raw": "ENG",
                    "games": [[11, 8], [9, 11], [11, 7], [11, 6]],
                },
            ],
        }

        # Page 4: Pan Am 2019 (America/Lima UTC-5 midday anchor, Tier B match,
        # OMIT override match, NO_SCORE override match, UNK->NULL country).
        pa2019_payload = {
            "players": [
                {
                    "player_id": "en:Hugo_Calderano",
                    "full_name": "Hugo Calderano",
                    "wiki_title": "Hugo_Calderano",
                    "gender": "M",
                    "country_code_raw": "BRA",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
                {
                    "player_id": "en:Kanak_Jha",
                    "full_name": "Kanak Jha",
                    "wiki_title": "Kanak_Jha",
                    "gender": "M",
                    "country_code_raw": "USA",
                    "is_wikilinked": True,
                    "is_disambiguation_fallback": False,
                },
                {
                    "player_id": "en:Unknown_Nat",
                    "full_name": "Unknown Nat",
                    "wiki_title": "Unknown_Nat",
                    "gender": "M",
                    "country_code_raw": "UNK",
                    "is_wikilinked": False,
                    "is_disambiguation_fallback": True,
                },
            ],
            "ties": [],
            "matches": [
                {
                    "rubber_id": "panam_2019:ms:sf:1",
                    "tie_id": None,
                    "rubber_number": 1,
                    "is_team_rubber": False,
                    "discipline": "singles",
                    "gender": "M",
                    "round_code": "SF",
                    "round_label_raw": "Semifinal",
                    "group_label": None,
                    "match_date_local": "2019-08-07",
                    "match_time_local": None,
                    "data_tier": "B",
                    "best_of": 7,
                    "result_status": "PLAYED",
                    "winner_side": 1,
                    "games_won_p1": 4,
                    "games_won_p2": 2,
                    "has_score_mismatch": False,
                    "p1_id": "en:Hugo_Calderano",
                    "p1_name": "Hugo Calderano",
                    "p1_country_raw": "BRA",
                    "p2_id": "en:Kanak_Jha",
                    "p2_name": "Kanak Jha",
                    "p2_country_raw": "USA",
                    "games": [],
                },
                {
                    "rubber_id": "panam_2019:ms:qf:omit",
                    "tie_id": None,
                    "rubber_number": 1,
                    "is_team_rubber": False,
                    "discipline": "singles",
                    "gender": "M",
                    "round_code": "QF",
                    "round_label_raw": "Quarterfinal",
                    "group_label": None,
                    "match_date_local": "2019-08-06",
                    "match_time_local": None,
                    "data_tier": "A",
                    "best_of": 7,
                    "result_status": "PLAYED",
                    "winner_side": 1,
                    "games_won_p1": 4,
                    "games_won_p2": 0,
                    "has_score_mismatch": True,
                    "p1_id": "en:Hugo_Calderano",
                    "p1_name": "Hugo Calderano",
                    "p1_country_raw": "BRA",
                    "p2_id": "en:Unknown_Nat",
                    "p2_name": "Unknown Nat",
                    "p2_country_raw": "UNK",
                    "games": [[11, 5], [11, 5], [11, 5], [99, 0]],
                },
                {
                    "rubber_id": "panam_2019:ms:r16:noscore",
                    "tie_id": None,
                    "rubber_number": 1,
                    "is_team_rubber": False,
                    "discipline": "singles",
                    "gender": "M",
                    "round_code": "R16",
                    "round_label_raw": "Round of 16",
                    "group_label": None,
                    "match_date_local": "2019-08-05",
                    "match_time_local": None,
                    "data_tier": "B",
                    "best_of": 7,
                    "result_status": "PLAYED",
                    "winner_side": 1,
                    "games_won_p1": 4,
                    "games_won_p2": 1,
                    "has_score_mismatch": False,
                    "p1_id": "en:Kanak_Jha",
                    "p1_name": "Kanak Jha",
                    "p1_country_raw": "USA",
                    "p2_id": "en:Unknown_Nat",
                    "p2_name": "Unknown Nat",
                    "p2_country_raw": "UNK",
                    "games": [],
                },
            ],
        }

        for page_key, event_key, lang, page_id, payload in (
            ("ag2022_ms_en", "asian_games_2022", "en", 101, ag2022_payload),
            ("eg2023_ms_en", "euro_games_2023", "en", 102, eg2023_ms_payload),
            ("eg2023_mt_de", "euro_games_2023", "de", 103, eg2023_mt_payload),
            ("pa2019_ms_en", "panam_2019", "en", 104, pa2019_payload),
        ):
            conn.execute(
                """
                insert into pg_temp.src_multisport__pages_raw values (
                    %s, %s, %s, %s, 1, %s, '', '{}'::jsonb, %s::jsonb,
                    '{}'::jsonb, 'v1', 200, 1, repeat('a', 64),
                    timestamptz '2026-12-27 10:00:00Z', now()
                )
                """,
                (page_key, event_key, lang, page_id, page_key, json.dumps(payload)),
            )

        # Score overrides (OMIT + NO_SCORE) + player identity overrides:
        #   - intra-multisport merge: de:Timo_Boll -> en:Timo_Boll
        #   - manual WTT link: en:Timo_Boll -> 101222
        #   - cross-league link: multisport (17) -> spain (16)
        conn.execute(
            """
            insert into pg_temp.multisport_match_score_overrides values
                ('panam_2019:ms:qf:omit', 'panam_2019:ms:qf:omit', 1,
                 '4-0', 'OMIT', 'PLAYED', 'corrupt wikipedia game score omitted'),
                ('panam_2019:ms:r16:noscore', 'panam_2019:ms:r16:noscore', 1,
                 null, null, 'NO_SCORE', 'unverified score marked NO_SCORE');
            insert into pg_temp.player_identity_overrides values
                ('multisport', 'de:Timo_Boll', null, 'multisport', 'en:Timo_Boll',
                 'de to en merge'),
                ('multisport', 'en:Timo_Boll', '101222', null, null,
                 'manual WTT link'),
                ('multisport', 'en:Alvaro_Robles', null, 'spain', 'SP-BRIDGE',
                 'priority 17->16 link');
            """
        )

        # Build staging_multisport + int_multisport_players
        for model_name, rel_path in (
            (
                "stg_multisport__events",
                "models/staging/multisport/stg_multisport__events.sql",
            ),
            (
                "stg_multisport__players",
                "models/staging/multisport/stg_multisport__players.sql",
            ),
            (
                "stg_multisport__ties",
                "models/staging/multisport/stg_multisport__ties.sql",
            ),
            (
                "stg_multisport__rubbers",
                "models/staging/multisport/stg_multisport__rubbers.sql",
            ),
            (
                "stg_multisport__games",
                "models/staging/multisport/stg_multisport__games.sql",
            ),
            (
                "int_multisport_player_id_map",
                "models/intermediate/multisport/int_multisport_player_id_map.sql",
            ),
            (
                "int_multisport_players",
                "models/intermediate/multisport/int_multisport_players.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        # 1. Explicit Wikipedia ISO3->IOC alias map + BRN preserved as Bahrain
        #    + ENG preferred over GBR + UNK mapped to NULL.
        stg_players = {
            r["player_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.stg_multisport__players"
            ).fetchall()
        }
        assert stg_players["en:Ali_Rashid"]["country_code"] == "BRN"
        assert stg_players["en:Bahrain_Alias"]["country_code"] == "BRN"
        assert stg_players["en:Nima_Alamian"]["country_code"] == "IRI"
        assert stg_players["en:Timo_Boll"]["country_code"] == "GER"
        assert stg_players["en:Liam_Pitchford"]["country_code"] == "ENG"
        assert stg_players["en:Unknown_Nat"]["country_code"] is None

        # 2. Midday local timezone anchoring preserves UTC calendar day
        #    for both Asia/Shanghai (UTC+8) and America/Lima (UTC-5).
        rubbers = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.stg_multisport__rubbers"
            ).fetchall()
        }
        ag_rubber = rubbers["asian_games_2022:ms:r32:1"]
        assert ag_rubber["match_time_local"] is None
        assert ag_rubber["start_date_local"].hour == 12
        assert ag_rubber["start_date_utc"].date() == date(2023, 9, 28)
        pa_rubber = rubbers["panam_2019:ms:sf:1"]
        assert pa_rubber["match_time_local"] is None
        assert pa_rubber["start_date_local"].hour == 12
        assert pa_rubber["start_date_utc"].date() == date(2019, 8, 7)

        # 3. Intra-multisport merge & doubles-only exclusion
        id_map = {
            r["player_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_multisport_player_id_map"
            ).fetchall()
        }
        assert (
            id_map["de:Timo_Boll"]["canonical_multisport_player_id"] == "en:Timo_Boll"
        )
        assert id_map["de:Timo_Boll"]["is_merged_player_id"] is True
        assert id_map["de:Timo_Boll"]["resolution_method"] == "manual_override"
        assert "de:Doubles_Only_1" not in id_map
        assert "de:Doubles_Only_2" not in id_map

        int_players = {
            r["canonical_multisport_player_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_multisport_players"
            ).fetchall()
        }
        assert int_players["en:Timo_Boll"]["source_id_count"] == 2
        assert int_players["en:Timo_Boll"]["singles_matches_played"] == 2
        assert "de:Timo_Boll" not in int_players

        # 4. Priority 17 manual-only identity resolution in int_player_identity
        #    (no DOB -> never auto-matches WTT even on same name + country!)
        identity = _rebuild_identity(conn)
        assert identity[("multisport", "en:Timo_Boll")]["source_priority"] == 17
        assert identity[("multisport", "en:Timo_Boll")]["match_method"] == (
            "manual_override"
        )
        assert identity[("multisport", "en:Timo_Boll")]["ittf_id"] == "101222"
        assert identity[("multisport", "en:Alvaro_Robles")]["match_method"] == (
            "manual_cross_league"
        )
        assert identity[("multisport", "en:Alvaro_Robles")]["anchor_source_system"] == (
            "spain"
        )
        assert (
            identity[("multisport", "en:Alvaro_Robles")]["anchor_source_player_id"]
            == "SP-BRIDGE"
        )
        # Same name + BRN country as WTT 109999 must stay source_only (no DOB)
        assert identity[("multisport", "en:Ali_Rashid")]["match_method"] == (
            "source_only"
        )
        assert identity[("multisport", "en:Ali_Rashid")]["ittf_id"] is None

        # 5. Build intermediate singles/games + multisport marts
        for model_name, rel_path in (
            (
                "int_multisport_senior_singles_games",
                "models/intermediate/multisport/int_multisport_senior_singles_games.sql",
            ),
            (
                "int_multisport_senior_singles",
                "models/intermediate/multisport/int_multisport_senior_singles.sql",
            ),
            (
                "multisport__dim_events",
                "models/marts/multisport/multisport__dim_events.sql",
            ),
            (
                "multisport__dim_players",
                "models/marts/multisport/multisport__dim_players.sql",
            ),
            (
                "multisport__dim_matches",
                "models/marts/multisport/multisport__dim_matches.sql",
            ),
            (
                "multisport__fct_senior_singles_matches",
                "models/marts/multisport/multisport__fct_senior_singles_matches.sql",
            ),
            (
                "multisport__fct_senior_singles_games",
                "models/marts/multisport/multisport__fct_senior_singles_games.sql",
            ),
        ):
            conn.execute(f"drop table if exists pg_temp.{model_name}")
            conn.execute(
                f"create temp table pg_temp.{model_name} as {_render_dbt_sql(rel_path)}"
            )

        singles = {
            r["rubber_id"]: dict(r)
            for r in conn.execute(
                "select * from pg_temp.int_multisport_senior_singles"
            ).fetchall()
        }
        # Tier A singles match
        assert singles["asian_games_2022:ms:r32:1"]["data_tier"] == "A"
        assert singles["asian_games_2022:ms:r32:1"]["is_rating_eligible"] is True
        assert singles["asian_games_2022:ms:r32:1"]["has_game_scores"] is True
        assert singles["asian_games_2022:ms:r32:1"]["points_won_p1"] == 37
        assert singles["asian_games_2022:ms:r32:1"]["points_won_p2"] == 53
        # Tier B singles match (overall set score only, rating-eligible)
        assert singles["panam_2019:ms:sf:1"]["data_tier"] == "B"
        assert singles["panam_2019:ms:sf:1"]["is_rating_eligible"] is True
        assert singles["panam_2019:ms:sf:1"]["has_game_scores"] is False
        assert singles["panam_2019:ms:sf:1"]["games_won_p1"] == 4
        assert singles["panam_2019:ms:sf:1"]["games_won_p2"] == 2
        assert singles["panam_2019:ms:sf:1"]["points_won_p1"] is None
        assert singles["panam_2019:ms:sf:1"]["points_won_p2"] is None
        # OMIT score override clears invalid per-game scores, keeps match eligible
        assert singles["panam_2019:ms:qf:omit"]["is_rating_eligible"] is True
        assert singles["panam_2019:ms:qf:omit"]["has_game_scores"] is False
        assert singles["panam_2019:ms:qf:omit"]["has_score_anomaly"] is False
        assert singles["panam_2019:ms:qf:omit"]["has_invalid_game_score"] is False
        # NO_SCORE override marks match ineligible with NULL winner_side
        assert singles["panam_2019:ms:r16:noscore"]["result_code"] == "NO_SCORE"
        assert singles["panam_2019:ms:r16:noscore"]["result_type"] == "no_score"
        assert singles["panam_2019:ms:r16:noscore"]["has_result"] is False
        assert singles["panam_2019:ms:r16:noscore"]["winner_side"] is None
        assert singles["panam_2019:ms:r16:noscore"]["is_rating_eligible"] is False
        # Team doubles rubber excluded from singles fact
        assert "euro_games_2023:mt:sf:ger-gbr:r1" not in singles

        game_counts = {
            r["rubber_id"]: r["cnt"]
            for r in conn.execute(
                """
                select rubber_id, count(*) as cnt
                from pg_temp.int_multisport_senior_singles_games
                group by rubber_id
                """
            ).fetchall()
        }
        assert game_counts["asian_games_2022:ms:r32:1"] == 5
        assert game_counts["euro_games_2023:ms:qf:1"] == 4
        assert game_counts["euro_games_2023:mt:sf:ger-gbr:r2"] == 4
        assert "panam_2019:ms:sf:1" not in game_counts
        assert "panam_2019:ms:qf:omit" not in game_counts
        assert "panam_2019:ms:r16:noscore" not in game_counts

        # 6. All multisport dbt tests + override validation pass with 0 rows!
        for test_sql in (
            "tests/assert_int_multisport_player_id_map_full_coverage.sql",
            "tests/assert_stg_multisport_games_reconcile_rubbers.sql",
            "tests/assert_stg_multisport_match_dates_within_event_window.sql",
            "tests/assert_stg_multisport_players_no_mixed_gender.sql",
            "tests/assert_stg_multisport_ties_reconcile_rubbers.sql",
            "tests/warn_stg_multisport_players_unmapped_country.sql",
            "tests/assert_int_player_overrides_valid.sql",
        ):
            bad = conn.execute(_render_dbt_sql(test_sql)).fetchall()
            assert bad == [], f"{test_sql} returned unexpected rows: {bad}"

        # Reverse cross-league direction (spain 16 -> multisport 17) must fail!
        conn.execute(
            """
            insert into pg_temp.player_identity_overrides values
                ('spain', 'SP-BRIDGE', null, 'multisport', 'en:Alvaro_Robles',
                 'bad direction')
            """
        )
        violations = conn.execute(
            _render_dbt_sql("tests/assert_int_player_overrides_valid.sql")
        ).fetchall()
        assert any(
            v["source_system"] == "spain"
            and v["violation"] == "invalid_anchor_direction"
            for v in violations
        )


def test_wtt_player_alias_keeps_both_ids_matchable_in_identity_sql(
    test_settings: Settings,
) -> None:
    """Verify league players match either canonical or alias WTT ID/name/DOB."""
    with get_connection(settings=test_settings) as conn:
        _create_fixture_tables(conn)

        # Canonical 134910 ("Mohamed SHAFFAN") + alias 205789 ("Mohamed ISMAIL"),
        # same DOB and MDV org, different displayed names.
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players values
                (
                    '134910', 'Mohamed SHAFFAN', 'Mohamed', 'Shaffan',
                    'M', '2000-11-30', 'MDV', 'MDV'
                ),
                (
                    '205789', 'Mohamed ISMAIL', 'Mohamed', 'Ismail',
                    'M', '2000-11-30', 'MDV', 'MDV'
                )
            """
        )
        conn.execute(
            """
            insert into pg_temp.wtt_player_alias_overrides values
                (205789, 134910, 'duplicate MDV ITTF ID')
            """
        )
        # 1) League player matching the ALIAS name + country + DOB -> canonical 134910.
        # 2) League player matching by direct ALIAS ITTF ID -> canonical 134910.
        # 3) Unmatched player in another league with alias name (no DOB) ->
        #    surfaces canonical 134910 exactly once.
        conn.execute(
            """
            insert into pg_temp.int_ttbl_players values
                ('T-ALIAS-NAME', %s, 'Mohamed Ismail', 'M', '2000-11-30', 'MDV')
            """,
            (_sk(conn, "ttbl", "T-ALIAS-NAME"),),
        )
        conn.execute(
            """
            insert into pg_temp.int_pl_superliga_players values
                ('P-NO-DOB', %s, 'Mohamed Ismail', 'M', null, 'MDV')
            """,
            (_sk(conn, "pl_superliga", "P-NO-DOB"),),
        )
        conn.execute(
            """
            insert into pg_temp.int_results_ittf_players values
                ('205789', %s, 'Mohamed ISMAIL', 'M', '205789', 'MDV')
            """,
            (_sk(conn, "results_ittf", "205789"),),
        )

        rows = {
            (r["source_system"], r["canonical_source_player_id"]): r
            for r in conn.execute(
                _render_dbt_sql("models/intermediate/core/int_player_identity.sql")
            ).fetchall()
        }

        by_name = rows[("ttbl", "T-ALIAS-NAME")]
        assert by_name["ittf_id"] == "134910"
        assert by_name["match_method"] == "exact_name_country_dob"
        assert by_name["player_sk"] == _sk(conn, "ittf", "134910")

        by_direct = rows[("results_ittf", "205789")]
        assert by_direct["ittf_id"] == "134910"
        assert by_direct["match_method"] == "ittf_id"
        assert by_direct["player_sk"] == _sk(conn, "ittf", "134910")

        # Zero conflicts and exactly 1 candidate row (canonical 134910, no dup).
        conn.execute(
            "create temp table pg_temp.int_player_identity as "
            + _render_dbt_sql("models/intermediate/core/int_player_identity.sql")
        )
        assert (
            conn.execute(
                _render_dbt_sql("tests/assert_int_player_identity_conflicts.sql")
            ).fetchall()
            == []
        )
        cands = [
            r
            for r in conn.execute(
                _render_dbt_sql(
                    "tests/warn_int_player_identity_unmatched_candidates.sql"
                )
            ).fetchall()
            if r["source_system"] == "pl_superliga"
            and r["canonical_source_player_id"] == "P-NO-DOB"
        ]
        assert len(cands) == 1
        assert cands[0]["candidate_ittf_id"] == "134910"
        assert cands[0]["candidate_wtt_name"] == "Mohamed SHAFFAN"
