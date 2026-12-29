# Database Data Summary

- **Generated at**: 2026-12-29 01:58:47 UTC
- **Database**: `tt_stats` (5532 MB)
- **Applied migrations**: 60

## Executive Data Overview

| Entity | Actual Count | Usable Data Snapshot |
| --- | --- | --- |
| Tournaments | 2,970 | 539 with matches; 512 with sponsors |
| Matches | 203,057 | 202,973 with non-empty details (202,972 with players); 69,048 with commentary (6,931,730 rows) |
| Players | 13,213 | 12,472 with WTT profile; 2,931 with ITTF profile (2,931 total ITTF rows) |

## High-Level Data Coverage (Has Data vs. Does Not Have Data)

| Entity / Check | Total | Has Data | No Data | Notes |
| --- | --- | --- | --- | --- |
| Calendar years fetched -> have events | 102 | 93 (91.2%) | 9 (8.8%) | range 1926-2027, 2 pending |
| Tournaments -> match list fetched | 2,970 | 2,847 (95.9%) | 123 (4.1%) | 0 pending |
| Tournaments -> have matches (>0) | 2,970 | 539 (18.1%) | 2,431 (81.9%) | remaining fetched events returned [] or are pending |
| Tournaments -> sponsors fetched | 2,970 | 2,847 (95.9%) | 123 (4.1%) | 0 pending |
| Tournaments -> have sponsors (>0) | 2,970 | 512 (17.2%) | 2,458 (82.8%) | remaining fetched events had 0 sponsors or are pending |
| Matches -> match details fetched | 203,057 | 203,057 (100.0%) | 0 (0.0%) | 0 pending |
| Matches -> have non-empty details | 203,057 | 202,973 (100.0%) | 84 (0.0%) | 84 fetched rows returned empty {} |
| Matches -> have unpacked players | 203,057 | 202,972 (100.0%) | 85 (0.0%) | from match_details_players_unpacked |
| Matches -> commentary fetched | 203,057 | 203,057 (100.0%) | 0 (0.0%) | 0 pending |
| Matches -> have commentary (>0 rows) | 203,057 | 69,048 (34.0%) | 134,009 (66.0%) | 6,931,730 total rows |
| Seen players -> WTT details fetched | 13,213 | 13,213 (100.0%) | 0 (0.0%) | 138 pending |
| Seen players -> WTT profile unpacked | 13,213 | 12,472 (94.4%) | 741 (5.6%) | non-empty GetPlayers response |
| Seen players -> ITTF profile | 13,213 | 2,931 (22.2%) | 10,282 (77.8%) | 11,302 pending; 2,931 total ITTF rows |

## Tournaments & Calendar

- **Calendar years fetched**: 102 (1926-2027), with **93** having events and **9** empty.
- **Calendar event rows**: 2,972 unpacked from 2,991 raw items.
- **Distinct tournaments (`event_id`)**: 2,970 (date span: 1926-12-06 to 2027-12-12).

## Players & Profile Enrichment

- **Distinct players seen in matches**: 13,213
- **WTT `player_details_raw` rows**: 14,095 (unpacked: 13,354)
- **ITTF `ittf_player_profiles` rows**: 2,931 (2,931 matched to seen players, 0 not yet seen in WTT matches)

### ITTF Player Profiles Completeness (`ingest_ittf.ittf_player_profiles`)

| Field | Total Rows | Has Data | Missing / Empty |
| --- | --- | --- | --- |
| style | 2,931 | 2,846 (97.1%) | 85 (2.9%) |
| grip | 2,931 | 2,846 (97.1%) | 85 (2.9%) |
| hand | 2,931 | 2,846 (97.1%) | 85 (2.9%) |

### ITTF Profiles by Source

| Source | Rows | With Style | With Grip | With Hand |
| --- | --- | --- | --- | --- |
| 20260615_master_players.csv | 2,931 | 2,846 | 2,846 | 2,846 |

## TTBL Ingestion Coverage (`ingest_ttbl`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Seasons discovered | 5 | span: 2022-2023 to 2026-2027 |
| Gameday targets -> schedule fetched | 140 / 140 | 28 pending (Bundesliga 120/120, Pokal 20/20) |
| Finished ties -> matches fetched | 653 | 0 pending (Bundesliga 590, Pokal 63) |
| Seen league players -> profiles fetched | 694 | 0 pending |

## TTBL Damen Ingestion Coverage (`ingest_ttbl_damen`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Seasons discovered | 6 | span: 2021-2022 to 2026-2027 |
| Group targets -> schedule fetched | 41 / 41 | 6 pending |
| Finished ties -> matches fetched | 399 | 0 pending |

## Japan T.League Ingestion Coverage (`ingest_tleague`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Seasons discovered | 6 | span: 2021-2022 to 2026-2027 |
| Season targets -> schedules fetched | 6 / 6 | 1 pending |
| Finished ties -> matches fetched | 730 | 0 pending |
| Player profiles fetched | 250 | 11 not_found sentinels, 0 pending |

## ETTU Ingestion Coverage (`ingest_ettu`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| In-scope senior events discovered | 12 | dates: 2025-02-20 to 2027-06-30 |
| Category targets -> match payloads fetched | 19 / 19 | 1,094 raw fixtures, 4 pending |
| Event targets -> participant rosters fetched | 12 / 12 | 1,144 participant entries, 4 pending |

## Polish Superliga/Ekstraklasa Ingestion Coverage (`ingest_pl_superliga`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| In-scope leagues discovered (Superliga + Ekstraklasa) | 12 | seasons: 2021-2022 to 2026-2027 |
| League schedules fetched | 12 / 12 | 2 pending |
| Team tie protocols fetched | 1,131 | 4,399 raw rubbers, 0 pending |
| Club pages fetched (equipment & rosters) | 127 | 20 pending |
| Per-season player profiles fetched | 1,236 | 0 pending |

## Major League Table Tennis Ingestion Coverage (`ingest_mltt`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| In-scope seasons discovered | 3 | seasons: 2024-2025 to 2026-2027 |
| Weekend schedules fetched | 44 / 44 | 260 scheduled ties, 0 pending |
| Team tie box scores fetched | 218 | 1,090 raw rubbers, 0 pending |

## All-Japan Championships Ingestion Coverage (`ingest_jtta`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| In-scope editions discovered | 6 | years: 2021 to 2026 |
| Daily timetables fetched | 44 / 44 | 2,684 schedule slots, 0 pending |
| Senior singles match sheets fetched | 12 | 2,684 raw matches, 0 pending |

## British Clubs League Premier Ingestion Coverage (`ingest_uk`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| In-scope seasons discovered | 6 | seasons: 2021-2022 to 2026-2027 |
| Premier divisions fetched | 18 / 18 | 426 ties, 2 pending |
| Finished match cards fetched | 374 | 2,453 raw rubbers, 0 pending |

## Chinese Domestic Ingestion Coverage (`ingest_china`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Active event targets (`ingest_china.event_targets`) | 12 | Seasons 2021..2026 |
| Events fetched (`ingest_china.events_raw`) | 12 | 1,528 raw matches, 3 pending |
| Player profiles fetched (`ingest_china.players_raw`) | 70 | 0 pending |

