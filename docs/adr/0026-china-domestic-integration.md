# 0026. Chinese domestic competitions (`china`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, and ADR 0019.

## Context

Chinese domestic senior competitions are the highest-strength national tournaments in table tennis, featuring the full Chinese National Team alongside provincial and Super League specialists across three flagship senior events from 2021 onward:

1. **National Games of China (`全运会`, Adult Group / `成年组`):** Quadrennial championship (14th in 2021, 15th in Nov 2025 Macau; U18 and mass/amateur divisions excluded).
2. **All-China Table Tennis Championships (`全国乒乓球锦标赛` / `全锦赛`):** Annual championship skipped in National Games years (2022, 2023, 2024, 2026).
3. **Chinese Table Tennis Super League (`乒超联赛` / `CTTSL`):** Annual club league (2021 to 2026; switched in 2026 to a 15-game, first-to-8-games `fixed_3_games` format similar to the ITTF Mixed Team World Cup).

Unlike European or Japanese leagues, no single public CTTA API publishes structured results for all three competitions. Live probing of Chinese and international sources confirmed two clean, open Wave 1 websites (`zh.wikipedia.org` MediaWiki Parse API for the 15th National Games M&W Adult Singles brackets, and `tabletennis.media` WordPress HTML pages for Men's CTTSL 2021 to 2026, 2026 All-China Men's Singles, and linked player bio profiles with exact birth dates, heights, handedness/grip, IOC nationality, and Simplified Chinese names).

Wave 1 events span two data tiers:
- **Tier A (per-game point scores):** 15th National Games M&W Singles (`best_of_7`), 2025 Men's CTTSL (`best_of_5`, including Finals icon blocks), and 2026 All-China Men's Singles R16 to Final (`best_of_7`).
- **Tier B (overall game-count scores only):** 2021 to 2024 Men's CTTSL (`best_of_5`), 2026 Men's CTTSL (`fixed_3_games`), and 2026 All-China Men's Singles R32 (`best_of_5`).

## Decision

1. **Single `china` vertical slice (`level_source`) with an anti-corruption layer:**
   - Use one source name `china` across Postgres schemas (`ingest_china`, `staging_china`, `intermediate_china`, `marts_china`), dbt folders, and `source_system = 'china'` instead of splitting into separate slices per competition or per upstream website.
   - Normalize each upstream website in `src/tt_stats/china/` (`parse_zhwiki.py`, `parse_ttmedia.py`, `parse_ttmedia_player.py`) into one stable JSONB contract stored in `ingest_china.events_raw` (tagged with `upstream_source`) and `ingest_china.players_raw`, so future Wave 2 sources (verified community archives or official PDFs) plug in without schema or dbt rewrites.
   - Migration `041_ingest_china.sql` creates `ingest_china` (`event_targets`, `events_raw`, `players_raw`, `ingest_runs`, `ingest_run_cooldowns`, and raw-only `events_pending` and `players_pending`).
   - Three collectors (`tt-china-discover`, `tt-china-events-collect`, `tt-china-players-collect`) run under `make collect-china` and `COLLECT_SOURCES` at `CHINA_MAX_CONCURRENT_REQUESTS=3` with a descriptive `User-Agent` required by MediaWiki, `https`-only host guards, and empty-overwrite protection.
   - Store per-round `stage_dates` on `ingest_china.event_targets` so multi-month CTTSL seasons and bracket rounds preserve chronological order and 30-day Glicko-2 RD decay.
