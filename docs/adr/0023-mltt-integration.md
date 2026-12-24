# 0023. Major League Table Tennis (`mltt`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0019, and ADR 0020.

## Context

Major League Table Tennis (**MLTT**) is the United States professional co-ed franchise table tennis league, bringing international WTT regulars (such as Liam Pitchford, Koki Niwa, Emmanuel Lebesson, Enzo Angles, Jin Takuya, David McBeath, and Lily Zhang) and top North American players into a single North American pool.

Read-only discovery on `https://web.mltt.com/api/` (the Next.js backend embedded by `mltt.com/results` and `/league/schedule`) surfaced several source-specific rules and quirks:

1. **Single public REST JSON API from Season 2 onward:**
   - `/api/seasons`, `/api/schedules`, `/api/schedules/{schedule_id}/matches`, and `/api/results?matchId=...&team1Id=...&team2Id=...` return structured JSON with no auth and stable player UUIDs across seasons (`Season 2` `2024-2025`, `Season 3` `2025-2026`, `Season 4` `2026-2027`; `Season 1` has `0` schedules on both `web.mltt.com` and `spindex.mltt.com`).
   - `https://www.mltt.com/team-members/<slug>` Webflow bio pages carry `Date of Birth` and `Grip` for active players, but expose **no MLTT UUID or `spindexId`**, so they cannot be auto-joined under our player-matching rules and are left out for now.
   - `/api/results` returns HTTP `200` with an all-zero empty shell missing `team_info` for unknown `matchId`s, and swaps `teamA`/`teamB` if `team1Id`/`team2Id` are reversed.
   - `Season 4` carries an upstream inverted `endDate` typo (`2026-04-30` < `2026-09-01`) while schedules run through `2027-04-04`.
2. **Co-ed team ties, cross-gender singles, and the Golden Game:**
   - Each team tie has 5 rubbers (`singles_1`, `singles_2`, `doubles_1`, `singles_3`, `singles_4`) worth 3 games each (`15` team points total) followed by a 21-point rotating-roster **Golden Game** worth `6` team points (`21` total, odd so ties never draw).
   - Every singles and doubles rubber plays **all 3 games** (`fixed_3_games`, `scheduled_games = 3`, `best_of = NULL`, `3-0` or `2-1`) to 11 points with **10-10 Golden Point sudden death** (`max_points_per_game = 11`, `advantage_per_game = 1`, `sudden_death_point = 11`, `decider_game_rule = 'standard'`).
   - Season 2 included `16` cross-gender Men-vs-Women singles rubbers (across `singles_2` and `singles_3`), and Season 4 included `1` gender-asymmetric doubles rubber (`F+M vs M+M`).
   - API ties have no explicit round field; Championship Weekend stops (`venue ILIKE '%Championship%'`) hold 4 ties split 2+2 across two days (`SF` on Day 1, `BRONZE` between Day 1 losers and `F` between Day 1 winners on Day 2).
3. **TOAST payload size and player profiles:**
   - Each `matches_raw.payload` is ~33 KB because `free_agents` (a list of team-shaped objects) and `team_info.players` repeat full rosters on every tie.
   - Embedded player profiles provide `name`, `gender`, `citizenship`, `hand`, `residence`, `us_eligible`, `spindexId`, and `rating`, but **no date of birth** and **no ITTF ID**.

## Decision

1. **Scope and `mltt` vertical slice (`level_source`):**
   - Use source name `mltt` across Postgres schemas (`ingest_mltt`, `staging_mltt`, `intermediate_mltt`, `marts_mltt`), dbt folders, and `source_system = 'mltt'`.
   - Scope to `Season 2` onward (`MLTT_START_SEASON=2`). Migration `037_ingest_mltt.sql` creates `ingest_mltt` (`season_targets`, `schedule_targets`, `schedule_matches_raw`, `matches_raw`, `ingest_runs`, `ingest_run_cooldowns`, and `schedules_pending`, `matches_pending` reading strictly from raw tables per ADR 0004/0005, omitting `end_date >= start_date` CHECKs and normalizing windows with `GREATEST(start_date, end_date)`).
   - Three collectors (`tt-mltt-discover`, `tt-mltt-schedule-collect`, `tt-mltt-matches-collect`) run under `make collect-mltt` and `COLLECT_SOURCES` at `MLTT_MAX_CONCURRENT_REQUESTS=3` (`follow_redirects=False`), validating `teamA.team_info.id == team1Id` and `teamB.team_info.id == team2Id` and rejecting empty overwrites.
   - Heavy staging models (`stg_mltt__ties`, `stg_mltt__rubbers`, `stg_mltt__games`, `stg_mltt__players`) detoast `matches_raw.payload` once via `matches_slim as materialized` stripping `free_agents` and `team_info.players` (`~2.35s` total vs `~90s` unmaterialized).
