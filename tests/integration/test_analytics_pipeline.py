"""Integration tests: Glicko-2 SQL/COPY pipeline and Parquet export against Postgres."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from app.lib.clutch import clutch_matches
from psycopg import Connection

from tt_stats.analytics.category_matches import FETCH_CATEGORY_RESULTS_SQL
from tt_stats.analytics.export_app_data import (
    EXPORT_QUERIES,
    SERVE_RECEIVE_FILENAME,
    export_all,
)
from tt_stats.analytics.glicko2 import Glicko2Config, build_and_store_ratings
from tt_stats.core.config import Settings

pytestmark = pytest.mark.integration


@pytest.fixture
def _marts_fixture(db_connection: Connection[Any]) -> Iterator[None]:
    """Create minimal ``marts.*`` fixture tables in ``tt_stats_test``."""
    db_connection.execute("DROP SCHEMA IF EXISTS marts CASCADE;")
    db_connection.execute("CREATE SCHEMA marts;")

    db_connection.execute(
        """
        CREATE TABLE marts.dim_events (
            event_sk bigint PRIMARY KEY,
            source_event_id text NOT NULL,
            source_system text NOT NULL,
            event_name text NOT NULL,
            event_type text NOT NULL,
            event_tier_name text,
            event_year integer NOT NULL,
            start_date date NOT NULL,
            end_date date NOT NULL,
            duration_days integer,
            country text NOT NULL,
            city text,
            continent_code text NOT NULL,
            ball_sponsor text,
            table_sponsor text,
            has_matches boolean NOT NULL,
            has_match_details boolean NOT NULL,
            has_commentary boolean NOT NULL,
            has_sponsors boolean NOT NULL
        );
        """
    )
    db_connection.execute(
        """
        CREATE TABLE marts.dim_players (
            player_sk bigint PRIMARY KEY,
            ittf_id text NOT NULL,
            player_name text NOT NULL,
            player_family_name text NOT NULL,
            player_given_name text NOT NULL,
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
            has_wtt_profile boolean NOT NULL
        );
        """
    )
    db_connection.execute(
        """
        CREATE TABLE marts.dim_matches (
            match_sk bigint PRIMARY KEY,
            event_sk bigint NOT NULL,
            gender_category text,
            discipline text NOT NULL,
            is_youth boolean NOT NULL,
            is_para boolean NOT NULL
        );
        """
    )
    db_connection.execute(
        """
        CREATE TABLE marts.fct_senior_singles_matches (
            match_sk bigint PRIMARY KEY,
            event_sk bigint NOT NULL,
            source_system text NOT NULL,
            is_team_rubber boolean NOT NULL,
            parent_document_code text,
            rubber_number integer,
            p1_player_sk bigint NOT NULL,
            p2_player_sk bigint NOT NULL,
            winner_player_sk bigint,
            loser_player_sk bigint,
            winner_side integer,
            gender_category text NOT NULL,
            round_code text NOT NULL,
            round_stage text NOT NULL,
            round_order integer NOT NULL,
            start_date_utc timestamptz,
            start_date_local timestamp,
            match_format text NOT NULL,
            best_of integer,
            scheduled_games integer,
            max_points_per_game integer,
            advantage_per_game integer,
            sudden_death_point integer,
            decider_game_rule text NOT NULL,
            result_type text NOT NULL,
            is_default_result boolean NOT NULL,
            is_rating_eligible boolean NOT NULL,
            has_result boolean NOT NULL,
            has_score_anomaly boolean NOT NULL,
            games_won_p1 integer,
            games_won_p2 integer,
            points_won_p1 integer,
            points_won_p2 integer
        );
        """
    )
    db_connection.execute(
        """
        CREATE TABLE marts.fct_senior_singles_games (
            match_sk bigint NOT NULL,
            game_number integer NOT NULL,
            p1_points integer NOT NULL,
            p2_points integer NOT NULL,
            starting_points integer NOT NULL,
            p1_points_played integer NOT NULL,
            p2_points_played integer NOT NULL,
            point_margin integer NOT NULL,
            winner_side integer,
            is_valid_game_score boolean NOT NULL,
            is_rating_eligible boolean NOT NULL,
            PRIMARY KEY (match_sk, game_number)
        );
        """
    )
    db_connection.execute(
        """
        CREATE TABLE marts.fct_player_match_point_stats (
            match_sk bigint NOT NULL,
            event_sk bigint NOT NULL,
            player_sk bigint NOT NULL,
            opponent_player_sk bigint NOT NULL,
            player_side smallint NOT NULL,
            source_system text NOT NULL,
            gender_category text NOT NULL,
            best_of integer,
            is_rating_eligible boolean NOT NULL,
            has_6_6_decider boolean NOT NULL,
            has_sudden_death_11_10 boolean NOT NULL,
            is_point_log_complete boolean NOT NULL,
            points_played smallint NOT NULL,
            points_won smallint NOT NULL,
            points_lost smallint NOT NULL,
            serve_points smallint NOT NULL,
            serve_won smallint NOT NULL,
            serve_lost smallint NOT NULL,
            receive_points smallint NOT NULL,
            receive_won smallint NOT NULL,
            receive_lost smallint NOT NULL,
            PRIMARY KEY (match_sk, player_sk)
        );
        """
    )
    db_connection.execute(
        """
        CREATE TABLE marts.fct_team_rubber_results (
            match_sk bigint PRIMARY KEY,
            event_sk bigint NOT NULL,
            source_system text NOT NULL,
            parent_document_code text NOT NULL,
            p1_team_result text,
            p2_team_result text
        );
        INSERT INTO marts.fct_team_rubber_results VALUES
            (1001, 10, 'wtt', 'TEAM-1', 'W', 'L');
        """
    )
    db_connection.execute(
        """
        CREATE TABLE marts.mart_metadata (
            built_at_utc timestamptz NOT NULL
        );
        """
    )

    db_connection.execute(
        """
        INSERT INTO marts.dim_events VALUES
            (
                10, '2001', 'wtt', 'Tokyo Open', 'WTT Star Contender', 'Star Contender',
                2025, '2025-01-10', '2025-01-14', 5, 'Japan', 'Tokyo', 'asia',
                'DHS', 'Butterfly', true, true, true, true
            ),
            (
                20, '2002', 'wtt', 'Berlin Open', 'WTT Contender', 'Contender',
                2025, '2025-02-10', '2025-02-14', 5, 'Germany', 'Berlin', 'europe',
                'DHS', 'Stiga', true, true, true, true
            ),
            (
                25, 'plnt-premier-2024-2025', 'russia', 'PLNT Premier League 2024-2025',
                'National League', 'PLNT Premier League',
                2024, '2024-10-01', '2025-06-15', 258, 'Russia', NULL, 'europe',
                NULL, NULL, true, true, false, false
            ),
            (
                26, 'kttp:23-T', 'korea', '2025 KTTP Pro Table Tennis League Final',
                'Pro League', 'KTTP Pro Table Tennis League',
                2025, '2025-11-14', '2025-11-16', 3, 'Korea Republic', NULL, 'asia',
                NULL, NULL, true, true, false, false
            );
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts.dim_players VALUES
            (
                101, '100101', 'CHEN Alice', 'CHEN', 'Alice',
                'CHN', 'China', 'CHN', 'China', '2000-03-15', 'F',
                'Left', 'Shakehand', 'Attacker', NULL, true
            ),
            (
                102, '100102', 'SATO Cara', 'SATO', 'Cara',
                'JPN', 'Japan', 'JPN', 'Japan', '1999-07-20', 'F',
                'Right', 'Shakehand', 'Defender', NULL, true
            );
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts.dim_matches VALUES
            (1001, 10, 'women', 'singles', false, false),
            (1002, 20, 'women', 'singles', false, false),
            (1003, 25, 'women', 'singles', false, false),
            (1004, 26, 'women', 'singles', false, false);
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts.fct_senior_singles_matches VALUES
            (
                1001, 10, 'wtt', false, NULL, NULL, 101, 102, 101, 102, 1, 'women',
                'SF', 'knockout', 5,
                '2025-01-12 10:00:00+00', '2025-01-12 19:00:00',
                'best_of_5', 5, NULL, 11, 2, 99, 'standard',
                'played', false, true, true, false,
                3, 1, 41, 30
            ),
            (
                1002, 20, 'wtt', false, NULL, NULL, 102, 101, 102, 101, 1, 'women',
                'F', 'knockout', 6,
                '2025-02-12 12:00:00+00', '2025-02-12 13:00:00',
                'best_of_5', 5, NULL, 11, 2, 99, 'first_to_6_sd',
                'played', false, true, true, false,
                3, 2, 49, 44
            ),
            (
                1003, 25, 'russia', true, 'plnt:100', 1, 101, 102, 101, 102, 1, 'women',
                'LEAGUE', 'league', 11,
                '2025-03-12 09:00:00+00', '2025-03-12 12:00:00',
                'best_of_5', 5, NULL, 11, 1, 11, 'first_to_7_sd',
                'played', false, true, true, false,
                3, 2, 46, 44
            ),
            (
                1004, 26, 'korea', false, NULL, NULL, 102, 101, 102, 101, 1, 'women',
                'F', 'knockout', 90,
                '2025-11-16 05:00:00+00', '2025-11-16 14:00:00',
                'best_of_5', 5, NULL, 11, 2, NULL, 'first_to_6_deuce',
                'played', false, true, true, false,
                3, 2, 46, 44
            );
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts.fct_senior_singles_games VALUES
            (1001, 1, 11, 7, 0, 11, 7, 4, 1, true, true),
            (1001, 2, 11, 9, 0, 11, 9, 2, 1, true, true),
            (1001, 3, 8, 11, 0, 8, 11, 3, 2, true, true),
            (1001, 4, 11, 3, 0, 11, 3, 8, 1, true, true),
            (1002, 1, 11, 9, 0, 11, 9, 2, 1, true, true),
            (1002, 2, 7, 11, 0, 7, 11, 4, 2, true, true),
            (1002, 3, 11, 8, 0, 11, 8, 3, 1, true, true),
            (1002, 4, 9, 11, 0, 9, 11, 2, 2, true, true),
            (1002, 5, 11, 5, 0, 11, 5, 6, 1, true, true),
            (1003, 1, 11, 10, 0, 11, 10, 1, 1, true, true),
            (1003, 2, 8, 11, 0, 8, 11, 3, 2, true, true),
            (1003, 3, 11, 7, 0, 11, 7, 4, 1, true, true),
            (1003, 4, 9, 11, 0, 9, 11, 2, 2, true, true),
            (1003, 5, 7, 5, 0, 7, 5, 2, 1, true, true),
            (1004, 1, 11, 9, 0, 11, 9, 2, 1, true, true),
            (1004, 2, 8, 11, 0, 8, 11, 3, 2, true, true),
            (1004, 3, 11, 8, 0, 11, 8, 3, 1, true, true),
            (1004, 4, 9, 11, 0, 9, 11, 2, 2, true, true),
            (1004, 5, 7, 5, 0, 7, 5, 2, 1, true, true);
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts.fct_player_match_point_stats VALUES
            (
                1001, 10, 101, 102, 1, 'wtt', 'women', 5, true, false, false, true,
                2, 1, 1, 1, 1, 0, 1, 0, 1
            ),
            (
                1001, 10, 102, 101, 2, 'wtt', 'women', 5, true, false, false, true,
                2, 1, 1, 1, 1, 0, 1, 0, 1
            ),
            -- Non-rating-eligible row (e.g. T.League Victory Match) must be excluded.
            (
                1002, 20, 102, 101, 1, 'tleague', 'women', 1, false, false, false, true,
                20, 11, 9, 10, 6, 4, 10, 5, 5
            ),
            (
                1002, 20, 101, 102, 2, 'tleague', 'women', 1, false, false, false, true,
                20, 9, 11, 10, 5, 5, 10, 4, 6
            );
        """
    )
    db_connection.execute(
        "INSERT INTO marts.mart_metadata VALUES ('2026-11-28 18:00:00+00');"
    )
    db_connection.execute(
        """
        INSERT INTO ingest_wtt.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'wtt_events', '2025', 'succeeded',
            %s, %s, 200, 1
        );
        """,
        (
            datetime(2026, 11, 28, 17, 50, tzinfo=UTC),
            datetime(2026, 11, 28, 17, 55, tzinfo=UTC),
        ),
    )

    try:
        yield
    finally:
        db_connection.execute("DROP SCHEMA IF EXISTS marts CASCADE;")


@pytest.mark.usefixtures("_marts_fixture")
def test_glicko_build_and_export_roundtrip_against_postgres(
    test_settings: Settings,
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Verify Glicko-2 COPY column order and real Postgres Parquet export."""
    dry_matches, dry_players, _ = build_and_store_ratings(
        test_settings,
        Glicko2Config(),
        dry_run=True,
    )
    assert (dry_matches, dry_players) == (4, 2)
    count_after_dry = db_connection.execute(
        "SELECT count(*) AS cnt FROM analytics.fct_glicko_match_ratings;"
    ).fetchone()
    assert count_after_dry == {"cnt": 0}

    matches_rated, players_rated, _ = build_and_store_ratings(
        test_settings,
        Glicko2Config(),
        dry_run=False,
    )
    assert (matches_rated, players_rated) == (4, 2)

    match_rows = db_connection.execute(
        """
        SELECT *
        FROM analytics.fct_glicko_match_ratings
        ORDER BY match_sk ASC;
        """
    ).fetchall()
    assert len(match_rows) == 4
    first_match = match_rows[0]
    assert first_match["match_sk"] == 1001
    assert first_match["p1_pre_rating"] == pytest.approx(1500.0)
    assert first_match["p1_pre_rd"] == pytest.approx(350.0)
    assert first_match["p1_pre_vol"] == pytest.approx(0.06)
    assert first_match["p1_post_rating"] > 1500.0
    assert first_match["p1_post_rd"] < 350.0
    assert first_match["p1_expected_win_prob"] == pytest.approx(0.5)
    assert first_match["p1_actual_score"] == pytest.approx(1.0)

    table_rows = db_connection.execute(
        """
        SELECT match_sk, table_group, p1_actual_score
        FROM analytics.fct_table_type_glicko_match_ratings
        ORDER BY match_sk ASC;
        """
    ).fetchall()
    assert [row["table_group"] for row in table_rows] == ["Asian", "European"]

    set_rows = db_connection.execute(
        """
        SELECT match_sk, games_won_p1, games_won_p2, p1_actual_score
        FROM analytics.fct_glicko_set_ratings
        ORDER BY match_sk ASC;
        """
    ).fetchall()
    assert len(set_rows) == 4
    assert set_rows[0]["games_won_p1"] == 3
    assert set_rows[0]["games_won_p2"] == 1
    assert set_rows[0]["p1_actual_score"] == pytest.approx(0.75)

    point_rows = db_connection.execute(
        """
        SELECT match_sk, points_won_p1, points_won_p2, p1_actual_score
        FROM analytics.fct_glicko_point_ratings
        ORDER BY match_sk ASC;
        """
    ).fetchall()
    assert len(point_rows) == 4
    assert point_rows[0]["points_won_p1"] == 41
    assert point_rows[0]["points_won_p2"] == 30
    assert point_rows[0]["p1_actual_score"] == pytest.approx(41.0 / 71.0)

    category_rows = db_connection.execute(
        """
        SELECT category, match_sk, p1_player_sk, won_p1, won_p2, rating_seq
        FROM analytics.fct_category_glicko_ratings
        ORDER BY category ASC, rating_seq ASC;
        """
    ).fetchall()
    # No deciding game in 1001 (3-1), one deuce (11-10 in 1003), and the final of 1004
    # counts. Match 1002 has points on serve, but is not eligible there.
    assert [tuple(row.values()) for row in category_rows] == [
        ("deciders", 1002, 102, 1, 0, 1),
        ("deciders", 1003, 101, 1, 0, 2),
        ("deciders", 1004, 102, 1, 0, 3),
        ("deuce", 1003, 101, 1, 0, 1),
        ("finals", 1002, 102, 1, 0, 1),
        ("finals", 1004, 102, 1, 0, 2),
        ("serve_receive", 1001, 101, 1, 0, 1),
        ("serve_receive", 1001, 102, 1, 0, 2),
    ]

    meta_rows = db_connection.execute(
        """
        SELECT matches_rated, players_rated, config
        FROM analytics.glicko_run_metadata;
        """
    ).fetchall()
    assert len(meta_rows) == 1
    assert meta_rows[0]["matches_rated"] == 4
    assert meta_rows[0]["players_rated"] == 2
    assert meta_rows[0]["config"]["update_mode"] == "match"

    assert meta_rows[0]["config"]["categories"]["finals"] == {"rows": 2, "players": 2}

    # Exercise every SQL export query against real PostgreSQL tables.
    counts = export_all(test_settings, output_dir=tmp_path)
    expected_files = {q.filename for q in EXPORT_QUERIES}
    assert SERVE_RECEIVE_FILENAME in expected_files
    assert set(counts) == expected_files
    for filename in expected_files:
        path = tmp_path / filename
        assert path.exists()
        assert pl.read_parquet(path).height == counts[filename]

    exported_matches = pl.read_parquet(tmp_path / "fct_senior_singles_matches.parquet")
    assert "decider_game_rule" in exported_matches.columns
    assert exported_matches["decider_game_rule"].to_list() == [
        "standard",
        "first_to_6_sd",
        "first_to_7_sd",
        "first_to_6_deuce",
    ]

    exported_games = pl.read_parquet(tmp_path / "fct_senior_singles_games.parquet")
    for col in (
        "starting_points",
        "p1_points_played",
        "p2_points_played",
        "is_rating_eligible",
    ):
        assert col in exported_games.columns

    exported_players = pl.read_parquet(tmp_path / "dim_players.parquet")
    # Exact list on purpose: these files are public, so a new column (a birth date
    # under any name) must fail here until someone has approved it.
    assert set(exported_players.columns) == {
        "player_sk",
        "ittf_id",
        "player_name",
        "country_code",
        "country_name",
        "organization_code",
        "organization_name",
        "age",
        "gender",
        "hand",
        "grip",
        "style",
        "head_shot",
        "has_wtt_profile",
    }
    assert exported_players.height == 2

    # The newest rating of each player: 102 won the last final. Serving and receiving
    # are two rows for one player.
    categories = pl.read_parquet(tmp_path / "player_category_ratings.parquet")
    assert categories.group_by("category").len().sort("category").rows() == [
        ("deciders", 2),
        ("deuce", 2),
        ("finals", 2),
        ("receive", 2),
        ("serve", 2),
    ]
    finals = dict(
        categories.filter(pl.col("category") == "finals")
        .select("player_sk", "last_match_date")
        .iter_rows()
    )
    assert {day.isoformat() for day in finals.values()} == {"2025-11-16"}

    sr_stats = pl.read_parquet(tmp_path / SERVE_RECEIVE_FILENAME)
    assert sr_stats.height == 2
    assert set(sr_stats["source_system"].to_list()) == {"wtt"}
    alice_sr = sr_stats.filter(pl.col("player_sk") == 101).row(0, named=True)
    assert alice_sr["source_system"] == "wtt"
    assert alice_sr["Matches"] == 1
    assert alice_sr["Points Played"] == 2
    assert alice_sr["Serve Points"] == 1
    assert alice_sr["Serve Won"] == 1
    assert alice_sr["Receive Points"] == 1
    assert alice_sr["Receive Won"] == 0

    meta = json.loads((tmp_path / "snapshot_metadata.json").read_text(encoding="utf-8"))
    assert meta["marts_built_at_utc"] == "2026-11-28 18:00 UTC"
    assert meta["last_collected_at_utc"] == "2026-11-28 17:55 UTC"
    assert meta["exported_at_utc"]


