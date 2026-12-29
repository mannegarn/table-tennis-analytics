# 0016. TTBL integration, multi-grain Glicko-2, and 30-day RD inactivity decay

## Status

Accepted (December 2026). Supersedes ADR 0015 §2 (zero RD decay default) and extends ADR 0014 & ADR 0015. Extended by ADR 0017 and ADR 0018; per-league `int_ttbl_player_identity` superseded by ADR 0019 (`intermediate.int_player_identity`). Addendum (2026-12-27): migration `053` adds a click-TT fallback for empty `TTBL 2023-2024` playoff stubs on `ttbl.de`. Extended by ADR 0037.

## Context

Three major changes evolved the warehouse and analytics pipeline beyond the November 2026 baseline documented in ADR 0014 and ADR 0015:

1. **German TTBL (1. Bundesliga & DTTB-Pokal Herren) integration:** ADR 0015 originally disabled Glicko-2 inactivity RD decay (`glicko_rd_decay_days = None`) because national/team leagues were not yet ingested and WTT-only gaps penalized active league players. With the full German TTBL vertical slice now live (`ingest_ttbl` -> `staging_ttbl` -> `intermediate_ttbl` -> `marts_ttbl` -> unified `marts.*`), men's players have both international WTT and domestic Bundesliga + German Cup (`DTTB-Pokal Herren`) match coverage (`2,359` senior singles rubbers across `10` events in `5` seasons `2022-2023`–`2026-2027`: `2,134` league + `225` cup; `196` players).
2. **Multi-grain Glicko-2 models & deterministic tie-breaking:** Alongside match-outcome ratings (`analytics.fct_glicko_match_ratings`), the engine now computes table-type ratings (`analytics.fct_table_type_glicko_match_ratings`), fractional set-share ratings (`analytics.fct_glicko_set_ratings`), and fractional point-share ratings (`analytics.fct_glicko_point_ratings`), plus `analytics.dim_table_brands`. Team-tie rubbers occurring on the same date require deterministic ordering (`round_order`, `parent_document_code`, `rubber_number`, `match_sk`) and a persisted `rating_seq` column so downstream Streamlit views never depend on `match_sk` hash ordering.
3. **Expanded Streamlit Parquet snapshots:** `make app-refresh` (`tt-app-export`) originally expanded to 11 Parquet snapshots (later trimmed to 10 snapshots totaling ~7.9 MB once `fct_table_type_glicko_match_ratings.parquet` became unused by Streamlit, keeping `analytics.fct_table_type_glicko_match_ratings` in Postgres only) and tracks collection freshness across all scraped `ingest_*.ingest_runs` tables.

## Decision

1. **Full TTBL vertical slice (`level_source`), covering both 1. Bundesliga and DTTB-Pokal Herren:**
   - Collect TTBL schedules, ties, and per-season player profiles via `make collect-ttbl` into `ingest_ttbl` with per-source `ingest_runs` and `ingest_run_cooldowns` backoff. Migration `028_ingest_ttbl_pokal.sql` adds `competition` (`'bundesliga'` or `'pokal'`) to `gameday_targets`, `gamedays_raw`, and `matches_raw` so German Men's Cup (`ttbl.de/pokal/...`) shares the `ttbl` slice without creating a new source schema.
   - Keep Bundesliga `source_event_id` as `<season>` (preserving all existing Bundesliga `event_sk` and `match_sk` hashes) and give Pokal its own `source_event_id` (`<season>:pokal`) and display name (`DTTB-Pokal Herren <season>`).
   - Reconcile TTBL players intra-league (`int_ttbl_player_id_map`, `int_ttbl_players`, preferring Bundesliga attributes over Pokal when both exist) and cross-source against WTT/ITTF (`int_ttbl_player_identity`, `seeds.iso3_to_ioc_country_codes`, `seeds.player_identity_overrides`), merging unified profiles in `marts.dim_players` and unioning `marts_wtt` + `marts_ttbl` into `marts.*`.
