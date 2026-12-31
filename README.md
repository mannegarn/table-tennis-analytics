# PingPongStats

Table tennis skill ratings and match analytics.

> Live dashboard: [pingpongstats.streamlit.app](https://pingpongstats.streamlit.app/)

## What it shows

- **Glicko-2 ratings** for **6,545** players from **197** associations, built from **93,578** senior singles matches (`91,693` rated, `340,284` games across **20** match sources, 2021-2026; `509` rated events). WTT, ITTF-hosted regional/continental championships, cups, qualifiers and multi-sport games (`results.ittf.com`), multi-sport games and pre-2025 European majors (`multisport`: Asian Games, Commonwealth Games, European Games, Summer Universiade, 2020-2024 European Championships, and 2021-2024 Europe Top 16), the German Bundesliga (men and women, with cups) and German National Championships (`germany_dm`), the Japan T.League, ETTU European competitions (Individual & Team Euros, Europe Top 16, Champions League, Europe Cup), the Polish LOTTO Superliga & Ekstraklasa, USA Major League Table Tennis (MLTT) and USA National Championships & US Open (`usa`, Stage 2 knockout main draws), the All-Japan Table Tennis Championships (JTTA, main draw), UK competitions (British Clubs League Premier Division and English Senior National Championships, main draw), Chinese domestic competitions (National Games of China, All-China Championships, and Chinese Super League), Swedish competitions (Pingisligan Herrar & Damer and Bordtennis-SM), India Ultimate Table Tennis (UTT), Ukrainian competitions (Super League and Super Cup), elite Russian competitions (PLNT Premier League, Top-16, and FNTR Supercup), South Korean competitions (KTTP Pro League, President's Cup, and Jongbyeol main draws), and Spanish Superdivisión (Superdivisión Masculina and Superdivisión Femenina / Liga Iberdrola) are rated together, men and women separately. See [`docs/mart-exclusions.md`](docs/mart-exclusions.md) for excluded events and qualifying rounds kept in raw/source marts.
- **Table types:** do players win more or less than their rating expects on Asian (grippy) or European (skiddy) tables? Table brands come from YouTube footage and Gemini Vision. Against non-Chinese opponents, Chinese men beat expectations by **+5.3%** on Asian tables but **+0.7%** on European ones (paired test within players, `p = 0.009`).
- **Upsets, win rates and serve/receive stats**, using **1,262,185** points from **17,822** point-tracked matches (WTT, TTBL, and T.League).

![Win rate vs. expected on Asian vs. European tables](docs/assets/table-types-win-rate.png)

## How it works

```text
Python collectors -> PostgreSQL -> dbt -> Glicko-2 ratings -> Parquet files -> Streamlit
```

- **Collect:** Python (httpx, psycopg 3) downloads 203,057 WTT matches plus ITTF tournament results (`results.ittf.com`), multi-sport games and pre-2025 European majors (`multisport` via English/German Wikipedia MediaWiki API), German men's and women's Bundesliga/Cups and German National Championships (`tischtennis.de/fileadmin/mktt/`), Japan T.League, ETTU European competitions, Polish LOTTO Superliga & Ekstraklasa, USA Major League Table Tennis (MLTT) and USA National Championships & US Open (`omnipong.com`), the All-Japan Table Tennis Championships (JTTA), UK competitions (British Clubs League Premier Division and English Senior National Championships), Chinese domestic competitions (National Games, All-China Championships, Chinese Super League), Swedish competitions (Pingisligan Herrar & Damer and Bordtennis-SM), India Ultimate Table Tennis (UTT), Ukrainian competitions (Super League, National Championships, Ukrainian Cup), Russian competitions (PLNT Premier & Super League and FNTR national events), South Korean competitions (KSOC national tournaments and KTTP Pro League), and Spanish Superdivisión (Superdivisión Masculina & Femenina / Liga Iberdrola) into PostgreSQL 16 (filtered for unified marts per [`docs/mart-exclusions.md`](docs/mart-exclusions.md)). Every download is logged, and an empty download never replaces real data.
- **Clean:** dbt turns raw JSON into tested tables and matches the same player across sources. Players are never merged by name alone.
- **Fix:** manual corrections are saved in a local-only review UI (`make review-ui`) and feed dbt like any other source.
- **Rate and show:** Glicko-2 (written in Python) replays every match in order. The Streamlit site and a TypeScript web demo (`web/`, covering ratings with past month-end snapshots, players, countries, league strength, head-to-head, event pages, finals, recent results, records, the best of each year, and best against) read only exported files, never the database.
- **Quality:** ruff, mypy, sqlfluff, pytest, pre-commit, gitleaks and GitHub Actions.

## Run it

You need **uv** and **Docker** (on Windows, switch on WSL Integration in Docker Desktop).

```sh
make setup          # creates .env and installs dependencies
make db-up          # starts PostgreSQL
make db-migrate     # creates the schemas and tables
make refresh-all    # collect, build, rate and export everything
make collect-spain  # example single-source collector (Spanish Superdivisión)
make dbt-spain      # example single-source dbt build + shared identity/marts
make app-run        # opens the dashboard
make web-run        # opens the web demo (needs Node.js and `cd web && npm install` once)
```

`make help` lists every command. Collecting also looks for table sponsors, which needs `ffmpeg` and a `GEMINI_API_KEY` in `.env`.

## Data

The code is public; the data is not. Raw data, manual corrections and the reference CSVs in `dbt/seeds/` stay private, so a fresh clone can collect its own data but cannot rebuild exactly the same tables. CI builds and tests every dbt model on empty tables. The dashboard files in `app/data/` are in Git so Streamlit Community Cloud can serve them ([ADR 0014](docs/adr/0014-parquet-snapshots-for-streamlit-deployment.md)); they hold ages, never birth dates.

## More

- [Database design](docs/database-design.md): how the data fits together, and the match rules.
- [Web demo](web/README.md): how its code is laid out, the rules, and how to add a page.
- [Data summary](docs/data-summary.md): row counts per source from the last refresh.
- [Chinese domestic coverage](docs/china-data-coverage.md): what China data is included, what is missing, source types, and multi-source overlap.
- [Decision records](docs/adr/README.md): why the big choices were made.

Code is under the [MIT License](LICENSE).
