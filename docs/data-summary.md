# Database Data Summary

- **Generated at**: 2026-12-06 15:43:40 UTC
- **Database**: `tt_stats` (6261 MB)
- **Applied migrations**: 28

## Executive Data Overview

| Entity | Actual Count | Usable Data Snapshot |
| --- | --- | --- |
| Tournaments | 2,970 | 538 with matches; 511 with sponsors |
| Matches | 203,015 | 52,621 with non-empty details (52,620 with players); 69,011 with commentary (6,920,537 rows) |
| Players | 6,838 | 6,468 with WTT profile; 2,931 with ITTF profile (2,931 total ITTF rows) |

## High-Level Data Coverage (Has Data vs. Does Not Have Data)

| Entity / Check | Total | Has Data | No Data | Notes |
| --- | --- | --- | --- | --- |
| Calendar years fetched -> have events | 102 | 93 (91.2%) | 9 (8.8%) | range 1926-2027, 2 pending |
| Tournaments -> match list fetched | 2,970 | 2,846 (95.8%) | 124 (4.2%) | 1 pending |
| Tournaments -> have matches (>0) | 2,970 | 538 (18.1%) | 2,432 (81.9%) | remaining fetched events returned [] or are pending |
| Tournaments -> sponsors fetched | 2,970 | 2,846 (95.8%) | 124 (4.2%) | 1 pending |
| Tournaments -> have sponsors (>0) | 2,970 | 511 (17.2%) | 2,459 (82.8%) | remaining fetched events had 0 sponsors or are pending |
| Matches -> match details fetched | 203,015 | 203,006 (100.0%) | 9 (0.0%) | 110 pending |
| Matches -> have non-empty details | 203,015 | 52,621 (25.9%) | 150,394 (74.1%) | 150,385 fetched rows returned empty {} |
| Matches -> have unpacked players | 203,015 | 52,620 (25.9%) | 150,395 (74.1%) | from match_details_players_unpacked |
| Matches -> commentary fetched | 203,015 | 203,015 (100.0%) | 0 (0.0%) | 101 pending |
| Matches -> have commentary (>0 rows) | 203,015 | 69,011 (34.0%) | 134,004 (66.0%) | 6,920,537 total rows |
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
| Gameday targets -> schedule fetched | 140 / 140 | 28 pending (Bundesliga 120/120, Pokal 20/20) |
| Finished ties -> matches fetched | 641 | 0 pending (Bundesliga 578, Pokal 63) |
| Seen league players -> profiles fetched | 693 | 0 pending |

## TTBL Damen Ingestion Coverage (`ingest_ttbl_damen`)

| Entity / Check | Count | Notes |
| --- | --- | --- |
| Seasons discovered | 6 | span: 2021-2022 to 2026-2027 |
| Group targets -> schedule fetched | 41 / 41 | 6 pending |
| Finished ties -> matches fetched | 391 | 0 pending |

## Ingestion Run History (`ingest_wtt.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| wtt_matchcentre | 212,511 | 212,304 (99.9%) | 207 (0.1%) | 2026-12-05 15:50 UTC |
| wtt_match_commentary | 212,263 | 212,263 (100.0%) | 0 (0.0%) | 2026-12-05 15:50 UTC |
| wtt_player_details | 6,838 | 6,838 (100.0%) | 0 (0.0%) | 2026-11-30 20:29 UTC |
| wtt_getofficialresult | 2,907 | 2,906 (100.0%) | 1 (0.0%) | 2026-12-05 15:50 UTC |
| wtt_geteventequipmentwithlogo | 2,906 | 2,906 (100.0%) | 0 (0.0%) | 2026-12-05 15:50 UTC |
| wtt_eventcalendar | 164 | 164 (100.0%) | 0 (0.0%) | 2026-12-05 15:50 UTC |

## TTBL Ingestion Run History (`ingest_ttbl.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ttbl_player | 693 | 693 (100.0%) | 0 (0.0%) | 2026-12-06 14:12 UTC |
| ttbl_match | 641 | 641 (100.0%) | 0 (0.0%) | 2026-12-06 14:12 UTC |
| ttbl_gameday | 284 | 284 (100.0%) | 0 (0.0%) | 2026-12-06 14:12 UTC |

