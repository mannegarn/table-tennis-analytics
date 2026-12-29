# 0020. PostgreSQL corrections schema and local HTML Review UI

## Status

Accepted (December 2026). Extends ADR 0004, ADR 0012, ADR 0013, and ADR 0019. Extended by ADR 0022 (birth-year comparison badges in Review UI and match dates plus player names in match/score triage checks), ADR 0023 (`exclude_cross_gender` guard on `league_match_score` overrides and Review UI score rows), ADR 0024 (JTTA club/prefecture `latest_affiliation_raw` enrichment in intra-league duplicate triage and `name_ja` kanji cross-league candidates), ADR 0025 (`uk` British League Premier score overrides and Review UI source wiring), ADR 0026 (`china` score overrides and Review UI source wiring), ADR 0027 (`sweden` Pingisligan & Bordtennis-SM score overrides and Review UI source wiring), ADR 0028 (`results_ittf` ITTF tournament score overrides and Review UI source wiring), ADR 0029 (`utt` India UTT score overrides and Review UI source wiring), ADR 0030 (`ukraine` Tier B score overrides, `allow_game_scores=False` guard, and Review UI source wiring), ADR 0031 (`russia` PLNT & FNTR score overrides, `first_to_7_sd` decider validation in `match_sponsor_actions.py`, muted `"Missing"` badge for NULL source countries, and Review UI source wiring), ADR 0032 (`korea` KSOC & KTTP score overrides, `first_to_6_deuce` decider validation in `match_sponsor_actions.py`, and Review UI source wiring), ADR 0033 (`spain` Superdivisión score overrides and Review UI source wiring), ADR 0034 (`multisport` mixed Tier A/B score overrides and Review UI source wiring), ADR 0035 (`germany_dm` score overrides and Review UI source wiring), and ADR 0036 (`usa` score overrides, `is_mart_excluded` filtering, and Review UI source wiring).

## Context

Eight hand-edited override CSVs previously lived in `dbt/seeds/`: `player_identity_overrides.csv`, `player_profile_overrides.csv`, `event_sponsors_manual.csv`, `match_score_overrides.csv`, `match_format_overrides.csv`, `ttbl_match_score_overrides.csv`, `ttbl_damen_match_score_overrides.csv`, and `tleague_match_score_overrides.csv`.

Maintaining them in Excel or LibreOffice caused four recurring problems:

1. **Silent spreadsheet corruption:** Excel rewrote `YYYY-MM-DD` dates to `DD/MM/YYYY`, turned integer IDs into floats or scientific notation, and left `.~lock.*#` files behind.
2. **No reversible history or dismissals:** Undoing an override meant deleting a CSV row with no audit log, and false-positive warnings (such as verified `PLAYED` 11-0 sets or distinct players flagged as intra-league duplicates) had no clean dismissal table.
3. **Sync script churn:** Every new league needed another override CSV, a CI stub, and updates to CSV sync helpers (`manual_sync.py` and `profile_overrides_sync.py`).
4. **Manual rebuild friction:** Score and format edits could leave `marts_wtt.fct_player_match_point_stats` stale without `--full-refresh`, and manually linked WTT IDs required a separate `FETCH_MISSING=1` step to download profiles.

## Decision

