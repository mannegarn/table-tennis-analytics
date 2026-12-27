# 0034. Multi-sport games and pre-2025 European majors (`multisport`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, ADR 0019, and ADR 0020.

## Context

Several major international table tennis tournaments from `2021` onward have zero matches in WTT (`has_matches = False` calendar shells or absent), return `404` on `results.ittf.com` (`results_ittf`, ADR 0028), and predate `ettu.tv` (which starts in February 2025, ADR 0021). Legacy ETTU results on `ttm.co.at` are disallowed by `robots.txt` and remain skipped.

English and German Wikipedia preserve structured wikitext brackets, team boxes, and cross-tables for `12` of these missing tournaments across `27` pages (`23` `en`, `4` `de`), spanning `2021-06-22` to `2026-09-28`:

- **Multi-sport games (`5` events):** `2022 Commonwealth Games` (Birmingham), `2023 European Games` (Krakow), `2022 Asian Games` (Hangzhou, held Sep-Oct 2023), `2025 Summer Universiade` (Essen), and `2026 Asian Games` (Aichi-Nagoya).
- **Pre-2025 European majors (`7` events):** `2020 European Championships` (Warsaw, held Jun 2021), `2022 European Championships` (Munich), `2024 European Championships` (Linz), and `2021`, `2022`, `2023`, and `2024 Europe Top 16 Cup`.

Live scouting and full backfill against `en.wikipedia.org` and `de.wikipedia.org` established five source-specific constraints:

1. **Polite MediaWiki API collection only:** All fetches go through HTTPS-443 `/w/api.php` on an explicit host allowlist (`en.wikipedia.org` and `de.wikipedia.org` only, never `ttm.co.at`), paced serially at `1` concurrent request with `0.7s` minimum spacing enforced inside the send path across page fetches, 50-title redirect/disambiguation batches, and retries.
2. **Diverse wikitext templates and formatting edge cases:** Across `en` and `de` pages, matches live inside nested MediaWiki templates (`2/4/8/16/32TeamBracket`, `8TeamBracket-Compact-Byes`, `Turnierplan64/16`, `AsianGamesTeambox`, `Tabletennisbox`, `EuropeanGamesTeambox`, `#invoke:Sports table` with `style=WL`), Commonwealth Games dual wikitables, and Universiade cross-tables. Real pages also contain self-closing `<ref .../>` tags, U+2015 horizontal bars (`―`), zero-padded bracket keys, hidden stray 8th game cells capped by `sets`/`legs`, overlapping QF entries across section and finals brackets, copy-pasted `2018` schedule dates on 2022 Asian Games tables, and one concatenated player cell (`[[Chloe Thomas Wu ZhangLara Whitton]]`).
3. **Non-player MediaWiki redirects:** Unlinked or missing player biographies sometimes redirect to delegation or event articles (e.g., `Filip Zeljko` and `Ivana Malobabić` both redirected to `Croatia at the 2024 Summer Olympics`, and `Liu Yangzi` redirected to `Table tennis at the 2022 Commonwealth Games`), which would silently merge unrelated players (even across genders) if accepted as canonical player keys.
4. **Wikipedia IOC country codes vs. ISO-3:** Wikipedia flag templates already use IOC codes (`BRN` = Bahrain), so routing them through `seeds.iso3_to_ioc_country_codes` (where ISO-3 `BRN` maps to Brunei `BRU`) corrupts Bahraini player nationalities.
5. **Mixed Tier A and Tier B coverage:** Multi-sport games and the `2021` Europe Top 16 Cup carry game-by-game point scores (Tier A), while `2020`/`2022`/`2024` European Championships, `2022`-`2024` Europe Top 16 Cups, and portions of `2025` Summer Universiade carry set scores only (Tier B).

## Decision

1. **Unified `multisport` vertical slice (`level_source`), MediaWiki client, and migration `054`:**
   - Use source name `multisport` across Postgres schemas (`ingest_multisport`, `staging_multisport`, `intermediate_multisport`, `marts_multisport`), dbt folders, and `source_system = 'multisport'`.
   - Enforce `MULTISPORT_MAX_CONCURRENT_REQUESTS=1` and `MULTISPORT_MIN_REQUEST_INTERVAL_SECONDS=0.7` in `MultisportClient` (`src/tt_stats/core/clients/multisport_api.py`, `multisport_routes.py`), with a strict HTTPS-443 host allowlist (`en.wikipedia.org`, `de.wikipedia.org`), descriptive `User-Agent`, `Accept: application/json`, strict JSON `Content-Type` validation, and MediaWiki API error rejection.
   - Migration `054_ingest_multisport.sql` creates `ingest_multisport` target/raw tables, `ingest_runs`, `ingest_run_cooldowns` (1h/4h/24h/7d backoff), and stateless raw-only pending views (ADR 0004, ADR 0005). `ingest_multisport.pages_raw` stores `raw_wikitext`, `title_resolutions`, `parsed_payload`, and `diagnostics` with an empty-overwrite guard so a blank fetch never replaces parsed matches.
   - Wire `tt-multisport-discover`, `tt-multisport-pages-collect`, and `tt-multisport-reparse` under `make collect-multisport`, `COLLECT_SOURCES`, and `make dbt-multisport` (supporting offline re-parsing of stored `raw_wikitext` without re-hitting Wikipedia).
