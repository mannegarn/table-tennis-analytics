# Leagues and Events Excluded from Unified Marts

Raw data, source staging, source intermediate tables, source marts (`marts_<source>.*`), and saved `corrections.*` rows are **kept** for every competition listed below. Only the unified warehouse layer (`marts.*`, `intermediate.int_team_match_results`), Glicko-2 ratings, Review UI candidate queues, and app/web stats skip them.

## Single Source of Truth

The active exclusion list lives in [`dbt/dbt_project.yml`](../dbt/dbt_project.yml) under `vars.excluded_mart_event_families` and is read by [`dbt/macros/mart_exclusions.sql`](../dbt/macros/mart_exclusions.sql).

How it propagates:

1. Source models expose `is_mart_excluded` (events, matches, senior singles, games, players) derived from `is_excluded_mart_event_family(source_system, event_family)`.
2. A player is marked `is_mart_excluded = true` only if they have **zero** Finished same-gender singles matches in non-excluded event families for that source.
3. `intermediate.int_player_identity` keeps excluded-only rows (with `is_mart_excluded = true`) so existing `corrections.player_identity` links still pass `assert_int_player_overrides_valid`.
4. Unified marts (`marts.dim_events`, `marts.dim_matches`, `marts.fct_senior_singles_matches`, `marts.fct_senior_singles_games`, `marts.dim_players`) filter `where not is_mart_excluded`. `intermediate.int_team_match_results` filters `and not is_excluded_mart_event_family(...)` directly on `stg_russia__events`.
5. Review UI candidate warnings (`warn_int_player_identity_unmatched_candidates`, `warn_int_player_identity_cross_league_candidates`, `warn_int_russia_players_possible_duplicates`, `warn_int_russia_senior_singles_suspected_defaults`) and `src/tt_stats/review_ui/data.py` search/count queries skip `is_mart_excluded` rows so excluded-only players do not clutter triage.

To re-enable a competition later, remove its line from `vars.excluded_mart_event_families` in `dbt/dbt_project.yml` and rebuild dbt + ratings + snapshots.

Adding a **new source** to `vars.excluded_mart_event_families` currently also requires wiring `is_mart_excluded` into that source's intermediate/mart models, `intermediate.int_player_identity`, `intermediate.int_team_match_results`, and the unified `marts/core/` models (today only `russia` is wired).

Residual edge case: if an excluded-only player from a higher-priority source (`russia`, priority 14) is ever linked as the anchor for a lower-priority source (`korea`, `spain`, `multisport`), Review UI counts/keys would omit the anchor row (`0` such links exist today).

## Excluded Today

### Russia (`russia`)

In the Russian Club Championship (PLNT / КЧ ФНТР), **Premier League (Премьер-лига)** is the **top division** (Fakel-Gazprom, UMMC, Kazan, Rodina, Sparta & K), and **Super League (Суперлига)** is the **second tier** directly beneath it (reserve teams such as UMMC-Junior, Rodina-2, MGFSO-Reserve, UOR 1).

| Event family | Status | Events | Singles matches | Players | WTT-linked | Reason |
|---|---|---:|---:|---:|---:|---|
| `plnt_premier` | **Kept** | 6 | 6,192 | 237 | 89.5% | Top division club league |
| `top_16` | **Kept** | 3 | 191 | 53 | 100.0% | Elite invitational |
| `supercup` | **Kept** | 3 | 177 | 51 | 96.1% | Elite supercup |
| `top_24` | **Kept** | 1 | 117 | 47 | 89.4% | Elite invitational |
| `sco_open` | **Kept** | 1 | 74 | 31 | 96.8% | Elite international open |
| `plnt_super` | **Excluded** | 6 | 10,232 | 468 | 58.3% | Second tier beneath PLNT Premier League |
| `russian_championships` | **Excluded** | 6 | 2,364 | 362 | 63.5% | Broad national field; kept out for now to keep Russia scoped to elite events |
| `zakharov_cup` | **Excluded** | 3 | 1,127 | 269 | 53.5% | Open tournament with lowest WTT link rate |
| `russian_cup` | **Excluded** | 4 | 947 | 229 | 68.1% | Broad national field; kept out for now to keep Russia scoped to elite events |
| `spartakiad` | **Excluded** | 1 | 124 | 111 | 68.5% | Regional games; kept out for now to keep Russia scoped to elite events |

Counts above are from `marts_russia` on 2026-12-28 (before filtering unified marts). Keeping only the 5 elite Russian competitions yields **6,751** senior singles matches and **263** players (**205** `RUS`, **28** unlinked), down from **21,545** matches and **809** players.

## Reviewed and Kept for Now

- **`ettu` Europe Cup** (658 matches across Men and Women): Europe's second-tier club cup alongside Champions League. Kept in unified marts for now.
- **`ukraine` Super League Qualifiers** (2 events, 8 matches): tiny volume. Kept in unified marts for now.