## Swedish Competitions Ingestion Coverage (`ingest_sweden`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Pingisligan season-phases (`ingest_sweden.ttstat_season_targets`) | 24 | Seasons 2021-2022 to 2026-2027 |
| Pingisligan schedules fetched (`ingest_sweden.ttstat_schedules_raw`) | 24 | 2 pending |
| Pingisligan ties fetched (`ingest_sweden.ttstat_matches_raw`) | 636 | 4,281 raw rubbers, 0 pending |
| Pingisligan player bios (`ingest_sweden.ttstat_players_raw`) | 257 | 0 pending |
| Bordtennis-SM categories (`ingest_sweden.sbtf_category_matches_raw`) | 4 | 2 events, 4 categories, 241 raw matches, 0 pending |
| Bordtennis-SM rosters (`ingest_sweden.sbtf_event_participants_raw`) | 2 | 677 participant rows, 0 pending |

## ITTF Results Ingestion Coverage (`ingest_results_ittf`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Active senior events (`ingest_results_ittf.event_targets`) | 87 | Years 2021 to 2026 |
| Event metadata (`ingest_results_ittf.champs_raw`) | 87 | 0 pending |
| Daily match files (`ingest_results_ittf.day_matches_raw`) | 410 | 11,708 top-level match/tie payloads, 0 pending |

## Ultimate Table Tennis Ingestion Coverage (`ingest_utt`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| In-scope seasons (`ingest_utt.season_targets`) | 2 | Season 6 to Season 7 |
| Season fixtures (`ingest_utt.fixtures_raw`) | 2 | 47 scheduled ties, 0 pending |
| Team tie match-centers (`ingest_utt.matches_raw`) | 47 | 234 raw rubbers, 0 pending |

## Ukrainian Competitions Ingestion Coverage (`ingest_ukraine`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Active tournament targets (`ingest_ukraine.tournament_targets`) | 53 | 2 deactivated |
| Active tournaments fetched (`ingest_ukraine.tournaments_raw`) | 53 | 5,142 raw rubbers, 2 pending |
| Player overviews (`ingest_ukraine.players_raw`) | 575 | 0 pending |

## Russian Competitions Ingestion Coverage (`ingest_russia`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Active PLNT targets (`ingest_russia.plnt_targets`) | 24 | Seasons 2021-2022 to 2026-2027 |
| PLNT results fetched (`ingest_russia.plnt_results_raw`) | 24 | 16,639 raw records, 4 pending |
| Active FNTR flagship events (`ingest_russia.fntr_event_targets`) | 23 | Dates 2021-04-13 to 2027-11-11, 2 deactivated |
| FNTR event details (`ingest_russia.fntr_championship_details_raw`) | 22 | 56 active disciplines, 0 pending |
| FNTR rosters (`ingest_russia.fntr_participants_raw`) | 56 | 1,845 participant entries, 0 pending |
| FNTR schedules (`ingest_russia.fntr_schedules_raw`) | 126 | 0 pending |
| FNTR knockout game pages (`ingest_russia.fntr_game_pages_raw`) | 2,884 | 0 pending |
| FNTR player meetings (`ingest_russia.fntr_player_meetings_raw`) | 1,235 | 0 pending |
| FNTR player profiles (`ingest_russia.fntr_players_raw`) | 821 | 0 pending |

## Korean Competitions Ingestion Coverage (`ingest_korea`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Active KSOC events (`ingest_korea.ksoc_event_targets`) | 35 | Dates 2021-01-29 to 2026-12-29, 61 excluded |
| Active KSOC divisions (`ingest_korea.ksoc_division_targets`) | 72 | 2 events pending |
| KSOC schedules fetched (`ingest_korea.ksoc_schedules_raw`) | 72 | 3,998 schedule rows, 4 pending |
| KSOC matches fetched (`ingest_korea.ksoc_matches_raw`) | 3,821 | 248 pending |
| KSOC rosters fetched (`ingest_korea.ksoc_rosters_raw`) | 35 | 14,439 athletes, 2 pending |
| Active KTTP competitions (`ingest_korea.kttp_competition_targets`) | 10 | Years 2025 to 2026, 2 excluded |
| KTTP results fetched (`ingest_korea.kttp_results_raw`) | 10 | 500 result cards, 5 pending |
| KTTP team rosters (`ingest_korea.kttp_team_rosters_raw`) | 10 | 68 roster entries |
| KTTP player profiles (`ingest_korea.kttp_players_raw`) | 68 | 0 pending |

## Spanish Leagues Ingestion Coverage (`ingest_spain`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Active Superdivisión divisions (`ingest_spain.division_targets`) | 18 | Seasons 2021-2022 to 2026-2027, 16 jornada / 2 player_reconstruct, 0 excluded |
| Standings fetched (`ingest_spain.standings_raw`) | 18 | 137 team rows |
| Jornadas fetched (`ingest_spain.jornadas_raw`) | 224 | 1,088 ties, 5,113 played rubbers, 0 pending |
| Active team targets (`ingest_spain.team_targets`) | 137 | 137 fetched, 3,196 active licenses, 0 pending |
| Rankings fetched (`ingest_spain.rankings_raw`) | 2 | 190 player rows, 0 pending |
| Weekly fixture lists (`ingest_spain.listapar_weeks_raw`) | 31 | 31 target weeks, 243 ties, 0 pending |
| Player histories fetched (`ingest_spain.player_histories_raw`) | 190 | 2,969 rubber rows, 0 pending |

## Multi-Sport & Euro Majors Ingestion Coverage (`ingest_multisport`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Active target pages (`ingest_multisport.event_targets`) | 27 | 12 events (2021-06-22 to 2026-09-28), 23 en / 4 de |
| Wikipedia pages fetched (`ingest_multisport.pages_raw`) | 27 | 2,326 raw match rows, 0 pending |

## German National Championships Ingestion Coverage (`ingest_germany_dm`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Editions discovered (`ingest_germany_dm.edition_targets`) | 6 | years: 2021 to 2026 |
| Starters fetched (`ingest_germany_dm.starters_raw`) | 6 | 0 pending |
| Schedules fetched (`ingest_germany_dm.schedules_raw`) | 6 | 0 pending |
| Draws fetched (`ingest_germany_dm.draws_raw`) | 60 / 60 | 420 raw match rows, 0 pending |

## USA Nationals & US Open Ingestion Coverage (`ingest_usa`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Tournaments discovered (`ingest_usa.tournament_targets`) | 12 | years: 2021 to 2026 |
| Summaries fetched (`ingest_usa.summaries_raw`) | 12 | 1 pending |
| Rosters fetched (`ingest_usa.rosters_raw`) | 12 | 1 pending |
| Draws fetched (`ingest_usa.draws_raw`) | 48 / 48 | 5,832 raw match rows, 4 pending |

## Ingestion Run History (`ingest_wtt.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| wtt_matchcentre | 212,990 | 212,777 (99.9%) | 213 (0.1%) | 2026-12-13 18:05 UTC |
| wtt_match_commentary | 212,633 | 212,633 (100.0%) | 0 (0.0%) | 2026-12-13 18:27 UTC |
| wtt_player_details | 14,095 | 14,095 (100.0%) | 0 (0.0%) | 2026-12-28 12:27 UTC |
| wtt_getofficialresult | 2,918 | 2,916 (99.9%) | 2 (0.1%) | 2026-12-18 19:20 UTC |
| wtt_geteventequipmentwithlogo | 2,916 | 2,916 (100.0%) | 0 (0.0%) | 2026-12-18 19:10 UTC |
| wtt_archived_results | 458 | 458 (100.0%) | 0 (0.0%) | 2026-12-27 12:40 UTC |
| wtt_eventcalendar | 204 | 202 (99.0%) | 2 (1.0%) | 2026-12-28 12:27 UTC |
| wtt_player_directory | 122 | 122 (100.0%) | 0 (0.0%) | 2026-12-28 12:28 UTC |

