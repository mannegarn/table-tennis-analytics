"""Integration tests for ``tt_stats.summary`` against PostgreSQL."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from psycopg import Connection

from tt_stats import summary
from tt_stats.summary import build_summary_markdown, write_summary

pytestmark = pytest.mark.integration


def test_build_summary_markdown_empty_database(db_connection: Connection[Any]) -> None:
    """Summary SQL queries run cleanly even on a freshly migrated empty database."""
    md = build_summary_markdown(db_connection)
    assert "# Database Data Summary" in md
    assert "## Executive Data Overview" in md
    assert "## High-Level Data Coverage" in md
    assert "## TTBL Ingestion Coverage" in md
    assert "## TTBL Damen Ingestion Coverage" in md
    assert "## Japan T.League Ingestion Coverage" in md
    assert "## ETTU Ingestion Coverage" in md
    assert "## Polish Superliga/Ekstraklasa Ingestion Coverage" in md
    assert "## Major League Table Tennis Ingestion Coverage" in md
    assert "## All-Japan Championships Ingestion Coverage" in md
    assert "## UK Competitions Ingestion Coverage" in md
    assert "## Chinese Domestic Ingestion Coverage" in md
    assert "## Swedish Competitions Ingestion Coverage" in md
    assert "## ITTF Results Ingestion Coverage" in md
    assert "## Ultimate Table Tennis Ingestion Coverage" in md
    assert "## Ukrainian Competitions Ingestion Coverage" in md
    assert "## Russian Competitions Ingestion Coverage" in md
    assert "## Korean Competitions Ingestion Coverage" in md
    assert "## Spanish Leagues Ingestion Coverage" in md
    assert "## Table Inventory" in md
    assert "`ingest_wtt.events_by_year_raw`" in md
    assert "`ingest_ttbl.matches_raw`" in md
    assert "`ingest_ttbl_damen.matches_raw`" in md
    assert "`ingest_tleague.matches_raw`" in md
    assert "`ingest_ettu.category_matches_raw`" in md
    assert "`ingest_pl_superliga.matches_raw`" in md
    assert "`ingest_mltt.matches_raw`" in md
    assert "`ingest_jtta.matches_raw`" in md
    assert "`ingest_uk.matches_raw`" in md
    assert "`ingest_uk.nationals_match_cards_raw`" in md
    assert "`ingest_china.events_raw`" in md
    assert "`ingest_sweden.ttstat_matches_raw`" in md
    assert "`ingest_results_ittf.day_matches_raw`" in md
    assert "`ingest_utt.matches_raw`" in md
    assert "`ingest_ukraine.tournaments_raw`" in md
    assert "`ingest_russia.plnt_results_raw`" in md
    assert "`ingest_korea.ksoc_matches_raw`" in md
    assert "`ingest_korea.kttp_results_raw`" in md
    assert "`ingest_spain.jornadas_raw`" in md
    assert "`ingest_spain.player_histories_raw`" in md


def test_write_summary_and_cli_with_seeded_rows(
    test_settings: Any,
    db_connection: Connection[Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Summary reports seeded ingest/ITTF/run counts and CLI writes output file."""
    _ = test_settings
    now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    db_connection.execute(
        """
        INSERT INTO ingest_wtt.events_by_year_raw (
            year, payload, http_status, source_final_count, source_original_count,
            received_count, payload_sha256, source, fetched_at
        )
        VALUES (
            2025, '[]'::jsonb, 200, 1, 1, 1, repeat('a', 64), 'wtt_api', %s
        );
        """,
        (now,),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_wtt.events_unpacked (
            source_year, event_id, event_name, start_date, end_date
        )
        VALUES (2025, 2501, 'Test Summary Open', %s, %s);
        """,
        (date(2025, 4, 1), date(2025, 4, 5)),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ittf.ittf_player_profiles (
            player_id, style, grip, hand, source, http_status, fetched_at
        )
        VALUES (10001, 'Attacker', 'Shakehand', 'Right', 'master_players.csv', 200, %s);
        """,
        (now,),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_wtt.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES ('wtt_events', '2025', 'succeeded', %s, %s, 200, 1);
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ttbl.gameday_targets (
            competition, season, gameday_index, gameday_name, gameday_type,
            is_current_season
        )
        VALUES
            ('bundesliga', '2025-2026', 1, '1. Spieltag', 'Normal', true),
            ('pokal', '2025-2026', 2, 'Achtelfinale', 'Pokal', true);
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ttbl.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES ('ttbl_gameday', '2025-2026:1', 'succeeded', %s, %s, 200, 1);
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ttbl_damen.group_targets (
            season, group_id, season_slug, competition_type, group_slug,
            group_name, group_type, is_current_season
        )
        VALUES (
            '2025-2026', '493084', '25--26', 'ligen', '1._Bundesliga',
            '1. Bundesliga', 'RegularSeason', false
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ttbl_damen.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES ('ttbl_damen_group', '2025-2026:493084', 'succeeded', %s, %s, 200, 1);
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_tleague.season_targets (
            season, season_start_year, is_current_season
        )
        VALUES ('2025-2026', 2025, true);
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_tleague.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES ('tleague_schedule', '2025-2026', 'succeeded', %s, %s, 200, 1);
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_tleague.players_raw (
            player_id, season, season_start_year, payload, http_status,
            received_count, payload_sha256, fetched_at
        )
        VALUES
            (
                '10002', '2025-2026', 2025,
                '{"player_id": "10002"}'::jsonb,
                200, 1, repeat('a', 64), %s
            ),
            (
                '99999', '2025-2026', 2025,
                '{"player_id": "99999", "not_found": true}'::jsonb,
                200, 0, repeat('b', 64), %s
            );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ettu.event_targets (
            event_id, event_name, competition_family, start_date, end_date,
            event_status, raw_event
        )
        VALUES (
            70, '2025 CCB EUROPE TOP 16', 'europe_top_16', %s, %s,
            15, '{"id": 70}'::jsonb
        );
        """,
        (date(2025, 2, 20), date(2025, 2, 23)),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ettu.category_targets (
            event_category_id, event_id, category_abbr, category_name,
            participant_type_id, gender_id, raw_category, stages_json
        )
        VALUES (
            295, 70, 'MS', '2025 CCB EUROPE TOP 16', 1, 1,
            '{"id": 295}'::jsonb, '[]'::jsonb
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ettu.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES ('ettu_category_matches', '295', 'succeeded', %s, %s, 200, 15);
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_pl_superliga.league_targets (
            league_id, season_id, season, season_start_year, division,
            league_name, is_current_season
        )
        VALUES (
            73, 17, '2025-2026', 2025, 'men_superliga',
            'Lotto Superliga mężczyzn', true
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_pl_superliga.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES ('pl_superliga_match', '7331', 'succeeded', %s, %s, 200, 4);
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_mltt.season_targets (
            season_id, season_number, season, season_start_year, season_name,
            start_date, end_date, is_current_season, raw_season
        )
        VALUES (
            '0e4e3575-5ac3-4afc-ba87-3930103569f0', 3, '2025-2026', 2025,
            'Season 3', %s, %s, false,
            '{"id": "0e4e3575-5ac3-4afc-ba87-3930103569f0"}'::jsonb
        );
        """,
        (date(2025, 9, 5), date(2026, 4, 19)),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_mltt.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'mltt_match_result', '11111111-1111-1111-1111-111111111111',
            'succeeded', %s, %s, 200, 5
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_jtta.edition_targets (
            fiscal_year, event_year, edition_label, start_date, end_date,
            is_current_edition, raw_edition
        )
        VALUES (
            2025, 2026, '2026年全日本卓球選手権大会', %s, %s, true,
            '{"fiscal_year": 2025}'::jsonb
        );
        """,
        (date(2026, 1, 20), date(2026, 1, 25)),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_jtta.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'jtta_matches', '2025:MS', 'succeeded', %s, %s, 200, 224
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_uk.division_targets (
            division_id, competition_id, competition_group, season,
            season_start_year, competition_name, division_name, division_stage,
            is_current_season, raw_competition, raw_division
        )
        VALUES (
            8606, 9001, 'senior_premier', '2025-2026', 2025,
            'Senior British Club League 2025/26', 'Premier Division',
            'regular', true, '{"id": 9001}'::jsonb, '{"id": 8606}'::jsonb
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_uk.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'uk_match_card', '892922', 'succeeded', %s, %s, 200, 7
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_china.event_targets (
            event_key, upstream_source, competition_type, season, event_name,
            gender_scope, source_identifier, start_date, end_date, country,
            city, is_first_to_8_games, is_current_season, is_active,
            stage_dates
        )
        VALUES (
            '2025_national_games_adult', 'zh_wikipedia', 'national_games',
            2025, '15th National Games of China (Adult)', 'BOTH',
            '中华人民共和国第十五届运动会乒乓球比赛 (成年组)', %s, %s, 'MAC',
            'Macau', false, false, true, '{}'::jsonb
        );
        """,
        (date(2025, 11, 7), date(2025, 11, 20)),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_china.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'china_zhwiki_page', '2025_national_games_adult', 'succeeded',
            %s, %s, 200, 68
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_sweden.ttstat_season_targets (
            season_id, season, season_start_year, gender_scope, phase,
            event_label, part_label, is_current_season, expected_ties_count
        )
        VALUES (
            773, '2026-2027', 2026, 'M', 'regular',
            'Pingisligan herrar', 'Grundserien', true, 21
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_sweden.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'sweden_ttstat_match', '7607', 'succeeded',
            %s, %s, 200, 8
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_results_ittf.event_targets (
            champ_code, upstream_source, wtt_event_id, event_year, event_name,
            competition_family, location, logo_country_code, start_date,
            end_date, champ_dates, event_keys, is_active
        )
        VALUES (
            'TTE2994', 'results_ittf', 2994, 2024,
            '27th ITTF-Asian Table Tennis Championships 2024',
            'continental_championships', 'Astana, Kazakhstan', 'KAZ',
            %s, %s, '["2024-10-13"]'::jsonb,
            '["M.SINGLES-----------"]'::jsonb, true
        );
        """,
        (date(2024, 10, 7), date(2024, 10, 13)),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_results_ittf.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'results_ittf_day_matches', 'TTE2994:2024-10-13', 'succeeded',
            %s, %s, 200, 24
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_utt.season_targets (
            season_number, season_document_id, season_api_id, published_at,
            is_active_upstream, is_current_season, raw_season
        )
        VALUES (
            7, 'uttseason7docid000000007', 7, %s,
            true, true,
            '{"id": 7, "title": "7", "activeSeason": true}'::jsonb
        );
        """,
        (now,),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_utt.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'utt_match_center', '7-dempo-goa-challengers-vs-u-mumba-tt-58d932',
            'succeeded', %s, %s, 200, 5
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ukraine.tournament_targets (
            tournament_slug, is_active
        )
        VALUES ('men-championship-2026', true);
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ukraine.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'ukraine_tournament', 'men-championship-2026',
            'succeeded', %s, %s, 200, 86
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_russia.plnt_targets (
            season_id, league_id, sex_id, season_name,
            season_start_year, season_end_year, league_name, sex_name,
            is_current_season, is_active
        )
        VALUES (
            34, 1, 1, '2025-2026', 2025, 2026,
            'Премьер-лига', 'Мужской', false, true
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_russia.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'russia_plnt_results', '34:1:1',
            'succeeded', %s, %s, 200, 142
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_korea.ksoc_event_targets (
            to_cd, event_name_ko, competition_family,
            start_date, end_date, is_active
        )
        VALUES (
            '202514178', '제79회 전국남녀종합탁구선수권대회', 'nationals',
            %s, %s, true
        );
        """,
        (date(2026, 1, 21), date(2026, 1, 27)),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_korea.kttp_competition_targets (
            competition_key, competition_num, competition_type,
            competition_year, competition_name_ko, is_active
        )
        VALUES (
            '23-T', 23, 'T', 2025, '2025 두나무 프로탁구리그 Final', true
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_korea.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'korea_ksoc_match', '202514178:09A11:T:091001',
            'succeeded', %s, %s, 200, 1
        );
        """,
        (now, now),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_spain.division_targets (
            season, liga_id, grupo, subgrupo, sexo, liga_code,
            season_start_year, tempo_b64, division_name, collection_mode,
            jornada_numbers, is_current_season, is_active
        )
        VALUES (
            '2024-2025', 1, 0, '', 'M', 'MQ==',
            2024, 'MjAyNC0yMDI1', 'Superdivisión Masculina', 'jornada',
            ARRAY[1, 2]::smallint[], false, true
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO ingest_spain.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status,
            received_count
        )
        VALUES (
            'spain_jornada', '2024-2025:1:0::M:1',
            'succeeded', %s, %s, 200, 6
        );
        """,
        (now, now),
    )

    out_path = tmp_path / "data-summary.md"
    written = write_summary(out_path)
    assert written == out_path
    text = out_path.read_text(encoding="utf-8")
    assert "## Ingestion Run History" in text
    assert "wtt_events" in text
    assert "## TTBL Ingestion Run History" in text
    assert "ttbl_gameday" in text
    assert "## TTBL Damen Ingestion Run History" in text
    assert "ttbl_damen_group" in text
    assert "## Japan T.League Ingestion Run History" in text
    assert "tleague_schedule" in text
    assert "## ETTU Ingestion Run History" in text
    assert "ettu_category_matches" in text
    assert "## Polish Superliga/Ekstraklasa Ingestion Run History" in text
    assert "pl_superliga_match" in text
    assert "## MLTT Ingestion Run History" in text
    assert "mltt_match_result" in text
    assert "## All-Japan Championships Ingestion Run History" in text
    assert "jtta_matches" in text
    assert "## UK Competitions Ingestion Run History" in text
    assert "uk_match_card" in text
    assert "## Chinese Domestic Ingestion Run History" in text
    assert "china_zhwiki_page" in text
    assert "## Swedish Competitions Ingestion Run History" in text
    assert "sweden_ttstat_match" in text
    assert "## ITTF Results Ingestion Run History" in text
    assert "results_ittf_day_matches" in text
    assert "## Ultimate Table Tennis Ingestion Run History" in text
    assert "utt_match_center" in text
    assert "## Ukrainian Competitions Ingestion Coverage (`ingest_ukraine`)" in text
    assert "## Ukrainian Competitions Ingestion Run History" in text
    assert "ukraine_tournament" in text
    assert "## Russian Competitions Ingestion Coverage (`ingest_russia`)" in text
    assert "## Russian Competitions Ingestion Run History" in text
    assert "russia_plnt_results" in text
    assert "## Korean Competitions Ingestion Coverage (`ingest_korea`)" in text
    assert "## Korean Competitions Ingestion Run History" in text
    assert "korea_ksoc_match" in text
    assert "## Spanish Leagues Ingestion Coverage (`ingest_spain`)" in text
    assert "## Spanish Leagues Ingestion Run History" in text
    assert "spain_jornada" in text
    assert "Season 7 to Season 7" in text
    assert "2025-02-20 to 2025-02-23" in text
    assert "1 not_found sentinels" in text
    assert "2025-2026 to 2025-2026" in text
    assert "Bundesliga 0/1, Pokal 0/1" in text
    assert "Bundesliga 0, Pokal 0" in text
    assert "### ITTF Profiles by Source" in text
    assert "master_players.csv" in text

    cli_path = tmp_path / "cli-summary.md"
    assert summary.main(["--output", str(cli_path)]) == 0
    assert cli_path.exists()
    assert "Summary written to" in capsys.readouterr().out
