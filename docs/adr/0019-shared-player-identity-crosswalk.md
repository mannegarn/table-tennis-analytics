# 0019. Shared cross-league player identity crosswalk (`intermediate.int_player_identity`)

## Status

Accepted (December 2026). Extends ADR 0012 (adds bare `intermediate` schema for `dbt/models/intermediate/core/`). Supersedes the per-league `int_*_player_identity` crosswalk models in ADR 0016, ADR 0017, and ADR 0018. Extended by ADR 0020 (identity and profile overrides moved from CSV seeds to `corrections.*` / `staging_corrections` and `profile_overrides_sync.py` was replaced by `src/tt_stats/corrections/profile_keys.py`), ADR 0021 (adds `ettu` at anchor priority 4 plus `warn_int_player_identity_rejected_direct_wtt_ids`), ADR 0022 (adds `pl_superliga` at anchor priority 5 plus nullable `source_birth_year` for manual Review UI display), ADR 0023 (adds `mltt` at anchor priority 6, 100% manual WTT and cross-league matching), ADR 0024 (adds `jtta` at anchor priority 7 with 100% manual per-edition and cross-league matching plus a warn-only `name_ja` cross-league candidate branch), ADR 0025 (adds `uk` at anchor priority 8 with 100% manual WTT and cross-league matching), ADR 0026 (adds `china` at anchor priority 9 with `exact_name_country_dob` matching for `tabletennis.media` bios and `source_only` manual triage for Chinese-only `zh.wikipedia.org`, `takkyu-topic.com`, `xaviru.com`, and DOB-less `eleventabletennis.com` players), ADR 0027 (adds `sweden` at anchor priority 10 with `exact_name_country_dob` for `ttstat.se` profiles with DOB and IOC country plus manual triage for Pingisligan/SM merges and WTT links), ADR 0028 (adds `results_ittf` at anchor priority 11 with direct numeric `ittf_id` matching and rejected-ID gender-mismatch monitoring), ADR 0029 (adds `utt` at anchor priority 12 with 100% manual intra-UTT merges and WTT/cross-league matching), ADR 0030 (adds `ukraine` at anchor priority 13 with direct `ittf_id` matching from `ittf`/`ittf_youth` ratings links, Cyrillic slug Latinization, and manual triage for non-direct matches), ADR 0031 (adds `russia` at anchor priority 14 with ICAO Doc 9303 Cyrillic transliteration, region-verified `'RUS'` `exact_name_country_dob` matching, warn-only `dob` candidate surfacing for NULL-country foreign/CIS imports, and manual triage), ADR 0032 (adds `korea` at anchor priority 15 with Revised Romanization Hangul transliteration, strict `ksoc:*`/`kttp:*`/`kttp_card:*` key separation, exact-DOB `exact_name_country_dob` matching for KTTP players, and manual triage for KSOC birth-year players and `ksoc <-> kttp` links), and ADR 0033 (adds `spain` at anchor priority 16 with 100% manual returning-import merges, WTT links, and cross-league links over RFETM license IDs), ADR 0034 (adds `multisport` at anchor priority 17 with 100% manual intra-source merges and WTT/cross-league links over language-prefixed Wikipedia titles after filtering non-player redirects), ADR 0035 (adds `germany_dm` at anchor priority 18 with 100% manual per-edition merges and WTT/cross-league links), and ADR 0036 (adds `usa` at anchor priority 19 with persistent Omnipong IDs and 100% manual WTT/cross-league links).

## Context

Each domestic league (`ttbl`, `ttbl_damen`, `tleague`) previously owned its own `int_<league>_player_identity` model, override validation test, and unmatched-candidate warning test. Every league reconciled players only against `marts_wtt.dim_players`.

That per-league pattern had three structural problems before adding League #5 (ETTU):

1. **Non-WTT players competing in two domestic leagues were split:** A player without an `ittf_id` who played in both `ttbl_damen` and `tleague` received two separate `player_sk` hashes (`ttbl_damen|<id>` and `tleague|<id>`) and two separate Glicko-2 ratings.
2. **Duplicated WTT tokenization and test SQL:** WTT player name normalization (`normalize_player_name_tokens`) ran separately in each league's identity model, and each new league required copy-pasting another identity SQL file, override validator, and candidate warning query.
3. **Hardcoded profile-override sync:** `src/tt_stats/players/profile_overrides_sync.py` joined `marts.dim_players` to each league mart separately and could not promote a secondary league's `player_profile_overrides.csv` row onto a cross-league anchor.

## Decision

1. **One shared intermediate crosswalk (`intermediate.int_player_identity`):**
   - Create `dbt/models/intermediate/core/int_player_identity.sql`, materialized as a table in the bare `intermediate` schema (matching `dbt/models/marts/core/` -> `marts` in ADR 0012).
   - Union all compiled domestic league players (`int_ttbl_players`, `int_ttbl_damen_players`, `int_tleague_players`) into one standard shape (1 row per `(source_system, canonical_source_player_id)`), precompute normalized WTT name tokens once, and replace `int_ttbl_player_identity`, `int_ttbl_damen_player_identity`, and `int_tleague_player_identity`.
2. **Deterministic anchor priority (`dbt/macros/player_identity.sql`):**
   - `player_identity_sources()` and `player_identity_source_ranks()` define the single anchor priority order: WTT (`0`) -> `ttbl` (`1`) -> `ttbl_damen` (`2`) -> `tleague` (`3`) -> future leagues (`4+`).
   - WTT-matched players keep `player_sk = player_sk(ittf_id, ...)`. Non-WTT clusters across leagues share `source_player_sk(anchor_source_system, anchor_source_player_id)` without minting a separate internal ID table. Linking the cluster's anchor to an `ittf_id` later upgrades every member in the cluster to `ittf|<id>` automatically on the next `dbt build`.
