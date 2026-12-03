# Database Data Summary

- **Generated at**: 2026-12-03 19:40:22 UTC
- **Database**: `tt_stats` (6217 MB)
- **Applied migrations**: 26

## Executive Data Overview

| Entity | Actual Count | Usable Data Snapshot |
| --- | --- | --- |
| Tournaments | 2,970 | 538 with matches; 511 with sponsors |
| Matches | 202,978 | 52,584 with non-empty details (52,583 with players); 69,011 with commentary (6,920,537 rows) |
| Players | 6,838 | 6,468 with WTT profile; 2,931 with ITTF profile (2,931 total ITTF rows) |

## High-Level Data Coverage (Has Data vs. Does Not Have Data)

| Entity / Check | Total | Has Data | No Data | Notes |
| --- | --- | --- | --- | --- |
| Calendar years fetched -> have events | 102 | 93 (91.2%) | 9 (8.8%) | range 1926-2027, 2 pending |
| Tournaments -> match list fetched | 2,970 | 2,846 (95.8%) | 124 (4.2%) | 2 pending |
| Tournaments -> have matches (>0) | 2,970 | 538 (18.1%) | 2,432 (81.9%) | remaining fetched events returned [] or are pending |
| Tournaments -> sponsors fetched | 2,970 | 2,846 (95.8%) | 124 (4.2%) | 2 pending |
| Tournaments -> have sponsors (>0) | 2,970 | 511 (17.2%) | 2,459 (82.8%) | remaining fetched events had 0 sponsors or are pending |
| Matches -> match details fetched | 202,978 | 202,969 (100.0%) | 9 (0.0%) | 389 pending |
| Matches -> have non-empty details | 202,978 | 52,584 (25.9%) | 150,394 (74.1%) | 150,385 fetched rows returned empty {} |
| Matches -> have unpacked players | 202,978 | 52,583 (25.9%) | 150,395 (74.1%) | from match_details_players_unpacked |
| Matches -> commentary fetched | 202,978 | 202,978 (100.0%) | 0 (0.0%) | 380 pending |
| Matches -> have commentary (>0 rows) | 202,978 | 69,011 (34.0%) | 133,967 (66.0%) | 6,920,537 total rows |
| Seen players -> WTT details fetched | 6,838 | 6,838 (100.0%) | 0 (0.0%) | 0 pending |
| Seen players -> WTT profile unpacked | 6,838 | 6,468 (94.6%) | 370 (5.4%) | non-empty GetPlayers response |
| Seen players -> ITTF profile | 6,838 | 2,931 (42.9%) | 3,907 (57.1%) | 3,907 pending; 2,931 total ITTF rows |

## Tournaments & Calendar

- **Calendar years fetched**: 102 (1926-2027), with **93** having events and **9** empty.
- **Calendar event rows**: 2,972 unpacked from 2,991 raw items.
- **Distinct tournaments (`event_id`)**: 2,970 (date span: 1926-12-06 to 2027-12-12).

## Players & Profile Enrichment

- **Distinct players seen in matches**: 6,838
- **WTT `player_details_raw` rows**: 6,838 (unpacked: 6,468)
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
| Gameday targets -> schedule fetched | 120 / 120 | 24 pending |
| Finished ties -> matches fetched | 578 | 0 pending |
| Seen league players -> profiles fetched | 379 | 0 pending |

## Ingestion Run History (`ingest_wtt.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| wtt_matchcentre | 211,804 | 211,606 (99.9%) | 198 (0.1%) | 2026-12-02 22:14 UTC |
| wtt_match_commentary | 211,565 | 211,565 (100.0%) | 0 (0.0%) | 2026-12-02 22:14 UTC |
| wtt_player_details | 6,838 | 6,838 (100.0%) | 0 (0.0%) | 2026-11-30 20:29 UTC |
| wtt_geteventequipmentwithlogo | 2,901 | 2,901 (100.0%) | 0 (0.0%) | 2026-12-02 22:14 UTC |
| wtt_getofficialresult | 2,901 | 2,901 (100.0%) | 0 (0.0%) | 2026-12-02 22:14 UTC |
| wtt_eventcalendar | 156 | 156 (100.0%) | 0 (0.0%) | 2026-12-02 22:14 UTC |

## TTBL Ingestion Run History (`ingest_ttbl.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ttbl_match | 578 | 578 (100.0%) | 0 (0.0%) | 2026-11-29 10:43 UTC |
| ttbl_player | 379 | 379 (100.0%) | 0 (0.0%) | 2026-11-29 10:43 UTC |
| ttbl_gameday | 144 | 144 (100.0%) | 0 (0.0%) | 2026-12-02 22:15 UTC |

## Unified Marts & Glicko-2 Ratings

- **Unified `marts.dim_events`:** 2,975
- **Unified `marts.dim_players`:** 6,507
- **Unified `marts.dim_matches`:** 209,156
- **Unified `marts.fct_senior_singles_matches`:** 36,752 (WTT: 34,618, TTBL: 2,134)
- **Unified `marts.fct_senior_singles_games`:** 143,166
- **Latest Glicko-2 run (`run_id=12` at 2026-12-01 22:50 UTC):** 36,211 match ratings, 3,239 players rated (mode=`match`, rd_decay=`30.0 days`)

## Table Inventory (Row Counts & Disk Size)

