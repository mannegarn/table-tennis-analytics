# 0025. British Clubs League Premier Division (`uk`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0019, and ADR 0020.

## Context

The **British Clubs League Premier Division** (Senior Premier and Women's Premier, run by Table Tennis England) is the top national club league in the United Kingdom and Ireland, featuring British, Irish, Scottish, Welsh, and visiting European/international players (Paul Drinkhall, Tom Jarvis, David McBeath, Par Gerell, Daniel Berzosa, Miguel Pantoja, Alex Naumi, Callum Evans, Connor Green, Sophie Earley, Tianer Yu, Hannah Silcock, Mari Baldwin, Jasmin Wong, Ella Pashley).

Live inspection of `https://british.ttleagues.com/` and its public TTLeagues JSON API (`https://ttleagues-f6f7g9gccqd4dyhr.z01.azurefd.net/api`, header `Tenant: british.ttleagues.com`) across 2021-2022 through 2026-2027 surfaced several source-specific details:

1. **Public REST JSON with strict rate limiting (`HTTP 429`):**
   - `robots.txt` is `Allow: /` and all competition, division-match, and match-card routes are public without authentication.
   - Rapid bursts trigger `HTTP 429` after roughly 120 requests per minute, so `UkClient` enforces a shared `asyncio.Lock` minimum request interval (`UK_MIN_REQUEST_INTERVAL_SECONDS=0.6`) with `UK_MAX_CONCURRENT_REQUESTS=2`.
2. **Scope and open-gender Senior Premier Division:**
   - Scope is **Premier Division only** across Senior British Clubs League and Women's British Clubs League from `UK_START_SEASON=2021` onward (18 division buckets across 6 seasons `2021-2022` through `2026-2027`, including Top Half / Bottom Half split stages in 2021/22 to 2023/24).
   - Senior Premier ties have 6 singles + 1 doubles rubber (`best_of = 5`, standard 11-point win-by-2 scoring); Women's Premier ties have 6 singles rubbers.
   - `sets[].players` arrays do not guarantee Home at index 0, so staging joins each player's `entrantId` against the parent tie's `home_entrant_id` and `away_entrant_id` (0 mismatches across 2,453 rubbers).
   - Senior Premier is open-gender: `Sophie Earley` appeared in both Women's Premier and Senior Premier, and `Eva Toth` (Urban TTC coach and former Serbian women's national team player) played 2 rubbers in Senior Premier only on 2021-10-02. Both players are tagged `'F'` so their `29` cross-gender rubbers (`22` M-vs-F singles and `7` asymmetric doubles) in Senior Premier are flagged `is_cross_gender = true`, isolated in `marts_uk.dim_matches`, and excluded from unified `marts.dim_matches` and Men's Glicko-2 ratings.
3. **Team forfeits, individual scratches, and one upstream score error:**
   - Withdrawn-team byes (`home.teamId` or `away.teamId` null) are excluded from `ingest_uk.matches_pending`.
   - `36` rubbers inside team forfeits carry null `userId` placeholder slots; they stay in `marts_uk.dim_matches` and are excluded from `fct_senior_singles_matches`.
   - `21` individual scratches (`scratch` timestamp set) split into `19` pre-match walkovers (`WO`) and `2` mid-match retirements (`RET`), all marked `is_rating_eligible = false`.
   - One upstream score bug (`892922:2`, set `8995147`, 2026-04-12, `Aaron McKibbin` vs `Larry Trumpauskas`) stores `homeScore=1, awayScore=4` with a stray 4th game `(None, 3)` after Away won `0-3` (`6-11, 9-11, 10-12`, matching tie score `Drumchapel 2 - 5 Fusion`); fixed via `corrections.league_match_score`.
4. **English Senior National Championships deferred:**
   - `tabletennisengland.co.uk` sits behind Cloudflare 403 and `tournamentsoftware.com` disallows `/sport/` and `/player/` in `robots.txt`. Naming the source `uk` and event tier `British League Premier` leaves room to add UK national championships under `uk` later if an open archive becomes available.

## Decision