2. **Cross-gender isolation and Golden Game handling:**
   - Derive `gender_category` and `is_cross_gender` strictly from participating players' genders (never from slot names `singles_1..4`), coalescing `is_cross_gender` to `false` if gender is missing.
   - Retain all unpacked rubbers (`1,090` rows, including cross-gender M-vs-F singles, asymmetric doubles, and tie Golden Game columns) in `marts_mltt.dim_matches`.
   - Exclude `is_cross_gender` (and any unknown-gender singles) from **both** unified `marts.dim_matches` (guarded by `assert_marts_dim_matches_no_mltt_cross_gender`) and `marts.fct_senior_singles_matches` so unified marts and Men's/Women's Glicko-2 pools stay strictly single-gender.
   - Map balanced `1M+1F vs 1M+1F` mixed doubles to `discipline = 'mixed_doubles'` in `mltt__dim_matches` if they appear in future seasons.
   - Feed official MLTT tie scores (including the 6-point Golden Game) from `stg_mltt__ties` into `intermediate.int_team_match_results` so `marts.fct_team_rubber_results` reflects true team-tie wins/losses.
   - Emit `match_format = 'fixed_3_games'`, `best_of = NULL`, `scheduled_games = 3`, `scoring_rule = 'games_won'`, `max_points_per_game = 11`, `advantage_per_game = 1`, `sudden_death_point = 11`, `decider_game_rule = 'standard'`, with completed same-gender MLTT singles marked `is_rating_eligible = true` (zero unified schema changes).
3. **Events grain, player identity, and Review UI guard:**
   - Emit 1 multi-gender event per season (`MLTT Season 2`, `MLTT Season 3`, `MLTT Season 4`, `country = 'USA'`, `continent_code = 'americas'`) in `mltt__dim_events` with per-weekend venue/city/state on `dim_matches.venue_name`.
   - Append `'mltt'` at anchor priority `6` in `dbt/macros/player_identity.sql` (`wtt -> ttbl -> ttbl_damen -> tleague -> ettu -> pl_superliga -> mltt`), keeping `source_dob = NULL`, `source_birth_year = NULL`, `direct_wtt_id = NULL`, and `head_shot = NULL` (100% manual WTT and cross-league matching via `make review-ui`).
   - Add `exclude_cross_gender: true` on `staging_corrections.mltt_match_score_overrides` so `match_score_overrides_valid` and Review UI's score queue (`_fetch_rubber_context` / `_validate_league_score_payload`) reject score overrides on cross-gender rubbers that `int_mltt_senior_singles` excludes.

## Consequences

**Positive**

- Initial live backfill landed `3` seasons (`Season 2` `2024-09-13` to `2025-04-13`, `Season 3` `2025-09-05` to `2026-04-19`, `Season 4` `2026-09-11` to `2027-04-04`), `44` schedules, `260` ties (`218` Finished, `42` Scheduled), `1,090` source-mart rubbers (`646` men's singles, `210` women's singles, `16` Season 2 cross-gender singles, `217` men's doubles, `1` Season 4 asymmetric doubles), `1,073` unified `marts.dim_matches` rows (`0` cross-gender), `856` rating-eligible senior singles matches (`0` anomalies), `2,568` games (`421` 10-10 Golden Point games), `123` unique players (`95` M, `28` F across `31` mapped countries, `100%` with `country_code` and `hand`), and `856` `fct_team_rubber_results` rows.
- Plugs cleanly into `intermediate.int_player_identity`, `make review-ui` (with `exclude_cross_gender` guard), `health_report.py`, `summary.py`, `export_app_data.py`, `web/` (`leagues.ts`, `rounds.ts`, About page, and player win rates), and `vm_tests/api_smoke_test.py` (21 checks across 7 sources).
- Preserves unified `marts.*` contracts and privacy guarantees (no `web.mltt.com` avatars, no exact DOB exports).

**Negative & Known Gaps**

- **Manual WTT & cross-league triage required:** Because `web.mltt.com` omits birth dates and ITTF IDs, all `123` compiled MLTT players start as `source_only` until triaged in `make review-ui` (`121` WTT candidates and `44` cross-league candidates surfaced on initial build).
- **Season 1 unavailable upstream:** `Season 1` (`2023-2024`) has `0` schedules on both `web.mltt.com` and `spindex.mltt.com`.
- **No point-by-point logs or tournament sponsors:** `web.mltt.com` publishes per-game scores (`gm_1..gm_3`), not rally-by-rally serve logs (`4_Service_Win_Rate.py` stays WTT/TTBL/T.League) or event-level `ball_sponsor`/`table_sponsor`.
