# 0018. Japan Nojima T.League (`tleague`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0016, and ADR 0017. Per-league `int_tleague_player_identity` superseded by ADR 0019 (`intermediate.int_player_identity`).

## Context

Adding the Japan Nojima T.League (Men's and Women's divisions, `tleague.jp`, `2021-2022` through `2026-2027`) brings Asia's top domestic team league into the unified PingPongStats warehouse alongside WTT, Men's TTBL (`ttbl`), and Women's 1. Bundesliga (`ttbl_damen`).

`tleague.jp` differs from earlier sources in four important ways:

1. **Server-rendered Japanese HTML with no JSON API:** Schedule, tie detail, and player profile pages are PHP-rendered HTML (`~500 KB` schedule pages taking 5 to 15+ seconds). Player profile pages also return HTTP `200` with `"選手が見つかりません。"` or an empty `<title>` shell when a player's latest season profile is missing, even if an earlier season page is still live.
2. **T.League-specific scoring rules:**
   - **6-6 deciding games:** Both Doubles Game 3 and Singles Game 5 start at `6-6` (including in Playoff Finals), while the official scoreboard still records final scores such as `11-8`.
   - **Victory Match (Match 5 at 2-2):** Best-of-1 singles tiebreak (`1-0` / `0-1`, `best_of = 1`).
   - **11-10 sudden death:** Regular-season Games 1 to 4 (and Doubles Games 1 to 2) end at `11-10` with no deuce; deciding games and Playoff ties play win-by-2.
   - **2021-2022 Women's Playoff Semifinal handicap (`tie_id = 400`):** Under that season's playoff rule, 2nd-place Nippon Paint Mallets started every rubber with a free 1-game (`11-0`) advantage over Kyushu Asteeda.
3. **Japanese kanji readings & exact birth dates:** Profile pages include exact `dob` (`生年月日`), nationality (`国籍／出身地`), height, and playing style (`戦型`), plus romanized English names (`name_en`), enabling safe automatic matching (`gender + name + country + DOB`). However, Japanese kanji names can have multiple valid readings across databases (for example, `枝廣 愛`, `player_id = 30112`, matching on same country and DOB, is romanized as `Madoka Edahiro` on `tleague.jp` and `Ai EDAHIRO`, `ittf_id = 200893`, on WTT because `愛` can be read either *Madoka* or *Ai*).
4. **Content reuse rules:** `tleague.jp` prohibits redistributing raw text or images.

## Decision

1. **Dedicated `tleague` vertical slice (`level_source`):**
   - Migration `030_ingest_tleague.sql` creates `ingest_tleague` (`season_targets`, `schedules_raw`, `matches_raw` holding both parsed `payload jsonb` and TOASTed `raw_html text`, `players_raw`, `ingest_runs`, `ingest_run_cooldowns`, and `schedules_pending`/`matches_pending`/`players_pending`), followed by `staging_tleague`, `intermediate_tleague`, and `marts_tleague`.
   - Collectors (`tt-tleague-discover`, `tt-tleague-schedule-collect`, `tt-tleague-matches-collect`, `tt-tleague-players-collect`) use pure-stdlib HTML parsing (`src/tt_stats/tleague/parse.py`) on `RetryingHttpClient` with `persist_cookies=False`, capped at `TLEAGUE_MAX_CONCURRENT_REQUESTS=3` and strict page-marker/title/player-ID verification guards.
   - Raw tie HTML (`raw_html`) is stored in Pass 1 so rally-level `class="serve"` data can power `4_Service_Win_Rate.py` in Pass 2 without re-scraping.
2. **Earlier-season player fallback and `not_found` sentinels:**
   - When `key.season_start_year` serves an explicit missing-player page (`is_player_not_found_html`), `players.py` retries earlier seasons from `matches_raw` (newest first) and records `profile_source_season` provenance.
   - Only when every attempted season is explicitly missing does it land a `received_count = 0` `not_found: true` sentinel (`attempted_season_years`). `land_players_chunk` prevents `received_count = 0` from overwriting real profiles (`received_count = 1`), and `stg_tleague__players` filters `WHERE received_count > 0`.
   - Single-season players with no bio page (`9` players) still enter `int_tleague_player_id_map` and `int_tleague_players` via match-appearance fallbacks (`name_ja`, `gender`, `team_slug`).
