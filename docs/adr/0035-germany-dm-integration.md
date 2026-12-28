# 0035. German National Championships (`germany_dm`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0019, and ADR 0020.

## Context

The **German National Championships** (Nationale Deutsche Meisterschaften Damen/Herren, recently Damen/Erwachsene im Rahmen der TT-Finals) is Germany's annual flagship national championship, featuring Germany's top WTT, TTBL, and TTBL Damen players (Dang Qiu, Dimitrij Ovtcharov, Patrick Franziska, Benedikt Duda, Ricardo Walther, Kay Stumper, Sabine Winter, Nina Mittelham, Annett Kaufmann, Xiaona Shan, Yuan Wan).

Direct inspection of the official DTTB MKTT-Online static archive at `https://www.tischtennis.de/fileadmin/mktt/` verified the live structure across 2021 (89th, Bremen) through 2026 (94th, Erfurt TT-Finals):

1. **Discovery and strict allowlist (`www.tischtennis.de/fileadmin/mktt/`):**
   - `index.php` lists all DTTB MKTT tournaments by season (`Datum`, `Turniername` with `mkttid=<hex>`, `Veranstaltungsort`). Senior editions match `^\d+\.\s*Nationale Deutsche Meisterschaften` with `Damen`/`Herren`/`Erwachsene` while excluding youth, seniors (veterans), Leistungsklassen, team, and regional events.
   - `getSubdir.php?id=<mkttid>` returns the relative tournament folder path (e.g. `./94_nationale_deutsche_meisterschaften_damen_erwachsene_im_rahmen_der_tt_finals_2026-06-05/index.html`). Subdirectory names can include dots, hyphens, and underscores (`89._nationale_deutsche_meisterschaften_damen-herren_2021-08-28`).
   - `mktt-online.de` is dead DNS and is never contacted. Every outgoing request is restricted to HTTPS port 443 on `www.tischtennis.de` under `/fileadmin/mktt/`, paced at `>= 0.5s` (`DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS = 1`).
