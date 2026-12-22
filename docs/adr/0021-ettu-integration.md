# 0021. European Table Tennis Union (`ettu`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, and ADR 0019.

## Context

Adding ETTU senior competitions (European Individual Championships, European Team Championships, Europe Top 16 Cup, ETTU Champions League Men & Women, and ETTU Europe Cup Men & Women) closes a major gap in WTT's post-2023 calendar, where continental championships and Top 16 events appear as `0`-match shells and European club competitions do not appear at all.

Auditing ETTU's online result archives surfaced two candidate hosts and several source-specific rules:

1. **Active API (`ettu.tv`) vs. legacy archive (`ttm.co.at`):**
   - `https://www.ettu.tv/` (linked from `ettu.org`) is backed by Stupa Sports Analytics' unauthenticated REST JSON API (`https://api-eu.stupaevents.com/ott/v1/`, header `tenant: ettu`, no `robots.txt` disallow), covering Feb 2025 onward.
   - `https://www.ttm.co.at/results/` holds older 2013-2025 results, stops at `ecc2025` (no 2026/27 club seasons), lacks ITTF IDs and birth dates, omits game-by-game scores in club web popups, and explicitly sets `User-agent: * / Disallow: /` in `robots.txt`.
2. **Event catalog filtering:** Stupa returns all 37 published ETTU events (senior, Europe Trophy tier-3 club, Team Euros Qualification, U21/Youth/U13, Youth Top 10, Youth Series, and draft/test events such as `EYC TEST 2`) with `season` and `tournament_type` left blank on most rows.
3. **Player IDs and missing birth dates:** `participant_details[].user_role_id` is stable across events, and `meta_data.license_id` mixes real ITTF IDs (`90000..599999`) with ETTU internal club licenses (`600000+`). No birth dates, height, weight, hand, grip, or style fields are exposed. Some match rows omit country metadata that is present in `get_event_participants`.
4. **ETTU competition formats and upstream API bugs:**
   - **Stupa `sets_won` mismatch:** `5` rubbers in 2025/26 Europe Cup Women report wrong `sets_won`/`sets` summary values while per-game `participants[].points` and `winner` agree.
   - **Stuck `IN_PROGRESS` rubbers in `SCORED` ties:** `3` completed rubbers (`76084`, `76706` `1-1` `fixed_3_games` draws; `40977` suspected walkover) remained `status = 'IN_PROGRESS'` inside `SCORED` parent ties.
   - **ETTU club 6-point deciding 5th set:** Champions League and Europe Cup best-of-5 rubbers play Game 5 first to 6 points with sudden death at `5-5` (Individual and Team Euros play standard 11-point 5th sets).
   - **Golden Matches (`best_of = 1`):** Tied two-legged club knockout ties (`3-3` aggregate) play single-game rubbers (`is_golden_match = true`, `19` rubbers).
   - **2026/27 Women's club `fixed_3_games`:** `2026/27` Champions League Women (`138`) and Europe Cup Women (`169`) play fixed 3-game rubbers (`3-0`, `2-1`, or `1-1` draws), plus `10` rubbers truncated after 1 game once the tie outcome was already decided.

## Decision

1. **Use `ettu.tv` only; skip `ttm.co.at`:**
   - Respect `ttm.co.at`'s `robots.txt` disallow in a public repository and build `ettu` solely on `api-eu.stupaevents.com/ott/v1/` (Feb 2025 onward) with `ETTU_MAX_CONCURRENT_REQUESTS=5` and an honest `User-Agent`.
   - Use an explicit fail-closed allow/deny name classifier (`classify_ettu_competition`) on published, non-deleted events to select the 7 in-scope senior competition families (`european_individual_championships`, `european_team_championships`, `europe_top_16`, `champions_league_men`, `champions_league_women`, `europe_cup_men`, `europe_cup_women`) and log skipped events for visibility.
2. **Dedicated `ettu` vertical slice (`level_source`):**
   - Migration `034_ingest_ettu.sql` creates `ingest_ettu` (`event_targets`, `category_targets` with stage metadata, `category_matches_raw`, `event_participants_raw`, `ingest_runs`, `ingest_run_cooldowns`, and `category_matches_pending` / `event_participants_pending` using an `event_status = 13` ongoing guard and aligned 3-day grace window).
   - Three CLI collectors (`tt-ettu-discover`, `tt-ettu-matches-collect`, `tt-ettu-participants-collect`) run under `make collect-ettu` and `COLLECT_SOURCES` via the shared `RetryingHttpClient` and `collector.py` engine, rejecting empty overwrites and checking `previous_received_count`.
   - dbt adds `staging_ettu` (`6` tables), `intermediate_ettu` (`4` tables), `marts_ettu` (`5` star tables), and `staging_corrections.ettu_match_score_overrides` (a thin view over `corrections.league_match_score` with `meta.review_ui` auto-discovery).
