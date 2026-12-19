# Database Data Summary

- **Generated at**: 2026-12-19 01:26:51 UTC
- **Database**: `tt_stats` (4857 MB)
- **Applied migrations**: 31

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
| Seen players -> WTT details fetched | 13,213 | 13,213 (100.0%) | 0 (0.0%) | 0 pending |
| Seen players -> WTT profile unpacked | 13,213 | 12,472 (94.4%) | 741 (5.6%) | non-empty GetPlayers response |
| Seen players -> ITTF profile | 13,213 | 2,931 (22.2%) | 10,282 (77.8%) | 10,282 pending; 2,931 total ITTF rows |

## Tournaments & Calendar

- **Calendar years fetched**: 102 (1926-2027), with **93** having events and **9** empty.
- **Calendar event rows**: 2,972 unpacked from 2,991 raw items.
- **Distinct tournaments (`event_id`)**: 2,970 (date span: 1926-12-06 to 2027-12-12).

## Players & Profile Enrichment

- **Distinct players seen in matches**: 13,213
- **WTT `player_details_raw` rows**: 13,213 (unpacked: 12,472)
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
| Finished ties -> matches fetched | 649 | 0 pending (Bundesliga 586, Pokal 63) |
| Seen league players -> profiles fetched | 694 | 0 pending |

## TTBL Damen Ingestion Coverage (`ingest_ttbl_damen`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Seasons discovered | 6 | span: 2021-2022 to 2026-2027 |
| Group targets -> schedule fetched | 41 / 41 | 6 pending |
| Finished ties -> matches fetched | 397 | 0 pending |

## Japan T.League Ingestion Coverage (`ingest_tleague`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Seasons discovered | 6 | span: 2021-2022 to 2026-2027 |
| Season targets -> schedules fetched | 6 / 6 | 1 pending |
| Finished ties -> matches fetched | 721 | 0 pending |
| Player profiles fetched | 250 | 11 not_found sentinels, 0 pending |

## Ingestion Run History (`ingest_wtt.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| wtt_matchcentre | 212,990 | 212,777 (99.9%) | 213 (0.1%) | 2026-12-13 18:05 UTC |
| wtt_match_commentary | 212,633 | 212,633 (100.0%) | 0 (0.0%) | 2026-12-13 18:27 UTC |
| wtt_player_details | 13,213 | 13,213 (100.0%) | 0 (0.0%) | 2026-12-06 17:42 UTC |
| wtt_getofficialresult | 2,918 | 2,916 (99.9%) | 2 (0.1%) | 2026-12-18 19:20 UTC |
| wtt_geteventequipmentwithlogo | 2,916 | 2,916 (100.0%) | 0 (0.0%) | 2026-12-18 19:10 UTC |
| wtt_archived_results | 457 | 457 (100.0%) | 0 (0.0%) | 2026-12-18 19:11 UTC |
| wtt_eventcalendar | 188 | 186 (98.9%) | 2 (1.1%) | 2026-12-19 01:23 UTC |

## TTBL Ingestion Run History (`ingest_ttbl.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ttbl_player | 694 | 694 (100.0%) | 0 (0.0%) | 2026-12-19 01:24 UTC |
| ttbl_match | 649 | 649 (100.0%) | 0 (0.0%) | 2026-12-19 01:24 UTC |
| ttbl_gameday | 564 | 564 (100.0%) | 0 (0.0%) | 2026-12-19 01:24 UTC |

## TTBL Damen Ingestion Run History (`ingest_ttbl_damen.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ttbl_damen_match | 397 | 397 (100.0%) | 0 (0.0%) | 2026-12-14 19:58 UTC |
| ttbl_damen_group | 103 | 103 (100.0%) | 0 (0.0%) | 2026-12-19 01:24 UTC |

## Japan T.League Ingestion Run History (`ingest_tleague.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| tleague_match | 721 | 721 (100.0%) | 0 (0.0%) | 2026-12-18 19:12 UTC |
| tleague_player | 279 | 262 (93.9%) | 17 (6.1%) | 2026-12-13 18:07 UTC |
| tleague_schedule | 17 | 17 (100.0%) | 0 (0.0%) | 2026-12-19 01:24 UTC |

## Unified Marts & Glicko-2 Ratings