## TTBL Ingestion Run History (`ingest_ttbl.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ttbl_gameday | 788 | 788 (100.0%) | 0 (0.0%) | 2026-12-28 12:29 UTC |
| ttbl_player | 694 | 694 (100.0%) | 0 (0.0%) | 2026-12-19 01:24 UTC |
| ttbl_match | 653 | 653 (100.0%) | 0 (0.0%) | 2026-12-21 17:59 UTC |
| ttbl_clicktt_match | 6 | 6 (100.0%) | 0 (0.0%) | 2026-12-27 10:03 UTC |

## TTBL Damen Ingestion Run History (`ingest_ttbl_damen.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ttbl_damen_match | 399 | 399 (100.0%) | 0 (0.0%) | 2026-12-21 17:59 UTC |
| ttbl_damen_group | 151 | 151 (100.0%) | 0 (0.0%) | 2026-12-28 12:30 UTC |

## Japan T.League Ingestion Run History (`ingest_tleague.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| tleague_match | 730 | 730 (100.0%) | 0 (0.0%) | 2026-12-27 12:43 UTC |
| tleague_player | 282 | 265 (94.0%) | 17 (6.0%) | 2026-12-21 17:59 UTC |
| tleague_schedule | 25 | 25 (100.0%) | 0 (0.0%) | 2026-12-28 12:30 UTC |

## ETTU Ingestion Run History (`ingest_ettu.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ettu_category_matches | 38 | 38 (100.0%) | 0 (0.0%) | 2026-12-28 12:30 UTC |
| ettu_event_participants | 31 | 31 (100.0%) | 0 (0.0%) | 2026-12-28 12:30 UTC |

## Polish Superliga/Ekstraklasa Ingestion Run History (`ingest_pl_superliga.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| pl_superliga_player | 1,236 | 1,236 (100.0%) | 0 (0.0%) | 2026-12-22 22:37 UTC |
| pl_superliga_match | 1,131 | 1,131 (100.0%) | 0 (0.0%) | 2026-12-22 22:25 UTC |
| pl_superliga_team | 187 | 187 (100.0%) | 0 (0.0%) | 2026-12-28 12:31 UTC |
| pl_superliga_schedule | 25 | 24 (96.0%) | 1 (4.0%) | 2026-12-28 12:30 UTC |

## MLTT Ingestion Run History (`ingest_mltt.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| mltt_match_result | 218 | 218 (100.0%) | 0 (0.0%) | 2026-12-24 11:46 UTC |
| mltt_schedule_matches | 44 | 44 (100.0%) | 0 (0.0%) | 2026-12-24 11:46 UTC |

## All-Japan Championships Ingestion Run History (`ingest_jtta.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| jtta_timetable | 44 | 44 (100.0%) | 0 (0.0%) | 2026-12-25 10:03 UTC |
| jtta_matches | 12 | 12 (100.0%) | 0 (0.0%) | 2026-12-25 10:03 UTC |

## British Clubs League Premier Ingestion Run History (`ingest_uk.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| uk_match_card | 374 | 374 (100.0%) | 0 (0.0%) | 2026-12-25 16:05 UTC |
| uk_division_matches | 26 | 26 (100.0%) | 0 (0.0%) | 2026-12-28 12:31 UTC |

## Chinese Domestic Ingestion Run History (`ingest_china.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| china_ttmedia_player | 70 | 70 (100.0%) | 0 (0.0%) | 2026-12-25 17:45 UTC |
| china_ttmedia_event | 13 | 13 (100.0%) | 0 (0.0%) | 2026-12-28 12:31 UTC |
| china_xaviru | 5 | 5 (100.0%) | 0 (0.0%) | 2026-12-28 12:31 UTC |
| china_takkyu_topic | 2 | 2 (100.0%) | 0 (0.0%) | 2026-12-25 21:16 UTC |
| china_zhwiki_page | 1 | 1 (100.0%) | 0 (0.0%) | 2026-12-25 17:45 UTC |

## Swedish Competitions Ingestion Run History (`ingest_sweden.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| sweden_ttstat_match | 637 | 636 (99.8%) | 1 (0.2%) | 2026-12-25 20:57 UTC |
| sweden_ttstat_player | 257 | 257 (100.0%) | 0 (0.0%) | 2026-12-25 21:02 UTC |
| sweden_ttstat_season | 40 | 39 (97.5%) | 1 (2.5%) | 2026-12-28 12:32 UTC |
| sweden_sbtf_category_matches | 4 | 4 (100.0%) | 0 (0.0%) | 2026-12-25 20:29 UTC |
| sweden_sbtf_event_participants | 2 | 2 (100.0%) | 0 (0.0%) | 2026-12-25 21:02 UTC |

## ITTF Results Ingestion Run History (`ingest_results_ittf.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| results_ittf_day_matches | 410 | 410 (100.0%) | 0 (0.0%) | 2026-12-26 00:17 UTC |

## Ultimate Table Tennis Ingestion Run History (`ingest_utt.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| utt_match_center | 47 | 47 (100.0%) | 0 (0.0%) | 2026-12-26 10:36 UTC |
| utt_fixtures | 2 | 2 (100.0%) | 0 (0.0%) | 2026-12-26 10:35 UTC |

## Ukrainian Competitions Ingestion Run History (`ingest_ukraine.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ukraine_player_overview | 575 | 575 (100.0%) | 0 (0.0%) | 2026-12-26 12:51 UTC |
| ukraine_tournament | 67 | 67 (100.0%) | 0 (0.0%) | 2026-12-28 12:32 UTC |

## Russian Competitions Ingestion Run History (`ingest_russia.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| russia_fntr_game_page | 2,896 | 2,884 (99.6%) | 12 (0.4%) | 2026-12-26 16:27 UTC |
| russia_fntr_player_meetings | 2,622 | 2,049 (78.1%) | 573 (21.9%) | 2026-12-26 18:09 UTC |
| russia_fntr_player | 821 | 821 (100.0%) | 0 (0.0%) | 2026-12-26 16:52 UTC |
| russia_fntr_schedule | 126 | 126 (100.0%) | 0 (0.0%) | 2026-12-26 15:52 UTC |
| russia_fntr_participants | 56 | 56 (100.0%) | 0 (0.0%) | 2026-12-26 15:51 UTC |
| russia_plnt_results | 32 | 32 (100.0%) | 0 (0.0%) | 2026-12-28 12:32 UTC |
| russia_fntr_details | 24 | 24 (100.0%) | 0 (0.0%) | 2026-12-26 15:50 UTC |

## Korean Competitions Ingestion Run History (`ingest_korea.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| korea_ksoc_match | 4,299 | 4,299 (100.0%) | 0 (0.0%) | 2026-12-28 12:35 UTC |
| korea_ksoc_schedule | 80 | 80 (100.0%) | 0 (0.0%) | 2026-12-28 12:33 UTC |
| korea_kttp_player | 68 | 68 (100.0%) | 0 (0.0%) | 2026-12-26 21:17 UTC |
| korea_ksoc_divisions | 40 | 40 (100.0%) | 0 (0.0%) | 2026-12-28 12:33 UTC |
| korea_ksoc_roster | 39 | 39 (100.0%) | 0 (0.0%) | 2026-12-28 12:35 UTC |
| korea_kttp_results | 20 | 20 (100.0%) | 0 (0.0%) | 2026-12-28 12:35 UTC |
| korea_kttp_competitions | 8 | 8 (100.0%) | 0 (0.0%) | 2026-12-28 12:33 UTC |
| korea_ksoc_tournaments | 5 | 4 (80.0%) | 1 (20.0%) | 2026-12-28 12:33 UTC |
| korea_kttp_teams | 4 | 4 (100.0%) | 0 (0.0%) | 2026-12-28 12:33 UTC |

