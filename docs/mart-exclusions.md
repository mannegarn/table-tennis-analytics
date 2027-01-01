# Leagues, Events, and Rounds Excluded from Unified Marts

Raw data, source staging, source intermediate tables, source marts (`marts_<source>.*`), and saved `corrections.*` rows are **kept** for every item listed below. Only the unified warehouse layer (`marts.*`, `intermediate.int_team_match_results`), Glicko-2 ratings, Review UI candidate queues, manual lookup exports, and app/web stats skip them.

## Single Source of Truth

Both exclusion lists live in [`dbt/dbt_project.yml`](../dbt/dbt_project.yml) and are read by [`dbt/macros/mart_exclusions.sql`](../dbt/macros/mart_exclusions.sql):

- `vars.excluded_mart_event_families`: event families (or `event_tier_name` for `ukraine`, which has no `event_family` column) excluded from unified marts.
- `vars.excluded_mart_round_stages`: round stages (e.g. `qualifying`) excluded from unified marts.

How it propagates:

1. Source models expose `is_mart_excluded` (events where applicable, matches, senior singles, games, players) derived from `is_excluded_mart_event_family(...)` and `is_excluded_mart_round_stage(...)`.
2. A player is marked `is_mart_excluded = true` only if they have **zero** Finished same-gender singles matches in non-excluded event families and round stages for that source.
3. `intermediate.int_player_identity` keeps excluded-only rows (with `is_mart_excluded = true`) so existing `corrections.player_identity` links still pass `assert_int_player_overrides_valid`.
4. Unified marts (`marts.dim_events`, `marts.dim_matches`, `marts.fct_senior_singles_matches`, `marts.fct_senior_singles_games`, `marts.dim_players`) filter `where not is_mart_excluded`. `intermediate.int_team_match_results` filters `and not is_excluded_mart_event_family(...)` directly for `russia` and `ukraine`.
5. Review UI candidate warnings (`warn_int_player_identity_unmatched_candidates`, `warn_int_player_identity_cross_league_candidates`, and the `review_ui:` tests on `jtta`, `korea`, `russia`, `uk`, `ukraine`, and `usa`), `src/tt_stats/review_ui/queries/`, and `src/tt_stats/players/identity_review.py` skip `is_mart_excluded` rows so excluded-only players do not clutter triage.

## How to Exclude (or Re-enable) an Event Family or Round Stage

Always use this soft-exclusion pattern instead of deleting rows from `ingest_*` or `corrections.*`. Raw data, source marts, and saved player/score corrections stay intact and reversible.

1. **Check whether the source is wired for `is_mart_excluded`:** Today `russia`, `ukraine`, `jtta`, `korea`, `usa`, and `uk` are wired. For any other source, first wire `is_mart_excluded` into that source's intermediate/mart models, `dbt/macros/unified_mart_sources.sql` (`mart_event_exclusion_sources()` and `mart_match_exclusion_sources()`, which drive `intermediate.int_player_identity` and all 5 unified `marts/core/` views automatically), `intermediate.int_team_match_results` (if it has team ties), and Review UI candidate queries.
2. **Edit [`dbt/dbt_project.yml`](../dbt/dbt_project.yml):** Add (or remove) the exact family value under `vars.excluded_mart_event_families.<source>` or round stage under `vars.excluded_mart_round_stages.<source>`, with a short comment explaining why.
3. **Never delete raw or correction rows:** Keep `ingest_<source>.*`, `marts_<source>.*`, and `corrections.*` untouched so `assert_int_player_overrides_valid` still passes and re-enabling later is a one-line edit.
4. **Rebuild dbt and verify counts:** Run `make dbt-build SELECT="stg_<source>__events+"` (or a full `make dbt-build`), verify `0` errors, and query PostgreSQL for updated active/excluded counts and pool connectivity.
5. **Update docs and UI copy:** Update the tables below, the source's ADR in `docs/adr/` (plus a line in `Guidance_files/guides/adr-changes.md`), and `Guidance_files/NOW.md`. When refreshing live outputs, also grep `README.md`, `app/`, and `web/src/stats/leagues.ts` for any hard-coded competition descriptions so website copy matches the newly active set.
6. **Refresh live outputs (ask user first):** Run `make rebuild-all` (rebuilds dbt, Glicko-2 ratings, `app/data/` Parquets, and `web/public/data/` JSON), then `make update-summary` and `make web-check`.

## Active Exclusions (2026-12-31)

### Excluded Event Families (`vars.excluded_mart_event_families`)

