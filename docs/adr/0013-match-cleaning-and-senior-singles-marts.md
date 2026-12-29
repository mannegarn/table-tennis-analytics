# 0013. Match cleaning, team-tie rubber unification, and senior singles marts

## Status

Accepted (November 2026). Extended by ADR 0017, ADR 0018, ADR 0020 (format and score overrides moved from CSV seeds to `corrections.*` / `staging_corrections`), ADR 0021 (`ettu` Golden Match, 1-game `fixed_3_games`, and 6-point decider rules), ADR 0022 (`pl_superliga` 6 scoring regimes, `decider_game_rule`, and 6-point decider bagel detection), ADR 0023 (`mltt` `fixed_3_games` with 10-10 Golden Point, cross-gender isolation in `marts_mltt`, and Golden Game team tie results), ADR 0024 (`jtta` All-Japan individual tournament Bo5/Bo7 progression, double walkovers, and cascade bye catalog rows), ADR 0025 (`uk` British League Premier entrant-ID side matching, open-gender Senior Premier cross-gender isolation, and team-forfeit catalog rows), ADR 0026 (`china` multi-upstream Tier A/B senior singles and 2026 CTTSL `fixed_3_games` rules), ADR 0027 (`sweden` Pingisligan & Bordtennis-SM dual-upstream staging, team-level walkovers, `Okänd` unknown-player isolation, and SBTF Stupa round-name classification), ADR 0028 (`results_ittf` Bornan static JSON staging, senior able-bodied ODF key filtering, and `TTE3412` first-to-8-games `fixed_3_games` team ties), ADR 0029 (`utt` `fixed_3_games` with 10-10 Golden Point, truncated `<3`-game playoff clinchers, fixed-slot gender inference, rubber-frame tie header alignment, and missing-player rubber quarantine), ADR 0030 (`ukraine` Tier B set-score-only senior singles, paired event grouping, mathematical Olympic round mapping, null-player rubber quarantine, and `allow_game_scores` override guard), ADR 0031 (`russia` dual-portal PLNT + FNTR Tier A staging, `decider_game_rule = 'first_to_7_sd'` 7-point sudden-death deciders, group-vs-KO anti-join deduplication, FNTR date-window clamping, and null-player forfeit quarantine), ADR 0032 (`korea` dual-portal KSOC + KTTP Tier A senior singles, `decider_game_rule = 'first_to_6_deuce'` 6-point win-by-2 deciders, UTC+9 midday anchoring, and empty-slot catalog quarantine), and ADR 0033 (`spain` Superdivisión Masculina & Femenina Tier A staging with `jornada` and `2025-2026` `player_reconstruct` dual collection modes, `<td class='tdacta'>` ABC/XYZ side alignment, `3-3` team draw support, and `2021-2023` Women's doubles catalog rows), ADR 0034 (`multisport` MediaWiki nested-brace staging for multi-sport games and pre-2025 European Majors with mixed Tier A/B senior singles, team doubles catalog rows, and midday event-local timezone anchoring), ADR 0035 (`germany_dm` DTTB MKTT static HTML/XML staging for straight KO-32 and TT-Finals group + KO-16 senior singles), and ADR 0036 (`usa` Omnipong classic-ASP CP1252 staging with signed loser-point score expansion, ASP bare-zero disambiguation, majority-mode `best_of` across Stage 1 RR and Stage 2 KO, and Stage 1 RR qualifying mart exclusion).

## Context

WTT match records arrive with several upstream structural quirks that must be solved consistently before any rating (Glicko-2) or match/set analytics run:

1. **Split match sources:** Standalone matches live in `staging_wtt.stg_match_entries` + `stg_match_details`, whereas team-tie rubbers live inside `teamParentData.extended_info.matches` and are unpacked into `staging_wtt.stg_team_match_rubbers`.
2. **Multiple upstream score fields:** Payloads carry `overallScores`, `resultOverallScores`, `resultsGameScores`, and `comp_1_scores` / `comp_2_scores`. Live inspection of WTT's `PostMatchCenter` frontend confirmed WTT renders `overallScores` and `resultsGameScores` (stripping `0-0` padding).
3. **Represented association vs. birth country:** `marts_wtt.dim_players.country_code` records birth nationality, whereas match-time `playerOrgCode` / `organization_code` records the association the player represented.
4. **Format & score defects:** Tokyo 2020 (`2345`) omits `bestOfXGames` on both individual (`best_of_7`) and team-tie (`best_of_5`) matches; Paris 2024 (`2603`) misreports individual singles as `best_of_5`; Mixed Team World Cup (`2860`, `2979`) uses `fixed_3_games` rubbers that stop early once a team reaches 8 cumulative games; ~45 matches freeze `resultsGameScores` mid-game while `comp_1_scores` / `comp_2_scores` hold the finished score; and Event `2615` team rubbers contain 10 unlabelled `BYE` rows plus copy-pasted wrong-person player IDs on rubbers 4 and 5.
5. **Unprofiled players:** WTT's `GetPlayers` endpoint returns `{"Result": []}` for a small number of match players (e.g. `137357` `REYEMI Ahmed Salem`).

## Decision

1. **Canonical score & outcome model (`intermediate_wtt.int_wtt_senior_singles` & `int_wtt_senior_singles_games`):**
   - Use `overall_scores` and `results_game_scores` (with `0-0` padding stripped while preserving 1-based `game_number` slots) as the primary score source.
   - Apply two explicit, auditable override tables (originally CSV seeds, moved to `corrections.*` and exposed via `staging_corrections` views in ADR 0020):
     - `match_format_overrides` (`corrections.wtt_match_format`, scoped by `is_team_rubber`, `discipline`, `round_code`, and `document_code`).
     - `match_score_overrides` (`corrections.wtt_match_score`, verified per-match fixes for frozen/corrupted upstream scores).
   - Keep `games_won_*` and `points_won_*` populated for `played` and `draw` matches (`2-2` draws leave `winner_*` / `loser_*` `NULL` with `is_rating_eligible = true`) and `NULL` for default results (`WO`, `INJ`, `RET`, `DSQ`, `DNS`, with `is_rating_eligible = false`).
   - Exclude unplayed team dead rubbers (`overall_scores` NULL or `0-0` without a default suffix), `BYE` rubbers, and Event `2615` R4/R5 rubbers from senior singles facts.
2. **Mart split & naming (`marts_wtt` & `marts`):**
   - `dim_matches` (`205k+` rows) retains the full WTT catalog (including youth, Para, doubles, `LIVE`, and detail-less entries) with reconciled parent/child team rounds so 100% of `marts_wtt.fct_match_commentary.match_sk` (`6.91M` rows) resolves with zero orphans.
   - `fct_senior_singles_matches` (1 row per match) and `fct_senior_singles_games` (1 row per played/drawn game with unsigned `point_margin`) scope strictly to `OFFICIAL` senior able-bodied `men`/`women` singles.
   - `p1_country_code` / `p2_country_code` use `coalesce(match_player_org, dim_players.organization_code)` (represented association, never birth nationality).
3. **Player FK integrity (`wtt__dim_players`):**
   - Add `has_wtt_profile` (`boolean`) and auto-generate minimal stub rows (`has_wtt_profile = false`) for any non-team match player missing from `stg_wtt_players`, plus numeric `comp_1_id` / `comp_2_id` fallback on standalone singles.

## Consequences

**Positive**

- Zero score anomalies (`has_score_anomaly = false`) and zero invalid game scores across all 34,140 senior singles matches and 133,151 games, backed by strict `error` tests and `warn`-level upstream drift monitors.
- 100% FK integrity from `fct_senior_singles_matches`, `fct_senior_singles_games`, and `marts_wtt.fct_match_commentary` (`marts.fct_match_commentary_wtt`) into `dim_matches`, `dim_events`, and `dim_players`.
- `marts.*` exposes stable unified views (`dim_events`, `dim_players`, `dim_matches`, `fct_senior_singles_matches`, `fct_senior_singles_games`, `fct_match_commentary_wtt`, plus `fct_scoring_updates_ttbl`) ready for future league `UNION ALL` branches.

**Negative**

- New non-standard tournament formats (e.g. future Mixed Team World Cups `3263` / `3378`) or upstream scoreboard freezes require adding rows via `make review-ui` into `corrections.wtt_match_format` or `corrections.wtt_match_score`; `warn` tests surface these automatically without blocking `make dbt-run`.