## Spanish Leagues Ingestion Run History (`ingest_spain.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| spain_jornada | 225 | 225 (100.0%) | 0 (0.0%) | 2026-12-28 12:37 UTC |
| spain_player_history | 190 | 190 (100.0%) | 0 (0.0%) | 2026-12-27 03:08 UTC |
| spain_team | 137 | 137 (100.0%) | 0 (0.0%) | 2026-12-27 03:07 UTC |
| spain_listapar | 31 | 31 (100.0%) | 0 (0.0%) | 2026-12-27 03:07 UTC |
| spain_discover | 7 | 4 (57.1%) | 3 (42.9%) | 2026-12-28 12:37 UTC |
| spain_rankings | 2 | 2 (100.0%) | 0 (0.0%) | 2026-12-27 02:58 UTC |

## Multi-Sport & Euro Majors Ingestion Run History (`ingest_multisport.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| multisport_wiki_page | 27 | 27 (100.0%) | 0 (0.0%) | 2026-12-27 10:37 UTC |

## German National Championships Ingestion Run History (`ingest_germany_dm.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| germany_dm_draw | 60 | 60 (100.0%) | 0 (0.0%) | 2026-12-28 15:44 UTC |
| germany_dm_schedule | 6 | 6 (100.0%) | 0 (0.0%) | 2026-12-28 15:44 UTC |
| germany_dm_starters | 6 | 6 (100.0%) | 0 (0.0%) | 2026-12-28 15:44 UTC |

## USA Nationals & US Open Ingestion Run History (`ingest_usa.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| usa_draw | 50 | 50 (100.0%) | 0 (0.0%) | 2026-12-28 15:47 UTC |
| usa_summary | 14 | 12 (85.7%) | 2 (14.3%) | 2026-12-28 15:46 UTC |
| usa_roster | 12 | 12 (100.0%) | 0 (0.0%) | 2026-12-28 15:46 UTC |

## Unified Marts & Glicko-2 Ratings

- **Unified `marts.dim_events`:** 3,239
- **Unified `marts.dim_players`:** 15,391
- **Unified `marts.dim_matches`:** 274,378
- **Unified `marts.fct_senior_singles_matches`:** 94,017 (WTT: 36,114, TTBL: 2,425, TTBL Damen: 2,409, T.League: 2,392, ETTU: 2,086, PL Superliga: 4,292, MLTT: 856, JTTA: 756, UK: 2,186, China: 1,077, Sweden: 4,276, ITTF Results: 13,504, UTT: 184, Ukraine: 2,897, Russia: 6,751, Korea: 2,008, Spain: 6,112, Multi-Sport: 2,238, Germany DM: 420, USA: 1,034)
- **Unified `marts.fct_senior_singles_games`:** 341,876
- **Latest Glicko-2 run (`run_id=55` at 2026-12-29 01:57 UTC):** 92,099 match ratings, 6,538 players rated (mode=`match`, rd_decay=`30.0 days`)

## Table Inventory (Row Counts & Disk Size)