2. **Tier A and Tier B support plus 2026 CTTSL `fixed_3_games` rules:**
   - Include both Tier A and Tier B matches in `marts_china.fct_senior_singles_matches` and unified `marts.fct_senior_singles_matches`. Tier B rows keep `points_won_p1 = NULL`, `points_won_p2 = NULL`, and emit 0 rows in `fct_senior_singles_games`, so they enter Match Glicko-2 and Sets Glicko-2 while staying cleanly out of Points Glicko-2.
   - Name the match staging table `stg_china__rubbers` so shared `match_score_overrides_valid`, `corrections.league_match_score` (`source_system = 'china'`), and `make review-ui` work without China-specific special cases.
   - Map CTTSL regular-season `RR` rounds to `round_code = 'LEAGUE'` (`round_stage = 'league'`, `round_order = least(10 + round_number, 39)`) so China matches other domestic leagues while keeping double-header days ordered across up to 29 regular-season rounds.
   - Support 2026 CTTSL `fixed_3_games` rubbers matching ETTU and MLTT conventions: 2-game (`2-0`, `0-2`, `1-1` `DRAW`) and 3-game (`3-0`, `2-1`, `1-2`, `0-3`) rubbers are rating-eligible; 1-game tie-clinching rubbers (`1-0`, `0-1`) set `is_single_game_fixed_3_match = true` and `is_rating_eligible = false`.
   - Wire CTTSL team ties (`stg_china__ties`) into `intermediate.int_team_match_results` (supporting both 2021 to 2025 best-of-5 ties and 2026 first-to-8-games ties) while standalone National Games and All-China singles stay `is_team_rubber = false`.
3. **Player identity safety (`exact_name_country_dob` + manual Chinese triage):**
   - Key raw players by upstream namespace (`ttm:<slug>`, `ttm_name:<event_key>:<M|F>:<slug>`, `zhw:<event_key>:<M|F>:<simplified_name>`), with zero automatic merging by name alone or name + country.
   - Append `'china'` at anchor priority `9` in `dbt/macros/player_identity.sql` (`wtt -> ttbl -> ttbl_damen -> tleague -> ettu -> pl_superliga -> mltt -> jtta -> uk -> china`).
   - Pass `source_match_name = p.name_en` (`NULL` for Chinese-only `zh.wikipedia.org` players) and IOC `country_code` directly into `intermediate.int_player_identity`, allowing `tabletennis.media` profiles with exact DOB + IOC country to match WTT automatically via `exact_name_country_dob`, while Chinese-only and unlinked rows stay `source_only` until triaged in `make review-ui` (aided by `extra_exact_name_column: name_zh` in `warn_int_china_players_possible_duplicates`).
   - Keep `head_shot = NULL` on `china__dim_players` (never hotlink third-party images) and coalesce `height_cm` into unified `marts.dim_players`.

## Consequences

**Positive**

- Captures Chinese domestic senior matches across National Games, All-China Championships, and CTTSL under one clean vertical slice (`ingest_china` through `marts_china`) with zero changes to unified mart schemas or Glicko-2 Python code.
- Enriches `tabletennis.media` players with exact birth dates (for safe automatic WTT matching), heights, playing hands/grips, and Simplified Chinese names (for cross-source duplicate discovery against `zh.wikipedia.org`).
- Establishes a verified Wave 1 baseline in Postgres against which Wave 2 community archives (for Women's CTTSL, 2022 to 2024 All-China, and 14th National Games) can be cross-referenced for accuracy before onboarding.

**Negative & Known Gaps**

- **Wave 1 gender and edition gaps:** Open Wave 1 sources cover both Men's and Women's Singles at the 15th National Games (2025), but `tabletennis.media` covers Men's CTTSL (2021 to 2026) and 2026 All-China Men's Singles only. Women's CTTSL, 2022 to 2024 All-China, 2026 All-China Women/Team, and 14th National Games (2021) depend on Wave 2 archive verification.
- **Manual triage required for `zh.wikipedia.org` and unlinked players:** Players without a linked `tabletennis.media` profile lack DOB and start as `source_only` until linked in `corrections.player_identity` via `make review-ui`.
- **No point-by-point logs or tournament sponsors:** Tier A events enter Match, Sets, and Points Glicko-2, while Tier B events enter Match and Sets Glicko-2 only (`4_Service_Win_Rate.py` and `7_Table_Types.py` remain unaffected).