3. **Priority-layered resolution and shared safety gate:**
   - Resolve leagues layer by layer (`resolved_layer_1` .. `resolved_layer_N`) driven by `player_identity_sources()`, eliminating recursive CTEs and ensuring multi-hop `manual_cross_league` + `exact_cross_league` chains stay exact across any number of leagues.
   - Automatic matching (both WTT `exact_name_country_dob` and cross-league `exact_cross_league_name_country_dob`) strictly requires exact non-null `(gender, sorted_tokens, IOC country, DOB)` passing a shared ambiguity gate (`exact_key_safety`: `<= 1` WTT player, `<= 1` player per domestic league, zero proven homonym conflicts) and 1-to-1 `(source_system, ittf_id)` and `(source_system, anchor)` uniqueness. Players are never merged automatically by name alone or by name and country.
   - The WTT side of every match is `intermediate_wtt.int_wtt_player_catalog` (added 2026-12-21): WTT match players plus the full WTT player directory (migration `033`), so a league player who never played a WTT event can still match by ITTF ID or by the exact key above. `marts.dim_players` still holds only players with matches.
   - `corrections.player_identity` (exposed as `staging_corrections.player_identity_overrides`, originally `dbt/seeds/player_identity_overrides.csv` before ADR 0020) keeps the same 6 logical override fields and supports:
     - `manual_override` (`target_ittf_id`)
     - `manual_block` (`target_ittf_id = 'NONE'`; blocks WTT auto-matching and WTT candidate warnings only, never blocks non-WTT cross-league linking, and never inherits an `ittf_id` directly or transitively)
     - Intra-source merges (`target_source_system = source_system`)
     - `manual_cross_league` anchor links (`target_source_system <> source_system`, pointing strictly to a higher-priority league)
     - `manual_cross_league_block` (`target_source_system = 'NONE'`, `target_source_player_id = 'NONE'`; may combine with `target_ittf_id = 'NONE'` to silence both WTT and cross-league warnings for non-WTT homonyms)
4. **Shared validation and cluster-level candidate warnings:**
   - Replace the 6 per-league identity tests with 4 shared tests in `dbt/tests/`:
     - `assert_int_player_overrides_valid.sql` (validates every active row in `staging_corrections.player_identity_overrides`, including lowercase canonical source names, strict anchor direction, no self-loops/chains, and matching genders)
     - `assert_int_player_identity_conflicts.sql` (asserts cluster consistency, cross-league gender agreement on shared `player_sk`, WTT-block isolation, anchor vs secondary WTT agreement, and zero silent splits on unambiguous exact keys)
     - `warn_int_player_identity_unmatched_candidates.sql` (cluster-level WTT candidates across all non-WTT, non-WTT-blocked clusters on exact tokens, `(dob, country)`, or same-country fuzzy/subset names via `fuzzystrmatch` migration `035`, backfilling DOB/country/`name_ja` from linked members and excluding ITTF IDs already claimed in any league belonging to the cluster)
     - `warn_int_player_identity_cross_league_candidates.sql` (cluster-level non-WTT exact-token, `(dob, country)`, and same-country fuzzy/subset pairs across non-overlapping leagues, excluding cross-league-blocked clusters)
5. **Downstream models, profile sync, and `Makefile` selectors:**
   - All 7 downstream league models (`int_*_senior_singles`, `*__dim_players`, `ttbl__fct_scoring_updates`) filter `int_player_identity` by `source_system`, and each league `dim_players` applies anchor-keyed and self-keyed `player_profile_overrides`.
   - `src/tt_stats/corrections/profile_keys.py` (`make corrections-sync-profile-keys`, replacing `profile_overrides_sync.py` in ADR 0020) promotes active non-ITTF rows in `corrections.player_profile` onto their resolved cross-league anchor or `ittf_id` using live `intermediate.int_player_identity` and auto-discovered `int_<league>_player_id_map` tables, and never logs exact birth dates.
   - `src/tt_stats/summary.py` includes `"intermediate"`, `"corrections"`, and `"staging_corrections"` in `WAREHOUSE_SCHEMAS`.
   - `make dbt-wtt` includes `path:seeds`, `path:models/staging/corrections`, and `int_player_identity+` so WTT debuts and override edits propagate to all domestic league marts and `marts.dim_players`.

## Consequences

**Positive**

- Non-WTT players who play in multiple leagues can now share one deterministic `player_sk` and one unified Glicko-2 rating, and automatically upgrade to `ittf|<id>` if they later debut in WTT.
- Onboarding a new league (such as ETTU) adds one entry to `dbt/macros/player_identity.sql`, one `UNION ALL` branch to `int_player_identity.sql`, and raw/canonical ID unions to `assert_int_player_overrides_valid.sql`, with zero duplicated crosswalk or candidate-warning SQL.
- Surfaces live cross-league non-WTT candidates cleanly (currently `2` pairs between `ttbl_damen` and `tleague`: `Haruna Sugita` and `Mingyang Sun` / `Sun Mingyang`).
- Preserves exact `642/642` `player_sk` parity across `ttbl` (`196`), `ttbl_damen` (`188`), and `tleague` (`258`).

**Negative**

- `int_player_identity` depends on all domestic `int_<league>_players` models, so `make dbt-ttbl`, `make dbt-ttbl-damen`, `make dbt-tleague`, and `make dbt-wtt` now rebuild downstream league marts (including `ttbl__fct_scoring_updates`) whenever any league's player list or WTT players change.
- `dbt/models/intermediate/core/int_player_identity.sql` is larger than the old per-league files, requiring `large_file_skip_byte_limit = 60000` in `.sqlfluff` so SQLFluff continues linting it.