| Table | Rows | Total Size |
| --- | --- | --- |
| `analytics.fct_category_glicko_ratings` | 93,860 | 29 MB |
| `analytics.fct_glicko_set_ratings` | 92,085 | 27 MB |
| `analytics.fct_glicko_match_ratings` | 92,099 | 26 MB |
| `analytics.fct_glicko_point_ratings` | 87,644 | 25 MB |
| `analytics.fct_table_type_glicko_match_ratings` | 35,179 | 11 MB |
| `analytics.glicko_run_metadata` | 55 | 72 kB |
| `analytics.dim_table_brands` | 13 | 32 kB |
| `corrections.change_log` | 7,179 | 5680 kB |
| `corrections.player_identity` | 6,414 | 1872 kB |
| `corrections.league_match_score` | 320 | 184 kB |
| `corrections.event_sponsor` | 251 | 88 kB |
| `corrections.dismissal` | 60 | 80 kB |
| `corrections.wtt_match_format` | 24 | 80 kB |
| `corrections.wtt_match_score` | 45 | 80 kB |
| `corrections.player_profile` | 13 | 64 kB |
| `corrections.wtt_deduced_match` | 14 | 48 kB |
| `corrections.wtt_match_player` | 1 | 48 kB |
| `corrections.wtt_player_alias` | 14 | 48 kB |
| `ingest_china.events_raw` | 12 | 384 kB |
| `ingest_china.ingest_runs` | 91 | 96 kB |
| `ingest_china.players_raw` | 70 | 88 kB |
| `ingest_china.event_targets` | 12 | 80 kB |
| `ingest_ettu.category_matches_raw` | 19 | 70 MB |
| `ingest_ettu.event_participants_raw` | 12 | 10184 kB |
| `ingest_ettu.category_targets` | 19 | 544 kB |
| `ingest_ettu.event_targets` | 12 | 200 kB |
| `ingest_ettu.ingest_runs` | 69 | 88 kB |
| `ingest_germany_dm.draws_raw` | 60 | 168 kB |
| `ingest_germany_dm.starters_raw` | 6 | 96 kB |
| `ingest_germany_dm.ingest_runs` | 72 | 88 kB |
| `ingest_germany_dm.edition_targets` | 6 | 80 kB |
| `ingest_germany_dm.schedules_raw` | 6 | 80 kB |
| `ingest_germany_dm.draw_targets` | 60 | 64 kB |
| `ingest_ittf.ittf_player_profiles` | 2,931 | 1752 kB |
| `ingest_jtta.matches_raw` | 12 | 408 kB |
| `ingest_jtta.timetables_raw` | 44 | 144 kB |
| `ingest_jtta.ingest_runs` | 56 | 88 kB |
| `ingest_jtta.edition_targets` | 6 | 80 kB |
| `ingest_jtta.timetable_targets` | 44 | 64 kB |
| `ingest_korea.ksoc_matches_raw` | 3,821 | 4120 kB |
| `ingest_korea.ingest_runs` | 4,563 | 1560 kB |
| `ingest_korea.ksoc_rosters_raw` | 35 | 816 kB |
| `ingest_korea.ksoc_schedules_raw` | 72 | 304 kB |
| `ingest_korea.ksoc_division_targets` | 503 | 208 kB |
| `ingest_korea.kttp_results_raw` | 10 | 184 kB |
| `ingest_korea.ksoc_event_targets` | 96 | 168 kB |
| `ingest_korea.kttp_team_rosters_raw` | 10 | 96 kB |
| `ingest_korea.kttp_players_raw` | 68 | 88 kB |
| `ingest_korea.kttp_competition_targets` | 12 | 48 kB |
| `ingest_mltt.matches_raw` | 218 | 3024 kB |
| `ingest_mltt.ingest_runs` | 262 | 160 kB |
| `ingest_mltt.schedule_matches_raw` | 44 | 152 kB |
| `ingest_mltt.schedule_targets` | 44 | 136 kB |
| `ingest_mltt.season_targets` | 3 | 64 kB |
| `ingest_multisport.pages_raw` | 27 | 1352 kB |
| `ingest_multisport.event_targets` | 27 | 104 kB |
| `ingest_multisport.ingest_runs` | 27 | 56 kB |
| `ingest_pl_superliga.matches_raw` | 1,131 | 1936 kB |
| `ingest_pl_superliga.players_raw` | 1,236 | 952 kB |
| `ingest_pl_superliga.ingest_runs` | 2,579 | 840 kB |
| `ingest_pl_superliga.teams_raw` | 127 | 360 kB |
| `ingest_pl_superliga.schedules_raw` | 12 | 208 kB |
| `ingest_pl_superliga.league_targets` | 12 | 48 kB |
| `ingest_results_ittf.day_matches_raw` | 410 | 5176 kB |
| `ingest_results_ittf.champs_raw` | 87 | 400 kB |
| `ingest_results_ittf.ingest_runs` | 410 | 216 kB |
| `ingest_results_ittf.event_targets` | 87 | 136 kB |
| `ingest_russia.fntr_player_meetings_raw` | 1,235 | 19 MB |
| `ingest_russia.fntr_game_pages_raw` | 2,884 | 7952 kB |
| `ingest_russia.plnt_results_raw` | 24 | 4784 kB |
| `ingest_russia.ingest_runs` | 6,577 | 2080 kB |
| `ingest_russia.fntr_schedules_raw` | 126 | 1488 kB |
| `ingest_russia.fntr_players_raw` | 821 | 688 kB |
| `ingest_russia.fntr_participants_raw` | 56 | 456 kB |
| `ingest_russia.fntr_championships_raw` | 1 | 448 kB |
| `ingest_russia.fntr_event_targets` | 25 | 176 kB |
| `ingest_russia.fntr_championship_details_raw` | 24 | 160 kB |
| `ingest_russia.fntr_discipline_targets` | 88 | 104 kB |
| `ingest_russia.plnt_targets` | 24 | 104 kB |
| `ingest_spain.jornadas_raw` | 224 | 1032 kB |
| `ingest_spain.player_histories_raw` | 190 | 432 kB |
| `ingest_spain.teams_raw` | 137 | 336 kB |
| `ingest_spain.ingest_runs` | 592 | 272 kB |
| `ingest_spain.standings_raw` | 18 | 112 kB |
| `ingest_spain.team_targets` | 137 | 104 kB |
| `ingest_spain.listapar_weeks_raw` | 31 | 88 kB |
| `ingest_spain.rankings_raw` | 2 | 80 kB |
| `ingest_spain.listapar_week_targets` | 31 | 64 kB |
| `ingest_spain.division_targets` | 18 | 48 kB |
| `ingest_sweden.ttstat_matches_raw` | 636 | 1088 kB |
| `ingest_sweden.sbtf_category_matches_raw` | 4 | 688 kB |
| `ingest_sweden.sbtf_event_participants_raw` | 2 | 432 kB |
| `ingest_sweden.ingest_runs` | 940 | 368 kB |
| `ingest_sweden.ttstat_schedules_raw` | 24 | 168 kB |
| `ingest_sweden.ttstat_players_raw` | 257 | 120 kB |
| `ingest_sweden.sbtf_event_targets` | 2 | 112 kB |
| `ingest_sweden.sbtf_category_targets` | 4 | 80 kB |
| `ingest_sweden.ttstat_season_targets` | 24 | 48 kB |
| `ingest_tleague.matches_raw` | 730 | 18 MB |
| `ingest_tleague.ingest_runs` | 1,037 | 368 kB |
| `ingest_tleague.players_raw` | 261 | 272 kB |
| `ingest_tleague.schedules_raw` | 6 | 240 kB |
| `ingest_tleague.season_targets` | 6 | 80 kB |
| `ingest_ttbl.players_raw` | 694 | 45 MB |
| `ingest_ttbl.matches_raw` | 653 | 18 MB |
| `ingest_ttbl.gamedays_raw` | 140 | 9632 kB |
| `ingest_ttbl.ingest_runs` | 2,141 | 760 kB |
| `ingest_ttbl.clicktt_matches_raw` | 6 | 128 kB |
| `ingest_ttbl.gameday_targets` | 140 | 112 kB |
| `ingest_ttbl_damen.matches_raw` | 399 | 2328 kB |
| `ingest_ttbl_damen.groups_raw` | 41 | 344 kB |
| `ingest_ttbl_damen.ingest_runs` | 550 | 248 kB |
| `ingest_ttbl_damen.group_targets` | 41 | 72 kB |
| `ingest_uk.matches_raw` | 374 | 2256 kB |
| `ingest_uk.division_matches_raw` | 18 | 616 kB |
| `ingest_uk.division_targets` | 18 | 344 kB |
| `ingest_uk.ingest_runs` | 400 | 184 kB |
| `ingest_ukraine.players_raw` | 575 | 1656 kB |
| `ingest_ukraine.tournaments_raw` | 53 | 1152 kB |
| `ingest_ukraine.ingest_runs` | 642 | 304 kB |
| `ingest_ukraine.tournament_targets` | 55 | 32 kB |
| `ingest_usa.rosters_raw` | 12 | 832 kB |
| `ingest_usa.draws_raw` | 48 | 680 kB |
| `ingest_usa.ingest_runs` | 76 | 96 kB |
| `ingest_usa.tournament_targets` | 12 | 72 kB |
| `ingest_usa.draw_targets` | 48 | 64 kB |
| `ingest_usa.summaries_raw` | 12 | 64 kB |
| `ingest_utt.matches_raw` | 47 | 200 kB |
| `ingest_utt.ingest_runs` | 49 | 88 kB |
| `ingest_utt.fixtures_raw` | 2 | 48 kB |
| `ingest_utt.season_targets` | 2 | 48 kB |
| `ingest_wtt.match_details_raw` | 203,057 | 1447 MB |
| `ingest_wtt.match_commentary_raw` | 203,057 | 740 MB |
| `ingest_wtt.ingest_runs` | 446,336 | 175 MB |
| `ingest_wtt.match_details_players_unpacked` | 460,002 | 109 MB |
| `ingest_wtt.player_directory_raw` | 57,718 | 104 MB |
| `ingest_wtt.match_entries_unpacked` | 203,057 | 46 MB |
| `ingest_wtt.player_details_raw` | 14,095 | 16 MB |
| `ingest_wtt.match_entries_payloads_raw` | 2,847 | 3872 kB |
| `ingest_wtt.event_sponsors_raw` | 2,847 | 912 kB |
| `ingest_wtt.events_unpacked` | 2,972 | 840 kB |
| `ingest_wtt.events_by_year_raw` | 102 | 648 kB |
| `ingest_wtt.archived_results_fetches` | 456 | 128 kB |
| `intermediate.int_player_identity` | 11,152 | 2600 kB |
| `intermediate.int_team_match_results` | 12,430 | 1064 kB |
| `intermediate_china.int_china_senior_singles` | 1,077 | 1032 kB |
| `intermediate_china.int_china_senior_singles_games` | 1,519 | 376 kB |
| `intermediate_china.int_china_player_id_map` | 316 | 72 kB |
| `intermediate_china.int_china_players` | 180 | 40 kB |
| `intermediate_ettu.int_ettu_senior_singles_games` | 7,748 | 984 kB |
| `intermediate_ettu.int_ettu_senior_singles` | 2,086 | 928 kB |
| `intermediate_ettu.int_ettu_players` | 619 | 136 kB |
| `intermediate_ettu.int_ettu_player_id_map` | 620 | 72 kB |
| `intermediate_germany_dm.int_germany_dm_senior_singles` | 420 | 264 kB |
| `intermediate_germany_dm.int_germany_dm_senior_singles_games` | 1,894 | 264 kB |
| `intermediate_germany_dm.int_germany_dm_player_id_map` | 384 | 40 kB |
| `intermediate_germany_dm.int_germany_dm_players` | 171 | 40 kB |
| `intermediate_jtta.int_jtta_senior_singles_games` | 10,661 | 1264 kB |
| `intermediate_jtta.int_jtta_senior_singles` | 2,681 | 1064 kB |
| `intermediate_jtta.int_jtta_players` | 1,107 | 264 kB |
| `intermediate_jtta.int_jtta_player_id_map` | 2,696 | 248 kB |
| `intermediate_korea.int_korea_senior_singles_games` | 15,139 | 2216 kB |
| `intermediate_korea.int_korea_senior_singles` | 4,228 | 1888 kB |
| `intermediate_korea.int_korea_players` | 659 | 136 kB |
| `intermediate_korea.int_korea_player_id_map` | 750 | 72 kB |
| `intermediate_mltt.int_mltt_senior_singles` | 856 | 1032 kB |
| `intermediate_mltt.int_mltt_senior_singles_games` | 2,568 | 776 kB |
| `intermediate_mltt.int_mltt_players` | 123 | 40 kB |
| `intermediate_mltt.int_mltt_player_id_map` | 123 | 24 kB |
| `intermediate_multisport.int_multisport_senior_singles` | 2,238 | 1208 kB |
| `intermediate_multisport.int_multisport_senior_singles_games` | 5,669 | 1080 kB |
| `intermediate_multisport.int_multisport_player_id_map` | 1,057 | 136 kB |
| `intermediate_multisport.int_multisport_players` | 876 | 136 kB |
| `intermediate_pl_superliga.int_pl_superliga_senior_singles` | 4,292 | 2720 kB |
| `intermediate_pl_superliga.int_pl_superliga_senior_singles_games` | 15,854 | 2160 kB |
| `intermediate_pl_superliga.int_pl_superliga_player_id_map` | 1,236 | 136 kB |
| `intermediate_pl_superliga.int_pl_superliga_players` | 595 | 136 kB |
| `intermediate_results_ittf.int_results_ittf_senior_singles_games` | 49,971 | 8744 kB |
| `intermediate_results_ittf.int_results_ittf_senior_singles` | 13,504 | 6216 kB |
| `intermediate_results_ittf.int_results_ittf_players` | 2,027 | 224 kB |
| `intermediate_results_ittf.int_results_ittf_player_id_map` | 2,030 | 160 kB |
| `intermediate_russia.int_russia_senior_singles_games` | 83,220 | 10 MB |
| `intermediate_russia.int_russia_senior_singles` | 21,545 | 9768 kB |
| `intermediate_russia.int_russia_players` | 808 | 264 kB |
| `intermediate_russia.int_russia_player_id_map` | 812 | 72 kB |
| `intermediate_spain.int_spain_senior_singles` | 6,112 | 4648 kB |
| `intermediate_spain.int_spain_senior_singles_games` | 22,505 | 3848 kB |
| `intermediate_spain.int_spain_players` | 553 | 136 kB |
| `intermediate_spain.int_spain_player_id_map` | 558 | 72 kB |
| `intermediate_sweden.int_sweden_senior_singles` | 4,276 | 1944 kB |
| `intermediate_sweden.int_sweden_senior_singles_games` | 16,243 | 1880 kB |
| `intermediate_sweden.int_sweden_players` | 302 | 72 kB |
| `intermediate_sweden.int_sweden_player_id_map` | 378 | 40 kB |
| `intermediate_tleague.int_tleague_senior_singles` | 2,392 | 1064 kB |
| `intermediate_tleague.int_tleague_senior_singles_games` | 8,713 | 968 kB |
| `intermediate_tleague.int_tleague_players` | 258 | 136 kB |
| `intermediate_tleague.int_tleague_player_id_map` | 259 | 24 kB |
| `intermediate_ttbl.int_ttbl_senior_singles` | 2,425 | 1632 kB |
| `intermediate_ttbl.int_ttbl_senior_singles_games` | 9,404 | 1576 kB |
| `intermediate_ttbl.int_ttbl_player_id_map` | 694 | 264 kB |
| `intermediate_ttbl.int_ttbl_players` | 195 | 136 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_senior_singles_games` | 9,169 | 1248 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_senior_singles` | 2,409 | 1112 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_players` | 188 | 40 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_player_id_map` | 188 | 24 kB |
| `intermediate_uk.int_uk_senior_singles` | 2,186 | 1304 kB |
| `intermediate_uk.int_uk_senior_singles_games` | 8,233 | 1128 kB |
| `intermediate_uk.int_uk_player_id_map` | 210 | 40 kB |
| `intermediate_uk.int_uk_players` | 210 | 40 kB |
| `intermediate_ukraine.int_ukraine_senior_singles` | 4,995 | 3112 kB |
| `intermediate_ukraine.int_ukraine_players` | 489 | 136 kB |
| `intermediate_ukraine.int_ukraine_player_id_map` | 489 | 72 kB |
| `intermediate_usa.int_usa_senior_singles_games` | 16,049 | 2184 kB |
| `intermediate_usa.int_usa_senior_singles` | 5,400 | 2176 kB |
| `intermediate_usa.int_usa_players` | 1,731 | 272 kB |
| `intermediate_usa.int_usa_player_id_map` | 1,731 | 144 kB |
| `intermediate_utt.int_utt_senior_singles` | 184 | 136 kB |
| `intermediate_utt.int_utt_senior_singles_games` | 547 | 136 kB |
| `intermediate_utt.int_utt_players` | 61 | 24 kB |
| `intermediate_utt.int_utt_player_id_map` | 62 | 16 kB |
| `intermediate_wtt.int_wtt_senior_singles_games` | 140,398 | 13 MB |
| `intermediate_wtt.int_wtt_senior_singles` | 36,147 | 11 MB |
| `intermediate_wtt.int_wtt_player_catalog` | 57,720 | 7208 kB |
| `intermediate_wtt.int_event_equipment_sponsors` | 425 | 40 kB |
| `marts.fct_team_rubber_results` | 46,684 | 4840 kB |
| `marts.mart_metadata` | 1 | 8192 bytes |
| `marts_china.fct_senior_singles_matches` | 1,077 | 1184 kB |
| `marts_china.dim_matches` | 1,528 | 952 kB |
| `marts_china.fct_senior_singles_games` | 1,519 | 192 kB |
| `marts_china.dim_players` | 180 | 72 kB |
| `marts_china.dim_events` | 12 | 16 kB |
| `marts_ettu.fct_senior_singles_matches` | 2,086 | 1232 kB |
| `marts_ettu.dim_matches` | 2,765 | 1120 kB |
| `marts_ettu.fct_senior_singles_games` | 7,748 | 744 kB |
| `marts_ettu.dim_players` | 619 | 136 kB |
| `marts_ettu.dim_events` | 12 | 16 kB |
| `marts_germany_dm.fct_senior_singles_matches` | 420 | 360 kB |
| `marts_germany_dm.dim_matches` | 420 | 352 kB |
| `marts_germany_dm.fct_senior_singles_games` | 1,894 | 224 kB |
| `marts_germany_dm.dim_players` | 171 | 40 kB |
| `marts_germany_dm.dim_events` | 6 | 16 kB |
| `marts_jtta.fct_senior_singles_matches` | 2,681 | 1376 kB |
| `marts_jtta.dim_matches` | 2,684 | 1088 kB |
| `marts_jtta.fct_senior_singles_games` | 10,661 | 1008 kB |
| `marts_jtta.dim_players` | 1,107 | 264 kB |
| `marts_jtta.dim_events` | 6 | 16 kB |
| `marts_korea.fct_senior_singles_matches` | 4,228 | 2192 kB |
| `marts_korea.dim_matches` | 4,291 | 2072 kB |
| `marts_korea.fct_senior_singles_games` | 15,139 | 1408 kB |
| `marts_korea.dim_players` | 659 | 136 kB |
| `marts_korea.dim_events` | 38 | 24 kB |
| `marts_mltt.dim_matches` | 1,090 | 1224 kB |
| `marts_mltt.fct_senior_singles_matches` | 856 | 1168 kB |
| `marts_mltt.fct_senior_singles_games` | 2,568 | 280 kB |
| `marts_mltt.dim_players` | 123 | 72 kB |
| `marts_mltt.dim_events` | 3 | 16 kB |
| `marts_multisport.fct_senior_singles_matches` | 2,238 | 1320 kB |
| `marts_multisport.dim_matches` | 2,326 | 1176 kB |
| `marts_multisport.fct_senior_singles_games` | 5,669 | 560 kB |
| `marts_multisport.dim_players` | 876 | 264 kB |
| `marts_multisport.dim_events` | 12 | 16 kB |
| `marts_pl_superliga.fct_senior_singles_matches` | 4,292 | 3176 kB |
| `marts_pl_superliga.dim_matches` | 4,399 | 3120 kB |
| `marts_pl_superliga.fct_senior_singles_games` | 15,854 | 1472 kB |
| `marts_pl_superliga.dim_players` | 595 | 136 kB |
| `marts_pl_superliga.dim_events` | 12 | 16 kB |
| `marts_results_ittf.dim_matches` | 15,932 | 8624 kB |
| `marts_results_ittf.fct_senior_singles_matches` | 13,504 | 7568 kB |
| `marts_results_ittf.fct_senior_singles_games` | 49,971 | 4656 kB |
| `marts_results_ittf.dim_players` | 2,027 | 296 kB |
| `marts_results_ittf.dim_events` | 87 | 40 kB |
| `marts_russia.fct_senior_singles_matches` | 21,545 | 12 MB |
| `marts_russia.dim_matches` | 21,695 | 10 MB |
| `marts_russia.fct_senior_singles_games` | 83,220 | 7736 kB |
| `marts_russia.dim_players` | 808 | 264 kB |
| `marts_russia.dim_events` | 34 | 16 kB |
| `marts_spain.dim_matches` | 6,332 | 5480 kB |
| `marts_spain.fct_senior_singles_matches` | 6,112 | 5248 kB |
| `marts_spain.fct_senior_singles_games` | 22,505 | 2072 kB |
| `marts_spain.dim_players` | 553 | 136 kB |
| `marts_spain.dim_events` | 12 | 16 kB |
| `marts_sweden.fct_senior_singles_matches` | 4,276 | 2416 kB |
| `marts_sweden.dim_matches` | 4,522 | 2056 kB |
| `marts_sweden.fct_senior_singles_games` | 16,243 | 1512 kB |
| `marts_sweden.dim_players` | 302 | 72 kB |
| `marts_sweden.dim_events` | 8 | 16 kB |
| `marts_tleague.dim_matches` | 3,129 | 1208 kB |
| `marts_tleague.fct_senior_singles_matches` | 2,392 | 1136 kB |
| `marts_tleague.fct_senior_singles_games` | 8,713 | 840 kB |
| `marts_tleague.fct_player_match_point_stats` | 4,780 | 776 kB |
| `marts_tleague.dim_players` | 258 | 72 kB |
| `marts_tleague.dim_events` | 6 | 16 kB |
| `marts_ttbl.fct_scoring_updates` | 178,526 | 66 MB |
| `marts_ttbl.dim_matches` | 3,112 | 1536 kB |
| `marts_ttbl.fct_senior_singles_matches` | 2,425 | 1384 kB |
| `marts_ttbl.fct_senior_singles_games` | 9,404 | 904 kB |
| `marts_ttbl.fct_player_match_point_stats` | 3,708 | 592 kB |
| `marts_ttbl.dim_players` | 195 | 136 kB |
| `marts_ttbl.dim_events` | 10 | 16 kB |
| `marts_ttbl_damen.dim_matches` | 3,635 | 1696 kB |
| `marts_ttbl_damen.fct_senior_singles_matches` | 2,409 | 1288 kB |
| `marts_ttbl_damen.fct_senior_singles_games` | 9,169 | 880 kB |
| `marts_ttbl_damen.dim_players` | 188 | 72 kB |
| `marts_ttbl_damen.dim_events` | 11 | 16 kB |
| `marts_uk.fct_senior_singles_matches` | 2,186 | 1328 kB |
| `marts_uk.dim_matches` | 2,453 | 1304 kB |
| `marts_uk.fct_senior_singles_games` | 8,233 | 816 kB |
| `marts_uk.dim_players` | 210 | 72 kB |
| `marts_uk.dim_events` | 6 | 16 kB |
| `marts_ukraine.dim_matches` | 5,096 | 3248 kB |
| `marts_ukraine.fct_senior_singles_matches` | 4,995 | 3216 kB |
| `marts_ukraine.dim_players` | 489 | 136 kB |
| `marts_ukraine.dim_events` | 18 | 16 kB |
| `marts_usa.fct_senior_singles_matches` | 5,400 | 2768 kB |
| `marts_usa.dim_matches` | 5,832 | 2592 kB |
| `marts_usa.fct_senior_singles_games` | 16,049 | 1496 kB |
| `marts_usa.dim_players` | 1,731 | 312 kB |
| `marts_usa.dim_events` | 12 | 16 kB |
| `marts_utt.fct_senior_singles_matches` | 184 | 216 kB |
| `marts_utt.dim_matches` | 234 | 208 kB |
| `marts_utt.fct_senior_singles_games` | 547 | 104 kB |
| `marts_utt.dim_players` | 61 | 24 kB |
| `marts_utt.dim_events` | 2 | 16 kB |
| `marts_wtt.fct_match_commentary` | 6,920,173 | 1775 MB |
| `marts_wtt.dim_matches` | 208,593 | 92 MB |
| `marts_wtt.fct_senior_singles_matches` | 36,114 | 17 MB |
| `marts_wtt.fct_senior_singles_games` | 140,270 | 13 MB |
| `marts_wtt.fct_player_match_point_stats` | 27,580 | 4224 kB |
| `marts_wtt.dim_players` | 13,356 | 1848 kB |
| `marts_wtt.dim_events` | 2,970 | 520 kB |
| `seeds.action_types` | 23 | 16 kB |
| `seeds.iso3_to_ioc_country_codes` | 37 | 16 kB |
| `seeds.result_types` | 8 | 16 kB |
| `seeds.round_codes` | 35 | 16 kB |
| `seeds.sponsor_domains` | 17 | 16 kB |
| `staging_china.stg_china__rubbers` | 1,528 | 896 kB |
| `staging_china.stg_china__games` | 1,900 | 296 kB |
| `staging_china.stg_china__ties` | 363 | 136 kB |
| `staging_china.stg_china__players` | 316 | 72 kB |
| `staging_china.stg_china__events` | 12 | 16 kB |
| `staging_ettu.stg_ettu__games` | 8,540 | 1168 kB |
| `staging_ettu.stg_ettu__rubbers` | 2,765 | 888 kB |
| `staging_ettu.stg_ettu__ties` | 1,094 | 520 kB |
| `staging_ettu.stg_ettu__players` | 620 | 136 kB |
| `staging_ettu.stg_ettu__categories` | 19 | 16 kB |
| `staging_ettu.stg_ettu__events` | 12 | 16 kB |
| `staging_germany_dm.stg_germany_dm__rubbers` | 420 | 264 kB |
| `staging_germany_dm.stg_germany_dm__games` | 1,906 | 208 kB |
| `staging_germany_dm.stg_germany_dm__players` | 384 | 72 kB |
| `staging_germany_dm.stg_germany_dm__schedule_slots` | 323 | 72 kB |
| `staging_germany_dm.stg_germany_dm__events` | 6 | 16 kB |
| `staging_jtta.stg_jtta__rubbers` | 2,684 | 1288 kB |
| `staging_jtta.stg_jtta__games` | 10,661 | 920 kB |
| `staging_jtta.stg_jtta__players` | 2,696 | 424 kB |
| `staging_jtta.stg_jtta__timetable_slots` | 2,684 | 416 kB |
| `staging_jtta.stg_jtta__editions` | 6 | 16 kB |
| `staging_korea.stg_korea__games` | 15,217 | 2088 kB |
| `staging_korea.stg_korea__rubbers` | 4,291 | 1752 kB |
| `staging_korea.stg_korea__players` | 750 | 136 kB |
| `staging_korea.stg_korea__events` | 38 | 24 kB |
| `staging_mltt.stg_mltt__rubbers` | 1,090 | 1032 kB |
| `staging_mltt.stg_mltt__games` | 3,270 | 944 kB |
| `staging_mltt.stg_mltt__ties` | 260 | 264 kB |
| `staging_mltt.stg_mltt__players` | 123 | 40 kB |
| `staging_mltt.stg_mltt__schedules` | 44 | 24 kB |
| `staging_mltt.stg_mltt__seasons` | 3 | 16 kB |
| `staging_multisport.stg_multisport__rubbers` | 2,326 | 1264 kB |
| `staging_multisport.stg_multisport__games` | 6,005 | 1232 kB |
| `staging_multisport.stg_multisport__players` | 1,057 | 136 kB |
| `staging_multisport.stg_multisport__ties` | 227 | 104 kB |
| `staging_multisport.stg_multisport__events` | 12 | 16 kB |
| `staging_pl_superliga.stg_pl_superliga__rubbers` | 4,399 | 2624 kB |
| `staging_pl_superliga.stg_pl_superliga__games` | 16,243 | 2288 kB |
| `staging_pl_superliga.stg_pl_superliga__ties` | 1,159 | 1032 kB |
| `staging_pl_superliga.stg_pl_superliga__players` | 1,236 | 520 kB |
| `staging_pl_superliga.stg_pl_superliga__teams` | 127 | 40 kB |
| `staging_pl_superliga.stg_pl_superliga__leagues` | 12 | 16 kB |
| `staging_results_ittf.stg_results_ittf__rubbers` | 15,932 | 8744 kB |
| `staging_results_ittf.stg_results_ittf__games` | 58,463 | 6280 kB |
| `staging_results_ittf.stg_results_ittf__ties` | 11,642 | 4648 kB |
| `staging_results_ittf.stg_results_ittf__players` | 2,030 | 224 kB |
| `staging_results_ittf.stg_results_ittf__events` | 87 | 40 kB |
| `staging_russia.stg_russia__rubbers` | 21,695 | 11 MB |
| `staging_russia.stg_russia__games` | 83,369 | 9256 kB |
| `staging_russia.stg_russia__fntr_meetings_events` | 2,147 | 3672 kB |
| `staging_russia.stg_russia__fntr_final_games` | 2,881 | 1288 kB |
| `staging_russia.stg_russia__ties` | 4,897 | 1200 kB |
| `staging_russia.stg_russia__fntr_group_singles` | 1,642 | 552 kB |
| `staging_russia.stg_russia__fntr_group_team_ties` | 171 | 264 kB |
| `staging_russia.stg_russia__players` | 811 | 264 kB |
| `staging_russia.stg_russia__events` | 34 | 16 kB |
| `staging_spain.stg_spain__rubbers` | 6,332 | 4992 kB |
| `staging_spain.stg_spain__games` | 23,614 | 4136 kB |
| `staging_spain.stg_spain__ties` | 1,330 | 864 kB |
| `staging_spain.stg_spain__players` | 558 | 136 kB |
| `staging_spain.stg_spain__teams` | 137 | 72 kB |
| `staging_spain.stg_spain__divisions` | 18 | 16 kB |
| `staging_spain.stg_spain__events` | 12 | 16 kB |
| `staging_sweden.stg_sweden__rubbers` | 4,522 | 1712 kB |
| `staging_sweden.stg_sweden__games` | 17,128 | 1600 kB |
| `staging_sweden.stg_sweden__ties` | 660 | 136 kB |
| `staging_sweden.stg_sweden__players` | 378 | 72 kB |
| `staging_sweden.stg_sweden__events` | 8 | 16 kB |
| `staging_tleague.stg_tleague__games` | 10,518 | 1192 kB |
| `staging_tleague.stg_tleague__rubbers` | 3,129 | 752 kB |
| `staging_tleague.stg_tleague__ties` | 784 | 264 kB |
| `staging_tleague.stg_tleague__players` | 250 | 136 kB |
| `staging_tleague.stg_tleague__teams` | 12 | 16 kB |
| `staging_ttbl.stg_ttbl__sets` | 10,219 | 1712 kB |
| `staging_ttbl.stg_ttbl__rubbers` | 3,112 | 1424 kB |
| `staging_ttbl.stg_ttbl__ties` | 721 | 1032 kB |
| `staging_ttbl.stg_ttbl__players` | 694 | 520 kB |
| `staging_ttbl.stg_ttbl__teams` | 194 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__sets` | 11,872 | 1688 kB |
| `staging_ttbl_damen.stg_ttbl_damen__rubbers` | 3,635 | 960 kB |
| `staging_ttbl_damen.stg_ttbl_damen__players` | 537 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__ties` | 427 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__teams` | 104 | 24 kB |
| `staging_uk.stg_uk__rubbers` | 2,453 | 1232 kB |
| `staging_uk.stg_uk__games` | 9,301 | 1112 kB |
| `staging_uk.stg_uk__ties` | 413 | 136 kB |
| `staging_uk.stg_uk__players` | 210 | 40 kB |
| `staging_uk.stg_uk__divisions` | 18 | 16 kB |
| `staging_ukraine.stg_ukraine__rubbers` | 5,096 | 4136 kB |
| `staging_ukraine.stg_ukraine__ties` | 1,117 | 1032 kB |
| `staging_ukraine.stg_ukraine__players` | 489 | 136 kB |
| `staging_ukraine.stg_ukraine__tournaments` | 53 | 24 kB |
| `staging_ukraine.stg_ukraine__events` | 18 | 16 kB |
| `staging_usa.stg_usa__rubbers` | 5,832 | 2600 kB |
| `staging_usa.stg_usa__games` | 16,064 | 1576 kB |
| `staging_usa.stg_usa__players` | 1,731 | 264 kB |
| `staging_usa.stg_usa__events` | 12 | 16 kB |
| `staging_utt.stg_utt__games` | 691 | 136 kB |
| `staging_utt.stg_utt__rubbers` | 234 | 136 kB |
| `staging_utt.stg_utt__ties` | 47 | 40 kB |
| `staging_utt.stg_utt__events` | 2 | 16 kB |
| `staging_utt.stg_utt__players` | 62 | 16 kB |
| `staging_wtt.stg_match_details` | 202,973 | 96 MB |
| `staging_wtt.stg_match_entries` | 203,057 | 33 MB |
| `staging_wtt.stg_wtt_player_directory` | 57,718 | 7208 kB |
| `staging_wtt.stg_team_match_rubbers` | 5,522 | 3208 kB |
| `staging_wtt.stg_wtt_players` | 13,354 | 1744 kB |
| `staging_wtt.stg_events` | 2,972 | 552 kB |
| `staging_wtt.stg_event_sponsors` | 1,661 | 312 kB |