## TTBL Damen Ingestion Run History (`ingest_ttbl_damen.ingest_runs`)

| Endpoint | Total Runs | Succeeded | Failed | Last Run |
| --- | --- | --- | --- | --- |
| ttbl_damen_match | 391 | 391 (100.0%) | 0 (0.0%) | 2026-12-06 12:39 UTC |
| ttbl_damen_group | 43 | 43 (100.0%) | 0 (0.0%) | 2026-12-06 12:39 UTC |

## Unified Marts & Glicko-2 Ratings

- **Unified `marts.dim_events`:** 2,991
- **Unified `marts.dim_players`:** 6,626
- **Unified `marts.dim_matches`:** 213,204
- **Unified `marts.fct_senior_singles_matches`:** 39,401 (WTT: 34,692, TTBL: 2,359, TTBL Damen: 2,350)
- **Unified `marts.fct_senior_singles_games`:** 153,184
- **Latest Glicko-2 run (`run_id=16` at 2026-12-06 15:42 UTC):** 38,901 match ratings, 3,353 players rated (mode=`match`, rd_decay=`30.0 days`)

## Table Inventory (Row Counts & Disk Size)

| Table | Rows | Total Size |
| --- | --- | --- |
| `analytics.fct_glicko_point_ratings` | 38,898 | 12 MB |
| `analytics.fct_glicko_set_ratings` | 38,901 | 12 MB |
| `analytics.fct_glicko_match_ratings` | 38,901 | 11 MB |
| `analytics.fct_table_type_glicko_match_ratings` | 33,763 | 11 MB |
| `analytics.dim_table_brands` | 13 | 32 kB |
| `analytics.glicko_run_metadata` | 16 | 32 kB |
| `ingest_ittf.ittf_player_profiles` | 2,931 | 1752 kB |
| `ingest_ttbl.players_raw` | 693 | 45 MB |
| `ingest_ttbl.matches_raw` | 641 | 18 MB |
| `ingest_ttbl.gamedays_raw` | 140 | 9280 kB |
| `ingest_ttbl.ingest_runs` | 1,618 | 608 kB |
| `ingest_ttbl.gameday_targets` | 140 | 104 kB |
| `ingest_ttbl_damen.matches_raw` | 391 | 2280 kB |
| `ingest_ttbl_damen.groups_raw` | 41 | 224 kB |
| `ingest_ttbl_damen.ingest_runs` | 434 | 208 kB |
| `ingest_ttbl_damen.group_targets` | 41 | 32 kB |
| `ingest_wtt.match_details_raw` | 203,006 | 1243 MB |
| `ingest_wtt.match_commentary_raw` | 203,015 | 739 MB |
| `ingest_wtt.ingest_runs` | 437,589 | 172 MB |
| `ingest_wtt.match_entries_unpacked` | 203,015 | 46 MB |
| `ingest_wtt.match_details_players_unpacked` | 117,181 | 32 MB |
| `ingest_wtt.player_details_raw` | 6,838 | 8208 kB |
| `ingest_wtt.match_entries_payloads_raw` | 2,846 | 3864 kB |
| `ingest_wtt.event_sponsors_raw` | 2,846 | 904 kB |
| `ingest_wtt.events_unpacked` | 2,972 | 840 kB |
| `ingest_wtt.events_by_year_raw` | 102 | 632 kB |
| `intermediate_ttbl.int_ttbl_senior_singles` | 2,359 | 1576 kB |
| `intermediate_ttbl.int_ttbl_senior_singles_games` | 9,140 | 1448 kB |
| `intermediate_ttbl.int_ttbl_player_id_map` | 693 | 264 kB |
| `intermediate_ttbl.int_ttbl_players` | 196 | 136 kB |
| `intermediate_ttbl.int_ttbl_player_identity` | 196 | 40 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_senior_singles_games` | 8,943 | 1216 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_senior_singles` | 2,350 | 1088 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_player_identity` | 188 | 40 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_players` | 188 | 40 kB |
| `intermediate_ttbl_damen.int_ttbl_damen_player_id_map` | 188 | 24 kB |
| `intermediate_wtt.int_wtt_senior_singles_games` | 135,101 | 12 MB |
| `intermediate_wtt.int_wtt_senior_singles` | 34,692 | 10 MB |
| `intermediate_wtt.int_event_equipment_sponsors` | 422 | 40 kB |
| `marts.mart_metadata` | 1 | 8192 bytes |
| `marts_ttbl.dim_matches` | 3,022 | 1496 kB |
| `marts_ttbl.fct_senior_singles_matches` | 2,359 | 1328 kB |
| `marts_ttbl.fct_senior_singles_games` | 9,140 | 808 kB |
| `marts_ttbl.dim_players` | 196 | 136 kB |
| `marts_ttbl.dim_events` | 10 | 16 kB |
| `marts_ttbl_damen.dim_matches` | 3,555 | 1664 kB |
| `marts_ttbl_damen.fct_senior_singles_matches` | 2,350 | 1216 kB |
| `marts_ttbl_damen.fct_senior_singles_games` | 8,943 | 784 kB |
| `marts_ttbl_damen.dim_players` | 188 | 72 kB |
| `marts_ttbl_damen.dim_events` | 11 | 16 kB |
| `marts_wtt.fct_match_commentary` | 6,908,981 | 2286 MB |
| `marts_wtt.dim_matches` | 206,627 | 74 MB |
| `marts_wtt.fct_senior_singles_matches` | 34,692 | 16 MB |
| `marts_wtt.fct_senior_singles_games` | 135,101 | 11 MB |
| `marts_wtt.dim_players` | 6,469 | 1064 kB |
| `marts_wtt.dim_events` | 2,970 | 520 kB |
| `seeds.player_profile_overrides` | 3,762 | 304 kB |
| `seeds.player_identity_overrides` | 190 | 64 kB |
| `seeds.event_sponsors_manual` | 245 | 56 kB |
| `seeds.match_score_overrides` | 45 | 48 kB |
| `seeds.action_types` | 23 | 16 kB |
| `seeds.iso3_to_ioc_country_codes` | 37 | 16 kB |
| `seeds.match_format_overrides` | 24 | 16 kB |
| `seeds.result_types` | 8 | 16 kB |
| `seeds.round_codes` | 35 | 16 kB |
| `seeds.sponsor_domains` | 17 | 16 kB |
| `seeds.ttbl_damen_match_score_overrides` | 39 | 16 kB |
| `seeds.ttbl_match_score_overrides` | 16 | 16 kB |
| `staging_ttbl.stg_ttbl__scoring_updates` | 174,206 | 62 MB |
| `staging_ttbl.stg_ttbl__sets` | 9,935 | 1664 kB |
| `staging_ttbl.stg_ttbl__rubbers` | 3,022 | 1320 kB |
| `staging_ttbl.stg_ttbl__ties` | 721 | 1032 kB |
| `staging_ttbl.stg_ttbl__players` | 693 | 520 kB |
| `staging_ttbl.stg_ttbl__teams` | 194 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__sets` | 11,579 | 1648 kB |
| `staging_ttbl_damen.stg_ttbl_damen__rubbers` | 3,555 | 936 kB |
| `staging_ttbl_damen.stg_ttbl_damen__players` | 535 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__ties` | 427 | 136 kB |
| `staging_ttbl_damen.stg_ttbl_damen__teams` | 104 | 24 kB |
| `staging_wtt.stg_match_commentary` | 6,908,981 | 1324 MB |
| `staging_wtt.stg_match_entries` | 203,015 | 33 MB |
| `staging_wtt.stg_match_details` | 52,621 | 25 MB |
| `staging_wtt.stg_team_match_rubbers` | 3,612 | 2112 kB |
| `staging_wtt.stg_wtt_players` | 6,468 | 952 kB |
| `staging_wtt.stg_events` | 2,972 | 552 kB |
| `staging_wtt.stg_event_sponsors` | 1,655 | 312 kB |
