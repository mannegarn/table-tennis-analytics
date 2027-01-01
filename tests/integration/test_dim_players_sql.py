"""Integration test executing real marts/core/dim_players.sql on Postgres."""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.test_player_identity_sql import _render_dbt_sql
from tt_stats.core.config import Settings
from tt_stats.core.db import get_connection

pytestmark = pytest.mark.integration

_DOMESTIC_SOURCES = (
    "ttbl",
    "ttbl_damen",
    "tleague",
    "ettu",
    "pl_superliga",
    "mltt",
    "jtta",
    "uk",
    "china",
    "sweden",
    "results_ittf",
    "utt",
    "ukraine",
    "russia",
    "korea",
    "spain",
    "multisport",
    "germany_dm",
    "usa",
)
_EXCLUDED_SOURCES = frozenset({"jtta", "uk", "ukraine", "russia", "korea", "usa"})


def _create_dim_players_fixtures(conn: Any) -> None:
    conn.execute(
        """
        create temp table pg_temp.wtt__dim_players (
            player_sk bigint,
            ittf_id text
        );
        create temp table pg_temp.int_wtt_player_catalog (
            player_sk bigint,
            ittf_id text,
            player_name text,
            player_given_name text,
            player_family_name text,
            country_code text,
            country_name text,
            organization_code text,
            organization_name text,
            dob date,
            gender text,
            hand text,
            grip text,
            style text,
            head_shot text,
            has_wtt_profile boolean,
            in_wtt_dim_players boolean
        );
        create temp table pg_temp.wtt_player_alias_overrides (
            alias_ittf_id bigint,
            canonical_ittf_id bigint
        );
        """
    )
    for src in _DOMESTIC_SOURCES:
        extra_cols: list[str] = []
        if src in {"ttbl", "tleague", "china", "korea"}:
            extra_cols.append("height_cm smallint")
        if src == "ttbl":
            extra_cols.extend(["weight_kg integer", "latest_outfitter_company text"])
        if src in {"ttbl", "ttbl_damen"}:
            extra_cols.append("latest_team_name text")
        if src == "germany_dm":
            extra_cols.append("latest_club text")
        if src in {"ttbl", "ttbl_damen", "germany_dm"}:
            extra_cols.append("latest_qttr_value integer")
        if src in _EXCLUDED_SOURCES:
            extra_cols.append("is_mart_excluded boolean default false")
        tail = (
            (",\n            " + ",\n            ".join(extra_cols))
            if extra_cols
            else ""
        )
        conn.execute(
            f"""
            create temp table pg_temp.{src}__dim_players (
                player_sk bigint,
                ittf_id text,
                player_name text,
                player_given_name text,
                player_family_name text,
                country_code text,
                country_name text,
                organization_code text,
                organization_name text,
                dob date,
                gender text,
                hand text,
                grip text,
                style text,
                head_shot text{tail}
            );
            """
        )


