# 0041. English Senior National Championships (`uk`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0019, ADR 0020, and ADR 0025.

## Context

The **English Senior National Championships** (sponsored as the Mark Bates Ltd Senior National Championships, held at David Ross Sports Village in Nottingham) is England's annual flagship singles tournament, featuring Britain's top WTT and British League players (Liam Pitchford, Paul Drinkhall, Tom Jarvis, Sam Walker, David McBeath, Tin-Tin Ho, Tianer Yu, Ella Pashley, Mari Baldwin, Jasmin Wong).

ADR 0025 deferred English Nationals because `tabletennisengland.co.uk` sits behind Cloudflare 403 and `tournamentsoftware.com` disallows `/sport/` and `/player/` in `robots.txt`. Table Tennis England publishes official live results for 2022 through 2026 on the public licensed WTT Azure API Gateway (`https://wttapigateway-new.azure-api.net/licensed-results-api/api/cms`, frontend `https://wtt-event-results.azurewebsites.net`). The 2021 edition was cancelled due to COVID-19.

Live probing and full landing of all five editions (`6002`, `6005`, `6006`, `6012`, `6014`) established seven source-specific facts:

1. **Curated EventIds and required browser headers:**
   - The gateway requires `origin: https://wtt-event-results.azurewebsites.net` and `referer: https://wtt-event-results.azurewebsites.net/`.
   - Event `6002` (2022) is missing from `GetAllEventsOnlyWithEventName`, and the range `6001..6014` contains nine simulation test IDs (`6001`, `6003`, `6004`, `6007..6011`, `6013`). Discovery therefore registers a curated allowlist of verified real editions (`6002` = 2022, `6005` = 2023, `6006` = 2024, `6012` = 2025, `6014` = 2026) in `ingest_uk.nationals_event_targets`.
2. **Duplicate `documentCode` entries in `GetOfficialResult`:**
   - `/GetOfficialResult?EventId={eventId}&DocumentCode=TTE` lists published match codes across all disciplines (senior singles, U21, Para, doubles) with null `messagePayload` and `match_card`.
   - Upstream emits duplicate `documentCode` rows with increasing `id` values (`10` duplicates in `6005`, `10` in `6006`, `1` in `6014`: `1,162` list rows reduce to `1,137` unique match cards). `ingest_uk.nationals_match_cards_pending` deduplicates by `(event_id, document_code)` keeping the highest `official_result_id`.
3. **Full Tier A match cards with WTT-like quirks:**
   - `/GetMatchCardDetails/{eventId}/{documentCode}` returns full per-game scores (`resultsGameScores`), `matchConfig.bestOfXGames`, `resultStatus` (`100%` `'OFFICIAL'` across all `1,137` landed cards), `matchDateTime.startDateUTC`, `subEventName`, `subEventDescription`, and `venueName` (`David Ross Sports Village` on all `1,137` cards).
   - Upstream preserves spelling typos `competitiors`, `competitiorId`, `competitiorName`, and `competitiorOrg`.
   - `competitiorOrg` carries English county codes (`MDX`, `NTT`, `LIN`), not IOC countries, so staging leaves `country_code = NULL` for unlinked Nationals players rather than mislabeling county abbreviations.
   - `matchDateTime.startDateUTC` uses `MM/DD/YYYY HH24:MI:SS` instead of ISO-8601.
   - Walkovers (`21` senior singles cards across 2023, 2024, and 2026) label `overallScores` as `'3-0 WO'` / `'0-3 WO'` while `resultOverallScores` stays `'3-0'` / `'0-3'` and `resultsGameScores` holds fabricated `'11-0,11-0,11-0,0-0,0-0'` (or `'0-11,...'`).
   - One upstream frozen-score bug appears on `6012` (2025) `TTEMSINGLES-----------GP01000100----------` (`KWAN Bryan` vs `SHI Victor Guang`): `overallScores = '3-2'` and `gameScores = '9-11,11-7,9-11,11-9,11-5'`, while `resultsGameScores` froze at `'8-8,11-7,9-11,11-9,11-5'`.
4. **Format evolution and 2026 Friday Qualifying Groups:**
   - In `2022` to `2025`, senior singles featured `8` main-stage groups (`GP01..GP08`, Bo5, `24` matches per gender) leading into a `16`-player knockout (`R16-F`, Bo7, `15` matches per gender): `39` Men's and `39` Women's singles per year (`312` total).
   - In `2026` (`6014`), the tournament expanded to open Friday Qualifying Groups (`GP01..GP24` Men `301` matches, `GP01..GP06` Women `75` matches; `376` Bo5 matches) feeding into a `32`-player main draw (`R32` Bo5 + `R16-F` Bo7; `62` matches total) where the top `8` seeds enter directly in `R32`.
   - Across `2026` `GP*` qualifying, `105` players appeared only in qualifying groups, with only `8/105` (`7.6%`) in British League and `2/105` (`1.9%`) linked to WTT via British League (`97` unlinked domestic entrants). By contrast, `2026` `R32-F` has `22/32` (`68.8%`) Men and `18/32` (`56.3%`) Women in British League and `56/64` entrants from 2022-2025 Nationals.
