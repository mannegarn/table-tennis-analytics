# 0026. Chinese domestic competitions (`china`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, and ADR 0019.

## Context

Chinese domestic senior competitions are the highest-strength national tournaments in table tennis, featuring the full Chinese National Team alongside provincial and Super League specialists across three flagship senior events from 2021 onward:

1. **National Games of China (`全运会`, Adult Group / `成年组`):** Quadrennial championship (14th in 2021, 15th in Nov 2025 Macau; U18 and mass/amateur divisions excluded).
2. **All-China Table Tennis Championships (`全国乒乓球锦标赛` / `全锦赛`):** Annual championship skipped in National Games years (2022, 2023, 2024, 2026).
3. **Chinese Table Tennis Super League (`乒超联赛` / `CTTSL`):** Annual club league (2021 to 2026; switched in 2026 to a 15-game, first-to-8-games `fixed_3_games` format similar to the ITTF Mixed Team World Cup).

Unlike European or Japanese leagues, no single public CTTA API publishes structured results for all three competitions. Live probing of Chinese and international sources confirmed four clean, open websites across two waves:
- **Wave 1:** `zh.wikipedia.org` MediaWiki Parse API for the 15th National Games M&W Adult Singles brackets, and `tabletennis.media` WordPress HTML pages for Men's CTTSL 2021 to 2026, 2026 All-China Men's Singles, and linked player bio profiles with exact birth dates, heights, handedness/grip, IOC nationality, and Simplified Chinese names.
- **Wave 2 (Women's CTTSL 2023 to 2026):** `takkyu-topic.com` (complete 2023 and 2024 Women's CTTSL seasons with per-game point scores on most rubbers; cross-referenced at `99-100%` winner accuracy on 2023-2024 Men's CTTSL and `14/14` exact matches against `wangmanyu.top`) and `xaviru.com` (complete 2025 Women's CTTSL and 2026 Women's CTTSL regular season plus Finals template; cross-referenced at `212/212` (`100%`) on 2025 Men's CTTSL and `142/143` (`100%` winner and score on matched rubbers) on 2026 Men's CTTSL).

Events span two data tiers:
- **Tier A (per-game point scores):** 15th National Games M&W Singles (`best_of_7`), 2025 Men's CTTSL (`best_of_5`, including Finals icon blocks), 2023 to 2024 Women's CTTSL (`best_of_5`, where `takkyu-topic.com` publishes per-game scores on `77` of `99` singles rubbers), and 2026 All-China Men's Singles R16 to Final (`best_of_7`).
- **Tier B (overall game-count scores only):** 2021 to 2024 Men's CTTSL (`best_of_5`), 2025 Women's CTTSL (`best_of_5`), 2026 Men's and Women's CTTSL (`fixed_3_games`), 2023 to 2024 Women's CTTSL rubbers lacking game lines, and 2026 All-China Men's Singles R32 (`best_of_5`).

## Decision

1. **Single `china` vertical slice (`level_source`) with an anti-corruption layer:**
   - Use one source name `china` across Postgres schemas (`ingest_china`, `staging_china`, `intermediate_china`, `marts_china`), dbt folders, and `source_system = 'china'` instead of splitting into separate slices per competition or per upstream website.
   - Normalize each upstream website in `src/tt_stats/china/` (`parse_zhwiki.py`, `parse_ttmedia.py`, `parse_ttmedia_player.py`, `parse_jp_names.py`, `parse_takkyu_topic.py`, `parse_xaviru.py`) into one stable JSONB contract stored in `ingest_china.events_raw` (tagged with `upstream_source`) and `ingest_china.players_raw`, so each new upstream source plugs in without dbt or mart rewrites.
   - Migration `041_ingest_china.sql` creates `ingest_china` (`event_targets`, `events_raw`, `players_raw`, `ingest_runs`, `ingest_run_cooldowns`, and raw-only `events_pending` and `players_pending`). Migration `043_ingest_china_jp_sources.sql` extends the `upstream_source` CHECK constraints on `event_targets` and `events_raw` to admit `'takkyu_topic'` and `'xaviru'` (endpoint names `china_takkyu_topic` and `china_xaviru` derive automatically in `events_pending`).
   - Three collectors (`tt-china-discover`, `tt-china-events-collect`, `tt-china-players-collect`) run under `make collect-china` and `COLLECT_SOURCES` at `CHINA_MAX_CONCURRENT_REQUESTS=3` with a descriptive `User-Agent` required by MediaWiki, `https`-only host guards, and empty-overwrite protection.
   - `parse_jp_names.py` applies NFKC normalization and Japanese Shinjitai/Traditional-to-Simplified Chinese character folding (plus flag-emoji IOC extraction on `xaviru.com`) so Japanese kanji spellings align cleanly with Simplified Chinese names during Review UI triage without auto-merging.
   - Store per-round `stage_dates` on `ingest_china.event_targets` so multi-month CTTSL seasons and bracket rounds preserve chronological order and 30-day Glicko-2 RD decay.
2. **Tier A and Tier B support plus 2026 CTTSL `fixed_3_games` rules:**
   - Include both Tier A and Tier B matches in `marts_china.fct_senior_singles_matches` and unified `marts.fct_senior_singles_matches`. Tier B rows keep `points_won_p1 = NULL`, `points_won_p2 = NULL`, and emit 0 rows in `fct_senior_singles_games`, so they enter Match Glicko-2 and Sets Glicko-2 while staying cleanly out of Points Glicko-2.
   - Name the match staging table `stg_china__rubbers` so shared `match_score_overrides_valid`, `corrections.league_match_score` (`source_system = 'china'`), and `make review-ui` work without China-specific special cases.
   - Map CTTSL regular-season `RR` rounds to `round_code = 'LEAGUE'` (`round_stage = 'league'`, `round_order = least(10 + round_number, 39)`) so China matches other domestic leagues while keeping double-header days ordered across up to 29 regular-season rounds.
   - Support 2026 CTTSL `fixed_3_games` rubbers matching ETTU and MLTT conventions: 2-game (`2-0`, `0-2`, `1-1` `DRAW`) and 3-game (`3-0`, `2-1`, `1-2`, `0-3`) rubbers are rating-eligible; 1-game tie-clinching rubbers (`1-0`, `0-1`) set `is_single_game_fixed_3_match = true` and `is_rating_eligible = false`.
   - Wire CTTSL team ties (`stg_china__ties`) into `intermediate.int_team_match_results` (supporting both 2021 to 2025 best-of-5 ties and 2026 first-to-8-games ties) while standalone National Games and All-China singles stay `is_team_rubber = false`.
3. **Player identity safety (`exact_name_country_dob` + manual Chinese triage):**
   - Key raw players by upstream namespace (`ttm:<slug>`, `ttm_name:<event_key>:<M|F>:<slug>`, `zhw:<event_key>:<M|F>:<simplified_name>`, `tkt:<event_key>:<M|F>:<simplified_name>`, `xvr:<event_key>:<M|F>:<simplified_name>`), with zero automatic merging by name alone or name + country.
   - Append `'china'` at anchor priority `9` in `dbt/macros/player_identity.sql` (`wtt -> ttbl -> ttbl_damen -> tleague -> ettu -> pl_superliga -> mltt -> jtta -> uk -> china`).
   - Pass `source_match_name = p.name_en` (`NULL` for Chinese-only `zh.wikipedia.org`, `takkyu-topic.com`, and `xaviru.com` players) and IOC `country_code` directly into `intermediate.int_player_identity`, allowing `tabletennis.media` profiles with exact DOB + IOC country to match WTT automatically via `exact_name_country_dob`, while Chinese-only and unlinked rows stay `source_only` until triaged in `make review-ui` (aided by `extra_exact_name_column: name_zh` in `warn_int_china_players_possible_duplicates`).
   - Keep `head_shot = NULL` on `china__dim_players` (never hotlink third-party images) and coalesce `height_cm` into unified `marts.dim_players`.

## Consequences

**Positive**

- Captures Chinese domestic senior matches across National Games, All-China Championships, and CTTSL under one clean vertical slice (`ingest_china` through `marts_china`) with zero changes to unified mart schemas or Glicko-2 Python code.
- Enriches `tabletennis.media` players with exact birth dates (for safe automatic WTT matching), heights, playing hands/grips, and Simplified Chinese names (for cross-source duplicate discovery against `zh.wikipedia.org`).
- Establishes a verified Wave 1 + Wave 2 baseline in Postgres against which any future community archives or official PDFs (for 2021 to 2022 Women's CTTSL, 2022 to 2024 All-China, and 14th National Games) can be cross-referenced for accuracy before onboarding.

**Negative & Known Gaps**

- **Remaining edition gaps:** Wave 1 and Wave 2 cover 15th National Games M&W Singles (2025), Men's CTTSL (2021 to 2026), Women's CTTSL (2023 to 2026), and 2026 All-China Men's Singles (`12` events total; see [docs/china-data-coverage.md](../china-data-coverage.md) for the full event, gap, source, and overlap tables). Re-running `make collect-china` after the 2026 CTTSL Finals (Dec 25 to 27, 2026) completes both the Men's and Women's 2026 seasons automatically.
- **Uncollected editions and single-player fan archives (deferred for fairness):** Live probing confirmed no open, non-blocked full-tournament website exists for 2021 to 2022 Women's CTTSL, 2022 to 2024 All-China, 2026 All-China Women, or 14th National Games (2021): `aiscore.com` (Cloudflare 403), `sofascore.com` (403), `flashscore.com` (`robots.txt` disallows `/`), `baike.baidu.com` (403 + CAPTCHA), `ctta.cn` (connection reset), and `kaiqiu.cc` (invalid SSL) are unusable; `zh.wikipedia.org` has no bracket articles for those events (and team sections list tie totals only). Cross-referencing the two best open single-player fan archives against live `marts_china`, `marts_wtt`, `marts_ttbl`, and `marts_ettu` (`2021-2026`) confirmed very high accuracy and zero loss cherry-picking:
  - **`www.f-zd.com/api/matches`** (Fan Zhendong, public JSON API, `Allow: /`): `208/209` (`99.5%`) recall (`48/48` China), `208/208` (`100.0%`) winner accuracy, `207/208` (`99.5%`) overall score, `177/178` (`99.4%`) exact per-game scores (`18/18` China); holds `45` new official domestic matches plus game scores for `~30` Tier B `2021-2024` CTTSL matches (dominates `fzd-fans.com`, which was `98.2%` exact games).
  - **`wangmanyu.top/matches`** (Wang Manyu, allowed SSR HTML only): `230/232` (`99.1%`) recall (`0/34` WTT losses dropped), `230/230` (`100.0%`) winner accuracy, `227/230` (`98.7%`) overall score, `216/230` (`93.9%`) exact per-game scores; holds uncollected official domestic women's matches (2021 National Games, All-China, and 2025 National Games Team) and independently validated `takkyu-topic.com` (`14/14` exact matches) and `xaviru.com` (`7/7` exact matches) on Women's CTTSL.
  - **Fairness decision:** Both single-player fan archives are deferred for now rather than ingested as partial draws, because adding only 1 player's matches from uncollected tournaments introduces opponent selection asymmetry in Glicko-2 and leaves Event Explorer draws incomplete. If a future decision explicitly opts in, `f-zd.com` could safely backfill Tier B game scores or both sites could be added with an explicit partial-tournament caveat.
- **Manual triage required for Chinese-only and unlinked players:** Players without a linked `tabletennis.media` profile lack DOB and start as `source_only` until linked in `corrections.player_identity` via `make review-ui`. Live triage across Wave 1 (`137` fixes) and Wave 2 (`122` fixes) saved `259` tracked China corrections (`11` score overrides including 2 Wave 2 `takkyu-topic.com` typo fixes, `1` doubles score dismissal, `136` intra-China merges, `110` WTT links, and `1` dual block on `ttm:wang-yang` where `tabletennis.media` mislinked domestic CHN `王阳` to Slovak chopper `Yang WANG`). Across all `12` events (`1,077` senior singles, `1,053` rated, `371` Tier A, `706` Tier B, `1,519` games, `363` CTTSL ties), `161/180` (`89.4%`) players link to WTT (`70/75` women, `93.3%`) and `1,077/1,077` (`100%`) matches connect to the WTT rating pools.
- **No point-by-point logs or tournament sponsors:** Tier A events enter Match, Sets, and Points Glicko-2, while Tier B events enter Match and Sets Glicko-2 only (`4_Service_Win_Rate.py` and `7_Table_Types.py` remain unaffected).