3. **Event granularity, T.League scoring rules, and rating eligibility:**
   - **1 multi-gender event per season** (`source_event_id = season`, e.g. `T.League 2025-2026`), matching WTT's multi-gender event structure.
   - **6-6 deciding games:** `fct_senior_singles_games` keeps official scoreboard scores (`11-8`), while `int_tleague_senior_singles_games` computes `p1_points_played`/`p2_points_played` (`-6` per side when `starts_at_6_6 = true`), summed into `fct_senior_singles_matches.points_won_p1`/`points_won_p2` so Points Glicko and `app/lib/win_rates.py` both reflect actual points played.
   - **Rating exclusions:** Victory Matches (`best_of = 1`, `202` rubbers) and Tie `400` handicap matches (`400:2`, `400:3`, `400:4`) are kept in `fct_senior_singles_matches` with `is_rating_eligible = false`, and both Glicko-2 and `app/lib/win_rates.py` filter on `is_rating_eligible`.
   - **Dummy slots & score overrides:** Dummy walkover IDs (`99997`, `99999`) are nulled in `stg_tleague__rubbers` (kept in `dim_matches`, excluded from `fct_senior_singles_matches`). Verified forfeits, injury withdrawals, and upstream `tleague.jp` score typos are maintained in `dbt/seeds/tleague_match_score_overrides.csv` (`777:2` `WO`, `882:2` `DSQ`, `1152:4` `INJ`, `1244:4` `"11-5,11-5,11-5"`, `1262:2` `"11-10,11-6,6-11,10-11,11-8"`, `1357:2` `WO`), with a header-only stub in `.github/workflows/ci.yml`.
4. **Player reconciliation and image policy:**
   - `int_tleague_players` maps division `'M'`/`'W'` to canonical player gender `'M'`/`'F'` matching `marts.dim_players`.
   - `int_tleague_player_identity` resolves `manual_override` -> `manual_block` (`'NONE'`) -> `exact_name_country_dob` (unique same-gender match on folded tokens + IOC code + DOB) -> `source_only`. `warn_int_tleague_player_identity_unmatched_candidates` surfaces both exact-name matches and exact `gender + dob + country_code` pairs (catching romanization variants and kanji reading differences such as `30112` `Madoka Edahiro` / `Ai EDAHIRO` without ever auto-merging them).
   - `tleague__dim_players` keeps `head_shot` as `NULL` so scraped `tleague.jp` images are never exported or redistributed.
5. **Downstream warehouse utilities:**
   - `profile_overrides_sync.py`, `export_app_data.py` (`LAST_COLLECTED_SQL`), `summary.py`, `health_report.py`, and `Makefile` (`COLLECT_SOURCES`) include `tleague` alongside `wtt`, `ttbl`, and `ttbl_damen`.

## Consequences

**Positive**

- Adds `6` seasons (`2021-2022` to `2026-2027`), `712` finished ties (`784` scheduled ties including upcoming and `2` cancelled Jan 2024 Kanazawa ties `706`/`709`), `3,050` catalog rubbers (`3,045` played), `2,331` senior singles matches (`2,124` rating-eligible), `8,494` senior singles games (`10,254` total played games), and `257` compiled players (`258` raw IDs before 1 intra-league merge; `158` matched to WTT: `148` automatic + `10` manual overrides; `99` source-only) with `0` dbt warnings.
- Earlier-season fallback recovered `6` player profiles (`10133`, `10138`, `30004`, `30104`, `30112`, `30124`) whose latest season page was removed upstream, and `not_found` sentinels keep `players_pending` at `0`.
- Raw tie HTML (`180,983` rallies) is already archived locally for Pass 2 serve/receive analytics.

**Negative & Known Gaps**

- **Match-level sudden-death flag:** Regular-season best-of-5 rows store `advantage_per_game = 1` and `sudden_death_point = 11` (Games 1 to 4), even though Game 5 (`starts_at_6_6`) plays win-by-2.
- **Re-queue edge case:** If a previously landed `received_count = 1` player later plays a newer season and both that new season and every earlier fallback page disappear upstream, `land_players_chunk` preserves the old real row while `players_pending` re-queues the newer season without cooldown.
- **Unprofiled single-season players:** `9` players (`10135`, `10147`, `10153`, `10154`, `10155`, `30147`, `30148`, `30150`, `30151`) have no bio page on `tleague.jp` and carry Japanese display names with `NULL` `dob`/`country_code`/`hand`/`grip`/`style` until enriched via overrides.