| Source | Column checked | Excluded values | Kept in unified marts | Reason |
|---|---|---|---|---|
| `russia` | `event_family` | `plnt_super`, `russian_championships`, `russian_cup`, `zakharov_cup`, `spartakiad`, `top_24`, `sco_open` | `plnt_premier` (top division), `top_16`, `supercup` | In Russian PLNT (КЧ ФНТР), **Premier League (Премьер-лига)** is the top division and **Super League (Суперлига)** is the second tier. Broad domestic/open events (`53.5%`-`68.5%` WTT-linked) plus the one-off 2026 `top_24` (lowest Russian avg rating `1,540`, `31.9%` external play) and `sco_open` (`10` event-only `BLR`/`IRI`/`TJK`/`RUS` players) are held out so Russia stays scoped to its 3 recurring elite events (`plnt_premier`, `top_16`, `supercup`). |
| `ukraine` | `event_tier_name` | `Ukrainian Championships`, `Ukrainian Cup`, `Ukrainian Super League Qualifiers` | `Ukrainian Super League`, `Ukrainian Super Cup` | Championships (`36.9%` WTT-linked), Cup (`32.0%` WTT-linked, `1,486` avg rating), and the `8`-match Super League Qualifiers carry `71%` of Ukraine's unlinked players (`229` of `321` never played in the Super League). |
| `korea` | `competition_family` | `nationals`, `corporate`, `national_sports_festival`, `trials` | `kttp_series`, `kttp_finals`, `kttp_presidents_cup`, `presidents_cup`, `jongbyeol` | `nationals` held `187` of Korea's `277` unlinked players (`67%`) at `57.4%` WTT-linked. `corporate` (`71.3%` WTT-linked, `34.7%` external, `1,583` avg rating, `36` family-only players across patchy years), `national_sports_festival` (`41` matches across 3 years), and `trials` (2021-2023 selection events, different format) are also held out so Korea stays scoped to its 3 recurring competitions: KTTP Pro League (`kttp_*`), President's Cup, and Jongbyeol (`79.3%`-`100%` WTT-linked). |

### Excluded Round Stages (`vars.excluded_mart_round_stages`)

| Source | Excluded stage | Reason |
|---|---|---|
| `russia` | `qualifying` | Preventive (`0` matches in `marts_russia` today). |
| `ukraine` | `qualifying` | Qualifying rounds (`157` matches today, all inside excluded Ukrainian Championships). |
| `jtta` | `qualifying` | Removes `1,925` All-Japan qualifying matches (`13.4%`-`29.6%` WTT-linked) and `764` unlinked qualifying-only players while keeping the strong main draw (`R64`-`F`, `756` matches). |
| `korea` | `qualifying` | Removes `1,016` Korean qualifying matches across KSOC events (`367` in excluded Nationals, `649` across other KSOC tournaments). |
| `usa` | `qualifying` | Keeps Stage 1 Round Robin pools in raw/source marts (`marts_usa.*`) while keeping unified marts focused on the Stage 2 knockout main draws of US National Championships and US Open (hundreds of amateur Stage 1 RR entrants). |
| `uk` | `qualifying` | Keeps 2026 English Senior National Championships open Friday Qualifying Groups (`GP01..GP24` Men + `GP01..GP06` Women, `376` matches, `105` qualifying-only entrants) in `marts_uk.*` while keeping `2022-2025` main tournaments (`312` matches) and `2026` `R32-F` (`62` matches) active in unified `marts.*` alongside British League Premier. |

### Verified Post-Exclusion Counts (2026-12-31)

| Source | Active singles in `marts.*` | Rating-eligible | Active identity rows | Excluded-only identity rows |
|---|---:|---:|---:|---:|
| `jtta` | 756 | 732 | 306 | 801 |
| `korea` | 1,381 | 1,334 | 246 | 413 |
| `russia` | 6,560 | 6,542 | 240 | 568 |
| `uk` | 2,560 | 2,530 | 268 | 97 |
| `ukraine` | 2,897 | 2,856 | 206 | 283 |
| `usa` | 1,034 | 994 | 539 | 1,192 |

Across the full unified warehouse: `93,578` senior singles matches (`91,693` rated: `50,147` Men, `41,546` Women), `340,284` games, `3,229` events (`509` rated events), `15,427` unified players, and `6,545` rated players across `197` associations (`3,673` Men, `2,872` Women).

## Known Cross-League Anchor Note

Two active Spanish players link to `jtta` qualifying-only anchors (`jtta:2020:WS:142` -> `spain:41879`, `jtta:2020:WS:44` -> `spain:39155`). Both stay in `marts.dim_players` via `spain__dim_players` and remain counted in Review UI (`COUNT(DISTINCT (anchor_source_system, anchor_source_player_id))`), though `warn_int_player_identity_unmatched_candidates` reports `jtta:2020:WS:142` / `jtta:2020:WS:44` while `warn_int_player_identity_cross_league_candidates` reports `spain:41879` / `spain:39155`.

## Reviewed and Kept for Now

- **`ettu` Europe Cup** (`658` matches across Men and Women): Europe's second-tier club cup alongside Champions League. Kept in unified marts for now.
- **`jtta` All-Japan Championships main draw** (`R64`-`F`, `756` matches): high playing level (`1,817`-`2,237` avg pre-match rating from `R64` to `F`).
- **`2. Bundesliga` and `France Pro B`**: not added yet; `France Pro A` (top division) should come before any second-tier European leagues to keep the selection rule clear.
