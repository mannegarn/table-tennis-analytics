# 0022. Polish LOTTO Superliga & Ekstraklasa (`pl_superliga`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0019, and ADR 0020.

## Context

Adding Poland's top-flight table tennis leagues (Men's **LOTTO Superliga** and Women's **Ekstraklasa**) adds another deep European pro pool with strong WTT and ETTU bridge-player overlap (including Polish national team players and European/Asian club imports) from the `2021-2022` season onward.

Read-only discovery surfaced two candidate hosts and several source-specific rules:

1. **Sanctioned source (`pzts.pl`) vs. blocked site (`lottosuperliga.pl`):**
   - `https://lottosuperliga.pl/robots.txt` returns `403 Forbidden`, so it is skipped.
   - `https://www.pzts.pl/rozgrywki-ligowe/` (official Polish Table Tennis Association portal) only disallows `/?blackhole` and `/wp-admin/` in `robots.txt` and serves clean UTF-8 server-rendered HTML across seasons, league schedules (regular season plus play-offs), match protocols, club pages (with table/ball/flooring metadata), and player profiles.
2. **Per-season player IDs and birth-year-only profiles:**
   - PZTS mints a fresh numeric `zawodnik_id` and `Nr licencji` for each player every season.
   - Player pages provide `birth_year` (`ur. YYYY`) and Polish country names (`Polska`, `Japonia`, etc.), with **no exact date of birth** and **no ITTF ID**.
   - Club pages also list personal contact info for team managers (`Kierownik`), and player/club assets come from `ligi.pzts.pl` avatars.
3. **Six distinct scoring regimes across 2021-2022 through 2026-2027:**
   - `2021-2022` and `2022-2023` Men: Rubbers 1-3 Bo5 11-point win-by-2, Rubber 4 Bo3 singles 11-point win-by-2, Rubber 5 Bo3 doubles (`decider_game_rule = 'standard'`).
   - `2023-2024` Men: Rubbers 1-4 Bo5 singles and Rubber 5 Bo5 doubles with a 6-point sudden-death 5th set (`5-5` sudden death, `decider_game_rule = 'first_to_6_sd'`).
   - `2024-2025` and `2025-2026` Men: Rubbers 1-5 Bo5 singles with a 6-point sudden-death 5th set (`decider_game_rule = 'first_to_6_sd'`).
   - `2026-2027` Men: Regular 11-point games use `10-10` sudden death (`advantage_per_game = 1`, `sudden_death_point = 11`) plus a 6-point sudden-death decider, and Rubber 5 is a Bo3 singles rubber with a 6-point sudden-death 3rd set (`best_of = 3`, `decider_game_rule = 'first_to_6_sd'`).
   - `2021-2022` through `2024-2025` Women: Rubbers 1-5 Bo5 singles 11-point win-by-2 (`decider_game_rule = 'standard'`).
   - `2025-2026` and `2026-2027` Women: Rubbers 1-5 Bo5 singles 11-point win-by-2 with a 6-point sudden-death 5th set (`decider_game_rule = 'first_to_6_sd'`).
4. **Upstream protocol edge cases:**
   - Zero-rubber team walkovers (`8` ties with `3:0` / `0:3` tie score and no individual rubbers) and admin-overturned ties (`8` ties where individual rubbers were played before the tie score was flipped to `3:0` / `0:3` `w.o.`).
   - Real upstream referee/data-entry anomalies (such as `5528:3` with a `14-11` Game 5 typo and `7608:1` ending `0-11, 0-6` suspected retirement).

## Decision

1. **Scope and `pl_superliga` vertical slice (`level_source`):**
   - Use source name `pl_superliga` across Postgres schemas (`ingest_pl_superliga`, `staging_pl_superliga`, `intermediate_pl_superliga`, `marts_pl_superliga`), dbt folders, and `source_system = 'pl_superliga'`.
   - Scope strictly to top-flight **LOTTO Superliga mężczyzn** (`men_superliga`) and **Ekstraklasa kobiet** (`women_ekstraklasa`) regular season + play-offs from `2021-2022` (`sezon/13`) onward (`PL_SUPERLIGA_MIN_SEASON_START_YEAR=2021`). Skip `lottosuperliga.pl`, `baraze/` relegation play-offs, `1. liga`, and the Polish Cup.
   - Migration `036_ingest_pl_superliga.sql` creates `ingest_pl_superliga` (`league_targets`, `schedules_raw`, `matches_raw`, `teams_raw`, `players_raw`, `ingest_runs`, `ingest_run_cooldowns`, and `schedules_pending`, `matches_pending`, `teams_pending`, `players_pending` reading strictly from raw tables per ADR 0004/0005).
   - Pure-stdlib HTML parsers (`src/tt_stats/pl_superliga/parse.py`) extract structured canonical JSONB payloads hashed deterministically (excluding club manager personal PII and `ligi.pzts.pl` avatar URLs at parse time). Five collectors (`tt-pl-superliga-discover`, `tt-pl-superliga-schedule-collect`, `tt-pl-superliga-matches-collect`, `tt-pl-superliga-teams-collect`, `tt-pl-superliga-players-collect`) run under `make collect-pl-superliga` and `COLLECT_SOURCES` at `PL_SUPERLIGA_MAX_CONCURRENT_REQUESTS=3` (configurable via `config.py` and `.env.example`), rejecting empty overwrites.