1. **Scope and `uk` vertical slice (`level_source`):**
   - Use source name `uk` across Postgres schemas (`ingest_uk`, `staging_uk`, `intermediate_uk`, `marts_uk`), dbt folders, and `source_system = 'uk'`.
   - Model 1 multi-gender seasonal event per season (`source_event_id = 'premier-' || season`, `event_name = 'British League Premier ' || season`, `event_type = 'National League'`, `event_tier_name = 'British League Premier'`, `country = 'United Kingdom'`, `continent_code = 'europe'`).
   - Migration `040_ingest_uk.sql` creates `ingest_uk` (`division_targets`, `division_matches_raw`, `matches_raw`, `ingest_runs`, `ingest_run_cooldowns`, and raw-only `divisions_pending`, `matches_pending`).
   - Three collectors (`tt-uk-discover`, `tt-uk-divisions-collect`, `tt-uk-matches-collect`) run under `make collect-uk` and `COLLECT_SOURCES`.
2. **Team tie results, cross-gender isolation, and score overrides:**
   - Wire `stg_uk__ties` into `intermediate.int_team_match_results` (`source_system = 'uk'`) so `marts.fct_team_rubber_results` includes British League Premier team outcomes.
   - Keep `is_cross_gender` rubbers (`22` singles + `7` doubles) isolated in `marts_uk.dim_matches` only, excluding them from unified `marts.dim_matches` and `fct_senior_singles_matches` (guarded by `assert_marts_dim_matches_no_uk_cross_gender`). Keep the `36` null-`userId` team-forfeit placeholder rubbers in `dim_matches` (`marts_uk` and `marts`) and exclude them from `fct_senior_singles_matches`.
   - Expose active UK score fixes via `staging_corrections.uk_match_score_overrides` (`match_key = tie_id || ':' || rubber_number`).
3. **Strict manual player identity reconciliation:**
   - TTLeagues exposes stable cross-season player UUIDs (`userId`) and TTE membership numbers, but no nationality, birth date, or ITTF ID.
   - Append `'uk'` at anchor priority `8` in `dbt/macros/player_identity.sql` (`wtt -> ttbl -> ttbl_damen -> tleague -> ettu -> pl_superliga -> mltt -> jtta -> uk`) with zero automatic merging; all WTT and cross-league links are saved explicitly in `corrections.player_identity`.

## Consequences

**Positive**

- Initial live backfill landed `18` Premier divisions across `6` seasons (`2021-2022` to `2026-2027`), `374` finished match cards, `2,453` catalog rubbers in `marts_uk.dim_matches` (`2,244` singles + `209` doubles; `2,424` in unified `marts.dim_matches` after isolating `29` cross-gender rubbers: `22` singles + `7` doubles), `2,186` senior singles matches in `marts_uk.fct_senior_singles_matches` (`2,165` rating-eligible: `1,210` men's + `955` women's; `19` walkovers, `2` retirements; `36` null-player team-forfeit rubbers in `dim_matches` only), `8,233` valid 11-point games, and `210` unique players.
- Verified manual identity triage linked `153` of `210` UK players (`151` to WTT/ITTF IDs and `2` cross-league to ETTU: `Jiaqi Meng -> ettu:15222`, `Shoma Nishihara -> ettu:17778`), leaving `57` clean `source_only` domestic players and `0` UK candidate warnings.
- Plugs cleanly into unified `marts.*`, `make review-ui`, `summary.py`, `health_report.py`, `export_app_data.py`, `vm_tests/api_smoke_test.py` (27 checks across 9 sources), Streamlit pages, and `web/src/stats/leagues.ts` (`UK competitions`).

**Negative & Known Gaps**

- **No nationality or birth date on unlinked players:** The `57` unlinked `source_only` UK players have `country_code = NULL` and `dob = NULL` until matched or enriched in `corrections.player_profile`.
- **Open-gender Senior Premier female list:** Any future female player who competes ONLY in Senior Premier (never Women's Premier) needs her `userId` added to the explicit female check in `stg_uk__players.sql` until TTLeagues exposes player gender directly.
- **No point-by-point logs or tournament sponsors:** TTLeagues publishes per-game scores only (Tier A: Match, Sets, and Points Glicko-2, Upsets, and Win Rates).