5. **Deterministic intra-UK player linking via `tte_membership_no`:**
   - `competitiorId` on senior singles cards is the player's Table Tennis England membership number (`100%` numeric across all senior singles cards).
   - Existing `staging_uk.stg_uk__players` (British League Premier) already stores `tte_membership_no`. After stripping leading zeros (such as `'0200336'` -> `'200336'` on 2024 Ella Pashley), `78/78` matching membership numbers link cleanly to British League Premier players with `0` collisions, `0` gender mismatches, and `0` name mismatches.
   - Nationals players who never played in British League Premier (including Sam Walker `tte:2301`, Liam Pitchford `tte:2093`, and Tin-Tin Ho `tte:258`) have no `tte_membership_no` match in `stg_uk__players` and no birth date or ITTF ID in the API, so they stay cleanly in a disjoint `tte:<competitiorId>` namespace as `source_only` for manual Review UI linking per ADR 0019.

## Decision

1. **Extend the existing `uk` vertical slice (`level_source`, ADR 0025):**
   - Keep `source_system = 'uk'` across `ingest_uk`, `staging_uk`, `intermediate_uk`, and `marts_uk` (mirroring `sweden` in ADR 0027) instead of creating a second UK schema.
   - Migration `061_ingest_uk_nationals.sql` adds `nationals_event_targets`, `nationals_events_raw`, `nationals_official_results_raw`, `nationals_match_cards_raw`, and raw-only pending views (`nationals_events_pending`, `nationals_official_results_pending`, `nationals_match_cards_pending`) joining `ingest_uk.ingest_run_cooldowns`.
   - Add four async collectors (`tt-uk-nationals-discover`, `tt-uk-nationals-events-collect`, `tt-uk-nationals-results-collect`, `tt-uk-nationals-matches-collect`) wired under `make uk-nationals-*` and `make collect-uk`, enforcing an HTTPS-443 host/path allowlist (`https://wttapigateway-new.azure-api.net/licensed-results-api/api/cms`), empty-overwrite guards, and `UK_NATIONALS_MAX_CONCURRENT_REQUESTS=5` (`0.05s` pacing). All raw disciplines (senior singles, U21, Para, doubles, qualifying) stay intact in `ingest_uk.nationals_match_cards_raw`.
2. **Staging, event separation, Tier A game scores, and 2026 qualifying mart exclusion:**
   - Add `staging_uk.stg_uk__nationals_cards` and extend `stg_uk__rubbers`, `stg_uk__games`, `stg_uk__players`, `int_uk_player_id_map`, `int_uk_players`, `int_uk_senior_singles`, `int_uk_senior_singles_games`, and `marts_uk.*`, guarded by two new singular tests (`assert_stg_uk_players_no_mixed_gender`, `assert_stg_uk_games_reconcile_rubbers`).
   - Emit one event per edition in `uk__dim_events`: `source_event_id = 'nationals-' || event_year`, `event_name = 'English Senior National Championships ' || event_year`, `event_type = 'National Championships'`, `event_tier_name = 'English Senior National Championships'`, `country = 'England'`, `city = 'Nottingham'` (mapped from `David Ross Sports Village`), `continent_code = 'europe'`.
   - Keep `is_team_rubber = false` and `tie_id = NULL` on Nationals matches so `stg_uk__ties` and `intermediate.int_team_match_results` stay British League Premier team ties only.
   - Parse per-game scores strictly from `resultsGameScores` across both Bo5 (`1..5`) and Bo7 (`1..7`) formats, flowing into Match, Sets, and Points Glicko-2. Fix the single upstream frozen-score row (`6012` `TTEMSINGLES-----------GP01000100----------`) via `corrections.league_match_score` (`correction_id = 321`, `match_key = 'tte:6012:TTEMSINGLES-----------GP01000100----------'`, `overall_scores = '3-2'`, `results_game_scores = '9-11,11-7,9-11,11-9,11-5'`, `result_code = 'PLAYED'`).
   - Classify `GP##` rounds as `QUAL` (`round_stage = 'qualifying'`) whenever an `(event_id, gender_category)` edition also has `R32-`/`R64-`/`R128` main draw rounds, and exclude `qualifying` from unified `marts.*` and Review UI triage via `vars.excluded_mart_round_stages.uk: [qualifying]` and `is_mart_excluded` (wired into `uk` models, `intermediate.int_player_identity`, and `marts/core/`; see `docs/mart-exclusions.md`).