2. **Tournament format evolution and verified HTML/XML markup:**
   - **2021 to 2023 (89th to 91st):** Straight 32-player Best-of-7 knockout bracket per gender (`ko_type_1_0_0.html` Men, `ko_type_2_0_0.html` Women, `31` matches each). `<table class='mktt_gruppen_links'>` is empty (no groups).
   - **2024 to 2026 (92nd to 94th, Erfurt TT-Finals):** 8 preliminary Best-of-5 groups per gender followed by a 16-player Best-of-7 knockout bracket per gender.
   - **Group file naming:** Group detail pages are linked from `type_1.html`/`type_2.html` and `ko_type_*` as sequential `./group_<N>.html` files (e.g. `group_9.html` to `group_16.html` for 2026 Men's Groups A to H), not `group_type_1_*.html`. Discovery therefore reads links directly from `type_1.html` and `type_2.html` (with `ko_type_*` fallback on 404).
   - **KO tooltip player order:** In both 2026 16-draw and 2021 32-draw brackets (`77/77` sampled matches verified with `0` mismatches), both the overall score (`A : B`) and every line inside `<SPAN class='mktt_ko_ergebnisse' title='...'>` (`a : b`) are ordered `Top bracket player (P1) : Bottom bracket player (P2)`. Even 16-draw brackets use `<div id="KO32">`, so draw size is derived from the table column count (`num_rounds = ncols - 1`, `draw_size = 2 ** num_rounds`).
   - **Malformed `zeitplan.html` rows:** MKTT emits `<TR><TR><TD colspan='8'><HR></TD></TR>\n<TD>06.06</TD>...` at the start of each time block (and `<TR><TR><TD>&nbsp;</TD></TR>\n<TD>06.06</TD>...` in embedded group schedules). The parser repairs `</TR>\s*<TD` before HTML parsing so the first match of every time slot is never dropped.
   - **Senior singles only:** `type_1` (`Herren` / `Erwachsene`) maps to `MS` (`M`) and `type_2` (`Damen`) maps to `WS` (`F`). Doubles (`type_3`, `type_4`) and Mixed (`type_5`) are skipped at collection.
3. **Player identity and missing DOB / ITTF ID:**
   - `starters.html` publishes per-tournament `#`, surname, given name, club (`Verein`), and `QTTR` value. It exposes no birth date, birth year, ITTF ID, or nationality.
   - In 2026, starter numbers are unique across genders (`1..32` Men, `33..64` Women), and doubles/mixed reuse the same numbers (plus mixed-only entrants `65..66`). Scoping raw IDs by `{event_year}:{gender}:{starter_no}` guarantees gender isolation even if another edition restarts numbering at 1 per gender.

## Decision

1. **Isolated `germany_dm` vertical slice (`level_source`):**
   - Use `source_system = 'germany_dm'` across `ingest_germany_dm`, `staging_germany_dm`, `intermediate_germany_dm`, and `marts_germany_dm`.
   - Migration `058_ingest_germany_dm.sql` creates `edition_targets`, `draw_targets`, `starters_raw`, `schedules_raw`, `draws_raw`, `ingest_runs`, `ingest_run_cooldowns`, and raw-only `starters_pending`, `schedules_pending`, and `draws_pending` with throttled empty-retry branches and no duplicate PK indexes.
   - Four collectors (`discover.py`, `starters.py`, `schedules.py`, `draws.py`) run politely paced (`concurrency = 1`, `interval >= 0.5s`) with decided-match empty-overwrite protection (`count_decided_matches` treats `None`, `""`, `"0"`, `0`, and `"0-0"` uniformly as unscored).
2. **Staging, intermediate, and source mart contracts:**
   - JSONB-heavy staging models set `pre_hook=["set local jit = off", "set local enable_memoize = off"]`, compute per-match game rollups inline via `LEFT JOIN LATERAL` (no `DISTINCT ON` JSONB self-joins), unpack `stg_germany_dm__games` directly from `stg_germany_dm__rubbers.results_game_scores_raw`, and anchor date-only fallback timestamps at `12:00` `Europe/Berlin`.
   - Event contract: `source_event_id = event_year::text`, `event_name = 'German National Championships ' || event_year::text`, `event_type = 'National Championships'`, `event_tier_name = 'German National Championships'`, `country = 'Germany'`, `city` from MKTT, `continent_code = 'europe'`.
   - Round codes: groups map to `GROUP` (`group`, `20`, `best_of_5`); KO rounds map to `R64`/`R32`/`R16`/`QF`/`SF`/`BRONZE`/`F` (`knockout`, `40..90`, `best_of_7`). All games use standard 11-point win-by-2 scoring (`decider_game_rule = 'standard'`).
   - No mart exclusions apply to `germany_dm`.
3. **Strict manual player identity (ADR 0019):**
   - Raw per-edition IDs (`{event_year}:{gender}:{starter_no}`) never auto-merge across editions or across sources.
   - `int_germany_dm_players` and `germany_dm__dim_players` keep `country_code = NULL`, `dob = NULL`, and `head_shot = NULL` on unlinked rows, expose `latest_club` and `latest_qttr_value` on source marts, apply `o_anchor` then `o_self` profile overrides, and surface duplicate/score warnings via `meta.review_ui` for `make review-ui`.

## Consequences

**Positive**

- Live 2021-2026 backfill completed with `0` collector failures across `72` `ingest_runs` (`6` editions, `384` starter slots, `323` schedule slots, `60` draws): `420` senior singles matches (`417` rating-eligible after `2` `WO` + `1` `RET` overrides in `corrections.league_match_score`) and `1,894` rated Tier A games.
- Manual identity triage merged `384` starter slots into `171` unique players (`86` Men, `85` Women via `213` cross-year merges, `0` same-year collisions) and linked `126/171` (`73.7%`: `110` WTT, `16` cross-league, `1` WTT block, `44` `source_only`), giving `78` bridge players (`31` Men, `47` Women) and `100%` connectivity (`0` isolated Glicko-2 clusters).
- Supports both historical straight KO-32 editions (2021 to 2023) and TT-Finals group + KO-16 editions (2024 to 2026+) plus future 2027+ discovery automatically with zero coupling to dead `mktt-online.de` DNS.
- Handles MKTT's broken `zeitplan.html` row markup, walkovers/retirements/byes, and live unplayed slots (including capping unscheduled Finished timestamps against `fetched_at`) without losing matches or overwriting landed results.

**Negative & Known Gaps**

- **Manual cross-year and cross-source linking required:** Because MKTT exposes no DOB or ITTF ID, every edition's entrants start as `source_only` until linked in `corrections.player_identity` via `make review-ui` (many top German entrants already live in WTT, TTBL, and TTBL Damen).
- **No rally commentary or equipment sponsors:** MKTT static HTML publishes per-game scores only.