2. **Real nested-brace Python parser (`src/tt_stats/multisport/wikitext.py`):**
   - Strip HTML comments and self-closing `<ref .../>` tags strictly before paired `<ref>...</ref>` tags so self-closing references on `de` pages cannot swallow subsequent content.
   - Parse all bracket, teambox, `#invoke:Sports table` (`style=WL`), CWG dual-wikitable, and Universiade cross-table formats with zero-padded key support, `sets`/`legs` game caps, U+2015 horizontal bar normalization, and overlapping QF deduplication (preferring Tier A over Tier B and `:sec` over `:finals`).
   - Filter non-player redirect targets (`... at the ... Games/Olympics`, `Table tennis at the ...`) before canonicalizing player keys, and exclude Para events from `2022 Commonwealth Games` (`0` Para rows).
   - Anchor date-only match dates at midday in event-local timezones so UTC conversion never shifts dates backward, and map Wikipedia nationality codes via an explicit IOC alias `CASE` map (preserving IOC `BRN` = Bahrain instead of calling `seeds.iso3_to_ioc_country_codes`).
3. **dbt staging, intermediate cleaning, and 9 singular quality tests:**
   - Materialize `staging_multisport` (`events`, `ties`, `rubbers`, `games`, `players`), `intermediate_multisport` (`player_id_map`, `players`, `senior_singles`, `senior_singles_games`), and `marts_multisport` (`dim_events`, `dim_matches`, `dim_players`, `fct_senior_singles_matches`, `fct_senior_singles_games`), plus `staging_corrections.multisport_match_score_overrides` over `corrections.league_match_score`.
   - Enforce 9 multisport-specific singular tests: `assert_int_multisport_player_id_map_full_coverage`, `assert_multisport_no_cross_source_overlap`, `assert_stg_multisport_games_reconcile_rubbers`, `assert_stg_multisport_match_dates_within_event_window`, `assert_stg_multisport_players_no_mixed_gender`, `assert_stg_multisport_ties_reconcile_rubbers`, `warn_stg_multisport_duplicate_pair_in_tie`, `warn_stg_multisport_games_non_standard_scores`, and `warn_stg_multisport_players_unmapped_country`.
4. **Player identity (`priority 17`) and downstream app/web integration:**
   - Append `'multisport'` at anchor priority `17` in `dbt/macros/player_identity.sql`. Because Wikipedia pages carry no exact DOB or ITTF ID, intra-multisport merges (across `en`/`de` pages and spelling variants) and WTT links stay 100% manual in `corrections.player_identity` (`make review-ui`).
   - Roll `multisport` into `"WTT + ITTF"` (`sources: ["wtt", "results_ittf", "multisport"]`) in `web/src/stats/leagues.ts` and `competition_name()` in `app/export_web_data.py`, add `FLK` (Falkland Islands) to `app/lib/glicko.py`, and add `Greece` / `gr` to `HOST_ISO2` and `web/src/pages/about/globe-map.ts`.

## Consequences

**Positive**