@pytest.mark.usefixtures("_marts_fixture")
def test_category_matches_follow_the_site(
    test_settings: Settings, db_connection: Connection[Any], tmp_path: Path
) -> None:
    """The rating and the win rate count the same finals, deciders and deuce."""
    # A final in a team tie, a fixed format and a walkover, which must all stay out.
    db_connection.execute(
        """
        INSERT INTO marts.dim_matches
        SELECT n, 10, 'women', 'singles', false, false
        FROM generate_series(1005, 1007) AS n;
        INSERT INTO marts.fct_senior_singles_matches
        SELECT (jsonb_populate_record(m, jsonb_build_object(
            'match_sk', x.match_sk, 'is_team_rubber', x.is_team_rubber,
            'match_format', x.match_format, 'result_type', x.result_type,
            'is_default_result', x.result_type <> 'played',
            'games_won_p1', x.won, 'games_won_p2', x.lost
        ))).*
        FROM marts.fct_senior_singles_matches AS m
        CROSS JOIN (VALUES
            (1005, true, 'best_of_5', 'played', 3, 1),
            (1006, true, 'fixed_3_games', 'played', 2, 1),
            (1007, false, 'best_of_5', 'walkover', 3, 2)
        ) AS x (match_sk, is_team_rubber, match_format, result_type, won, lost)
        WHERE m.match_sk = 1002;
        """
    )
    results = db_connection.execute(FETCH_CATEGORY_RESULTS_SQL).fetchall()
    ours = {
        (row["category"], row["match_sk"], row["won_p1"], row["won_p2"])
        for row in results
        if row["category"] != "serve_receive"
    }
    build_and_store_ratings(test_settings, Glicko2Config())  # The export needs them.
    export_all(test_settings, output_dir=tmp_path)
    site = clutch_matches(
        pl.read_parquet(tmp_path / "fct_senior_singles_matches.parquet"),
        pl.read_parquet(tmp_path / "fct_senior_singles_games.parquet"),
    )
    p1 = {row["match_sk"]: row["p1_player_sk"] for row in results}
    assert ours == {
        (kind, match_sk, won, played - won)
        for match_sk, player_sk, played, won, kind in site.iter_rows()
        if player_sk == p1[match_sk]
    }
    assert {match_sk for _, match_sk, _, _ in ours} == {1002, 1003, 1004}