1. **Authoritative `corrections` schema (migration `032_corrections_schema.sql`, extended by `039_wtt_match_corrections.sql`):**
   - Store all manual overrides and warning dismissals in 9 migration-owned PostgreSQL tables under `corrections`: `player_identity`, `player_profile`, `event_sponsor`, `wtt_match_score`, `wtt_match_format`, `wtt_match_player` (per-match wrong-namesake ITTF ID overrides, e.g. Tokyo 2020 `Nikhil KUMAR` `116936` -> `119463`), `wtt_deduced_match` (bracket-deduced missing WTT senior singles rounds stored winner-only with `NULL` game/point scores, e.g. 14 of 16 `2021 ITTF African Championships` Women's R32 matches), `league_match_score` (one table for all domestic leagues via `source_system`), and `dismissal`.
   - Every table supports reversible `status IN ('active', 'reverted')`, partial unique indexes on active natural keys for idempotent saves, and strict `CHECK` constraints matching dbt rules.
   - An append-only `corrections.change_log` maintained by PostgreSQL triggers records every `insert`, `update`, `revert`, `reactivate`, `delete`, `promote`, and `restore` event. The trigger redacts `dob` values inside Postgres before writing JSONB snapshots so exact birth dates never enter `change_log`.
2. **Atomic private backup and reset safety (`src/tt_stats/corrections/`):**
   - Every mutation through the corrections service writes an atomic `0o600` JSON backup to `data/corrections/snapshot.json` (gitignored, backed up privately by `gp`).
   - `make corrections-restore` restores all 9 tables and `change_log` after a `make db-reset` (`make corrections-export` exports on demand).
   - `make corrections-guard` runs before `make dbt-build`, `make dbt-test`, `make dbt-<source>`, and `make event-sponsors-refresh` and fails fast if `corrections.*` is empty or behind `data/corrections/snapshot.json`.
3. **dbt interface (`staging_corrections`) and downstream propagation:**
   - Expose active rows through 24 views in `dbt/models/staging/corrections/` (schema `staging_corrections`), keeping existing model names so downstream SQL stays clean and CI needs empty stubs only for the 5 remaining static reference lookup CSVs in `dbt/seeds/`.
   - Flip DOB precedence in `wtt__dim_players`, `ttbl__dim_players`, and `tleague__dim_players` to `coalesce(o.dob, p.dob)` so a verified manual birth date can fix a wrong upstream date.
   - Filter dismissed warnings through `staging_corrections.review_dismissals` in `players_possible_duplicates`, `senior_singles_suspected_defaults`, and non-standard set score warning tests.
   - Update `marts_wtt.fct_player_match_point_stats` to diff against `match_players` (including player surrogate keys) on incremental builds and delete newly ineligible matches in a `post_hook`, so score, format, and match-player edits and undos propagate on a normal `make dbt-build` without `--full-refresh`.
   - Replace `profile_overrides_sync.py` with `src/tt_stats/corrections/profile_keys.py` (`make corrections-sync-profile-keys`), which runs automatically inside `make dbt-build` and `make dbt-<source>` to promote active non-ITTF `corrections.player_profile` rows onto resolved canonical keys (auto-discovering `intermediate_<league>.int_<league>_player_id_map` tables) and rebuilds only the `dim_players` marts when a key changes.
   - Update `event_sponsors/video_identify.py` to write Gemini Vision suggestions into `corrections.event_sponsor` (`table_sponsor_source = 'gemini_youtube'`) without overwriting active manual entries.
4. **ADR 0004 preservation:**
   - Because `corrections` is migration-owned rather than dbt-owned, `ingest_wtt.player_details_pending` unions active numeric `corrections.player_identity.target_ittf_id` entries directly. Newly added manual WTT links are fetched on the next `make collect-wtt` or `make refresh-all` without ingestion ever reading dbt output.
5. **Local-only HTML Review UI (`make review-ui`, `src/tt_stats/review_ui/`):**
   - Serve a plain server-rendered Starlette + Jinja2 app on `127.0.0.1:8505` (`REVIEW_UI_HOST` restricted to loopback, `REVIEW_UI_PORT`), never deployed or mixed into the public Streamlit app or `web/`.
   - Enforce loopback-only binding, non-loopback peer-IP rejection, reverse-proxy header rejection (`Forwarded`, `X-Forwarded-*`, `X-Real-IP`), strict Host/Origin validation (allowing `Origin: null` only when paired with browser-enforced `Sec-Fetch-Site: same-origin`), a server-side per-process synchronizer CSRF token (`_csrf` form field or `X-CSRF-Token` header) paired with an `HttpOnly; SameSite=Strict` session cookie, strict CSP (no inline scripts), `Cache-Control: no-store`, `Referrer-Policy: same-origin`, and exception sanitization so exact birth dates never leak to stderr, logs, URLs, proxies, or browser caches. If ever hosted on a private VPS, access must go through SSH local port forwarding (never a public reverse proxy).
   - Guard against UI/dbt validator drift with automated parity tests (`tests/unit/test_review_ui_dbt_parity.py`) checking UI enums, tables, and domestic leagues against migration `032`, `_corrections__models.yml`, `_core__models.yml`, `player_identity.sql`, and local seed CSVs.
   - Keep v1 focused strictly on reviewing, saving, editing, undoing, and redoing corrections (zero dbt, collector, or network triggers inside the UI). After saving in the UI, run `make rebuild-all` (dbt + Glicko-2 + Parquet + web JSON) or `make refresh-all` (collectors + rebuild) and `gp` in the terminal.
   - Discover leagues, override models, and warning tests dynamically from `dbt/target/manifest.json` (`meta.review_ui` tags on staging correction models and warning tests), so adding a new league requires zero Python UI code changes.
   - Show failed dbt steps under **To fix -> Build errors** (added 2026-12-21): each failing test is re-run read-only (20 rows, birth dates hidden), and a `meta.review_ui_fix` tag on the test says whether it needs a correction, a new download, or a code change (see `docs/database-design.md`).
6. **Retirement of legacy CSVs and sync CLIs:**
   - Archive and remove the 8 override CSVs from `dbt/seeds/` (leaving only `action_types.csv`, `iso3_to_ioc_country_codes.csv`, `result_types.csv`, `round_codes.csv`, and `sponsor_domains.csv`) and remove `src/tt_stats/event_sponsors/manual_sync.py` and `src/tt_stats/players/profile_overrides_sync.py`.

## Consequences

**Positive**

- Eliminates Excel/LibreOffice CSV corruption, date rewrites, and lock-file collisions.
- Every manual fix and warning dismissal is typed, validated before save, reversible (`Undo` / `Redo`), and recorded in `corrections.change_log` with DOB redaction.
- Adding a future league (such as ETTU) plugs into the Review UI and `profile_keys.py` automatically by adding one `staging_corrections` view and reusing the existing generic dbt tests.
- `make rebuild-all` applies edits and undos cleanly end to end without manual `--full-refresh` or CSV sync steps.

**Negative**

- Corrections now live inside PostgreSQL rather than plain files in `dbt/seeds/`, so recovery after `make db-reset` depends on `data/corrections/snapshot.json` and `make corrections-restore` (guarded by `make corrections-guard`).
- Adds Starlette, Uvicorn, Jinja2, and `python-multipart` as runtime dependencies and a local web server surface (`src/tt_stats/review_ui/`) to maintain and test.
- Dormant `seeds.*` tables for the 8 retired CSVs remain in existing local databases until explicitly dropped or reset (no dbt model reads them, though `make update-summary` still lists them until dropped).
- `make review-ui` relies on `dbt/target/manifest.json` and `run_results.json`; running a narrow dbt build (such as `make event-sponsors-refresh` inside `collect-wtt` or `make dbt-build SELECT=...`) triggers a visible partial-build banner until a full `make dbt-build` runs.
- The same banner turns red when the last `run_results.json` has failed or errored nodes, or when a view the UI or site export reads (`int_player_identity`, `marts.dim_players`, `marts.dim_events`, `marts.fct_senior_singles_matches`, `marts.fct_senior_singles_games`) is missing after a build. It names the failed nodes and missing views and links to Build errors. A queue whose data could not be read says "Not checked" instead of a green 0. A manual ITTF ID whose WTT fetch came back empty is flagged as a wrong ID. Known gap: a later narrow dbt run rewrites `run_results.json`, so an earlier failure shows only through the missing-view check.
- A manual `target_ittf_id` that is not fetched yet only warns (`warn_int_player_overrides_unfetched_ittf_ids`) and keeps the player WTT-blocked until the fetch lands, so one saved ID can no longer fail the whole build (see `docs/database-design.md`).