3. **Player reconciliation and image policy:**
   - Append `'ettu'` as priority `4` in `dbt/macros/player_identity.sql` (`ttbl -> ttbl_damen -> tleague -> ettu`) and plug `int_ettu_players` into `intermediate.int_player_identity`.
   - Split `meta_data.license_id` in `stg_ettu__players` into `ittf_id` (`90000..599999`) and `ettu_license_id` (`600000+`), backfill missing nationalities from `event_participants_raw`, exclude the dummy `Bye` slot (`user_role_id = 17383`), and keep `source_dob = NULL` (no auto-matching on name or name + country).
   - Add `warn_int_player_identity_rejected_direct_wtt_ids` so gender-mismatched direct ITTF IDs (such as `SOARES Caetana`, `ettu:13210` / WTT `200468` listed as `'M'` in WTT) fail safe as `source_only` and surface for review.
   - Keep `head_shot = NULL` in `ettu__dim_players` so Stupa images are never redistributed; WTT-linked players inherit WTT photos in `marts.dim_players`.
4. **Match cleaning, rating eligibility, and unified mart stability:**
   - Derive game winners and `games_won_p1`/`p2` strictly from `participants[].points`, never from Stupa's `sets_won`.
   - Promote completed `IN_PROGRESS` rubbers inside `SCORED` parent ties to `Finished`, and monitor stuck live rubbers with `warn_ettu_dim_matches_live_count`.
   - Mark Golden Matches (`best_of = 1`, `19` rows), 1-game truncated `fixed_3_games` rubbers (`10` rows), and walkovers (`15` rows, including `3` scoreless `SCORED` rubbers mapped to `WO`) as `is_rating_eligible = false`, while keeping game/point totals for the 1-game `fixed_3_games` rubbers in `fct_senior_singles_matches` and `fct_senior_singles_games`. Keep `1-1` `fixed_3_games` draws (`2` rows) as `is_rating_eligible = true` (`result_type = 'draw'`).
   - Keep ETTU-specific fields (`p1_red_cards`, `p2_red_cards`, `last_game_elapsed_seconds`, `has_6pt_decider_rule`, `is_golden_match`, `is_single_game_fixed_3_match`, `latest_club_name`, `latest_european_rank`, `latest_world_rank`, timeouts, yellow cards) in `marts_ettu.*`, and omit `table_number`/`table_name`.
   - Model ETTU club 6-point sudden-death 5th sets (`target = 6, margin = 1, sudden_death_point = 6`) via the data-driven `decider_game_rule = 'first_to_6_sd'` column on `marts.fct_senior_singles_matches` (replacing the earlier `dim_events.event_type` check in `app/lib/points_glicko.py`).

## Consequences

**Positive**

- Adds `12` senior events (`2025-02-20` to `2027-06-30`), `19` categories (`1,094` raw fixtures), `1,144` participant entries, `620` compiled players (`581` linked to WTT: `530` direct `ittf_id` + `51` `manual_override`; `39` `source_only`), `2,765` catalog matches/rubbers (`0` live), `2,086` senior singles matches (`2,042` rating-eligible), and `7,789` senior singles games, bringing unified `marts.fct_senior_singles_matches` to `45,384` rows (`44,619` rating-eligible) with zero WTT/ETTU duplicate matches.
- Plugs cleanly into `intermediate.int_player_identity`, `make review-ui`, `health_report.py`, `summary.py`, `export_app_data.py`, and `vm_tests/api_smoke_test.py` (now 15 checks across 5 sources).
- Preserves unified `marts.*` contracts while keeping rich ETTU card, timeout, ranking, and club metadata available in `marts_ettu.*`.

**Negative & Known Gaps**

- **Coverage starts Feb 2025:** Skipping `ttm.co.at` leaves 2021-2024 European Championships, Europe Top 16, and pre-2025/26 ETTU club seasons absent unless a compliant source becomes available later.
- **No point-by-point or sponsor data:** Stupa does not publish rally-by-rally serve logs (`4_Service_Win_Rate.py` stays WTT/TTBL/T.League) or event equipment sponsors (`ball_sponsor` and `table_sponsor` stay `NULL`).
- **Unmatched club-license players & suspected defaults:** `39` players without a matched ITTF ID (including `SOARES Caetana`'s rejected WTT gender mismatch) and `14` suspected `33-0` / `11-0` defaults remain available in `make review-ui` for ongoing triage.