@pytest.mark.usefixtures("_marts_fixture")
def test_glicko_fetch_orders_start_date_local_and_same_day_rounds(
    db_connection: Connection[Any],
    test_settings: Settings,
) -> None:
    """Verify start_date_local fallback and same-day round_order precedence."""
    db_connection.execute(
        """
        INSERT INTO marts.dim_events VALUES
            (
                30, '2722', 'wtt', 'WTT Contender Rio', 'WTT Contender',
                'WTT Contender', 2023, DATE '2023-08-07', DATE '2023-08-13', 7,
                'Brazil', 'Rio', 'americas', 'DHS', 'DHS',
                true, true, false, true
            );
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts.fct_senior_singles_matches VALUES
            -- Qualifying on Aug 8 with UTC timestamp.
            (
                2001, 30, 'wtt', false, NULL, NULL, 101, 102, 101, 102, 1,
                'men', 'QUAL', 'qualifying', 11,
                TIMESTAMPTZ '2023-08-08 14:00:00+00',
                TIMESTAMP '2023-08-08 11:00:00',
                'best_of_5', 5, NULL, 11, 2, 99, 'standard',
                'played', false, true, true, false,
                3, 1, 41, 30
            ),
            -- R32 on Aug 10 with NULL UTC timestamp but valid start_date_local.
            -- Must rate AFTER Qualifying (Aug 8), not fall back to Aug 7!
            (
                2002, 30, 'wtt', false, NULL, NULL, 101, 102, 101, 102, 1,
                'men', 'R32', 'knockout', 50,
                NULL,
                TIMESTAMP '2023-08-10 16:20:00',
                'best_of_5', 5, NULL, 11, 2, 99, 'standard',
                'played', false, true, true, false,
                3, 0, 33, 20
            ),
            -- Same-day AM/PM typo: Final timestamp is earlier than SF,
            -- but round_order (80 < 90) must keep SF before Final.
            (
                2003, 30, 'wtt', false, NULL, NULL, 101, 102, 101, 102, 1,
                'men', 'F', 'knockout', 90,
                TIMESTAMPTZ '2023-08-13 08:00:00+00',
                TIMESTAMP '2023-08-13 05:00:00',
                'best_of_5', 5, NULL, 11, 2, 99, 'standard',
                'played', false, true, true, false,
                3, 2, 50, 48
            ),
            (
                2004, 30, 'wtt', false, NULL, NULL, 101, 102, 101, 102, 1,
                'men', 'SF', 'knockout', 80,
                TIMESTAMPTZ '2023-08-13 20:00:00+00',
                TIMESTAMP '2023-08-13 17:00:00',
                'best_of_5', 5, NULL, 11, 2, 99, 'standard',
                'played', false, true, true, false,
                3, 1, 40, 32
            ),
            -- Cross-stage same-day check (e.g. WTT Muscat: morning GROUP=20
            -- at 05:00 UTC before afternoon QER-=10 at 15:00 UTC).
            (
                2005, 30, 'wtt', false, NULL, NULL, 101, 102, 101, 102, 1,
                'men', 'GROUP', 'group', 20,
                TIMESTAMPTZ '2023-08-07 05:00:00+00',
                TIMESTAMP '2023-08-07 09:00:00',
                'best_of_5', 5, NULL, 11, 2, 99, 'standard',
                'played', false, true, true, false,
                3, 1, 40, 32
            ),
            (
                2006, 30, 'wtt', false, NULL, NULL, 101, 102, 101, 102, 1,
                'men', 'QUAL', 'qualifying', 10,
                TIMESTAMPTZ '2023-08-07 15:00:00+00',
                TIMESTAMP '2023-08-07 19:00:00',
                'best_of_5', 5, NULL, 11, 2, 99, 'standard',
                'played', false, true, true, false,
                3, 2, 49, 46
            );
        """
    )

    build_and_store_ratings(test_settings, Glicko2Config(rd_decay_days=None))

    rows = db_connection.execute(
        """
        SELECT match_sk, rating_date, rating_seq
        FROM analytics.fct_glicko_match_ratings
        WHERE event_sk = 30
        ORDER BY rating_seq ASC;
        """
    ).fetchall()
    assert [r["match_sk"] for r in rows] == [2005, 2006, 2001, 2002, 2004, 2003]
    assert str(rows[3]["rating_date"]) == "2023-08-10"