| Table | Rows | Total Size |
| --- | --- | --- |
| `analytics.fct_glicko_point_ratings` | 36,208 | 11 MB |
| `analytics.fct_glicko_set_ratings` | 36,211 | 11 MB |
| `analytics.fct_table_type_glicko_match_ratings` | 33,556 | 11 MB |
| `analytics.fct_glicko_match_ratings` | 36,211 | 10 MB |
| `analytics.dim_table_brands` | 13 | 32 kB |
| `analytics.glicko_run_metadata` | 12 | 32 kB |
| `ingest_ittf.ittf_player_profiles` | 2,931 | 1752 kB |
| `ingest_ttbl.players_raw` | 379 | 38 MB |
| `ingest_ttbl.matches_raw` | 578 | 16 MB |
| `ingest_ttbl.gamedays_raw` | 120 | 7824 kB |
| `ingest_ttbl.ingest_runs` | 1,101 | 440 kB |
| `ingest_ttbl.gameday_targets` | 120 | 80 kB |
| `ingest_wtt.match_details_raw` | 202,969 | 1243 MB |
| `ingest_wtt.match_commentary_raw` | 202,978 | 734 MB |
| `ingest_wtt.ingest_runs` | 436,165 | 172 MB |
| `ingest_wtt.match_entries_unpacked` | 202,978 | 46 MB |
| `ingest_wtt.match_details_players_unpacked` | 116,724 | 31 MB |
| `ingest_wtt.player_details_raw` | 6,838 | 8208 kB |
| `ingest_wtt.match_entries_payloads_raw` | 2,846 | 3856 kB |
| `ingest_wtt.event_sponsors_raw` | 2,846 | 904 kB |
| `ingest_wtt.events_unpacked` | 2,972 | 840 kB |
| `ingest_wtt.events_by_year_raw` | 102 | 632 kB |
| `intermediate_ttbl.int_ttbl_senior_singles` | 2,134 | 1360 kB |
| `intermediate_ttbl.int_ttbl_senior_singles_games` | 8,284 | 1128 kB |
| `intermediate_ttbl.int_ttbl_player_id_map` | 379 | 136 kB |
| `intermediate_ttbl.int_ttbl_players` | 156 | 136 kB |
| `intermediate_ttbl.int_ttbl_player_identity` | 156 | 40 kB |
| `intermediate_wtt.int_wtt_senior_singles_games` | 134,882 | 12 MB |
| `intermediate_wtt.int_wtt_senior_singles` | 34,618 | 10 MB |
| `intermediate_wtt.int_event_equipment_sponsors` | 421 | 40 kB |
| `marts.mart_metadata` | 1 | 8192 bytes |
| `marts_ttbl.dim_matches` | 2,720 | 1344 kB |
| `marts_ttbl.fct_senior_singles_matches` | 2,134 | 1280 kB |
| `marts_ttbl.fct_senior_singles_games` | 8,284 | 728 kB |
| `marts_ttbl.dim_players` | 156 | 136 kB |
| `marts_ttbl.dim_events` | 5 | 16 kB |
| `marts_wtt.fct_match_commentary` | 6,908,981 | 2286 MB |
| `marts_wtt.dim_matches` | 206,436 | 74 MB |
| `marts_wtt.fct_senior_singles_matches` | 34,618 | 16 MB |
| `marts_wtt.fct_senior_singles_games` | 134,882 | 11 MB |
| `marts_wtt.dim_players` | 6,469 | 1064 kB |
| `marts_wtt.dim_events` | 2,970 | 520 kB |
| `seeds.player_profile_overrides` | 3,662 | 296 kB |
| `seeds.event_sponsors_manual` | 244 | 56 kB |
| `seeds.match_score_overrides` | 45 | 48 kB |
| `seeds.player_identity_overrides` | 65 | 48 kB |
| `seeds.action_types` | 23 | 16 kB |
| `seeds.iso3_to_ioc_country_codes` | 37 | 16 kB |
| `seeds.match_format_overrides` | 24 | 16 kB |
| `seeds.result_types` | 8 | 16 kB |
| `seeds.round_codes` | 34 | 16 kB |
| `seeds.sponsor_domains` | 17 | 16 kB |
| `seeds.ttbl_match_score_overrides` | 16 | 16 kB |
| `staging_ttbl.stg_ttbl__scoring_updates` | 155,189 | 51 MB |
| `staging_ttbl.stg_ttbl__sets` | 9,011 | 1288 kB |
| `staging_ttbl.stg_ttbl__rubbers` | 2,720 | 1120 kB |
| `staging_ttbl.stg_ttbl__ties` | 656 | 1032 kB |
| `staging_ttbl.stg_ttbl__players` | 379 | 264 kB |
| `staging_ttbl.stg_ttbl__teams` | 59 | 40 kB |
| `staging_wtt.stg_match_commentary` | 6,908,981 | 1324 MB |
| `staging_wtt.stg_match_entries` | 202,978 | 33 MB |
| `staging_wtt.stg_match_details` | 52,584 | 25 MB |
| `staging_wtt.stg_team_match_rubbers` | 3,458 | 2088 kB |
| `staging_wtt.stg_wtt_players` | 6,468 | 952 kB |
| `staging_wtt.stg_events` | 2,972 | 552 kB |
| `staging_wtt.stg_event_sponsors` | 1,655 | 312 kB |
