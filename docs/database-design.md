# Database & Multi-Source Warehouse Design

This document describes the schema layout, surrogate keys, match data rules, and how sources are combined. Current sources are **WTT + ITTF enrichment + ITTF tournament results (`results_ittf`, regional/continental championships, cups, qualifiers, and multi-sport games via `results.ittf.com`) + Multi-sport games and pre-2025 European majors (`multisport`, Asian Games, Commonwealth Games, European Games, Summer Universiade, 2020-2024 European Championships, and 2021-2024 Europe Top 16 via `en.wikipedia.org` and `de.wikipedia.org`) + German TTBL (Men's 1. Bundesliga & DTTB-Pokal Herren, with click-TT fallback for 2023-2024 playoffs) + German 1. Bundesliga Damen & DTTB-Pokal Damen (`ttbl_damen`) + Japan Nojima T.League (`tleague`, Men's & Women's) + ETTU (`ettu`, European Individual & Team Championships, Europe Top 16, Champions League & Europe Cup) + Polish LOTTO Superliga Men & Ekstraklasa Women (`pl_superliga`) + USA Major League Table Tennis (`mltt`, Men's & Women's) + All-Japan Table Tennis Championships (`jtta`, Men's & Women's Singles) + UK competitions (`uk`, British Clubs League Premier Division and English Senior National Championships 2022-2026 via `british.ttleagues.com` and TTE's licensed WTT Azure API Gateway; 2026 Friday qualifying excluded from unified marts per `docs/mart-exclusions.md`, ADR 0025 & ADR 0041) + Chinese domestic competitions (`china`, National Games of China, All-China Championships, and Chinese Super League) + Swedish competitions (`sweden`, Pingisligan Herrar & Damer and Bordtennis-SM) + India Ultimate Table Tennis (`utt`, Seasons 6+ mixed-team franchise league) + Ukrainian senior competitions (`ukraine`, Super League, National Championships, Ukrainian Cup, Super Cup & Super League Qualifiers, Tier B set scores via `ua-tabletennis.com`) + Russian senior competitions (`russia`, PLNT Premier & Super League plus FNTR national flagship events in raw/source marts; only elite events enter unified marts, see [`docs/mart-exclusions.md`](mart-exclusions.md), Tier A via `plnt.ttfr.ru/api/` and `ttfr.ru/api/fntr/`) + South Korean senior competitions (`korea`, KSOC national tournaments plus KTTP Pro League, Tier A via `result.sports.or.kr/TT/` and `www.kttp.kr`) + Spanish Superdivisión (`spain`, Superdivisión Masculina & Femenina / Liga Iberdrola, Tier A via `resultados.rfetm.es`) + German National Championships (`germany_dm`, 89th-94th Deutsche Meisterschaften, Tier A via `tischtennis.de/fileadmin/mktt/`, ADR 0035) + USA National Championships & US Open (`usa`, 12 editions 2021-2026, Tier A via `omnipong.com`, Stage 1 RR excluded from unified marts per `docs/mart-exclusions.md`, ADR 0036)**, and every mart is ready for future national/team leagues (France Pro A).

The reasons for big choices are in [`docs/adr/`](adr/README.md). If this document and the code disagree, check which is right before changing either.

---

## 1. Schema & Folder Separation (`level_source` Everywhere)

Both **Postgres schemas** and **dbt model folders** strictly follow **`level_source`** (layer first, source second). Each source/league owns its own isolated vertical slice, with unified `marts` views ("marts of marts") and downstream `analytics` tables on top:

