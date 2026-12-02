# PingPongStats

Table tennis skill ratings and match analytics.

> Live dashboard: [pingpongstats.streamlit.app](https://pingpongstats.streamlit.app/) — interactive analytics built from precomputed Parquet snapshots.

## What it shows

- **Data funnel:** **202,978 WTT match entries** across 2,970 tournaments (1926–2027), including **52,584** matches with detailed stats and **6.92M+** point-by-point commentary rows, combined with **German TTBL (1. Bundesliga)** data (**5** seasons `2022-2023`–`2026-2027`, **578** team ties, **2,720** rubbers, **156** compiled players) — filtered and modeled in dbt down to **36,752 senior singles matches** (`34,618` WTT + `2,134` TTBL; **143,166** games, **3,293** players across **160** associations, 2021–2026) and **954,878 senior singles point-by-point plays** across **13,454** matches in the dashboard.
- **Table Types (headline finding):** Compares player win rates against pre-match Glicko-2 expectations across Asian/grippy vs. European/skiddy tables (table brands identified via YouTube footage and Gemini Vision). Against non-Chinese opponents, Chinese men outperform rating expectations by **+4.8%** on Asian tables vs. **−0.6%** on European tables (**+5.5 pp** gap; paired within-player `p = 0.003`), while clear underdogs (<40% win probability) pull off **+3.4 pp** more upsets on European tables. Women's singles shows the same direction (**+8.0%** vs. **+4.2%**, paired `p = 0.020`).
- **Glicko-2 Skill Ratings:** Unified WTT + TTBL match-level ratings with **30-day inactivity RD decay** (`GLICKO_RD_DECAY_DAYS=30.0`), deterministic `rating_seq` ordering, Home Top 5 activity filtering (`All-time` / `Active (1 yr)` / `Active (2 yrs)`), and experimental Sets-based and Points-based Glicko-2 models with binomial fair-odds predictors.
- **Upsets & Unlikely Winners:** Calibration of pre-match win probabilities and lowest-probability tournament champions.
- **Win Rates & Service Win Rate:** Match/game win-rate curves and serve vs. receive point efficiency.

![Win rate vs. expected on Asian vs. European tables](docs/assets/table-types-win-rate.png)

*Table Types page: Men's Singles win rate vs. Glicko-2 expectation across Asian/grippy and European/skiddy table surfaces.*

## Stack

| Layer | Tool |
| --- | --- |
| Warehouse | PostgreSQL 16 (Docker) |
| Transforms | dbt (dbt-postgres) |
| Ingestion | Python 3.13, httpx, psycopg 3, uv |
| Analytics | Polars, Jupyter |
| Dashboard | Streamlit (Polars + Parquet snapshots) |
| Orchestration | Plain Python (`make collect-all`) |
| Quality | ruff, mypy, sqlfluff, pytest, pre-commit |

## Prerequisites

- **uv** for Python and dependency management.
- **Docker** reachable from the shell.

### Windows and WSL note

Docker must be reachable from inside this WSL distro. In Docker Desktop go to
**Settings -> Resources -> WSL Integration** and enable it for this distro.
Confirm with `docker --version`. If it prints `docker: command not found`, the
integration is switched off.

## Setup

```sh
make setup       # creates .env from .env.example, then runs uv sync
make db-up       # starts PostgreSQL in the background
make db-migrate  # creates the ingest_wtt, ingest_ittf, ingest_ttbl, and analytics schemas and tables
make db-check
```

The same steps done manually:

```sh
cp .env.example .env
uv sync
docker compose up -d
uv run tt-db-migrate
uv run tt-db-check
```

## Verification

- `uv run tt-db-check` prints `Connected to PostgreSQL: PostgreSQL 16.4 ...`
- `make db-migrate` applies `db/migrations` and records versions in
  `public.schema_version`. Re-running it is a no-op.
- `make db-psql` opens a shell; run `\dt ingest_wtt.*`, `\dt ingest_ittf.*`, and
  `\dt ingest_ttbl.*` to list ingestion tables.
- `SELECT * FROM ingest_wtt.ingest_runs ORDER BY run_id DESC LIMIT 10;` (and
  `ingest_ttbl.ingest_runs` for TTBL) shows the most recent attempts, including
  failures that never landed a payload.
- `ls logs/` shows the run log written alongside the console output.
- `make dbt-debug` ends with `All checks passed!`
- `make test` runs the suite; the integration test skips automatically when the database is down.
- `make test-integration` runs the database integration tests explicitly.
- Integration tests run against `tt_stats_test`, not the warehouse, so collected
  data is never touched. `make db-test-check` shows its applied migrations and row
  counts; `make db-test-psql` opens a shell on it.

## Events collection

The events calendar is fetched and upserted into
`ingest_wtt.events_by_year_raw`. Each year is one row and one transaction. No
payload files are written. A landing failure marks that year as failed and
makes the command exit non-zero.

```sh
make events-collect                 # whatever the pending view says
make events-collect YEARS="2023"    # one year, bypassing the view
make events-collect LIMIT=5         # first five years in queue order
```

Which years get fetched is derived, never stored (`ingest_wtt.events_years_pending`):

| Year | Payload already landed? | Fetched? | `reason` |
| --- | --- | --- | --- |
| current year | either | yes, every run | `current` |
| next year | either | yes, every run | `next` |
| any other year | no | yes, once | `backfill` |
| any other year | yes | no | - |

So the first run is the whole history and every run after it is two requests.
Years are fetched in chunks of `CHUNK_SIZE` (default 50), concurrently within a
chunk and landed one transaction at a time, so a crash cannot lose more than the
chunk in flight. A year with no tournaments is a success: it lands with
`received_count = 0` and is never asked for again.

Measured coverage on 2026-11-10: **102 years, 1926-2027**, 2984 calendar rows,
nine empty years (1927, 1934, 1940-1946), 2965 unpacked events.

Each row stores the JSONB payload plus the fetch metadata: HTTP status, SHA-256,
`fetched_at`, and three counts that are easy to confuse:

| Column | Whose | Means |
| --- | --- | --- |
| `received_count` | ours | Rows we actually parsed from `payload -> 0 -> 'rows'` |
| `source_final_count` | WTT's `Count` | What the API says it returned; must match `received_count` |
| `source_original_count` | WTT's `Original_Count` | Their total before their own internal step; informational only |

A year fails instead of landing when `source_final_count != received_count`, so a
truncated or reshaped response cannot pass silently.

Every attempt, successful or failed, is also written to `ingest_wtt.ingest_runs`
with its start and finish time, status, HTTP status, row count and error. That
is the durable history: a failed year leaves a row, so nothing depends on
scrolling back through a terminal.

`ingest_wtt.events_unpacked` holds one row per event per calendar: 2965 rows from
2984 calendar rows. The difference is duplicates: 2021, 2022 and 2026 each list
some events more than once, and the unpack de-duplicates them. The key is
`(source_year, event_id)`, so a tournament listed in two years'
calendars keeps a row in both instead of the later landing overwriting the
earlier one. `first_seen_at` is written once and `last_seen_at` advances on
every unpack, which is how an event WTT dropped is spotted without deleting
anything. The statement lives in `src/tt_stats/events/sql/unpack_events.sql`
and runs inside the same transaction as the raw insert, so a year is never
half-landed.

The same statement can be run by hand:

```sh
make events-unpack-preview YEARS="2023"   # run it, print counts, roll back
make events-unpack YEARS="2023"           # commit one year
make events-unpack                        # every year in the raw table
```

A terminal uses one `tqdm` bar that rewrites a single line, so a long collect
run does not print one line per item. The bar carries elapsed time, estimated
time remaining and a live rate, because "how long left" is the question a long
scrape actually raises. The console handler only prints `WARNING` and above, so
routine records cannot push the bar down a line; every record still goes to
`logs/tt_stats.log` and to `ingest_wtt.ingest_runs`. Piped, captured and JSON runs
draw no bar and keep the per-item log records.

```text
Collecting match entries (50/chunk, 50 workers): 1200/2838 [##########] [02:14<03:03, 8.94event/s] live event=3257 | matches=35 | ok
```

The title states the chunk size and the worker count, so a plateau in the rate is
explained: at most that many requests are ever in flight.

Each run ends with a summary line, printed even when there is no terminal, and
recorded in the log with `elapsed_seconds` and `rate_per_second`:

```text
2,840 events in 2m 05s (22.6/s), 57 chunks: 200,879 matches found, 2,309 events with no matches, 0 failed
102 years in 5.2s (19.6/s), 3 chunks: 2,984 events found, 9 years with no events, 0 failed
```

Log volume is per chunk, not per item. `match_entries_chunk` and `events_chunk`
record `chunk=i/n`, the item count for that chunk, matches found, empties,
failures and the chunk's own rate, so a 2840-event run writes about 57 lines
rather than 2840. Per-item records are `DEBUG`; failures stay at `ERROR`, one
per item, because there are few and each one matters.

Console output is mirrored to a rotating file, so no `tee` is needed:

```text
logs/tt_stats.log        # 5 MB per file, 3 backups
```

Set `LOG_TO_FILE=false` to disable it, or `LOGS_DIR` to move it. `logs/` is
git-ignored.

The 2023 payload is committed at `tests/fixtures/events_2023.json` for the
offline contract test. Run `make db-migrate` first; the command writes only to
the database. `data/` remains git-ignored for legacy captures and scratch files.

## Match entries collection

One request per event returns that tournament's whole match list, so the
request grain is the event and each response is stored as one row in
`ingest_wtt.match_entries_payloads_raw`.

```sh
make matches-collect                    # whatever the pending view says
make matches-collect LIMIT=5            # first five events in queue order
make matches-collect EVENT_IDS="3098"   # one event, bypassing the view
```

Which events are requested is derived in `ingest_wtt.match_entries_pending`, never
stored:

| Event state | Fetched? | `reason` |
| --- | --- | --- |
| has not started yet | no | - |
| in progress, or ended today or yesterday | yes, every run | `live` |
| finished, never fetched | yes, once | `new` |
| finished, last fetch on or before its final day | yes, once more | `stale` |
| finished, fetched after its final day | no | - |

Events are fetched in chunks of `CHUNK_SIZE` (default 50), concurrently within a
chunk (default `WTT_MAX_CONCURRENT_REQUESTS=50`), and landed one transaction at a
time. An empty answer is `[]` and is stored with `received_count = 0` when the
row is new or already empty, so "WTT has no matches for this event" is a
recorded fact rather than a question asked every run. Existing non-empty
payloads across all collectors are protected against being overwritten by a
transient 404 or empty response.

Two payload quirks are handled explicitly: the body is a bare JSON array rather
than a `rows` envelope, and the match id arrives as `id` for some events and
`iD` for others (the unpack will coalesce them).

Measured on 2026-11-10: **2838 events fetched, 2307 empty answers, 531 events
with matches, 200,879 match rows, 2.7 MB of payload.** No match data exists
before 2012, and only sample traces in 2012 and 2019; the archive becomes
substantial from 2021.

## TTBL collection

German 1. Bundesliga (TTBL) data is collected via a four-stage raw pipeline
into `ingest_ttbl`:

```sh
make collect-ttbl                         # discover -> schedule -> matches -> players
make collect-ttbl SEASONS="2025-2026"     # scope to specific season(s)
make ttbl-players-collect                 # only pending TTBL player profiles
```

1. **Discover (`tt-ttbl-discover`):** Scrapes `ttbl.de` season/gameday metadata
   into `ingest_ttbl.gameday_targets`.
2. **Schedule (`tt-ttbl-schedule-collect`):** Fetches Next.js `_next/data`
   gameday payloads from `ingest_ttbl.gamedays_pending` into
   `ingest_ttbl.gamedays_raw`.
3. **Matches (`tt-ttbl-matches-collect`):** Fetches finished team-tie payloads
   from `ingest_ttbl.matches_pending` into `ingest_ttbl.matches_raw`.
4. **Players (`tt-ttbl-players-collect`):** Fetches per-season player profiles
   for all players seen in `matches_raw` from `ingest_ttbl.players_pending`
   into `ingest_ttbl.players_raw`.

Concurrency is bounded by `TTBL_MAX_CONCURRENT_REQUESTS` (default `50`). Every
fetch attempt writes to `ingest_ttbl.ingest_runs`, and `ingest_ttbl.ingest_run_cooldowns`
applies exponential backoff (`1h` -> `4h` -> `24h` -> `7d`) on recent failures.
Measured warehouse coverage: **5 seasons (`2022-2023`–`2026-2027`), 120 gamedays,
578 ties, and 379 season player profiles.**

## Command surface

| Command | Purpose |
| --- | --- |
| `make help` | List every command |
| `make setup` | Create `.env` if missing and install dependencies |
| `make db-up` | Start PostgreSQL |
| `make db-down` | Stop PostgreSQL, keeping data |
| `make db-reset` | Destroy the volume and recreate the database |
| `make db-logs` | Tail PostgreSQL logs |
| `make db-psql` | Open a `psql` shell |
| `make db-test-psql` | Open a `psql` shell against `tt_stats_test` |
| `make db-check` | Verify the Python to PostgreSQL connection |
| `make db-test-check` | Verify `tt_stats_test` exists, is migrated and count its fixture rows |
| `make db-migrate` | Apply versioned SQL migrations |
| `make events-collect` | Collect event calendars and land them in `ingest_wtt.events_by_year_raw` |
| `make events-unpack` | Backfill-unpack landed calendars into `ingest_wtt.events_unpacked` |
| `make events-unpack-preview` | Run the unpack for one year, print counts, roll back |
| `make matches-collect` | Collect match lists and land them in `ingest_wtt.match_entries_payloads_raw` |
| `make matches-unpack` | Backfill-unpack landed match lists into `ingest_wtt.match_entries_unpacked` |
| `make matches-unpack-preview` | Run the match unpack for `EVENT_IDS`, print counts, roll back |
| `make match-details-collect` | Collect matchcentre details into `ingest_wtt.match_details_raw` |
| `make match-details-seed` | Seed `ingest_wtt.match_details_raw` from local backup captures |
| `make match-commentary-collect` | Collect point-by-point commentary into `ingest_wtt.match_commentary_raw` |
| `make event-sponsors-collect` | Collect event equipment sponsors into `ingest_wtt.event_sponsors_raw` |
| `make event-sponsors-sync` | Sync senior match-detail events into `dbt/seeds/event_sponsors_manual.csv` |
| `make event-sponsors-identify` | Identify missing `table_sponsor` values via YouTube (`yt-dlp` + `ffmpeg`) and Gemini Vision |
| `make event-sponsors-refresh` | Build event models, sync new senior events, and identify missing table sponsors |
| `make player-details-collect` | Collect WTT player details into `ingest_wtt.player_details_raw` |
| `make ittf-players-seed` | Seed `ingest_ittf.ittf_player_profiles` from local ITTF CSV |
| `make collect-all` | Run collectors for all sources (`collect-wtt` + `collect-ttbl`) |
| `make collect-wtt` | Run all WTT and ITTF collectors, unpackers, seed, and sponsor refresh |
| `make collect-ttbl` | Run the full TTBL Bundesliga ingestion pipeline (`discover` -> `schedule` -> `matches` -> `players`; alias: `ttbl-collect-all`) |
| `make ttbl-players-collect` | Collect pending TTBL player profiles into `ingest_ttbl.players_raw` |
| `make player-profile-overrides-sync` | Sync senior players missing hand/grip/style into `dbt/seeds/player_profile_overrides.csv` |
| `make update-summary` | Regenerate `docs/data-summary.md` from live warehouse counts |
| `make glicko-run` | Apply migrations and recompute Glicko-2 ratings (`match`, `table_type`, `sets`, `points`) into `analytics.*` |
| `make app-refresh` | Export warehouse marts, Glicko-2 ratings, and collection metadata to `app/data/*.parquet` |
| `make app-run` | Launch the Streamlit dashboard locally (`app/Home.py`) |
| `make notebook` | Start JupyterLab in the browser against `notebooks/` |
| `make test` | Run the test suite |
| `make test-cov` | Run the test suite with branch coverage report |
| `make test-integration` | Run only integration tests |
| `make dbt-debug` | Verify dbt can reach the warehouse |
| `make dbt-build` | Seed, build, and test ALL dbt models across all sources into unified `marts.*` (alias: `make dbt-run`) |
| `make dbt-wtt` | Seed, build, and test WTT/ITTF dbt models and refresh unified `marts.*` |
| `make dbt-ttbl` | Seed, build, and test TTBL dbt models and refresh unified `marts.*` (skips heavy WTT staging) |
| `make dbt-test` | Run dbt data tests |
| `make dbt-clean` | Remove dbt compiled artifacts and logs (`dbt/target`, `dbt/logs`) |
| `make lint` | Lint Python with ruff |
| `make lint-sql` | Lint SQL with sqlfluff (`dbt/` + `db/` as jinja, `src/` as placeholders) |
| `make format` | Format Python with ruff |
| `make typecheck` | Type check `src/`, `tests/`, and `app/` with mypy |
| `make check` | Lint, format check, type check, and SQL lint (same tools as pre-commit) |
| `make hooks-install` | Install git hooks and run them once |
| `make hooks-run` | Run every hook against every file |

## Code quality

The same checks run locally and in pre-commit:

- **ruff** for Python linting and formatting.
- **mypy** for static type checking across `src/`, `tests/`, and `app/` (including the `pydantic.mypy` plugin).
- **sqlfluff** for SQL linting across `dbt/models`, `dbt/tests`, `dbt/macros`, `db/`, and `src/`.
- **pytest** for unit and database integration tests.
- **pre-commit** for file hygiene: trailing whitespace, end-of-file newlines,
  line endings, large files, private keys, merge conflicts, and YAML/TOML validity.

Hooks fire on commit (`ruff check`, `ruff format`, `mypy`, `sqlfluff`) and on push (pytest), so a
push cannot be made with failing tests.

```sh
make check          # ruff check, ruff format --check, mypy, sqlfluff
make hooks-install  # install git hooks, then run them once
make hooks-run      # run every hook against every file
```

## Configuration

There is a single source of truth for connection details: `.env`, which is
git-ignored. `.env.example` is committed and mirrors it.

- The Python app reads it through `pydantic-settings` in `src/tt_stats/core/config.py`.
- dbt reads the same variables through `env_var()` in `dbt/profiles.yml`.
- `docker compose` reads the same file for the container.

| Variable | Purpose |
| --- | --- |
| `POSTGRES_USER` | Application user |
| `POSTGRES_PASSWORD` | Application password (required; no default is shipped) |
| `POSTGRES_DB` | Database name |
| `POSTGRES_HOST` | Host (`localhost` on the host machine) |
| `POSTGRES_PORT` | Published port |
| `MIGRATIONS_DIR` | Migration directory; defaults to `db/migrations` in the repo |
| `DATA_DIR` | Local scratch directory; defaults to `data/` in the repo |
| `LOG_LEVEL` | Level of the rotating log file: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `LOG_CONSOLE_LEVEL` | Level printed to the terminal; defaults to `WARNING` so the progress bar stays clean |
| `LOG_JSON` | `true` emits one JSON object per line instead of console text |
| `LOG_TO_FILE` | `true` also writes to the rotating log file; defaults to `true` |
| `LOGS_DIR` | Log directory; defaults to `logs/` in the repo |
| `LOG_FILE_MAX_BYTES` | Size at which the log rotates; defaults to 5 MB |
| `LOG_FILE_BACKUP_COUNT` | Rotated files kept; defaults to 3 |
| `GEMINI_API_KEY` | Optional Google AI Studio key for `make event-sponsors-identify` |
| `GEMINI_MODEL` | Gemini model for `make event-sponsors-identify`; defaults to `gemini-3.8-flash` |
| `WTT_MAX_CONCURRENT_REQUESTS` | Max concurrent WTT HTTP requests in flight; defaults to `50` |
| `TTBL_MAX_CONCURRENT_REQUESTS` | Max concurrent TTBL HTTP requests in flight; defaults to `50` |
| `CHUNK_SIZE` | Items fetched per collector chunk; defaults to `50` |
| `EVENTS_START_YEAR` | Backfill start year for WTT event calendars; defaults to `1926` |
| `GLICKO_INITIAL_RATING` | Starting Glicko-2 rating; defaults to `1500.0` |
| `GLICKO_INITIAL_RD` | Starting and maximum Glicko-2 Rating Deviation; defaults to `350.0` |
| `GLICKO_INITIAL_VOL` | Starting Glicko-2 volatility; defaults to `0.06` |
| `GLICKO_TAU` | Glicko-2 volatility constraint `τ`; defaults to `0.5` |
| `GLICKO_RD_DECAY_DAYS` | Days per inactivity RD decay period; defaults to `30.0` (pass `--rd-decay-days 0` to disable) |
| `GLICKO_UPDATE_MODE` | Glicko-2 rating period granularity (`match`, `event`, or `week`); defaults to `match` |
| `GLICKO_SEPARATE_GENDER_POOLS` | Rate Men's and Women's Singles in separate pools; defaults to `true` |

`DATABASE_URL` is optional and, when set, overrides the individual parts.

Paths default to the repository layout, derived from the location of
`src/tt_stats/core/config.py`. Set `MIGRATIONS_DIR`, `DATA_DIR` or `LOGS_DIR`
when the process runs outside a checkout, for example from a wheel or a
container.

## Project layout

Domain first. Each domain module holds only what is specific to its endpoint:
the pending queue, the payload check, and the landing SQL. The fetch, land and
record loop every collector runs is `src/tt_stats/core/collector.py`.

```
src/tt_stats/analytics/       glicko2.py & export_app_data.py: ratings & Parquet exporter
src/tt_stats/core/            shared config, database, logging, run history,
                              clients, and the collector loop
src/tt_stats/events/          collect.py, land.py, unpack.py, sql/
src/tt_stats/event_sponsors/  collect.py, land.py, manual_sync.py, video_identify.py
src/tt_stats/matches/         collect/ and land/: entries, details, commentary
src/tt_stats/players/         collect.py, land.py, ittf_seed.py, profile_overrides_sync.py
src/tt_stats/ttbl/            discover.py, schedule.py, matches.py, players.py, land.py (German TTBL)
db/init/                  one-time SQL on first database start
db/migrations/            versioned tables, unpack SQL, views, control tables
dbt/models/               staging/, intermediate/, and marts/ models
docs/adr/                 architecture decision records
docs/assets/              README screenshots and visual assets
plans/                    historical November 2026 build logs
logs/                     rotating run log, git-ignored
notebooks/                local Polars scratchpads, git-ignored
app/                      Streamlit dashboard: Home.py, pages/, lib/, and app/data/*.parquet snapshots
```

## Data layers

Schemas follow `level_source` (layer first, source second; see ADR 0012 and
`docs/database-design.md`). Raw WTT payloads land in `ingest_wtt` as JSONB and
unpack narrow queue keys in the same transaction; ITTF player profiles land in
`ingest_ittf`; TTBL raw schedules, match payloads, and player profiles land in
`ingest_ttbl`.
Migrations are tracked database-wide in `public.schema_version`.
dbt reads `ingest_*` tables as sources and writes models into per-layer schemas,
while sequential Glicko-2 rating replays populate `analytics.*` downstream of dbt.

| Level | Schema | Naming | Example | Owner |
| --- | --- | --- | --- | --- |
| Raw | `ingest_wtt`, `ingest_ittf`, `ingest_ttbl` | `<entity>_raw` | `ingest_wtt.events_by_year_raw` | ingestion |
| Unpacked | `ingest_wtt` | `<entity>_unpacked` | `ingest_wtt.events_unpacked` | ingestion, in SQL |
| Control | `ingest_wtt`, `ingest_ttbl`, `public` | `ingest_runs`, `schema_version` | `ingest_wtt.ingest_runs`, `public.schema_version` | ingestion |
| Seeds | `seeds` | `<reference>` | `seeds.action_types` | dbt |
| Staging | `staging_wtt`, `staging_ittf`, `staging_ttbl` | `stg_<entity>` | `staging_wtt.stg_events` | dbt |
| Intermediate | `intermediate_wtt`, `intermediate_ttbl` | `int_<entity>` | `intermediate_wtt.int_event_equipment_sponsors` | dbt |
| Source Marts | `marts_wtt`, `marts_ittf`, `marts_ttbl` | `dim_*` / `fct_*` | `marts_wtt.fct_senior_singles_matches` | dbt |
| Unified Marts | `marts` | `dim_*` / `fct_*` | `marts.fct_senior_singles_matches` | dbt |
| Analytics | `analytics` | `dim_*` / `fct_*` | `analytics.fct_glicko_match_ratings` | `tt-glicko-build` |
| App Snapshots | `app/data/` (files) | `*.parquet` | `app/data/fct_senior_singles_matches.parquet` | `tt-app-export` |

Container tables describe the request grain, for example
`match_entries_payloads_raw` is one row per event. From unpacking onward, names
describe the entity.

Scrape eligibility is derived, never stored: the existence of a row marks it as
fetched, and the pending work queues are read-only views. Ingestion never reads
dbt output, so a broken or unrun dbt model cannot stop data collection.

## dbt

`dbt/dbt_project.yml` defines the project and per-layer schema routing, while
`dbt/profiles.yml` points at the same PostgreSQL instance. Ingestion tables in
`ingest_wtt`, `ingest_ittf`, and `ingest_ttbl` are declared as dbt sources, not models.
All `dbt/seeds/*.csv` files stay local-only and gitignored (CI creates
header-only stubs so `dbt build` can run).

## Data availability

The code is public; the data is not. This is deliberate:

- **Raw payloads** (`ingest_wtt`, `ingest_ittf`, `ingest_ttbl`) live only in the local
  PostgreSQL warehouse and are never committed.
- **Curated reference data** (`dbt/seeds/*.csv`: result types, round codes,
  ISO3-to-IOC country codes, score and format overrides, TTBL score overrides,
  sponsor, player-identity, and player-profile overrides) is hand-maintained,
  kept out of Git, and backed up privately outside this repository.
- **Consequence:** a fresh clone can run the pipeline and collect its own
  data, but cannot reproduce the marts exactly without the private seeds.
- **CI** builds every dbt model and runs every test against empty ingest
  tables and header-only seeds. That proves the SQL compiles and executes;
  data-level checks run locally with `make dbt-run`.
- **Dashboard snapshots** (`app/data/*.parquet`) are currently tracked so
  Streamlit Community Cloud can serve them (see below and ADR 0014).

## Dashboard (Streamlit)

`make app-refresh` (`uv run tt-app-export`) queries `marts.*`, `analytics.*`,
`ingest_wtt.ingest_runs`, and `ingest_ttbl.ingest_runs` to write 11 Zstandard-compressed
Parquet snapshots into `app/data/` alongside `snapshot_metadata.json`:

- **Dimensions:** `dim_events`, `dim_players`, `dim_table_brands`
- **Matches, games & serve/receive:** `fct_senior_singles_matches`,
  `fct_senior_singles_games`, `catalog_matches_by_event_gender`,
  `player_serve_receive_stats`
- **Glicko-2 ratings:** `fct_glicko_match_ratings`, `fct_glicko_set_ratings`,
  `fct_glicko_point_ratings`, `fct_table_type_glicko_match_ratings`

`dim_players.parquet` exports only senior-singles players and integer `age` at
export time (no `dob`).

Run `make app-run` (`uv run streamlit run app/Home.py`) for a local preview.
`.streamlit/config.toml` configures the Light and Dark purple palettes.
`app/data/*.parquet` is tracked in Git (while `/data/`, `*.csv`, `notebooks/`,
and other `*.parquet` files stay gitignored), allowing Streamlit Community
Cloud to deploy `app/Home.py` with zero live database dependency (see ADR 0014).

## Troubleshooting

- **`docker: command not found`** - enable Docker Desktop WSL integration (see above).
- **`connection refused` from `tt-db-check`** - the container is not running or
  is still starting. Check `make db-logs` and the compose healthcheck.
- **Logs seem to vanish** - the console is ephemeral by design; read
  `logs/tt_stats.log` or query `ingest_wtt.ingest_runs` for what actually happened.
- **Init SQL did not run** - `db/init/*.sql` only executes on the first start of
  an empty volume. Use `make db-reset` to re-run it.
- **dbt cannot connect** - confirm PostgreSQL is up, then `make dbt-debug`.

## Documentation

See `docs/` for architecture notes (`docs/database-design.md`), live warehouse
counts (`docs/data-summary.md`), and Architecture Decision Records (`docs/adr/`).
Historical November 2026 build logs are archived in `plans/`.

## License

Code is licensed under the [MIT License](LICENSE). Warehouse raw payloads and
private reference seeds are not included (see [Data availability](#data-availability)).
