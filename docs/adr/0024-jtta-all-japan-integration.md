# 0024. All-Japan Table Tennis Championships (`jtta`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0019, and ADR 0020.

## Context

The **All-Japan Table Tennis Championships** (天皇杯・皇后杯 全日本卓球選手権大会) is Japan's flagship annual national tournament, featuring every top Japanese WTT and T.League player (Tomokazu Harimoto, Miwa Harimoto, Hina Hayata, Mima Ito, Miu Hirano, Sora Matsushima, Shunsuke Togami, Hiroto Shinozuka, Satsuki Odo, Miyu Nagasaki) in deep knockout singles draws.

Live inspection of the official JTTA / Niigata University archive at `https://www.japantabletennis.com/AJ/` across `result2020/` (January 2021) through `result2025/` (January 2026) surfaced several source-specific details and quirks:

1. **Fiscal-year folder offset and EUC-JP encoding:**
   - Japanese fiscal years run April to March, so `result{fiscal_year}/` holds the January `fiscal_year + 1` championship (`result2020/` = Jan 2021 through `result2025/` = Jan 2026). `result2023/` carries an upstream copy-paste `<title>` typo (`2023` instead of `2024`), so `event_year` is always derived as `fiscal_year + 1`.
   - `robots.txt` returns `404` (no disallow). Archive pages use `EUC-JP` and several editions omit `charset` in the HTTP `Content-Type` header, requiring strict EUC-JP decoding with `euc_jis_2004` fallback.
   - `result2024/` and `result2025/` reuse `timetable5.shtml` for both Day 5 and Day 6 while an unlinked `timetable6.shtml` sits on the server as a stale leftover from 2023. Only timetable files linked from each edition index are collected.
   - `result2024/timetable5.shtml` leaves Quarterfinals (`1701-1704`, `2701-2704`) and Semifinals (`1801-1802`, `2801-2802`) unlinked in the court table and lists them in day-level `<ul>` range links instead (`slot_source = 'list_range'`).
2. **Individual senior singles tournament, best-of-5 / best-of-7 progression, walkovers, and cascade byes:**
   - Senior Men's Singles (`MS`, codes `MS1101..MS1901`) and Women's Singles (`WS`, codes `WS2101..WS2901`) are exposed via `show.cgi?kind=MS|WS&ID=1101-2901`. Doubles and Junior brackets are skipped at collection time.
   - Rounds 1 to 3 (`1回戦..3回戦`) are Best of 5 (`round_code = 'QUAL'`, `round_stage = 'qualifying'`, `round_order = 11..13`); Rounds 4 through Final (`4回戦..決勝`) are Best of 7 (`round_code = 'R64'..'F'`, `round_stage = 'knockout'`, `round_order = 40..90`). All games use standard 11-point win-by-2 scoring (`decider_game_rule = 'standard'`, `advantage_per_game = 2`, `sudden_death_point = NULL`).
   - Across 2021 to 2026, `2,684` senior singles matches include `2,569` played matches (`10,661` valid 11-point games, `0` anomalies), `109` single walkovers (`W-L`/`L-W` with `w / o`), `3` double walkovers (`L-L` with `--` and blank winner in Jan 2022: `MS1252`, `WS2130`, `WS2138`), and `3` blank-opponent cascade byes in Jan 2022 (`MS1326`, `WS2241`, `WS2251`).
3. **Japanese kanji player names with no persistent ID or birth date:**
   - Each player cell exposes only a per-edition draw slot number, Japanese kanji name, and club/prefecture affiliation (no cross-year ID, no birth date, no ITTF ID).
   - Same-year homonyms exist in live data (3 verified pairs: `宮本 大輝` in 2024, `高橋 拓己` in 2025 and 2026), and 382 entrants changed club or prefecture across years. Foreign residents may also compete, so Japanese citizenship cannot be assumed from participation.

## Decision

1. **Scope and `jtta` vertical slice (`level_source`):**
   - Use source name `jtta` across Postgres schemas (`ingest_jtta`, `staging_jtta`, `intermediate_jtta`, `marts_jtta`), dbt folders, and `source_system = 'jtta'`.
   - Scope to senior Men's Singles (`MS`) and Women's Singles (`WS`) from `JTTA_START_FISCAL_YEAR=2020` (Jan 2021) onward.
   - Migration `038_ingest_jtta.sql` creates `ingest_jtta` (`edition_targets`, `timetable_targets`, `timetables_raw`, `matches_raw`, `ingest_runs`, `ingest_run_cooldowns`, and raw-only `timetables_pending`, `matches_pending` using `effective_start_date - 1` so JST UTC+9 Day-1 windows are immediately eligible).
   - Three collectors (`tt-jtta-discover`, `tt-jtta-timetables-collect`, `tt-jtta-matches-collect`) run under `make collect-jtta` and `COLLECT_SOURCES` at `JTTA_MAX_CONCURRENT_REQUESTS=2` (`follow_redirects=False`), decoding EUC-JP strictly, parsing HTML 4.01 tables safely, and refusing empty overwrites or 0-match payloads on completed editions.
   - Name the staged match table `stg_jtta__rubbers` (`rubber_id = fiscal_year || ':' || match_code`, `tie_id = rubber_id`, `rubber_number = 1`) so shared `match_score_overrides_valid` and Review UI score discovery work uniformly across all non-WTT sources.