| Layer | Postgres Schema (`level_source`) | dbt Folder (`level/source`) | Materialization | Purpose |
|---|---|---|---|---|
| **Raw / Landing** | `ingest_wtt`, `ingest_ittf`, `ingest_ttbl`, `ingest_ttbl_damen`, `ingest_tleague`, `ingest_ettu`, `ingest_pl_superliga`, `ingest_mltt`, `ingest_jtta`, `ingest_uk`, `ingest_china`, `ingest_sweden`, `ingest_results_ittf`, `ingest_utt`, `ingest_ukraine`, `ingest_russia`, `ingest_korea`, `ingest_spain`, `ingest_multisport`, `ingest_germany_dm`, `ingest_usa`, *(future)* `ingest_pro_a` | *(Python collectors + `db/migrations/`)* | Tables & pending views | Raw API/Next.js/Remix/HTML/Bornan/Strapi/MediaWiki/MKTT/Omnipong JSONB payloads (plus TOASTed `raw_html` in `ingest_tleague.matches_raw`, `ingest_ttbl_damen.clicktt_groups_raw`, and `ingest_ttbl_damen.clicktt_matches_raw`, `raw_wikitext` in `ingest_multisport.pages_raw`, and click-TT JSONB in `ingest_ttbl.clicktt_matches_raw`), operational `_unpacked` tables and `archived_results_fetches` (`ingest_wtt`), target inventories (`ingest_ttbl.gameday_targets`, `ingest_ttbl_damen.group_targets`, `ingest_tleague.season_targets`, `ingest_ettu.event_targets` & `category_targets`, `ingest_pl_superliga.league_targets`, `ingest_mltt.season_targets` & `schedule_targets`, `ingest_jtta.edition_targets` & `timetable_targets`, `ingest_uk.division_targets` & `nationals_event_targets`, `ingest_china.event_targets`, `ingest_sweden.ttstat_season_targets`, `sbtf_event_targets` & `sbtf_category_targets`, `ingest_results_ittf.event_targets`, `ingest_utt.season_targets`, `ingest_ukraine.tournament_targets`, `ingest_russia.plnt_targets`, `fntr_event_targets` & `fntr_discipline_targets`, `ingest_korea.ksoc_event_targets`, `ksoc_division_targets` & `kttp_competition_targets`, `ingest_spain.division_targets`, `team_targets` & `listapar_week_targets`, `ingest_multisport.event_targets`, `ingest_germany_dm.edition_targets` & `draw_targets`, `ingest_usa.tournament_targets` & `draw_targets`), pending-queue views, and per-source `ingest_runs` / cooldown views. |
| **Corrections** | `corrections` | *(Python `src/tt_stats/corrections/` + `review_ui/` + `db/migrations/032`)* | Tables & triggers | Migration-owned manual overrides (`player_identity`, `player_profile`, `event_sponsor`, `wtt_match_score`, `wtt_match_format`, `league_match_score`), warning dismissals (`dismissal`), and append-only DOB-redacting `change_log` ([ADR 0020](adr/0020-postgres-corrections-and-local-review-ui.md)). Backed up atomically to `data/corrections/snapshot.json`. |
| **Seeds** | `seeds` | `dbt/seeds/` | Tables | Static reference lookup CSVs (5 files) auto-loaded on `make dbt-build` / `make dbt-run`. |
| **Staging** | `staging_corrections`, `staging_wtt`, `staging_ittf`, `staging_ttbl`, `staging_ttbl_damen`, `staging_tleague`, `staging_ettu`, `staging_pl_superliga`, `staging_mltt`, `staging_jtta`, `staging_uk`, `staging_china`, `staging_sweden`, `staging_results_ittf`, `staging_utt`, `staging_ukraine`, `staging_russia`, `staging_korea`, `staging_spain`, `staging_multisport`, `staging_germany_dm`, `staging_usa`, *(future)* `staging_<league>` | `dbt/models/staging/corrections/`, `dbt/models/staging/wtt/`, `dbt/models/staging/ittf/`, `dbt/models/staging/ttbl/`, `dbt/models/staging/ttbl_damen/`, `dbt/models/staging/tleague/`, `dbt/models/staging/ettu/`, `dbt/models/staging/pl_superliga/`, `dbt/models/staging/mltt/`, `dbt/models/staging/jtta/`, `dbt/models/staging/uk/`, `dbt/models/staging/china/`, `dbt/models/staging/sweden/`, `dbt/models/staging/results_ittf/`, `dbt/models/staging/utt/`, `dbt/models/staging/ukraine/`, `dbt/models/staging/russia/`, `dbt/models/staging/korea/`, `dbt/models/staging/spain/`, `dbt/models/staging/multisport/`, `dbt/models/staging/germany_dm/`, `dbt/models/staging/usa/`, `dbt/models/staging/<league>/` | Views for active corrections (`staging_corrections`), thin models (`staging_ittf`), and large play-by-play logs (`stg_match_commentary`, `stg_tleague__rallies`); **incremental table** by `match_id` using `source_ingested_at` for `stg_ttbl__scoring_updates` (run `--full-refresh` if `stg_ttbl__rubbers` deduplication changes); **tables for other JSONB models** (`staging_wtt`, `staging_ttbl`, `staging_ttbl_damen`, `staging_tleague`, `staging_ettu`, `staging_pl_superliga`, `staging_mltt`, `staging_jtta`, `staging_uk`, `staging_china`, `staging_sweden`, `staging_results_ittf`, `staging_utt`, `staging_ukraine`, `staging_russia`, `staging_korea`, `staging_spain`, `staging_multisport`, `staging_germany_dm`, `staging_usa`) | 1:1 with raw entities and active `corrections.*` rows: type casting, trimming, null normalization, column pruning, rubber/set/game/rally unpacking (`stg_ttbl__*`, `stg_ttbl_damen__*`, `stg_tleague__*`, `stg_ettu__*`, `stg_pl_superliga__*`, `stg_mltt__*`, `stg_jtta__*`, `stg_uk__*`, `stg_china__*`, `stg_sweden__*`, `stg_results_ittf__*`, `stg_utt__*`, `stg_ukraine__*`, `stg_russia__*`, `stg_korea__*`, `stg_spain__*`, `stg_multisport__*`, `stg_germany_dm__*`, `stg_usa__*`), and parsing of codes embedded in IDs. |
| **Intermediate** | `intermediate_wtt`, `intermediate`, `intermediate_ttbl`, `intermediate_ttbl_damen`, `intermediate_tleague`, `intermediate_ettu`, `intermediate_pl_superliga`, `intermediate_mltt`, `intermediate_jtta`, `intermediate_uk`, `intermediate_china`, `intermediate_sweden`, `intermediate_results_ittf`, `intermediate_utt`, `intermediate_ukraine`, `intermediate_russia`, `intermediate_korea`, `intermediate_spain`, `intermediate_multisport`, `intermediate_germany_dm`, `intermediate_usa`, *(future)* `intermediate_<league>` | `dbt/models/intermediate/`, `dbt/models/intermediate/core/`, `dbt/models/intermediate/ttbl/`, `dbt/models/intermediate/ttbl_damen/`, `dbt/models/intermediate/tleague/`, `dbt/models/intermediate/ettu/`, `dbt/models/intermediate/pl_superliga/`, `dbt/models/intermediate/mltt/`, `dbt/models/intermediate/jtta/`, `dbt/models/intermediate/uk/`, `dbt/models/intermediate/china/`, `dbt/models/intermediate/sweden/`, `dbt/models/intermediate/results_ittf/`, `dbt/models/intermediate/utt/`, `dbt/models/intermediate/ukraine/`, `dbt/models/intermediate/russia/`, `dbt/models/intermediate/korea/`, `dbt/models/intermediate/spain/`, `dbt/models/intermediate/multisport/`, `dbt/models/intermediate/germany_dm/`, `dbt/models/intermediate/usa/` | Tables | Source-scoped enrichment, intra-league player compilation (`int_<league>_player_id_map`, `int_<league>_players`), the shared cross-league player identity crosswalk (`intermediate.int_player_identity`, ADR 0019), and match-cleaning models (`int_event_equipment_sponsors`, `int_wtt_senior_singles*`, `int_ttbl_senior_singles*`, `int_ttbl_damen_senior_singles*`, `int_tleague_senior_singles*`, `int_ettu_senior_singles*`, `int_pl_superliga_senior_singles*`, `int_mltt_senior_singles*`, `int_jtta_senior_singles*`, `int_uk_senior_singles*`, `int_china_senior_singles*`, `int_sweden_senior_singles*`, `int_results_ittf_senior_singles*`, `int_utt_senior_singles*`, `int_ukraine_senior_singles`, `int_russia_senior_singles*`, `int_korea_senior_singles*`, `int_spain_senior_singles*`, `int_multisport_senior_singles*`, `int_germany_dm_senior_singles*`, `int_usa_senior_singles*`). |
| **Source Marts** | `marts_wtt`, `marts_ittf` *(view)*, `marts_ttbl`, `marts_ttbl_damen`, `marts_tleague`, `marts_ettu`, `marts_pl_superliga`, `marts_mltt`, `marts_jtta`, `marts_uk`, `marts_china`, `marts_sweden`, `marts_results_ittf`, `marts_utt`, `marts_ukraine`, `marts_russia`, `marts_korea`, `marts_spain`, `marts_multisport`, `marts_germany_dm`, `marts_usa`, *(future)* `marts_<league>` | `dbt/models/marts/wtt/`, `dbt/models/marts/ittf/`, `dbt/models/marts/ttbl/`, `dbt/models/marts/ttbl_damen/`, `dbt/models/marts/tleague/`, `dbt/models/marts/ettu/`, `dbt/models/marts/pl_superliga/`, `dbt/models/marts/mltt/`, `dbt/models/marts/jtta/`, `dbt/models/marts/uk/`, `dbt/models/marts/china/`, `dbt/models/marts/sweden/`, `dbt/models/marts/results_ittf/`, `dbt/models/marts/utt/`, `dbt/models/marts/ukraine/`, `dbt/models/marts/russia/`, `dbt/models/marts/korea/`, `dbt/models/marts/spain/`, `dbt/models/marts/multisport/`, `dbt/models/marts/germany_dm/`, `dbt/models/marts/usa/`, `dbt/models/marts/<league>/` | Tables (`wtt__fct_match_commentary` and `wtt__fct_player_match_point_stats` are **incremental** by `match_sk` using `source_ingested_at`; `wtt__fct_player_match_point_stats` also diffs against `match_players` and deletes newly ineligible matches so score/format edits and undos propagate on normal builds; run `--full-refresh` after `action_types.csv` or `result_types.csv` edits; views for lightweight enrichment like `marts_ittf`) | Clean, source-scoped business entities (`dim_events`, `dim_players`, `dim_matches`, `fct_senior_singles_matches`, `fct_senior_singles_games`, `fct_player_match_point_stats`, `fct_match_commentary`, `fct_scoring_updates`; `marts_ittf.dim_player_profiles`). |
| **Unified Marts** | `marts` | `dbt/models/marts/core/` | **Views** (`mart_metadata` and `fct_team_rubber_results` as tables) | "Marts of marts": combines `marts_wtt`, `marts_ttbl`, `marts_ttbl_damen`, `marts_tleague`, `marts_ettu`, `marts_pl_superliga`, `marts_mltt` (excluding MLTT cross-gender rubbers), `marts_jtta` (main draw only), `marts_uk` (excluding UK Senior Premier cross-gender rubbers and 2026 English Nationals Friday qualifying), `marts_china`, `marts_sweden`, `marts_results_ittf`, `marts_utt`, `marts_ukraine` (Super League & Super Cup only, Tier B set scores), `marts_russia` (elite 3 only), `marts_korea` (KTTP Pro League, President's Cup & Jongbyeol main draws), `marts_spain`, `marts_multisport` (Tier A + Tier B), `marts_germany_dm`, and `marts_usa` (Stage 2 knockout main draws) into `marts.dim_events`, `dim_players`, `dim_matches`, `fct_senior_singles_matches`, `fct_senior_singles_games`, `fct_player_match_point_stats`, `fct_match_commentary_wtt`, and `fct_scoring_updates_ttbl`, plus `marts.mart_metadata`. See [`docs/mart-exclusions.md`](mart-exclusions.md). |
| **Analytics** | `analytics` | *(Python `tt-glicko-build` + `db/migrations/019`-`026`, `060`)* | Tables | Downstream sequential Glicko-2 ratings (`fct_glicko_match_ratings`, `fct_table_type_glicko_match_ratings`, `fct_glicko_set_ratings`, `fct_glicko_point_ratings`, `fct_category_glicko_ratings`), `dim_table_brands`, and `glicko_run_metadata`. |

> **dbt note - schema names**: Set `+schema:` per folder in `dbt_project.yml` and use `dbt/macros/generate_schema_name.sql` so dbt writes to `staging_wtt`, `staging_ttbl`, `intermediate_wtt`, `intermediate`, `intermediate_ttbl`, `marts_wtt`, `marts_ttbl`, `marts`, etc. literally instead of prefixing them with the profile schema. The macro returns `target.schema` when no custom schema is set and `custom_schema_name | trim` otherwise. The profile's default schema is `dbt_default`; every model sets `+schema`, so that schema stays empty (asserted by `assert_dbt_default_schema_empty`).

> **dbt note - model names must be unique project-wide.** dbt resolves `ref('dim_events')` by file name, regardless of schema, so `marts/wtt/dim_events.sql`, `marts/ttbl/dim_events.sql`, and `marts/core/dim_events.sql` cannot share filenames. Source-scoped marts use `<source>__<name>.sql` (`wtt__dim_events.sql`, `ttbl__dim_events.sql`) with `config(alias='<name>')`, while unified models live in `dbt/models/marts/core/` (`dim_events.sql`, `dim_players.sql`, `dim_matches.sql`, `fct_senior_singles_matches.sql`, `fct_senior_singles_games.sql`, `fct_player_match_point_stats.sql`, `fct_match_commentary_wtt.sql`, `fct_scoring_updates_ttbl.sql`, `mart_metadata.sql`).

> **dbt note - sources**: name dbt sources after the source system: `source('wtt', 'match_details_raw')` reads `ingest_wtt`, `source('ittf', 'ittf_player_profiles')` reads `ingest_ittf`, `source('ttbl', 'matches_raw')` reads `ingest_ttbl`, `source('ttbl_damen', 'matches_raw')` reads `ingest_ttbl_damen`, `source('tleague', 'matches_raw')` reads `ingest_tleague`, `source('ettu', 'category_matches_raw')` reads `ingest_ettu`, `source('pl_superliga', 'matches_raw')` reads `ingest_pl_superliga`, `source('mltt', 'matches_raw')` reads `ingest_mltt`, `source('jtta', 'matches_raw')` reads `ingest_jtta`, `source('uk', 'matches_raw')` reads `ingest_uk`, `source('china', 'events_raw')` reads `ingest_china`, `source('sweden', 'ttstat_matches_raw')` reads `ingest_sweden`, `source('results_ittf', 'day_matches_raw')` reads `ingest_results_ittf`, `source('utt', 'matches_raw')` reads `ingest_utt`, `source('ukraine', 'tournaments_raw')` reads `ingest_ukraine`, `source('russia', 'plnt_results_raw')` reads `ingest_russia`, `source('korea', 'ksoc_matches_raw')` reads `ingest_korea`, `source('spain', 'jornadas_raw')` reads `ingest_spain`, `source('multisport', 'pages_raw')` reads `ingest_multisport`, `source('germany_dm', 'draws_raw')` reads `ingest_germany_dm`, and `source('usa', 'draws_raw')` reads `ingest_usa`.

> **dbt note - sqlfluff** cannot see custom macros unless `.sqlfluff` has `[sqlfluff:templater:jinja] load_macros_from_path = dbt/macros`.

---

### Raw-layer control tables

- **`ingest_wtt.ingest_runs`, `ingest_ttbl.ingest_runs`, `ingest_ttbl_damen.ingest_runs`, `ingest_tleague.ingest_runs`, `ingest_ettu.ingest_runs`, `ingest_pl_superliga.ingest_runs`, `ingest_mltt.ingest_runs`, `ingest_jtta.ingest_runs`, `ingest_uk.ingest_runs`, `ingest_china.ingest_runs`, `ingest_sweden.ingest_runs`, `ingest_results_ittf.ingest_runs`, `ingest_utt.ingest_runs`, `ingest_ukraine.ingest_runs`, `ingest_russia.ingest_runs`, `ingest_korea.ingest_runs`, `ingest_spain.ingest_runs`, `ingest_multisport.ingest_runs`, `ingest_germany_dm.ingest_runs`, & `ingest_usa.ingest_runs`**: append-only records of every fetch attempt (success or failure), local to each scraped source. The `endpoint` column names the route/endpoint (e.g. `wtt_eventcalendar`, `wtt_archived_results`, `wtt_player_directory`, `ttbl_gameday`, `ttbl_match`, `ttbl_player`, `ttbl_damen_group`, `ttbl_damen_match`, `ttbl_damen_clicktt_group`, `ttbl_damen_clicktt_match`, `tleague_schedule`, `tleague_match`, `tleague_player`, `ettu_category_matches`, `ettu_event_participants`, `pl_superliga_schedule`, `pl_superliga_match`, `pl_superliga_team`, `pl_superliga_player`, `mltt_schedule_matches`, `mltt_match_result`, `jtta_timetable`, `jtta_matches`, `uk_division_matches`, `uk_match_card`, `uk_nationals_event_name`, `uk_nationals_official_results`, `uk_nationals_match_card`, `china_zhwiki_page`, `china_ttmedia_event`, `china_ttmedia_player`, `china_takkyu_topic`, `china_xaviru`, `china_eleven`, `sweden_ttstat_season`, `sweden_ttstat_match`, `sweden_ttstat_player`, `sweden_sbtf_category_matches`, `sweden_sbtf_event_participants`, `results_ittf_day_matches`, `utt_fixtures`, `utt_match_center`, `ukraine_tournament`, `ukraine_player_overview`, `russia_plnt_results`, `russia_fntr_details`, `russia_fntr_participants`, `russia_fntr_schedule`, `russia_fntr_game_page`, `russia_fntr_player_meetings`, `russia_fntr_player`, `korea_ksoc_tournaments`, `korea_ksoc_divisions`, `korea_ksoc_schedule`, `korea_ksoc_match`, `korea_ksoc_roster`, `korea_kttp_competitions`, `korea_kttp_results`, `korea_kttp_teams`, `korea_kttp_player`, `spain_discover`, `spain_jornada`, `spain_team`, `spain_rankings`, `spain_listapar`, `spain_player_history`, `multisport_wiki_page`, `germany_dm_starters`, `germany_dm_schedule`, `germany_dm_draw`, `usa_discover`, `usa_summary`, `usa_roster`, `usa_draw`). Each schema's `ingest_run_cooldowns` view layers exponential retry backoff (`1h`, `4h`, `24h`, `7d`) over recent failures. ITTF profiles come from a CSV seed and have no run history; future scraped leagues add `ingest_<league>.ingest_runs`.
- **`ingest_wtt.player_directory_raw` & `ingest_wtt.player_directory_pending`** (migration `033_wtt_player_directory.sql`) - full WTT TTU Connect `/Players/GetPlayers` directory (1 row per `player_id`, 57,688 players), kept separate from `ingest_wtt.player_details_raw` so the 90-day per-player refresh queue stays scoped to match players and manual overrides. Collected in chunked pages via `make player-directory-collect` (wired into `make collect-wtt`) on a derived weekly Monday 00:00 UTC reset (`player_directory_pending`, ADR 0005; pass `FORCE=1` to run any day). Unpacked into `staging_wtt.stg_wtt_player_directory` and combined with `marts_wtt.dim_players` in `intermediate_wtt.int_wtt_player_catalog` for identity matching, Review UI lookup, and `marts.dim_players` enrichment without adding unplayed players to `marts.dim_players`.
- **`ingest_wtt.archived_results_fetches` & `ingest_wtt.archived_results_pending`** (migrations `029_archived_results.sql` and `031_wtt_polling_and_archive_polish.sql`) - tracks per-event fetches of WTT's static `/websitearchivedresults/{event_id}/officialresult/officialresult.json` archive used by `make match-details-archived-collect` to recover unlanded (`NULL`), `404`/`{}`, and non-`'OFFICIAL'` `wtt_matchcentre` rows in `ingest_wtt.match_details_raw` (`source = 'wtt_archived_results'`, accelerated by partial indexes `match_details_raw_event_404_idx` and `match_details_raw_non_official_idx`) without ever overwriting existing `'OFFICIAL'` `200` rows. `WttClient.fetch_match_entries` also falls back to `/websitecacheddata/{event_id}/officialresult/officialresult_minimal.json` when `GetOfficialResult` returns HTTP `500` on archived events.
- **`public.schema_version`**: the migration ledger (version, checksum, applied_at). Migrations are one numbered sequence for the whole database, so there is one ledger, and it belongs to no source. Migrations create `ingest_wtt`, `ingest_ittf`, `ingest_ttbl`, `ingest_ttbl_damen`, `ingest_tleague`, `ingest_ettu`, `ingest_pl_superliga`, `ingest_mltt`, `ingest_jtta`, `ingest_uk`, `ingest_china`, `ingest_sweden`, `ingest_results_ittf`, `ingest_utt`, `ingest_ukraine`, `ingest_russia`, `ingest_korea`, `ingest_spain`, `ingest_multisport`, `ingest_germany_dm`, `ingest_usa`, `corrections`, and `analytics` themselves, so a freshly created test database needs no bootstrap script.

> **Presentation layer:** The Streamlit presentation layer reads 11 of the 13 Zstandard-compressed Parquet snapshots + `snapshot_metadata.json` in `app/data/` exported from `marts.*`, `analytics.*`, and `ingest_*.ingest_runs` via `make app-refresh` (see [ADR 0014](adr/0014-parquet-snapshots-for-streamlit-deployment.md) and [ADR 0016](adr/0016-ttbl-integration-and-glicko2-rd-decay.md)), never querying `ingest_*` or `staging_*` directly. (`analytics.fct_table_type_glicko_match_ratings` stays in Postgres for ad-hoc analysis and is not exported to `app/data/`.)
>
> **Web demo:** The web demo in `web/` (TypeScript, no database access) reads JSON files that `make web-data` builds from the `app/data/` Parquet snapshots with `app/export_web_data.py`: `leaderboard.json`, one `months/<YYYY-MM>.json` per month that is over since March 2022 (the same lists as they stood at the end of that month, with only what changes: ratings and match counts; `app/lib/months.py`), one `history/<player_sk>.json` per listed player (each rated match, with its event and league, whether it was a team match and if so whether the player's team won it, both ratings and the win chance before it, the higher RD of the two players before it, the points of every game (`app/lib/set_scores.py`) and for WTT the table brand, plus the player's record in finals, deciding games and games at deuce next to the expected one, `app/lib/clutch.py`, the points won on serve and when receiving, `app/lib/serve_points.py`, all of the player's ratings with their places, `app/lib/standings.py`, all sets and points won and lost, `app/lib/unit_totals.py`, and their match consistency with favourite/underdog breakdowns, `app/lib/consistency.py`), `surprises.json` (pairs with 5+ decided meetings, ranked by how far their record is from what Glicko-2 expected; `app/lib/surprises.py`), `leagues.json` (how strong each competition was in the last 365 days), `consistency.json` (active players with 30+ decided matches at RD <= 100 ranked by expected-adjusted consistency ratio with Empirical Bayes shrinkage; `app/lib/consistency.py`, [ADR 0042](adr/0042-player-consistency-and-rating-distributions.md)), `distributions.json` (sorted active-player values and summary stats for all 11 ratings plus consistency, using full `usual_board` pools for match, set, and points ratings; `app/lib/distributions.py`, [ADR 0042](adr/0042-player-consistency-and-rating-distributions.md)), `about.json` (for the About pages: men's and women's match counts per event and per year, with how many have set scores and a record of every point, and how often favourites won against the win chance Glicko-2 gave them before the match), `recent.json` (the last 30 days: singles titles, the matches and rating change of every player with 5 or more matches, and the biggest upsets; `app/lib/recent.py`), `records.json` (who was number one at each month end, the singles titles with the lowest win chance, over all events, WTT only and major titles only, the biggest upsets and the longest streaks of wins and of losses since 2021; `app/lib/records.py`), `best.json` (win rates against left-handers, choppers and Chinese players, and in finals, deciding games and games at deuce, of everyone with enough matches, and points won on serve and when receiving from 1,000 points; `app/lib/best_against.py`, `app/lib/serve_points.py`; and the rating behind each of those lists, `app/lib/strongest.py`, `app/lib/matchup_ratings.py`, `app/lib/serve_ratings.py`), `finals.json` (every singles final with its winner, for the Winners page; `app/lib/finals.py`), `years.json` (the best of each year: most singles titles, most wins, most matches, highest win rates, and biggest rating rises and drops; `app/lib/years.py`), one `series/<name>.json` per tournament series, such as WTT Champions (everyone who played there with their titles, matches, wins and number of events, for the Events page; `app/lib/series.py`), and one `events/<event_sk>.json` per event with a rated match (its players, singles winners and every rated match, for the page of that event; `app/lib/events.py`), written to `web/public/data/` (gitignored). `player_sk` and `event_sk` are written as text, because they can exceed what JavaScript numbers hold exactly. Like the Parquet snapshots, the JSON holds ages but no birth dates. The files in `months/` hold no ages, because the age at many month ends would give away the month of birth.

---

## 2. Deterministic Surrogate Keys (`_sk` - Your Own IDs)

### Plain-English Glossary
- **Natural Key**: The ID(s) that an upstream website or API gives you (e.g., WTT's `event_id` + 34-42-char `document_code`, or an `ittf_id`). Natural keys differ across leagues, can be long strings, and can collide (e.g., WTT event `100` vs. Pro A event `100`).
- **Surrogate Key (`_sk`)**: Your **own warehouse-generated ID** (`event_sk`, `match_sk`, `player_sk`) used as the primary key and foreign key across all marts. Raw natural keys are still kept as normal columns for debugging/traceability.
- **Deterministic Hash**: Instead of an auto-increment counter (`1, 2, 3...`, which changes whenever you rebuild tables), we hash `source_system || '|' || natural_key` with `md5` into a 60-bit positive `BIGINT`. The **exact same input always produces the exact same number** on every `dbt run`.
- **Why no backfilling is needed**: Because `marts_wtt` and unified `marts` both compute `_sk` using the same dbt macro, the IDs automatically match everywhere; you **never** write `_sk` back into `ingest_*` (ingestion and dbt stay separate, ADR 0004).

Recommended Postgres expression (positive 60-bit `bigint`: 8 bytes, fast to index & join, reproducible across `dbt run`s). Verified to return a positive value; collision probability at 1M keys is about 4×10⁻⁷:

```sql
('x' || left(md5(source_system || '|' || natural_key), 15))::bit(60)::bigint
```

**Implement it as a macro that casts every part to `text`** so `123::bigint` and `'123'` always hash the same. A NULL part yields a NULL key, which a `not_null` test then catches:

```sql
{% macro surrogate_key(source_system, parts) -%}
('x' || left(md5({{ source_system }}::text
  {%- for p in parts %} || '|' || {{ p }}::text{% endfor %}), 15))::bit(60)::bigint
{%- endmacro %}
```

Every `_sk` column gets `unique` and `not_null` tests. They also catch dedupe bugs.

| Entity | Surrogate Key | Natural Key Input | Kept Source Attributes |
|---|---|---|---|
| **Event** | `event_sk` | `source_system \|\| '\|' \|\| source_event_id` | `source_system`, `source_event_id` |
| **Match** | `match_sk` | `source_system \|\| '\|' \|\| source_event_id \|\| '\|' \|\| source_match_key` | `source_system`, `source_event_id`, `document_code` (WTT) / `source_match_id` |
| **Player** | `player_sk` | `coalesce('ittf\|' \|\| ittf_id, source_system \|\| '\|' \|\| source_player_id)` | `ittf_id` (nullable); `source_system` / `source_player_id` stay on `marts_<league>.dim_players` |
| **Source player** | `source_player_sk` | `source_system \|\| '\|' \|\| source_player_id` | Stable even after identity resolution |

### Player key gotchas
- **WTT `player_id` already is the ITTF ID.** Hash WTT players as `'ittf|' || player_id` (not `'wtt|'`) through a dedicated `player_sk()` macro, so a league player with the same ITTF ID lands on the same key.
- **`player_sk` changes when identity is resolved.** A league-only player keyed by `source_system|source_player_id` gets a new `player_sk` once linked to a higher-priority anchor league (`source_player_sk(anchor_source_system, anchor_source_player_id)`) or to an ITTF ID (`ittf|<id>`). So **facts carry both**: a permanent `p1_source_player_sk`/`p2_source_player_sk`, and `p1_player_sk`/`p2_player_sk` looked up through the shared `intermediate.int_player_identity` crosswalk ([ADR 0019](adr/0019-shared-player-identity-crosswalk.md)) at build time. Never store `player_sk` anywhere outside the marts. Ratings (Glicko-2) are always recomputed from scratch.

> **Why this helps `fct_match_commentary_wtt` and `fct_scoring_updates_ttbl`**: keeping `match_sk` on `dim_matches`, `fct_senior_singles_matches`, `fct_match_commentary_wtt`, and `fct_scoring_updates_ttbl` turns composite natural-key joins into a single `bigint` join. Both play-by-play logs also cover doubles and team matches, so they reference `dim_matches` (all disciplines), not `fct_senior_singles_matches`.

---

## 3. Master Player List & Identity Resolution (`dim_players`)

National, continental, multi-sport, and ITTF-hosted sources (`ttbl`, `ttbl_damen`, `tleague`, `ettu`, `pl_superliga`, `mltt`, `jtta`, `uk`, `china`, `sweden`, `results_ittf`, `utt`, `ukraine`, `russia`, `korea`, `spain`, `multisport`, `germany_dm`, `usa`) include players without an `ittf_id` or extra attributes (`hand`, `grip`, `style`, `dob`, `height_cm`, `weight_kg`, `equipment_sponsor`, `ttbl_team_name`, `ttbl_qttr_value`, and headshot URLs). Player resolution for each source runs in explicit intermediate stages before unified `marts.dim_players`:

1. **`int_<league>_player_id_map` & `int_<league>_players`** (intra-league compilation): resolves per-season IDs, upstream redirected profiles, and duplicate IDs via `staging_corrections.player_identity_overrides` (`target_source_system = source_system`) into 1 compiled row per unique human per league. For `pl_superliga` (where PZTS mints a fresh `zawodnik_id` every season), `int_pl_superliga_player_id_map` also performs guarded cross-season stitching on exact non-null `(gender, folded_sorted_tokens, country_code, birth_year)` strictly across different seasons (`<= 1` raw ID per season), picking the numerically smallest ID as canonical.
2. **`intermediate.int_player_identity`** (shared cross-source & cross-league crosswalk, see [ADR 0019](adr/0019-shared-player-identity-crosswalk.md)): unions all compiled league players (1 row per `(source_system, canonical_source_player_id)`) and resolves unified `player_sk` layer by layer in fixed anchor priority order from `dbt/macros/player_identity.sql` (`wtt` -> `ttbl` -> `ttbl_damen` -> `tleague` -> `ettu` -> `pl_superliga` -> `mltt` -> `jtta` -> `uk` -> `china` -> `sweden` -> `results_ittf` -> `utt` -> `ukraine` -> `russia` -> `korea` -> `spain` -> `multisport` -> `germany_dm` -> `usa`). Also exposes nullable `source_birth_year` strictly for human display in the Review UI (never used for automatic WTT or cross-league matching). WTT-matched players keep `'ittf|' || ittf_id`; non-WTT clusters across leagues share `source_player_sk(anchor_source_system, anchor_source_player_id)`, and linking the anchor to an `ittf_id` later upgrades the whole cluster automatically. Each row carries `match_method`:
   - `manual_override` (verified `target_ittf_id` in `corrections.player_identity`)
   - `manual_block` (`target_ittf_id = 'NONE'`; blocks WTT auto-matching and WTT candidate warnings only, without blocking non-WTT cross-league matching)
   - `ittf_id` (direct upstream WTT/ITTF ID match)
   - `exact_name_country_dob` (unique same-gender match on folded tokens + IOC country + DOB passing the shared `exact_key_safety` ambiguity gate; never auto-merges on name alone or name + country)
   - `manual_cross_league` (verified cross-league link in `corrections.player_identity` pointing strictly to a higher-priority anchor league)
   - `manual_cross_league_block` (`target_source_system = 'NONE'`, `target_source_player_id = 'NONE'`; blocks cross-league auto-matching and candidate warnings, and may combine with `target_ittf_id = 'NONE'`)
   - `exact_cross_league_name_country_dob` (unique same-gender exact name + IOC country + DOB cross-league match passing `exact_key_safety`)
   - `source_only` (unmatched single-league player)
3. **`marts.dim_players`** (unified master list, 1 row per `player_sk` across WTT, TTBL, TTBL Damen, T.League, ETTU, PL Superliga, MLTT, JTTA, UK, China, Sweden, ITTF Results, UTT, Ukraine, Russia, Korea, Spain, Multisport, Germany DM, and USA):
   - `ittf_id` is **nullable** (not the PK).
   - Reconciled players retain WTT canonical names/metadata while backfilling NULL `dob`, `hand`, `grip`, `style`, and `head_shot` across TTBL, TTBL Damen, T.League, ETTU, PL Superliga, MLTT, JTTA, UK, China, Sweden, ITTF Results, UTT, Ukraine, Russia, Korea, Spain, Multisport, Germany DM, and USA (T.League, ETTU, PL Superliga, MLTT, JTTA, UK, China, Sweden, ITTF Results, UTT, Ukraine, Russia, Korea, Spain, Multisport, Germany DM, and USA keep `head_shot = NULL`). `height_cm` coalesces TTBL, T.League, China, and Korea (KTTP); `ttbl_team_name` and `ttbl_qttr_value` coalesce TTBL, TTBL Damen, and Germany DM; `weight_kg` and `equipment_sponsor` come from TTBL. `staging_corrections.player_profile_overrides` (`corrections.player_profile`) overrides `dob` (manual `dob` takes precedence over upstream) and `hand`, `grip`, `style`, and `country_code` across ITTF-keyed rows and non-WTT anchor `(source_system, source_player_id)` rows (each league `dim_players` checks anchor-keyed overrides first, then self-keyed overrides).

**Identity edge cases (observed or expected)**
- **Name collisions & duplicate ITTF IDs (`assert_wtt_dim_players_name_collisions`)**: 39 exact `(player_name, country_code)` collisions are surfaced as a dbt warning in `marts_wtt.dim_players` (grew from 11 after recovering archived youth events; includes 4 likely duplicate senior ITTF IDs left unmerged for now: `Anja HANDEN`, `Luca KUMAHARA`, `Natalia PARTYKA`, and `Merve DEMIR`).
- TTBL profiles often include a date of birth. Of 196 TTBL players (1. Bundesliga + DTTB-Pokal Herren), 105 match by `exact_name_country_dob`, 64 by `manual_override`, 1 is `manual_block`, and 26 stay `source_only`. A league without birth dates (`ttbl_damen`) gets no automatic matches: name and country only suggest a pair, and each one is confirmed in `corrections.player_identity` via `make review-ui` (with `target_ittf_id = 'NONE'` as a `manual_block` sentinel). Of 188 `ttbl_damen` players (league + cup), 137 match by `manual_override`, 1 is `manual_block`, and 50 stay `source_only`. Japan T.League (`tleague`, ADR 0018) has exact birth dates and romanized names on 249 of 258 compiled players (`9` single-season players have no bio page; `259` raw IDs before 1 intra-league merge); 195 match by `exact_name_country_dob`, 17 by `manual_override` (including Japanese kanji multiple-reading case `枝廣 愛`, `player_id = 30112`, read `Madoka Edahiro` on `tleague.jp` and `Ai EDAHIRO` on WTT), 2 by `manual_cross_league`, and 44 stay `source_only`. ETTU (`ettu`, [ADR 0021](adr/0021-ettu-integration.md)) has no birth dates, but `meta_data.license_id` separates real ITTF IDs (`90000..599999`) from ETTU club licenses (`600000+`): of 619 compiled ETTU players (`620` raw IDs before 1 intra-league merge), 530 link directly to WTT via `ittf_id`, 63 via `manual_override`, and 26 stay `source_only` (including 1 direct-ID gender mismatch, `SOARES Caetana`, surfaced by `warn_int_player_identity_rejected_direct_wtt_ids`). Polish LOTTO Superliga & Ekstraklasa (`pl_superliga`, [ADR 0022](adr/0022-pl-superliga-integration.md)) mints per-season IDs and gives `birth_year` only (no exact DOB or ITTF ID): guarded intra-league cross-season stitching compiles `1,236` raw IDs into `596` canonical players (`640` stitched across `292` multi-season players, `0` ambiguous collisions), and all `596` start as `source_only` for manual WTT/cross-league triage in `make review-ui` (with birth-year display badges). Major League Table Tennis (`mltt`, [ADR 0023](adr/0023-mltt-integration.md)) exposes stable cross-season player UUIDs and `hand`/`citizenship`, but no DOB or ITTF ID: all `123` unique players start as `source_only` for manual WTT/cross-league triage in `make review-ui`. All-Japan Table Tennis Championships (`jtta`, [ADR 0024](adr/0024-jtta-all-japan-integration.md)) exposes per-edition draw slots (`{fiscal_year}:{category}:{draw_number}`), Japanese kanji names, and club/prefecture only (no persistent cross-year ID, DOB, or ITTF ID, and 3 verified same-year homonym pairs): all `2,696` per-edition slots start as `source_only` (`country_code = NULL`) with zero automatic merging; `warn_int_player_identity_cross_league_candidates` adds a warn-only `name_ja` kanji match branch (`769` pairs across `167` T.League/TTBL/TTBL Damen anchors) and Review UI displays `latest_affiliation_raw` for intra-JTTA duplicate triage. Chinese domestic competitions (`china`, [ADR 0026](adr/0026-china-domestic-integration.md)) combine `tabletennis.media` profiles (which carry exact DOB, IOC country, height, hand/grip, and Simplified Chinese name, enabling safe `exact_name_country_dob` WTT matching), `zh.wikipedia.org`, `takkyu-topic.com`, and `xaviru.com` players (Chinese-only names with `source_match_name = NULL`, staying `source_only` until manually linked in `make review-ui` via exact Chinese-name duplicate surfacing), and `eleventabletennis.com` players (`elv:<event_key>:<M|F>:<slug>`, English names with IOC `'CHN'` and no DOB, staying `source_only` until manually linked in `make review-ui`, where `warn_int_china_players_possible_duplicates` enables `include_linked_wtt_name: true` so English `elv:*` names match Chinese-script rows already linked to WTT). Swedish competitions (`sweden`, [ADR 0027](adr/0027-sweden-integration.md)) combine `ttstat.se` Pingisligan profiles (where records with exact DOB and IOC country auto-match WTT via `exact_name_country_dob`) with SBTF Stupa Bordtennis-SM participant rows (`sbtf:<user_role_id>`, no DOB or nationality): `76` verified intra-Sweden merges compile `378` staged IDs into `302` canonical players, of which `27` match via `exact_name_country_dob`, `221` via `manual_override`, `1` via `manual_cross_league` (`Shoma Nishihara` to `ettu:17778`), `2` are `manual_block` (`NONE`), and `51` stay `source_only`. ITTF tournament results (`results_ittf`, [ADR 0028](adr/0028-results-ittf-integration.md)) carry numeric ITTF IDs (`>= 90000`) directly in Bornan `Reg`: `2` verified duplicate ITTF ID merges (`206437 -> 122685`, `200577 -> 206827`) compile `2,030` raw IDs into `2,028` canonical players, of which `2,027` (`99.95%`) link directly via `ittf_id` and `1` (`204451` `LUWOOZA Imran`, where WTT lists `gender = 'F'` on a male player) is a `manual_block` (`NONE`). India Ultimate Table Tennis (`utt`, [ADR 0029](adr/0029-utt-integration.md)) uses 24-char Strapi v5 `documentId`s with no DOB or ITTF ID and unreliable upstream nationality/gender fields (`country_code = NULL`, `dob = NULL`, `head_shot = NULL`; gender inferred from fixed slot order `M1/M4 = M`, `M2/M5 = F`, singles-only players): `1` intra-UTT merge (`rf964qyh9t0spaa1nxxdwinx` `Snehit SFR` -> `utt:ewy9flgti5n2j3gdx1s5gsdj` `Snehit Suravajjula`) compiles `62` raw singles IDs into `61` canonical players (`33` women, `28` men), all `61` (`100%`) linked to WTT via `manual_override` (including `5` Indian WTT aliases). Ukrainian senior competitions (`ukraine`, [ADR 0030](adr/0030-ukraine-integration.md)) expose stable UUIDs, `player_slug`, `birth_year` only (displayed in Review UI, never auto-matched), and direct ITTF profile links (`ratings[].type IN ('ittf', 'ittf_youth')`) on `/en/api/players/{slug}/overview`. `stg_ukraine__players` keeps `country_code = NULL` (avoiding mislabeling foreign players from CRO, CZE, MDA, RUS, SVK, and UZB as `'UKR'`), derives Latin names from `player_slug` for the `79/489` players whose `/en/api/` name stayed Cyrillic, and formats names in `Given Family` order: of `489` canonical players (`288` men, `201` women), `94` link directly via `ittf_id` (`0` rejected), `68` via `manual_override`, and `327` stay `source_only` (`162/489`, `33.1%` WTT-linked; `31` bridge players across both pools). Russian senior competitions (`russia`, [ADR 0031](adr/0031-russia-integration.md)) share one global FNTR integer `player_id` with 100% exact DOB (`YYYY-MM-DD`) and Cyrillic names across PLNT and FNTR flagships: `stg_russia__players` sets `country_code = 'RUS'` strictly when `region IS NOT NULL AND federal_district IS NOT NULL` (else `NULL` for all foreign/CIS imports, avoiding buggy PLNT country fields) and transliterates Cyrillic names via ICAO Doc 9303 (`transliterate_cyrillic_ru`). One intra-Russia merge (`18515` `Ainur Sabirov.` -> `204` `Ainur Sabirov`) compiles `811` staged singles players into `810` canonical players (`413` men, `397` women), of which `247` match automatically via `exact_name_country_dob`, `184` via verified `manual_override`, and `379` stay `source_only` (`431/810`, `53.2%` WTT-linked; `131` bridge players across both pools). South Korean senior competitions (`korea`, [ADR 0032](adr/0032-korea-integration.md)) keep KSOC (`ksoc:<personNo>`, birth year only), KTTP roster (`kttp:<wr_id>`, exact DOB + height/style), and KTTP unrostered card (`kttp_card:<gender>:<name>:<team>`) keys strictly separate in staging so Hangul homonyms (such as three `이다은` / `LEE Daeun` players) never auto-merge, transliterating Hangul via Revised Romanization (`transliterate_hangul.sql`). Eighty-seven verified intra-Korea merges compile `750` staged players into `663` canonical players (`347` men, `316` women), of which `43` match automatically via `exact_name_country_dob`, `1` via `exact_cross_league_name_country_dob` (`kttp:593` Yang Haeun -> `tleague:30051` -> WTT `112368`), `308` via verified `manual_override`, and `311` stay `source_only` (`352/663`, `53.1%` linked; `115` bridge players across both pools). Spanish Superdivisión (`spain`, [ADR 0033](adr/0033-spain-integration.md)) uses RFETM numeric license IDs (`Lic:`) with no exact DOB or ITTF ID, keeping intra-Spain merges, WTT links, and cross-league links 100% manual while letting WTT/anchor nationality override RFETM civil passport on `marts_spain.dim_players`. Five verified returning-import merges compile `558` staged license IDs into `553` canonical players (`277` men, `276` women), of which `429` match via `manual_override`, `18` via `manual_cross_league` (`6` ETTU, `2` T.League, `1` PL Superliga, `1` MLTT, `5` JTTA Kanji, `3` China), `7` are `manual_block` (`NONE`), and `99` stay `source_only` (`447/553`, `80.8%` linked; `334` bridge players across both pools). Multi-sport games and pre-2025 European majors (`multisport`, [ADR 0034](adr/0034-multisport-integration.md)) key players by Wikipedia wiki-prefixed titles (`en:<title>`, `de:<title>`) after filtering non-player delegation/event redirects, with no DOB or ITTF ID (100% manual matching): `181` intra-multisport merges compile `1,057` staged rows into `876` canonical players (`450` men, `426` women), of which `860` (`98.2%`) link to WTT via `manual_override` and `16` stay `source_only` (`735` bridge players, `0` isolated Glicko-2 clusters). German National Championships (`germany_dm`, [ADR 0035](adr/0035-germany-dm-integration.md)) key entrants per edition (`{event_year}:{gender}:{starter_no}`) with no DOB, ITTF ID, or country (`100%` manual matching): `213` intra-DM cross-year merges compile `384` starter slots into `171` canonical players (`86` men, `85` women), of which `110` link to WTT via `manual_override`, `16` via `manual_cross_league` (`15` `ttbl`/`ttbl_damen`, `1` `ukraine`), `1` is `manual_block` (`NONE`), and `44` stay `source_only` (`126/171`, `73.7%` linked; `78` bridge players, `0` isolated Glicko-2 clusters). USA National Championships & US Open (`usa`, [ADR 0036](adr/0036-usa-omnipong-integration.md)) key players on persistent Omnipong `p=` IDs with no DOB, ITTF ID, or reliable citizenship (`country_code = NULL`, `100%` manual cross-source matching): of `1,731` compiled players (`539` active Stage 2 KO + `1,192` excluded Stage 1 RR-only per `docs/mart-exclusions.md`), `392` active KO players link to WTT via `manual_override`, `5` via `manual_cross_league`, `10` are `manual_block` (`NONE`), and `132` stay `source_only` (`397/539`, `73.7%` active KO linked; `213` bridge players). UK competitions (`uk`, [ADR 0025](adr/0025-uk-british-league-integration.md) & [ADR 0041](adr/0041-uk-english-nationals-integration.md)) combine British Clubs League Premier UUIDs (`userId`, carrying `tte_membership_no`) with English Senior National Championships players (`competitiorId` = TTE membership number): `int_uk_player_id_map` links `78/78` matching normalized `tte_membership_no` rows automatically to British League GUIDs (`0` collisions, `0` gender/name mismatches) while keeping unmatched Nationals entrants in a disjoint `tte:<competitiorId>` namespace (`country_code = NULL`, since upstream `competitiorOrg` holds English county codes). Of `365` canonical UK players (`268` active + `97` excluded 2026 qualifying-only per `docs/mart-exclusions.md`), `151` link to WTT via `manual_override`, `2` via `manual_cross_league` (ETTU), and `115` active players (`57` British League + `58` Nationals `tte:*`) stay `source_only` for `make review-ui` triage.
- Expect romanisation variants (`Yun-Ju` / `Yunju`), family-name-first ordering, accents, players changing association, and married-name changes.
- Candidate review queries (`warn_int_player_identity_unmatched_candidates` for WTT, `warn_int_player_identity_cross_league_candidates` for non-WTT cross-league pairs, and `players_possible_duplicates` within each league) operate at the resolved cluster level against `intermediate_wtt.int_wtt_player_catalog` so manual review targets the cluster anchor, never auto-merging on name alone. All three also run a warn-only same-country fuzzy/subset check (`fuzzy_name_match_reason()` using PostgreSQL `fuzzystrmatch`, migration `035`) to catch 1-character typos/umlauts, adjacent letter transpositions, and double-surname/middle-name subsets, while `warn_int_player_identity_unmatched_candidates` excludes ITTF IDs already claimed in the same league (routing duplicate IDs to `players_possible_duplicates` instead).
- 9,543 of 12,474 players in `marts_wtt.dim_players` have no row in `ingest_ittf.ittf_player_profiles`. For many of them `hand`, `grip` and `style` are NULL because no source has the value. Some WTT Para player profiles also return `DOB: null`, so `dob` is nullable in `stg_wtt_players` and `dim_players`.
- `corrections.player_identity` points at `target_ittf_id` (WTT/ITTF link or `'NONE'` WTT block), an intra-source merge (`target_source_system = source_system`), a cross-league anchor link (`target_source_system <> source_system`, strictly higher-priority league), or a cross-league block (`'NONE'`/`'NONE'`, optionally combined with `target_ittf_id = 'NONE'`), all validated by `assert_int_player_overrides_valid` and `assert_int_player_identity_conflicts`. Never enter a hashed `_sk` value.
- A manual `target_ittf_id` that is not in `int_wtt_player_catalog` yet (saved in the review UI, waiting for `player_details_pending` to fetch it) does not fail the build. `int_player_identity` treats it as a WTT block until the fetch lands, so no auto-match can link that player to someone else. `warn_int_player_overrides_unfetched_ittf_ids` lists these rows; one that stays after a `make refresh-all` is usually a wrong ID.

---

## 4. Handling Different Match Formats (e.g. MLTT)

To support best-of-5/7 (WTT/leagues) alongside fixed-set/point formats (MLTT) in one `fct_senior_singles_matches` table:
- Add `match_format` (`'best_of_5'`, `'best_of_7'`, `'fixed_3_games'`, etc.) and `scoring_rule` (`'games_won'`, `'points_won'`).
- Derive WTT's `match_format` from `matchConfig.bestOfXGames` (not `bestOf`, which does not exist upstream), and record `max_points_per_game`, `advantage_per_game`, `sudden_death_point`, and `decider_game_rule` (`'standard'`, `'start_6_6'` for T.League Bo5 Game 5, `'first_to_6_sd'` for 6-point sudden-death deciding games in ETTU club competitions and recent Polish Superliga/Ekstraklasa seasons, `'first_to_6_deuce'` for 6-point win-by-2 deuce deciding games in Korea's KTTP Pro League, or `'first_to_7_sd'` for 7-point sudden-death deciding games in Russia's PLNT Premier & Super League).
- Store `games_won_p1` / `games_won_p2`, `points_won_p1` / `points_won_p2`, and `winner_side` (`1`, `2`, or `null` for draw).
- A draw gives `winner_side = NULL`, which looks the same as "no result". Distinguish them with `result_type` and `has_result`, and only apply `not_null` tests where a result is expected.
- Standard best-of analysis simply filters `where match_format like 'best_of_%'`.

---

## 5. Static Reference Seeds & Manual Corrections

### Static reference lookup seeds (`dbt/seeds/`)

Five small lookup tables live locally in `dbt/seeds/` (gitignored; CI uses header-only stubs for `dbt build`) and are **automatically reloaded** on every `make dbt-build` / `make dbt-run`:
- `dbt/seeds/action_types.csv` - commentary action code labels and categories
- `dbt/seeds/sponsor_domains.csv` - bare website domain -> canonical brand name
- `dbt/seeds/round_codes.csv` - raw round token -> normalized `round_code`, `round_stage`, and `round_order`
- `dbt/seeds/result_types.csv` - result status / score suffix -> `result_type`, `is_default_result`, and `is_rating_eligible`
- `dbt/seeds/iso3_to_ioc_country_codes.csv` - ISO-3166 alpha-3 nationality codes (used by TTBL and national leagues) -> IOC/ITTF 3-letter country codes and names

### Manual overrides and dismissals (`corrections.*` -> `staging_corrections.*`)

All manual overrides and warning dismissals live in the migration-owned `corrections` schema (migration `032_corrections_schema.sql`, [ADR 0020](adr/0020-postgres-corrections-and-local-review-ui.md)), edited locally via `make review-ui` (`http://127.0.0.1:8505`) and backed up atomically to `data/corrections/snapshot.json` (`0o600`, gitignored):
- `corrections.player_identity` -> `staging_corrections.player_identity_overrides` (intra-league merges, WTT/ITTF links, cross-league anchor links, `'NONE'` WTT blocks, and `'NONE'`/`'NONE'` cross-league blocks)
- `corrections.player_profile` -> `staging_corrections.player_profile_overrides` (manual `dob`, `hand`, `grip`, `style`, and `country_code` overrides; canonical keys promoted automatically by `make corrections-sync-profile-keys`)
- `corrections.event_sponsor` -> `staging_corrections.event_sponsors_manual` (verified table and ball sponsors per WTT event; also written by `make event-sponsors-identify` without overwriting manual edits)
- `corrections.wtt_match_format` -> `staging_corrections.match_format_overrides` (tournament/discipline/round format overrides such as Tokyo 2020, Paris 2024, and Mixed Team World Cup)
- `corrections.wtt_match_score` -> `staging_corrections.match_score_overrides` (verified per-match WTT score fixes for frozen or corrupted upstream scores)
- `corrections.wtt_match_player` -> `staging_corrections.wtt_match_player_overrides` (verified per-match WTT player-ID overrides when upstream tagged a match side with the wrong namesake ITTF ID, e.g. Tokyo 2020 `Nikhil KUMAR` `116936` -> `119463`)
- `corrections.wtt_deduced_match` -> `staging_corrections.wtt_deduced_matches` (bracket-deduced missing WTT senior singles matches when WTT omitted an entire round from both live API and archive, e.g. 14 of 16 `2021 ITTF African Championships` Women's R32 matches; stored winner-only with `overall_score_raw = 'DEDUCED'` and `NULL` game/point scores so match Glicko-2 connects the pool while set/point models skip them)
- `corrections.league_match_score` -> `staging_corrections.<league>_match_score_overrides` (verified per-rubber league score/result overrides for `ttbl`, `ttbl_damen`, `tleague`, `ettu`, `pl_superliga`, `mltt`, `jtta`, `uk`, `china`, `sweden`, `results_ittf`, `utt`, `ukraine` (set-score-only Tier B guard `allow_game_scores=false`), `russia`, `korea`, `spain`, `multisport`, `germany_dm`, `usa`, and future leagues)
- `corrections.dismissal` -> `staging_corrections.review_dismissals` (reversible dismissals for verified `PLAYED` suspected defaults, non-duplicate intra-league player pairs, and verified non-standard set scores)
- `corrections.change_log` (trigger-maintained append-only history with exact birth dates redacted inside Postgres)

**Build errors in the review UI.** To fix -> Build errors lists every dbt test or model that failed or errored in the last `run_results.json`, re-runs each failing test's SQL read-only (first 20 rows, birth dates hidden), and says what kind of fix it needs. A test sets that with `meta.review_ui_fix`: `kind` is `correction` (a saved fix caused it; optional `table` names the `corrections.*` table), `download` (optional `command`, a plain `make ...` line), or `code` (the SQL needs changing); `hint` is one plain sentence. Untagged tests show "Not tagged".

---

## 6. Target Marts ER Diagram

```mermaid
erDiagram
    dim_events ||--o{ dim_matches : "event_sk"
    dim_events ||--o{ fct_senior_singles_matches : "event_sk"
    dim_matches ||--o| fct_senior_singles_matches : "match_sk"
    dim_players ||--o{ fct_senior_singles_matches : "p1 / p2 / winner / loser player_sk"
    dim_players ||--o{ fct_senior_singles_matches : "defaulting_player_sk"
    fct_senior_singles_matches ||--o{ fct_senior_singles_games : "match_sk"
    fct_senior_singles_matches ||--o{ fct_player_match_point_stats : "match_sk"
    dim_players ||--o{ fct_player_match_point_stats : "player_sk / opponent_player_sk"
    dim_matches ||--o{ fct_match_commentary_wtt : "match_sk"
    action_types ||--o{ fct_match_commentary_wtt : "action_type"
    dim_matches ||--o{ fct_scoring_updates_ttbl : "match_sk"
    dim_events ||--o{ fct_scoring_updates_ttbl : "event_sk"
    dim_players ||--o{ fct_scoring_updates_ttbl : "actor_player_sk"
    int_event_equipment_sponsors ||--o| dim_events : "source_event_id (WTT)"

    dim_events {
        bigint event_sk PK
        text source_system
        text source_event_id
        text event_name
        date start_date
        date end_date
        text country
        text city
        text ball_sponsor
        text table_sponsor
    }

    dim_players {
        bigint player_sk PK
        text ittf_id "nullable"
        text player_name
        text country_code
        text organization_code
        text hand
        text grip
        text style
        integer height_cm "nullable (TTBL + T.League + China + Korea)"
        integer weight_kg "nullable (TTBL)"
        text equipment_sponsor "nullable (TTBL)"
        text ttbl_team_name "nullable (TTBL + TTBL Damen)"
        integer ttbl_qttr_value "nullable (TTBL + TTBL Damen)"
    }

    dim_matches {
        bigint match_sk PK
        bigint event_sk FK
        text source_system
        text document_code
        text discipline "singles, doubles, mixed_doubles, team"
        text age_category "senior, U11..U21"
        boolean is_live
    }

    fct_senior_singles_matches {
        bigint match_sk PK
        bigint event_sk FK
        bigint p1_player_sk FK
        bigint p2_player_sk FK
        bigint p1_source_player_sk
        bigint p2_source_player_sk
        bigint winner_player_sk FK
        bigint loser_player_sk FK
        text match_format
        text scoring_rule
        text decider_game_rule "standard, start_6_6, first_to_6_sd, first_to_6_deuce, first_to_7_sd"
        text result_type "see section 10.2"
        boolean is_default_result
        smallint defaulting_side "1, 2 or null"
        bigint defaulting_player_sk FK
        boolean is_rating_eligible
        boolean has_result
        text overall_score_raw
        smallint games_won_p1
        smallint games_won_p2
        smallint points_won_p1
        smallint points_won_p2
        smallint winner_side
    }

    fct_senior_singles_games {
        bigint match_sk PK
        smallint game_number PK
        smallint p1_points
        smallint p2_points
        smallint starting_points
        smallint p1_points_played
        smallint p2_points_played
        smallint winner_side
        boolean is_rating_eligible
    }

    fct_player_match_point_stats {
        bigint match_sk PK
        bigint player_sk PK
        bigint event_sk FK
        bigint opponent_player_sk FK
        smallint player_side
        text source_system
        boolean is_rating_eligible
        boolean has_6_6_decider
        boolean has_sudden_death_11_10
        boolean is_point_log_complete
        smallint points_played
        smallint serve_points
        smallint serve_won
        smallint receive_points
        smallint receive_won
    }

    fct_match_commentary_wtt {
        bigint match_sk PK
        integer sequence_number PK
        bigint event_id
        text document_code
        text action_type FK
        text action_name
        text action_category
        text commentary_text
    }

    fct_scoring_updates_ttbl {
        bigint scoring_update_id PK
        bigint match_sk FK
        bigint event_sk FK
        bigint actor_player_sk FK
        integer sequence_ord
        text event_type
        smallint set_number
        smallint home_points
        smallint away_points
        timestamptz event_ts_utc
    }

    action_types {
        text action_type PK
        text action_name
        text action_category
    }

    int_event_equipment_sponsors {
        bigint event_id PK
        text ball_sponsor
        text table_sponsor
    }

    mart_metadata {
        timestamptz built_at_utc
    }
```

*(The diagram shows the key relationships and core columns; see `dbt/models/marts/core/_core__models.yml` for the full column list of each mart.)*

Downstream of `marts.*`, `tt-glicko-build` (`make glicko-run`) writes five rating tables: four with one row per match (`analytics.fct_glicko_match_ratings`, `analytics.fct_table_type_glicko_match_ratings`, `analytics.fct_glicko_set_ratings`, `analytics.fct_glicko_point_ratings`, each keyed on `match_sk` with monotonic `rating_seq`) and `analytics.fct_category_glicko_ratings` (finals, deciding sets and deuce, keyed on `category`, `match_sk`, `p1_player_sk`; see [ADR 0037](adr/0037-category-ratings.md); the web export works out the adjusted ratings for serving and receiving, which are the points rating plus a change, and the ratings shown for finals and against left-handers, choppers and Chinese players, which come from only those matches, see [ADR 0039](adr/0039-serve-ratings.md) and [ADR 0040](adr/0040-performance-ratings-against-opponents.md)), plus `analytics.dim_table_brands`, and `analytics.glicko_run_metadata` (see [ADR 0015](adr/0015-glicko2-match-ratings.md) and [ADR 0016](adr/0016-ttbl-integration-and-glicko2-rd-decay.md)).

The ratings the web demo shows, and how each is made. A rating comes from its own matches, sets or points alone. An adjusted rating starts from another rating and adds a change.

| Rating | Type | Made from | Strength of the opponents | Reason |
|---|---|---|---|---|
| Match, set, points | Rating | Every match | Their rating of the same kind | ADR 0015, 0016 |
| Left-handers, choppers, Chinese players, finals | Rating | Only those matches | Their match rating before the match | ADR 0040: shows who has done best there |
| Deciding sets, deuce | Rating | Only those matches or sets | Their rating in the same category | ADR 0037, 0040: only close matches get that far, so with match ratings strong players would look weak |
| Serve, receive | Adjusted rating | The points rating plus a change from the points on serve or receive | Their points rating | ADR 0039: predicted later matches better than a rating from only those points |

---

## 7. Current Build Order (WTT + ITTF + TTBL + TTBL Damen + T.League + ETTU + PL Superliga + MLTT + JTTA + UK + China + Sweden + ITTF Results + UTT + Ukraine + Russia + Korea + Spain + Multisport + Germany DM + USA + Analytics)

1. Raw & corrections layer: `ingest_wtt`, `ingest_ittf`, `ingest_ttbl`, `ingest_ttbl_damen`, `ingest_tleague`, `ingest_ettu`, `ingest_pl_superliga`, `ingest_mltt`, `ingest_jtta`, `ingest_uk`, `ingest_china`, `ingest_sweden`, `ingest_results_ittf`, `ingest_utt`, `ingest_ukraine`, `ingest_russia`, `ingest_korea`, `ingest_spain`, `ingest_multisport`, `ingest_germany_dm`, `ingest_usa`, `corrections`, `analytics` DDL, `public.schema_version`
2. dbt seeds (`seeds.*`) and staging (`staging_corrections`, `staging_wtt`, `staging_ittf`, `staging_ttbl`, `staging_ttbl_damen`, `staging_tleague`, `staging_ettu`, `staging_pl_superliga`, `staging_mltt`, `staging_jtta`, `staging_uk`, `staging_china`, `staging_sweden`, `staging_results_ittf`, `staging_utt`, `staging_ukraine`, `staging_russia`, `staging_korea`, `staging_spain`, `staging_multisport`, `staging_germany_dm`, `staging_usa`)
3. Intermediate enrichment & identity (`intermediate_wtt`, `intermediate_ttbl`, `intermediate_ttbl_damen`, `intermediate_tleague`, `intermediate_ettu`, `intermediate_pl_superliga`, `intermediate_mltt`, `intermediate_jtta`, `intermediate_uk`, `intermediate_china`, `intermediate_sweden`, `intermediate_results_ittf`, `intermediate_utt`, `intermediate_ukraine`, `intermediate_russia`, `intermediate_korea`, `intermediate_spain`, `intermediate_multisport`, `intermediate_germany_dm`, `intermediate_usa`, and shared `intermediate.int_player_identity`: sponsors, intra-league player compilation, cross-league player identity resolution, senior singles cleaning)
4. Source marts (`marts_wtt`, `marts_ittf`, `marts_ttbl`, `marts_ttbl_damen`, `marts_tleague`, `marts_ettu`, `marts_pl_superliga`, `marts_mltt`, `marts_jtta`, `marts_uk`, `marts_china`, `marts_sweden`, `marts_results_ittf`, `marts_utt`, `marts_ukraine`, `marts_russia`, `marts_korea`, `marts_spain`, `marts_multisport`, `marts_germany_dm`, `marts_usa`)
5. Unified `marts` views (`dim_events`, `dim_players`, `dim_matches`, `fct_senior_singles_matches`, `fct_senior_singles_games`, `fct_player_match_point_stats`, `fct_match_commentary_wtt`, `fct_scoring_updates_ttbl`, plus `mart_metadata`)
6. Downstream Glicko-2 ratings (`make glicko-run` -> `analytics.*`) and Parquet snapshot export (`make app-refresh` -> `app/data/*.parquet`)

---

## 8. Singles vs. Doubles Separation

- **Separate tables, not nullable partner columns**: `fct_senior_singles_matches` is **singles only** (`p1_player_sk` and `p2_player_sk`, both `NOT NULL`), keeping 1v1 ratings (Glicko-2) and head-to-head queries clean.
- **`NOT NULL` alone does not separate singles from doubles**, because player 1 is populated on both sides of a doubles match. The filter is `sub_event_type like '%Singles'` **and** both second-player IDs are NULL. `competitorType` is `H` on every row and is no help. Add a test asserting no `fct_senior_singles_matches` row has a second player.
- **Team ties are not matches, but their rubbers are**: the 1,564 WTT team entries are whole ties. They stay in `dim_matches` (`discipline = 'team'`) and never appear in `fct_senior_singles_matches`. Where a tie has details, its rubbers are unpacked (`stg_team_match_rubbers`), and the senior singles rubbers do appear there (`is_team_rubber = true`, 3,681 WTT rows).
- **Doubles deferred**: Doubles and mixed doubles will live in a separate `fct_doubles` table later when needed, sharing `dim_events`, `dim_players`, `dim_matches` and `match_sk` conventions without complicating `fct_senior_singles_matches`.

---

## 9. Reference Benchmarks & Inspirations

1. **JeffSackmann/tennis_MatchChartingProject & tennis_atp** (`github.com/JeffSackmann`): Gold-standard racquet-sport separation between match-level results (`fct_senior_singles_matches`) and point-by-point logs (`fct_match_commentary_wtt`, `fct_scoring_updates_ttbl`).
2. **dbt-labs/jaffle-shop & jaffle-shop-classic** (`github.com/dbt-labs/jaffle-shop`): Canonical dbt structure across `staging/` (`stg_*`), `intermediate/` (`int_*`), and `marts/` (`dim_*`, `fct_*`) with YAML schema tests and documentation.
3. **alan-turing-institute/AIrsenal** (`github.com/alan-turing-institute/AIrsenal`): Clean separation of raw fixture/result ingestion, relational DB storage, rating/strength estimation, and downstream modeling.
4. **sublee/glicko2 & ryankirkman/pyglicko2** (`github.com/sublee/glicko2`): Lightweight Python reference implementations of Glicko-2 (`μ`, `φ`, `σ`) for chronological Polars passes over `fct_senior_singles_matches`.

---

## 10. Match Data Quality Rules

Match data is the hardest part to clean. The counts below were read from the warehouse on 2026-12-07 (after Migration `031` archive recovery and lean/incremental dbt) and will grow. Re-check them when a rule looks wrong.

### 10.1 Coverage

| Fact | Value |
|---|---|
| Match entries | 203,020 |
| Match-detail rows in raw | 203,020 |
| Non-empty detail payloads (`!= '{}'`) | 202,936 (99.96%) |
| Senior singles entries with details | 32,482 of 32,502 (99.9%) |
| Youth singles entries with details | 146,756 of 146,756 (100.0%) |
| Matches with commentary | 69,011 (34.0%) |

- `dim_matches` keeps **every** match entry and left-joins the details, so nothing is lost.
- `fct_senior_singles_matches` holds only matches with details. `int_wtt_senior_singles` inner-joins details to entries, keeps `OFFICIAL` senior able-bodied singles, and adds senior singles rubbers from team ties. Dead rubbers, BYEs and the corrupted rubbers 4 and 5 of event 2615 are left out.
- `has_result` is true only when a usable result exists. Rating and head-to-head queries filter on it.
- Match entries carry no scores (`full_results` is always `OFFICIAL` and means nothing).
- Only 84 raw match-detail rows remain `404` `{}` across 4 old events (`2234`, `2275`, `2279`, `531`) that have no WTT archive.

### 10.2 Result types (default results are kept, never dropped)

The overall score is `"<games>-<games>"`, sometimes followed by a suffix. `dbt/seeds/result_types.csv` maps the suffix to a `result_type`. Score fixes come from `corrections.wtt_match_score` and `corrections.league_match_score` (exposed via `staging_corrections.*_match_score_overrides`).

| Suffix | `result_type` | WTT rows | TTBL rows | Notes |
|---|---|---|---|---|
| *(none)* | `played` | 35,582 | 2,349 | Normal result |
| *(none)* | `draw` | 31 | 0 | Fixed-games format that ended level. Rating eligible, no winner |
| `WO` | `walkover` | 365 | 4 | Upstream fabricates `11-0,11-0,11-0` game scores |
| `INJ` | `injury` | 78 | 0 | Mixed: some real partial scores, some fabricated `11-0` |
| `RET` | `retired` | 12 | 6 | Real partial scores |
| `DSQ` | `disqualified` | 1 | 0 | Fabricated `0-11` games |
| `DNS` | `did_not_start` | 1 | 0 | Player never started |
| *(none, `0-0`)* | `no_score` | 0 | 0 | `OFFICIAL` but `0-0`. No usable result |

Row counts above are from the 2026-12-07 WTT/TTBL snapshot. As of 2026-12-31 (including `germany_dm`, `usa`, and UK English Senior National Championships, with [`docs/mart-exclusions.md`](mart-exclusions.md) applied for `russia`, `ukraine`, `jtta`, `korea`, `usa`, and `uk`), unified `marts.fct_senior_singles_matches` holds `93,578` rows (`91,693` rating-eligible; `91,679` Sets Glicko-2; `87,241` Points Glicko-2; `340,284` Tier A games across `20` match sources; `3,229` events; `15,427` unified players; `6,545` rated players across `197` associations: `3,673` Men / `50,147` matches and `2,872` Women / `41,546` matches; `509` rated web events; `13` Parquet snapshots in `app/data/`). Prior to the mart exclusions (2026-12-27), `marts.fct_senior_singles_matches` held `113,580` rows (`111,192` rating-eligible; `111,178` Sets Glicko-2; `104,797` Points Glicko-2; `407,360` Tier A games across `18` match sources): WTT `36,114` (`35,657` rating-eligible, including `14` bracket-deduced `2021 ITTF African Championships` Women's R32 winner-only rows with `overall_score_raw = 'DEDUCED'` and `NULL` game/point scores), Russia `21,545` (`21,411` rating-eligible across `34` events: `6` PLNT Premier League seasons `6,192`/`6,179` rated, `6` PLNT Super League seasons `10,232`/`10,205` rated, and `22` FNTR senior national flagships `5,121`/`5,027` rated; `83,220` Tier A games including `16,379` `first_to_7_sd` matches in Points Glicko-2; `98` WOs, `30` RETs, `6` `NO_SCORE`; `150` null-player team forfeits quarantined in `marts_russia.dim_matches` only), ITTF Results `13,504` (`12,776` rating-eligible across `87` senior events; `667` WOs, `25` injuries, `5` RETs, `2` DSQs, `23` `NO_SCORE`, `6` truncated 1-game `fixed_3_games` `TTE3412` rubbers; `1,543` doubles, `829` mixed doubles, and `9` frozen `LIVE` matches in `marts_results_ittf.dim_matches`), Spain `6,112` (`6,022` rating-eligible across `12` events [`6` seasons each of Men's `Superdivisión Masculina` and Women's `Superdivisión Femenina`]: `3,254` Men and `2,768` Women rated; `22,505` Tier A games; `61` WOs, `29` RETs, `0` score anomalies; `220` `2021-2023` Women's doubles kept in `marts_spain.dim_matches` only; `1,220` finished team ties including `3-3` draws in `int_team_match_results`), Ukraine `4,995` (`4,778` rating-eligible across `18` unified events from `53` active tournaments; `217` walkovers; `101` null-player rows quarantined in `marts_ukraine.dim_matches` only (`99` team forfeits + `2` played rubbers in `women-super-league-season-2024-2025`); Tier B set scores only with `0` game rows, feeding Match and Sets Glicko-2 while skipping Points Glicko-2), PL Superliga `4,292` (`4,266` rating-eligible), Sweden `4,276` (`4,259` rating-eligible; `10` WOs, `3` RETs, `4` `NO_SCORE`; `243` doubles and `3` unknown-player `Okänd` singles isolated in `marts_sweden.dim_matches`), Korea `4,215` (`3,992` rating-eligible across `38` events: `31` KSOC events `3,745`/`3,523` rated and `7` KTTP Pro League stops `470`/`469` rated; `15,087` Tier A games including `468` `first_to_6_deuce` matches in Points Glicko-2; `174` WOs, `44` RETs, `3` `NO_SCORE`, `2` injuries; `63` empty KSOC bracket slots quarantined in `marts_korea.dim_matches` only), JTTA All-Japan `2,681` (`2,569` rating-eligible; `109` single WOs, `3` double WOs, and `3` cascade byes in `dim_matches` only), TTBL `2,425` (`2,415` rating-eligible, including `21` `TTBL 2023-2024` playoff singles recovered via migration `053` click-TT fallback), TTBL Damen `2,409` (`2,368` rating-eligible), T.League `2,385` (`2,172` rating-eligible), Multisport `2,238` (`2,224` rating-eligible across `12` events: `1,156` Men, `1,068` Women; `1,336` Tier A with `5,669` games + `888` Tier B; `11` WOs, `1` RET, `2` `NO_SCORE`; `88` team doubles in `marts_multisport.dim_matches` only; `227` finished team ties), UK British League Premier `2,186` (`2,165` rating-eligible; `19` WOs, `2` RETs; `29` Senior Premier cross-gender rubbers isolated in `marts_uk.dim_matches` and `36` null-player team-forfeit rubbers in `dim_matches` only), ETTU `2,086` (`2,028` rating-eligible), China domestic `1,077` (`1,053` rating-eligible; `2` injuries, `1` `NO_SCORE` exclusion, and `21` 2026 CTTSL 1-game R5 sudden-death rubbers; `371` Tier A with `1,519` games and `706` Tier B match-score-only), MLTT `856` (`856` rating-eligible; `16` Season 2 cross-gender singles and `1` Season 4 asymmetric doubles stay isolated in `marts_mltt.dim_matches`), and India UTT `184` (`181` rating-eligible across Seasons 6-7 with `547` games; `3` Season 7 `<3`-game truncated playoff clinchers with `is_rating_eligible = false`; `1` missing-player rubber `S7 TIE 4 M1`, `2` unplayed Season 7 SF M5 dead rubbers, and `47` mixed doubles stay in `marts_utt.dim_matches`). Both Men's (`4,385` players, `59,787` matches) and Women's (`3,642` players, `51,405` matches) rating-eligible pools are single connected components (`0` isolated clusters), totaling `8,027` rated players across `197` associations (`3,259` events; `539` rated web events).

**All default results stay in `fct_senior_singles_matches`** so they can be analysed (who receives or causes the most walkovers, injuries, retirements and disqualifications). Columns:

- `result_type`: as above.
- `is_default_result`: true for `walkover`, `injury`, `retired`, `disqualified` and `did_not_start`.
- `defaulting_side` (`1` or `2`) and `defaulting_player_sk`: the **loser** of a default result. **Assumption to verify with a sample before trusting it:** the loser is the player who withdrew, was injured or was disqualified. 10 WTT double walkovers (`0-0`) have no winner, so they have no defaulting side.
- `is_rating_eligible`: the flag from `result_types.csv`, and no score anomaly. False for every default result and for `no_score`. This is a **flag, not a filter**, so Glicko-2 selects on it and other analyses can ignore it.
- `overall_score_raw`: the original score text, kept as sent, including the suffix.

**Defaults have no trustworthy game or point scores:**
- `games_won_p1/p2` and `points_won_p1/p2` are **NULL** for default results. `winner_side` is still set when the score has a winner.
- `fct_team_rubber_results` says, for each senior singles match inside a team match, whether each player's team won that team match (`W`, `L`, `D`, or null when not known). The winners come from `intermediate.int_team_match_results`. WTT can list the two teams in a different order in the team match and in its singles, so sides are matched by team code. In the Mixed Team World Cup the first team to 8 games wins, so games decide there. One team match has several singles: count it by `(event_sk, parent_document_code)`.
- `fct_senior_singles_games` contains `played` and `draw` matches only. Partial real scores of `INJ`/`RET` matches are deferred. It retains official scoreboard scores (`p1_points`/`p2_points`) alongside `starting_points` (`6` on T.League `6-6` deciders, `0` otherwise), `p1_points_played`/`p2_points_played` (whose sums match `fct_senior_singles_matches.points_won_p1`/`p2`, enforced by `assert_marts_fct_senior_singles_games_reconcile_matches`), and parent `is_rating_eligible` (filter `is_rating_eligible = true` for standard rated game analysis so T.League Victory Matches, Tie `400` handicap rows, ETTU Golden Matches, and ETTU 1-game `fixed_3_games` rubbers are excluded).
- **`comp_1_scores` / `comp_2_scores` must not be used.** They disagree with `results_game_scores` on defaults (e.g. `0-3 INJ` has comp scores `5,0,0` and game scores `5-11,7-11,0-11`). `results_game_scores` is the single source of truth.
- Strip the `0-0` padding games (every match is padded to 5 game slots).

### 10.3 `LIVE` and `INTERMEDIATE` matches are excluded

- 47 rows in `match_details_raw` have `resultStatus = 'LIVE'` (down from 57 after Migration `031` archive upgrades), and 1 archived youth match (event `2835`) has `resultStatus = 'INTERMEDIATE'`. They were saved mid-match or left non-official upstream, so their scores are incomplete.
- **Excluded** from `fct_senior_singles_matches` and `fct_senior_singles_games` (which require `result_status = 'OFFICIAL'`).
- **Kept in `dim_matches`** (`is_live = true` for `LIVE`), so `fct_match_commentary_wtt.match_sk` still resolves.
- A **warn-level** dbt test (`assert_wtt_dim_matches_live_count`) reports the WTT `LIVE` count, `warn_results_ittf_dim_matches_live_count` monitors stuck Bornan `Status = 2` matches (`9`), `warn_ettu_dim_matches_live_count` monitors stuck ETTU live rubbers (`0` after promoting completed `IN_PROGRESS` rubbers inside `SCORED` ties), `warn_pl_superliga_dim_matches_live_count` monitors live Polish rubbers (`0`), `warn_mltt_dim_matches_live_count` monitors live MLTT rubbers (`0`), `warn_utt_dim_matches_live_count` monitors live UTT rubbers (`0`), `warn_ukraine_dim_matches_live_count` monitors live Ukraine matches (`0`), `warn_russia_dim_matches_live_count` monitors live Russia matches (`0`), `warn_korea_dim_matches_live_count` monitors live Korea matches (`0`), and `warn_spain_dim_matches_live_count` monitors live Spain rubbers (`0`).
- **Retry and downgrade protection (migration `031_wtt_polling_and_archive_polish.sql`):** `match_details_pending` skips already-`'OFFICIAL'` non-`TEAM` matches during live and stale windows, adds a bounded 14-day post-event `'unfinished'` retry (24h cadence) for non-`'OFFICIAL'` `wtt_matchcentre` rows (excluding permanently-`'LIVE'` `wtt_archived_results` rows), and `match_details.py` blocks `'OFFICIAL'` -> non-`'OFFICIAL'` downgrades. `archived_results_pending` also recovers unlanded (`NULL`) entries and upgrades non-`'OFFICIAL'` `wtt_matchcentre` rows when `officialresult.json` holds `'OFFICIAL'`.

### 10.4 Age category

Singles are not all senior. 80.3% of the WTT singles rows in `dim_matches`, team rubbers included, are youth (147,787 of 184,098). The age is read from the fixed-width `document_code`, because only details carry `sub_event_name`.

- Regex: `^TTE[MWX](SINGLES|DOUBLES|TEAM)-+U([0-9]{2})` -> `U` + group 2 (`U11`, `U13`, `U15`, `U17`, `U19`, `U21`). No match -> `senior`.
- The trailing `8` in `U158FNL`, `U198FNL`, `U218FNL` is part of the round code, not the age.
- Columns: `age_category` (never NULL) and `is_youth`. Ratings use senior singles only.
- `sub_event_name` from details (e.g. `U19 Boys' Singles`) can cross-check the age where details exist.

### 10.5 Other match edge cases

- **Side order is not random.** In played senior WTT singles, competitor 1 wins 52.7% (17,976 vs 16,160). Across every official result without a default suffix, all ages and disciplines, it is 56.5% (29,143 vs 22,455), because the listed order tracks seeding and draw. `p1`/`p2` are ordered, not exchangeable.
- **Game-level validity**: in a `played` match each game winner needs at least `max_points_per_game` (usually 11) and a lead of at least `advantage_per_game` (2). Pre-2001 games went to 21. Sudden-death sets (`suddenDeathPoint`, usually 99, meaning "none") may be capped.
- **Best-of consistency**: the winner's games-won must equal `ceil(best_of / 2)` for `played` matches in best-of formats.
- **Duplicate events**: events 2226 and 2227 are listed in both 2020 and 2021 payloads. Dedupe on `event_id`, latest `source_year`.
- **Event dates**: events range from 1926-12-06 to 2027-12-12. Future events have no matches (`has_matches = false`); guard `duration_days` when `start_date > end_date`.
- **`start_date_local` sentinel**: `0001-01-01T00:00:00` is already mapped to NULL in `stg_match_entries`.
- **Match IDs**: `id`/`iD` spelling variants exist upstream (1,842 rows use `iD`); `match_id` is not unique (ADR 0010). Identity is `(event_id, document_code)`.

### 10.6 Tests that guard these rules

Repeated cross-league rules live as reusable generic tests in `dbt/tests/generic/` (attached in model and seed YAML using canonical `assert_*` and `warn_*` names); source-specific checks remain singular SQL files in `dbt/tests/`.

| Rule | Test | Severity |
|---|---|---|
| Only senior able-bodied official singles | `assert_<source>_fct_senior_singles_matches_scope` (`wtt`, `ttbl`, `ttbl_damen`, `tleague`, `ettu`, `pl_superliga`, `mltt`, `jtta`, `uk`, `china`, `sweden`, `results_ittf`, `utt`, `ukraine`, `russia`, `korea`, `spain`, `multisport`, `germany_dm`, `usa`) | error |
| No cross-gender MLTT, UK, results_ittf, Ukraine, Russia, or Korea rubbers in unified `dim_matches` | `assert_marts_dim_matches_no_mltt_cross_gender`, `assert_marts_dim_matches_no_uk_cross_gender`, `assert_marts_dim_matches_no_results_ittf_cross_gender`, `assert_marts_dim_matches_no_ukraine_cross_gender`, `assert_marts_dim_matches_no_russia_cross_gender`, `assert_marts_dim_matches_no_korea_cross_gender` | error |
| Winner, loser and default fields agree | `assert_<source>_fct_senior_singles_matches_result_consistency` (`wtt`, `ttbl`, `ttbl_damen`, `tleague`, `ettu`, `pl_superliga`, `mltt`, `jtta`, `uk`, `china`, `sweden`, `results_ittf`, `utt`, `ukraine`, `russia`, `korea`, `spain`, `multisport`, `germany_dm`, `usa`) | error |
| Match `gender_category` matches both players' gender | `assert_<source>_fct_senior_singles_matches_gender_consistency` (`wtt`, `ttbl`, `ttbl_damen`, `tleague`, `ettu`, `pl_superliga`, `mltt`, `jtta`, `uk`, `china`, `sweden`, `results_ittf`, `utt`, `ukraine`, `russia`, `korea`, `spain`, `multisport`, `germany_dm`, `usa`) | error |
| `age_category` is never NULL | schema test on `dim_matches` | error |
| `match_sk`, `event_sk`, `player_sk` unique and not null | schema tests | error |
| `result_type` in the allowed set | schema test | error |
| Derived games-won equals `overall_scores` | `assert_wtt_fct_senior_singles_matches_overall_vs_derived_games` | warn |
| Winner reaches `ceil(best_of / 2)` games | `assert_wtt_fct_senior_singles_matches_format_consistency` | warn |
| Per-game score validity | `assert_wtt_fct_senior_singles_games_score_validity` | warn |
| `LIVE` row count | `assert_wtt_dim_matches_live_count` | warn |
| Name collisions | `assert_wtt_dim_players_name_collisions` | warn |
