# Architecture Decision Records

Short records of decisions that shape this project, why they were taken, and what
they cost. One file per decision, numbered. An ADR may be edited to stay correct,
for example when a table is renamed. If the decision itself changes, add a new ADR
that supersedes the old one.

Format: Status, Context, Decision, Consequences. Kept deliberately brief.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-postgres-and-dbt-as-the-warehouse-stack.md) | Postgres and dbt as the warehouse and transform stack | Accepted |
| [0002](0002-single-schema-with-level-in-table-names.md) | Single schema, data level encoded in table names | Superseded by 0007 |
| [0003](0003-unpack-in-sql-at-land-time.md) | Narrow queue-key unpack at land time; full unpack in dbt staging | Accepted |
| [0004](0004-ingestion-never-reads-dbt-output.md) | Ingestion never reads dbt output; queues derive from raw | Accepted (extended by 0020) |
| [0005](0005-derive-scrape-eligibility-never-store-it.md) | Derive scrape eligibility, never store a scrape flag | Accepted |
| [0006](0006-fetch-all-match-details-defer-match-logs.md) | Fetch all match details; defer match logs | Accepted (log deferral superseded by 0009) |
| [0007](0007-ingest-and-analytics-schemas.md) | Separate ingest and analytics schemas | Superseded by 0012 |
| [0008](0008-match-details-from-the-uncached-matchdata-route.md) | Match details come from the uncached matchdata route | Superseded by 0009 |
| [0009](0009-fetch-match-logs-alongside-match-details.md) | Fetch match logs alongside match details for serve and deuce analysis | Accepted |
| [0010](0010-match-entries-identity-is-event-and-document-code.md) | Match identity is the event plus the document code, not the upstream id | Accepted |
| [0011](0011-ci-quality-gates-and-dependency-security.md) | Layered CI quality gates and dependency security | Accepted |
| [0012](0012-level-source-schemas.md) | Layer-and-source (`level_source`) schemas, local run history, and `public` migration ledger | Accepted (extended by 0015, 0016, 0017, 0018, 0019, 0020, 0021, 0022, 0023, 0024, 0025, 0026, 0027, 0028, 0029, 0030, 0031, 0032, 0033, 0034, 0035, 0036, 0041) |
| [0013](0013-match-cleaning-and-senior-singles-marts.md) | Match cleaning, team-tie rubber unification, and senior singles marts | Accepted (extended by 0017, 0018, 0020, 0021, 0022, 0023, 0024, 0025, 0026, 0027, 0028, 0029, 0030, 0031, 0032, 0033, 0034, 0035, 0036, 0041) |
| [0014](0014-parquet-snapshots-for-streamlit-deployment.md) | Pre-computed Parquet snapshots for the Streamlit dashboard | Accepted (extended by 0016, 0017, 0018, 0021, 0022, 0023, 0024, 0025, 0026, 0027, 0028, 0029, 0030, 0031, 0032, 0033, 0034, 0035, 0036, 0037, 0041) |
| [0015](0015-glicko2-match-ratings.md) | Glicko-2 match ratings in a decoupled `analytics` schema | Accepted (RD decay default superseded by 0016; extended by 0037) |
| [0016](0016-ttbl-integration-and-glicko2-rd-decay.md) | TTBL integration, multi-grain Glicko-2, and 30-day RD inactivity decay | Accepted (extended by 0017, 0018, 0037; identity crosswalk superseded by 0019; 2023-2024 playoff click-TT fallback addendum) |
| [0017](0017-ttbl-damen-integration.md) | German Women's Bundesliga (`ttbl_damen`) integration | Accepted (extended by 0018; identity crosswalk superseded by 0019) |
| [0018](0018-tleague-integration.md) | Japan Nojima T.League (`tleague`) integration | Accepted (identity crosswalk superseded by 0019) |
| [0019](0019-shared-player-identity-crosswalk.md) | Shared cross-league player identity crosswalk (`intermediate.int_player_identity`) | Accepted (extended by 0020, 0021, 0022, 0023, 0024, 0025, 0026, 0027, 0028, 0029, 0030, 0031, 0032, 0033, 0034, 0035, 0036, 0041) |
| [0020](0020-postgres-corrections-and-local-review-ui.md) | PostgreSQL `corrections` schema and local HTML Review UI (`make review-ui`) | Accepted (extended by 0022, 0023, 0024, 0025, 0026, 0027, 0028, 0029, 0030, 0031, 0032, 0033, 0034, 0035, 0036, 0041) |
| [0021](0021-ettu-integration.md) | European Table Tennis Union (`ettu`) integration via `ettu.tv` | Accepted |
| [0022](0022-pl-superliga-integration.md) | Polish LOTTO Superliga & Ekstraklasa (`pl_superliga`) integration via `pzts.pl` | Accepted |
| [0023](0023-mltt-integration.md) | Major League Table Tennis (`mltt`) integration via `web.mltt.com` | Accepted |
| [0024](0024-jtta-all-japan-integration.md) | All-Japan Table Tennis Championships (`jtta`) integration via `japantabletennis.com/AJ/` | Accepted |
| [0025](0025-uk-british-league-integration.md) | British Clubs League Premier Division (`uk`) integration via `british.ttleagues.com` | Accepted (extended by 0041) |
| [0026](0026-china-domestic-integration.md) | Chinese domestic competitions (`china`) integration via `zh.wikipedia.org`, `tabletennis.media`, `takkyu-topic.com`, `xaviru.com`, and `eleventabletennis.com` | Accepted |
| [0027](0027-sweden-integration.md) | Swedish competitions (`sweden`: Pingisligan & Bordtennis-SM) integration via `ttstat.se` and SBTF Stupa OTT API | Accepted |
| [0028](0028-results-ittf-integration.md) | ITTF tournament results (`results_ittf`) integration via `results.ittf.com` (Bornan static JSON) | Accepted |
| [0029](0029-utt-integration.md) | India Ultimate Table Tennis (`utt`) integration via `ultimatetabletennis.in` | Accepted |
| [0030](0030-ukraine-integration.md) | Ukrainian senior competitions (`ukraine`) integration via `ua-tabletennis.com` | Accepted |
| [0031](0031-russia-integration.md) | Russian senior competitions (`russia`: PLNT Premier & Super League + FNTR flagships; elite 3 kept in unified marts per `docs/mart-exclusions.md`) integration via `plnt.ttfr.ru/api/` and `ttfr.ru/api/fntr/` | Accepted |
| [0032](0032-korea-integration.md) | South Korean senior competitions (`korea`: KSOC national tournaments + KTTP Pro League; KTTP, President's Cup & Jongbyeol main draws kept in unified marts per `docs/mart-exclusions.md`) integration via `result.sports.or.kr/TT/` and `www.kttp.kr` | Accepted |
| [0033](0033-spain-integration.md) | Spanish Superdivisión (`spain`: Superdivisión Masculina & Femenina / Liga Iberdrola) integration via `resultados.rfetm.es` | Accepted |
| [0034](0034-multisport-integration.md) | Multi-sport games and pre-2025 European majors (`multisport`) integration via `en.wikipedia.org` and `de.wikipedia.org` MediaWiki API | Accepted |
| [0035](0035-germany-dm-integration.md) | German National Championships (`germany_dm`, 89th-94th Deutsche Meisterschaften) integration via `tischtennis.de/fileadmin/mktt/` | Accepted |
| [0036](0036-usa-omnipong-integration.md) | USA National Championships & US Open (`usa`, 12 editions 2021-2026) integration via `omnipong.com` | Accepted |
| [0037](0037-category-ratings.md) | Glicko-2 ratings per category (serve, receive, finals, deciding sets, deuce) | Accepted |
| [0038](0038-matchup-ratings.md) | Ratings against left-handers, penholders, defenders and Chinese players: the normal rating plus a change | Superseded by 0040 |
| [0039](0039-serve-ratings.md) | Ratings for serving and receiving: the rating by points plus a change | Accepted |
| [0040](0040-performance-ratings-against-opponents.md) | Ratings against left-handers, defenders and Chinese players and in finals count only those matches; no list for penholders | Accepted |
| [0041](0041-uk-english-nationals-integration.md) | English Senior National Championships (`uk`, 2022-2026) integration via Table Tennis England's licensed WTT Azure API Gateway | Accepted |
| [0042](0042-player-consistency-and-rating-distributions.md) | Expected-adjusted player consistency with Empirical Bayes shrinkage and client-side rating distributions | Accepted |