2. **Individual tournament semantics, walkovers, and cascade byes:**
   - Set `is_team_rubber = false`, `parent_document_code = NULL`, and `rubber_number = NULL` on `jtta__dim_matches` and `jtta__fct_senior_singles_matches` (no changes to `int_team_match_results` or `fct_team_rubber_results`).
   - Retain the 3 Jan 2022 cascade byes as catalog rows in `jtta__dim_matches` (`is_bye = true`) and exclude them from `int_jtta_senior_singles` and `jtta__fct_senior_singles_matches` (guarded by `assert_jtta_fct_senior_singles_matches_scope`).
   - Retain both single walkovers (`winner_side = 1 or 2`, `defaulting_side = 2 or 1`) and double walkovers (`winner_side = NULL`, `defaulting_side = NULL`, `is_double_walkover = true`) with `result_type = 'walkover'`, `is_default_result = true`, `has_result = true`, and `is_rating_eligible = false`.
   - Derive `jtta__dim_events.start_date` and `end_date` from actual senior singles match dates (falling back to `stg_jtta__editions` timetable bounds), with `event_type = 'National Championships'`, `event_tier_name = 'All-Japan Championships'`, `country = 'Japan'`, `city = NULL`, and `continent_code = 'asia'`.
3. **Strict manual player identity and kanji cross-league candidate surfacing:**
   - Key raw entrants per edition as `{fiscal_year}:{category}:{draw_number}` with zero automatic cross-year or cross-league merging and `country_code = NULL` on unlinked `jtta` players.
   - Append `'jtta'` at anchor priority `7` in `dbt/macros/player_identity.sql` (`wtt -> ttbl -> ttbl_damen -> tleague -> ettu -> pl_superliga -> mltt -> jtta`), passing `source_match_name = NULL` and `source_name_ja = p.name_ja` into `intermediate.int_player_identity`.
   - Add a warn-only `name_ja` candidate branch in `dbt/tests/warn_int_player_identity_cross_league_candidates.sql` matching space-stripped `source_name_ja` across same-gender clusters so exact Japanese kanji overlaps with T.League (and T.League clusters anchored in TTBL/TTBL Damen/WTT) surface in `make review-ui` alongside `latest_affiliation_raw` club/prefecture enrichment (`src/tt_stats/players/identity_review.py`).

## Consequences

**Positive**

- Initial live backfill landed `6` editions (`2021` to `2026`), `44` daily timetables (`2,684` schedule slots, `100.0%` match-date coverage), `12` match sheets, `2,684` catalog matches in `marts_jtta.dim_matches` (`3` Jan 2022 cascade byes), `2,681` senior singles matches in `marts_jtta.fct_senior_singles_matches` (`2,569` rating-eligible played, `109` single walkovers, `3` double walkovers, `0` score anomalies), `10,661` valid 11-point games, and `2,696` per-edition player slots (`0` slot conflicts, `0` automatic merges).
- Surfaces `769` exact kanji cross-league candidate rows across `167` distinct higher anchors (`592` T.League+WTT, `114` T.League non-WTT, `55` TTBL+T.League+WTT, `8` TTBL Damen+T.League+WTT) and `3,479` intra-JTTA cross-year/homonym pairs for safe manual triage in `make review-ui` with club/prefecture shown.
- Plugs cleanly into unified `marts.*`, `make review-ui`, `summary.py`, `health_report.py`, `export_app_data.py`, `vm_tests/api_smoke_test.py` (24 checks across 8 sources), Streamlit pages, and `web/src/stats/leagues.ts` with zero unified schema changes.

**Negative & Known Gaps**

- **Manual cross-year and cross-league identity triage required:** Because the archive exposes no persistent player ID or birth date, all `2,696` per-edition slots start as `source_only` until cross-year merges and WTT/T.League links are confirmed in `corrections.player_identity` via `make review-ui`. Unlinked JTTA players appear under their Japanese kanji name with `country_code = NULL` until linked.
- **2025 `list_range` QF/SF timestamps:** The 12 `result2024` QF/SF matches have date-only `list_range` timetable slots (`00:00 JST`), which map to `15:00 UTC` on the previous UTC date (`2025-01-24` / `2025-01-25`) without causing any Glicko-2 round-order inversions.
- **No point-by-point logs or tournament sponsors:** The archive publishes per-game scores only (Tier A: Match, Sets, and Points Glicko-2, Upsets, and Win Rates; `4_Service_Win_Rate.py` stays WTT/TTBL/T.League, and `7_Table_Types.py` stays WTT-only).