2. **Guarded intra-league cross-season stitching + 100% manual WTT/cross-league matching:**
   - Inside `intermediate_pl_superliga.int_pl_superliga_player_id_map` ONLY, automatically stitch per-season `zawodnik_id`s across strictly different seasons when exact non-null `(gender, folded_sorted_tokens, country_code, birth_year)` has `<= 1` raw ID per season (never merging two IDs in the same season), using the numerically smallest `player_id_num::text` as the canonical ID. Manual merge/split overrides in `corrections.player_identity` take precedence, guarded by `assert_int_pl_superliga_player_id_map_full_coverage` (coverage + strict idempotence) and clearable `warn_int_pl_superliga_player_id_map_ambiguous_keys`.
   - Append `'pl_superliga'` at anchor priority `5` in `dbt/macros/player_identity.sql` (`wtt -> ttbl -> ttbl_damen -> tleague -> ettu -> pl_superliga`).
   - Keep `source_dob = NULL` and `direct_wtt_id = NULL` in `intermediate.int_player_identity` so WTT and cross-league links stay **100% manual** via `make review-ui` (never auto-merging on name + country + birth year). Expose nullable `source_birth_year` on `int_player_identity` strictly for human display in the Review UI (`Year matches` / `Year differs (N yr)` inline badge without triggering exact-DOB auto-match conflicts).
3. **Scoring regimes, match triage, and mart separation:**
   - Model all 6 Polish scoring regimes in `staging_pl_superliga` and `intermediate_pl_superliga`, emitting `best_of` (`5` or `3`), `max_points_per_game = 11`, `advantage_per_game` (`2` or `1`), `sudden_death_point` (`99` or `11`), and `decider_game_rule` (`'standard'` or `'first_to_6_sd'`, introduced on `marts.fct_senior_singles_matches` and `app/lib/points_glicko.py` ahead of this integration so all leagues use one data-driven rule column).
   - Keep individual played rubbers inside admin-overturned ties (the tie table score was flipped administratively, while the played rubbers reflect real on-table play), ignore zero-rubber team walkovers in `fct_senior_singles_matches`, and expose `staging_corrections.pl_superliga_match_score_overrides` over `corrections.league_match_score`.
   - Extend `senior_singles_suspected_defaults` to catch 6-point decider bagels (`0-11, 0-6` / `11-0, 6-0`) and include `match_date` and player names across all match/score triage tests for easier lookup in `make review-ui`.
   - Keep unified `marts.*` schemas completely unchanged. Store Polish-specific extras (`home_table_model`, `home_ball_model`, `home_flooring`, `venue_address`, `referees`, `is_verified`, `cards_raw`, `notes`, `table_number`, `birth_year`, `latest_license_number`, `latest_team_name`) in `marts_pl_superliga.*`, and keep `head_shot = NULL` on `pl_superliga__dim_players`.

## Consequences

**Positive**

- Initial live backfill landed `12` leagues (`2021-09-03` to `2027-03-14`), `12` schedules, `1,131` completed ties (`28` future scheduled), `127` club profiles (`100%` with equipment), `1,236` per-season player profiles (`100%` with `birth_year` and country across `45` countries -> `596` canonical players via `640` guarded cross-season stitches across `292` multi-season players, `0` ambiguous collisions), `4,399` catalog rubbers (`4,292` singles + `107` doubles, `0` live), `4,292` senior singles matches (`4,291` rating-eligible; `221` Bo3; `2,083` `first_to_6_sd`; `260` `10-10` sudden death), and `15,937` senior singles games, bringing unified `marts.fct_senior_singles_matches` to `49,676` rows (`48,910` rating-eligible).
- Plugs cleanly into `intermediate.int_player_identity`, `make review-ui` (with birth-year display and match-date/player-name score triage), `health_report.py`, `summary.py`, `export_app_data.py`, and `vm_tests/api_smoke_test.py` (18 checks across 6 sources).
- Preserves unified `marts.*` contracts and privacy guarantees (no manager PII, no `ligi.pzts.pl` avatars, no exact DOB exports).

**Negative & Known Gaps**

- **Manual WTT & cross-league triage required:** Because PZTS omits exact birth dates and ITTF IDs, all `596` compiled Polish players start as `source_only` until triaged in `make review-ui` (`462` WTT candidates, `172` cross-league candidates, and `1` intra-Polish `name_subset` candidate `Manush Utpalbhai SHAH` / `Manush SHAH` surfaced immediately).
- **Upstream score anomalies queued for triage:** `1` error row (`5528:3`, `14-11` Game 5 typo) and `26` suspected defaults (including `7608:1`, `0-11, 0-6` retirement) await human verification in `make review-ui`.
- **No point-by-point logs or WTT-style tournament sponsors:** PZTS publishes per-game scores and club-level home table/ball models (`marts_pl_superliga.dim_matches`), not rally-by-rally serve logs (`4_Service_Win_Rate.py` stays WTT/TTBL/T.League) or event-level `ball_sponsor`/`table_sponsor` (`NULL` on `dim_events`).