- **Unified `marts.dim_events`:** 2,997
- **Unified `marts.dim_players`:** 12,725
- **Unified `marts.dim_matches`:** 218,346
- **Unified `marts.fct_senior_singles_matches`:** 43,245 (WTT: 36,100, TTBL: 2,390, TTBL Damen: 2,393, T.League: 2,362)
- **Unified `marts.fct_senior_singles_games`:** 167,250
- **Latest Glicko-2 run (`run_id=27` at 2026-12-19 01:26 UTC):** 42,528 match ratings, 3,506 players rated (mode=`match`, rd_decay=`30.0 days`)

## Table Inventory (Row Counts & Disk Size)

| Table | Rows | Total Size |
| --- | --- | --- |
| `analytics.fct_glicko_match_ratings` | 42,528 | 12 MB |
| `analytics.fct_glicko_point_ratings` | 42,525 | 12 MB |
| `analytics.fct_glicko_set_ratings` | 42,528 | 12 MB |
| `analytics.fct_table_type_glicko_match_ratings` | 35,165 | 11 MB |
| `analytics.glicko_run_metadata` | 27 | 64 kB |
| `analytics.dim_table_brands` | 13 | 32 kB |
| `ingest_ittf.ittf_player_profiles` | 2,931 | 1752 kB |
| `ingest_tleague.matches_raw` | 721 | 18 MB |
| `ingest_tleague.ingest_runs` | 1,017 | 368 kB |
| `ingest_tleague.players_raw` | 261 | 272 kB |
| `ingest_tleague.schedules_raw` | 6 | 216 kB |
| `ingest_tleague.season_targets` | 6 | 80 kB |
| `ingest_ttbl.players_raw` | 694 | 45 MB |
| `ingest_ttbl.matches_raw` | 649 | 18 MB |
| `ingest_ttbl.gamedays_raw` | 140 | 9632 kB |
| `ingest_ttbl.ingest_runs` | 1,907 | 688 kB |
| `ingest_ttbl.gameday_targets` | 140 | 112 kB |
| `ingest_ttbl_damen.matches_raw` | 397 | 2312 kB |
| `ingest_ttbl_damen.groups_raw` | 41 | 344 kB |
| `ingest_ttbl_damen.ingest_runs` | 500 | 232 kB |
| `ingest_ttbl_damen.group_targets` | 41 | 72 kB |
| `ingest_wtt.match_details_raw` | 203,057 | 1447 MB |
| `ingest_wtt.match_commentary_raw` | 203,057 | 740 MB |
| `ingest_wtt.ingest_runs` | 445,315 | 174 MB |
| `ingest_wtt.match_details_players_unpacked` | 460,002 | 109 MB |
| `ingest_wtt.match_entries_unpacked` | 203,057 | 46 MB |
| `ingest_wtt.player_details_raw` | 13,213 | 15 MB |
| `ingest_wtt.match_entries_payloads_raw` | 2,847 | 3872 kB |
| `ingest_wtt.event_sponsors_raw` | 2,847 | 912 kB |
| `ingest_wtt.events_unpacked` | 2,972 | 840 kB |
| `ingest_wtt.events_by_year_raw` | 102 | 648 kB |
| `ingest_wtt.archived_results_fetches` | 456 | 128 kB |
| `intermediate.int_player_identity` | 643 | 264 kB |
| `intermediate_tleague.int_tleague_senior_singles` | 2,362 | 1000 kB |
| `intermediate_tleague.int_tleague_senior_singles_games` | 8,608 | 960 kB |
| `intermediate_tleague.int_tleague_players` | 258 | 136 kB |
| `intermediate_tleague.int_tleague_player_id_map` | 259 | 24 kB |
| `intermediate_ttbl.int_ttbl_senior_singles` | 2,390 | 1592 kB |
| `intermediate_ttbl.int_ttbl_senior_singles_games` | 9,261 | 1472 kB |
| `intermediate_ttbl.int_ttbl_player_id_map` | 694 | 264 kB |
| `intermediate_ttbl.int_ttbl_players` | 197 | 136 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_senior_singles_games` | 9,111 | 1240 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_senior_singles` | 2,393 | 1104 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_players` | 188 | 40 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_player_id_map` | 188 | 24 kB |
| `intermediate_wtt.int_wtt_senior_singles_games` | 140,398 | 13 MB |
| `intermediate_wtt.int_wtt_senior_singles` | 36,133 | 11 MB |
| `intermediate_wtt.int_event_equipment_sponsors` | 425 | 40 kB |
| `marts.mart_metadata` | 1 | 8192 bytes |
| `marts_tleague.dim_matches` | 3,090 | 1192 kB |
| `marts_tleague.fct_senior_singles_matches` | 2,362 | 1120 kB |
| `marts_tleague.fct_senior_singles_games` | 8,608 | 824 kB |
| `marts_tleague.fct_player_match_point_stats` | 4,720 | 776 kB |
| `marts_tleague.dim_players` | 258 | 72 kB |
| `marts_tleague.dim_events` | 6 | 16 kB |
| `marts_ttbl.fct_scoring_updates` | 177,088 | 65 MB |
| `marts_ttbl.dim_matches` | 3,062 | 1504 kB |
| `marts_ttbl.fct_senior_singles_matches` | 2,390 | 1344 kB |
| `marts_ttbl.fct_senior_singles_games` | 9,261 | 888 kB |
| `marts_ttbl.fct_player_match_point_stats` | 3,680 | 592 kB |
| `marts_ttbl.dim_players` | 197 | 136 kB |
| `marts_ttbl.dim_events` | 10 | 16 kB |
| `marts_ttbl_damen.dim_matches` | 3,615 | 1688 kB |
| `marts_ttbl_damen.fct_senior_singles_matches` | 2,393 | 1288 kB |
| `marts_ttbl_damen.fct_senior_singles_games` | 9,111 | 864 kB |
| `marts_ttbl_damen.dim_players` | 188 | 72 kB |
| `marts_ttbl_damen.dim_events` | 11 | 16 kB |
| `marts_wtt.fct_match_commentary` | 6,920,173 | 1775 MB |
| `marts_wtt.dim_matches` | 208,579 | 92 MB |
| `marts_wtt.fct_senior_singles_matches` | 36,100 | 17 MB |
| `marts_wtt.fct_senior_singles_games` | 140,270 | 13 MB |
| `marts_wtt.fct_player_match_point_stats` | 27,580 | 4224 kB |
| `marts_wtt.dim_players` | 12,474 | 1744 kB |
| `marts_wtt.dim_events` | 2,970 | 520 kB |
| `seeds.player_profile_overrides` | 9,789 | 720 kB |
| `seeds.player_identity_overrides` | 201 | 64 kB |
| `seeds.event_sponsors_manual` | 251 | 56 kB |
| `seeds.match_score_overrides` | 45 | 48 kB |
| `seeds.action_types` | 23 | 16 kB |
| `seeds.iso3_to_ioc_country_codes` | 37 | 16 kB |
| `seeds.match_format_overrides` | 24 | 16 kB |
| `seeds.result_types` | 8 | 16 kB |
| `seeds.round_codes` | 35 | 16 kB |
| `seeds.sponsor_domains` | 17 | 16 kB |
| `seeds.tleague_match_score_overrides` | 6 | 16 kB |
| `seeds.ttbl_damen_match_score_overrides` | 39 | 16 kB |
| `seeds.ttbl_match_score_overrides` | 16 | 16 kB |
| `staging_tleague.stg_tleague__games` | 10,389 | 1176 kB |
| `staging_tleague.stg_tleague__rubbers` | 3,090 | 744 kB |
| `staging_tleague.stg_tleague__ties` | 784 | 264 kB |
| `staging_tleague.stg_tleague__players` | 250 | 136 kB |
| `staging_tleague.stg_tleague__teams` | 12 | 16 kB |
| `staging_ttbl.stg_ttbl__sets` | 10,063 | 1688 kB |
| `staging_ttbl.stg_ttbl__rubbers` | 3,062 | 1336 kB |
| `staging_ttbl.stg_ttbl__ties` | 721 | 1032 kB |
| `staging_ttbl.stg_ttbl__players` | 694 | 520 kB |
| `staging_ttbl.stg_ttbl__teams` | 194 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__sets` | 11,794 | 1680 kB |
| `staging_ttbl_damen.stg_ttbl_damen__rubbers` | 3,615 | 952 kB |
| `staging_ttbl_damen.stg_ttbl_damen__players` | 537 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__ties` | 427 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__teams` | 104 | 24 kB |
| `staging_wtt.stg_match_details` | 202,973 | 96 MB |
| `staging_wtt.stg_match_entries` | 203,057 | 33 MB |
| `staging_wtt.stg_team_match_rubbers` | 5,522 | 3208 kB |
| `staging_wtt.stg_wtt_players` | 12,472 | 1640 kB |
| `staging_wtt.stg_events` | 2,972 | 552 kB |
| `staging_wtt.stg_event_sponsors` | 1,661 | 312 kB |