3. **Strict `tte_membership_no` identity linking and UI/summary updates:**
   - Link Nationals players automatically to British League Premier `userId` rows in `int_uk_player_id_map` (`resolution_method = 'tte_membership_no'`) ONLY on exact normalized `tte_membership_no` match with verified gender consistency; never auto-merge on name or name + country. Keep unmatched Nationals players in `tte:<competitiorId>` as `source_only` for manual `make review-ui` triage.
   - Update `web/src/stats/leagues.ts` (`UK competitions` description), `src/tt_stats/summary.py` (`UK Competitions Ingestion Coverage` / `Run History`), and Streamlit copy (`app/lib/theme.py`, `app/pages/`) to cover both British League Premier and English Senior National Championships (main draw).

## Consequences

**Positive**

- All `5` curated editions (`2022` to `2026`) landed in `ingest_uk` with `0` failures (`1,137` unique match cards across `1,162` official result rows: `750` senior singles, `114` U21, `62` Para, `211` doubles), leaving British League Premier (`18` divisions, `374` match cards, `2,186` singles / `2,165` rated, `8,233` games, `374` team ties) intact with `0` regressions.
- Verified Nationals counts per year (`marts_uk` vs unified `marts`):
  - `2022` (`6002`, Mar 25-27): `78` singles (`78` rated: `39` M, `39` W; `0` WO), `319` games.
  - `2023` (`6005`, Mar 24-26): `78` singles (`72` rated: `37` M, `35` W; `6` WO), `307` games.
  - `2024` (`6006`, Mar 22-24): `78` singles (`76` rated: `37` M, `39` W; `2` WO), `336` games.
  - `2025` (`6012`, Mar 21-23): `78` singles (`78` rated: `39` M, `39` W; `0` WO), `329` games (includes `correction_id = 321`).
  - `2026` (`6014`, Mar 20-22): `438` singles (`425` rated, `13` WO, `1,538` games) in `marts_uk.*` -> `62` active (`61` rated: `30` M, `31` W; `1` WO, `265` games) in unified `marts.*` + `376` excluded qualifying (`364` rated, `12` WO, `1,273` games).
  - **Nationals totals**: `750` singles (`729` rated, `21` WO), `2,829` games in `marts_uk.*`; `374` active singles (`365` rated: `182` M, `183` W; `9` WO), `1,556` active games, and all `10` Men's/Women's singles Finals (`2022-2026`) in unified `marts.*`.
- Combined `source_system = 'uk'` totals: `3,203` `dim_matches`, `2,936` singles (`2,894` rated), `11,062` games, `365` canonical players (`268` active + `97` excluded-only) in `marts_uk.*`; `2,798` `dim_matches`, `2,560` singles (`2,530` rated), `9,789` games, `268` active players (`151` WTT `manual_override`, `2` ETTU `manual_cross_league`, `115` `source_only` = `57` British League + `58` active Nationals `tte:*`) in unified `marts.*`.
- Exact `tte_membership_no` matching linked `78/78` shared British League players automatically (`58` already WTT-linked, including Tom Jarvis, Paul Drinkhall, David McBeath, and Tianer Yu) with `0` collisions and `0` gender/name mismatches.
- Full `make refresh-all` (`dbt-build` `PASS=6227 WARN=10 ERROR=0`, Glicko-2 `run_id = 60`) updated the unified warehouse to `93,578` senior singles (`91,693` rated: `50,147` Men, `41,546` Women; `91,679` Sets Glicko-2; `87,241` Points Glicko-2), `340,284` games, `3,229` events (`509` rated), and `15,427` players (`6,545` rated across `197` associations: `3,673` Men, `2,872` Women).
- Reuses existing `uk` schemas, unified `marts.*` contracts, `app/export_web_data.py` (`"England": "gb-eng"` already in `HOST_ISO2`), Glicko-2 pipelines, and `UK competitions` grouping in the web demo (British League Premier counted as seasons, English Senior National Championships counted as events with singles titles and podiums).

**Negative & Known Gaps**

- **Manual curation for 2027+ editions:** Because `GetAllEventsOnlyWithEventName` omits historical editions and mixes SIM IDs, each future year's verified `EventId` must be added to `KNOWN_UK_NATIONALS_EVENTS` in `src/tt_stats/uk/nationals_land.py`.
- **Manual WTT linking for non-British-League players:** The `58` active Nationals players who have not played in British League Premier (`36` Women, `22` Men, including Sam Walker `tte:2301`, Liam Pitchford `tte:2093`, and Tin-Tin Ho `tte:258`) lack DOB and ITTF ID upstream and stay `source_only` under `tte:<competitiorId>` until linked in `make review-ui` (`23` already surfaced in `warn_int_player_identity_unmatched_candidates`).
- **Venue-to-city mapping and unseen round tokens:** `city` maps `'David Ross Sports Village'` -> `'Nottingham'` (returning `NULL` if a future edition changes venue), and any unseen future round token would need a row in `dbt/seeds/round_codes.csv`.
- **No rally commentary or equipment sponsors:** The licensed results API publishes per-game scores only (Tier A: Match, Sets, and Points Glicko-2).
