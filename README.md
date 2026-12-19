# PingPongStats

Table tennis skill ratings and match analytics.

> Live dashboard: [pingpongstats.streamlit.app](https://pingpongstats.streamlit.app/)

## What it shows

- **Data:** **203,020 WTT match entries** across 2,970 tournaments (1926-2027), **202,936** of them with detailed stats, plus **6.9M** point-by-point commentary rows. From the **German Men's TTBL & Cup (`1. Bundesliga` & `DTTB-Pokal Herren`)**: **5** seasons (**10** events), **641** finished team ties (**578** league + **63** cup), **3,022** rubbers and **196** players. From the **German Women's 1. Bundesliga & Cup (`1. Bundesliga Damen` & `DTTB-Pokal Damen`)**: **6** seasons (**11** events), **392** finished team ties, **3,565** rubbers and **188** players. From the **Japan Nojima T.League (`tleague`, Men's & Women's)**: **6** seasons (**6** events), **712** finished team ties, **3,050** rubbers and **257** players.
- **After cleaning:** **43,115 senior singles matches** (36,070 WTT + 2,359 TTBL & DTTB-Pokal Herren + 2,355 1. Bundesliga Damen & DTTB-Pokal Damen + 2,331 Japan T.League) with **166,690** games and **3,563** players from **160** countries, 2021-2026. The dashboard also uses **977,326** points from **13,760** WTT matches.
- **Table types (headline finding):** compares win rates with what Glicko-2 ratings expected, on Asian (grippy) and European (skiddy) tables. Table brands come from YouTube footage and Gemini Vision. Against non-Chinese opponents, Chinese men beat expectations by **+4.4%** on Asian tables but **-0.9%** on European tables (a **+5.4 pp** gap; a paired test within players gives `p = 0.003`). Clear underdogs (under 40% win probability) pull off **+3.7 pp** more upsets on European tables. Women's singles points the same way (**+7.7%** vs. **+4.3%**; paired test `p = 0.069`).
- **Glicko-2 ratings:** WTT, German domestic (TTBL Men's, DTTB-Pokal Herren, 1. Bundesliga Damen, and DTTB-Pokal Damen), and Japan T.League matches are rated together, men and women separately. Ratings become less certain after 30 days without play. Experimental versions rate by sets and by points.
- **Upsets and unlikely winners:** how often the favourite really wins, and the least likely tournament champions.
- **Win rates and service:** match and game win rates, and how well players do on serve and receive.

![Win rate vs. expected on Asian vs. European tables](docs/assets/table-types-win-rate.png)

*Men's singles win rate against Glicko-2 expectation, by table type.*

## How it works

```text
Python collectors -> PostgreSQL -> dbt -> Glicko-2 ratings -> Parquet files -> Streamlit
```

| Layer | Tool |
| --- | --- |
| Collecting | Python 3.13, httpx, psycopg 3, uv |
| Warehouse | PostgreSQL 16 (Docker) |
| Cleaning and modelling | dbt (dbt-postgres) |
| Ratings | Glicko-2, written in Python |
| Dashboard | Streamlit, Polars, Parquet files |
| Analysis | Polars, Jupyter |
| Quality | ruff, mypy, sqlfluff, pytest, pre-commit, gitleaks, GitHub Actions |

## Setup

You need **uv** and **Docker**. On Windows with WSL, switch Docker on for your
distro in Docker Desktop: **Settings -> Resources -> WSL Integration**.

```sh
make setup       # creates .env and installs dependencies
make db-up       # starts PostgreSQL
make db-migrate  # creates the schemas and tables
make db-check    # prints "Database connection OK"
```

## Everyday commands

`make help` lists every command. These are the main ones:

| Command | Purpose |
| --- | --- |
| `make collect-all` | Download new data from every source |
| `make review-ui` | Open the local-only corrections UI (`http://127.0.0.1:8505`) |
| `make dbt-build` | Build and test the tables |
| `make glicko-run` | Work out all the ratings again |
| `make app-refresh` | Export the Parquet files for the dashboard |
| `make rebuild-all` | Run `dbt-build`, `glicko-run`, `app-refresh`, and `web-data` (no collectors) |
| `make refresh-all` | Run `collect-all` followed by `rebuild-all` |
| `make app-run` | Run the dashboard on your computer |
| `make web-data` | Write the JSON files for the web demo from `app/data/` |
| `make web-run` | Run the web demo on your computer |
| `make check` | Style, type and SQL checks |
| `make test` | Tests. Database tests skip themselves when the database is off |

`make collect-all` also looks for table sponsors with YouTube and the Gemini API.
That step needs `ffmpeg` and a `GEMINI_API_KEY` in `.env`.

## Project layout

```text
src/tt_stats/     collectors, ratings and the Parquet exporter
db/               database setup scripts and numbered migrations
dbt/models/       staging, intermediate and marts
app/              Streamlit dashboard and its Parquet files
web/              web demo: TypeScript, Vite and ECharts, no framework
tests/            unit and database tests
docs/             database design and decision records
```

## Web demo

A second front end, built from scratch, sits in `web/`. It needs **Node.js**
and reads JSON files made from `app/data/`, never the database.

- **Ratings page:** men and women side by side, with photos and flags, or one
  list at a time. Show the top 10 to all, sort by rating, peak, win %, matches,
  age or form, and filter by style, hand, grip, age, matches, continent and
  country. A Details switch adds country code, age, matches, wins, losses,
  peak rating and date, rating deviation and form, and a Show inactive switch
  includes players with no match in the last 365 days. The view is kept in the
  address, so a link opens the same list.
- **Player pop-up:** tap a player for their stats, rating history chart and
  latest matches.
- **Head to head page:** pick two men or two women and compare their rating
  history on one chart. It shows each player's Glicko-2 win chance if they met
  now, their record against each other and every match between them. A match-up
  panel at the bottom toggles between the most surprising records (least likely
  under Glicko-2) and the most dominant records (least likely if each match
  were 50/50), and loads any pair with one tap. Old `graphs.html` links forward
  here.

```sh
make web-data             # writes web/public/data/ from app/data/
cd web && npm install     # first time only
make web-run              # opens on http://localhost:5173
```

| Command (in `web/`) | What it does |
|---|---|
| `npm run typecheck` | Check the TypeScript |
| `npm test` | Unit tests (Vitest) for the list, sort, filter and head to head logic |
| `npm run build` | Type check, then write a static site to `web/dist/` |

## Data availability

The code is public. The data is not, on purpose:

- **Raw data and manual corrections** stay in the local PostgreSQL database (`ingest_*` and `corrections.*`, backed up privately to `data/corrections/snapshot.json`).
- **Static reference lookup files** (`dbt/seeds/*.csv`: action types, country codes, result types, round codes, and sponsor domains) are kept out of Git and backed up privately.
- **So** a fresh clone can run the pipeline and collect its own data, but cannot
  rebuild exactly the same tables without those files.
- **CI** builds and tests every dbt model on empty tables. Checks on real data run
  locally.
- **Dashboard files** (`app/data/*.parquet`) are in Git so Streamlit Community Cloud
  can serve them ([ADR 0014](docs/adr/0014-parquet-snapshots-for-streamlit-deployment.md)).
  They hold ages but no birth dates.

## Documentation

- [Database design](docs/database-design.md): how the data fits together, and the match rules.
- [Data summary](docs/data-summary.md): row counts from the last refresh.
- [Decision records](docs/adr/README.md): why the big choices were made.

## License

Code is under the [MIT License](LICENSE). Raw data and the private reference files
are not included (see [Data availability](#data-availability)).