- Initial backfill completed with **0 failed across 27 `ingest_runs`** (`0` active failures across all `18` sources in `logs/health-report.md`), collecting `27` Wikipedia pages (`23` `en`, `4` `de`) across `12` events (`2021-06-22` to `2026-09-28`):
  1. `2020 European Championships` (Warsaw, Poland, `2021-06-22..2021-06-27`, `de`): `126` singles (`124` rated Tier B, `2` WO)
  2. `2021 Europe Top 16 Cup` (Thessaloniki, Greece, `2021-09-18..2021-09-19`, `en`): `30` singles (`30` rated Tier A)
  3. `2022 Europe Top 16 Cup` (Montreux, Switzerland, `2022-02-26..2022-02-27`, `de`): `30` singles (`30` rated Tier B)
  4. `2022 Commonwealth Games` (Birmingham, England, `2022-07-29..2022-08-08`, `en`): `318` singles (`316` rated: `315` Tier A + `1` Tier B, `1` WO, `1` NO_SCORE) + `64` team doubles (`0` Para)
  5. `2022 European Championships` (Munich, Germany, `2022-08-13..2022-08-21`, `en`): `347` singles (`345` rated: `15` Tier A + `330` Tier B, `2` WO)
  6. `2023 Europe Top 16 Cup` (Montreux, Switzerland, `2023-02-25..2023-02-26`, `de`): `30` singles (`30` rated Tier B)
  7. `2023 European Games` (Krakow, Poland, `2023-06-23..2023-07-01`, `en`): `168` singles (`166` rated: `165` Tier A + `1` Tier B, `2` WO) + `24` team doubles
  8. `2022 Asian Games` (Hangzhou, China, `2023-09-22..2023-10-02`, `en`): `293` singles (`293` rated: `292` Tier A + `1` Tier B)
  9. `2024 Europe Top 16 Cup` (Montreux, Switzerland, `2024-01-20..2024-01-21`, `de`): `30` singles (`30` rated Tier B)
  10. `2024 European Championships` (Linz, Austria, `2024-10-15..2024-10-20`, `en`): `126` singles (`126` rated Tier B)
  11. `2025 Summer Universiade` (Essen, Germany, `2025-07-17..2025-07-24`, `en`): `390` singles (`385` rated: `170` Tier A + `215` Tier B, `4` WO, `1` RET)
  12. `2026 Asian Games` (Aichi-Nagoya, Japan, `2026-09-20..2026-09-28`, `en`): `350` singles (`349` rated Tier A, `1` NO_SCORE)
- Adds **12** events, **227** finished team ties, **2,326** catalog matches (`2,238` singles + `88` team doubles), **2,224** rating-eligible singles (`1,156` Men, `1,068` Women; `1,336` Tier A + `888` Tier B; `11` WO, `1` RET, `2` NO_SCORE), and **5,669** Tier A games, with **0** cross-source overlaps across all `17` other sources.
- Compiles **876** canonical players (`450` Men, `426` Women from `1,057` staged via `181` intra-multisport merges): **860/876 (98.2%)** WTT-linked, `16` `source_only`, **735** bridge players, and **0** isolated Glicko-2 clusters across both pools.
- Applies `1,052` active multisport corrections in `corrections.*` (`181` intra-multisport merges, `860` WTT links, `10` score overrides [`4` verified point fixes, `4` `OMIT` keeping verified set scores, `2` `NO_SCORE` on the `2026` AG MAC vs QAT R5 duplicate pair and `2022` CWG CAN vs WAL R4 concatenated player cell], and `1` dismissal for Kyrgyzstan brothers Abai and Atai Kasymov; `6,314` total active corrections in `data/corrections/snapshot.json`).
- Unified warehouse totals (including TTBL 2023-2024 playoffs via migration `053`) grow to `113,580` senior singles (`111,192` rated; `111,178` Sets Glicko-2; `104,797` Points Glicko-2) across `18` match sources, `407,360` games, `3,259` events, `16,787` unified players, `8,027` rated players from `197` associations (`4,385` Men / `59,787` matches, `3,642` Women / `51,405` matches, single connected component each), `11` Parquet snapshots (`924,472` rows) in `app/data/`, and `539` rated web events, `8,027` histories, `57` month files, and `807` finals in `web/public/data/`.

**Negative & Known Gaps**

- **Skipped Wikipedia stubs and unpopulated events:** `2021` Cluj-Napoca and `2023` Malmo European Team Championships (tie totals only on `en`/`de`/`fr`), `2022` Asian Cup Bangkok (no structured match pages), `2021` FISU Summer Universiade Chengdu (no match subpages), `2025` FISU Team (tie totals only), and inferior `de`/`fr` `2022`/`2024` European Championship pages stay excluded.
- **No serve logs or event-level sponsors:** Wikipedia pages do not carry rally-by-rally serve logs (`4_Service_Win_Rate.py` stays WTT/TTBL/T.League) or event-level `ball_sponsor`/`table_sponsor` (`NULL` on `dim_events`).
- **Ambiguous or unlinked players left untouched for `make review-ui` (`16` `source_only`):** `en:Lee Daeun` (3 KOR homonyms `132702`/`135391`/`213349`), `en:Mohamed Shaffan Ismail` (dual MDV IDs `134910`/`205789`), `en:Sayed Mahfoodh` (5 BRN candidates), `en:Đoàn Bá Tuấn Anh` (6 duplicate 0-match VIE IDs), `en:Roanna Abel` (dual VAN `117971`/`117972`), `en:Juliana Rodríguez` (2 0-match COL candidates `134421`/`137791`), plus `en:Rashed Khaled Sanad`, `en:Stephen Reilly`, `en:János Majoros`, `en:Jenny Compell Amadi`, `en:Salem Muftah`, `en:Moath Al-Shahi`, `en:Abdullah Abdulhussein`, `en:Fawziya Al-Malki`, `en:Mohammed Abdulhussein`, and `en:Chloe Thomas Wu ZhangLara Whitton` (match excluded via `NO_SCORE`).