def test_dim_players_prioritized_union_backfills_and_filters_exclusions(
    test_settings: Settings,
) -> None:
    sql = _render_dbt_sql("models/marts/core/dim_players.sql")
    with get_connection(settings=test_settings) as conn:
        _create_dim_players_fixtures(conn)
        # Canonical WTT player 100 (missing hand/head_shot), aliased WTT ID 999
        # (has head_shot, excluded from all_keys), and unplayed directory row 888.
        conn.execute(
            """
            insert into pg_temp.wtt__dim_players (player_sk, ittf_id)
            values (1001, '100'), (9999, '999');

            insert into pg_temp.wtt_player_alias_overrides (
                alias_ittf_id, canonical_ittf_id
            )
            values (999, 100);

            insert into pg_temp.int_wtt_player_catalog values
                (1001, '100', 'CANONICAL Wtt', 'Wtt', 'Canonical', 'GER', 'Germany',
                 'GER', 'Germany', date '1998-05-01', 'M', null, 'Shakehand', null,
                 null, true, true),
                (9999, '999', 'ALIAS Name', 'Alias', 'Name', 'GER', 'Germany',
                 'GER', 'Germany', null, 'M', null, null, 'Attacker',
                 'https://img.example/999.png', true, true),
                (8888, '888', 'UNPLAYED Directory', 'Dir', 'Unplayed', 'ESP', 'Spain',
                 'ESP', 'Spain', date '2000-01-01', 'F', 'Right', 'Shakehand',
                 'Attacker', null, true, false);
            """
        )
        # Note: wtt_alias_profiles hashes player_sk('wa.canonical_ittf_id'), so fetch
        # the real hash for canonical_ittf_id = 100 and align player 100's rows to it.
        sk_row = conn.execute(
            "select ('x' || left(md5('ittf|100'), 15))::bit(60)::bigint as sk"
        ).fetchone()
        assert sk_row is not None
        sk_100 = int(sk_row["sk"])
        conn.execute(
            "update pg_temp.wtt__dim_players set player_sk = %s where ittf_id = '100'",
            (sk_100,),
        )
        conn.execute(
            "update pg_temp.int_wtt_player_catalog "
            "set player_sk = %s where ittf_id = '100'",
            (sk_100,),
        )

        # TTBL and T.League both have sk_100: TTBL should win height_cm (182 over 180)
        # and backfill hand/weight/sponsor/team/QTTR without overriding WTT player_name.
        conn.execute(
            """
            insert into pg_temp.ttbl__dim_players (
                player_sk, ittf_id, player_name, country_code, gender, hand,
                height_cm, weight_kg, latest_outfitter_company, latest_team_name,
                latest_qttr_value
            ) values (
                %s, '100', 'Ttbl Name', 'GER', 'M', 'Left',
                182, 76, 'Butterfly', 'Fulda', 2450
            )
            """,
            (sk_100,),
        )
        conn.execute(
            """
            insert into pg_temp.tleague__dim_players (
                player_sk, ittf_id, player_name, country_code, gender, height_cm
            ) values (%s, '100', 'Tleague Name', 'GER', 'M', 180)
            """,
            (sk_100,),
        )

        # Cross-league anchor case: excluded JTTA anchor sk=2002 also active in Spain
        # (NULL country_name backfilled from country_lookup), plus excluded-only 3003.
        conn.execute(
            """
            insert into pg_temp.jtta__dim_players (
                player_sk, player_name, gender, is_mart_excluded
            ) values
                (2002, 'Jtta Excluded Anchor', 'F', true),
                (3003, 'Jtta Excluded Only', 'M', true);

            insert into pg_temp.spain__dim_players (
                player_sk, player_name, country_code, organization_code, gender
            ) values (2002, 'Spain Active Player', 'ESP', 'ESP', 'F');

            insert into pg_temp.germany_dm__dim_players (
                player_sk, player_name, gender, latest_club, latest_qttr_value
            ) values (4004, 'Dm Only Player', 'M', 'TTC Zugbruecke', 2310);
            """
        )

        rows = {int(r["player_sk"]): r for r in conn.execute(sql).fetchall()}

    assert set(rows.keys()) == {sk_100, 2002, 4004}

    wtt_merged = rows[sk_100]
    assert wtt_merged["ittf_id"] == "100"
    assert wtt_merged["player_name"] == "CANONICAL Wtt"
    assert wtt_merged["style"] == "Attacker"  # from wtt_alias_profiles
    assert wtt_merged["head_shot"] == "https://img.example/999.png"  # from alias
    assert wtt_merged["hand"] == "Left"  # from TTBL backfill
    assert wtt_merged["height_cm"] == 182  # TTBL beats T.League
    assert wtt_merged["weight_kg"] == 76
    assert wtt_merged["equipment_sponsor"] == "Butterfly"
    assert wtt_merged["ttbl_team_name"] == "Fulda"
    assert wtt_merged["ttbl_qttr_value"] == 2450
    assert wtt_merged["has_wtt_profile"] is True

    spain_merged = rows[2002]
    assert spain_merged["player_name"] == "Spain Active Player"
    assert spain_merged["country_name"] == "Spain"  # backfilled via country_lookup
    assert spain_merged["organization_name"] == "Spain"
    assert spain_merged["has_wtt_profile"] is False

    dm_only = rows[4004]
    assert dm_only["ttbl_team_name"] == "TTC Zugbruecke"
    assert dm_only["ttbl_qttr_value"] == 2310
