# 0027. Swedish competitions (`sweden`: Pingisligan & Bordtennis-SM) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0019, and ADR 0020.

## Context

Sweden is one of Europe's deepest table tennis nations, home to world-class national team stars (Truls Möregårdh, Anton Källberg, Mattias Karlsson/Falck, Kristian Karlsson, Jon Persson, Linda Bergström, Christina Källberg) and an active international import pool across two flagship senior domestic competitions from 2021 onward:

1. **Pingisligan by STIGA (Herrar & Damer, `2021-2022` through `2026-2027`+):** Sweden's top club league, including regular season (`Grundserien`), playoffs (`Slutspel`), and the `2025-2026`+ Women's split phases (`Mästerskapsserien` and `Allsvenskan`).
2. **Bordtennis-SM (`2025`, `2026`+ senior `Herrar Singel` and `Damer Singel`):** The annual Swedish National Championships.

Live probing of Swedish table tennis websites confirmed two clean, open upstream sources:
- **`https://www.ttstat.se`** (SBTF's Blazor Server-rendered statistics archive, `robots.txt` allows): exposes complete season schedules, team ties, rubber-by-rubber per-game `11-x` point scores, and player bio pages (including exact birth dates, IOC nationalities, and first clubs where recorded) for Pingisligan Herrar and Damer from `2021-2022` onward.
- **`https://api-eu.stupaevents.com/ott/v1/` with `Tenant: sbtf`** (SBTF's official Stupa OTT public REST JSON API, same engine as ETTU in ADR 0021): exposes senior `Herrar Singel` and `Damer Singel` draws, per-game scores, and participant license lists for Bordtennis-SM `2025` and `2026`+.

`resultat.ondata.se` (legacy static HTML lacking stable player IDs), `pingisligan.se` (news/marketing wrapper), and `profixio.com` (redirect/JS portal) were skipped in favor of the two direct sources above.

## Decision

1. **Single `sweden` vertical slice (`level_source`) across both Swedish competitions:**
   - Use one source name `sweden` across Postgres schemas (`ingest_sweden`, `staging_sweden`, `intermediate_sweden`, `marts_sweden`), dbt folders, and `source_system = 'sweden'` instead of splitting Pingisligan and Bordtennis-SM into separate slices.
   - Migration `042_ingest_sweden.sql` creates `ingest_sweden` (`ttstat_season_targets`, `ttstat_schedules_raw`, `ttstat_matches_raw`, `ttstat_players_raw`, `sbtf_event_targets`, `sbtf_category_targets`, `sbtf_category_matches_raw`, `sbtf_event_participants_raw`, `ingest_runs`, `ingest_run_cooldowns`, and raw-only `*_pending` views).
   - Six collectors (`tt-sweden-discover`, `tt-sweden-schedule-collect`, `tt-sweden-matches-collect`, `tt-sweden-players-collect`, `tt-sweden-sm-matches-collect`, `tt-sweden-sm-participants-collect`) run under `make collect-sweden` and `COLLECT_SOURCES` at `SWEDEN_MAX_CONCURRENT_REQUESTS=1` (`0.2s` polite pacing), with `https`-only host guards, empty-overwrite protection, and no HTML parsing with BeautifulSoup (standard-library `html.parser` in `src/tt_stats/sweden/parse_ttstat.py`).
   - Group events cleanly by competition and season/edition:
     - Pingisligan: `source_event_id = 'pingisligan-' || season`, `event_name = 'Pingisligan ' || season`, `event_type = 'National League'`, `event_tier_name = 'Pingisligan'`.
     - Bordtennis-SM: `source_event_id = 'sm-' || event_year`, `event_name = 'Bordtennis-SM ' || event_year`, `event_type = 'National Championships'`, `event_tier_name = 'Swedish Championships'`.
2. **Upstream structural quirks handled in ingestion and dbt staging:**
   - **Team-level walkovers on `ttstat.se`:** Ties recorded as `0-0 (w.o.)` have no rubber table on `ttstat.se` and are classified as `tie_state = 'Walkover'` so `ttstat_matches_pending` skips them cleanly while `schedule.py` counts `finished + walkover` ties against standings totals.
   - **Individual `w.o.` rubbers on `ttstat.se`:** Five Pingisligan singles rubbers record `overall_score_raw = 'w.o.'` with no game scores; `stg_sweden__rubbers.sql` derives `winner_side` deterministically from the 1-point increment in `running_tie_score`.
   - **Unknown-player (`Okänd`) rubbers:** Four Pingisligan rubbers (`3` singles, `1` doubles) have `Okänd` with no `ttstat` player ID; they remain in `marts_sweden.dim_matches` and are excluded from `int_sweden_senior_singles` without minting synthetic player IDs.
   - **Deciding doubles and Bordtennis-SM round formats:** Pingisligan singles rubbers are standard `best_of = 5` (`decider_game_rule = 'standard'`); deciding doubles rubbers play `best_of = 3`. On SBTF Stupa Bordtennis-SM, `group_id` is populated even on knockout rounds and `round_notation = 'R2'` collides between Group Round 2 and Final, so `stg_sweden__rubbers.sql` classifies rounds from `round.name` (`Round 1..3` = `GROUP` `best_of = 5`, `Round of 64..Final` = knockout `best_of = 7`).
   - **Team ties wired into `int_team_match_results`:** Pingisligan team ties (`stg_sweden__ties`) feed `intermediate.int_team_match_results` while standalone Bordtennis-SM singles remain `is_team_rubber = false`.
   - **Score overrides and Review UI:** `staging_corrections.sweden_match_score_overrides` reads `corrections.league_match_score` (`source_system = 'sweden'`) so corrupted `ttstat.se` rubbers and suspected defaults (`11-0` sweeps) are triaged cleanly via `make review-ui`.
3. **Player identity safety (`exact_name_country_dob` + manual intra-Sweden and WTT triage):**
   - Key raw players by upstream namespace (`ttstat:<player_id>` and `sbtf:<user_role_id>`), with zero automatic merging by name alone or name + country.
   - Prefer match-division gender over `ttstat.se` bio `Kön` in `stg_sweden__players.sql` (`coalesce(la.gender, b.bio_gender)`) to guard against upstream bio gender typos observed on three Women's Pingisligan profiles.
   - Map non-standard `ttstat.se` nationality codes to IOC codes (`MLD -> MDA`, `PRI -> PUR`); all resulting IOC codes already exist in `app/lib/glicko.py` (`IOC_TO_ISO2`, `IOC_TO_CONTINENT`) and `app/export_web_data.py` (`HOST_ISO2`).
   - Append `'sweden'` at anchor priority `10` in `dbt/macros/player_identity.sql` (`wtt -> ttbl -> ttbl_damen -> tleague -> ettu -> pl_superliga -> mltt -> jtta -> uk -> china -> sweden`).
   - Players with exact DOB and IOC country on `ttstat.se` match WTT automatically via `exact_name_country_dob`; cross-source Pingisligan/SM merges (`sbtf:* -> ttstat:*`), `ttstat` duplicates, WTT links, cross-league links, and `'NONE'` blocks come strictly from `corrections.player_identity`.

## Consequences

**Positive**

- Adds **4,276** senior singles matches (`2,041` Men, `2,235` Women; **4,259** played and rating-eligible, `10` walkovers, `3` retirements, `4` `NO_SCORE`), **16,243** played games, **4,522** catalog matches (including `243` doubles and `3` unknown-player singles), and **660** team ties (`636` finished, `3` team walkovers, `21` scheduled) across **8** events (`6` Pingisligan seasons `2021-2022` to `2026-2027` plus Bordtennis-SM `2025` and `2026`), making `sweden` the third-largest match source in the warehouse.
- Full Review UI triage logged **313** tracked Sweden corrections in `corrections.change_log` (exported to `data/corrections/snapshot.json`): `12` match score overrides (`1` verified score fix on `ttstat:7731:4` cross-checked against SBTF Stupa event `302`, `4` unverifiable corrupted `ttstat.se` Bo5 set counts set to `NO_SCORE`, and `7` suspected default `WO`/`RET` classifications), `76` verified intra-Sweden merges (`378` staged player IDs compiled to `302` canonical players), `1` duplicate dismissal (`Alice Nilsson` Kågeröds BTK junior `sbtf:3490` vs Eslövs AI BTK `ttstat:35210`), `221` WTT links, `2` `'NONE'` WTT blocks (`Frida Zetterström` 1983 vs 2009 and Kågeröds BTK `Alice Nilsson`), and `1` non-WTT cross-league link (`Shoma Nishihara` to `ettu:17778`).
- Out of `302` canonical Swedish players, **249 (`82.5%`)** link into the global pool (`27` automatic `exact_name_country_dob` + `221` manual WTT links + `1` cross-league ETTU/UK link; `2` blocked; `51` domestic `source_only`). **100%** of rated Swedish players (`163/163` Men, `138/138` Women) connect to the single global Men's (`2,813` players) and Women's (`2,327` players) rating components with `0` isolated islands.
- Reuses all existing unified `marts.*` contracts, Glicko-2 Python engines, and web demo grouping (`Swedish competitions` in `web/src/stats/leagues.ts`) without schema breaks.

**Negative & Known Gaps**

- **Bordtennis-SM coverage starts in `2025`:** SBTF adopted Stupa OTT starting with the `2025` Swedish Championships, so `2021` to `2024` Bordtennis-SM editions are not on Stupa (and legacy `resultat.ondata.se` lacks stable player IDs and is excluded).
- **Incomplete DOB/country metadata on `ttstat.se` and Stupa:** Most younger domestic players and foreign Pingisligan imports lack birth dates on `ttstat.se`, and Stupa exposes club/license numbers without DOB or nationality, requiring manual triage in `make review-ui` when new seasons add players.
- **No point-by-point logs or tournament sponsors:** `sweden` is Tier A (Match, Sets, and Points Glicko-2); `4_Service_Win_Rate.py` and `7_Table_Types.py` remain unaffected.