2. **Enable 30-day Glicko-2 RD inactivity decay by default (`GLICKO_RD_DECAY_DAYS=30.0`):**
   - `Settings.glicko_rd_decay_days` defaults to `30.0` (1 rating period per 30 inactive days via Glicko-2 Step 6, growing RD toward `350.0` without drifting rating means).
   - `Glicko2Config` retains `rd_decay_days: float | None = None` on direct dataclass construction, while `Glicko2Config.from_settings()` and `tt-glicko-build` / `make glicko-run` apply the `30.0`-day default (`--rd-decay-days 0` disables it).
3. **Unified four-table `analytics.*` schema + `rating_seq`:**
   - Migrations `020`–`026` extend `analytics.*` with `dim_table_brands`, `fct_table_type_glicko_match_ratings`, `fct_glicko_set_ratings`, `fct_glicko_point_ratings`, and monotonic `rating_seq` across all four rating tables.
   - `glicko2.py` orders matches deterministically using `round_order`, `parent_document_code`, `COALESCE(rubber_number, 0)`, and `match_sk`.
4. **10-file Parquet snapshot contract (`app/data/`):**
   - `export_app_data.py` exports 10 snapshots (`dim_events`, `dim_players`, `dim_table_brands`, `fct_senior_singles_matches`, `fct_senior_singles_games`, `catalog_matches_by_event_gender`, `player_serve_receive_stats`, `fct_glicko_match_ratings`, `fct_glicko_set_ratings`, and `fct_glicko_point_ratings`) plus `snapshot_metadata.json` (`last_collected_at_utc` computed across all scraped `ingest_*.ingest_runs`). `analytics.fct_table_type_glicko_match_ratings` stays in Postgres for ad-hoc analysis and is not exported to `app/data/`.

## Consequences

**Positive**

- Returning players after multi-month layoffs adjust faster and more accurately via Glicko-2 RD growth while inactive rating means stay unchanged.
- Same-day matches and TTBL/WTT team-tie rubbers replay and display in exact chronological order via `rating_seq`.
- Unified `marts.*` and `app/data/` seamlessly combine WTT international events and German TTBL league and cup matches with zero schema changes to Streamlit pages.

**Negative**

- Players active only in unscraped domestic leagues (e.g. Pro A, Superliga, MLTT) still experience RD growth between WTT appearances until those leagues are ingested.
- Snapshot payload size in Git grew from ~1.9 MB to ~7.9 MB to bundle three Glicko-2 rating tables and serve/receive aggregates.

## Addendum (2026-12-27): `TTBL 2023-2024` Play-offs click-TT Fallback (Migration `053`)

Upstream `ttbl.de` serves empty stub payloads (`games=[]`, `homeGames=0`, `awayGames=0`, null players) for all 6 `TTBL 2023-2024` playoff ties (`5` SF + `1` F) already landed in `ingest_ttbl.matches_raw`.

- Migration `053_ingest_ttbl_clicktt_fallback.sql` adds `ingest_ttbl.clicktt_matches_raw` and raw-only `clicktt_matches_pending`, populated by `tt-ttbl-clicktt-fallback-collect` (reusing `TtblDamenClient` on official DTTB click-TT group `DTTB/23--24/ligen/TTBL_Play-offs/gruppe/444482`).
- `stg_ttbl__rubbers` unions click-TT rows only when `matches_raw` has `0` rubbers, forcing singles to positions `1..4` and doubles to position `5`, mapping players via an explicit verified 15-row `clicktt_person_id -> league_player_id` map (no dynamic name matching), and tagging `rubber_source` (`'ttbl_api'` or `'clicktt'`).
- `TTBL 2023-2024` grows from `403` `LEAGUE` singles (max `2024-04-28`) to `424` rated senior singles (`403` `LEAGUE` + `17` `SF` + `4` `F`, max `2024-06-30`, including Dusseldorf 3-1 Saarbrucken Final) plus `1` SF doubles rubber in `dim_matches` (`22` played rubbers + `8` Inactive = `30` rubbers across 6 ties, `90` standard 11-pt sets, `0` `scoringUpdates`).
- Bonus finding for later: `DTTB-Pokal Herren 2022-2023` is missing R16 on `ttbl.de` (available on click-TT `DTTB/P_22--23/pokalspiele/Achtelfinale/gruppe/413280` if wanted later).
