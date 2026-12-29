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
5. Review UI candidate warnings (`warn_int_player_identity_unmatched_candidates`, `warn_int_player_identity_cross_league_candidates`, and the `review_ui:` tests on `jtta`, `korea`, `russia`, `ukraine`, and `usa`), `src/tt_stats/review_ui/data.py`, and `src/tt_stats/players/identity_review.py` skip `is_mart_excluded` rows so excluded-only players do not clutter triage.

To re-enable any item later, remove its line from `dbt/dbt_project.yml` and rebuild dbt + ratings + snapshots.

Adding a **new source** to either list also requires wiring `is_mart_excluded` into that source's intermediate/mart models, `intermediate.int_player_identity`, `intermediate.int_team_match_results` (if it has team ties), and the unified `marts/core/` models (today `russia`, `ukraine`, `jtta`, `korea`, and `usa` are wired).

## Active Exclusions (2026-12-28)

### Excluded Event Families (`vars.excluded_mart_event_families`)

| Source | Column checked | Excluded values | Kept in unified marts | Reason |
|---|---|---|---|---|
| `russia` | `event_family` | `plnt_super`, `russian_championships`, `russian_cup`, `zakharov_cup`, `spartakiad` | `plnt_premier` (top division), `top_16`, `supercup`, `top_24`, `sco_open` | In Russian PLNT (КЧ ФНТР), **Premier League (Премьер-лига)** is the top division and **Super League (Суперлига)** is the second tier. Broad domestic/open events with lower WTT link rates (`53.5%`-`68.5%`) are also held out to keep Russia scoped to its 5 elite events (`89.4%`-`100%` WTT-linked). |
| `ukraine` | `event_tier_name` | `Ukrainian Championships`, `Ukrainian Cup`, `Ukrainian Super League Qualifiers` | `Ukrainian Super League`, `Ukrainian Super Cup` | Championships (`36.9%` WTT-linked), Cup (`32.0%` WTT-linked, `1,486` avg rating), and the `8`-match Super League Qualifiers carry `71%` of Ukraine's unlinked players (`229` of `321` never played in the Super League). |
| `korea` | `competition_family` | `nationals` (`Korean National Championships`) | `kttp_series`, `kttp_finals`, `kttp_presidents_cup`, `trials`, `presidents_cup`, `jongbyeol`, `corporate`, `national_sports_festival` | Nationals held `187` of Korea's `277` unlinked players (`67%`) at `57.4%` WTT-linked (`133` with `<=3` matches). The remaining Korean competitions are `70%`-`100%` WTT-linked. |

### Excluded Round Stages (`vars.excluded_mart_round_stages`)

| Source | Excluded stage | Reason |
|---|---|---|
| `russia` | `qualifying` | Preventive (`0` matches in `marts_russia` today). |
| `ukraine` | `qualifying` | Qualifying rounds (`157` matches today, all inside excluded Ukrainian Championships). |
| `jtta` | `qualifying` | Removes `1,925` All-Japan qualifying matches (`13.4%`-`29.6%` WTT-linked) and `764` unlinked qualifying-only players while keeping the strong main draw (`R64`-`F`, `756` matches). |
| `korea` | `qualifying` | Removes `1,016` Korean qualifying matches across KSOC events (`367` in excluded Nationals, `649` across kept KSOC tournaments). |
| `usa` | `qualifying` | Keeps Stage 1 Round Robin pools in raw/source marts (`marts_usa.*`) while keeping unified marts focused on the Stage 2 knockout main draws of US National Championships and US Open (hundreds of amateur Stage 1 RR entrants). |

### Verified Post-Exclusion Counts (2026-12-28)

| Source | Active singles in `marts.*` | Rating-eligible | Active identity rows | Excluded-only identity rows |
|---|---:|---:|---:|---:|
| `jtta` | 756 | 732 | 306 | 801 |
| `korea` | 2,008 | 1,923 | 287 | 372 |
| `russia` | 6,751 | 6,729 | 263 | 545 |
| `ukraine` | 2,897 | 2,856 | 206 | 283 |
| `usa` | 1,034 | 994 | 539 | 1,192 |

Across the full warehouse: `94,017` senior singles matches (`92,099` rated), `341,876` games, `3,239` events (`519` rated web events, `793` finals), `15,391` unified players, and `6,538` rated players across `197` associations (`3,675` Men / `50,372` matches, `2,863` Women / `41,727` matches).

## Known Cross-League Anchor Note

Two active Spanish players link to `jtta` qualifying-only anchors (`jtta:2020:WS:142` -> `spain:41879`, `jtta:2020:WS:44` -> `spain:39155`). Both stay in `marts.dim_players` via `spain__dim_players` and remain counted in Review UI (`COUNT(DISTINCT (anchor_source_system, anchor_source_player_id))`), though `warn_int_player_identity_unmatched_candidates` reports `jtta:2020:WS:142` / `jtta:2020:WS:44` while `warn_int_player_identity_cross_league_candidates` reports `spain:41879` / `spain:39155`.

## Reviewed and Kept for Now

- **`ettu` Europe Cup** (`658` matches across Men and Women): Europe's second-tier club cup alongside Champions League. Kept in unified marts for now.
- **`jtta` All-Japan Championships main draw** (`R64`-`F`, `756` matches): high playing level (`1,817`-`2,237` avg pre-match rating from `R64` to `F`).
- **`2. Bundesliga` and `France Pro B`**: not added yet; `France Pro A` (top division) should come before any second-tier European leagues to keep the selection rule clear.
