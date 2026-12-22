"""Integration tests exercising real int_player_identity SQL against Postgres.

Renders the real dbt macros and SQL models/tests directly into ``pg_temp``
fixture tables on ``tt_stats_test``, so every WTT, cross-league, ``NONE``
block, ambiguity, and validation branch is verified on PostgreSQL 16 (locally
and in CI, even before gitignored CSV seed stubs exist).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import jinja2
from psycopg import Connection

from tt_stats.core.config import Settings, project_root
from tt_stats.core.db import get_connection

_DBT_DIR = project_root() / "dbt"
_MACRO_FILES = (
    "surrogate_key.sql",
    "player_sk.sql",
    "normalize_player_name.sql",
    "player_identity.sql",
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
